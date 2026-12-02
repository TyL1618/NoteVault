/* NoteVault · 快速解鎖（指紋 / Face ID + 6 位數備援 PIN）
 *
 * 做法同 VaultMe，但包的是「DEK（資料金鑰）」而不是主密碼：
 *   - 指紋：WebAuthn PRF 擴充。通過生物辨識才會拿到 32 byte 的 PRF 輸出，用它 AES-GCM 包 DEK；PRF 輸出本身不落地。
 *     不支援 PRF 的裝置（很多 Android）退到「相容模式（gate）」：WebAuthn 驗證指紋只當開鎖門檻，DEK 用一把不可匯出的
 *     裝置金鑰（IndexedDB 裡的 CryptoKey）包起來。比 PRF 弱（能在該瀏覽器執行 JS 的人不用指紋也能解），但金鑰讀不出來、帶不走。
 *   - PIN：PBKDF2(310k 次) 衍生金鑰 AES-GCM 包 DEK。連續錯 10 次就清掉快速解鎖，只能改用主密碼。
 *   - 包裝的 AAD 綁定 vault_id：密碼庫被換掉（改用雲端的、清除重來）後舊的包裝自動失效。
 *   - 包 DEK 比包主密碼好：DEK 外洩不會連帶洩漏使用者在別處可能重複使用的主密碼，改主密碼也不用重新設定快速解鎖。
 * 資料放 localStorage（只有密文包裝）；沒有網路也能用。Node 與瀏覽器共用（WebAuthn 部分只在瀏覽器執行）。
 */
