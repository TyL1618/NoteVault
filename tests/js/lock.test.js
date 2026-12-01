// 快速解鎖（PIN 部分；指紋要真的 WebAuthn 裝置，無法在 Node 測）＋ Vault 的 DEK 匯出 / 還原解鎖
const test = require('node:test');
const assert = require('node:assert/strict');
const C = require('../../docs/nvcrypto.js');
const { Vault, MemoryStore, VaultError } = require('../../docs/nvvault.js');
const { createQuickLock, BadPin, TooManyFails } = require('../../docs/nvlock.js');

C.KDF.n = 1024;
const mem = () => { const m = new Map(); return { getItem: k => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: k => m.delete(k), _m: m }; };
const mk = (storage) => createQuickLock({ storage: storage || mem(), rpId: 'example.test', pinIter: 1000 });
const dek = () => C.getRandom(32);

test('PIN：設定後用同一組可還原出 DEK', async () => {
  const q = mk(), d = dek();
  assert.deepEqual(q.status('v1'), { bio: false, pin: false, enrolled: false, optOut: false });
  await q.enrollPin('123456', d, 'v1');
  assert.equal(q.status('v1').pin, true);
  assert.equal(q.status('v1').enrolled, true);
  assert.deepEqual(await q.unlockPin('123456', 'v1'), d);
});

test('PIN：只接受 6 位數字', async () => {
  const q = mk();
  for (const bad of ['12345', '1234567', 'abcdef', '12 456', '']) await assert.rejects(q.enrollPin(bad, dek(), 'v1'));
  assert.equal(q.isValidPin('000000'), true);
  assert.equal(q.isValidPin('00000'), false);
});

test('PIN：錯誤會回報剩餘次數，答對後歸零', async () => {
  const q = mk(), d = dek();
  await q.enrollPin('123456', d, 'v1');
  await assert.rejects(q.unlockPin('000000', 'v1'), e => e instanceof BadPin && e.left === 9);
  await assert.rejects(q.unlockPin('111111', 'v1'), e => e instanceof BadPin && e.left === 8);
  assert.deepEqual(await q.unlockPin('123456', 'v1'), d);
  await assert.rejects(q.unlockPin('000000', 'v1'), e => e instanceof BadPin && e.left === 9);   // 已歸零
});

test('PIN：連續錯 10 次會清掉快速解鎖（連正確的 PIN 也不能用了）', async () => {
  const st = mem(), q = mk(st), d = dek();
  await q.enrollPin('123456', d, 'v1');
  for (let i = 1; i < 10; i++) await assert.rejects(q.unlockPin('000000', 'v1'), BadPin);
  await assert.rejects(q.unlockPin('000000', 'v1'), TooManyFails);
  assert.equal(q.status('v1').enrolled, false);
  assert.equal(st._m.size, 0);
  await assert.rejects(q.unlockPin('123456', 'v1'));
});

test('包裝綁定 vault_id：換了密碼庫就失效，也不能拿去解別的密碼庫', async () => {
  const st = mem(), q = mk(st), d = dek();
  await q.enrollPin('123456', d, 'v1');
  assert.equal(q.status('v2').enrolled, false);                          // 密碼庫換了
  await assert.rejects(q.unlockPin('123456', 'v2'));
  const l = JSON.parse(st.getItem('notevault.lock')); l.vid = 'v2'; st.setItem('notevault.lock', JSON.stringify(l));   // 竄改 vid
  await assert.rejects(q.unlockPin('123456', 'v2'), BadPin);             // AAD 不符，解不開
});

test('儲存的內容裡沒有明文 DEK 也沒有 PIN', async () => {
  const st = mem(), q = mk(st), d = dek();
  await q.enrollPin('654321', d, 'v1');
  const raw = st.getItem('notevault.lock');
  assert.ok(!raw.includes(C.b64e(d)));
  assert.ok(!raw.includes('654321'));
});

test('移除 PIN / 略過 / 清除', async () => {
  const st = mem(), q = mk(st);
  await q.enrollPin('123456', dek(), 'v1');
  q.removePin('v1');
  assert.equal(st._m.size, 0);                                          // 沒有指紋也沒有略過標記 → 整筆刪掉
  q.setOptOut('v1');
  assert.equal(q.status('v1').optOut, true);
  assert.equal(q.status('v1').enrolled, false);
  await q.enrollPin('123456', dek(), 'v1');                              // 重新設定會取消「略過」
  assert.equal(q.status('v1').optOut, false);
  q.clear();
  assert.equal(st._m.size, 0);
});

test('Vault：exportDek / unlockWithDek 可以不用主密碼解鎖，並讀得到原本的資料', async () => {
  const store = new MemoryStore(), v = await Vault.open(store);
  await v.create('pass-1234');
  const nb = await v.addNotebook('A');
  await v.saveNotebook(nb.id, { version: 1, entries: [{ id: 'e1', url: 'a.com', memo: 'm', user: '', pw: '' }], notes: 'hi', sort: 'asc' });
  const d = v.exportDek();
  v.lock();
  assert.throws(() => v.exportDek());                                    // 鎖定時拿不到
  const v2 = await Vault.open(store);                                    // 模擬重新開啟 App
  assert.equal(v2.unlocked, false);
  v2.unlockWithDek(d);
  assert.equal(v2.unlocked, true);
  assert.equal((await v2.loadNotebook(nb.id)).entries[0].url, 'a.com');
  assert.ok(v2.vaultId && v2.vaultId === v.vaultId);
});

test('Vault：unlockWithDek 拒絕長度不對的金鑰', async () => {
  const v = await Vault.open(new MemoryStore());
  assert.throws(() => v.unlockWithDek(new Uint8Array(32)), VaultError);   // 還沒設定密碼庫
  await v.create('pass-1234'); v.lock();
  assert.throws(() => v.unlockWithDek(new Uint8Array(16)), VaultError);
  assert.throws(() => v.unlockWithDek('x'), VaultError);
});

test('改主密碼後，既有的快速解鎖（DEK 包裝）仍然有效', async () => {
  const store = new MemoryStore(), v = await Vault.open(store), q = mk();
  await v.create('pass-1234');
  await q.enrollPin('123456', v.exportDek(), v.vaultId);
  await v.changePassword('pass-1234', 'new-pass-5678'); v.lock();
  v.unlockWithDek(await q.unlockPin('123456', v.vaultId));
  assert.equal(v.unlocked, true);
});
