/* NoteVault · 加密儲存層（JS 版，和桌面版 vault.py 對應；不碰 DOM，儲存後端用 store 介面注入）
 *
 * store 介面（全部 async）：get(key) → 值或 undefined；set(key, 值)；del(key)
 *   key 'index'      → vault.json 的 JSON 字串
 *   key 'nb:<id>'    → 筆記本密文 Uint8Array（"NV1" + nonce + ct，和桌面版 nb_<id>.dat 位元相同）
 * 瀏覽器用 IndexedDB 實作（app.js），測試用記憶體實作（MemoryStore）。
 */
(function (root) {
  'use strict';
  const C = root.NVCrypto || require('./nvcrypto.js');
  const M = root.NVMerge || require('./nvmerge.js');

  const MIN_PASSWORD_LEN = 6;
  const PALETTE = [['青', '#00e5ff'], ['紫', '#b57bff'], ['綠', '#00ff99'], ['琥珀', '#ffbb00'],
    ['藍', '#4d9fff'], ['橘', '#ff8a3d'], ['萊姆', '#c6ff3d'], ['紫紅', '#e879f9']];
  const COLORS = PALETTE.map(p => p[1]);
  const COLOR_RE = /^#[0-9a-fA-F]{6}$/;
  const nowMs = () => Date.now();
  const clone = x => JSON.parse(JSON.stringify(x));
  const AAD_PW = C.enc.encode('nv-dek-pw'), AAD_REC = C.enc.encode('nv-dek-rec');

  class VaultError extends Error { constructor(m) { super(m); this.name = 'VaultError'; } }
  class WrongPassword extends VaultError { constructor() { super('密碼錯誤'); this.name = 'WrongPassword'; } }
  class BadRecoveryKey extends VaultError { constructor() { super('救援碼不正確'); this.name = 'BadRecoveryKey'; } }
  class VaultLocked extends VaultError { constructor() { super('尚未解鎖'); this.name = 'VaultLocked'; } }

  class MemoryStore {
    constructor() { this.m = new Map(); }
    async get(k) { return this.m.get(k); }
    async set(k, v) { this.m.set(k, v); }
    async del(k) { this.m.delete(k); }
    async keys() { return [...this.m.keys()]; }
  }

  function notebookColor(nb) {
    if (typeof nb.color === 'string' && COLOR_RE.test(nb.color)) return nb.color.toLowerCase();
    const n = parseInt(nb.id, 16);
    return COLORS[(Number.isNaN(n) ? 0 : n) % COLORS.length];
  }
  const randomId = () => Array.from(C.getRandom(6), b => b.toString(16).padStart(2, '0')).join('');   // 12 hex，同桌面版
  const randomHex16 = () => Array.from(C.getRandom(16), b => b.toString(16).padStart(2, '0')).join('');
  /* 行程表專用的「系統筆記本」：id 固定、不出現在筆記本清單（和 vault.py 對應） */
  const SCHEDULE_ID = '_schedule', SCHEDULE_NAME = '行程表';
  const emptyContent = () => ({ version: 1, entries: [], notes: '', sort: 'asc' });

  class Vault {
    constructor(store) { this.store = store; this.index = null; this.dek = null; this.last = new Map(); this.showHidden = false; }   // showHidden：暫時顯示隱藏的筆記本，只在記憶體，鎖定就恢復
    static async open(store) { const v = new Vault(store); await v._loadIndex(); return v; }

    /* ───────── 索引 ───────── */
    async _loadIndex() {
      this.index = null;
      const raw = await this.store.get('index');
      if (raw) {
        try {
          const d = JSON.parse(raw);
          if (d && d.pw_wrap && Array.isArray(d.notebooks)) { this.index = d; await this._ensureSyncFields(); }
        } catch (e) { /* 毀損 → 視為尚未設定 */ }
      }
    }
    async _ensureSyncFields() {
      const ix = this.index, before = M.stable(ix);
      if (!ix.vault_id) ix.vault_id = randomHex16();
      if (!ix.deleted_nbs) ix.deleted_nbs = {};
      for (const k of ['pw_u', 'rec_u', 'order_u']) if (ix[k] === undefined) ix[k] = 0;
      for (const nb of ix.notebooks) if (nb.nu === undefined) nb.nu = 0;
      if (M.stable(ix) !== before) await this._saveIndex();
    }
    async _saveIndex() { await this.store.set('index', JSON.stringify(this.index)); }

    get isSetup() { return !!this.index; }
    get unlocked() { return !!this.dek; }
    _needDek() { if (!this.dek) throw new VaultLocked(); return this.dek; }

    /* ───────── 建立 / 解鎖 / 密碼 ───────── */
    async _kdf(secret, k) { return C.scrypt(secret, C.b64d(k.salt), k.n, k.r, k.p, 32); }
    async _wrap(secretBytes, dek, aad) {
      const salt = C.getRandom(16), kdf = { name: 'scrypt', n: C.KDF.n, r: C.KDF.r, p: C.KDF.p, salt: C.b64e(salt) };
      const key = await this._kdf(secretBytes, kdf);
      const { nonce, ct } = await C.aesEncrypt(key, dek, aad);
      return { kdf, wrap: { nonce: C.b64e(nonce), ct: C.b64e(ct) } };
    }
    async _setPasswordWrap(dek, password) {
      const w = await this._wrap(C.enc.encode(password), dek, AAD_PW);
      this.index.pw_kdf = w.kdf; this.index.pw_wrap = w.wrap; this.index.pw_u = nowMs();
    }
    async _setRecoveryWrap(dek, recovery) {
      const w = await this._wrap(C.enc.encode(C.normalizeRecoveryKey(recovery)), dek, AAD_REC);
      this.index.rec_kdf = w.kdf; this.index.rec_wrap = w.wrap; this.index.rec_u = nowMs();
    }
    static checkNewPassword(pw) { if (String(pw).length < MIN_PASSWORD_LEN) throw new VaultError(`密碼至少 ${MIN_PASSWORD_LEN} 個字元`); }

    /** 第一次設定。回傳救援碼（只顯示這一次）。 */
    async create(password) {
      if (this.isSetup) throw new VaultError('已經設定過了');
      Vault.checkNewPassword(password);
      const dek = C.getRandom(32), recovery = C.generateRecoveryKey();
      this.index = { version: 1, vault_id: randomHex16(), created: Date.now() / 1000, notebooks: [], deleted_nbs: {}, order_u: nowMs(), settings: {} };
      await this._setPasswordWrap(dek, password);
      await this._setRecoveryWrap(dek, recovery);
      this.dek = dek;
      await this._saveIndex();
      return recovery;
    }
    async _dekFromPassword(password) {
      const key = await this._kdf(C.enc.encode(password), this.index.pw_kdf);
      try { return await C.aesDecrypt(key, C.b64d(this.index.pw_wrap.nonce), C.b64d(this.index.pw_wrap.ct), AAD_PW); }
      catch (e) { throw new WrongPassword(); }
    }
    async _dekFromRecovery(recovery) {
      const key = await this._kdf(C.enc.encode(C.normalizeRecoveryKey(recovery)), this.index.rec_kdf);
      try { return await C.aesDecrypt(key, C.b64d(this.index.rec_wrap.nonce), C.b64d(this.index.rec_wrap.ct), AAD_REC); }
      catch (e) { throw new BadRecoveryKey(); }
    }
    async unlock(password) { this.dek = await this._dekFromPassword(password); }
    async verifyPassword(password) { try { await this._dekFromPassword(password); return true; } catch (e) { if (e instanceof WrongPassword) return false; throw e; } }
    lock() { this.dek = null; this.last.clear(); this.showHidden = false; }
    get vaultId() { return this.index ? this.index.vault_id : null; }
    /** 已解鎖時取出 DEK 的複本（只給「快速解鎖」包裝用；不要存明文、不要上傳）。 */
    exportDek() { return new Uint8Array(this._needDek()); }
    /** 用快速解鎖還原出來的 DEK 解鎖（不需要主密碼）。DEK 長度不對就拒絕。 */
    unlockWithDek(dek) {
      if (!this.isSetup) throw new VaultError('尚未設定密碼庫');
      if (!(dek instanceof Uint8Array) || dek.length !== 32) throw new VaultError('金鑰格式不正確');
      this.dek = new Uint8Array(dek);
    }
    async changePassword(oldPw, newPw) {
      const dek = await this._dekFromPassword(oldPw);
      Vault.checkNewPassword(newPw);
      await this._setPasswordWrap(dek, newPw); await this._saveIndex(); this.dek = dek;
    }
    async resetPasswordWithRecovery(recovery, newPw) {
      const dek = await this._dekFromRecovery(recovery);
      Vault.checkNewPassword(newPw);
      await this._setPasswordWrap(dek, newPw); await this._saveIndex(); this.dek = dek;
    }
    async newRecoveryKey(password) {
      const dek = await this._dekFromPassword(password), rec = C.generateRecoveryKey();
      await this._setRecoveryWrap(dek, rec); await this._saveIndex();
      return rec;
    }
    /** 連密碼和救援碼都沒了的最後手段：清空本機（不動雲端）。 */
    async wipeEverything() {
      this.dek = null; this.last.clear();
      for (const k of await this.store.keys()) if (k === 'index' || k.startsWith('nb:')) await this.store.del(k);
      this.index = null;
    }

    /* ───────── 筆記本清單（明文） ───────── */
    /** 使用者看得到的筆記本：不含行程表系統筆記本；被隱藏的預設也不含，除非暫時顯示（showHidden）或 opts.includeHidden = true。 */
    notebooks(opts) {
      const show = opts && opts.includeHidden !== undefined ? !!opts.includeHidden : this.showHidden;
      return clone(((this.index || {}).notebooks || []).filter(n => n.id !== SCHEDULE_ID && (show || !n.hidden)));
    }
    /** 行程表的系統筆記本；create 為 false 且不存在時回 null（只是顯示行程表不該寫檔）。 */
    async scheduleNotebook(create) {
      const ex = this.index.notebooks.find(n => n.id === SCHEDULE_ID);
      if (ex) return clone(ex);
      if (!create) return null;
      const nb = { id: SCHEDULE_ID, name: SCHEDULE_NAME, system: 'schedule', color: COLORS[0], created: Date.now() / 1000, updated: Date.now() / 1000, nu: nowMs() };
      this.index.notebooks.push(nb); await this._saveIndex();
      return clone(nb);
    }
    /** 隱藏 / 取消隱藏（可多本）。旗標跟名稱、顏色一樣存在索引、會同步。 */
    async setNotebooksHidden(ids, hidden) {
      let changed = false;
      for (const id of ids) {
        if (id === SCHEDULE_ID) continue;
        const nb = this._find(id);
        if (!!nb.hidden === !!hidden) continue;
        if (hidden) nb.hidden = true; else delete nb.hidden;
        nb.nu = nowMs(); changed = true;
      }
      if (changed) await this._saveIndex();
    }
    _find(id) { const nb = this.index.notebooks.find(n => n.id === id); if (!nb) throw new VaultError('找不到這本筆記本'); return nb; }
    async addNotebook(name) {
      const used = this.index.notebooks.filter(n => n.id !== SCHEDULE_ID).map(n => n.color || notebookColor(n));
      const color = COLORS.slice().sort((a, b) => (used.filter(x => x === a).length - used.filter(x => x === b).length) || (COLORS.indexOf(a) - COLORS.indexOf(b)))[0];
      const nb = { id: randomId(), name: String(name).trim() || '新筆記本', color, created: Date.now() / 1000, updated: Date.now() / 1000, nu: nowMs() };
      this.index.notebooks.push(nb); this.index.order_u = nowMs();
      await this._saveIndex();
      return clone(nb);
    }
    async setNotebookColor(id, color) {
      if (!COLOR_RE.test(color)) throw new VaultError('顏色格式不正確');
      const nb = this._find(id); nb.color = color.toLowerCase(); nb.nu = nowMs(); await this._saveIndex();
    }
    async renameNotebook(id, name) {
      name = String(name).trim(); if (!name) return;
      const nb = this._find(id); nb.name = name; nb.nu = nowMs(); await this._saveIndex();
    }
    async reorderNotebooks(ids) {
      // 沒列在 ids 裡的（被隱藏的、行程表系統筆記本）留在原本的位置
      const by = new Map(this.index.notebooks.map(n => [n.id, n])), seq = [...new Set(ids)].filter(i => by.has(i)).map(i => by.get(i)), listed = new Set(seq.map(n => n.id));
      let k = 0; this.index.notebooks = this.index.notebooks.map(n => listed.has(n.id) ? seq[k++] : n);
      this.index.order_u = nowMs(); await this._saveIndex();
    }
    async deleteNotebook(id) {
      this._find(id);
      this.index.notebooks = this.index.notebooks.filter(n => n.id !== id);
      this.index.deleted_nbs[id] = nowMs();
      this.last.delete(id);
      await this._saveIndex();
      await this.store.del('nb:' + id);
    }
    async hasContent(id) { return (await this.store.get('nb:' + id)) !== undefined; }

    /* ───────── 筆記本內容（密文） ───────── */
    async _decrypt(id, blob) {
      const dek = this._needDek();
      if (blob.length < 3 + 12 + 16 || C.BLOB_MAGIC.some((b, i) => blob[i] !== b)) throw new VaultError('筆記本資料格式不正確');
      let plain;
      try { plain = await C.aesDecrypt(dek, blob.subarray(3, 15), blob.subarray(15), C.enc.encode(id)); }
      catch (e) { throw new VaultError('資料無法用目前的金鑰解開（可能是另一個密碼庫，或檔案毀損）'); }
      return Object.assign(emptyContent(), JSON.parse(C.dec.decode(plain)));
    }
    async _encrypt(id, data) {
      const dek = this._needDek();
      const { nonce, ct } = await C.aesEncrypt(dek, C.enc.encode(JSON.stringify(data)), C.enc.encode(id));
      const out = new Uint8Array(3 + 12 + ct.length);
      out.set(C.BLOB_MAGIC, 0); out.set(nonce, 3); out.set(ct, 15);
      return out;
    }
    async loadNotebook(id) {
      this._needDek(); this._find(id);
      const blob = await this.store.get('nb:' + id);
      if (!blob) return emptyContent();
      const data = await this._decrypt(id, blob);
      this.last.set(id, clone(data));
      return data;
    }
    /** 存檔。stamp=true（使用者自己的修改）會替改過的網址 / 筆記蓋時間戳；合併結果請傳 { stamp: false }。 */
    async saveNotebook(id, data, opts) {
      this._needDek(); const nb = this._find(id);
      if (!opts || opts.stamp !== false) {
        let prev = this.last.get(id);
        if (!prev && await this.hasContent(id)) { try { prev = await this.loadNotebook(id); } catch (e) { prev = null; } }
        M.stampNotebook(prev || null, data, nowMs());
      }
      await this.store.set('nb:' + id, await this._encrypt(id, data));
      if (!opts || opts.stamp !== false) this.last.set(id, clone(data));   // 合併結果不更新：last 要代表「介面看到的那一版」
      nb.updated = Date.now() / 1000;
      await this._saveIndex();
    }

    /* ───────── 同步用低階介面（和 vault.py 對應） ───────── */
    syncIndex() { const o = clone(this.index); delete o.settings; return o; }
    async applyIndex(merged) {
      const removed = this.index.notebooks.filter(n => merged.deleted_nbs && merged.deleted_nbs[n.id] !== undefined).map(n => n.id);
      this.index = Object.assign({}, clone(merged), { settings: this.index.settings || {} });
      await this._ensureSyncFields(); await this._saveIndex();
      for (const id of removed) { this.last.delete(id); await this.store.del('nb:' + id); }
      return removed;
    }
    async adoptIndex(remote) {
      this.index = Object.assign({}, clone(remote), { settings: {} });
      this.dek = null; this.last.clear();
      await this._ensureSyncFields(); await this._saveIndex();
    }
    blobIds() { return this.index.notebooks.map(n => n.id); }
    async readBlob(id) { return this.store.get('nb:' + id); }
    async writeBlob(id, blob) { await this.store.set('nb:' + id, blob); this.last.delete(id); }
    async decryptBlob(id, blob) { return this._decrypt(id, blob); }
    /** 本機與雲端都改過：解開兩邊、合併、存回本機。回傳合併結果是否與雲端內容相同。 */
    async mergeRemoteBlob(id, remoteBlob) {
      const remote = await this._decrypt(id, remoteBlob), local = await this.loadNotebook(id);
      const merged = M.mergeNotebook(local, remote, nowMs());
      const same = M.stable(merged) === M.stable(M.mergeNotebook(remote, remote, nowMs()));
      await this.saveNotebook(id, merged, { stamp: false });
      return same;
    }

    /* ───────── 匯入 / 匯出 ───────── */
    /** 匯入桌面版的檔案：vaultJson = vault.json 文字；blobs = { 筆記本id: Uint8Array（nb_<id>.dat） }。只在尚未設定時可用。 */
    async importFiles(vaultJson, blobs) {
      if (this.isSetup) throw new VaultError('已經有密碼庫了，請先清除本機資料再匯入');
      const idx = JSON.parse(vaultJson);
      if (!idx || !idx.pw_wrap || !Array.isArray(idx.notebooks)) throw new VaultError('這不是 NoteVault 的 vault.json');
      this.index = idx; this.dek = null;
      await this._ensureSyncFields(); await this._saveIndex();
      for (const [id, blob] of Object.entries(blobs || {})) if (idx.notebooks.some(n => n.id === id)) await this.store.set('nb:' + id, blob);
    }
    /** 加密備份（整包 JSON：索引 + 每本密文 base64）。內容仍是密文，需要主密碼 / 救援碼才能開。 */
    async exportBundle() {
      const blobs = {};
      for (const id of this.blobIds()) { const b = await this.readBlob(id); if (b) blobs[id] = C.b64e(b); }
      return JSON.stringify({ format: 'notevault-backup', version: 1, exported: new Date().toISOString(), index: this.syncIndex(), blobs });
    }
    async importBundle(text) {
      const d = JSON.parse(text);
      if (d.format !== 'notevault-backup') throw new VaultError('這不是 NoteVault 備份檔');
      const blobs = {};
      for (const [id, b] of Object.entries(d.blobs || {})) blobs[id] = C.b64d(b);
      await this.importFiles(JSON.stringify(d.index), blobs);
    }
  }

  const api = { Vault, MemoryStore, SCHEDULE_ID, SCHEDULE_NAME, VaultError, WrongPassword, BadRecoveryKey, VaultLocked, notebookColor, emptyContent, PALETTE, COLORS };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.NVVault = api;
})(typeof window !== 'undefined' ? window : globalThis);
