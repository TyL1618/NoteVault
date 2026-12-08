"""產生 Python ↔ JavaScript 行程表規則一致性的測試資料 tests/fixtures/schedule_cases.json。

expect 由 notevault/schedule.py 算出；JS 版（docs/nvsched.js）的測試要得出一模一樣的結果。
規則一變動才需要重跑並提交。
"""
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from notevault import schedule as S  # noqa: E402

TODAY = "2026-12-08"      # 週二
rng = random.Random(20261208)


def ev(i, date, start="", end="", done=False, added=None):
    return {"id": f"v{i:03d}", "kind": "event", "text": f"事件{i}", "date": date, "start": start, "end": end, "note": "",
            "done": done, "added": float(i if added is None else added), "url": ""}


def ids(groups):
    return [{"date": g["date"], "overdue": g["overdue"], "ids": [e["id"] for e in g["events"]]} for g in groups]


def main():
    out = {"today": TODAY, "agenda": [], "day_info": [], "summary": [], "clean_times": [], "period": [], "time_text": [], "valid_date": [], "order": []}

    hand = [
        ("沒有行程", []),
        ("只有今天", [ev(1, TODAY, "09:00", "10:00"), ev(2, TODAY), ev(3, TODAY, "08:00")]),
        ("逾期未完成 + 逾期已完成（不顯示）", [ev(1, "2026-12-05", "10:00"), ev(2, "2026-12-06", done=True), ev(3, "2026-12-07")]),
        ("遠方的行程", [ev(1, "2026-12-30", "10:00"), ev(2, "2027-01-15"), ev(3, "2026-12-09", "18:30")]),
        ("跨年與閏日", [ev(1, "2026-12-31", "23:59"), ev(2, "2027-01-01"), ev(3, "2028-02-29")]),
        ("同一天排序：全天 → 開始 → 結束 → 加入順序", [ev(1, "2026-12-09", "09:00", "11:00"), ev(2, "2026-12-09", "09:00", "10:00"),
                                                  ev(3, "2026-12-09"), ev(4, "2026-12-09", "09:00", "10:00", added=0)]),
        ("已完成的未來行程仍顯示", [ev(1, "2026-12-10", "09:00", done=True), ev(2, "2026-12-08", "07:00", done=True)]),
        ("壞資料：日期不合法會被略過", [ev(1, "2026-13-40"), ev(2, ""), {"id": "x", "kind": "event", "text": "沒日期"}, ev(3, "2026-12-09")]),
    ]
    for name, evs in hand:
        out["agenda"].append({"name": name, "events": evs, "runs": [{"days": d, "expect": ids(S.agenda(evs, TODAY, d))} for d in (0, 1, 7, 14, 30)]})

    for k in range(120):                      # 隨機模擬
        evs = []
        for i in range(rng.randint(0, 14)):
            d = S.add_days(TODAY, rng.randint(-6, 45))
            if rng.random() < .4:
                s, e = "", ""
            else:
                h = rng.randint(0, 23)
                s = f"{h:02d}:{rng.choice(['00', '15', '30', '45'])}"
                e = rng.choice(["", f"{min(h + 1, 23):02d}:{rng.choice(['00', '30', '59'])}"])
            evs.append(ev(i, d, s, e, done=rng.random() < .25, added=rng.randint(0, 5)))
        out["agenda"].append({"name": f"隨機 {k}", "events": evs, "runs": [{"days": d, "expect": ids(S.agenda(evs, TODAY, d))} for d in (0, 7, 14, 30)]})
        runs = []
        for hhmm in ("00:00", "09:30", "12:00", "18:45", "23:59"):
            nxt = S.summary(evs, TODAY, hhmm)
            runs.append({"hhmm": hhmm, "expect": {"today": nxt["today"], "today_left": nxt["today_left"], "next": nxt["next"]["id"] if nxt["next"] else None}})
        out["summary"].append({"events": evs, "runs": runs})
        out["order"].append({"events": evs, "expect": [e["id"] for e in S.ordered(evs)]})

    for d in ("2026-12-08", "2026-12-09", "2026-12-10", "2026-12-07", "2026-12-06", "2026-12-20", "2026-11-01", "2027-01-01", "2028-02-29", "2026-12-14"):
        out["day_info"].append({"date": d, "expect": S.day_info(d, TODAY)})
    for a, b in [("", ""), ("09:00", ""), ("09:00", "10:00"), ("09:00", "09:00"), ("09:00", "08:00"), ("", "10:00"), ("9:00", "10:00"),
                 ("24:00", ""), ("23:59", "23:59"), ("00:00", "00:01"), ("09:00", "abc"), (None, None)]:
        out["clean_times"].append({"start": a, "end": b, "expect": list(S.clean_times(a, b))})
        out["time_text"].append({"start": a, "end": b, "expect": S.time_text({"start": a, "end": b})})
    for s in ("", "00:00", "04:59", "05:00", "11:59", "12:00", "17:59", "18:00", "23:59", "bad"):
        out["period"].append({"start": s, "expect": S.period({"start": s})})
    for d in ("2026-12-08", "2026-02-29", "2028-02-29", "2026-13-01", "2026-12-32", "2026-1-1", "", None, "20261208"):
        out["valid_date"].append({"date": d, "expect": S.valid_date(d)})

    dst = ROOT / "tests" / "fixtures" / "schedule_cases.json"
    dst.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {dst} ({dst.stat().st_size // 1024} KB, {len(out['agenda'])} agenda cases)")


if __name__ == "__main__":
    main()
