"""行程表：資料規則（含與 JS 共用的測資）、合併不產生衝突副本、網址清單排除行程、桌面版行程表頁的操作與存檔。offscreen + 暫存資料夾。"""
import copy
import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtWidgets import QApplication

from notevault import cloudmerge as cm
from notevault import schedule as S
from notevault.widgets import HIDDEN_ROLE
from notevault.vault import Vault

FIX = json.loads((Path(__file__).parent / "fixtures" / "schedule_cases.json").read_text(encoding="utf-8"))
TODAY = FIX["today"]


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _ids(groups):
    return [{"date": g["date"], "overdue": g["overdue"], "ids": [e["id"] for e in g["events"]]} for g in groups]


# ───────── 資料規則 ─────────
def test_shared_fixture_matches_python_rules():
    """測資是 Python 產生的，這裡確認規則沒被改壞（JS 那邊用同一份測資比對）。"""
    for c in FIX["agenda"]:
        for r in c["runs"]:
            assert _ids(S.agenda(c["events"], TODAY, r["days"])) == r["expect"], (c["name"], r["days"])
    for c in FIX["summary"]:
        for r in c["runs"]:
            s = S.summary(c["events"], TODAY, r["hhmm"])
            assert {"today": s["today"], "today_left": s["today_left"], "next": s["next"]["id"] if s["next"] else None} == r["expect"]
    for c in FIX["day_info"]:
        assert S.day_info(c["date"], TODAY) == c["expect"]


def test_new_event_shape_is_safe_for_old_clients():
    e = S.new_event("  開會  ", "2026-12-10", "09:00", "10:30", " 會議室 ")
    assert e["kind"] == "event" and e["text"] == "開會" and e["note"] == "會議室" and e["done"] is False
    assert e["url"] == "" and e["id"] and e["added"] > 0              # url 空字串：舊版當空網址顯示、不會出錯
    assert S.new_event("   ", "2026-12-10") is None and S.new_event("x", "2026-02-30") is None and S.new_event("x", "") is None
    allday = S.new_event("出差", "2026-12-10", "", "10:00")
    assert allday["start"] == "" and allday["end"] == ""              # 全天沒有結束時間
    assert S.new_event("x", "2026-12-10", "10:00", "09:00")["end"] == ""   # 結束早於開始 = 當作沒有


def test_agenda_groups_days_and_overdue():
    evs = [S.new_event("逾期", "2026-12-05", id="a", now=1), S.new_event("今天晚上", TODAY, "19:00", id="b", now=2),
           S.new_event("今天全天", TODAY, id="c", now=3), S.new_event("三週後", "2026-12-29", "10:00", id="d", now=4)]
    evs.append(dict(S.new_event("已完成的逾期", "2026-12-06", id="e", now=5), done=True))
    g = S.agenda(evs, TODAY, 14)
    assert g[0]["overdue"] and [e["id"] for e in g[0]["events"]] == ["a"]                 # 已完成的逾期不顯示
    assert g[1]["date"] == TODAY and [e["id"] for e in g[1]["events"]] == ["c", "b"]     # 全天在前
    assert [x["date"] for x in g[1:]] == [S.add_days(TODAY, i) for i in range(7)]       # 近 7 天即使空也列出
    assert "2026-12-29" not in [x["date"] for x in S.agenda(evs, TODAY, 14)]            # 14 天看不到三週後
    far = S.agenda(evs, TODAY, 0)
    assert far[-1]["date"] == "2026-12-29" and far[-1]["events"][0]["id"] == "d"        # 「全部」：只多列有行程的日子
    assert len(far) == 1 + 7 + 1


def test_summary_next_skips_finished_and_allday():
    evs = [S.new_event("早會", TODAY, "09:00", "10:00", id="a", now=1), S.new_event("全天", TODAY, id="b", now=2),
           S.new_event("午餐", TODAY, "12:00", id="c", now=3), S.new_event("明天", S.add_days(TODAY, 1), "08:00", id="d", now=4)]
    s = S.summary(evs, TODAY, "09:30")
    assert (s["today"], s["today_left"], s["next"]["id"]) == (3, 3, "a")                 # 09:30 還在早會（結束 10:00）裡
    assert S.summary(evs, TODAY, "10:01")["next"]["id"] == "c"
    assert S.summary(evs, TODAY, "13:00")["next"]["id"] == "d"                           # 今天沒有了 → 明天的
    evs[0]["done"] = True
    assert S.summary(evs, TODAY, "08:00")["next"]["id"] == "c" and S.summary(evs, TODAY, "08:00")["today_left"] == 2


