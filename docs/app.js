/* NoteVault PWA · 介面與串接（加密 / 合併 / 同步的邏輯都在 nv*.js，這裡只管畫面與事件） */
(function () {
  'use strict';
  const { Vault, notebookColor, PALETTE, VaultError, WrongPassword } = window.NVVault;
  const U = window.NVUrl, C = window.NVCrypto, NI = window.NVItems, NS = window.NVSched;
  const APP_VERSION = '0.6.0';

  /* ───────── Supabase（與 WealthMatrix / VaultMe / WorkPulse 同一個專案；公開金鑰，資料靠 RLS 保護） ───────── */
  const SB_URL = 'https://glbvqhfjqjsnboqkvgjg.supabase.co';
  const SB_KEY = 'sb_publishable_mulz7CNmTKYZERhXTIggLQ_yTU4yQQ8';
  const TABLE = 'notevault';

  const $ = s => document.querySelector(s);
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const lsGet = (k, d) => { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } };
  const lsSet = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* 無痕模式等 */ } };

  /* ───────── 多帳號：每個雲端帳號各自一份本機密碼庫（名稱空間見 nvprofiles.js；預設帳號沿用舊名稱） ───────── */
  const lsRaw = { getItem(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }, setItem(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* 無痕模式等 */ } }, removeItem(k) { try { localStorage.removeItem(k); } catch (e) { /* ignore */ } } };
  const REG = window.NVProfiles.createRegistry(lsRaw);
  const NAMES = REG.names(REG.active());

  const S = {
    vault: null, sync: null, sb: null, user: null, quick: null,
    nbId: null, data: null, agenda: false, agendaData: [], agendaLoaded: false, nbSel: false, nbPicked: new Set(), tab: 'urls', itemTyping: false, grpOff: new Set(), q: '', selecting: false, picked: new Set(), notesOpen: false, nbQ: '',
    syncState: 'off', syncText: '', modal: 0,
    cfg: Object.assign({ autolock: 5, agendaDays: 14, topNote: '#A4', itemSort: {} }, lsGet('notevault.cfg', {})),
    lastActive: Date.now(), hiddenAt: 0, deleteGraceUntil: 0,
  };

  /* ───────── 小工具 ───────── */
  let toastTimer = 0;
  function toast(msg, ms) {
    const t = $('#toast'); t.textContent = msg; t.classList.add('show');
    clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.remove('show'), ms || 2200);
  }
  async function copyText(text, clearAfterMs) {
    try { await navigator.clipboard.writeText(text); }
    catch (e) {
      const ta = document.createElement('textarea'); ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
      document.body.appendChild(ta); ta.select(); try { document.execCommand('copy'); } catch (e2) { /* ignore */ } ta.remove();
    }
    if (clearAfterMs) setTimeout(async () => {       // 內容沒變才清（同桌面版）
      try { if ((await navigator.clipboard.readText()) === text) await navigator.clipboard.writeText(''); } catch (e) { /* 沒權限就算了 */ }
    }, clearAfterMs);
  }
  const hue = s => { let h = 0; for (const ch of s) h = (h * 31 + ch.charCodeAt(0)) >>> 0; return h % 360; };
  const shortUrl = u => String(u || '').replace(/^[A-Za-z][A-Za-z0-9+.\-]*:\/\//, '').replace(/\/$/, '');

  /* ───────── 彈出視窗 ───────── */
  function sheet(html, opts) {
    return new Promise(resolve => {
      const root = $('#sheet-root'), ov = document.createElement('div');
      ov.className = 'overlay'; ov.innerHTML = `<div class="sheet" role="dialog" aria-modal="true">${html}</div>`;
      root.appendChild(ov); hardenTree(ov); S.modal++; ov.noBack = !!(opts && opts.noBack); syncHist();
      ov.addEventListener('focusin', e => { if (e.target.matches('input,textarea,select')) setTimeout(() => e.target.scrollIntoView({ block: 'nearest', behavior: 'smooth' }), 300); });   // 鍵盤跳出來後把正在輸入的欄位捲到看得到
      const close = v => { if (!ov.isConnected) return; ov.remove(); S.modal--; resolve(v); syncHist(); };
      ov.addEventListener('click', e => { if (e.target === ov && !(opts && opts.sticky)) close(undefined); });
      ov.close = close;
      const first = ov.querySelector('[autofocus],input:not([type=checkbox]):not([type=hidden]),textarea'); if (first && !(opts && opts.noFocus)) setTimeout(() => first.focus(), 30);
      if (opts && opts.setup) opts.setup(ov, close);
    });
  }
  /* ───────── 不要讓瀏覽器 / 密碼管理員亂跳「已儲存的密碼」 ─────────
   * 只有「解鎖輸入主密碼」那一格（data-autofill）和雲端登入欄位保留自動填入；其餘所有輸入框一律 autocomplete=off，
   * 而 type=password 的（PIN、驗證主密碼、網址的密碼…）改成「遮罩文字框」（type=text + CSS 圓點），瀏覽器就不會當成登入欄位、
   * 也不會把存好的密碼塞進搜尋 / 新增的欄位。頁面上也不能留任何隱藏的 password 欄位（Chrome 會因此把附近的文字框當成帳號欄）。 */
  function hardenInput(el) {
    if (!(el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) || el.hasAttribute('data-autofill') || el.dataset.hardened) return;
    el.dataset.hardened = '1';
    if (el.type === 'checkbox' || el.type === 'file' || el.type === 'date' || el.type === 'time') return;
    el.setAttribute('autocomplete', 'off');
    if (el instanceof HTMLInputElement && el.type === 'password') { el.type = 'text'; el.classList.add('pw-mask'); el.setAttribute('autocapitalize', 'off'); el.setAttribute('autocorrect', 'off'); el.spellcheck = false; }
  }
  const hardenTree = root => { if (root.nodeType !== 1) return; hardenInput(root); root.querySelectorAll && root.querySelectorAll('input,textarea').forEach(hardenInput); };
  new MutationObserver(ms => { for (const m of ms) m.addedNodes.forEach(hardenTree); }).observe(document.body, { childList: true, subtree: true });

  const askText = (title, label, value, opts) => sheet(
    `<h3>${esc(title)}</h3><label class="field"><span>${esc(label)}</span><input id="v" type="${(opts && opts.type) || 'text'}" value="${esc(value || '')}" ${opts && opts.autofill ? 'data-autofill="1" autocomplete="current-password"' : 'autocomplete="off"'}></label>
     ${(opts && opts.hint) ? `<div class="small muted">${esc(opts.hint)}</div>` : ''}
     <div class="actions"><button class="btn" data-r="">取消</button><button class="btn primary" data-r="ok">確定</button></div>`,
    { setup: (ov, close) => {
      const v = ov.querySelector('#v');
      ov.addEventListener('click', e => { const b = e.target.closest('[data-r]'); if (b) close(b.dataset.r === 'ok' ? v.value : null); });
      v.addEventListener('keydown', e => { if (e.key === 'Enter') close(v.value); });
    } });
  const confirmBox = (title, body, okLabel, danger) => sheet(
    `<h3>${esc(title)}</h3><div class="note-box ${danger ? 'bad' : ''}">${body}</div>
     <div class="actions"><button class="btn" data-r="">取消</button><button class="btn ${danger ? 'danger' : 'primary'}" data-r="ok" autofocus>${esc(okLabel || '確定')}</button></div>`,
    { setup: (ov, close) => ov.addEventListener('click', e => { const b = e.target.closest('[data-r]'); if (b) close(b.dataset.r === 'ok'); }) });
  const menuSheet = (title, items) => sheet(
    `<h3>${esc(title)}</h3><div class="menu">${items.map(i => `<button class="${i.danger ? 'danger' : ''}" data-r="${esc(i.id)}">${esc(i.label)}</button>`).join('')}</div>
     <div class="actions"><button class="btn" data-r="">取消</button></div>`,
    { setup: (ov, close) => ov.addEventListener('click', e => { const b = e.target.closest('[data-r]'); if (b) close(b.dataset.r || undefined); }) });

  /** 要求輸入主密碼（用於解鎖 / 敏感操作）。回傳 true = 驗證通過（解鎖流程會順便解鎖）。 */
  async function askPassword(title, opts) {
    for (;;) {
      const pw = await askText(title, '主密碼', '', { type: 'password', hint: opts && opts.hint, autofill: !(opts && opts.verifyOnly) });   // 只有「解鎖」才讓瀏覽器填入存好的主密碼；驗證用的不填（不然點一下就進去了）
      if (pw == null) return false;
      try {
        if (opts && opts.verifyOnly) { if (await S.vault.verifyPassword(pw)) return true; toast('密碼錯誤'); }
        else { toast('解鎖中…', 8000); await S.vault.unlock(pw); toast('已解鎖'); afterUnlock(); setTimeout(offerQuick, 400); return true; }
      } catch (e) { if (e instanceof WrongPassword) toast('密碼錯誤'); else { toast(e.message || String(e)); return false; } }
    }
  }
  /** 敏感操作（隱藏筆記本…）的身分驗證：先用指紋 / Face ID，沒設定、取消或沒通過才補輸入主密碼。 */
  async function strongAuth(title, hint) {
    const st = quickStatus();
    if (st.bio && await S.quick.platformAuthAvailable()) {
      try { toast('請用指紋 / Face ID 驗證', 4000); await S.quick.unlockBio(S.vault.vaultId); return true; }
      catch (e) { console.warn('bio verify', e); }                      // 指紋沒過 → 往下補主密碼
    }
    return askPassword(title, { verifyOnly: true, hint });
  }
  async function ensureUnlocked() { return S.vault.unlocked || askPassword('輸入主密碼解鎖'); }

  /* ───────── 返回鍵（Android 底部導覽 / 手勢）：一層一層退回，只有在首頁才會離開 App ─────────
   * 「層」= 開著的彈出視窗（每個一層）、多選模式、筆記本頁 / 行程表頁（二選一，算一層）。
   * 每進入一層就 pushState 一筆歷史；使用者按返回 → popstate → 關掉最上面一層。
   * 若是用畫面上的按鈕（取消、‹、完成…）關掉一層，就用 history.go(-n) 把多的歷史退掉，兩邊永遠對齊。
   * 首頁（筆記本清單）沒有任何層 → 不推歷史，按返回照常離開 App。 */
  let hist = 0, histBusy = false, homeArmed = false, leaving = false;
  const layerCount = () => S.modal + (S.selecting ? 1 : 0) + (S.nbSel ? 1 : 0) + ((S.nbId || S.agenda) ? 1 : 0);
  function syncHist() {
    if (histBusy || leaving) return;                        // 正在退歷史：等 popstate 之後再對齊
    const n = layerCount() + 1;                             // +1 = 首頁底下永遠多墊一筆「守門」歷史：首頁按第一次返回只會彈出「再按一次」，不會直接關掉 App
    while (hist < n) history.pushState({ nv: ++hist }, '');
    if (hist > n) {
      const k = hist - n; hist = n; histBusy = true;
      history.go(-k);
      setTimeout(() => { if (histBusy) { histBusy = false; syncHist(); } }, 600);     // 保險：popstate 沒來就別卡住
    }
  }
  function backOneLayer() {
    const ovs = [...document.querySelectorAll('#sheet-root .overlay')], top = ovs[ovs.length - 1];
    if (top) { if (top.noBack) toast('請先勾選「已保存」並按完成'); else top.close(undefined); return; }
    if (S.selecting) return ACT.endSelect();
    if (S.nbSel) return ACT.nbSelEnd();
    if (S.nbId || S.agenda) return ACT.back();
  }
  addEventListener('popstate', () => {
    if (leaving) return;
    if (histBusy) { histBusy = false; syncHist(); return; }     // 這次是我們自己退的
    hist = Math.max(0, hist - 1);                               // 使用者按了返回：瀏覽器已經退了一筆
    if (layerCount() > 0) { backOneLayer(); syncHist(); return; }   // 退回上一層（那一層關不掉，例如救援碼 → syncHist 會補推回去）
    // 在首頁：守門那一筆被退掉了
    if (homeArmed) { leaving = true; setTimeout(() => { leaving = false; syncHist(); }, 1500); history.back(); return; }   // 兩秒內第二次 → 真的離開
    homeArmed = true; toast('再按一次返回鍵離開 NoteVault', 2000); setTimeout(() => { homeArmed = false; }, 2000);
    syncHist();                                                 // 補推回守門
  });

  /* ───────── 鎖定 / 自動鎖定 ───────── */
  function lockNow(silent) {
    S.vault.lock(); S.data = null; S.picked.clear(); S.selecting = false; S.agenda = false; S.agendaData = []; S.agendaLoaded = false; S.nbSel = false; S.nbPicked.clear();
    if (S.nbId) { S.nbId = null; }
    render(); if (!silent) toast('已鎖定');
    if (quickStatus().enrolled) showLockScreen();           // 有設定指紋 / PIN：直接跳出解鎖畫面
  }

  /* ───────── 快速解鎖（指紋 / 6 位數 PIN；邏輯在 nvlock.js） ───────── */
  const lk = id => document.getElementById(id);
  const quickStatus = () => (S.quick && S.vault && S.vault.vaultId) ? S.quick.status(S.vault.vaultId) : { bio: false, pin: false, enrolled: false, optOut: false };
  function setLockMode(mode, hasBio, hasPin) {
    lk('lk-bio').classList.toggle('hidden', mode !== 'bio');
    lk('lk-pin').classList.toggle('hidden', mode !== 'pin');
    lk('lk-to-pin').classList.toggle('hidden', !(mode === 'bio' && hasPin));
    lk('lk-to-bio').classList.toggle('hidden', !(mode === 'pin' && hasBio));
  }
  async function showLockScreen() {
    const st = quickStatus(); if (!st.enrolled) return;
    lk('lockscreen').classList.remove('hidden'); lk('lk-err').textContent = ''; lk('lk-pin-input').value = '';
    const avail = await S.quick.platformAuthAvailable(), bio = st.bio && avail;
    if (!bio && !st.pin) { setLockMode('pin', false, false); lk('lk-err').textContent = '這台裝置無法使用指紋，請改用主密碼'; return; }
    setLockMode(bio ? 'bio' : 'pin', bio, st.pin);
    if (bio) runBioUnlock(); else lk('lk-pin-input').focus();
  }
  function hideLockScreen() { lk('lockscreen').classList.add('hidden'); lk('lk-pin-input').value = ''; lk('lk-pin-input').blur(); }
  function finishQuickUnlock(dek) {
    S.vault.unlockWithDek(dek); hideLockScreen(); afterUnlock(); render(false); toast('已解鎖');
  }
  async function runBioUnlock() {
    if (S.bioBusy) return; S.bioBusy = true;
    const err = lk('lk-err'), txt = lk('lk-bio-text'); err.textContent = ''; txt.textContent = '請完成指紋 / Face ID 驗證…';
    try { finishQuickUnlock(await S.quick.unlockBio(S.vault.vaultId)); }
    catch (e) { txt.textContent = '輕觸下方按鈕，用指紋 / Face ID 解鎖'; err.textContent = '指紋驗證未完成，請再試一次'; console.warn('bio unlock', e); }
    finally { S.bioBusy = false; }
  }
  async function runPinUnlock() {
    const pin = lk('lk-pin-input').value, err = lk('lk-err'); err.textContent = '';
    if (!S.quick.isValidPin(pin)) return;
    try { finishQuickUnlock(await S.quick.unlockPin(pin, S.vault.vaultId)); }
    catch (e) {
      lk('lk-pin-input').value = '';
      if (e instanceof window.NVLock.TooManyFails) {             // 已清除快速解鎖：留在鎖定畫面，只剩主密碼
        setLockMode('none', false, false); lk('lk-err').textContent = 'PIN 錯誤次數過多，已停用快速解鎖，請改用主密碼';
        passwordFromLock();
      }
      else if (e instanceof window.NVLock.BadPin) err.textContent = `PIN 錯誤（剩 ${e.left} 次）`;
      else { err.textContent = '解鎖失敗：' + (e.message || e); console.warn('pin unlock', e); }
    }
  }
  lk('lk-bio-btn').addEventListener('click', runBioUnlock);
  lk('lk-pin-input').addEventListener('input', e => { e.target.value = e.target.value.replace(/\D/g, '').slice(0, 6); if (e.target.value.length === 6) runPinUnlock(); });
  lk('lk-pin-input').addEventListener('keydown', e => { if (e.key === 'Enter') runPinUnlock(); });
  lk('lk-to-pin').addEventListener('click', () => { const st = quickStatus(); setLockMode('pin', st.bio, st.pin); lk('lk-err').textContent = ''; lk('lk-pin-input').focus(); });
  lk('lk-to-bio').addEventListener('click', () => { const st = quickStatus(); setLockMode('bio', st.bio, st.pin); runBioUnlock(); });
  /** 在鎖定畫面上改用主密碼：鎖定畫面一直留著（輸入框疊在它上面），輸入成功才收起來；取消就停在鎖定畫面，不會露出首頁。 */
  async function passwordFromLock() {
    if (await askPassword('輸入主密碼解鎖')) hideLockScreen();
  }
  lk('lk-to-pw').addEventListener('click', passwordFromLock);

  /** 設定 / 重設快速解鎖：指紋（若這台支援）+ 6 位數備援 PIN。 */
  async function enrollQuick() {
    if (!(await ensureUnlocked())) return;
    const vid = S.vault.vaultId, avail = await S.quick.platformAuthAvailable(), st0 = S.quick.status(vid);
    const done = { bio: st0.bio, pin: st0.pin };
    const r = await sheet(`<h3>設定快速解鎖</h3>
      <div class="small muted">下次開啟 NoteVault 用指紋 / Face ID 解鎖，不必再輸入主密碼。再設一組 6 位數 PIN 當備援（指紋失敗、或這台沒有指紋時用）。</div>
      <div class="${avail ? '' : 'hidden'}" style="margin-top:12px"><button class="btn primary block" data-r="bio" id="q-bio">啟用指紋 / Face ID</button></div>
      <label class="field"><span>6 位數備援 PIN</span><input class="pin-input" id="q-pin" type="password" inputmode="numeric" pattern="[0-9]*" maxlength="6" autocomplete="off" placeholder="● ● ● ● ● ●"></label>
      <label class="field"><span>再輸入一次</span><input class="pin-input" id="q-pin2" type="password" inputmode="numeric" pattern="[0-9]*" maxlength="6" autocomplete="off" placeholder="● ● ● ● ● ●"></label>
      <button class="btn block" data-r="pin" id="q-pinbtn">設定 PIN</button>
      <div class="small" id="q-msg" style="min-height:20px;margin-top:8px"></div>
      <div class="actions"><button class="btn" data-r="skip">略過</button><button class="btn primary" data-r="done" id="q-done" disabled>完成</button></div>`,
      { sticky: true, noFocus: true, setup: (ov, close) => {
        const msg = (t, bad) => { const m = ov.querySelector('#q-msg'); m.textContent = t; m.style.color = bad ? '#ff8a9e' : 'var(--ok)'; };
        const refresh = () => {
          ov.querySelector('#q-bio').textContent = done.bio ? '✓ 指紋已啟用（再按一次可重設）' : '啟用指紋 / Face ID';
          ov.querySelector('#q-pinbtn').textContent = done.pin ? '✓ PIN 已設定（再按一次可重設）' : '設定 PIN';
          ov.querySelector('#q-done').disabled = !(done.bio || done.pin);
        };
        refresh();
        ov.addEventListener('click', async ev => {
          const b = ev.target.closest('[data-r]'); if (!b) return;
          const act = b.dataset.r;
          if (act === 'skip') { if (!quickStatus().enrolled) S.quick.setOptOut(vid); return close(false); }
          if (act === 'done') return close(true);
          b.disabled = true;
          try {
            if (act === 'bio') {
              msg('請完成指紋 / Face ID 驗證…');
              const mode = await S.quick.enrollBio(S.vault.exportDek(), vid, S.user && S.user.email);
              done.bio = true;
              msg(mode === 'gate'
                ? '指紋已啟用（相容模式）：這台不支援硬體綁定的指紋金鑰（WebAuthn PRF），所以指紋當作「開鎖門檻」，解鎖金鑰存在這支手機的瀏覽器裡、讀不出來也帶不走。建議再設一組 PIN 當備援。'
                : '指紋已啟用（硬體綁定）');
            } else if (act === 'pin') {
              const p1 = ov.querySelector('#q-pin').value, p2 = ov.querySelector('#q-pin2').value;
              if (!S.quick.isValidPin(p1)) return msg('PIN 必須是 6 位數字', true);
              if (p1 !== p2) return msg('兩次輸入的 PIN 不一樣', true);
              await S.quick.enrollPin(p1, S.vault.exportDek(), vid);
              ov.querySelector('#q-pin').value = ''; ov.querySelector('#q-pin2').value = '';
              done.pin = true; msg('PIN 已設定');
            }
          } catch (e) {
            msg(e.name === 'NoPrf' ? e.message + '，請改設 PIN' : (act === 'bio' ? '指紋設定未完成：' : '設定失敗：') + (e.message || e), true);
          } finally { b.disabled = false; refresh(); }
        });
      } });
    if (r) toast(done.bio && done.pin ? '快速解鎖已設定（指紋 + PIN）' : done.bio ? '指紋解鎖已設定，建議再設一組 PIN 當備援' : '已設定 PIN 解鎖', 3500);
  }
  /** 第一次用主密碼解鎖後，邀請設定快速解鎖（選過「略過」就不再問，之後在設定裡開）。 */
  async function offerQuick() {
    if (!S.vault.unlocked || !S.vault.vaultId || S.modal) return;
    const st = quickStatus(); if (st.enrolled || st.optOut) return;
    await enrollQuick();
  }
  function bumpActive() { S.lastActive = Date.now(); }
  setInterval(() => {
    const m = S.cfg.autolock;
    if (m > 0 && S.vault && S.vault.unlocked && Date.now() - S.lastActive > m * 60000) lockNow(false);
  }, 15000);
  ['pointerdown', 'keydown', 'input', 'scroll'].forEach(ev => addEventListener(ev, bumpActive, { passive: true, capture: true }));

  /* ───────── 同步 ───────── */
  function setSyncUi(state, text) {
    S.syncState = state; S.syncText = text || '';
    const d = $('#syncDot');
    d.className = 'sync-dot ' + state;
    d.title = ({ off: '未登入雲端', idle: '雲端待命', saving: '同步中…', saved: '已同步', offline: '離線', error: '同步錯誤', mismatch: '雲端是不同的密碼庫', needunlock: '需要解鎖才能合併' }[state] || '') + (text ? '：' + text : '');
    const box = document.getElementById('syncBox'); if (box) box.outerHTML = syncBoxHtml();
    if (state === 'mismatch') mismatchPrompt();
  }
  function touched() { if (S.sync && S.user) S.sync.markDirty(); }
  function initCloud() {
    if (!window.supabase || !window.supabase.createClient) { setSyncUi('off', '離線模式（尚未載入雲端套件）'); return; }
    S.sb = window.supabase.createClient(SB_URL, SB_KEY, { auth: { storageKey: NAMES.authKey, persistSession: true, autoRefreshToken: true } });
    const transport = window.NVCloud.supabaseTransport(S.sb, TABLE, () => (S.user ? S.user.id : null));
    S.sync = window.NVSync.createSync({
      vault: S.vault, transport,
      loadMeta: () => lsGet(NAMES.syncKey, null), saveMeta: m => lsSet(NAMES.syncKey, m),
      onStatus: setSyncUi, onMerged: t => toast(t),
      onChanged: id => {
        if (S.agenda && S.vault.unlocked) { if (!S.modal) loadAgenda().then(() => render(false)); }          // 行程表開著：雲端有更新就重讀所有筆記本的行程
        else if (id && id === S.nbId && S.vault.unlocked && !S.modal && !S.notesFocused) reloadCurrent(); else render(false);
      },
    });
    S.sb.auth.getSession().then(({ data }) => {
      S.user = data && data.session ? data.session.user : null;
      if (S.user) { REG.setEmail(REG.active(), S.user.email || ''); S.sync.syncNow(); }
      updateAccountUi();
    });
    S.sb.auth.onAuthStateChange((ev, sess) => {
      const was = S.user; S.user = sess ? sess.user : null;
      if (!S.user && was) S.sync.onSignedOut();
    });
  }
  async function reloadCurrent() { try { S.data = await S.vault.loadNotebook(S.nbId); } catch (e) { /* 已被刪掉 */ S.nbId = null; S.data = null; } render(false); }
  async function cloudSignIn(email, pass) {
    if (!S.sb) return toast('雲端套件還沒載入，請連上網路後重新整理');
    const { data, error } = await S.sb.auth.signInWithPassword({ email, password: pass });
    if (error) return toast('登入失敗：' + error.message, 4000);
    S.user = data.user; toast('已登入雲端'); REG.setEmail(REG.active(), S.user.email || ''); updateAccountUi();
    await S.sync.onSignedIn();
    render();
  }
  async function cloudSignOut() { if (S.sb) await S.sb.auth.signOut(); S.user = null; S.sync && S.sync.onSignedOut(); render(); }
  async function mismatchPrompt() {
    if (S.mismatchOpen) return; S.mismatchOpen = true;
    const r = await menuSheet('雲端上是另一個密碼庫', [
      { id: 'cloud', label: '改用雲端的（清除這台的資料，下載雲端的）', danger: true },
      { id: 'local', label: '用這台的覆蓋雲端（雲端現有資料會被清掉）', danger: true },
      { id: 'later', label: '先不動（保持離線使用，之後再說）' }]);
    S.mismatchOpen = false;
    if (r === 'cloud') {
      if (await confirmBox('改用雲端的密碼庫？', '這台目前的所有筆記本會被<b>清除</b>，換成雲端的。要用雲端那份的主密碼解鎖。', '清除並下載', true)) { await S.sync.useCloud(); S.quick.clear(); S.nbId = null; S.data = null; render(); }
    } else if (r === 'local') {
      if (await confirmBox('用這台覆蓋雲端？', '雲端現有的筆記本資料會被<b>永久刪除</b>（其他裝置的那一份也會在下次同步時被這台取代）。', '覆蓋雲端', true)) await S.sync.overwriteCloud();
    }
  }
  function needSyncAfterUnlock() { if (S.sync && S.user) S.sync.onUnlocked(); }

  /* ───────── 畫面 ───────── */
  function syncBoxHtml() {
    const label = ({ off: '尚未登入雲端', idle: '待命', saving: '同步中…', saved: '已同步', offline: '離線', error: '錯誤', mismatch: '雲端是不同的密碼庫', needunlock: '待解鎖後合併' }[S.syncState] || '');
    return `<div id="syncBox" class="note-box ${S.syncState === 'error' || S.syncState === 'mismatch' ? 'bad' : ''}"><b>${esc(label)}</b>${S.syncText ? '：' + esc(S.syncText) : ''}</div>`;
  }

  function render(resetScroll) {
    const app = $('#app'), v = S.vault;
    document.body.classList.toggle('in-nb', !!S.nbId || S.agenda);
    $('#lockBtn').classList.toggle('hidden', !v.isSetup);
    if (!v.isSetup) { app.className = ''; app.innerHTML = welcomeHtml(); return; }
    app.className = (S.nbId || S.agenda) ? 'show-main' : '';
    const keep = { side: (app.querySelector('.side .scroll') || {}).scrollTop, main: (app.querySelector('.main .scroll') || {}).scrollTop };
    const ii = app.querySelector('#itemInput'), keepItem = ii ? { v: ii.value, f: document.activeElement === ii } : null;
    app.innerHTML = `<section class="side">${sideHtml()}</section><section class="main">${mainHtml()}</section>`;
    if (!resetScroll) {
      const s = app.querySelector('.side .scroll'), m = app.querySelector('.main .scroll');
      if (s && keep.side) s.scrollTop = keep.side; if (m && keep.main) m.scrollTop = keep.main;
    }
    if (keepItem) { const n = app.querySelector('#itemInput'); if (n) { n.value = keepItem.v; if (keepItem.f) n.focus(); } }
    syncHist();
  }

  function welcomeHtml() {
    return `<div class="welcome"><img src="icon-192.png" width="96" height="96" alt="">
      <h1>NoteVault</h1><div class="muted">網址、帳號密碼與筆記集中管理<br>AES-256 加密 · 離線可用 · 雲端同步只傳密文</div>
      <button class="btn primary block" data-act="createVault">建立新的密碼庫</button>
      <button class="btn block" data-act="restoreCloud">從雲端還原（登入後下載）</button>
      <button class="btn block" data-act="importFiles">匯入桌面版檔案或備份檔</button>
      <button class="btn block" data-act="accounts">👤 切換帳號 / 註冊新帳號${REG.emailOf(REG.active()) ? '（目前：' + esc(REG.emailOf(REG.active())) + '）' : ''}</button>
      <div class="small muted" style="margin-top:18px">主密碼只存在你的腦中，不會儲存、也不會上傳。<br>已經在桌面版用過的話，用「匯入」或「從雲端還原」，不要建立新的。</div></div>`;
  }

  function sideHtml() {
    const v = S.vault, q = S.nbQ.trim().toLowerCase();
    const list = v.notebooks().filter(n => !q || n.name.toLowerCase().includes(q));
    const vis = new Set(v.notebooks().map(n => n.id)); for (const id of [...S.nbPicked]) if (!vis.has(id)) S.nbPicked.delete(id);     // 被刪 / 被隱藏 / 被同步掉的不留在選取裡
    const sel = S.nbSel, nPick = S.nbPicked.size, allHidden = nPick > 0 && [...S.nbPicked].every(id => (v.notebooks().find(n => n.id === id) || {}).hidden);
    const rows = list.map(n => `<div class="nb ${n.id === S.nbId && !sel ? 'open' : ''} ${sel && S.nbPicked.has(n.id) ? 'picked' : ''}" data-act="${sel ? 'nbPick' : 'openNb'}" data-id="${esc(n.id)}" style="--c:${notebookColor(n)}">
        ${sel ? `<input type="checkbox" ${S.nbPicked.has(n.id) ? 'checked' : ''} tabindex="-1" aria-label="選取">` : ''}<span class="nm">${esc(n.name)}</span>${n.id === S.nbId && !sel ? '<span class="tag">開啟中</span>' : (n.hidden ? '<span class="tag hid">已隱藏</span>' : '')}
        ${sel ? '' : `<button class="more" data-act="nbMenu" data-id="${esc(n.id)}" aria-label="更多">⋯</button>`}</div>`).join('');
    const top = sel
      ? `<div class="pane-head sel-bar"><b style="flex:1">已選 ${nPick} 本</b><button class="btn small" data-act="nbSelAll">全選</button>
          <button class="btn small" data-act="nbSelHide" ${nPick ? '' : 'disabled'}>${allHidden ? '取消隱藏' : '隱藏'}</button>
          <button class="btn small danger" data-act="nbSelDelete" ${nPick ? '' : 'disabled'}>刪除</button><button class="btn small" data-act="nbSelEnd">完成</button></div>`
      : `<div class="pane-head"><input class="search" id="nbSearch" placeholder="搜尋筆記本名稱" value="${esc(S.nbQ)}">
      <button class="btn small" data-act="addNb">＋ 新增</button></div>`;
    return `${top}
      <div class="pane-head" style="padding-top:0"><button class="btn block sched-btn ${S.agenda ? 'on' : ''}" data-act="agenda">📅 行程表<span class="muted small">　依日期排列，不必選筆記本</span></button></div>
      ${v.showHidden ? '<div class="pane-head" style="padding-top:0"><button class="btn block reveal-btn" data-act="hideRevealed">👁 顯示隱藏中　點此收回</button></div>' : ''}
      <div class="scroll">${rows || `<div class="empty">${q ? '沒有符合的筆記本' : '還沒有筆記本，按右上「＋ 新增」'}</div>`}</div>
      <div class="small muted" style="padding:8px 14px">${v.unlocked ? '🔓 已解鎖' + (S.cfg.autolock ? `（閒置 ${S.cfg.autolock} 分鐘自動鎖定）` : '') : '🔒 已鎖定：點筆記本輸入主密碼'}${sel ? '' : '　·　長按筆記本可多選'}</div>`;
  }

  function entriesShown() {
    const q = S.q.trim().toLowerCase();
    let list = NI.urlsOf(S.data.entries).sort((a, b) => U.compareUrls(a.url || '', b.url || ''));
    if (S.data.sort === 'desc') list.reverse();
    if (q) list = list.filter(e => [e.url, e.memo, e.user].join(' ').toLowerCase().includes(q));
    return list;
  }
  function avatarHtml(e) {
    const host = U.splitDomain(U.hostOf(e.url || ''))[0] || (e.url || '?');
    const letter = esc((host[0] || '?').toUpperCase());
    const icon = e.meta && e.meta.icon;
    return `<span class="avatar" style="background:hsl(${hue(host)} 75% 62%)">${icon ? `<img alt="" src="data:image/png;base64,${esc(icon)}">` : letter}</span>`;
  }

  function headHtml(nb) {
    return `<div class="pane-head"><h2 style="color:${notebookColor(nb)}">${esc(nb.name)}</h2>
        <button class="btn small" data-act="toggleNotes">${S.notesOpen ? '收起筆記' : '筆記'}</button>
        <button class="btn small" data-act="mainMenu">⋯</button></div>
      ${S.notesOpen ? `<div class="notes"><textarea id="notesBox" placeholder="這本筆記本的筆記…">${esc(S.data.notes || '')}</textarea></div>` : ''}`;
  }
  function tabsHtml() {
    const [done, total] = NI.counts(NI.itemsOf(S.data.entries)), left = total - done;
    return `<div class="tabs"><button class="chip ${S.tab === 'list' ? '' : 'on'}" data-act="setTab" data-tab="urls">網址</button>
      <button class="chip ${S.tab === 'list' ? 'on' : ''}" data-act="setTab" data-tab="list">清單${left ? ' ' + left : ''}</button></div>`;
  }
  /** 清單頁：購物 / 待辦（資料規則見 nvitems.js；項目存在 entries 裡，kind === 'item'）。 */
  function listHtml(nb) {
    const all = NI.itemsOf(S.data.entries), [done, total] = NI.counts(all), mode = itemSortMode(), groups = NI.grouped(all, mode), hasPitch = all.some(e => e.pitch);
    const heads = groups.some(([g]) => g);                         // 有任何分組才顯示標題列；純單一清單的畫面跟以前一樣
    const rowHtml = e => `<div class="item ${e.done ? 'done' : ''}">
        <input type="checkbox" data-act="toggleItem" data-id="${esc(e.id)}" ${e.done ? 'checked' : ''} aria-label="完成">
        <span class="t" data-act="editItem" data-id="${esc(e.id)}">${esc(e.text)}</span>
        ${e.pitch ? `<span class="pt pt-${NI.pitchLevel(e.pitch, S.cfg.topNote) || 'none'}" data-act="editItem" data-id="${esc(e.id)}">♪ ${esc(e.pitch)}</span>` : ''}
        ${NI.ratingText(e.rating) ? `<span class="rt" data-act="editRating" data-id="${esc(e.id)}" title="點一下編輯">★ ${NI.ratingText(e.rating)}</span>` : ''}
        <button class="x" data-act="delItem" data-id="${esc(e.id)}" aria-label="刪除">✕</button></div>`;
    const rows = groups.map(([g, its]) => {
      const off = S.grpOff.has(g), [d, n] = NI.counts(its);
      return (heads ? `<div class="grp" data-act="toggleGroup" data-g="${esc(g)}"><span>${off ? '▸' : '▾'}  ${esc(g || '未分組')}</span><span class="muted small">${d} / ${n}</span></div>` : '')
        + (off ? '' : its.map(rowHtml).join(''));
    }).join('');
    return `${headHtml(nb)}${tabsHtml()}
      <div class="pane-head" style="padding-top:0"><input class="search" id="itemInput" placeholder="新增項目，按 Enter（例如：牛奶）" maxlength="${NI.MAX_TEXT}" autocomplete="off" enterkeyhint="done">
        <button class="btn small primary" data-act="addItem">＋ 新增</button><button class="btn small" data-act="bulkItems">批次貼上</button></div>
      ${total > 1 ? `<div class="pane-head" style="padding-top:0"><select id="itemSort" aria-label="排序" style="flex:1">${NI.SORT_MODES.map(m => `<option value="${m}" ${m === mode ? 'selected' : ''}>排序：${SORT_LABELS[m]}</option>`).join('')}</select>
        ${hasPitch ? `<button class="btn small" data-act="setTopNote">♪ 我的最高音 ${esc(S.cfg.topNote || '未設定')}</button>` : ''}</div>` : ''}
      <div class="scroll">${rows || '<div class="empty">這本筆記本的清單還是空的<br>在上面輸入項目、按 Enter 加入；<br>點圈圈打勾表示完成，可當購物清單或待辦清單<br>舊筆記可以按「批次貼上」整篇貼進來</div>'}</div>
      ${total ? `<div class="pane-head list-foot"><span class="muted small" style="flex:1">已完成 ${done} / ${total}${done === total ? ' 🎉' : ''}</span>
        <button class="btn small" data-act="uncheckAll" ${done ? '' : 'disabled'}>全部取消勾選</button><button class="btn small danger" data-act="clearDone" ${done ? '' : 'disabled'}>清除已完成</button></div>` : ''}`;
  }
  const SORT_LABELS = { added: '加入順序', len: '字數', pitch: '最高音', name: '名稱' };
  const itemSortMode = () => { const m = (S.cfg.itemSort || {})[S.nbId]; return NI.SORT_MODES.includes(m) ? m : 'added'; };
  const findItem = id => NI.itemsOf(S.data.entries).find(x => x.id === id);

  function mainHtml() {
    if (S.agenda) return agendaHtml();
    const nb = S.vault.notebooks().find(n => n.id === S.nbId);
    if (!nb || !S.data) return `<div class="empty" style="margin:auto">${S.vault.notebooks().length ? '← 選一本筆記本' : ''}</div>`;
    if (S.tab === 'list') return listHtml(nb);
    const list = entriesShown(), total = NI.urlsOf(S.data.entries).length;
    const rows = list.map(e => `<div class="entry ${S.picked.has(e.id) ? 'sel' : ''}" data-act="${S.selecting ? 'pick' : 'entryMenu'}" data-id="${esc(e.id)}">
        ${S.selecting ? `<input type="checkbox" ${S.picked.has(e.id) ? 'checked' : ''} tabindex="-1">` : avatarHtml(e)}
        <div class="tx"><div class="u">${esc(shortUrl(e.url))}</div>${e.memo ? `<div class="m">${esc(e.memo)}</div>` : ''}
        ${(e.user || e.pw) ? `<div class="a">${e.user ? '👤 ' + esc(e.user) : ''}${e.pw ? ' 🔑 ••••••' : ''}</div>` : ''}</div></div>`).join('');
    return `${headHtml(nb)}${tabsHtml()}
      ${S.selecting ? `<div class="pane-head" style="padding-top:0"><span class="muted small" style="flex:1">已選 ${S.picked.size} 筆</span>
        <button class="btn small danger" data-act="deletePicked" ${S.picked.size ? '' : 'disabled'}>刪除</button><button class="btn small" data-act="endSelect">完成</button></div>` : ''}
      <div class="scroll">${rows || (q(S.q) ? '<div class="empty">沒有符合的網址</div>' : '')}</div>
      <div class="pane-head search-foot"><input class="search" id="entrySearch" placeholder="搜尋網址 / 備註 / 帳號（${total} 筆）" value="${esc(S.q)}">
        <button class="btn small" data-act="toggleSort" title="排序方向">${S.data.sort === 'desc' ? 'Z→A' : 'A→Z'}</button></div>
      ${S.selecting ? '' : '<button class="fab" data-act="addEntry" aria-label="新增網址">＋</button>'}`;
    function q(s) { return String(s).trim() !== ''; }
  }

  /* ───────── 行程表（所有筆記本的行程集中顯示；資料規則見 nvsched.js） ───────── */
  const SCHEDULE_ID = NVVault.SCHEDULE_ID;
  const PERIOD_CLASS = { allday: 'allday', dawn: 'dawn', morning: 'morning', afternoon: 'afternoon', evening: 'evening' };
  /** 來源 = 行程表系統筆記本（獨立的行程，有的話）+ 看得到的筆記本（被隱藏的不讀，免得連標題都洩漏）。 */
  async function loadAgenda() {
    const out = [], sched = await S.vault.scheduleNotebook(false);
    for (const nb of [sched, ...S.vault.notebooks()]) { if (!nb) continue; try { out.push({ nb, data: await S.vault.loadNotebook(nb.id) }); } catch (e) { /* 讀不出來的筆記本略過 */ } }
    S.agendaData = out; S.agendaLoaded = true;
  }
  const isSched = nb => nb.id === SCHEDULE_ID;
  const allEvents = () => {                         // 筆記本名稱 / 顏色以目前的清單為準（改名、刪除、隱藏後不用重讀）
    const now = new Map(S.vault.notebooks().map(n => [n.id, n])), out = [];
    for (const { nb, data } of S.agendaData) { const cur = isSched(nb) ? nb : now.get(nb.id); if (cur) for (const e of NS.eventsOf(data.entries)) out.push({ e, nb: cur, data }); }
    return out;
  };
  const findEvent = (nbId, id) => allEvents().find(x => x.nb.id === nbId && x.e.id === id);
  function dayTitle(d, today) {
    const di = NS.dayInfo(d, today);
    return di.diff >= 0 && di.diff <= 2 ? `${di.rel} · ${di.md} 週${di.wd}` : `${di.md} 週${di.wd} · ${di.rel}`;
  }
  function eventRowHtml(x, today, overdue) {
    const { e, nb } = x, p = NS.period(e), di = NS.dayInfo(e.date, today);
    const past = !e.done && !overdue && e.date === today && !!e.start && (e.end || e.start) < NS.hhmmNow();          // 今天已經結束的：淡化，視線留給接下來的
    return `<div class="ev ${e.done ? 'done' : ''} ${past ? 'past' : ''}" style="--c:${isSched(nb) ? 'var(--muted)' : notebookColor(nb)}">
        <input type="checkbox" data-act="toggleEvent" data-nb="${esc(nb.id)}" data-id="${esc(e.id)}" ${e.done ? 'checked' : ''} aria-label="完成">
        <div class="when" data-act="editEvent" data-nb="${esc(nb.id)}" data-id="${esc(e.id)}"><b>${esc(p === 'allday' ? '全天' : NS.timeText(e))}</b>
          <span class="per p-${PERIOD_CLASS[p]}">${esc(overdue ? `${di.md} 週${di.wd}` : (p === 'allday' ? '' : NS.PERIODS[p]))}</span></div>
        <div class="what" data-act="editEvent" data-nb="${esc(nb.id)}" data-id="${esc(e.id)}"><div class="tt">${esc(e.text)}</div>${e.note ? `<div class="nn">${esc(e.note)}</div>` : ''}${isSched(nb) ? '' : `<div class="nb2">${esc(nb.name)}</div>`}</div></div>`;
  }
  function agendaHtml() {
    const today = NS.todayStr(), evs = allEvents().map(x => x.e), info = NS.summary(evs, today, NS.hhmmNow());
    let sum = '';
    if (S.agendaLoaded) {
      const nx = info.next, nxText = nx ? `　下一個：${nx.date === today ? nx.start : NS.dayInfo(nx.date, today).rel + ' ' + nx.start} ${esc(nx.text)}` : '';
      sum = info.today ? `今天 <b>${info.today}</b> 件，還剩 <b>${info.today_left}</b> 件${nxText}` : `今天沒有行程${nxText}`;
    }
    const byEv = new Map(allEvents().map(x => [x.e, x]));
    const groups = NS.agenda(evs, today, S.cfg.agendaDays);
    const body = groups.map(g => {
      const head = g.overdue ? `<div class="ag-day overdue">⚠ 已逾期（${g.events.length}）</div>`
        : `<div class="ag-day ${NS.dayInfo(g.date, today).diff === 0 ? 'today' : ''} ${g.events.length ? '' : 'free'}">${esc(dayTitle(g.date, today))}</div>`;
      return head + (g.events.length ? g.events.map(e => eventRowHtml(byEv.get(e), today, g.overdue)).join('') : '<div class="ag-none">沒有行程</div>');
    }).join('');
    return `<div class="pane-head"><h2>📅 行程表</h2></div>
      <div class="tabs">${[[7, '7 天'], [14, '14 天'], [30, '30 天'], [0, '全部']].map(([n, l]) => `<button class="chip ${S.cfg.agendaDays === n ? 'on' : ''}" data-act="agendaRange" data-days="${n}">${l}</button>`).join('')}</div>
      ${sum ? `<div class="ag-sum">${sum}</div>` : ''}
      <div class="scroll">${evs.length ? body : body + (S.agendaLoaded ? '<div class="empty">還沒有任何行程<br>按右下角 ＋ 新增；行程會加密並同步到其他裝置</div>' : '')}</div>
      <button class="fab" data-act="addEvent" aria-label="新增行程">＋</button>`;
  }
  /** 新增 / 編輯行程的底部面板。回傳 {text,date,start,end,note,nb} | {del:true} | null */
  async function eventSheet(ev, nbs, defNb) {
    const now = new Date(), h = now.getHours() + 1, e0 = ev || { text: '', date: NS.todayStr(), start: h <= 23 ? String(h).padStart(2, '0') + ':00' : '09:00', end: '', note: '' };
    const allday = !!ev && !e0.start;
    return sheet(`<h3>${ev ? '編輯行程' : '新增行程'}</h3>
      <label class="field"><span>標題</span><input id="ev_t" value="${esc(e0.text)}" autocomplete="off" maxlength="${NS.MAX_TEXT}" placeholder="要做什麼？（例如：和客戶開會）"></label>
      <label class="field"><span>日期</span><input id="ev_d" type="date" value="${esc(e0.date)}"></label>
      <label class="row small"><input type="checkbox" id="ev_all" ${allday ? 'checked' : ''}> 全天（沒有特定時間）</label>
      <div class="row2"><label class="field"><span>開始</span><input id="ev_s" type="time" value="${esc(e0.start || '09:00')}"></label>
        <label class="field"><span>結束（選填）</span><input id="ev_e" type="time" value="${esc(e0.end || '')}"></label></div>
      <label class="field"><span>備註（選填）</span><input id="ev_n" value="${esc(e0.note || '')}" autocomplete="off" maxlength="${NS.MAX_NOTE}" placeholder="地點、要帶的東西…"></label>
      <label class="field"><span>放進筆記本（選填${ev ? '，編輯時不能換' : ''}）</span><select id="ev_nb" ${ev ? 'disabled' : ''}><option value="">不指定（只放在行程表）</option>${nbs.filter(n => !isSched(n)).map(n => `<option value="${esc(n.id)}" ${n.id === defNb ? 'selected' : ''}>${esc(n.name)}</option>`).join('')}</select></label>
      <div class="small" id="ev_msg" style="color:#ff8a9e;min-height:18px"></div>
      <div class="actions">${ev ? '<button class="btn danger" data-r="del" style="margin-right:auto">刪除</button>' : ''}<button class="btn" data-r="">取消</button><button class="btn primary" data-r="ok">儲存</button></div>`,
    { sticky: true, noFocus: !!ev, setup: (ov, close) => {
      const q = id => ov.querySelector('#' + id), sync = () => { q('ev_s').disabled = q('ev_e').disabled = q('ev_all').checked; };
      q('ev_all').addEventListener('change', sync); sync();
      ov.addEventListener('click', e => {
        const b = e.target.closest('[data-r]'); if (!b) return;
        if (b.dataset.r === 'del') return close({ del: true });
        if (b.dataset.r !== 'ok') return close(null);
        const text = q('ev_t').value.trim(), date = q('ev_d').value, all = q('ev_all').checked, s = all ? '' : q('ev_s').value, en = all ? '' : q('ev_e').value;
        const msg = t => { q('ev_msg').textContent = t; };
        if (!text) return msg('請輸入標題');
        if (!NS.validDate(date)) return msg('請選擇日期');
        if (!all && !NS.validTime(s)) return msg('請選擇開始時間，或勾選「全天」');
        if (en && NS.validTime(en) && en <= s) return msg('結束時間要晚於開始時間');
        close({ text, date, start: s, end: en, note: q('ev_n').value.trim(), nb: q('ev_nb').value });
      });
    } });
  }
  /** 取得（必要時建立）某個來源：'' = 行程表系統筆記本。找不到回傳 null。 */
  async function agendaSource(nbId) {
    let src = S.agendaData.find(x => x.nb.id === (nbId || SCHEDULE_ID)); if (src) return src;
    try {
      const nb = nbId ? S.vault.notebooks().find(n => n.id === nbId) : await S.vault.scheduleNotebook(true); if (!nb) return null;
      src = { nb, data: await S.vault.loadNotebook(nb.id) }; S.agendaData.push(src); return src;
    } catch (e) { toast('無法讀取：' + e.message, 4000); return null; }
  }
  async function saveAgendaNb(nbId) {
    const src = S.agendaData.find(x => x.nb.id === nbId); if (!src) return;
    try { await S.vault.saveNotebook(nbId, src.data); touched(); } catch (e) { toast('儲存失敗：' + e.message, 4000); }
  }

  /* ───────── 動作 ───────── */
  const ACT = {
    back() { S.nbId = null; S.data = null; S.agenda = false; S.picked.clear(); S.selecting = false; render(true); },
    async agenda() {
      if (!(await ensureUnlocked())) return;
      S.nbId = null; S.data = null; S.picked.clear(); S.selecting = false; S.agenda = true;
      await loadAgenda(); render(true);
    },
    agendaRange(el) { S.cfg.agendaDays = +el.dataset.days; lsSet('notevault.cfg', S.cfg); render(false); },
    async addEvent() {
      const r = await eventSheet(null, S.vault.notebooks(), '');
      if (!r || r.del) return;
      const ev = NS.newEvent(r.text, r.date, r.start, r.end, r.note, newId(), Date.now() / 1000); if (!ev) return;
      const src = await agendaSource(r.nb); if (!src) return;
      src.data.entries.push(ev);
      await saveAgendaNb(src.nb.id); render(false);
    },
    async editEvent(el) {
      const x = findEvent(el.dataset.nb, el.dataset.id); if (!x) return;
      const r = await eventSheet(x.e, isSched(x.nb) ? [] : [x.nb], isSched(x.nb) ? '' : x.nb.id); if (!r) return;
      if (r.del) { x.data.entries = x.data.entries.filter(y => y !== x.e); await saveAgendaNb(x.nb.id); render(false); return toast(`已刪除「${x.e.text}」`); }
      const [s, en] = NS.cleanTimes(r.start, r.end);
      Object.assign(x.e, { text: r.text.slice(0, NS.MAX_TEXT), date: r.date, start: s, end: en, note: r.note.slice(0, NS.MAX_NOTE) });
      await saveAgendaNb(x.nb.id); render(false);
    },
    async toggleEvent(el) {
      const x = findEvent(el.dataset.nb, el.dataset.id); if (!x) return;
      x.e.done = !x.e.done; await saveAgendaNb(x.nb.id); render(false);
    },
    lock() { if (S.vault.unlocked) lockNow(false); else if (quickStatus().enrolled) showLockScreen(); else toast('目前就是鎖定狀態'); },
    async syncNow() {
      if (!S.user) return settingsSheet();
      toast('同步中…'); await S.sync.syncNow();
    },
    settings() { return settingsSheet(); },
    accounts() { return accountsSheet(); },

    async createVault() {
      const pw = await askText('設定主密碼', '主密碼（至少 6 個字元）', '', { type: 'password', hint: '忘記主密碼只能用救援碼重設；兩者都丟了就無法救回。' });
      if (pw == null) return;
      try { Vault.checkNewPassword(pw); } catch (e) { return toast(e.message); }
      const pw2 = await askText('再輸入一次主密碼', '確認主密碼', '', { type: 'password' });
      if (pw2 == null) return;
      if (pw2 !== pw) return toast('兩次輸入不一樣');
      toast('建立中…', 6000);
      const recovery = await S.vault.create(pw);
      await showRecovery(recovery);
      afterUnlock(); render(true); touched(); setTimeout(offerQuick, 400);
    },
    async restoreCloud() { return settingsSheet('cloud'); },
    importFiles() { pickFiles(); },

    async addNb() {
      const name = await askText('新增筆記本', '名稱（名稱是明文，不用密碼就看得到）', ''); if (name == null) return;
      await S.vault.addNotebook(name); render(); touched();
    },
    async openNb(el) {
      if (!(await ensureUnlocked())) return;
      S.nbId = el.dataset.id; S.agenda = false; S.q = ''; S.picked.clear(); S.selecting = false; S.tab = 'urls'; S.itemTyping = false; S.grpOff.clear();
      try { S.data = await S.vault.loadNotebook(S.nbId); } catch (e) { toast(e.message, 4000); S.nbId = null; S.data = null; }
      render(true);
    },
    /* 筆記本多選（長按進入）：可一次隱藏 / 刪除 */
    nbPick(el) { const id = el.dataset.id; if (S.nbPicked.has(id)) S.nbPicked.delete(id); else S.nbPicked.add(id); render(false); },
    nbSelAll() { const q = S.nbQ.trim().toLowerCase(); for (const n of S.vault.notebooks()) if (!q || n.name.toLowerCase().includes(q)) S.nbPicked.add(n.id); render(false); },
    nbSelEnd() { S.nbSel = false; S.nbPicked.clear(); render(false); },
    async nbSelHide() {
      const ids = [...S.nbPicked]; if (!ids.length) return;
      const unhide = ids.every(id => (S.vault.notebooks().find(n => n.id === id) || {}).hidden);
      await S.vault.setNotebooksHidden(ids, !unhide);
      if (!unhide && S.nbId && ids.includes(S.nbId) && !S.vault.showHidden) { S.nbId = null; S.data = null; }
      S.nbSel = false; S.nbPicked.clear(); render(true); touched();
      toast(unhide ? `已取消隱藏 ${ids.length} 本` : `已隱藏 ${ids.length} 本（到「設定 → 隱藏筆記本」可以找回）`, 4000);
    },
    async nbSelDelete() {
      const ids = [...S.nbPicked]; if (!ids.length) return;
      await deleteNotebooks(ids);
      if (!ids.some(id => S.vault.notebooks().some(n => n.id === id))) { S.nbSel = false; S.nbPicked.clear(); render(false); }   // 真的刪了才結束多選（取消的話留著）
    },
    async nbMenu(el) {
      const id = el.dataset.id, nb = S.vault.notebooks().find(n => n.id === id), all = S.vault.notebooks(), i = all.findIndex(n => n.id === id);
      const r = await menuSheet(nb.name, [{ id: 'rename', label: '改名' }, { id: 'color', label: '變更顏色' },
        ...(i > 0 ? [{ id: 'up', label: '往上移' }] : []), ...(i < all.length - 1 ? [{ id: 'down', label: '往下移' }] : []),
        { id: nb.hidden ? 'unhide' : 'hide', label: nb.hidden ? '取消隱藏' : '隱藏這本（從清單消失）' },
        { id: 'del', label: '刪除這本筆記本', danger: true }]);
      if (r === 'rename') { const n = await askText('改名', '新名稱', nb.name); if (n != null) { await S.vault.renameNotebook(id, n); render(); touched(); } }
      else if (r === 'color') {
        const c = await sheet(`<h3>選顏色</h3><div class="colors">${PALETTE.map(([nm, c]) => `<button data-r="${c}" title="${nm}" style="background:${c}" class="${notebookColor(nb) === c ? 'on' : ''}"></button>`).join('')}</div>
          <div class="actions"><button class="btn" data-r="">取消</button></div>`, { setup: (ov, close) => ov.addEventListener('click', e => { const b = e.target.closest('[data-r]'); if (b) close(b.dataset.r || null); }) });
        if (c) { await S.vault.setNotebookColor(id, c); render(); touched(); }
      }
      else if (r === 'up' || r === 'down') {
        const ids = all.map(n => n.id); ids.splice(i, 1); ids.splice(r === 'up' ? i - 1 : i + 1, 0, id);
        await S.vault.reorderNotebooks(ids); render(); touched();
      }
      else if (r === 'hide' || r === 'unhide') {
        await S.vault.setNotebooksHidden([id], r === 'hide');
        if (r === 'hide' && S.nbId === id && !S.vault.showHidden) { S.nbId = null; S.data = null; }
        render(); touched(); toast(r === 'hide' ? '已隱藏（到「設定 → 隱藏筆記本」可以找回）' : '已取消隱藏', 4000);
      }
      else if (r === 'del') await deleteNotebooks([id]);
    },
    /** 結束「暫時顯示隱藏的筆記本」。 */
    hideRevealed() { S.vault.showHidden = false; if (S.nbId && !S.vault.notebooks().some(n => n.id === S.nbId)) { S.nbId = null; S.data = null; } if (S.agenda) loadAgenda().then(() => render(false)); else render(false); },

    toggleNotes() { S.notesOpen = !S.notesOpen; render(false); },
    setTab(el) { S.tab = el.dataset.tab === 'list' ? 'list' : 'urls'; S.q = ''; render(false); },
    async addItem() {
      const inp = $('#itemInput'), it = NI.newItem(inp ? inp.value : '', newId(), Date.now() / 1000);
      if (!it) { if (inp) inp.focus(); return; }
      inp.value = ''; S.itemTyping = false;                 // 先清空：render 會把輸入框裡「現在的字」還原回去
      S.data.entries.push(it); await saveCurrent(); render(false);
      const n = $('#itemInput'); if (n) n.focus();
    },
    async setTopNote() {
      const t = await askText('我的最高音', '你唱得到的最高音（例如 #A4、C5；留空 = 不標示）', S.cfg.topNote || '', { hint: '歌曲的最高音會依此標示：綠＝唱得到、黃＝勉強（高 1～2 個半音）、紅＝太高。只存在這支手機。' });
      if (t == null) return;
      let p; try { p = NI.parsePitch(t); } catch (err) { toast(err.message); return; }
      S.cfg.topNote = p || ''; lsSet('notevault.cfg', S.cfg); render(false);
    },
    toggleGroup(el) { const g = el.dataset.g || ''; if (S.grpOff.has(g)) S.grpOff.delete(g); else S.grpOff.add(g); render(false); },
    async bulkItems() { S.tab = 'list'; await bulkItemsPaste(); },
    async toggleItem(el) { const e = findItem(el.dataset.id); if (!e) return; e.done = !e.done; await saveCurrent(); render(false); },
    /** 點項目：編輯面板（文字 / 評分 / 分組）。 */
    async editItem(el) {
      const e = findItem(el.dataset.id); if (!e) return;
      const names = NI.grouped(NI.itemsOf(S.data.entries)).map(x => x[0]).filter(Boolean);
      const r = await sheet(`<h3>編輯項目</h3>
        <label class="field"><span>項目內容</span><input id="it_t" value="${esc(e.text)}" maxlength="${NI.MAX_TEXT}" autocomplete="off"></label>
        <label class="field"><span>評分（0～10，留空 = 沒有）</span><input id="it_r" value="${esc(NI.ratingText(e.rating))}" inputmode="decimal" autocomplete="off" placeholder="例如 8.5"></label>
        <label class="field"><span>最高音（例如 A4、#A4；留空 = 沒有）</span><input id="it_p" value="${esc(e.pitch || '')}" autocomplete="off" autocapitalize="characters" placeholder="例如 #A4"></label>
        <label class="field"><span>分組（可直接輸入新的；留空 = 未分組）</span><input id="it_g" list="it_gl" value="${esc(NI.groupOf(e))}" maxlength="${NI.MAX_GROUP}" autocomplete="off" placeholder="例如 未看電影"><datalist id="it_gl">${names.map(n => `<option value="${esc(n)}">`).join('')}</datalist></label>
        <div class="small" id="it_msg" style="color:#ff8a9e;min-height:18px"></div>
        <div class="actions"><button class="btn" data-r="">取消</button><button class="btn primary" data-r="ok">儲存</button></div>`,
      { sticky: true, noFocus: true, setup: (ov, close) => {
        const q = id => ov.querySelector('#' + id), msg = t => { q('it_msg').textContent = t; };
        ov.addEventListener('click', ev => {
          const b = ev.target.closest('[data-r]'); if (!b) return;
          if (b.dataset.r !== 'ok') return close(null);
          const text = q('it_t').value.trim().slice(0, NI.MAX_TEXT); if (!text) return msg('項目內容不能空白');
          let rating; try { rating = NI.parseRating(q('it_r').value); } catch (err) { return msg(err.message); }
          let pitch; try { pitch = NI.parsePitch(q('it_p').value); } catch (err) { return msg(err.message); }
          close({ text, rating, pitch, group: q('it_g').value.trim().slice(0, NI.MAX_GROUP) });
        });
      } });
      if (!r) return;
      let changed = false;
      if (r.text !== e.text) { e.text = r.text; changed = true; }
      if (r.rating !== (e.rating == null ? null : e.rating)) { if (r.rating == null) delete e.rating; else e.rating = r.rating; changed = true; }
      if (r.pitch !== (e.pitch || null)) { if (r.pitch) e.pitch = r.pitch; else delete e.pitch; changed = true; }
      if (r.group !== NI.groupOf(e)) { if (r.group) e.group = r.group; else delete e.group; changed = true; }
      if (changed) { await saveCurrent(); render(false); }
    },
    editRating(el) { return ACT.editItem(el); },
    async delItem(el) {
      const e = findItem(el.dataset.id); if (!e) return;
      S.data.entries = S.data.entries.filter(x => x.id !== e.id); await saveCurrent(); render(false); toast(`已刪除「${e.text}」`);
    },
    async uncheckAll() { let n = 0; for (const e of NI.itemsOf(S.data.entries)) if (e.done) { e.done = false; n++; } if (n) { await saveCurrent(); render(false); } },
    async clearDone() {
      const n = NI.itemsOf(S.data.entries).filter(e => e.done).length; if (!n) return;
      if (!(await confirmBox('清除已完成', `確定刪除已完成的 ${n} 個項目？`, '刪除', true))) return;
      S.data.entries = S.data.entries.filter(e => !(NI.isItem(e) && e.done)); await saveCurrent(); render(false);
    },
    async toggleSort() { S.data.sort = S.data.sort === 'desc' ? 'asc' : 'desc'; await saveCurrent(); render(false); },
    async addEntry() { await editEntry(null); },
    async entryMenu(el) {
      const e = S.data.entries.find(x => x.id === el.dataset.id); if (!e) return;
      const items = [];
      if (U.isHttp(e.url)) items.push({ id: 'open', label: '開啟網站' });
      if (e.user) items.push({ id: 'cu', label: '複製帳號' });
      if (e.pw) items.push({ id: 'cp', label: '複製密碼（30 秒後自動清除）' }, { id: 'show', label: '顯示密碼' });
      items.push({ id: 'edit', label: '編輯' }, { id: 'del', label: '刪除', danger: true });
      const r = await menuSheet(shortUrl(e.url) || '(空白網址)', items);
      if (r === 'open') window.open(U.fullUrl(e.url), '_blank', 'noopener');
      else if (r === 'cu') { await copyText(e.user); toast('已複製帳號'); }
      else if (r === 'cp') { await copyText(e.pw, 30000); toast('已複製密碼，30 秒後清除剪貼簿'); }
      else if (r === 'show') await sheet(`<h3>${esc(shortUrl(e.url))}</h3><div class="field"><span>帳號</span><div class="recovery" style="font-size:16px">${esc(e.user || '（空）')}</div></div>
          <div class="field"><span>密碼</span><div class="recovery" style="font-size:16px">${esc(e.pw)}</div></div><div class="actions"><button class="btn" data-r="x">關閉</button></div>`,
        { setup: (ov, close) => ov.addEventListener('click', ev => { if (ev.target.closest('[data-r]')) close(); }) });
      else if (r === 'edit') await editEntry(e);
      else if (r === 'del') {
        if (await confirmBox('刪除網址', `確定刪除「${esc(shortUrl(e.url))}」？`, '刪除', true)) {
          S.data.entries = S.data.entries.filter(x => x.id !== e.id); await saveCurrent(); render(false);
        }
      }
    },
    pick(el) { const id = el.dataset.id; if (S.picked.has(id)) S.picked.delete(id); else S.picked.add(id); render(false); },
    endSelect() { S.selecting = false; S.picked.clear(); render(false); },
    async deletePicked() {
      if (!S.picked.size) return;
      if (!(await confirmBox('刪除選取的網址', `確定刪除 ${S.picked.size} 筆？`, '刪除', true))) return;
      S.data.entries = S.data.entries.filter(x => !S.picked.has(x.id)); S.picked.clear(); S.selecting = false;
      await saveCurrent(); render(false);
    },
    async mainMenu() {
      const r = await menuSheet('筆記本選單', [{ id: 'bulk', label: '批次貼上網址' }, { id: 'bulkItems', label: '批次貼上清單（含分組、✓、評分）' }, { id: 'select', label: '多選（可一次刪除）' },
        { id: 'lock', label: '鎖定' }]);
      if (r === 'bulk') { S.tab = 'urls'; await bulkPaste(); } else if (r === 'bulkItems') { S.tab = 'list'; await bulkItemsPaste(); } else if (r === 'select') { S.tab = 'urls'; S.selecting = true; render(false); } else if (r === 'lock') lockNow(false);
    },
  };

  async function saveCurrent() {
    if (!S.nbId || !S.data) return;
    try { await S.vault.saveNotebook(S.nbId, S.data); touched(); }
    catch (e) { toast('儲存失敗：' + e.message, 4000); }
  }
  const newId = () => Array.from(C.getRandom(8), b => b.toString(16).padStart(2, '0')).join('');

  async function editEntry(e) {
    const isNew = !e, cur = e || { id: newId(), url: '', memo: '', user: '', pw: '', added: Math.floor(Date.now() / 1000) };
    const r = await sheet(`<h3>${isNew ? '新增網址' : '編輯網址'}</h3>
      <label class="field"><span>網址</span><input id="f_url" value="${esc(cur.url)}" inputmode="url" autocapitalize="off" autocomplete="off" placeholder="example.com"></label>
      <label class="field"><span>備註</span><input id="f_memo" value="${esc(cur.memo)}" autocomplete="off"></label>
      <label class="field"><span>帳號（選填）</span><input id="f_user" value="${esc(cur.user)}" autocapitalize="off" autocomplete="off"></label>
      <label class="field"><span>密碼（選填）</span><input id="f_pw" type="password" value="${esc(cur.pw)}" autocomplete="new-password"></label>
      <div class="row"><button class="btn small" data-r="gen" type="button">產生隨機密碼</button><button class="btn small" data-r="eye" type="button">顯示 / 隱藏密碼</button></div>
      <div class="actions"><button class="btn" data-r="">取消</button><button class="btn primary" data-r="ok">儲存</button></div>`,
      { sticky: true, setup: (ov, close) => ov.addEventListener('click', ev => {
        const b = ev.target.closest('[data-r]'); if (!b) return;
        const pw = ov.querySelector('#f_pw');
        if (b.dataset.r === 'eye') pw.classList.toggle('pw-mask');
        else if (b.dataset.r === 'gen') {
          const chars = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789!@#$%^&*';
          pw.value = Array.from(C.getRandom(18), x => chars[x % chars.length]).join(''); pw.classList.remove('pw-mask');
        }
        else if (b.dataset.r === 'ok') close({ url: ov.querySelector('#f_url').value.trim(), memo: ov.querySelector('#f_memo').value.trim(), user: ov.querySelector('#f_user').value.trim(), pw: pw.value });
        else close(null);
      }) });
    if (!r) return;
    if (!r.url && !r.memo) return toast('至少填網址或備註');
    Object.assign(cur, r);
    if (isNew) S.data.entries.push(cur);
    await saveCurrent(); render(false);
  }

  /** 批次貼上清單：整篇手機筆記貼進來；分組標題、行尾 ✓（已完成）、✓ 後面的評分自動解析（規則見 nvitems.js / 桌面版 itemtools.py）。 */
  async function bulkItemsPaste() {
    const songsDefault = NI.itemsOf(S.data.entries).some(e => e.pitch);
    const info = (txt, songs) => {
      const parsed = NI.parseImport(txt, songs); if (!parsed.length) return '貼上後會在這裡顯示偵測結果';
      const existing = NI.itemsOf(S.data.entries), { items, dup } = NI.buildImport(parsed, existing, 0, () => ''), gs = new Set(parsed.map(p => p.group).filter(Boolean)), pitched = parsed.filter(p => p.pitch).length;
      return `偵測到 ${parsed.length} 個項目${gs.size ? '、' + gs.size + ' 個分組' : ''}；將加入 ${items.length} 個（其中 ${items.filter(i => i.done).length} 個已完成）${dup ? '，' + dup + ' 個已存在會略過' : ''}${pitched ? `；偵測到 ${pitched} 個最高音（歌名相同的既有歌曲會自動補上）` : ''}`;
    };
    const t = await sheet(`<h3>批次貼上清單</h3><div class="small muted">整篇貼進來就好，一行一個項目。<br>・<b>***影集***</b> 這類標題 → 分組；=====  分隔線會略過<br>・行尾的 ✓ → 已完成；✓ 後面的數字 → 評分<br>・已經有的項目會略過</div>
      <label class="row small"><input type="checkbox" id="bulkSongs" ${songsDefault ? 'checked' : ''}> 歌曲模式：歌名後面的音名（A4、#A4）當成最高音；✓ 不算已完成</label>
      <label class="field"><textarea id="bulk" rows="9" placeholder="***想練***&#10;天后 F4&#10;學不會 #D5"></textarea></label>
      <div class="small" id="bulkInfo" style="min-height:18px;color:var(--muted)">貼上後會在這裡顯示偵測結果</div>
      <div class="actions"><button class="btn" data-r="">取消</button><button class="btn primary" data-r="ok">加入</button></div>`,
    { sticky: true, setup: (ov, close) => {
      const box = ov.querySelector('#bulk'), chk = ov.querySelector('#bulkSongs'), upd = () => { ov.querySelector('#bulkInfo').textContent = info(box.value, chk.checked); };
      box.addEventListener('input', upd); chk.addEventListener('change', upd);
      ov.addEventListener('click', ev => { const b = ev.target.closest('[data-r]'); if (b) close(b.dataset.r === 'ok' ? { text: box.value, songs: chk.checked } : null); });
    } });
    if (!t) return;
    const parsed = NI.parseImport(t.text, t.songs), existing = NI.itemsOf(S.data.entries);
    const { items, dup } = NI.buildImport(parsed, existing, Date.now() / 1000, newId), filled = NI.fillPitch(parsed, existing, items);
    if (items.length || filled) { S.data.entries.push(...items); await saveCurrent(); render(false); }
    toast(items.length || filled ? `已加入 ${items.length} 個項目${dup ? `（略過 ${dup} 個重複）` : ''}${filled ? `，補上 ${filled} 個最高音` : ''}` : (dup ? `全部 ${dup} 個都已經存在` : '沒有可加入的項目'), 4000);
  }

  async function bulkPaste() {
    const t = await sheet(`<h3>批次貼上網址</h3><div class="small muted">一行一個網址；網址前後的文字會當備註。已存在的網址會略過。</div>
      <label class="field"><textarea id="bulk" rows="9" placeholder="https://github.com 程式碼倉庫&#10;公司後台 https://admin.example.com"></textarea></label>
      <div class="actions"><button class="btn" data-r="">取消</button><button class="btn primary" data-r="ok">加入</button></div>`,
      { sticky: true, setup: (ov, close) => ov.addEventListener('click', ev => { const b = ev.target.closest('[data-r]'); if (b) close(b.dataset.r === 'ok' ? ov.querySelector('#bulk').value : null); }) });
    if (!t) return;
    const have = new Set(S.data.entries.map(e => (e.url || '').trim().toLowerCase()));
    let n = 0;
    for (const [url, memo] of U.parseBulk(t)) {
      if (have.has(url.toLowerCase())) continue;
      have.add(url.toLowerCase());
      S.data.entries.push({ id: newId(), url, memo, user: '', pw: '', added: Math.floor(Date.now() / 1000) }); n++;
    }
    if (n) { await saveCurrent(); render(false); }
    toast(n ? `已加入 ${n} 筆` : '沒有新的網址可加入');
  }

  async function deleteNotebooks(ids) {
    const withContent = [];
    for (const id of ids) if (await S.vault.hasContent(id)) withContent.push(id);
    const names = ids.map(id => (S.vault.notebooks().find(n => n.id === id) || {}).name).join('、');
    if (!(await confirmBox('刪除筆記本', `確定刪除「${esc(names)}」？${withContent.length ? '<br>裡面的資料會一併刪除（其他裝置同步後也會刪除），無法復原。' : ''}`, '刪除', true))) return;
    if (withContent.length && Date.now() > S.deleteGraceUntil) {
      if (!(await askPassword('刪除需要驗證主密碼', { verifyOnly: true }))) return;
      S.deleteGraceUntil = Date.now() + 180000;
    }
    for (const id of ids) { await S.vault.deleteNotebook(id); if (S.nbId === id) { S.nbId = null; S.data = null; } }
    render(); touched(); toast('已刪除');
  }

  /* ───────── 切換帳號 / 註冊 ───────── */
  function updateAccountUi() {
    const b = $('#acctBtn'); if (!b) return;
    const em = REG.emailOf(REG.active());
    b.title = em ? '目前帳號：' + em + '（點一下切換帳號）' : '切換帳號 / 註冊新帳號';
    b.classList.toggle('on', !!em);
  }
  /** 換到另一個帳號：先把還沒上傳的修改送出，再重新載入頁面（整頁改用那個帳號的儲存名稱空間，記憶體裡的金鑰也一併清掉） */
  async function switchAccount(id) {
    if (id === REG.active()) return;
    try { if (S.sync && S.user) await Promise.race([S.sync.flush(), new Promise(r => setTimeout(r, 3000))]); } catch (e) { /* 網路不好就算了，下次回來會補送 */ }
    REG.setActive(id); location.reload();
  }
  async function removeAccount(id) {
    const info = REG.list().find(p => p.id === id); if (!info || id === REG.DEFAULT_ID || id === REG.active()) return;
    if (!(await confirmBox('移除帳號的本機資料', `把 <b>${esc(info.label)}</b> 在這台裝置上的資料刪除？<br>只刪這台裝置上的那一份，雲端不受影響；之後可再新增帳號並從雲端還原。`, '移除', true))) return;
    const n = REG.names(id);
    for (const db of [n.vaultDb, n.lockDb]) { try { indexedDB.deleteDatabase(db); } catch (e) { /* ignore */ } }
    for (const k of [n.syncKey, n.lockKey, n.authKey]) lsRaw.removeItem(k);
    REG.remove(id); toast('已移除');
  }
  async function accountsSheet() {
    for (;;) {
      const list = REG.list();
      const rows = list.map(p => `<div class="menu-row" style="display:flex;gap:8px;align-items:center;margin:6px 0">
          <button class="btn block ${p.active ? 'primary' : ''}" style="flex:1;text-align:left" data-r="sw:${esc(p.id)}">${p.active ? '● ' : ''}${esc(p.label)}${p.active ? '（目前）' : ''}</button>
          ${(!p.active && p.id !== REG.DEFAULT_ID) ? `<button class="btn danger small" data-r="rm:${esc(p.id)}" aria-label="移除">移除</button>` : ''}</div>`).join('');
      const r = await sheet(`<h3>切換帳號</h3>
        <div class="small muted">每個雲端帳號各有一份獨立的筆記本（各自的主密碼），彼此看不到對方的內容。切換後要輸入該帳號的主密碼。</div>
        ${rows}<div class="actions"><button class="btn" data-r="">關閉</button><button class="btn primary" data-r="add">＋ 新增帳號（登入／註冊）</button></div>`,
        { noFocus: true, setup: (ov, close) => ov.addEventListener('click', e => { const b = e.target.closest('[data-r]'); if (b) close(b.dataset.r || undefined); }) });
      if (!r) return;
      if (r === 'add') { if (await addAccountSheet()) return; continue; }
      if (r.startsWith('sw:')) return switchAccount(r.slice(3));
      if (r.startsWith('rm:')) { await removeAccount(r.slice(3)); continue; }
    }
  }
  /** 新增帳號：登入既有的或註冊新的。成功後直接換過去（回傳 true）；取消或失敗回傳 false。 */
  async function addAccountSheet() {
    if (!window.supabase || !window.supabase.createClient) { toast('雲端套件還沒載入，請連上網路後重新整理'); return false; }
    let register = false, prefill = '';
    for (;;) {
      const r = await sheet(`<h3>${register ? '註冊新帳號' : '登入帳號'}</h3>
        <div class="small muted">${register ? '建立新的雲端帳號（同一個 Supabase 專案）。若專案要求驗證信箱，註冊後要先去信箱點連結再回來登入。' : '輸入要新增的雲端帳號。這是雲端帳號密碼，<b>不是</b>主密碼。'}</div>
        <label class="field"><span>電子郵件</span><input id="ac_mail" data-autofill="1" type="email" autocomplete="username" value="${esc(prefill)}"></label>
        <label class="field"><span>雲端帳號密碼${register ? '（至少 6 個字元）' : ''}</span><input id="ac_pw" data-autofill="1" type="password" autocomplete="${register ? 'new-password' : 'current-password'}"></label>
        ${register ? '<label class="field"><span>再輸入一次密碼</span><input id="ac_pw2" data-autofill="1" type="password" autocomplete="new-password"></label>' : ''}
        <div class="row"><button class="link-btn" type="button" data-r="toggle">${register ? '← 已有帳號，改登入' : '沒有帳號？註冊'}</button></div>
        <div class="actions"><button class="btn" data-r="">取消</button><button class="btn primary" data-r="ok">${register ? '註冊並切換' : '登入並切換'}</button></div>`,
        { sticky: true, setup: (ov, close) => {
          const grab = () => ({ mail: ov.querySelector('#ac_mail').value.trim(), pw: ov.querySelector('#ac_pw').value, pw2: (ov.querySelector('#ac_pw2') || {}).value });
          ov.addEventListener('click', e => { const b = e.target.closest('[data-r]'); if (b) close(b.dataset.r === 'ok' ? Object.assign({ ok: 1 }, grab()) : b.dataset.r === 'toggle' ? { toggle: 1, mail: grab().mail } : null); });
          ov.addEventListener('keydown', e => { if (e.key === 'Enter') close(Object.assign({ ok: 1 }, grab())); });
        } });
      if (!r) return false;
      prefill = r.mail || prefill;
      if (r.toggle) { register = !register; continue; }
      if (!r.mail || !r.pw) { toast('請填寫電子郵件與密碼'); continue; }
      if (register) {
        if (!r.mail.includes('@')) { toast('電子郵件格式不正確'); continue; }
        if (r.pw.length < 6) { toast('密碼至少 6 個字元'); continue; }
        if (r.pw !== r.pw2) { toast('兩次輸入的密碼不一樣'); continue; }
      }
      // 目前是「全新、什麼都沒有」的預設帳號 → 直接用它；否則該信箱已有帳號就沿用，沒有就新開一個
      const fresh = REG.active() === REG.DEFAULT_ID && !S.vault.isSetup && !S.user && !REG.emailOf(REG.DEFAULT_ID);
      const id = fresh ? REG.DEFAULT_ID : REG.idFor(r.mail);
      toast(register ? '註冊中…' : '登入中…', 8000);
      const res = await authForProfile(id, r.mail, r.pw, register);
      if (res.error) { toast(res.error, 5000); continue; }
      if (res.confirm) { toast('已寄出驗證信，點信裡的連結後再回來登入', 6000); register = false; continue; }
      REG.add(id, res.email || r.mail); REG.setEmail(id, res.email || r.mail);
      if (id === REG.active()) { location.reload(); return true; }                 // 已經是目前這個帳號（例如全新的預設帳號）：重載讓雲端同步接上
      await switchAccount(id); return true;
    }
  }
  /** 用「該帳號自己的」儲存名稱登入 / 註冊（登入狀態直接存進它的名稱空間，切過去就是登入狀態）。回傳 { email } | { error } | { confirm: true } */
  async function authForProfile(id, email, pw, register) {
    const sb = window.supabase.createClient(SB_URL, SB_KEY, { auth: { storageKey: REG.names(id).authKey, persistSession: true, autoRefreshToken: false, detectSessionInUrl: false } });
    try {
      if (!register) {
        const { data, error } = await sb.auth.signInWithPassword({ email, password: pw });
        if (error) return { error: '登入失敗：' + (error.message || error) };
        return { email: data.user.email };
      }
      const { data, error } = await sb.auth.signUp({ email, password: pw });
      if (error) {
        const m = String(error.message || error), code = error.code || '';
        if (code === 'signup_disabled' || /signups? not allowed/i.test(m)) return { error: '這個雲端專案目前關閉了公開註冊。請到 Supabase 後台 Authentication → Sign In / Providers 暫時開啟 Allow new users to sign up，或在後台 Users → Add user 新增。' };
        if (code === 'user_already_exists' || /already registered/i.test(m)) return { error: '這個電子郵件已經註冊過了，請直接登入' };
        if (code === 'weak_password' || /password should be/i.test(m)) return { error: '密碼太弱：至少 6 個字元（建議更長、混合大小寫與數字）' };
        return { error: '註冊失敗：' + m };
      }
      if (data.session) return { email: data.user.email };
      if (data.user && Array.isArray(data.user.identities) && data.user.identities.length === 0) return { error: '這個電子郵件已經註冊過了，請直接登入' };
      return { confirm: true };
    } catch (e) { return { error: '連不上雲端：' + (e.message || e) }; }
  }

  /* ───────── 救援碼 / 設定 / 匯入匯出 ───────── */
  async function showRecovery(code) {
    await sheet(`<h3>請保存你的救援碼</h3><div class="note-box warn">忘記主密碼時，只有這組救援碼能救回資料。<b>只會顯示這一次</b>，請抄下來或存進密碼管理器，不要拍照放雲端相簿。</div>
      <div class="recovery">${esc(code)}</div>
      <label class="row small"><input type="checkbox" id="ok"> 我已經安全地保存好了</label>
      <div class="actions"><button class="btn" data-r="copy">複製</button><button class="btn primary" data-r="done" id="done" disabled>完成</button></div>`,
      { sticky: true, noFocus: true, noBack: true, setup: (ov, close) => {
        const cb = ov.querySelector('#ok'), done = ov.querySelector('#done');
        cb.addEventListener('change', () => { done.disabled = !cb.checked; });
        ov.addEventListener('click', async ev => { const b = ev.target.closest('[data-r]'); if (!b) return;
          if (b.dataset.r === 'copy') { await copyText(code); toast('已複製（用完請清掉剪貼簿）'); } else if (!done.disabled) close(); });
      } });
  }

  async function settingsSheet(focus) {
    const v = S.vault;
    const cloud = S.user
      ? `<div class="note-box">已登入：<b>${esc(S.user.email || '')}</b></div>${syncBoxHtml()}
         <div class="row"><button class="btn" data-r="syncNow">立即同步</button><button class="btn" data-r="signout">登出雲端</button><button class="btn" data-r="accounts">👤 切換帳號</button></div>`
      : `<div class="small muted">用 WealthMatrix / VaultMe 同一組 Supabase 帳號登入（這是雲端帳號密碼，<b>不是</b>主密碼）。雲端只存密文。</div>
         <label class="field"><span>電子郵件</span><input id="cl_mail" data-autofill="1" type="email" autocomplete="username"></label>
         <label class="field"><span>雲端帳號密碼</span><input id="cl_pw" data-autofill="1" type="password" autocomplete="current-password"></label>
         <div class="row"><button class="btn primary" data-r="signin">登入並同步</button><button class="btn" data-r="accounts">👤 切換 / 註冊帳號</button></div>`;
    const qs = quickStatus();
    const sec = v.isSetup ? `<h4>快速解鎖</h4>
        <div class="small muted">指紋：${qs.bio ? '✓ 已啟用' : '未啟用'}　6 位數 PIN：${qs.pin ? '✓ 已設定' : '未設定'}<br>開啟 App 時用指紋 / PIN 解鎖，不必每次輸入主密碼。</div>
        <div class="row"><button class="btn" data-r="quick">${qs.enrolled ? '重設快速解鎖' : '設定指紋 / PIN'}</button>${qs.enrolled ? '<button class="btn" data-r="quickoff">關閉快速解鎖</button>' : ''}</div>
        <h4>安全</h4><div class="row">
        <button class="btn" data-r="chpw">更改主密碼</button><button class="btn" data-r="newrec">重新產生救援碼</button><button class="btn" data-r="hidden">隱藏筆記本…</button></div>
        <label class="field"><span>閒置自動鎖定</span><select id="autolock">${[[0, '不自動鎖定'], [1, '1 分鐘'], [3, '3 分鐘'], [5, '5 分鐘'], [15, '15 分鐘'], [60, '1 小時']].map(([m, l]) => `<option value="${m}" ${S.cfg.autolock === m ? 'selected' : ''}>${l}</option>`).join('')}</select></label>
        <h4>備份</h4><div class="row"><button class="btn" data-r="export">下載加密備份檔</button></div>
        <div class="small muted">備份檔內容仍是密文，需要主密碼或救援碼才能開。建議偶爾下載一份放在別處。</div>
        <h4>危險區</h4><div class="row"><button class="btn danger" data-r="wipe">清除這台裝置上的所有資料</button></div>
        <div class="small muted">只清本機；雲端的資料不受影響（之後可再從雲端還原）。</div>` : '';
    const r = await sheet(`<h3>設定</h3><h4>雲端同步</h4>${cloud}${sec}
        <h4>關於</h4><div class="small muted">NoteVault PWA ${APP_VERSION} · 加密：scrypt + AES-256-GCM（與桌面版相同格式）</div>
        <div class="actions"><button class="btn" data-r="">關閉</button></div>`,
      { noFocus: !!S.user, setup: (ov, close) => {
        ov.addEventListener('click', e => { const b = e.target.closest('[data-r]'); if (b) close({ act: b.dataset.r, mail: (ov.querySelector('#cl_mail') || {}).value, pw: (ov.querySelector('#cl_pw') || {}).value }); });
        const sel = ov.querySelector('#autolock'); if (sel) sel.addEventListener('change', () => { S.cfg.autolock = +sel.value; lsSet('notevault.cfg', S.cfg); toast('已設定'); });
      } });
    if (!r || !r.act) return;
    if (r.act === 'signin') { if (!r.mail || !r.pw) return toast('請填寫電子郵件與密碼'); return cloudSignIn(r.mail.trim(), r.pw); }
    if (r.act === 'signout') return cloudSignOut();
    if (r.act === 'accounts') return accountsSheet();
    if (r.act === 'syncNow') { toast('同步中…'); return S.sync.syncNow(); }
    if (r.act === 'quick') return enrollQuick();
    if (r.act === 'quickoff') { S.quick.clear(); S.quick.setOptOut(S.vault.vaultId); return toast('已關閉快速解鎖，之後用主密碼解鎖'); }
    if (r.act === 'chpw') return changePassword();
    if (r.act === 'newrec') return newRecovery();
    if (r.act === 'hidden') return hiddenSheet();
    if (r.act === 'export') return exportBackup();
    if (r.act === 'wipe') return wipeLocal();
  }
  /** 隱藏筆記本管理：列出所有筆記本（含被隱藏的），打勾 = 隱藏；連名稱都是要藏的東西，所以一律再輸入一次主密碼。 */
  async function hiddenSheet() {
    if (!(await strongAuth('隱藏筆記本：請輸入主密碼驗證', '指紋驗證沒通過。這裡會列出所有筆記本（包含被隱藏的），所以需要驗證。'))) return;
    const v = S.vault, all = v.notebooks({ includeHidden: true });
    await sheet(`<h3>隱藏筆記本</h3><div class="small muted">打勾的筆記本不會出現在清單與行程表（連名稱都看不到），其他裝置同步後也一樣。</div>
        <div class="menu">${all.map(n => `<label class="row" style="margin:6px 0"><input type="checkbox" data-id="${esc(n.id)}" ${n.hidden ? 'checked' : ''}> <span>${esc(n.name)}</span></label>`).join('') || '<div class="empty">還沒有筆記本</div>'}</div>
        <label class="row small"><input type="checkbox" id="reveal" ${v.showHidden ? 'checked' : ''}> 暫時顯示隱藏的筆記本（鎖定後自動恢復隱藏）</label>
        <div class="actions"><button class="btn primary" data-r="ok">完成</button></div>`,
    { setup: (ov, close) => {
      ov.addEventListener('change', async e => {
        const cb = e.target; if (!(cb instanceof HTMLInputElement)) return;
        if (cb.id === 'reveal') { v.showHidden = cb.checked; return; }
        if (cb.dataset.id) { await v.setNotebooksHidden([cb.dataset.id], cb.checked); touched(); }
      });
      ov.addEventListener('click', e => { if (e.target.closest('[data-r]')) close(true); });
    } });
    if (S.nbId && !v.notebooks().some(n => n.id === S.nbId)) { S.nbId = null; S.data = null; }
    if (S.agenda) await loadAgenda();
    render(true);
  }
  async function changePassword() {
    const old = await askText('更改主密碼', '目前的主密碼', '', { type: 'password' }); if (old == null) return;
    if (!(await S.vault.verifyPassword(old))) return toast('目前的密碼不正確');
    const n1 = await askText('更改主密碼', '新的主密碼（至少 6 個字元）', '', { type: 'password' }); if (n1 == null) return;
    const n2 = await askText('更改主密碼', '再輸入一次新密碼', '', { type: 'password' }); if (n2 == null) return;
    if (n1 !== n2) return toast('兩次輸入不一樣');
    try { toast('處理中…', 6000); await S.vault.changePassword(old, n1); touched(); toast('主密碼已更改'); } catch (e) { toast(e.message, 4000); }
  }
  async function newRecovery() {
    const pw = await askText('重新產生救援碼', '輸入主密碼確認', '', { type: 'password', hint: '舊的救援碼會立刻失效。' }); if (pw == null) return;
    try { const code = await S.vault.newRecoveryKey(pw); touched(); await showRecovery(code); } catch (e) { toast(e instanceof WrongPassword ? '密碼錯誤' : e.message, 4000); }
  }
  async function exportBackup() {
    const text = await S.vault.exportBundle();
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([text], { type: 'application/json' }));
    a.download = `notevault-backup-${new Date().toISOString().slice(0, 10)}.json`;
    document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    toast('已下載加密備份檔');
  }
  async function wipeLocal() {
    const t = await askText('清除這台的所有資料', '輸入「清除」確認', '', { hint: '主密碼與所有筆記本會從這台裝置移除。若雲端沒有備份就救不回來。' });
    if (t !== '清除') return;
    await S.vault.wipeEverything(); S.quick.clear(); if (S.sync && S.user) { await cloudSignOut(); }
    S.nbId = null; S.data = null; lsSet(NAMES.syncKey, null); render(true); toast('已清除');
  }
  function pickFiles() {
    const inp = $('#filePick'); inp.value = '';
    inp.onchange = async () => {
      try {
        const files = [...inp.files]; if (!files.length) return;
        const bundle = files.find(f => /\.json$/i.test(f.name) && f.name.toLowerCase() !== 'vault.json');
        if (bundle) { await S.vault.importBundle(await bundle.text()); }
        else {
          const vj = files.find(f => f.name.toLowerCase() === 'vault.json');
          if (!vj) return toast('請同時選 vault.json 和 nb_*.dat（或選一個備份檔）', 4000);
          const blobs = {};
          for (const f of files) { const m = /^nb_([0-9a-f]+)\.dat$/i.exec(f.name); if (m) blobs[m[1]] = new Uint8Array(await f.arrayBuffer()); }
          await S.vault.importFiles(await vj.text(), blobs);
        }
        toast('匯入完成，請輸入主密碼解鎖', 3500); render(true); touched();
      } catch (e) { toast('匯入失敗：' + (e.message || e), 4500); }
    };
    inp.click();
  }

  function afterUnlock() { bumpActive(); needSyncAfterUnlock(); }

  /* ───────── 鍵盤：彈出視窗要貼著「鍵盤上方」，確定 / 取消不會被蓋住 ───────── */
  if (window.visualViewport) {
    const vv = window.visualViewport, root = document.documentElement, upd = () => { root.style.setProperty('--vvh', vv.height + 'px'); root.style.setProperty('--vvt', vv.offsetTop + 'px'); };
    vv.addEventListener('resize', upd); vv.addEventListener('scroll', upd); upd();
  }

  /* ───────── 事件 ───────── */
  /* 長按筆記本 = 進入多選（手指壓著不放約 0.5 秒；滑動捲動不會觸發；放開後那一下點擊會被吃掉，不會順便打開筆記本） */
  let lp = null;
  const lpCancel = () => { if (lp) { clearTimeout(lp.t); lp = null; } };
  document.addEventListener('pointerdown', ev => {
    lpCancel(); S.suppressClick = false;
    const row = ev.target.closest('.side .nb'); if (!row || S.nbSel || ev.target.closest('.more') || (ev.pointerType === 'mouse' && ev.button !== 0)) return;
    lp = { id: row.dataset.id, x: ev.clientX, y: ev.clientY, t: setTimeout(() => {
      const id = lp && lp.id; lp = null; if (!id) return;
      S.nbSel = true; S.nbPicked.clear(); S.nbPicked.add(id); S.suppressClick = true; setTimeout(() => { S.suppressClick = false; }, 900);
      if (navigator.vibrate) { try { navigator.vibrate(25); } catch (e) { /* ignore */ } }
      render(false);
    }, 500) };
  });
  document.addEventListener('pointermove', ev => { if (lp && Math.hypot(ev.clientX - lp.x, ev.clientY - lp.y) > 10) lpCancel(); });
  ['pointerup', 'pointercancel', 'scroll'].forEach(t => document.addEventListener(t, lpCancel, true));
  document.addEventListener('contextmenu', ev => { if (ev.target.closest('.side .nb')) ev.preventDefault(); });
  document.addEventListener('click', ev => { if (S.suppressClick) { S.suppressClick = false; ev.stopPropagation(); ev.preventDefault(); } }, true);
  document.addEventListener('click', ev => {
    const el = ev.target.closest('[data-act]'); if (!el || el.closest('.overlay')) return;
    ev.stopPropagation();
    const fn = ACT[el.dataset.act]; if (fn) Promise.resolve(fn(el, ev)).catch(e => toast(e.message || String(e), 4000));
  });
  document.addEventListener('input', ev => {
    if (ev.target.id === 'nbSearch') { S.nbQ = ev.target.value; const sc = $('.side .scroll'); const pos = ev.target.selectionStart; $('.side').innerHTML = sideHtml(); const n = $('#nbSearch'); n.focus(); n.setSelectionRange(pos, pos); }
    else if (ev.target.id === 'entrySearch') { S.q = ev.target.value; const pos = ev.target.selectionStart; $('.main').innerHTML = mainHtml(); const n = $('#entrySearch'); n.focus(); n.setSelectionRange(pos, pos); }
    else if (ev.target.id === 'itemInput') S.itemTyping = ev.target.value !== '';
    else if (ev.target.id === 'notesBox') { S.notesFocused = true; clearTimeout(S.notesTimer); const val = ev.target.value; S.notesTimer = setTimeout(async () => { S.data.notes = val; await saveCurrent(); S.notesFocused = false; }, 700); }
  });
  document.addEventListener('change', ev => {
    if (ev.target.id === 'itemSort' && S.nbId) { S.cfg.itemSort = Object.assign({}, S.cfg.itemSort, { [S.nbId]: ev.target.value }); lsSet('notevault.cfg', S.cfg); render(false); }
  });
  addEventListener('keydown', ev => {
    if (ev.key === 'Enter' && ev.target && ev.target.id === 'itemInput' && !ev.isComposing && ev.keyCode !== 229) { ev.preventDefault(); ACT.addItem(); }   // 輸入法選字的 Enter 不算
    if (ev.key === 'Escape') { const ov = document.querySelector('.overlay:last-child'); if (ov && ov.close && !ov.noBack) ov.close(undefined); } });

  document.addEventListener('visibilitychange', () => {
    if (document.hidden) { S.hiddenAt = Date.now(); if (S.sync && S.user) S.sync.flush(); }
    else {
      if (S.hiddenAt && S.cfg.autolock > 0 && S.vault.unlocked && Date.now() - S.hiddenAt > Math.min(S.cfg.autolock, 2) * 60000) lockNow(false);
      if (S.agenda && S.vault.unlocked && !S.modal) render(false);          // 跨日 / 時間過了：行程表的「今天」「下一個」要重算
      if (S.sync && S.user) S.sync.syncNow();
    }
  });
  addEventListener('online', () => { if (S.sync && S.user) S.sync.syncNow(); });
  setInterval(() => { if (S.sync && S.user && !document.hidden) S.sync.syncNow(); }, 5 * 60000);

  /* ───────── 啟動 ───────── */
  async function boot() {
    try {
      S.vault = await Vault.open(window.NVCloud.idbStore(NAMES.vaultDb));
    } catch (e) {
      document.body.innerHTML = `<div class="welcome"><h1>無法開啟本機儲存</h1><div class="muted">${esc(e.message || e)}<br>請確認不是無痕模式，且瀏覽器允許網站儲存資料。</div></div>`; return;
    }
    if (navigator.storage && navigator.storage.persist) navigator.storage.persist().catch(() => {});
    let ls = null; try { ls = window.localStorage; ls.getItem('x'); } catch (e) { const m = new Map(); ls = { getItem: k => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: k => m.delete(k) }; }
    S.quick = window.NVLock.createQuickLock({ storage: ls, key: NAMES.lockKey, keyStore: window.NVCloud.idbStore(NAMES.lockDb) });
    initCloud();
    updateAccountUi();
    render(true);
    if (S.vault.isSetup && quickStatus().enrolled) showLockScreen();      // 開啟 App 就要先用指紋 / PIN 解鎖
    if ('serviceWorker' in navigator) navigator.serviceWorker.register('sw.js').catch(() => {});
    window.__NV = S;                                   // 除錯 / 自動化測試用
  }
  boot();
})();
