// 加密原語：JS scrypt 必須和 Python hashlib.scrypt 完全一致；桌面版寫出的檔案 JS 要解得開
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const C = require('../../docs/nvcrypto.js');

const FIX = path.join(__dirname, '..', 'fixtures', 'compat');
const hex = h => Uint8Array.from(Buffer.from(h, 'hex'));
const toHex = u => Buffer.from(u).toString('hex');

test('scrypt 與 Python hashlib.scrypt 一致（含真實參數 N=32768）', async () => {
  const vectors = JSON.parse(fs.readFileSync(path.join(FIX, 'scrypt_vectors.json'), 'utf8'));
  for (const v of vectors) {
    const dk = await C.scrypt(hex(v.pw), hex(v.salt), v.n, v.r, v.p, 32);
    assert.equal(toHex(dk), v.dk, `N=${v.n} r=${v.r} p=${v.p}`);
  }
});

test('解開桌面版建立的 vault.json + nb_*.dat（密碼、救援碼都能開）', async () => {
  const exp = JSON.parse(fs.readFileSync(path.join(FIX, 'expect.json'), 'utf8'));
  const idx = JSON.parse(fs.readFileSync(path.join(FIX, 'vault.json'), 'utf8'));
  const nbId = exp.notebook.id;

  async function unwrap(kdf, secret, wrap, aad) {
    const key = await C.scrypt(secret, C.b64d(kdf.salt), kdf.n, kdf.r, kdf.p, 32);
    return C.aesDecrypt(key, C.b64d(wrap.nonce), C.b64d(wrap.ct), C.enc.encode(aad));
  }
  const dekPw = await unwrap(idx.pw_kdf, C.enc.encode(exp.password), idx.pw_wrap, 'nv-dek-pw');
  const dekRec = await unwrap(idx.rec_kdf, C.enc.encode(C.normalizeRecoveryKey(exp.recovery)), idx.rec_wrap, 'nv-dek-rec');
  assert.equal(toHex(dekPw), toHex(dekRec));
  assert.equal(dekPw.length, 32);

  const blob = new Uint8Array(fs.readFileSync(path.join(FIX, `nb_${nbId}.dat`)));
  assert.deepEqual([...blob.subarray(0, 3)], C.BLOB_MAGIC);
  const plain = await C.aesDecrypt(dekPw, blob.subarray(3, 15), blob.subarray(15), C.enc.encode(nbId));
  assert.deepEqual(JSON.parse(C.dec.decode(plain)), exp.content);
});

test('錯的密碼解不開（GCM 驗證失敗）', async () => {
  const idx = JSON.parse(fs.readFileSync(path.join(FIX, 'vault.json'), 'utf8'));
  const key = await C.scrypt(C.enc.encode('wrong'), C.b64d(idx.pw_kdf.salt), idx.pw_kdf.n, idx.pw_kdf.r, idx.pw_kdf.p, 32);
  await assert.rejects(C.aesDecrypt(key, C.b64d(idx.pw_wrap.nonce), C.b64d(idx.pw_wrap.ct), C.enc.encode('nv-dek-pw')));
});

test('救援碼格式：8 組 x 4 字，英數大寫', () => {
  const k = C.generateRecoveryKey();
  assert.match(k, /^([A-Z2-7]{4}-){7}[A-Z2-7]{4}$/);
  assert.notEqual(k, C.generateRecoveryKey());
  assert.equal(C.normalizeRecoveryKey('abcd-efgh 2345'), 'ABCDEFGH2345');
});

test('base64 往返（含大陣列、非 ASCII bytes）', () => {
  const a = new Uint8Array(100000).map((_, i) => (i * 31) & 255);
  assert.deepEqual(C.b64d(C.b64e(a)), a);
});