(function (root) {
  'use strict';
  const C = root.NVCrypto || require('./nvcrypto.js');

  const PIN_ITER = 310000, MAX_PIN_FAILS = 10, PIN_RE = /^\d{6}$/;
  class BadPin extends Error { constructor(left) { super('PIN 錯誤'); this.name = 'BadPin'; this.left = left; } }
  class TooManyFails extends Error { constructor() { super('PIN 錯誤次數過多'); this.name = 'TooManyFails'; } }
  class NoPrf extends Error { constructor() { super('這台裝置或瀏覽器不支援指紋解鎖（需要 WebAuthn PRF）'); this.name = 'NoPrf'; } }

  /** o = { storage: {getItem,setItem,removeItem}, key?, rpId?, pinIter? }（rpId 預設是目前網站的 hostname） */
  function createQuickLock(o) {
    const storage = o.storage, key = o.key || 'notevault.lock', pinIter = o.pinIter || PIN_ITER;
    const rp = () => ({ name: 'NoteVault', id: o.rpId || root.location.hostname });
    const get = () => { try { return JSON.parse(storage.getItem(key) || 'null'); } catch (e) { return null; } };
    const put = v => storage.setItem(key, JSON.stringify(v));
    const forVault = vid => { const l = get(); return l && l.vid === vid ? l : { vid }; };
    const aad = vid => C.enc.encode('nv-quick:' + vid);
    const wrap = async (k, dek, vid) => { const w = await C.aesEncrypt(k, dek, aad(vid)); return { nonce: C.b64e(w.nonce), ct: C.b64e(w.ct) }; };
    const unwrap = (k, w, vid) => C.aesDecrypt(k, C.b64d(w.nonce), C.b64d(w.ct), aad(vid));

    // 相容模式的裝置金鑰（不可匯出的 CryptoKey）存在 IndexedDB；測試時可用 o.keyStore 注入
    const keyStore = () => o.keyStore || (root.NVCloud && root.indexedDB ? (o.keyStore = root.NVCloud.idbStore('notevault-lock')) : null);
    const gateKeyName = vid => 'gate:' + vid;
    const dropGateKey = async vid => { const ks = keyStore(); if (ks && vid) { try { await ks.del(gateKeyName(vid)); } catch (e) { /* ignore */ } } };

    async function prfGet(credId, prfSalt) {
      const a = await navigator.credentials.get({ publicKey: {
        challenge: C.getRandom(32), allowCredentials: [{ type: 'public-key', id: credId }],
        userVerification: 'required', rpId: rp().id, timeout: 60000,
        extensions: { prf: { eval: { first: prfSalt } } } } });
      const r = a.getClientExtensionResults();
      if (!r.prf || !r.prf.results || !r.prf.results.first) throw new NoPrf();
      return new Uint8Array(r.prf.results.first);
    }

    return {
      /** 這個密碼庫目前有哪些快速解鎖方式 */
      status(vid) {
        const l = get();
        if (!l || l.vid !== vid) return { bio: false, pin: false, enrolled: false, optOut: false };
        const st = { bio: !!l.cred, pin: !!l.pin, enrolled: !!(l.cred || l.pin), optOut: !!l.optOut };
        if (l.cred) st.bioMode = l.cred.mode === 'gate' ? 'gate' : 'prf';
        return st;
      },
      async platformAuthAvailable() {
        try { return !!(root.PublicKeyCredential && await root.PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable()); }
        catch (e) { return false; }
      },
      isValidPin: p => PIN_RE.test(String(p)),

      async enrollPin(pin, dek, vid) {
        if (!PIN_RE.test(String(pin))) throw new Error('PIN 必須是 6 位數字');
        const salt = C.getRandom(16), k = await C.pbkdf2(C.enc.encode(pin), salt, pinIter, 32);
        const l = forVault(vid);
        l.pin = Object.assign({ salt: C.b64e(salt), iter: pinIter }, await wrap(k, dek, vid));
        l.fails = 0; delete l.optOut; put(l);
      },
      /** 回傳 DEK；錯誤丟 BadPin（帶剩餘次數）或 TooManyFails（已清除快速解鎖） */
      async unlockPin(pin, vid) {
        const l = get();
        if (!l || l.vid !== vid || !l.pin) throw new Error('沒有設定 PIN');
        try {
          const k = await C.pbkdf2(C.enc.encode(String(pin)), C.b64d(l.pin.salt), l.pin.iter || PIN_ITER, 32);
          const dek = await unwrap(k, l.pin, vid);
          if (l.fails) { l.fails = 0; put(l); }
          return dek;
        } catch (e) {
          l.fails = (l.fails || 0) + 1;
          if (l.fails >= MAX_PIN_FAILS) { storage.removeItem(key); throw new TooManyFails(); }
          put(l); throw new BadPin(MAX_PIN_FAILS - l.fails);
        }
      },

      /** 設定指紋。回傳 'prf'（硬體綁定，最安全）或 'gate'（相容模式：這台不支援 PRF 時的退路，見檔案開頭說明）。 */
      async enrollBio(dek, vid, userName) {
        const cred = await navigator.credentials.create({ publicKey: {
          challenge: C.getRandom(32), rp: rp(),
          // user.id 刻意與 VaultMe 等同網域的其他專案不同（同 rpId + 同 user.id 才會互相覆蓋），所以不會蓋掉它們的指紋憑證。
          // residentKey 必須和 VaultMe 一樣是 'preferred'：Android Chrome 只有「可探索憑證（passkey，存在 Google 密碼管理員）」
          // 才支援 PRF；v0.3.0 寫成 'discouraged' 會走到不支援 PRF 的螢幕鎖認證器，導致「不支援 PRF」（VaultMe 同一支手機卻能用）。
          user: { id: C.enc.encode('notevault:' + vid), name: userName || 'notevault', displayName: 'NoteVault' },
          pubKeyCredParams: [{ type: 'public-key', alg: -7 }, { type: 'public-key', alg: -257 }],
          authenticatorSelection: { authenticatorAttachment: 'platform', userVerification: 'required', residentKey: 'preferred' },
          timeout: 60000, attestation: 'none', extensions: { prf: {} } } });
        const ext = cred.getClientExtensionResults();
        const credId = new Uint8Array(cred.rawId), prfSalt = C.getRandom(32);
        let k = null;
        if (ext.prf && ext.prf.enabled) {
          try { k = await prfGet(credId, prfSalt); }                  // 再驗證一次指紋，順便確認真的拿得到 PRF 輸出
          catch (e) { if (!(e instanceof NoPrf)) throw e; }           // 使用者取消 / 其他錯誤照常往外丟；只有「沒有 PRF 輸出」才退到相容模式
        }
        const l = forVault(vid);
        if (k) {
          l.cred = Object.assign({ id: C.b64e(credId), salt: C.b64e(prfSalt) }, await wrap(k, dek, vid));
          await dropGateKey(l.vid);
          delete l.optOut; put(l);
          return 'prf';
        }
        // 相容模式：不支援 PRF（很多 Android 手機 / 瀏覽器）。指紋只當「開鎖門檻」，DEK 用一把「不可匯出」的裝置金鑰包起來
        // （存在這支手機瀏覽器的 IndexedDB，JS 只能拿來加解密、讀不出原始金鑰），做法等同 VaultMe 但更不容易被複製走。
        const ks = keyStore(); if (!ks) throw new NoPrf();
        const gk = await C.subtle.generateKey({ name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt']);
        const nonce = C.getRandom(12);
        const ct = new Uint8Array(await C.subtle.encrypt({ name: 'AES-GCM', iv: nonce, additionalData: aad(vid) }, gk, dek));
        await ks.set(gateKeyName(vid), gk);
        l.cred = { id: C.b64e(credId), mode: 'gate', nonce: C.b64e(nonce), ct: C.b64e(ct) };
        delete l.optOut; put(l);
        return 'gate';
      },
      async unlockBio(vid) {
        const l = get();
        if (!l || l.vid !== vid || !l.cred) throw new Error('沒有設定指紋');
        if (l.cred.mode === 'gate') {
          await navigator.credentials.get({ publicKey: {            // 通過生物辨識（userVerification: required）才繼續
            challenge: C.getRandom(32), allowCredentials: [{ type: 'public-key', id: C.b64d(l.cred.id) }],
            userVerification: 'required', rpId: rp().id, timeout: 60000 } });
          const ks = keyStore(), gk = ks && await ks.get(gateKeyName(vid));
          if (!gk) throw new Error('這支手機上的解鎖金鑰不見了（瀏覽器清除過資料？），請用主密碼解鎖後重新設定');
          return new Uint8Array(await C.subtle.decrypt({ name: 'AES-GCM', iv: C.b64d(l.cred.nonce), additionalData: aad(vid) }, gk, C.b64d(l.cred.ct)));
        }
        const k = await prfGet(C.b64d(l.cred.id), C.b64d(l.cred.salt));
        return unwrap(k, l.cred, vid);
      },

      removePin(vid) { const l = get(); if (l && l.vid === vid) { delete l.pin; l.cred || l.optOut ? put(l) : storage.removeItem(key); } },
      setOptOut(vid) { const l = forVault(vid); l.optOut = true; put(l); },
      clear() { const l = get(); storage.removeItem(key); if (l && l.vid) dropGateKey(l.vid); },
    };
  }

  const api = { createQuickLock, BadPin, TooManyFails, NoPrf, MAX_PIN_FAILS };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.NVLock = api;
})(typeof window !== 'undefined' ? window : globalThis);
