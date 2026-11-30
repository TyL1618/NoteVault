/* NoteVault · 雲端同步引擎（純邏輯；Node 與瀏覽器共用，傳輸層用 transport 介面注入）
 *
 * 雲端表 notevault(uid, key, payload, rev, updated)，一個檔案一列：
 *   key 'vault'  → 索引 JSON（不含這台的 settings）
 *   key 'nb:<id>'→ 筆記本密文 base64（和桌面版 nb_<id>.dat 位元相同）
 * 雲端只有密文；主密碼與金鑰從不離開裝置。
 *
 * 防衝突：
 *   1. 寫入用版本號比對（UPDATE ... WHERE rev = 我讀到的）：同時存檔只有一台寫得進去，另一台重讀、合併、再寫。
 *   2. 兩邊都改過 → 用 nvmerge.js 的無狀態合併（每筆網址自帶時間戳、墓碑，雙方各改同一筆會留「衝突備份」，不丟資料）。
 *      筆記本是密文，合併需要金鑰：還沒解鎖就先跳過，標記「等解鎖後合併」。
 *   3. 絕不用空資料蓋雲端：新裝置沒有密碼庫就直接下載雲端的；兩邊是不同的密碼庫（vault_id 不同）就停下來讓使用者選。
 *
 * transport = { list() → [{key,rev}]; get(key) → {rev,payload}|null; insert(key,payload) → {ok,rev};
 *               update(key,payload,expectRev) → {ok,rev}; remove(key) }
 */
