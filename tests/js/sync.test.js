// 雲端同步引擎：用記憶體版假雲端模擬多台裝置（合併、搶寫、離線、需要解鎖、密碼庫不同）
const test = require('node:test');
const assert = require('node:assert/strict');
const C = require('../../docs/nvcrypto.js');
const { Vault, MemoryStore } = require('../../docs/nvvault.js');
const { createSync } = require('../../docs/nvsync.js');

C.KDF.n = 1024;                                   // 測試用小參數（密文裡記的是實際參數，解密不受影響）
const PW = 'test-password-123';

/* 記憶體版假雲端：一個使用者、(key → {rev,payload}) */
function makeCloud() {
  const rows = new Map();
  const cloud = { rows, down: false, beforeUpdate: null, updates: 0 };
  const guard = () => { if (cloud.down) throw new TypeError('Failed to fetch'); };
  cloud.transport = {
    async list() { guard(); return [...rows].map(([key, r]) => ({ key, rev: r.rev })); },
    async get(key) { guard(); const r = rows.get(key); return r ? { rev: r.rev, payload: r.payload } : null; },
    async insert(key, payload) { guard(); if (rows.has(key)) return { ok: false }; rows.set(key, { rev: 1, payload }); return { ok: true, rev: 1 }; },
    async update(key, payload, expect) {
      guard();
      if (cloud.beforeUpdate) { const f = cloud.beforeUpdate; cloud.beforeUpdate = null; await f(); }
      const r = rows.get(key);
      if (!r || r.rev !== expect) return { ok: false };
      cloud.updates++; r.rev++; r.payload = payload; return { ok: true, rev: r.rev };
    },
    async remove(key) { guard(); rows.delete(key); },
  };
  return cloud;
}

async function device(cloud, opts = {}) {
  const store = new MemoryStore();
  const d = { store, status: [], metaBox: null };
  d.vault = await Vault.open(store);
  d.sync = createSync({
    vault: d.vault, transport: cloud.transport,
    loadMeta: () => d.metaBox, saveMeta: m => { d.metaBox = JSON.parse(JSON.stringify(m)); },
    onStatus: (s, t) => d.status.push(s), onMerged: () => {}, onChanged: () => {},
  });
  d.last = () => d.status[d.status.length - 1];
  return d;
}
const entry = (id, memo, extra) => Object.assign({ id, url: id + '.com', memo, user: '', pw: '', added: 1700000000 + id.charCodeAt(0) }, extra);

async function firstDevice(cloud, name = '筆記本') {
  const a = await device(cloud);
  await a.vault.create(PW);
  const nb = await a.vault.addNotebook(name);
  const data = await a.vault.loadNotebook(nb.id);
  data.entries.push(entry('a', 'A1'), entry('b', 'B1'), entry('c', 'C1'));
  data.notes = '共同筆記';
  await a.vault.saveNotebook(nb.id, data);
  await a.sync.onSignedIn();
  assert.equal(a.last(), 'saved');
  return { a, nbId: nb.id };
}
async function secondDevice(cloud, nbId) {
  const b = await device(cloud);
  await b.sync.onSignedIn();
  assert.equal(b.last(), 'saved');
  await b.vault.unlock(PW);
  return b;
}
async function edit(d, nbId, fn) {
  const data = await d.vault.loadNotebook(nbId);
  fn(data);
  await d.vault.saveNotebook(nbId, data);
}
const memos = async (d, nbId) => Object.fromEntries((await d.vault.loadNotebook(nbId)).entries.map(e => [e.id, e.memo]));

test('上傳的是密文：雲端看不到任何明文', async () => {
  const cloud = makeCloud();
  const { nbId } = await firstDevice(cloud, '秘密筆記本');
  const keys = [...cloud.rows.keys()].sort();
  assert.deepEqual(keys, ['nb:' + nbId, 'vault']);
  const indexJson = cloud.rows.get('vault').payload;
  const blob = Buffer.from(cloud.rows.get('nb:' + nbId).payload, 'base64');      // 密文是隨機位元組，只比對夠長的字串，避免偶然撞到
  for (const needle of ['a.com', '共同筆記', 'test-password']) {
    assert.ok(!blob.includes(Buffer.from(needle, 'utf8')), 'blob: ' + needle);
    assert.ok(!indexJson.includes(needle), 'index: ' + needle);
  }
  assert.ok(indexJson.includes('秘密筆記本'));                                     // 筆記本名稱是明文（設計如此）
});