# ───────── 合併 / 網址清單 ─────────
def test_merge_does_not_make_conflict_copies_for_events():
    base = {"version": 1, "entries": [S.new_event("開會", "2026-12-10", "09:00", id="v1", now=1)], "notes": "", "sort": "asc"}
    base = cm.stamp_notebook(None, base, 1000)
    a, b = copy.deepcopy(base), copy.deepcopy(base)
    a["entries"][0]["done"] = True
    cm.stamp_notebook(base, a, 2000)
    b["entries"][0]["start"] = "14:00"
    cm.stamp_notebook(base, b, 3000)
    out = cm.merge_notebook(a, b, 4000)
    assert [(e["id"], e["start"]) for e in out["entries"]] == [("v1", "14:00")]
    assert cm.merge_notebook(b, a, 4000) == out


def test_notebook_view_urls_exclude_events(qapp, tmp_path, monkeypatch):
    from notevault import settings
    monkeypatch.setattr(settings, "user_data_dir", lambda: tmp_path)
    from notevault.notebook_view import NotebookView
    v = Vault(tmp_path / "v")
    v.create("pass-1234")
    nb = v.add_notebook("x")
    nb_id = nb["id"] if isinstance(nb, dict) else nb
    data = v.load_notebook(nb_id)
    data["entries"] += [{"id": "u1", "url": "https://a.com", "memo": "", "user": "", "pw": "", "added": 1},
                        S.new_event("開會", TODAY, id="v1", now=2)]
    view = NotebookView(v)
    view.load(nb_id, "x", data)
    assert [e["id"] for e in view._urls()] == ["u1"] and view.count_lab.text() == "共 1 個網址"
    view.close()


# ───────── 桌面版行程表頁 ─────────
@pytest.fixture
def page(qapp, tmp_path, monkeypatch):
    from notevault import settings
    monkeypatch.setattr(settings, "user_data_dir", lambda: tmp_path)
    from notevault.schedule_ui import SchedulePage
    v = Vault(tmp_path / "v")
    v.create("pass-1234")
    a, b = v.add_notebook("工作"), v.add_notebook("生活")
    a, b = (x["id"] if isinstance(x, dict) else x for x in (a, b))
    da, db = v.load_notebook(a), v.load_notebook(b)
    da["entries"] += [S.new_event("週會", TODAY, "09:30", "10:30", id="w1", now=1), S.new_event("逾期", S.add_days(TODAY, -3), id="w2", now=2)]
    db["entries"] += [S.new_event("健身", TODAY, "19:30", id="l1", now=3), {"id": "u1", "url": "https://a.com", "added": 1},
                      {"id": "i1", "kind": "item", "text": "牛奶", "done": False, "added": 1, "url": ""}]
    v.save_notebook(a, da)
    v.save_notebook(b, db)
    p = SchedulePage(v)
    p.reload()
    p.ids = (a, b)
    yield p, v
    p.close()


def test_page_collects_events_from_all_notebooks_only(page):
    p, v = page
    assert sorted(e["id"] for e in p.events()) == ["l1", "w1", "w2"]            # 兩本筆記本都有；網址與清單項目不算


def test_page_toggle_done_persists_to_the_right_notebook(page):
    p, v = page
    ev = next(e for e in p.events() if e["id"] == "l1")
    p._set_done(ev, True)
    again = v.load_notebook(p.ids[1])
    assert next(e for e in again["entries"] if e["id"] == "l1")["done"] is True
    assert any(e["id"] == "u1" for e in again["entries"]) and any(e["id"] == "i1" for e in again["entries"])   # 其他資料不受影響
    assert next(e for e in v.load_notebook(p.ids[0])["entries"] if e["id"] == "w1")["done"] is False


def test_page_delete_and_range(page):
    p, v = page
    p.delete_event(next(e for e in p.events() if e["id"] == "w1"), ask=False)
    assert "w1" not in [e["id"] for e in v.load_notebook(p.ids[0])["entries"]]
    assert sorted(e["id"] for e in p.events()) == ["l1", "w2"]
    for n in (7, 14, 30, 0):
        p.set_days(n)
        assert p.chips[n].isChecked()


