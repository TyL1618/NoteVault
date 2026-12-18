"""清單（購物 / 待辦）：資料規則、清單頁操作、和網址清單互不干擾、存檔後讀得回來。offscreen，用暫存資料夾。"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtWidgets import QApplication

from notevault import checklist as C
from notevault.vault import Vault


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _page(qapp, entries=None):
    page = C.ChecklistPage()
    data = {"version": 1, "entries": list(entries or []), "notes": "", "sort": "asc"}
    page.set_data(data)
    return page, data


def test_new_item_shape_is_safe_for_old_clients():
    it = C.new_item("  牛奶  ")
    assert it["kind"] == "item" and it["text"] == "牛奶" and it["done"] is False
    assert it["url"] == "" and it["id"] and it["added"] > 0           # url 空字串：舊版當空網址顯示、不會出錯
    assert len(C.new_item("x" * 9999)["text"]) == C.MAX_TEXT


def test_ordering_puts_done_items_last_and_keeps_add_order():
    a = {"id": "a", "kind": "item", "text": "a", "done": True, "added": 1}
    b = {"id": "b", "kind": "item", "text": "b", "done": False, "added": 3}
    c = {"id": "c", "kind": "item", "text": "c", "done": False, "added": 2}
    assert [e["id"] for e in C.ordered([a, b, c])] == ["c", "b", "a"]
    assert C.counts([a, b, c]) == (1, 3)


def test_add_toggle_edit_delete(qapp):
    page, data = _page(qapp)
    changes = []
    page.changed.connect(lambda: changes.append(1))
    assert page.add_text("   ") is None and page.add_text("牛奶") is not None
    milk = page.items()[0]
    page.set_done(milk["id"], True)
    assert milk["done"] is True
    page.set_text(milk["id"], "牛奶 2 瓶")
    assert milk["text"] == "牛奶 2 瓶"
    page.set_text(milk["id"], "   ")                                   # 改成空白 = 忽略
    assert milk["text"] == "牛奶 2 瓶"
    page.delete(milk["id"])
    assert page.items() == [] and data["entries"] == []
    assert len(changes) == 4                                           # 新增、勾選、改字、刪除各一次；沒變的不通知


def test_clear_done_and_uncheck_all(qapp):
    page, _ = _page(qapp)
    for t in ("a", "b", "c"):
        page.add_text(t)
    ids = [e["id"] for e in page.items()]
    page.set_done(ids[0], True)
    page.set_done(ids[1], True)
    assert page.count_lab.text().startswith("已完成 2 / 3")
    page.uncheck_all()
    assert not any(e["done"] for e in page.items()) and not page.clear_btn.isEnabled()
    page.set_done(ids[0], True)
    page.set_done(ids[2], True)
    assert page.clear_done() == 2 and [e["id"] for e in page.items()] == [ids[1]]


def test_page_does_not_touch_urls_and_rows_follow_order(qapp):
    url = {"id": "u1", "url": "https://a.com", "memo": "", "user": "", "pw": "", "added": 1}
    page, data = _page(qapp, [url])
    page.add_text("第一個")
    page.add_text("第二個")
    first = page.items()[0]
    page.set_done(first["id"], True)
    assert page.list.count() == 2
    texts = [page.list.itemWidget(page.list.item(i)).label.text() for i in range(page.list.count())]
    assert texts == ["第二個", "第一個"]                                  # 完成的沉到下面
    assert page.uncheck_btn.isEnabled()
    page.clear_done()
    assert url in data["entries"] and len(data["entries"]) == 2        # 網址原封不動
    assert page.summary() == "清單 1"


def test_empty_state_and_no_data(qapp):
    page = C.ChecklistPage()
    page.show()
    assert page.items() == [] and page.add_text("x") is None           # 還沒載入筆記本：不能新增
    page.set_data({"version": 1, "entries": [], "notes": "", "sort": "asc"})
    assert page.empty_lab.isVisibleTo(page) and not page.list.isVisibleTo(page)
    page.add_text("x")
    assert page.list.isVisibleTo(page) and not page.empty_lab.isVisibleTo(page)
    page.close()


def test_enter_in_input_adds_item_and_clears_box(qapp):
    page, _ = _page(qapp)
    page.input.setText("買雞蛋")
    page.input.returnPressed.emit()
    assert [e["text"] for e in page.items()] == ["買雞蛋"] and page.input.text() == ""


def _view(tmp_path, monkeypatch):
    from notevault import settings
    monkeypatch.setattr(settings, "user_data_dir", lambda: tmp_path)
    from notevault.notebook_view import NotebookView
    v = Vault(tmp_path / "v")
    v.create("pass-1234")
    nb = v.add_notebook("清單測試")
    return v, nb, NotebookView(v)


def test_notebook_view_urls_and_list_are_independent_and_persist(qapp, tmp_path, monkeypatch):
    v, nb, view = _view(tmp_path, monkeypatch)
    nb_id = nb["id"] if isinstance(nb, dict) else nb
    data = v.load_notebook(nb_id)
    data["entries"].append({"id": "u1", "url": "https://a.com", "memo": "", "user": "", "pw": "", "added": 1})
    view.load(nb_id, "清單測試", data)
    view.show()
    view._set_tab(2)
    assert view.pages.currentIndex() == 2 and view.tab_list.isChecked() and not view.add_btn.isVisible()
    view.checklist.add_text("牛奶")
    view.checklist.add_text("雞蛋")
    assert view.tab_list.text() == "清單 2"
    view._set_tab(0)
    assert view.add_btn.isVisible()
    assert [e["id"] for e in view._sorted_filtered()] == ["u1"]            # 網址清單看不到清單項目
    assert view.count_lab.text() == "共 1 個網址"
    view.checklist.set_done(view.checklist.items()[0]["id"], True)
    assert view.tab_list.text() == "清單 1"
    view.flush()
    again = v.load_notebook(nb_id)
    items = [e for e in again["entries"] if e.get("kind") == "item"]
    assert sorted(e["text"] for e in items) == ["牛奶", "雞蛋"] and sum(e["done"] for e in items) == 1
    assert any(e["id"] == "u1" for e in again["entries"])
    view.close()


def test_bulk_dedupe_ignores_list_items(qapp, tmp_path, monkeypatch):
    """批次貼上的重複判斷只看網址；清單項目沒有網址欄位的實際內容，不能讓它出錯。"""
    v, nb, view = _view(tmp_path, monkeypatch)
    nb_id = nb["id"] if isinstance(nb, dict) else nb
    data = v.load_notebook(nb_id)
    view.load(nb_id, "x", data)
    view.checklist.add_text("牛奶")
    have = {e.get("url", "").strip().lower() for e in view._urls()}
    assert have == set()
    view.close()


def test_merge_does_not_make_conflict_copies_for_items():
    from notevault import cloudmerge as cm
    base = {"version": 1, "entries": [{"id": "i1", "kind": "item", "text": "牛奶", "done": False, "added": 1, "url": ""}],
            "notes": "", "sort": "asc"}
    base = cm.stamp_notebook(None, base, 1000)
    import copy
    a, b = copy.deepcopy(base), copy.deepcopy(base)
    a["entries"][0]["done"] = True
    cm.stamp_notebook(base, a, 2000)
    b["entries"][0]["text"] = "牛奶 2 瓶"
    cm.stamp_notebook(base, b, 3000)
    out = cm.merge_notebook(a, b, 4000)
    assert [(e["id"], e["text"]) for e in out["entries"]] == [("i1", "牛奶 2 瓶")]
    assert cm.merge_notebook(b, a, 4000) == out


# ───────── v0.5.0：批次貼上、分組、評分 ─────────
PASTE = "***影集***\n洛基 (Loki) ✓\n零日風暴\n===\n***未看電影***\n沙丘1   ✓ 8.3\n超人\n"


def test_import_parsed_adds_groups_rating_and_skips_duplicates(qapp):
    from notevault.itemtools import parse_import
    page, data = _page(qapp)
    page.add_text("洛基 - Loki")                                         # 已經手打過的
    changes = []
    page.changed.connect(lambda: changes.append(1))
    assert page.import_parsed(parse_import(PASTE)) == (3, 1, 0) and len(changes) == 1
    by_text = {e["text"]: e for e in page.items()}
    assert by_text["沙丘1"]["group"] == "未看電影" and by_text["沙丘1"]["rating"] == 8.3 and by_text["沙丘1"]["done"]
    assert "rating" not in by_text["超人"] and by_text["洛基 - Loki"].get("group", "") == ""
    assert page.import_parsed(parse_import(PASTE)) == (0, 4, 0) and len(changes) == 1     # 再貼一次：全部略過、不通知
    page.set_data(None)
    assert page.import_parsed(parse_import(PASTE)) == (0, 0, 0)


def test_grouped_view_headers_collapse_and_flat_view_unchanged(qapp):
    from notevault.itemtools import parse_import
    page, _ = _page(qapp)
    page.add_text("牛奶")
    assert page.list.count() == 1                                        # 沒有分組：沒有標題列（跟以前一樣）
    page.import_parsed(parse_import(PASTE))
    heads = [page.list.itemWidget(page.list.item(i)) for i in range(page.list.count())]
    names = [h.label.text() for h in heads if isinstance(h, C.GroupHeader)]
    assert [n.split()[-1] for n in names] == ["未分組", "影集", "未看電影"]    # 未分組最前，其餘依貼上順序
    n_all = page.list.count()
    page._toggle_group("影集")
    assert page.list.count() == n_all - 2                                # 影集 2 筆收起來
    page.set_data(page.data)
    assert page.list.count() == n_all                                    # 換筆記本 / 重載會全部展開


def test_rating_and_group_edit(qapp):
    page, _ = _page(qapp)
    it = page.add_text("沙丘")
    page.set_rating(it["id"], 9.0)
    assert it["rating"] == 9.0 and page.list.itemWidget(page.list.item(0)).rating_lab.text() == "★ 9.0"
    page.set_rating(it["id"], None)
    assert "rating" not in it
    page.set_group(it["id"], "  電影 ")
    assert it["group"] == "電影"
    page.set_group(it["id"], "")
    assert "group" not in it


def test_import_dialog_preview_counts(qapp):
    from notevault.dialogs import ChecklistImportDialog
    dlg = ChecklistImportDialog([C.new_item("洛基 - Loki")])
    assert not dlg.ok.isEnabled()
    dlg.text.setPlainText(PASTE)
    assert dlg.ok.isEnabled() and "偵測到 4 個項目、2 個分組" in dlg.count.text() and "1 個已存在會略過" in dlg.count.text()
    assert len(dlg.parsed()) == 4


def test_refresh_never_flashes_stray_top_level_windows(qapp):
    """v0.5.2 修的 bug：評分標籤沒帶 parent 就 setVisible(True)，會變成獨立小視窗閃一下（載入 / 每次修改存檔都閃）。"""
    from PyQt6.QtCore import QEvent, QObject
    from PyQt6.QtWidgets import QWidget
    from notevault.itemtools import parse_import

    shown = []

    class Spy(QObject):
        def eventFilter(self, obj, ev):
            if ev.type() == QEvent.Type.Show and isinstance(obj, QWidget) and obj.isWindow():
                shown.append(type(obj).__name__)
            return False

    page, _ = _page(qapp)
    page.show()
    spy = Spy()
    qapp.installEventFilter(spy)
    try:
        page.import_parsed(parse_import("***A***\n甲 ✓ 8.1\n乙 ✓ 9.0\n丙\n"))
        page.import_parsed(parse_import("***B***\n歌一 F4\n歌二 C6\n", songs=True))
        page.sort_box.setCurrentIndex(page.sort_box.findData("pitch"))
        it = page.items()[0]
        page.set_text(it["id"], "甲甲")
        page.set_done(it["id"], True)
        page.set_rating(it["id"], 7.0)
        page.set_group(it["id"], "B")
        qapp.processEvents()
    finally:
        qapp.removeEventFilter(spy)
        page.close()
    assert shown == []


# ───────── v0.6.0：歌曲（最高音、排序、我的最高音）─────────
def test_song_import_fills_pitch_and_pitch_badge_colors(qapp):
    from notevault.itemtools import parse_import
    page, _ = _page(qapp)
    page.add_text("淘汰")
    out = page.import_parsed(parse_import("***想練***\n淘汰 A4\n天后 F4\n高歌 C6\n", songs=True))
    assert out == (2, 1, 1)                                              # 加入 2、略過 1 個重複（淘汰）、補了 1 個最高音（淘汰）
    by = {e["text"]: e for e in page.items()}
    assert by["淘汰"]["pitch"] == "A4" and by["天后"]["pitch"] == "F4" and "group" not in by["淘汰"]
    assert page.import_parsed(parse_import("淘汰 A4\n", songs=True)) == (0, 1, 0)   # 已經有最高音：不覆蓋、不通知
    page.set_pitch(by["淘汰"]["id"], "#A4")
    assert by["淘汰"]["pitch"] == "#A4"
    page.set_pitch(by["淘汰"]["id"], None)
    assert "pitch" not in by["淘汰"]
    rows = {page.list.itemWidget(page.list.item(i)).label.text(): page.list.itemWidget(page.list.item(i))
            for i in range(page.list.count()) if hasattr(page.list.itemWidget(page.list.item(i)), "label")}
    assert rows["天后"].pitch_lab.text() == "♪ F4" and "唱得到" in rows["天后"].pitch_lab.toolTip()   # 預設最高音 #A4
    assert "太高" not in rows["高歌"].pitch_lab.toolTip() and "高很多" in rows["高歌"].pitch_lab.toolTip()
    assert not rows["淘汰"].pitch_lab.isVisibleTo(rows["淘汰"])


def test_sort_mode_is_remembered_per_notebook_in_local_prefs(qapp):
    prefs = {}
    page, _ = _page(qapp)
    page.pref_get = lambda k, d=None: prefs.get(k, d)
    page.pref_set = lambda k, v: prefs.__setitem__(k, v)
    page.nb_id = "nb1"
    for t in ("三個字啊", "短", "中間吧"):
        page.add_text(t)
    page.set_data(page.data)
    assert page.sort_mode() == "added"
    page.sort_box.setCurrentIndex(page.sort_box.findData("len"))
    assert prefs["item_sort"] == {"nb1": "len"}
    texts = [page.list.itemWidget(page.list.item(i)).label.text() for i in range(page.list.count())]
    assert texts == ["短", "中間吧", "三個字啊"]
    page.nb_id = "nb2"
    page.set_data(page.data)
    assert page.sort_mode() == "added" and page.sort_box.currentData() == "added"    # 別本筆記本不受影響
    page.nb_id = "nb1"
    page.set_data(page.data)
    assert page.sort_box.currentData() == "len"
    page.pref_set("top_note", "C5")
    assert page.top_note() == "C5"
