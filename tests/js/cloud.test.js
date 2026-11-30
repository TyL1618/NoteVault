// Supabase 傳輸層：用「長得像 supabase-js 查詢鏈」的假用戶端驗證呼叫方式，並跑一次完整的雙裝置同步
const test = require('node:test');
const assert = require('node:assert/strict');
const C = require('../../docs/nvcrypto.js');
const { Vault, MemoryStore } = require('../../docs/nvvault.js');
const { createSync } = require('../../docs/nvsync.js');
const { supabaseTransport } = require('../../docs/nvcloud.js');

C.KDF.n = 1024;
const clone = x => JSON.parse(JSON.stringify(x));

/** 假 supabase-js client：select / insert / update / delete + eq / limit，行為比照 PostgREST（update 回傳被更新的列） */
function fakeClient(rows, calls) {
  class Q {
    constructor() { this.op = 'select'; this.f = []; }
    select() { if (this.op !== 'select') this.ret = true; return this; }
    eq(c, v) { this.f.push([c, v]); return this; }
    limit() { return this; }
    insert(v) { this.op = 'insert'; this.v = v; return this; }
    update(v) { this.op = 'update'; this.v = v; return this; }
    delete() { this.op = 'delete'; return this; }
    then(res, rej) { return new Promise(r => r(this.exec())).then(res, rej); }
    exec() {
      calls.push(this.op);
      const id = r => r.uid + '|' + r.key;
      const match = () => [...rows.values()].filter(r => this.f.every(([c, v]) => r[c] === v));
      if (this.op === 'select') return { data: clone(match()), error: null };
      if (this.op === 'insert') {
        if (rows.has(id(this.v))) return { data: null, error: { code: '23505', message: 'duplicate key' } };
        rows.set(id(this.v), clone(this.v)); return { data: [{ rev: this.v.rev }], error: null };
      }
      if (this.op === 'delete') { for (const r of match()) rows.delete(id(r)); return { data: null, error: null }; }
      const hit = match(); for (const r of hit) Object.assign(r, clone(this.v));
      return { data: hit.map(r => ({ rev: r.rev })), error: null };
    }
  }
  return { from: () => new Q() };
}

async function dev(rows, uid, calls) {
  const store = new MemoryStore(), vault = await Vault.open(store);
  let meta = null;
  const sync = createSync({ vault, transport: supabaseTransport(fakeClient(rows, calls), 'notevault', () => uid),
    loadMeta: () => meta, saveMeta: m => { meta = clone(m); }, onStatus: () => {} });
  return { vault, sync };
}

test('Supabase 傳輸層：雙裝置同步、版本號比對、只讀寫自己 uid 的列', async () => {
  const rows = new Map(), calls = [];
  const a = await dev(rows, 'user-1', calls);
  await a.vault.create('test-password-123');
  const nb = await a.vault.addNotebook('本');
  const d = await a.vault.loadNotebook(nb.id);
  d.entries.push({ id: 'x', url: 'x.com', memo: '甲', user: '', pw: '', added: 1 });
  await a.vault.saveNotebook(nb.id, d);
  await a.sync.onSignedIn();
  assert.deepEqual([...rows.values()].map(r => r.key).sort(), ['nb:' + nb.id, 'vault']);
  assert.ok([...rows.values()].every(r => r.uid === 'user-1' && r.rev === 1));

  const b = await dev(rows, 'user-1', calls);
  await b.sync.onSignedIn();
  await b.vault.unlock('test-password-123');
  const db = await b.vault.loadNotebook(nb.id);
  db.entries[0].memo = '乙改';
  await b.vault.saveNotebook(nb.id, db);
  await b.sync.syncNow();
  assert.equal(rows.get('user-1|nb:' + nb.id).rev, 2);
  await a.sync.syncNow();
  assert.equal((await a.vault.loadNotebook(nb.id)).entries[0].memo, '乙改');

  // 別的使用者看不到這些列
  const other = await dev(rows, 'user-2', calls);
  assert.deepEqual(await supabaseTransport(fakeClient(rows, calls), 'notevault', () => 'user-2').list(), []);
  await other.sync.onSignedIn();        // user-2 的第一台：什麼都沒有 → 沒有密碼庫就不會上傳任何東西
  assert.equal([...rows.values()].filter(r => r.uid === 'user-2').length, 0);
});

test('Supabase 傳輸層：沒登入會丟錯、update 版本不符回報 ok:false、重複 insert 回報 ok:false', async () => {
  const rows = new Map(), calls = [];
  const t = supabaseTransport(fakeClient(rows, calls), 'notevault', () => 'u');
  assert.deepEqual(await t.insert('k', 'p1'), { ok: true, rev: 1 });
  assert.deepEqual(await t.insert('k', 'p2'), { ok: false });
  assert.deepEqual(await t.update('k', 'p3', 5), { ok: false });
  assert.deepEqual(await t.update('k', 'p3', 1), { ok: true, rev: 2 });
  const got = await t.get('k');
  assert.equal(got.rev, 2); assert.equal(got.payload, 'p3');
  await t.remove('k'); assert.equal(await t.get('k'), null);
  const t2 = supabaseTransport(fakeClient(rows, calls), 'notevault', () => null);
  await assert.rejects(t2.list(), /尚未登入/);
});
