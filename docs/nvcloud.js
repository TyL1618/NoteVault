/* NoteVault · Supabase 傳輸層（把 supabase-js 包成 nvsync.js 要的 transport 介面）與瀏覽器端 IndexedDB 儲存
 * 表結構見 tools/notevault_cloud.sql：notevault(uid, key, payload, rev, updated)，RLS 只能讀寫 uid = 自己 的列。 */
(function (root) {
  'use strict';

  /** client = supabase-js client；getUid() 回傳目前登入者的 id（沒登入回 null） */
  function supabaseTransport(client, table, getUid) {
    const uid = () => { const u = getUid(); if (!u) throw new Error('尚未登入'); return u; };
    const tbl = () => client.from(table);
    const iso = () => new Date().toISOString();
    const fail = r => { if (r.error) throw r.error; return r; };
    return {
      async list() { return fail(await tbl().select('key,rev').eq('uid', uid())).data || []; },
      async get(key) {
        const r = fail(await tbl().select('rev,payload').eq('uid', uid()).eq('key', key).limit(1));
        return r.data && r.data[0] ? r.data[0] : null;
      },
      async insert(key, payload) {
        const r = await tbl().insert({ uid: uid(), key, payload, rev: 1, updated: iso() }).select('rev');
        if (r.error) { if (r.error.code === '23505') return { ok: false }; throw r.error; }   // 別台剛好先建了
        return { ok: true, rev: 1 };
      },
      async update(key, payload, expectRev) {                    // 版本號比對：0 列 = 被別台搶先
        const r = fail(await tbl().update({ payload, rev: expectRev + 1, updated: iso() })
          .eq('uid', uid()).eq('key', key).eq('rev', expectRev).select('rev'));
        return r.data && r.data.length ? { ok: true, rev: expectRev + 1 } : { ok: false };
      },
      async remove(key) { fail(await tbl().delete().eq('uid', uid()).eq('key', key)); },
    };
  }

  /** 瀏覽器端儲存（IndexedDB，單一 object store 'kv'）：實作 nvvault.js 的 store 介面 */
  function idbStore(name) {
    let dbp = null;
    const open = () => dbp || (dbp = new Promise((res, rej) => {
      const rq = indexedDB.open(name || 'notevault', 1);
      rq.onupgradeneeded = () => rq.result.createObjectStore('kv');
      rq.onsuccess = () => res(rq.result);
      rq.onerror = () => rej(rq.error);
    }));
    const run = (mode, fn) => open().then(db => new Promise((res, rej) => {
      const tx = db.transaction('kv', mode), st = tx.objectStore('kv');
      const rq = fn(st);
      tx.oncomplete = () => res(rq ? rq.result : undefined);
      tx.onerror = tx.onabort = () => rej(tx.error);
    }));
    return {
      get: k => run('readonly', s => s.get(k)),
      set: (k, v) => run('readwrite', s => s.put(v, k)),
      del: k => run('readwrite', s => s.delete(k)),
      keys: () => run('readonly', s => s.getAllKeys()),
    };
  }

  const api = { supabaseTransport, idbStore };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.NVCloud = api;
})(typeof window !== 'undefined' ? window : globalThis);
