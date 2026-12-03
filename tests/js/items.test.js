// 與桌面版 tests/test_checklist.py 同概念：清單項目的資料規則（與 notevault/checklist.py 一致）+ 合併不產生衝突副本
const test = require('node:test');
const assert = require('node:assert/strict');
const I = require('../../docs/nvitems.js');
const M = require('../../docs/nvmerge.js');

test('newItem：整理空白、限制長度、空白回傳 null、帶 url:"" 給舊版', () => {
  const it = I.newItem('  牛奶  ', 'i1', 100.5);
  assert.deepEqual(it, { id: 'i1', kind: 'item', text: '牛奶', done: false, added: 100.5, url: '' });
  assert.equal(I.newItem('   ', 'x', 1), null); assert.equal(I.newItem(null, 'x', 1), null);
  assert.equal(I.newItem('x'.repeat(9999), 'x', 1).text.length, I.MAX_TEXT);
});

test('ordered：沒完成的在上面（先加在前），完成的沉到下面；counts', () => {
  const a = { id: 'a', done: true, added: 1 }, b = { id: 'b', done: false, added: 3 }, c = { id: 'c', done: false, added: 2 };
  assert.deepEqual(I.ordered([a, b, c]).map(e => e.id), ['c', 'b', 'a']);
  assert.deepEqual(I.counts([a, b, c]), [1, 3]);
  assert.deepEqual([a, b, c].map(e => e.id), ['a', 'b', 'c']);               // 不改原陣列
});

test('urlsOf / itemsOf 互相分開', () => {
  const entries = [{ id: 'u', url: 'a.com' }, I.newItem('x', 'i', 1)];
  assert.deepEqual(I.urlsOf(entries).map(e => e.id), ['u']);
  assert.deepEqual(I.itemsOf(entries).map(e => e.id), ['i']);
  assert.deepEqual(I.urlsOf(undefined), []);
});

test('清單項目兩邊同時改 → 留較新的、不產生衝突副本（網址才會）', () => {
  const mk = (extra) => Object.assign({ version: 1, entries: [], notes: '', sort: 'asc' }, extra);
  const base = M.stampNotebook(null, mk({ entries: [I.newItem('牛奶', 'i1', 1)] }), 1000);
  const a = JSON.parse(JSON.stringify(base)), b = JSON.parse(JSON.stringify(base));
  a.entries[0].done = true; M.stampNotebook(base, a, 2000);
  b.entries[0].text = '牛奶 2 瓶'; M.stampNotebook(base, b, 3000);
  const out = M.mergeNotebook(a, b, 4000);
  assert.deepEqual(out.entries.map(e => [e.id, e.text]), [['i1', '牛奶 2 瓶']]);
  assert.deepEqual(M.mergeNotebook(b, a, 4000), out);
});
