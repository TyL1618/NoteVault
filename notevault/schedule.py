"""行程表的資料規則（不依賴 Qt；與 docs/nvsched.js 行為必須一致，共用測資 tests/fixtures/schedule_cases.json）。

行程跟清單一樣放在筆記本內容的 data["entries"] 裡，用 kind == "event" 跟網址區分：
    {"id", "kind": "event", "text", "date": "YYYY-MM-DD", "start": "HH:MM" | "", "end": "HH:MM" | "",
     "note", "done", "added", "url": ""}
start 空字串 = 全天。這樣雲端同步的逐筆合併 / 刪除墓碑都不用另外處理（見 cloudmerge.py）；
`url: ""` 是給舊版看的（舊版會當成一筆空網址顯示，不會因缺欄位出錯、也不會在合併時弄丟資料）。

日期一律是「本機日曆日」的字串（不帶時區），所以比較字串就等於比較先後。
"""
from __future__ import annotations

import re
import time
import uuid
from datetime import date as _date

EVENT_KIND = "event"
MAX_TEXT = 200
MAX_NOTE = 500
SHOW_EMPTY_DAYS = 7          # 近 7 天即使沒行程也列出來（一眼看出哪天是空的）

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_WD = "一二三四五六日"        # date.weekday()：週一 = 0
PERIODS = {"allday": "全天", "dawn": "凌晨", "morning": "上午", "afternoon": "下午", "evening": "晚上"}


def is_event(e: dict) -> bool:
    return e.get("kind") == EVENT_KIND


def valid_date(s) -> bool:
    if not isinstance(s, str) or not _DATE_RE.match(s):
        return False
    try:
        _date.fromisoformat(s)
    except ValueError:
        return False
    return True


def valid_time(s) -> bool:
    return isinstance(s, str) and bool(_TIME_RE.match(s))


def clean_times(start, end) -> tuple[str, str]:
    """沒有合法開始時間 = 全天（結束也清掉）；結束必須晚於開始，否則當作沒有結束時間。"""
    start = start if valid_time(start) else ""
    end = end if (start and valid_time(end) and end > start) else ""
    return start, end


def new_event(text, date, start="", end="", note="", *, id=None, now=None) -> dict | None:
    """新行程；標題空白或日期不合法回傳 None。id / now（秒）可由呼叫端給，方便測試。"""
    t = str(text or "").strip()[:MAX_TEXT]
    if not t or not valid_date(date):
        return None
    start, end = clean_times(start, end)
    return {"id": id or uuid.uuid4().hex[:10], "kind": EVENT_KIND, "text": t, "date": date, "start": start, "end": end,
            "note": str(note or "").strip()[:MAX_NOTE], "done": False,
            "added": time.time() if now is None else now, "url": ""}


def sort_key(e: dict):
    """日期 → 全天在前 → 開始 → 結束 → 加入順序 → id。"""
    return (e.get("date") or "", e.get("start") or "", e.get("end") or "", e.get("added") or 0, e.get("id") or "")


def ordered(events: list[dict]) -> list[dict]:
    return sorted(events, key=sort_key)


def period(e: dict) -> str:
    """時段：allday / dawn(00-05) / morning(05-12) / afternoon(12-18) / evening(18-24)。"""
    s = e.get("start") or ""
    if not valid_time(s):
        return "allday"
    h = int(s[:2])
    return "dawn" if h < 5 else "morning" if h < 12 else "afternoon" if h < 18 else "evening"


def time_text(e: dict) -> str:
    s, en = clean_times(e.get("start"), e.get("end"))
    return "全天" if not s else (f"{s}–{en}" if en else s)


def _ord(d: str) -> int:
    return _date.fromisoformat(d).toordinal()


def add_days(d: str, n: int) -> str:
    return _date.fromordinal(_ord(d) + n).isoformat()


def today_str() -> str:
    return _date.today().isoformat()


def day_info(d: str, today: str) -> dict:
    """{md: '12/8', wd: '二', rel: '今天', diff: 0}；rel：今天 / 明天 / 後天 / 昨天 / 前天 / N 天後 / N 天前。"""
    dt = _date.fromisoformat(d)
    diff = _ord(d) - _ord(today)
    rel = ({0: "今天", 1: "明天", 2: "後天", -1: "昨天", -2: "前天"}.get(diff)
           or (f"{diff} 天後" if diff > 0 else f"{-diff} 天前"))
    return {"md": f"{dt.month}/{dt.day}", "wd": _WD[dt.weekday()], "rel": rel, "diff": diff}


def agenda(events: list[dict], today: str, days: int = 14) -> list[dict]:
    """近期行程，依日期分組：[{date, overdue, events}]。
    - 最前面是「已逾期」（日期早於今天、還沒完成的），overdue=True，date 是各行程自己的日期（不分組）。
    - days = 看幾天（含今天）；0 = 全部（有行程的未來日子都列出）。
    - 今天起 7 天即使沒有行程也會列出（events 是空的），之後只列有行程的日子。
    - 已完成的過去行程不顯示；已完成的今天 / 未來行程照常顯示（畫面上畫刪除線）。"""
    evs = ordered([e for e in events if valid_date(e.get("date"))])
    out: list[dict] = []
    overdue = [e for e in evs if e["date"] < today and not e.get("done")]
    if overdue:
        out.append({"date": "", "overdue": True, "events": overdue})
    last = add_days(today, days - 1) if days > 0 else ""
    by_day: dict[str, list[dict]] = {}
    for e in evs:
        if e["date"] >= today and (not last or e["date"] <= last):
            by_day.setdefault(e["date"], []).append(e)
    end = last or max([today, *by_day], key=lambda d: d)
    i = 0
    while True:
        d = add_days(today, i)
        if d > end:
            break
        if d in by_day or i < SHOW_EMPTY_DAYS:
            out.append({"date": d, "overdue": False, "events": by_day.get(d, [])})
        i += 1
    return out


def summary(events: list[dict], today: str, hhmm: str) -> dict:
    """首頁一句話：今天共幾件、還剩幾件、下一個有時間的行程。
    today_left：今天還沒完成的（全天的也算）；next：今天此刻之後、或之後日子裡，第一個「有時間」且沒完成的行程。"""
    evs = ordered([e for e in events if valid_date(e.get("date"))])
    mine = [e for e in evs if e["date"] == today]
    nxt = next((e for e in evs if not e.get("done") and e.get("start")
                and (e["date"] > today or (e["date"] == today and (e.get("end") or e["start"]) >= hhmm))), None)
    return {"today": len(mine), "today_left": sum(1 for e in mine if not e.get("done")), "next": nxt}