test('新裝置：不建立新密碼庫，直接下載雲端的並用同一組密碼解開', async () => {
  const cloud = makeCloud();
  const { a, nbId } = await firstDevice(cloud);
  const b = await secondDevice(cloud, nbId);
  assert.equal(b.vault.notebooks()[0].id, nbId);
  assert.deepEqual(await memos(b, nbId), { a: 'A1', b: 'B1', c: 'C1' });
  assert.equal((await b.vault.loadNotebook(nbId)).notes, '共同筆記');
  assert.equal(b.vault.syncIndex().vault_id, a.vault.syncIndex().vault_id);
});

test('兩台各改不同筆 → 合併後兩邊都有、而且最後一致', async () => {
  const cloud = makeCloud();
  const { a, nbId } = await firstDevice(cloud);
  const b = await secondDevice(cloud, nbId);
  await edit(a, nbId, d => { d.entries.find(e => e.id === 'a').memo = 'A改'; });
  await edit(b, nbId, d => { d.entries.find(e => e.id === 'b').memo = 'B改'; d.entries.push(entry('d', 'B新增')); });
  await a.sync.syncNow();                 // A 先上傳
  await b.sync.syncNow();                 // B 發現雲端被改過 → 合併後上傳
  await a.sync.syncNow();
  const want = { a: 'A改', b: 'B改', c: 'C1', d: 'B新增' };
  assert.deepEqual(await memos(a, nbId), want);
  assert.deepEqual(await memos(b, nbId), want);
  assert.equal(b.last(), 'saved');
});

test('兩台都改同一筆 → 不丟資料：較新的留下，另一份變成衝突備份，兩邊收斂', async () => {
  const cloud = makeCloud();
  const { a, nbId } = await firstDevice(cloud);
  const b = await secondDevice(cloud, nbId);
  await edit(a, nbId, d => { d.entries.find(e => e.id === 'a').memo = '甲的版本'; });
  await new Promise(r => setTimeout(r, 5));
  await edit(b, nbId, d => { d.entries.find(e => e.id === 'a').memo = '乙的版本'; });
  await a.sync.syncNow(); await b.sync.syncNow(); await a.sync.syncNow(); await b.sync.syncNow();
  const ma = await memos(a, nbId), mb = await memos(b, nbId);
  assert.deepEqual(ma, mb);
  const vals = Object.values(ma);
  assert.ok(vals.includes('乙的版本') && vals.some(v => v.includes('甲的版本')), JSON.stringify(ma));
  assert.equal(Object.keys(ma).length, 4);
});

test('A 刪除一筆 → B 同步後也消失（墓碑），不會復活', async () => {
  const cloud = makeCloud();
  const { a, nbId } = await firstDevice(cloud);
  const b = await secondDevice(cloud, nbId);
  await edit(a, nbId, d => { d.entries = d.entries.filter(e => e.id !== 'b'); });
  await a.sync.syncNow(); await b.sync.syncNow();
  assert.deepEqual(await memos(b, nbId), { a: 'A1', c: 'C1' });
  await b.sync.syncNow(); await a.sync.syncNow();
  assert.deepEqual(await memos(a, nbId), { a: 'A1', c: 'C1' });
});

test('筆記本改名 / 新增 / 刪除都會同步，刪除會清掉雲端那一列', async () => {
  const cloud = makeCloud();
  const { a, nbId } = await firstDevice(cloud);
  const b = await secondDevice(cloud, nbId);
  await a.vault.renameNotebook(nbId, '新名字');
  const nb2 = await a.vault.addNotebook('第二本');
  await a.sync.syncNow(); await b.sync.syncNow();
  assert.deepEqual(b.vault.notebooks().map(n => n.name), ['新名字', '第二本']);
  await b.vault.deleteNotebook(nbId);
  await b.sync.syncNow();
  assert.ok(!cloud.rows.has('nb:' + nbId));
  await a.sync.syncNow();
  assert.deepEqual(a.vault.notebooks().map(n => n.id), [nb2.id]);
  assert.equal(await a.vault.hasContent(nbId), false);
});