def test_event_dialog_roundtrip(qapp):
    from notevault.schedule_ui import EventDialog
    nbs = [{"id": "a", "name": "工作"}, {"id": "b", "name": "生活"}]
    d0 = EventDialog(nbs, None, None, default_date="2026-12-10")
    assert d0.nb.currentData() is None and d0.nb.count() == 3                       # 預設「不指定」：筆記本是選填
    d0.text.setText("獨立行程")
    d0._submit()
    assert d0.result() == d0.DialogCode.Accepted and d0.result_data()["nb_id"] is None
    d = EventDialog(nbs, None, "b", default_date="2026-12-10")
    assert d.nb.currentData() == "b" and d.date.date().toString("yyyy-MM-dd") == "2026-12-10"
    d.text.setText("看牙醫")
    d.allday.setChecked(False)
    d.end_chk.setChecked(True)
    r = d.result_data()
    assert r["text"] == "看牙醫" and r["start"] == "09:00" and r["end"] == "10:00" and r["nb_id"] == "b"
    d.allday.setChecked(True)
    r = d.result_data()
    assert r["start"] == "" and r["end"] == ""
    ev = S.new_event("既有", "2026-12-11", "08:00", "09:00", "備註", id="v1", now=1)
    d2 = EventDialog(nbs[:1], ev, "a")
    assert d2.text.text() == "既有" and d2.note.text() == "備註" and not d2.nb.isEnabled() and not d2.allday.isChecked()


# ───────── 主視窗整合 ─────────
@pytest.fixture
def win(qapp, monkeypatch, tmp_path):
    from notevault import app as main
    from notevault import settings
    monkeypatch.setattr(settings, "user_data_dir", lambda: tmp_path)
    monkeypatch.setattr(main, "save_settings", lambda s: None)
    v = Vault(tmp_path / "vault")
    v.create("pass-1234")
    nb = v.add_notebook("工作")
    nb_id = nb["id"] if isinstance(nb, dict) else nb
    d = v.load_notebook(nb_id)
    d["entries"].append(S.new_event("週會", S.today_str(), "09:30", id="w1", now=1))
    v.save_notebook(nb_id, d)
    v.lock()
    w = main.MainWindow(v)
    monkeypatch.setattr(w, "authenticate", lambda *a, **k: (v.unlock("pass-1234"), True)[1])
    w.nb_id = nb_id
    yield w
    w.view.nb_id = None
    w.close()


def test_window_schedule_button_switches_pages_and_lock_clears(win):
    w = win
    w.show()
    w.open_schedule()
    assert w._schedule_visible() and w.schedule_btn.isChecked()
    assert [e["id"] for e in w.schedule.events()] == ["w1"]
    w._open_item(w._item_for(w.nb_id))                                  # 開一本筆記本 → 離開行程表
    assert not w._schedule_visible() and not w.schedule_btn.isChecked() and w.stack.currentWidget() is w.view
    assert w.view.data["entries"][0]["id"] == "w1" and w.view._urls() == []        # 行程在筆記本裡，但不算網址
    w.open_schedule()
    assert w._open_id is None                                           # 行程表開著時不會同時開著某一本筆記本（避免各存各的互相覆蓋）
    w.lock_all()
    assert not w.schedule_btn.isChecked() and w.schedule.events() == []


def test_window_schedule_edit_does_not_get_overwritten_by_notebook_view(win):
    """先在筆記本裡有未存的修改、再切到行程表：切換前會先存好，行程表改完後再開那本筆記本，兩邊的修改都還在。"""
    w = win
    w._open_item(w._item_for(w.nb_id))
    w.view.notes.setPlainText("筆記內容")
    w.open_schedule()
    ev = w.schedule.events()[0]
    w.schedule._set_done(ev, True)
    w._open_item(w._item_for(w.nb_id))
    assert w.view.data["notes"] == "筆記內容"
    assert next(e for e in w.view.data["entries"] if e["id"] == "w1")["done"] is True


# ───────── v0.4.1：行程獨立（不必選筆記本）、隱藏的筆記本不顯示行程 ─────────
def _stub_dialog(monkeypatch, nb_id, text="獨立行程"):
    from notevault import schedule_ui
    class Fake:
        DialogCode = schedule_ui.EventDialog.DialogCode
        def __init__(self, *a, **k): pass
        def exec(self): return self.DialogCode.Accepted
        def result_data(self):
            return {"text": text, "date": TODAY, "start": "", "end": "", "note": "", "nb_id": nb_id}
    monkeypatch.setattr(schedule_ui, "EventDialog", Fake)


def test_add_event_without_notebook_goes_to_schedule_notebook(page, monkeypatch):
    from notevault.vault import SCHEDULE_ID
    p, v = page
    assert v.schedule_notebook() is None
    _stub_dialog(monkeypatch, None)
    p.add_event()
    assert v.schedule_notebook()["id"] == SCHEDULE_ID
    assert [e["text"] for e in v.load_notebook(SCHEDULE_ID)["entries"]] == ["獨立行程"]
    assert "獨立行程" in [e["text"] for e in p.events()]
    assert all(e.get("text") != "獨立行程" for nb in p.ids for e in v.load_notebook(nb)["entries"])     # 沒有混進任何一本筆記本
    p.reload()
    assert "獨立行程" in [e["text"] for e in p.events()]                           # 重新讀也在
    ev = next(e for e in p.events() if e["text"] == "獨立行程")
    p._set_done(ev, True)
    assert v.load_notebook(SCHEDULE_ID)["entries"][0]["done"] is True


