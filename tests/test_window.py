"""主視窗冒煙測試（offscreen）：新增筆記本、解鎖、新增網址、排序、多選複製、鎖定。
一律用暫存資料夾（NOTEVAULT_DATA），不碰使用者真正的 %AppData%\\NoteVault。"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import QApplication

import settings
from vault import Vault
from version import APP_VERSION


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def win(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "user_data_dir", lambda: tmp_path)
    v = Vault(tmp_path / "vault")
    v.create("pass-1234")
    v.lock()
    import main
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
    urls = [v.list.item(i).data(Qt.ItemDataRole.UserRole)["url"] for i in range(v.list.count())]
    assert urls == ["https://www.aaaabbbb.com", "caaabbbb.com", "www.haaabbbb.com"]
    v._toggle_sort()
    urls = [v.list.item(i).data(Qt.ItemDataRole.UserRole)["url"] for i in range(v.list.count())]
    assert urls == ["www.haaabbbb.com", "caaabbbb.com", "https://www.aaaabbbb.com"]

    # Ctrl 多選 -> 一次複製
    v.list.item(0).setSelected(True)
    v.list.item(2).setSelected(True)
    assert len(v.list.selected_entries()) == 2
    v._copy_selected_urls()
    assert QGuiApplication.clipboard().text() == "www.haaabbbb.com\nhttps://www.aaaabbbb.com"
    # 雙擊單筆 = 複製該網址
    v.list.clearSelection()
    v.list.item(1).setSelected(True)
    v._on_double_click(v.list.item(1))
    assert QGuiApplication.clipboard().text() == "caaabbbb.com"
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


def test_delete_notebook_does_not_resurrect(win, monkeypatch):
    from PyQt6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: QMessageBox.StandardButton.Yes)
    win.new_notebook()
    item = win.nb_list.item(0)
    nb_id = item.data(Qt.ItemDataRole.UserRole)
    win._open_item(item)
    win.view.notes.setPlainText("x")
    win.view.flush()
    assert win.vault.has_content(nb_id)
    win.nb_list.setCurrentItem(item)
    win.delete_current()
    assert win.nb_list.count() == 0 and not win.vault.has_content(nb_id)
