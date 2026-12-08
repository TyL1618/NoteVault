/* NoteVault PWA · 清單（購物 / 待辦）的資料規則：與桌面版 notevault/checklist.py 的資料部分一致。
 * 清單項目放在筆記本內容的 entries 裡，用 kind === 'item' 跟網址區分：{ id, kind:'item', text, done, added, url:'' }。
 * 這樣雲端同步的逐筆合併 / 刪除墓碑不用另外處理（nvmerge.js）；url:'' 是給舊版看的（舊版當成空網址，不會因缺欄位出錯）。
 * 純邏輯（不碰 DOM），Node 與瀏覽器共用。 */
(function (root) {
  'use strict';
  const KIND = 'item';
  const MAX_TEXT = 500;

  const isItem = e => !!e && e.kind === KIND;
  const urlsOf = entries => (entries || []).filter(e => !isItem(e) && !(e && e.kind === 'event'));      // 行程（kind === 'event'）也不是網址，見 nvsched.js
  const itemsOf = entries => (entries || []).filter(isItem);

  /** 新項目；text 空白回傳 null。id / now（秒，可含小數）由呼叫端給，方便測試。 */
  function newItem(text, id, now) {
    const t = String(text == null ? '' : text).trim().slice(0, MAX_TEXT);
    if (!t) return null;
    return { id, kind: KIND, text: t, done: false, added: now, url: '' };
  }

  /** 沒完成的在上面（先加的在前），完成的沉到下面。 */
  function ordered(items) {
    return items.slice().sort((a, b) => (Number(!!a.done) - Number(!!b.done)) || (Number(a.added || 0) - Number(b.added || 0)) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
  }

  /** [已完成, 全部] */
  const counts = items => [items.filter(e => e.done).length, items.length];

  const api = { KIND, MAX_TEXT, isItem, urlsOf, itemsOf, newItem, ordered, counts };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.NVItems = api;
})(typeof window !== 'undefined' ? window : globalThis);
