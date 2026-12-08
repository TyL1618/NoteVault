/* NoteVault PWA · 行程表的資料規則：與桌面版 notevault/schedule.py 行為必須一致（共用測資 tests/fixtures/schedule_cases.json）。
 * 行程放在筆記本內容的 entries 裡，用 kind === 'event' 跟網址區分：
 *   { id, kind:'event', text, date:'YYYY-MM-DD', start:'HH:MM'|'', end:'HH:MM'|'', note, done, added, url:'' }
 * start 為空 = 全天。日期是「本機日曆日」字串（不帶時區），比較字串就等於比較先後。
 * 純邏輯（不碰 DOM），Node 與瀏覽器共用。 */
(function (root) {
  'use strict';
  const KIND = 'event';
  const MAX_TEXT = 200, MAX_NOTE = 500, SHOW_EMPTY_DAYS = 7;
  const WD = '日一二三四五六';                       // Date.getUTCDay()：週日 = 0
  const PERIODS = { allday: '全天', dawn: '凌晨', morning: '上午', afternoon: '下午', evening: '晚上' };

  const isEvent = e => !!e && e.kind === KIND;
  const eventsOf = entries => (entries || []).filter(isEvent);

  const utc = d => { const [y, m, dd] = d.split('-').map(Number); return Date.UTC(y, m - 1, dd); };
  const validDate = s => {
    if (typeof s !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(s)) return false;
    const [y, m, d] = s.split('-').map(Number), t = new Date(Date.UTC(y, m - 1, d));
    return t.getUTCFullYear() === y && t.getUTCMonth() === m - 1 && t.getUTCDate() === d;
  };
  const validTime = s => typeof s === 'string' && /^([01]\d|2[0-3]):[0-5]\d$/.test(s);

  /** 沒有合法開始時間 = 全天（結束也清掉）；結束必須晚於開始，否則當作沒有結束時間。 */
  function cleanTimes(start, end) {
    const s = validTime(start) ? start : '';
    return [s, (s && validTime(end) && end > s) ? end : ''];
  }

  /** 新行程；標題空白或日期不合法回傳 null。id / now（秒）由呼叫端給，方便測試。 */
  function newEvent(text, date, start, end, note, id, now) {
    const t = String(text == null ? '' : text).trim().slice(0, MAX_TEXT);
    if (!t || !validDate(date)) return null;
    const [s, e] = cleanTimes(start, end);
    return { id, kind: KIND, text: t, date, start: s, end: e, note: String(note == null ? '' : note).trim().slice(0, MAX_NOTE), done: false, added: now, url: '' };
  }

  const cmp = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
  /** 日期 → 全天在前 → 開始 → 結束 → 加入順序 → id */
  const compare = (a, b) => cmp(a.date || '', b.date || '') || cmp(a.start || '', b.start || '') || cmp(a.end || '', b.end || '')
    || (Number(a.added || 0) - Number(b.added || 0)) || cmp(a.id || '', b.id || '');
  const ordered = events => events.slice().sort(compare);

  /** 時段：allday / dawn(00-05) / morning(05-12) / afternoon(12-18) / evening(18-24) */
  function period(e) {
    const s = e.start || '';
    if (!validTime(s)) return 'allday';
    const h = Number(s.slice(0, 2));
    return h < 5 ? 'dawn' : h < 12 ? 'morning' : h < 18 ? 'afternoon' : 'evening';
  }
  function timeText(e) {
    const [s, en] = cleanTimes(e.start, e.end);
    return !s ? '全天' : (en ? s + '–' + en : s);
  }

  const addDays = (d, n) => new Date(utc(d) + n * 86400000).toISOString().slice(0, 10);
  const pad = n => String(n).padStart(2, '0');
  /** 本機今天（不是 UTC 的今天） */
  const todayStr = (now) => { const t = now || new Date(); return `${t.getFullYear()}-${pad(t.getMonth() + 1)}-${pad(t.getDate())}`; };
  const hhmmNow = (now) => { const t = now || new Date(); return `${pad(t.getHours())}:${pad(t.getMinutes())}`; };

  /** { md:'12/8', wd:'二', rel:'今天', diff:0 }；rel：今天 / 明天 / 後天 / 昨天 / 前天 / N 天後 / N 天前 */
  function dayInfo(d, today) {
    const t = new Date(utc(d)), diff = Math.round((utc(d) - utc(today)) / 86400000);
    const fixed = { 0: '今天', 1: '明天', 2: '後天', '-1': '昨天', '-2': '前天' }[diff];
    return { md: (t.getUTCMonth() + 1) + '/' + t.getUTCDate(), wd: WD[t.getUTCDay()], rel: fixed || (diff > 0 ? diff + ' 天後' : (-diff) + ' 天前'), diff };
  }

  /** 近期行程，依日期分組：[{date, overdue, events}]（規則同 schedule.py agenda）。
   *  days = 看幾天（含今天），0 = 全部；今天起 7 天沒行程也列出，之後只列有行程的日子；已完成的過去行程不顯示。 */
  function agenda(events, today, days) {
    const evs = ordered(events.filter(e => validDate(e.date)));
    const out = [];
    const overdue = evs.filter(e => e.date < today && !e.done);
    if (overdue.length) out.push({ date: '', overdue: true, events: overdue });
    const last = days > 0 ? addDays(today, days - 1) : '';
    const byDay = new Map();
    for (const e of evs) if (e.date >= today && (!last || e.date <= last)) { if (!byDay.has(e.date)) byDay.set(e.date, []); byDay.get(e.date).push(e); }
    const end = last || [today, ...byDay.keys()].reduce((m, d) => (d > m ? d : m));
    for (let i = 0; ; i++) {
      const d = addDays(today, i);
      if (d > end) break;
      if (byDay.has(d) || i < SHOW_EMPTY_DAYS) out.push({ date: d, overdue: false, events: byDay.get(d) || [] });
    }
    return out;
  }

  /** 首頁一句話：今天共幾件、還剩幾件、下一個有時間的行程 */
  function summary(events, today, hhmm) {
    const evs = ordered(events.filter(e => validDate(e.date)));
    const mine = evs.filter(e => e.date === today);
    const next = evs.find(e => !e.done && e.start && (e.date > today || (e.date === today && (e.end || e.start) >= hhmm))) || null;
    return { today: mine.length, today_left: mine.filter(e => !e.done).length, next };
  }

  const api = { KIND, MAX_TEXT, MAX_NOTE, SHOW_EMPTY_DAYS, PERIODS, isEvent, eventsOf, validDate, validTime, cleanTimes, newEvent, compare, ordered,
    period, timeText, addDays, todayStr, hhmmNow, dayInfo, agenda, summary };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.NVSched = api;
})(typeof window !== 'undefined' ? window : globalThis);
