/* NoteVault PWA · 清單（購物 / 待辦 / 片單）的資料規則與批次貼上解析：與桌面版 notevault/itemtools.py 行為一致
 * （共用測資 tests/fixtures/checklist_import_cases.json，規則改了兩邊一起改）。
 * 清單項目放在筆記本內容的 entries 裡，用 kind === 'item' 跟網址區分：{ id, kind:'item', text, done, added, url:'' }，
 * 選填 group（分組名稱）、rating（評分數字）、pitch（最高音，例如 'A4' / '#A4'）——沒有就不寫這些欄位（v0.5.0 / v0.6.0 起）。
 * 這樣雲端同步的逐筆合併 / 刪除墓碑不用另外處理（nvmerge.js）；url:'' 是給舊版看的（舊版當成空網址，不會因缺欄位出錯）。
 * 純邏輯（不碰 DOM），Node 與瀏覽器共用。 */
(function (root) {
  'use strict';
  const KIND = 'item';
  const MAX_TEXT = 500;

  const isItem = e => !!e && e.kind === KIND;
  const urlsOf = entries => (entries || []).filter(e => !isItem(e) && !(e && e.kind === 'event'));      // 行程（kind === 'event'）也不是網址，見 nvsched.js
  const itemsOf = entries => (entries || []).filter(isItem);

  const MAX_GROUP = 40, ADDED_STEP = 0.001;

  /** 新項目；text 空白回傳 null。id / now（秒，可含小數）由呼叫端給，方便測試。opts: { group, rating, done, pitch }（選填） */
  function newItem(text, id, now, opts) {
    const t = String(text == null ? '' : text).trim().slice(0, MAX_TEXT);
    if (!t) return null;
    const o = opts || {}, it = { id, kind: KIND, text: t, done: !!o.done, added: now, url: '' };
    const g = String(o.group || '').trim().slice(0, MAX_GROUP);
    if (g) it.group = g;
    if (o.rating != null) it.rating = o.rating;
    if (o.pitch) it.pitch = o.pitch;
    return it;
  }

  /** 沒完成的在上面（先加的在前），完成的沉到下面。 */
  function ordered(items) {
    return items.slice().sort((a, b) => (Number(!!a.done) - Number(!!b.done)) || (Number(a.added || 0) - Number(b.added || 0)) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
  }

  /** [已完成, 全部] */
  const counts = items => [items.filter(e => e.done).length, items.length];

  const groupOf = e => String((e && e.group) || '').trim();
  const SORT_MODES = ['added', 'len', 'pitch', 'name'];                // 加入順序 / 字數 / 最高音 / 名稱
  const strLen = t => Array.from(String(t || '')).length;
  const cmp = (x, y) => (x < y ? -1 : x > y ? 1 : 0);
  /** 沒完成的在上面、完成的沉底；同一類裡依 mode 排：added 加入順序、len 字數少的在前、pitch 最高音低的在前（沒有的最後）、name 名稱。 */
  function sortedItems(items, mode) {
    const key = e => {
      const t = String(e.text || ''), lo = t.toLowerCase();
      if (mode === 'len') return [[strLen(t), lo]];
      if (mode === 'pitch') { const v = pitchValue(e.pitch); return [[v == null ? 1 : 0, v || 0, strLen(t), lo]]; }
      if (mode === 'name') return [[lo]];
      return [[]];
    };
    const cmpArr = (a, b) => { for (let i = 0; i < Math.max(a.length, b.length); i++) { const c = cmp(a[i], b[i]); if (c) return c; } return 0; };
    return items.slice().sort((a, b) => (Number(!!a.done) - Number(!!b.done)) || cmpArr(key(a)[0], key(b)[0]) || (Number(a.added || 0) - Number(b.added || 0)) || cmp(a.id, b.id));
  }
  /** 依分組切開：[[分組名, 排好序的項目]]。未分組（''）最前面，其餘依「最早加入」順序；組內用 sortedItems(mode)。 */
  function grouped(items, mode) {
    const first = new Map();
    for (const e of items) { const g = groupOf(e), a = Number(e.added || 0); first.set(g, first.has(g) ? Math.min(first.get(g), a) : a); }
    const names = [...first.keys()].sort((x, y) => (Number(x !== '') - Number(y !== '')) || (first.get(x) - first.get(y)) || cmp(x, y));
    return names.map(g => [g, sortedItems(items.filter(e => groupOf(e) === g), mode || 'added')]);
  }

  /* ───────── 最高音 ───────── */
  const RE_PITCH = /^(#?)([A-G])(#?)(-?[0-8])$/;
  const PITCH_BASE = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
  /** 整理使用者輸入的音名：a4 / #A4 / A#4 → 'A4' / '#A4'（升記號一律放前面）。空字串 → null；格式不對 throw。 */
  function parsePitch(s) {
    s = String(s == null ? '' : s).trim().toUpperCase().replace(/♯/g, '#');
    if (!s) return null;
    const m = RE_PITCH.exec(s);
    if (!m) throw new Error('最高音請輸入像 A4、#A4、C5 這樣的音名');
    return (m[1] || m[3] ? '#' : '') + m[2] + m[4];
  }
  /** 音名 → 可比大小的半音數（C0 = 0，A4 = 57）；沒有 / 看不懂 = null。 */
  function pitchValue(p) {
    let c; try { c = parsePitch(p); } catch (e) { return null; }
    if (!c) return null;
    const sharp = c[0] === '#'; if (sharp) c = c.slice(1);
    return 12 * parseInt(c.slice(1), 10) + PITCH_BASE[c[0]] + (sharp ? 1 : 0);
  }
  /** 跟「我的最高音」比：ok 唱得到、edge 高 1～2 個半音（勉強）、high 更高、'' = 沒資料可比。 */
  function pitchLevel(p, top) {
    const v = pitchValue(p), t = pitchValue(top);
    if (v == null || t == null) return '';
    return v <= t ? 'ok' : v - t <= 2 ? 'edge' : 'high';
  }

  /** 評分顯示字（8.9 → '8.9'、9 → '9.0'）；沒有 / 不是數字回傳 ''。 */
  const ratingText = r => (typeof r === 'number' && isFinite(r) ? r.toFixed(1) : '');
  /** 使用者輸入的評分：空字串 = 清掉（null）；要是 0～10 的數字，否則 throw。 */
  function parseRating(s) {
    s = String(s == null ? '' : s).trim();
    if (!s) return null;
    const v = Number(s);
    if (!isFinite(v) || v < 0 || v > 10) throw new Error('評分要在 0 到 10 之間');
    return Math.round(v * 10) / 10;
  }

  /* ───────── 批次貼上 ───────── */
  const DECOR = '*＊=＝~～—–_＿-';
  const RE_SEP = new RegExp(`^[${DECOR}]{3,}$`);
  const RE_HEADER = new RegExp(`^[${DECOR}]{3,}\\s*(.+?)\\s*[${DECOR}]{3,}$`);
  const RE_MD_HEADER = /^#{1,6}\s+(.+)$/;
  const RE_BULLET = /^[-•·●○■*＊]\s*/;
  const RE_CHECKED = /^(?:\[[xX✓✔]\]|[☑✔✅✓√])\s*/;
  const RE_UNCHECKED = /^(?:\[\s?\]|[☐□])\s*/;
  const RE_NUMBER = /^[0-9]{1,3}[.、)）](?![0-9])\s*/;
  const RE_TAIL = /([✓✔✅☑√])\s*(10(?:\.0+)?|[0-9](?:\.[0-9]+)?)?$/;
  const RE_PITCH_TAIL = /\s+(#?[A-G]#?-?[0-8])$/;

  /** null = 不是標題；'' = 分隔線；其他 = 分組名稱。 */
  function header(line) {
    if (RE_SEP.test(line)) return '';
    const m = RE_HEADER.exec(line) || RE_MD_HEADER.exec(line);
    return m ? m[1].trim().slice(0, MAX_GROUP) : null;
  }
  function parseItem(line, songs) {
    let done = false, s = line, m = RE_BULLET.exec(s);
    if (m) s = s.slice(m[0].length);
    if ((m = RE_NUMBER.exec(s))) s = s.slice(m[0].length);
    if ((m = RE_CHECKED.exec(s))) { done = true; s = s.slice(m[0].length); }
    else if ((m = RE_UNCHECKED.exec(s))) s = s.slice(m[0].length);
    let rating = null, pitch = null;
    if (songs && (m = RE_PITCH_TAIL.exec(s)) && s.slice(0, m.index).trim()) { pitch = parsePitch(m[1]); s = s.slice(0, m.index); }
    if ((m = RE_TAIL.exec(s))) { done = true; if (m[2]) rating = Math.round(parseFloat(m[2]) * 10) / 10; s = s.slice(0, m.index); }
    if (songs) done = false;                       // 歌曲模式：✓ 的意思已經不確定，一律當成「還沒錄」
    return [s.replace(/\s{2,}/g, ' ').trim().slice(0, MAX_TEXT), done, rating, pitch];
  }
  /** 把貼上的文字拆成 [{ text, group, done, rating }]（rating 沒有就是 null）。格式說明見桌面版 itemtools.py。 */
  function parseImport(text, songs) {
    let group = ''; const out = [];
    for (const raw of String(text == null ? '' : text).split(/\r\n|[\n\r\x0b\x0c\x1c-\x1e\u0085\u2028\u2029]/)) {
      const line = raw.replace(/\ufeff/g, '').replace(/\u3000/g, ' ').replace(/\t/g, ' ').trim();
      if (!line) continue;
      const h = header(line);
      if (h !== null) { if (h) group = h; continue; }
      const [name, done, rating, pitch] = parseItem(line, !!songs);
      if (name) { const row = { text: name, group, done, rating }; if (songs) row.pitch = pitch; out.push(row); }
    }
    return out;
  }
  /** 判斷「同一個項目」用：不分大小寫與空白，去掉含英文的括號和「 - 英文名」尾巴。 */
  function dedupeKey(text) {
    let t = String(text).toLowerCase();
    t = t.replace(/[(（][^)）]*[a-z][^)）]*[)）]/g, '');
    t = t.split(/\s[-–—]\s/)[0];
    const k = t.replace(/\s+/g, '');
    return k || String(text).toLowerCase().replace(/\s+/g, '');
  }
  /** { items, dup }：要新增的項目、略過的重複數。已存在（含這次貼上裡重複）的略過；added 依貼上順序遞增。idFn 由呼叫端給。 */
  function buildImport(parsed, existing, now, idFn) {
    const have = new Set(existing.map(e => dedupeKey(e.text || ''))), items = []; let dup = 0;
    for (const p of parsed) {
      const k = dedupeKey(p.text);
      if (have.has(k)) { dup++; continue; }
      have.add(k);
      items.push(newItem(p.text, idFn(), now + items.length * ADDED_STEP, { group: p.group, rating: p.rating, done: p.done, pitch: p.pitch }));
    }
    return { items, dup };
  }
  /** 歌曲模式：依歌名把貼上的最高音補到「還沒有最高音」的項目（已存在的 + 這次新增的；不覆蓋已有的）。回傳補了幾個。 */
  function fillPitch(parsed, existing, newItems) {
    const idx = new Map();
    for (const e of [...existing, ...newItems]) { const k = dedupeKey(e.text || ''); if (!idx.has(k)) idx.set(k, e); }
    let n = 0;
    for (const p of parsed) {
      const e = p.pitch ? idx.get(dedupeKey(p.text)) : null;
      if (e && !e.pitch) { e.pitch = p.pitch; n++; }
    }
    return n;
  }

  const api = { KIND, MAX_TEXT, MAX_GROUP, isItem, urlsOf, itemsOf, newItem, ordered, counts, groupOf, grouped, sortedItems, SORT_MODES, parsePitch, pitchValue, pitchLevel, fillPitch, ratingText, parseRating, parseImport, dedupeKey, buildImport };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.NVItems = api;
})(typeof window !== 'undefined' ? window : globalThis);