(function (root) {
  'use strict';
  const C = root.NVCrypto || require('./nvcrypto.js');
  const M = root.NVMerge || require('./nvmerge.js');

  const isNetworkError = e => !!e && (e.name === 'TypeError' || /fetch|network|failed to load/i.test(String(e.message || e)));
  const isMissingTable = e => !!e && (e.code === 'PGRST205' || e.code === '42P01' || /does not exist|schema cache/i.test(String(e.message || '')));

  async function sha(str) {
    return C.b64e(new Uint8Array(await C.subtle.digest('SHA-256', C.enc.encode(str))));
  }

  /**
   * o = { vault, transport, loadMeta(), saveMeta(m), onStatus(state, text), onMerged(text), onChanged() }
   * state: off | idle | saving | saved | offline | error | mismatch | needunlock
   */
  function createSync(o) {
    let meta = Object.assign({ synced: {} }, o.loadMeta() || {});
    meta.synced = meta.synced || {};
    let busy = false, again = false, timer = 0, enabled = true;
    const status = (s, t) => o.onStatus && o.onStatus(s, t || '');
    const persist = () => o.saveMeta(meta);
    const V = () => o.vault, T = () => o.transport;
    const payloadOfBlob = b => C.b64e(b);
    const setSynced = (key, rev, h) => { meta.synced[key] = { rev, h }; persist(); };

    /** 回傳這個 key 的同步結果：'ok' | 'needunlock' | 'mismatch' */
    async function syncVault(remoteRevs) {
      const v = V(), t = T();
      const s = meta.synced.vault;
      const local = v.isSetup ? JSON.stringify(v.syncIndex()) : null;
      const localDirty = !!local && (!s || (await sha(local)) !== s.h);
      const rr = remoteRevs.get('vault');
      const remoteChanged = rr !== undefined && (!s || rr > s.rev);
      if (!localDirty && !remoteChanged) return 'ok';
      for (let attempt = 0; attempt < 5; attempt++) {
        const row = await t.get('vault');
        const s2 = meta.synced.vault;
        if (!row) {
          if (!local) return 'ok';
          const r = await t.insert('vault', JSON.stringify(v.syncIndex()));
          if (!r.ok) continue;
          setSynced('vault', r.rev, await sha(JSON.stringify(v.syncIndex())));
          return 'ok';
        }
        const remoteIdx = JSON.parse(row.payload);
        if (!s2 || row.rev > s2.rev) {
          if (!v.isSetup) {                                      // 新裝置：直接採用雲端的密碼庫
            await v.adoptIndex(remoteIdx);
            setSynced('vault', row.rev, await sha(JSON.stringify(v.syncIndex())));
            o.onChanged && o.onChanged(); return 'ok';
          }
          let merged;
          try { merged = M.mergeIndex(v.syncIndex(), remoteIdx); }
          catch (e) { if (e instanceof M.VaultMismatch) return 'mismatch'; throw e; }
          await v.applyIndex(merged);
          o.onChanged && o.onChanged();
          const now = JSON.stringify(v.syncIndex());
          if (M.stable(v.syncIndex()) === M.stable(remoteIdx)) { setSynced('vault', row.rev, await sha(now)); return 'ok'; }
          const r = await t.update('vault', now, row.rev);
          if (!r.ok) continue;
          setSynced('vault', r.rev, await sha(now));
          return 'ok';
        }
        const now = JSON.stringify(v.syncIndex());              // 雲端沒變，只有本機改了
        if ((await sha(now)) === s2.h) return 'ok';
        const r = await t.update('vault', now, row.rev);
        if (!r.ok) continue;
        setSynced('vault', r.rev, await sha(now));
        return 'ok';
      }
      throw new Error('同步競爭太多次，請稍後再試');
    }

    async function syncNotebook(id, remoteRevs) {
      const v = V(), t = T(), key = 'nb:' + id;
      const s = meta.synced[key];
      let blob = await v.readBlob(id);
      const localDirty = !!blob && (!s || (await sha(payloadOfBlob(blob))) !== s.h);
      const rr = remoteRevs.get(key);
      const remoteChanged = rr !== undefined && (!s || rr > s.rev);
      if (!localDirty && !remoteChanged) return 'ok';
      for (let attempt = 0; attempt < 5; attempt++) {
        const row = await t.get(key);
        const s2 = meta.synced[key];
        blob = await v.readBlob(id);
        const dirty = !!blob && (!s2 || (await sha(payloadOfBlob(blob))) !== s2.h);
        if (!row) {
          if (!blob) return 'ok';
          const r = await t.insert(key, payloadOfBlob(blob));
          if (!r.ok) continue;
          setSynced(key, r.rev, await sha(payloadOfBlob(blob)));
          return 'ok';
        }
        if (!s2 || row.rev > s2.rev) {
          const remoteBlob = C.b64d(row.payload);
          if (!blob || !dirty) {                                  // 本機沒改過：直接採用雲端
            await v.writeBlob(id, remoteBlob);
            setSynced(key, row.rev, await sha(row.payload));
            o.onChanged && o.onChanged(id); return 'ok';
          }
          if (!v.unlocked) return 'needunlock';                    // 兩邊都改過：要金鑰才能合併
          const same = await v.mergeRemoteBlob(id, remoteBlob);
          o.onChanged && o.onChanged(id);
          const nowBlob = await v.readBlob(id), nowPayload = payloadOfBlob(nowBlob);
          if (same) { setSynced(key, row.rev, await sha(nowPayload)); return 'ok'; }
          const r = await t.update(key, nowPayload, row.rev);
          if (!r.ok) continue;
          setSynced(key, r.rev, await sha(nowPayload));
          o.onMerged && o.onMerged('已自動合併其他裝置的修改');
          return 'ok';
        }
        if (!dirty) return 'ok';                                   // 雲端沒變，只有本機改了
        const payload = payloadOfBlob(blob);
        const r = await t.update(key, payload, row.rev);
        if (!r.ok) continue;
        setSynced(key, r.rev, await sha(payload));
        return 'ok';
      }
      throw new Error('同步競爭太多次，請稍後再試');
    }

    async function cycle() {
      const t = T(), v = V();
      const rows = await t.list();
      const revs = new Map(rows.map(r => [r.key, r.rev]));
      let needUnlock = false;
      if ((await syncVault(revs)) === 'mismatch') return 'mismatch';
      if (!v.isSetup) return 'ok';
      const dead = (v.syncIndex().deleted_nbs) || {};
      for (const key of revs.keys()) {                              // 已刪除的筆記本：把雲端那一列也清掉
        if (key.startsWith('nb:') && dead[key.slice(3)] !== undefined) { await t.remove(key); delete meta.synced[key]; persist(); }
      }
      const ids = new Set(v.blobIds());
      for (const key of revs.keys()) if (key.startsWith('nb:') && !dead[key.slice(3)]) ids.add(key.slice(3));
      for (const id of ids) {
        if (!v.syncIndex().notebooks.some(n => n.id === id)) continue;   // 索引裡沒有的不理
        if ((await syncNotebook(id, revs)) === 'needunlock') needUnlock = true;
      }
      return needUnlock ? 'needunlock' : 'ok';
    }

    async function sync() {
      if (!enabled) return;
      if (busy) { again = true; return; }
      busy = true; status('saving', '同步中');
      try {
        const r = await cycle();
        if (r === 'mismatch') status('mismatch', '雲端是另一個密碼庫，沒有動任何資料，請選擇要保留哪一邊');
        else if (r === 'needunlock') status('needunlock', '有筆記本兩邊都改過，解鎖後會自動合併');
        else status('saved', '已同步');
      } catch (e) {
        if (isMissingTable(e)) status('error', '找不到 notevault 資料表，請先到 Supabase 執行建表 SQL（見 README）');
        else if (isNetworkError(e)) status('offline', '離線，恢復連線後會自動同步');
        else status('error', '同步失敗：' + (e.message || e));
      } finally {
        busy = false;
        if (again) { again = false; schedule(300); }
      }
    }
    function schedule(ms) { clearTimeout(timer); timer = setTimeout(sync, ms); }

    return {
      /** 本機資料有變動時呼叫（防抖 1.5 秒後上傳） */
      markDirty() { if (enabled) schedule(1500); },
      syncNow: sync,
      flush() { clearTimeout(timer); return sync(); },
      /** 解鎖後呼叫：補做先前卡在「需要金鑰」的合併 */
      onUnlocked() { return sync(); },
      /** 登入後第一次：清掉同步記錄，所有本機檔案都視為「待比對」 */
      onSignedIn() { meta = { synced: {} }; persist(); enabled = true; return sync(); },
      onSignedOut() { meta = { synced: {} }; persist(); enabled = false; clearTimeout(timer); status('off', ''); },
      setEnabled(b) { enabled = b; },
      /** 衝突處理：改用雲端（清空本機後下載） */
      async useCloud() { await V().wipeEverything(); meta = { synced: {} }; persist(); o.onChanged && o.onChanged(); return sync(); },
      /** 衝突處理：用本機覆蓋雲端（先清空雲端所有列；使用者必須已明確確認） */
      async overwriteCloud() {
        for (const r of await T().list()) await T().remove(r.key);
        meta = { synced: {} }; persist(); return sync();
      },
      getMeta: () => meta,
    };
  }

  const api = { createSync, isNetworkError, isMissingTable };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.NVSync = api;
})(typeof window !== 'undefined' ? window : globalThis);