def test_add_event_with_notebook_is_optional_choice(page, monkeypatch):
    p, v = page
    _stub_dialog(monkeypatch, p.ids[1], "跟著生活")
    p.add_event()
    assert "跟著生活" in [e.get("text") for e in v.load_notebook(p.ids[1])["entries"]]
    assert v.schedule_notebook() is None                                           # 沒選就不會建立行程表系統筆記本


def test_page_works_with_no_notebooks_at_all(qapp, tmp_path, monkeypatch):
    from notevault.schedule_ui import SchedulePage
    v = Vault(tmp_path / "v")
    v.create("pass-1234")
    p = SchedulePage(v)
    p.reload()
    assert p.add_btn.isEnabled() and p.events() == []
    _stub_dialog(monkeypatch, None, "第一筆")
    p.add_event()
    assert [e["text"] for e in p.events()] == ["第一筆"]
    p.clear()
    assert not p.add_btn.isEnabled() and p.events() == []
    p.close()


def test_events_of_hidden_notebooks_are_not_shown_until_revealed(page):
    p, v = page
    v.set_notebooks_hidden([p.ids[0]], True)
    p.reload()
    assert sorted(e["id"] for e in p.events()) == ["l1"]                           # 「工作」被隱藏：w1 w2 不顯示
    v.show_hidden = True
    p.reload()
    assert sorted(e["id"] for e in p.events()) == ["l1", "w1", "w2"]


# ───────── 主視窗：隱藏 ─────────
def test_window_hide_selected_multi_and_reveal(win):
    w = win
    w.show()
    w.vault.unlock("pass-1234")
    n2 = w.vault.add_notebook("私人")["id"]
    n3 = w.vault.add_notebook("日記")["id"]
    w.reload_notebooks()
    assert w.nb_list.count() == 3
    items = [w._item_for(n2), w._item_for(n3)]
    w.set_hidden(items, True)
    assert w.nb_list.count() == 1 and w.nb_list.item(0).text() == "工作"           # 名稱完全從清單消失
    assert not w.reveal_btn.isVisible()
    w.vault.show_hidden = True
    w.reload_notebooks()
    assert w.nb_list.count() == 3 and w.reveal_btn.isVisible()
    assert w._item_for(n2).data(HIDDEN_ROLE) is True and w._item_for(w.nb_id).data(HIDDEN_ROLE) is False
    w.hide_revealed()
    assert w.nb_list.count() == 1 and not w.reveal_btn.isVisible()
    w.vault.show_hidden = True
    w.reload_notebooks()
    w.lock_all()                                                                   # 鎖定也會收回「暫時顯示」
    assert w.nb_list.count() == 1 and w.vault.show_hidden is False


def test_window_hiding_the_open_notebook_closes_it(win):
    w = win
    w.show()
    w._open_item(w._item_for(w.nb_id))
    assert w._open_id == w.nb_id
    w.set_hidden([w._item_for(w.nb_id)], True)
    assert w._open_id is None and w.view.nb_id is None and w.nb_list.count() == 0


def test_window_hidden_manager_forces_password_and_applies(win, monkeypatch):
    from notevault import app as main
    w = win
    w.show()
    seen = {}
    monkeypatch.setattr(w, "authenticate", lambda title, msg="", force=False: seen.setdefault("force", force) or True)
    class FakeDlg:
        changed = True
        def __init__(self, vault, parent=None): vault.set_notebooks_hidden([w.nb_id], True)
        def exec(self): return 1
    monkeypatch.setattr(main, "HiddenDialog", FakeDlg)
    w.open_hidden_manager()
    assert seen["force"] is True and w.nb_list.count() == 0


def test_hidden_dialog_toggles_and_reveal(qapp, tmp_path):
    from notevault.dialogs import HiddenDialog
    v = Vault(tmp_path / "v")
    v.create("pass-1234")
    a, b = v.add_notebook("A")["id"], v.add_notebook("B")["id"]
    d = HiddenDialog(v)
    d.rows[a].click()
    assert d.changed and [n["name"] for n in v.notebooks()] == ["B"] and "已隱藏" in d.rows[a].text()
    d.reveal.setChecked(True)
    assert v.show_hidden and [n["name"] for n in v.notebooks()] == ["A", "B"]
    d.rows[a].click()
    assert [n["name"] for n in v.notebooks(include_hidden=True)] == ["A", "B"] and not any(n.get("hidden") for n in v.notebooks(include_hidden=True))
    d.close()
