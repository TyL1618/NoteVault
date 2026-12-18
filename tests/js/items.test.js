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

/* ───────── v0.5.0：批次貼上 / 分組 / 評分（與桌面版 tests/test_itemtools.py 共用測資） ───────── */
const fs = require('node:fs'), path = require('node:path');
const CASES = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'fixtures', 'checklist_import_cases.json'), 'utf8'));

for (const c of CASES.parse) test(`parseImport：${c.name}`, () => assert.deepEqual(I.parseImport(c.input), c.expect));
for (const [text, key] of CASES.keys) test(`dedupeKey：${JSON.stringify(text)}`, () => assert.equal(I.dedupeKey(text), key));
for (const c of CASES.dedupe) test(`buildImport：${c.name}`, () => {
  let n = 0; const idFn = () => 'id' + (n++);
  const existing = c.existing.map((t, i) => I.newItem(t, 'e' + i, 1));
  const { items, dup } = I.buildImport(I.parseImport(c.input), existing, 1000, idFn);
  assert.deepEqual(items.map(i => i.text), c.expect_added); assert.equal(dup, c.expect_dup);
  assert.deepEqual(I.ordered(items), items);                                  // added 依貼上順序遞增
});

test('newItem 選填欄位：group / rating 有才寫；舊用法不變', () => {
  assert.deepEqual(I.newItem('牛奶', 'a', 1), { id: 'a', kind: 'item', text: '牛奶', done: false, added: 1, url: '' });
  assert.deepEqual(I.newItem('沙丘', 'b', 2, { group: ' 電影 ', rating: 8.3, done: true }),
    { id: 'b', kind: 'item', text: '沙丘', done: true, added: 2, url: '', group: '電影', rating: 8.3 });
});

test('grouped：未分組最前、其餘依最早加入、組內完成的沉底', () => {
  const mk = (id, group, added, done) => ({ id, group, added, done: !!done });
  const out = I.grouped([mk('b1', 'B', 5), mk('a1', 'A', 3, true), mk('a2', 'A', 9), mk('n1', '', 20), mk('b0', 'B', 1)]);
  assert.deepEqual(out.map(x => x[0]), ['', 'B', 'A']);
  assert.deepEqual(out[2][1].map(e => e.id), ['a2', 'a1']);
});

test('評分：顯示字與輸入檢查', () => {
  assert.equal(I.ratingText(8.3), '8.3'); assert.equal(I.ratingText(9), '9.0'); assert.equal(I.ratingText(null), ''); assert.equal(I.ratingText('x'), '');
  assert.equal(I.parseRating(''), null); assert.equal(I.parseRating(' 8.5 '), 8.5);
  for (const bad of ['11', '-1', 'abc']) assert.throws(() => I.parseRating(bad));
});

test('含分組 / 評分的項目兩邊同時改 → 留較新的、不產生衝突副本', () => {
  const mk = (extra) => Object.assign({ version: 1, entries: [], notes: '', sort: 'asc' }, extra);
  const base = M.stampNotebook(null, mk({ entries: [I.newItem('沙丘', 'i1', 1, { group: '電影' })] }), 1000);
  const a = JSON.parse(JSON.stringify(base)), b = JSON.parse(JSON.stringify(base));
  a.entries[0].rating = 8.9; M.stampNotebook(base, a, 2000);
  b.entries[0].done = true; M.stampNotebook(base, b, 3000);
  const out = M.mergeNotebook(a, b, 4000);
  assert.equal(out.entries.length, 1); assert.equal(out.entries[0].done, true); assert.equal(out.entries[0].group, '電影');
  assert.deepEqual(M.mergeNotebook(b, a, 4000), out);
});

/* ───────── v0.6.0：歌曲模式 / 最高音 / 排序（與 tests/test_itemtools.py 共用測資）───────── */
for (const c of CASES.songs_parse) test(`parseImport 歌曲模式：${c.name}`, () => assert.deepEqual(I.parseImport(c.input, true), c.expect));
test('歌曲模式要主動開：一般模式不解析音名', () => assert.deepEqual(I.parseImport('天后 F4\n'), [{ text: '天后 F4', group: '', done: false, rating: null }]));
for (const [t, v] of CASES.pitch_values) test(`pitchValue(${JSON.stringify(t)}) = ${v}`, () => assert.equal(I.pitchValue(t), v));
for (const [raw, canon] of CASES.pitch_parse) test(`parsePitch(${JSON.stringify(raw)})`, () => assert.equal(I.parsePitch(raw), canon));
for (const bad of CASES.pitch_bad) test(`parsePitch 拒絕 ${JSON.stringify(bad)}`, () => assert.throws(() => I.parsePitch(bad)));
for (const [p, top, lv] of CASES.pitch_level) test(`pitchLevel(${JSON.stringify(p)}, ${JSON.stringify(top)}) = ${JSON.stringify(lv)}`, () => assert.equal(I.pitchLevel(p, top), lv));
for (const c of CASES.songs_dedupe) test(`歌曲模式匯入：${c.name}`, () => {
  let n = 0; const existing = c.existing.map((e, i) => I.newItem(e.text, 'e' + i, 1, { pitch: e.pitch }));
  const parsed = I.parseImport(c.input, true), { items, dup } = I.buildImport(parsed, existing, 1, () => 'n' + (n++)), filled = I.fillPitch(parsed, existing, items);
  assert.deepEqual(items.map(i => ({ text: i.text, pitch: i.pitch })), c.expect_added);
  assert.deepEqual(existing.map(i => ({ text: i.text, pitch: i.pitch })), c.expect_existing);
  assert.equal(dup, c.expect_dup); assert.equal(filled, c.expect_filled);
});
for (const c of CASES.sort) test(`sortedItems：${c.title}`, () => {
  const items = c.items.map(i => Object.assign({ kind: 'item' }, i));
  for (const mode of I.SORT_MODES) assert.deepEqual(I.sortedItems(items, mode).map(e => e.id), c[mode], mode);
  assert.deepEqual(I.grouped(items, 'len').find(x => x[0] === '')[1].map(e => e.id), c.len);
});
