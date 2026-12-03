"""主視窗冒煙測試（offscreen）：新增筆記本、解鎖、新增網址、排序、多選複製、鎖定。
一律用暫存資料夾（NOTEVAULT_DATA），不碰使用者真正的 %AppData%\\NoteVault。"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import QApplication

from notevault import settings
from notevault.vault import Vault
from version import APP_VERSION


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def win(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "user_data_dir", lambda: tmp_path)
    v = Vault(tmp_path / "vault")
    v.create("pass-1234")
    v.set_setting("stay_unlocked", False)        # 舊的「每次都問 / 刪完就鎖」行為由這份 fixture 測；新預設另有測試
    v.lock()
    from notevault import app as main
    monkeypatch.setattr(main, "save_settings", lambda s: None)
    w = main.MainWindow(v)
    # 不彈密碼視窗：直接模擬「驗證成功」
    monkeypatch.setattr(w, "authenticate", lambda *a, **k: (v.unlock("pass-1234"), True)[1])
    yield w
    w.view.nb_id = None
    w.close()


def test_builds(win):
    assert APP_VERSION in win.windowTitle()
    assert not win.windowIcon().isNull()
    assert win.stack.currentIndex() == 0          # 一開始是鎖定畫面


def test_notebook_flow(win):
    win.new_notebook()
    assert win.nb_list.count() == 1
    item = win.nb_list.item(0)
    item.setText("旅遊資料")                      # 模擬改名
    assert win.vault.notebooks()[0]["name"] == "旅遊資料"
    win._open_item(item)
    assert win.stack.currentIndex() == 1 and win.vault.unlocked

    v = win.view
    for url, memo in (("www.haaabbbb.com", "H"), ("https://www.aaaabbbb.com", "A"), ("caaabbbb.com", "C")):
        v.data["entries"].append(v._new_entry(url, memo, "me", "pw"))
    v.refresh_list()
    urls = [v.list.entry_of(v.list.item(i))["url"] for i in range(v.list.count())]
    assert urls == ["https://www.aaaabbbb.com", "caaabbbb.com", "www.haaabbbb.com"]
    v._toggle_sort()
    urls = [v.list.entry_of(v.list.item(i))["url"] for i in range(v.list.count())]
    assert urls == ["www.haaabbbb.com", "caaabbbb.com", "https://www.aaaabbbb.com"]

    # Ctrl 多選 -> 一次複製
    v.list.item(0).setSelected(True)
    v.list.item(2).setSelected(True)
    assert len(v.list.selected_entries()) == 2
    v._copy_selected_urls()
    assert QGuiApplication.clipboard().text() == "www.haaabbbb.com\nhttps://www.aaaabbbb.com"
    # 雙擊單筆 = 用預設瀏覽器開啟該網址（不再是複製）
    from notevault import browser
    opened = []
    orig = browser.open_url
    browser.open_url = lambda url, private=False, **k: (opened.append((url, private)), (True, "已開啟網站"))[1]
    try:
        v.list.clearSelection()
        v.list.item(1).setSelected(True)
        v._on_double_click(v.list.item(1))
        assert opened == [("https://caaabbbb.com", False)]
        assert QGuiApplication.clipboard().text() == "www.haaabbbb.com\nhttps://www.aaaabbbb.com"      # 剪貼簿沒被動到
        v._open_current(True)                                       # 右鍵「無痕開啟網站」
        assert opened[-1] == ("https://caaabbbb.com", True)
    finally:
        browser.open_url = orig
    # 搜尋
    v.search.setText("haaa")
    assert v.list.count() == 1
    v.search.setText("")

    v.notes.setPlainText("我的筆記")
    win.lock_all()                               # 鎖定會先把變更存起來
    assert win.stack.currentIndex() == 0 and not win.vault.unlocked

    win.vault.unlock("pass-1234")
    data = win.vault.load_notebook(item.data(Qt.ItemDataRole.UserRole))
    assert len(data["entries"]) == 3 and data["notes"] == "我的筆記" and data["sort"] == "desc"


def _fake_auth(win, monkeypatch):
    """用假的 AuthDialog 取代真的密碼視窗，並記錄被叫出幾次。"""
    from notevault import app as main
    calls = []

    class FakeAuth:
        DialogCode = main.QDialog.DialogCode

        def __init__(self, vault, *a, **k):
            self.vault = vault

        def exec(self):
            calls.append(1)
            self.vault.unlock("pass-1234")
            return self.DialogCode.Accepted
    monkeypatch.setattr(main, "AuthDialog", FakeAuth)
    return calls


def test_delete_notebook_does_not_resurrect(win, monkeypatch):
    from notevault import app as main
    monkeypatch.setattr(main, "confirm", lambda *a, **k: True)
    win.new_notebook()
    item = win.nb_list.item(0)
    nb_id = item.data(Qt.ItemDataRole.UserRole)
    win._open_item(item)
    win.view.notes.setPlainText("x")
    win.view.flush()
    assert win.vault.has_content(nb_id)
    win.nb_list.setCurrentItem(item)
    _fake_auth(win, monkeypatch)
    win.delete_selected()
    assert win.nb_list.count() == 0 and not win.vault.has_content(nb_id)


def test_opened_mark_vs_selection(win):
    """右邊開著 A；左邊點選 C -> A 仍標「開啟中」，C 是一般點選高亮。"""
    from notevault.widgets import OPEN_ROLE
    for _ in range(3):
        win.new_notebook()
    a, b, c = (win.nb_list.item(i) for i in range(3))
    win._open_item(a)
    marks = [win.nb_list.item(i).data(OPEN_ROLE) for i in range(3)]
    assert marks == [True, False, False]
    win.nb_list.setCurrentItem(c)                 # 單擊 C（不是雙擊）
    assert c.isSelected() and not a.isSelected()
    assert [win.nb_list.item(i).data(OPEN_ROLE) for i in range(3)] == [True, False, False]
    assert win._open_id == a.data(Qt.ItemDataRole.UserRole)       # 右邊仍是 A
    win.lock_all()
    assert not any(win.nb_list.item(i).data(OPEN_ROLE) for i in range(3))


def test_click_elsewhere_clears_selection_but_keeps_current(win):
    from PyQt6.QtTest import QTest
    win.show()
    win.new_notebook()
    win.new_notebook()
    item = win.nb_list.item(1)
    win.nb_list.setCurrentItem(item)
    assert item.isSelected()
    QTest.mouseClick(win.locked_lab, Qt.MouseButton.LeftButton)   # 點右邊空白處
    assert not win.nb_list.selectedItems()
    assert win.nb_list.currentItem() is item                      # 改名 / 刪除按鈕仍有目標
    # 點在清單內的空白處也取消
    win.nb_list.setCurrentItem(item)
    vp = win.nb_list.viewport()
    QTest.mouseClick(vp, Qt.MouseButton.LeftButton, pos=vp.rect().bottomRight() - __import__("PyQt6.QtCore", fromlist=["QPoint"]).QPoint(5, 5))
    assert not win.nb_list.selectedItems()
    # 點在筆記本上不會被取消
    r = win.nb_list.visualItemRect(item).center()
    QTest.mouseClick(vp, Qt.MouseButton.LeftButton, pos=r)
    assert item.isSelected()
    win.hide()


def test_custom_thumb_roundtrip_and_priority(win):
    from PyQt6.QtGui import QColor, QImage
    from notevault import widgets
    img = QImage(1600, 900, QImage.Format.Format_ARGB32)
    img.fill(QColor("#ff2d78"))
    b64 = widgets.make_thumb_b64(img)
    assert b64 and len(b64) < 200_000
    pm = widgets.pixmap_from_b64(b64)
    assert pm is not None and pm.width() <= widgets.THUMB_MAX_W and pm.height() <= widgets.THUMB_MAX_H
    assert widgets.make_thumb_b64(QImage()) == ""

    win.new_notebook()
    win._open_item(win.nb_list.item(0))
    v = win.view
    e = v._new_entry("example.com", "x")
    v.data["entries"].append(e)
    v.refresh_list({e["id"]})
    v._select_id(e["id"])
    assert widgets.thumb_pixmap(e) is None
    QGuiApplication.clipboard().setImage(img)
    v._thumb_action("paste")
    assert e.get("thumb") and widgets.thumb_pixmap(e) is not None
    v.flush()
    assert win.vault.load_notebook(v.nb_id)["entries"][0]["thumb"] == e["thumb"]     # 有存進加密檔
    v._thumb_action("clear")
    assert "thumb" not in e
    QGuiApplication.clipboard().clear()
    v._thumb_action("paste")                                                         # 剪貼簿沒圖：不當掉、不改資料
    assert "thumb" not in e


def test_edit_entry_persists(win, monkeypatch):
    """回歸：編輯網址一定要改到真正的資料（曾經因為清單項目存的是 dict 複本而存不進去）。"""
    from notevault import notebook_view
    win.new_notebook()
    win._open_item(win.nb_list.item(0))
    v = win.view
    e = v._new_entry("old.example.com", "舊備註")
    v.data["entries"].append(e)
    v.refresh_list({e["id"]})
    v._select_id(e["id"])

    class FakeDlg:
        DialogCode = notebook_view.EntryDialog.DialogCode

        def __init__(self, *a, **k): pass
        def exec(self): return self.DialogCode.Accepted
        def result_data(self):
            return {"url": "new.example.com", "memo": "新備註", "user": "u", "pw": "p", "thumb": ""}
    monkeypatch.setattr(notebook_view, "EntryDialog", FakeDlg)
    v._edit_current()
    assert v.data["entries"][0]["url"] == "new.example.com" and v.data["entries"][0]["memo"] == "新備註"
    v.flush()
    assert win.vault.load_notebook(v.nb_id)["entries"][0]["user"] == "u"


def test_notebook_color_and_search(win):
    from notevault.widgets import COLOR_ROLE
    for name in ("影視", "旅遊", "工作影片"):
        win.new_notebook()
        win.nb_list.item(win.nb_list.count() - 1).setText(name)       # 觸發改名
    colors = [win.nb_list.item(i).data(COLOR_ROLE) for i in range(3)]
    assert len(set(colors)) == 3 and all(c.startswith("#") for c in colors)
    win.set_color(win.nb_list.item(0), "#4d9fff")
    assert win.vault.notebooks()[0]["color"] == "#4d9fff"
    win.reload_notebooks()
    assert win.nb_list.item(0).data(COLOR_ROLE) == "#4d9fff"           # 重新載入後保留

    win.nb_search.setText("影")
    hidden = [win.nb_list.item(i).isHidden() for i in range(3)]
    assert hidden == [False, True, False] and not win.nb_list.dragEnabled()
    win.new_notebook()                                                 # 篩選中新增：先清掉篩選
    assert win.nb_search.text() == "" and not any(win.nb_list.item(i).isHidden() for i in range(win.nb_list.count()))
    assert win.nb_list.dragEnabled()


def _make_notebooks(win, names, with_content=True):
    ids = []
    for n in names:
        win.new_notebook()
        it = win.nb_list.item(win.nb_list.count() - 1)
        it.setText(n)
        nb_id = it.data(Qt.ItemDataRole.UserRole)
        if with_content:
            win.vault.unlock("pass-1234")
            win.vault.save_notebook(nb_id, {**win.vault.empty_content(), "notes": n})
            win.vault.lock()
        ids.append(nb_id)
    return ids


def test_multi_delete_asks_password_once_then_grace(win, monkeypatch):
    from notevault import app as main
    monkeypatch.setattr(main, "confirm", lambda *a, **k: True)
    calls = _fake_auth(win, monkeypatch)
    ids = _make_notebooks(win, ["A", "B", "C", "D", "E"])
    # 一次選 A、B、C（Ctrl 多選）刪掉：只問一次密碼
    win.nb_list.clearSelection()
    for i in (0, 1, 2):
        win.nb_list.item(i).setSelected(True)
    win.delete_selected()
    assert len(calls) == 1
    assert [win.nb_list.item(i).text() for i in range(win.nb_list.count())] == ["D", "E"]
    assert all(not win.vault.has_content(i) for i in ids[:3]) and all(win.vault.has_content(i) for i in ids[3:])
    assert not win.vault.unlocked                      # 沒有開著的筆記本 -> 金鑰不留在記憶體
    # 3 分鐘內再刪 D：不用再輸入密碼
    win.nb_list.clearSelection()
    win.nb_list.item(0).setSelected(True)
    win.delete_selected()
    assert len(calls) == 1 and win.nb_list.count() == 1
    # 超過期限後再刪 E：要重新輸入
    win._delete_ok_until = 0
    win.nb_list.clearSelection()
    win.nb_list.item(0).setSelected(True)
    win.delete_selected()
    assert len(calls) == 2 and win.nb_list.count() == 0


def test_stay_unlocked_asks_password_only_once(win, monkeypatch):
    """預設（stay_unlocked）：輸入一次主密碼後，開別本、刪除都不再問，金鑰也不會被刪除流程鎖掉。"""
    from notevault import app as main
    monkeypatch.setattr(main, "confirm", lambda *a, **k: True)
    del win.authenticate                                 # 還原 fixture 對 authenticate 的假替換（回到真的類別方法）
    win.vault.set_setting("stay_unlocked", True)
    calls = _fake_auth(win, monkeypatch)
    _make_notebooks(win, ["A", "B", "C"])
    assert not win.vault.unlocked
    win._open_item(win.nb_list.item(0))
    assert len(calls) == 1 and win.vault.unlocked
    win._open_item(win.nb_list.item(1))                  # 開第二本：不再問
    win._open_item(win.nb_list.item(2))
    assert len(calls) == 1 and win._open_id == win.nb_list.item(2).data(Qt.ItemDataRole.UserRole)
    win.nb_list.clearSelection()
    win.nb_list.item(0).setSelected(True)
    win.delete_selected()                                # 刪有內容的筆記本：也不再問
    assert len(calls) == 1 and win.nb_list.count() == 2 and win.vault.unlocked
    win.lock_all()                                       # 手動鎖定後才會再問
    assert not win.vault.unlocked
    win._open_item(win.nb_list.item(0))
    assert len(calls) == 2


def test_startup_lockscreen_hides_main_until_unlocked(win, monkeypatch):
    """啟動 / 鎖定時整頁鎖定畫面蓋住筆記本清單（不是彈出視窗）；錯密碼停在鎖定畫面；輸入對才進主畫面，之後開筆記本不再問。"""
    del win.authenticate
    win.vault.set_setting("stay_unlocked", True)
    calls = _fake_auth(win, monkeypatch)
    _make_notebooks(win, ["A", "B"])
    win.vault.lock()
    win._show_locked()
    assert win.startup_unlock() is False
    assert win.cstack.currentIndex() == 1                         # 鎖定畫面蓋住主畫面
    win.lockpage.pw.setText("wrong-pass-1")
    win.lockpage._submit()
    assert "密碼錯誤" in win.lockpage.err.text() and not win.vault.unlocked and win.cstack.currentIndex() == 1
    win.lockpage.pw.setText("pass-1234")
    win.lockpage._submit()
    assert win.vault.unlocked and win.cstack.currentIndex() == 0  # 解鎖才看得到主畫面
    assert "🔓" in win.locked_lab.text()
    win._open_item(win.nb_list.item(0))
    win._open_item(win.nb_list.item(1))
    assert calls == []                                            # 之後開筆記本不再跳密碼視窗
    assert win.startup_unlock() is True and win.cstack.currentIndex() == 0


def test_lockpage_cannot_be_bypassed(win):
    """鎖定畫面上沒有「取消」，只有 解鎖 / 忘記密碼 / 離開程式；空密碼不會解鎖。"""
    from PyQt6.QtWidgets import QPushButton
    texts = {b.text() for b in win.lockpage.findChildren(QPushButton)}
    assert "取消" not in texts and {"解鎖", "離開程式"} <= texts
    win.vault.set_setting("stay_unlocked", True)
    win.vault.lock()
    win.startup_unlock()
    win.lockpage.pw.setText("")
    win.lockpage._submit()
    assert not win.vault.unlocked and win.cstack.currentIndex() == 1
    closed = []
    win.lockpage.quitRequested.connect(lambda: closed.append(1))
    win.lockpage.quitRequested.emit()
    assert closed


def test_manual_lock_shows_lockscreen_and_setting_off_does_not(win):
    win.vault.set_setting("stay_unlocked", True)
    win.vault.unlock("pass-1234")
    win.lock_all()
    assert win.cstack.currentIndex() == 1 and not win.vault.unlocked      # Ctrl+L / 鎖定 → 整頁鎖定畫面
    win.lockpage.pw.setText("pass-1234")
    win.lockpage._submit()
    assert win.cstack.currentIndex() == 0
    win.vault.set_setting("stay_unlocked", False)                          # 關掉「啟動時輸入一次」：回到點開才問、清單可見
    win.lock_all()
    assert win.cstack.currentIndex() == 0
    assert win.startup_unlock() is False and win.cstack.currentIndex() == 0

def test_delete_empty_notebook_needs_no_password(win, monkeypatch):
    from notevault import app as main
    seen = {}
    monkeypatch.setattr(main, "confirm", lambda parent, title, msg, *a, **k: (seen.setdefault("msg", msg), True)[1])
    calls = _fake_auth(win, monkeypatch)
    _make_notebooks(win, ["空1", "空2"], with_content=False)
    win.nb_list.selectAll()
    win.delete_selected()
    assert calls == [] and win.nb_list.count() == 0
    assert "不需要密碼" in seen["msg"]                  # 畫面上有說明為什麼沒問密碼


def test_delete_cancelled_keeps_everything(win, monkeypatch):
    from notevault import app as main
    monkeypatch.setattr(main, "confirm", lambda *a, **k: False)
    _fake_auth(win, monkeypatch)
    ids = _make_notebooks(win, ["A", "B"])
    win.nb_list.selectAll()
    win.delete_selected()
    assert win.nb_list.count() == 2 and all(win.vault.has_content(i) for i in ids)


def test_delete_button_press_keeps_selection(win):
    """回歸：按「刪除」按鈕不能把清單的選取高亮清掉（只有點到按鈕以外的地方才清）。"""
    from PyQt6.QtTest import QTest
    win.show()
    _make_notebooks(win, ["A", "B", "C"], with_content=False)
    win.nb_list.clearSelection()
    win.nb_list.item(0).setSelected(True)
    win.nb_list.item(1).setSelected(True)
    QTest.mousePress(win.b_del, Qt.MouseButton.LeftButton)
    assert len(win.nb_list.selectedItems()) == 2
    QTest.mousePress(win.locked_lab, Qt.MouseButton.LeftButton)      # 點右邊空白處才會清掉
    assert not win.nb_list.selectedItems()
    win.hide()


def test_ctrl_click_multiselect_in_notebook_list(win):
    from PyQt6.QtTest import QTest
    win.show()
    _make_notebooks(win, ["A", "B", "C"], with_content=False)
    vp = win.nb_list.viewport()
    pos = lambda i: win.nb_list.visualItemRect(win.nb_list.item(i)).center()
    QTest.mouseClick(vp, Qt.MouseButton.LeftButton, pos=pos(0))
    QTest.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, pos=pos(2))
    assert [i.text() for i in win.nb_list.selectedItems()] == ["A", "C"]
    QTest.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier, pos=pos(1))
    assert len(win.nb_list.selectedItems()) >= 2          # Shift 連選不會被「點選單一」邏輯吃掉
    win.hide()


def test_single_click_opens_notebook_and_hides_selection_frame(win):
    """點一下就開啟（不用雙擊）；平常只有「開啟中」的框，沒有選取框。"""
    from PyQt6.QtTest import QTest
    from notevault.widgets import OPEN_ROLE
    win.show()
    for _ in range(3):
        win.new_notebook()
    a, b, c = (win.nb_list.item(i) for i in range(3))
    QTest.mouseClick(win.nb_list.viewport(), Qt.MouseButton.LeftButton, pos=win.nb_list.visualItemRect(b).center())
    assert win._open_id == b.data(Qt.ItemDataRole.UserRole)
    assert [win.nb_list.item(i).data(OPEN_ROLE) for i in range(3)] == [False, True, False]
    assert not win.nb_list.property("multi")                       # 沒有選取高亮
    QTest.mouseClick(win.nb_list.viewport(), Qt.MouseButton.LeftButton, pos=win.nb_list.visualItemRect(c).center())
    assert win._open_id == c.data(Qt.ItemDataRole.UserRole)       # 再點另一本 = 換成那一本


def test_ctrl_click_multiselects_without_opening(win):
    from PyQt6.QtTest import QTest
    win.show()
    for _ in range(3):
        win.new_notebook()
    a, b, c = (win.nb_list.item(i) for i in range(3))
    QTest.mouseClick(win.nb_list.viewport(), Qt.MouseButton.LeftButton, pos=win.nb_list.visualItemRect(a).center())
    opened = win._open_id
    QTest.mouseClick(win.nb_list.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier,
                     pos=win.nb_list.visualItemRect(c).center())
    assert win._open_id == opened                                  # Ctrl+點擊不開啟別本
    assert win.nb_list.property("multi") and c.isSelected()
    QTest.mouseClick(win.nb_list.viewport(), Qt.MouseButton.LeftButton, pos=win.nb_list.visualItemRect(b).center())
    assert not win.nb_list.property("multi") and win._open_id == b.data(Qt.ItemDataRole.UserRole)
