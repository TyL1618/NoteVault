// 行程表規則（docs/nvsched.js）：與 Python 版 notevault/schedule.py 用同一份測資（tests/fixtures/schedule_cases.json）比對，
// 另外測 newEvent 形狀、合併不產生衝突副本、網址清單排除行程。
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const S = require('../../docs/nvsched.js');
const I = require('../../docs/nvitems.js');
const M = require('../../docs/nvmerge.js');

const F = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'fixtures', 'schedule_cases.json'), 'utf8'));
const ids = groups => groups.map(g => ({ date: g.date, overdue: g.overdue, ids: g.events.map(e => e.id) }));

test('agenda：與 Python 版完全一致（手寫情境 + 隨機模擬）', () => {
  assert.ok(F.agenda.length > 100);
  for (const c of F.agenda) for (const r of c.runs) assert.deepEqual(ids(S.agenda(c.events, F.today, r.days)), r.expect, `${c.name} / ${r.days} 天`);
});
test('summary：今天幾件 / 還剩幾件 / 下一個，與 Python 版一致', () => {
  for (const c of F.summary) for (const r of c.runs) {
    const s = S.summary(c.events, F.today, r.hhmm);
    assert.deepEqual({ today: s.today, today_left: s.today_left, next: s.next ? s.next.id : null }, r.expect);
  }
});
test('ordered / dayInfo / cleanTimes / timeText / period / validDate 與 Python 版一致', () => {
  for (const c of F.order) assert.deepEqual(S.ordered(c.events).map(e => e.id), c.expect);
  for (const c of F.day_info) assert.deepEqual(S.dayInfo(c.date, F.today), c.expect);
  for (const c of F.clean_times) { assert.deepEqual(S.cleanTimes(c.start, c.end), c.expect); assert.equal(S.timeText({ start: c.start, end: c.end }), F.time_text[F.clean_times.indexOf(c)].expect); }
  for (const c of F.period) assert.equal(S.period({ start: c.start }), c.expect);
  for (const c of F.valid_date) assert.equal(S.validDate(c.date), c.expect, String(c.date));
});

test('newEvent：整理空白 / 限制長度 / 壞日期或空標題回傳 null / 全天清掉結束時間 / 帶 url:"" 給舊版', () => {
  assert.deepEqual(S.newEvent('  開會  ', '2026-12-10', '09:00', '10:30', ' 會議室 ', 'v1', 100.5),
    { id: 'v1', kind: 'event', text: '開會', date: '2026-12-10', start: '09:00', end: '10:30', note: '會議室', done: false, added: 100.5, url: '' });
  assert.equal(S.newEvent('   ', '2026-12-10', '', '', '', 'x', 1), null);
  assert.equal(S.newEvent('x', '2026-02-30', '', '', '', 'x', 1), null);
  const allday = S.newEvent('出差', '2026-12-10', '', '10:00', '', 'x', 1);
  assert.equal(allday.start, ''); assert.equal(allday.end, '');
  assert.equal(S.newEvent('x'.repeat(999), '2026-12-10', '', '', '', 'x', 1).text.length, S.MAX_TEXT);
});

test('網址清單不含行程；行程與清單項目互不混淆', () => {
  const entries = [{ id: 'u', url: 'a.com' }, { id: 'i', kind: 'item', text: 'x' }, { id: 'v', kind: 'event', text: 'y', date: '2026-12-10' }];
  assert.deepEqual(I.urlsOf(entries).map(e => e.id), ['u']);
  assert.deepEqual(I.itemsOf(entries).map(e => e.id), ['i']);
  assert.deepEqual(S.eventsOf(entries).map(e => e.id), ['v']);
});

test('合併：行程兩邊都改 → 留較新的，不產生衝突副本', () => {
  const ev = { id: 'v1', kind: 'event', text: '開會', date: '2026-12-10', start: '09:00', end: '', note: '', done: false, added: 5, url: '', u: 1000, p: 0 };
  const base = { version: 1, entries: [ev], notes: '', sort: 'asc', tomb: [] };
  const a = JSON.parse(JSON.stringify(base)), b = JSON.parse(JSON.stringify(base));
  Object.assign(a.entries[0], { done: true, u: 2000, p: 1000 });
  Object.assign(b.entries[0], { start: '14:00', u: 3000, p: 1000 });
  const out = M.mergeNotebook(a, b, 4000);
  assert.equal(out.entries.length, 1);
  assert.equal(out.entries[0].start, '14:00');
  assert.deepEqual(M.mergeNotebook(b, a, 4000), out);
});