test('搶寫：寫入途中別台先寫了 → 版本號比對失敗後重讀合併再寫，不覆蓋對方', async () => {
  const cloud = makeCloud();
  const { a, nbId } = await firstDevice(cloud);
  const b = await secondDevice(cloud, nbId);
  await edit(a, nbId, d => { d.entries.find(e => e.id === 'a').memo = 'A改'; });
  await edit(b, nbId, d => { d.entries.find(e => e.id === 'c').memo = 'C被B改'; });
  cloud.beforeUpdate = async () => { await b.sync.syncNow(); };   // A 要寫的瞬間，B 搶先寫入
  await a.sync.syncNow();
  assert.equal(cloud.beforeUpdate, null, '搶寫的時機點有被觸發');
  await b.sync.syncNow();
  assert.deepEqual(await memos(a, nbId), { a: 'A改', b: 'B1', c: 'C被B改' });
  assert.deepEqual(await memos(b, nbId), { a: 'A改', b: 'B1', c: 'C被B改' });
});

test('離線：修改留在本機、顯示離線；恢復連線後自動補送', async () => {
  const cloud = makeCloud();
  const { a, nbId } = await firstDevice(cloud);
  cloud.down = true;
  await edit(a, nbId, d => { d.entries.push(entry('z', '離線新增')); });
  await a.sync.syncNow();
  assert.equal(a.last(), 'offline');
  cloud.down = false;
  await a.sync.syncNow();
  assert.equal(a.last(), 'saved');
  const b = await secondDevice(cloud, nbId);
  assert.equal((await memos(b, nbId)).z, '離線新增');
});

test('兩邊都改過、但這台還沒解鎖 → 不亂動，狀態 needunlock；解鎖後自動合併', async () => {
  const cloud = makeCloud();
  const { a, nbId } = await firstDevice(cloud);
  const b = await secondDevice(cloud, nbId);
  await edit(a, nbId, d => { d.entries.find(e => e.id === 'a').memo = 'A改'; });
  await edit(b, nbId, d => { d.entries.find(e => e.id === 'b').memo = 'B改'; });
  b.vault.lock();
  await a.sync.syncNow();
  await b.sync.syncNow();
  assert.equal(b.last(), 'needunlock');
  await b.vault.unlock(PW);
  await b.sync.onUnlocked();
  assert.equal(b.last(), 'saved');
  assert.deepEqual(await memos(b, nbId), { a: 'A改', b: 'B改', c: 'C1' });
  await a.sync.syncNow();
  assert.deepEqual(await memos(a, nbId), { a: 'A改', b: 'B改', c: 'C1' });
});

test('沒解鎖時雲端有更新、本機沒改 → 直接採用（不需要金鑰）', async () => {
  const cloud = makeCloud();
  const { a, nbId } = await firstDevice(cloud);
  const b = await secondDevice(cloud, nbId);
  b.vault.lock();
  await edit(a, nbId, d => { d.entries.find(e => e.id === 'a').memo = 'A改'; });
  await a.sync.syncNow(); await b.sync.syncNow();
  assert.equal(b.last(), 'saved');
  await b.vault.unlock(PW);
  assert.equal((await memos(b, nbId)).a, 'A改');
});

test('兩邊是不同的密碼庫 → 停下來（mismatch），雲端與本機都不動；選「用雲端」後下載', async () => {
  const cloud = makeCloud();
  const { a, nbId } = await firstDevice(cloud);
  const other = await device(cloud);
  await other.vault.create('another-password');
  const nbO = await other.vault.addNotebook('另一個庫');
  const before = JSON.stringify([...cloud.rows]);
  await other.sync.onSignedIn();
  assert.equal(other.last(), 'mismatch');
  assert.equal(JSON.stringify([...cloud.rows]), before);                 // 雲端沒被動到
  assert.deepEqual(other.vault.notebooks().map(n => n.id), [nbO.id]);    // 本機也沒被動到
  await other.sync.useCloud();
  assert.equal(other.last(), 'saved');
  assert.deepEqual(other.vault.notebooks().map(n => n.id), [nbId]);
  await other.vault.unlock(PW);
  assert.equal((await memos(other, nbId)).a, 'A1');
});

