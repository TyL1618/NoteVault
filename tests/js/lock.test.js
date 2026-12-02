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

/* ── 指紋：用假的 navigator.credentials 測 PRF 路徑與「不支援 PRF → 相容模式」的退路 ── */
function fakeWebAuthn({ prfEnabled, prfResults, cancelGet }) {
  const calls = { create: 0, get: 0, getExt: [], createOpts: null };
  const navigatorFake = { credentials: {
    async create(opts) { calls.create++; calls.createOpts = opts.publicKey; return { rawId: new Uint8Array([1, 2, 3, 4]).buffer, getClientExtensionResults: () => (prfEnabled ? { prf: { enabled: true } } : {}) }; },
    async get(opts) {
      calls.get++; calls.getExt.push(!!(opts.publicKey.extensions && opts.publicKey.extensions.prf));
      if (cancelGet) { const e = new Error('cancelled'); e.name = 'NotAllowedError'; throw e; }
      return { getClientExtensionResults: () => (prfResults ? { prf: { results: { first: new Uint8Array(32).fill(7).buffer } } } : {}) };
    } } };
  Object.defineProperty(globalThis, 'navigator', { value: navigatorFake, configurable: true, writable: true });
  return calls;
}
const memKeys = () => { const m = new Map(); return { get: async k => m.get(k), set: async (k, v) => { m.set(k, v); }, del: async k => { m.delete(k); }, _m: m }; };

test('指紋 PRF 路徑：支援 PRF 時包的是 PRF 輸出，解鎖還原 DEK（mode = prf）', async () => {
  const calls = fakeWebAuthn({ prfEnabled: true, prfResults: true });
  const q = createQuickLock({ storage: mem(), rpId: 'example.test', keyStore: memKeys() }), d = dek();
  assert.equal(await q.enrollBio(d, 'v1', 'me'), 'prf');
  assert.equal(q.status('v1').bioMode, 'prf');
  assert.deepEqual(await q.unlockBio('v1'), d);
  assert.ok(calls.getExt.every(Boolean));
});

test('指紋建立參數要和 VaultMe 一致（residentKey preferred、platform、UV required、PRF），但 user.id 不同才不會蓋掉它的憑證', async () => {
  const calls = fakeWebAuthn({ prfEnabled: true, prfResults: true });
  const q = createQuickLock({ storage: mem(), rpId: 'example.test', keyStore: memKeys() });
  await q.enrollBio(dek(), 'vault-abc', 'me@example.com');
  const pk = calls.createOpts, sel = pk.authenticatorSelection;
  assert.equal(sel.residentKey, 'preferred', 'discouraged 會讓 Android 走不支援 PRF 的認證器');
  assert.equal(sel.authenticatorAttachment, 'platform');
  assert.equal(sel.userVerification, 'required');
  assert.deepEqual(pk.extensions, { prf: {} });
  assert.equal(pk.rp.id, 'example.test');
  assert.equal(Buffer.from(pk.user.id).toString(), 'notevault:vault-abc');    // 不是 VaultMe 用的 email / uuid
});

test('指紋相容模式：不支援 PRF（create 沒回 prf）也能設定，解鎖要通過 WebAuthn，且 DEK 不以明文存放', async () => {
  const calls = fakeWebAuthn({ prfEnabled: false, prfResults: false });
  const storage = mem(), ks = memKeys();
  const q = createQuickLock({ storage, rpId: 'example.test', keyStore: ks }), d = dek();
  assert.equal(await q.enrollBio(d, 'v1', 'me'), 'gate');
  assert.equal(q.status('v1').bioMode, 'gate');
  assert.equal(calls.create, 1);
  const raw = storage.getItem('notevault.lock');
  assert.ok(!raw.includes(Buffer.from(d).toString('base64')), 'localStorage 裡不能有明文 DEK');
  assert.ok(ks._m.has('gate:v1') && ks._m.get('gate:v1').extractable === false, '裝置金鑰必須是不可匯出的');
  const before = calls.get;
  assert.deepEqual(await q.unlockBio('v1'), d);
  assert.equal(calls.get, before + 1, '解鎖時有呼叫 WebAuthn 驗證');
});

test('指紋相容模式：PRF 宣稱支援但實際拿不到輸出，也退到相容模式', async () => {
  fakeWebAuthn({ prfEnabled: true, prfResults: false });
  const q = createQuickLock({ storage: mem(), rpId: 'example.test', keyStore: memKeys() }), d = dek();
  assert.equal(await q.enrollBio(d, 'v1', 'me'), 'gate');
  assert.deepEqual(await q.unlockBio('v1'), d);
});

test('指紋相容模式：使用者取消驗證就不解鎖；裝置金鑰不見了會明確報錯；換密碼庫 / clear 會刪掉裝置金鑰', async () => {
  fakeWebAuthn({ prfEnabled: false, prfResults: false });
  const ks = memKeys(), q = createQuickLock({ storage: mem(), rpId: 'example.test', keyStore: ks }), d = dek();
  await q.enrollBio(d, 'v1', 'me');
  fakeWebAuthn({ prfEnabled: false, prfResults: false, cancelGet: true });
  await assert.rejects(q.unlockBio('v1'), /cancelled/);
  fakeWebAuthn({ prfEnabled: false, prfResults: false });
  await ks.del('gate:v1');
  await assert.rejects(q.unlockBio('v1'), /解鎖金鑰不見了/);
  await q.enrollBio(d, 'v1', 'me');
  q.clear();
  await new Promise(r => setTimeout(r, 5));
  assert.ok(!ks._m.has('gate:v1'));
});

test('指紋：使用者取消設定（create 丟 NotAllowedError）要往外丟，不能偷偷退到相容模式', async () => {
  Object.defineProperty(globalThis, 'navigator', { configurable: true, writable: true, value: { credentials: {
    async create() { const e = new Error('no'); e.name = 'NotAllowedError'; throw e; } } } });
  const q = createQuickLock({ storage: mem(), rpId: 'example.test', keyStore: memKeys() });
  await assert.rejects(q.enrollBio(dek(), 'v1', 'me'), { name: 'NotAllowedError' });
  assert.equal(q.status('v1').bio, false);
});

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
