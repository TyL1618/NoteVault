/* NoteVault · 加密原語（純邏輯，不碰 DOM；Node 與瀏覽器共用，只用 Web Crypto，零外部套件）
 *
 * 和桌面版 vault.py 位元相容：
 *   - KDF：scrypt（Web Crypto 沒有 scrypt，這裡自己實作；salsa20/8 + blockmix + romix，PBKDF2-SHA256 用 Web Crypto）
 *   - AES-256-GCM，12 byte nonce；DEK 包裝的 AAD = "nv-dek-pw" / "nv-dek-rec"；筆記本密文 = "NV1" + nonce + ct，AAD = 筆記本 id
 *   - 救援碼：160 bit 隨機 → base32，每 4 字一組
 */
(function (root) {
  'use strict';
  const subtle = (root.crypto && root.crypto.subtle) || (typeof require !== 'undefined' ? require('node:crypto').webcrypto.subtle : null);
  const getRandom = n => {
    const a = new Uint8Array(n);
    (root.crypto || require('node:crypto').webcrypto).getRandomValues(a);
    return a;
  };
  const enc = new TextEncoder(), dec = new TextDecoder();

  /* ───────── base64 ───────── */
  function b64e(bytes) {
    let s = '';
    for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    return btoa(s);
  }
  function b64d(str) {
    const s = atob(str), out = new Uint8Array(s.length);
    for (let i = 0; i < s.length; i++) out[i] = s.charCodeAt(i);
    return out;
  }

  /* ───────── scrypt ───────── */
  const X = new Uint32Array(16);
  const R = (a, b) => (a << b) | (a >>> (32 - b));
  function salsa8(B, bi) {
    for (let i = 0; i < 16; i++) X[i] = B[bi + i];
    for (let i = 0; i < 8; i += 2) {
      X[4] ^= R(X[0] + X[12], 7); X[8] ^= R(X[4] + X[0], 9); X[12] ^= R(X[8] + X[4], 13); X[0] ^= R(X[12] + X[8], 18);
      X[9] ^= R(X[5] + X[1], 7); X[13] ^= R(X[9] + X[5], 9); X[1] ^= R(X[13] + X[9], 13); X[5] ^= R(X[1] + X[13], 18);
      X[14] ^= R(X[10] + X[6], 7); X[2] ^= R(X[14] + X[10], 9); X[6] ^= R(X[2] + X[14], 13); X[10] ^= R(X[6] + X[2], 18);
      X[3] ^= R(X[15] + X[11], 7); X[7] ^= R(X[3] + X[15], 9); X[11] ^= R(X[7] + X[3], 13); X[15] ^= R(X[11] + X[7], 18);
      X[1] ^= R(X[0] + X[3], 7); X[2] ^= R(X[1] + X[0], 9); X[3] ^= R(X[2] + X[1], 13); X[0] ^= R(X[3] + X[2], 18);
      X[6] ^= R(X[5] + X[4], 7); X[7] ^= R(X[6] + X[5], 9); X[4] ^= R(X[7] + X[6], 13); X[5] ^= R(X[4] + X[7], 18);
      X[11] ^= R(X[10] + X[9], 7); X[8] ^= R(X[11] + X[10], 9); X[9] ^= R(X[8] + X[11], 13); X[10] ^= R(X[9] + X[8], 18);
      X[12] ^= R(X[15] + X[14], 7); X[13] ^= R(X[12] + X[15], 9); X[14] ^= R(X[13] + X[12], 13); X[15] ^= R(X[14] + X[13], 18);
    }
    for (let i = 0; i < 16; i++) B[bi + i] = B[bi + i] + X[i];
  }
  function blockmix(B, Y, r) {            // B、Y 都是 32*r 個 word；結果寫回 B
    const T = new Uint32Array(16);
    for (let i = 0; i < 16; i++) T[i] = B[(2 * r - 1) * 16 + i];
    for (let i = 0; i < 2 * r; i++) {
      for (let k = 0; k < 16; k++) T[k] ^= B[i * 16 + k];
      for (let k = 0; k < 16; k++) Y[i * 16 + k] = T[k];
      salsa8(Y, i * 16);
      for (let k = 0; k < 16; k++) T[k] = Y[i * 16 + k];
    }
    for (let i = 0; i < r; i++) {
      for (let k = 0; k < 16; k++) { B[i * 16 + k] = Y[(2 * i) * 16 + k]; B[(i + r) * 16 + k] = Y[(2 * i + 1) * 16 + k]; }
    }
  }
  async function pbkdf2(pw, salt, iter, len) {
    const key = await subtle.importKey('raw', pw, 'PBKDF2', false, ['deriveBits']);
    return new Uint8Array(await subtle.deriveBits({ name: 'PBKDF2', hash: 'SHA-256', salt, iterations: iter }, key, len * 8));
  }
  /** scrypt(password, salt, N, r, p) → dkLen bytes。每處理一點進度就讓出事件迴圈，介面不會卡死。 */
  async function scrypt(password, salt, N, r, p, dkLen) {
    dkLen = dkLen || 32;
    const B = await pbkdf2(password, salt, 1, p * 128 * r);
    const words = 32 * r;
    const V = new Uint32Array(words * N), Y = new Uint32Array(words), Xw = new Uint32Array(words);
    for (let pi = 0; pi < p; pi++) {
      const off = pi * 128 * r;
      for (let i = 0; i < words; i++) {
        const o = off + i * 4;
        Xw[i] = B[o] | (B[o + 1] << 8) | (B[o + 2] << 16) | (B[o + 3] << 24);
      }
      const slice = Math.max(1, N >> 4);
      for (let i = 0; i < N; i++) {
        V.set(Xw, i * words);
        blockmix(Xw, Y, r);
        if ((i + 1) % slice === 0) await new Promise(res => setTimeout(res, 0));
      }
      for (let i = 0; i < N; i++) {
        const j = Xw[(2 * r - 1) * 16] & (N - 1);
        const vo = j * words;
        for (let k = 0; k < words; k++) Xw[k] ^= V[vo + k];
        blockmix(Xw, Y, r);
        if ((i + 1) % slice === 0) await new Promise(res => setTimeout(res, 0));
      }
      for (let i = 0; i < words; i++) {
        const o = off + i * 4, v = Xw[i];
        B[o] = v & 255; B[o + 1] = (v >>> 8) & 255; B[o + 2] = (v >>> 16) & 255; B[o + 3] = (v >>> 24) & 255;
      }
    }
    return pbkdf2(password, B, 1, dkLen);
  }

  /* ───────── AES-GCM ───────── */
  async function aesKey(raw) { return subtle.importKey('raw', raw, 'AES-GCM', false, ['encrypt', 'decrypt']); }
  async function aesEncrypt(rawKey, plain, aad) {
    const nonce = getRandom(12);
    const ct = new Uint8Array(await subtle.encrypt({ name: 'AES-GCM', iv: nonce, additionalData: aad, tagLength: 128 }, await aesKey(rawKey), plain));
    return { nonce, ct };
  }
  async function aesDecrypt(rawKey, nonce, ct, aad) {      // 認證失敗會 throw
    return new Uint8Array(await subtle.decrypt({ name: 'AES-GCM', iv: nonce, additionalData: aad, tagLength: 128 }, await aesKey(rawKey), ct));
  }

  /* ───────── 救援碼 ───────── */
  const B32 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567';
  function generateRecoveryKey() {
    const raw = getRandom(20);
    let bits = 0, val = 0, out = '';
    for (const b of raw) { val = (val << 8) | b; bits += 8; while (bits >= 5) { out += B32[(val >>> (bits - 5)) & 31]; bits -= 5; } }
    return out.match(/.{4}/g).join('-');
  }
  const normalizeRecoveryKey = t => String(t).toUpperCase().replace(/[^A-Z0-9]/g, '');

  const api = {
    subtle, getRandom, enc, dec, b64e, b64d, scrypt, pbkdf2, aesEncrypt, aesDecrypt,
    generateRecoveryKey, normalizeRecoveryKey,
    KDF: { n: 1 << 15, r: 8, p: 1 }, BLOB_MAGIC: [0x4e, 0x56, 0x31],
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.NVCrypto = api;
})(typeof window !== 'undefined' ? window : globalThis);