test('用本機覆蓋雲端（明確選擇後）', async () => {
  const cloud = makeCloud();
  await firstDevice(cloud);
  const other = await device(cloud);
  await other.vault.create('another-password');
  const nbO = await other.vault.addNotebook('另一個庫');
  await other.sync.onSignedIn();
  assert.equal(other.last(), 'mismatch');
  await other.sync.overwriteCloud();
  assert.equal(other.last(), 'saved');
  assert.ok(cloud.rows.has('vault'));
  assert.equal(JSON.parse(cloud.rows.get('vault').payload).notebooks[0].id, nbO.id);
});

test('改主密碼會同步：另一台用新密碼可以解鎖，內容不用重新加密', async () => {
  const cloud = makeCloud();
  const { a, nbId } = await firstDevice(cloud);
  const b = await secondDevice(cloud, nbId);
  const blobBefore = JSON.stringify([...cloud.rows.get('nb:' + nbId).payload]);
  await a.vault.changePassword(PW, 'brand-new-password');
  await a.sync.syncNow(); await b.sync.syncNow();
  b.vault.lock();
  await assert.rejects(b.vault.unlock(PW));
  await b.vault.unlock('brand-new-password');
  assert.equal((await memos(b, nbId)).a, 'A1');
  assert.equal(JSON.stringify([...cloud.rows.get('nb:' + nbId).payload]), blobBefore);
});

test('匯入桌面版檔案 + 匯出匯入備份', async () => {
  const fs = require('node:fs'), path = require('node:path');
  const FIX = path.join(__dirname, '..', 'fixtures', 'compat');
  const exp = JSON.parse(fs.readFileSync(path.join(FIX, 'expect.json'), 'utf8'));
  const store = new MemoryStore(), v = await Vault.open(store);
  await v.importFiles(fs.readFileSync(path.join(FIX, 'vault.json'), 'utf8'),
    { [exp.notebook.id]: new Uint8Array(fs.readFileSync(path.join(FIX, `nb_${exp.notebook.id}.dat`))) });
  assert.ok(v.isSetup);
  await v.unlock(exp.password);                     // 桌面版建立的密碼庫（真實 scrypt 參數）
  const content = await v.loadNotebook(exp.notebook.id);
  assert.equal(content.entries[0].url, 'https://mail.google.com.tw/inbox');
  const bundle = await v.exportBundle();
  const v2 = await Vault.open(new MemoryStore());
  await v2.importBundle(bundle);
  await v2.unlock(exp.password);
  assert.deepEqual((await v2.loadNotebook(exp.notebook.id)).entries.map(e => e.id), ['e1', 'e2']);
});

test('隱藏旗標與行程表系統筆記本（獨立行程）會同步到另一台', async () => {
  const cloud = makeCloud();
  const { a, nbId } = await firstDevice(cloud);
  const b = await secondDevice(cloud, nbId);
  await a.vault.setNotebooksHidden([nbId], true);
  const s = await a.vault.scheduleNotebook(true), d = await a.vault.loadNotebook(s.id);
  d.entries.push({ id: 'ev1', kind: 'event', text: '獨立行程', date: '2026-12-10', start: '', end: '', note: '', done: false, added: 1, url: '' });
  await a.vault.saveNotebook(s.id, d);
  await a.sync.syncNow(); await b.sync.syncNow();
  assert.deepEqual(b.vault.notebooks().map(n => n.id), []);
  assert.deepEqual(b.vault.notebooks({ includeHidden: true }).map(n => n.id), [nbId]);
  assert.deepEqual((await b.vault.loadNotebook(s.id)).entries.map(e => e.id), ['ev1']);
  await b.vault.setNotebooksHidden([nbId], false);
  await b.sync.syncNow(); await a.sync.syncNow();
  assert.deepEqual(a.vault.notebooks().map(n => n.id), [nbId]);
});
