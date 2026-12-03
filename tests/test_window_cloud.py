"""主視窗 × 雲端同步（offscreen）：狀態按鈕、雲端改動後重新整理清單 / 正在看的那本、整合一次真的走 HTTP 的同步。
全部用暫存資料夾與本機假的 Supabase，不碰使用者真正的 %AppData%\\NoteVault 與雲端。"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtWidgets import QApplication

from notevault import cloudsync
from notevault import settings
from test_cloudsync import PW, FakeSupabase, entry
from notevault.vault import Vault


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def cloud():
    c = FakeSupabase()
    yield c
    c.close()


@pytest.fixture
def win(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "user_data_dir", lambda: tmp_path)
    v = Vault(tmp_path / "vault")
    v.create(PW)
    v.lock()
    from notevault import app as main
    monkeypatch.setattr(main, "save_settings", lambda s: None)
    w = main.MainWindow(v)
    monkeypatch.setattr(w, "authenticate", lambda *a, **k: (v.unlock(PW), True)[1])
    yield w
    w.cloud.shutdown(0.1)
    w.view.nb_id = None
    w.close()


def test_status_button_and_no_network_when_signed_out(win):
    assert win.cloud.enabled is False
    assert "未登入" in win.cloud_btn.text()
    win.cloud.sync_async()                                   # 沒登入：什麼都不做、不連網
    assert win.cloud.status == "off"
    win._on_synced("offline", "離線", set())
    assert "離線" in win.cloud_btn.text() and win.cloud_btn.toolTip() == "離線"


def test_cloud_files_live_next_to_the_vault_not_in_real_appdata(win, tmp_path):
    assert win.cloud.client.cfg_path.parent == win.vault.dir
    assert str(win.vault.dir).startswith(str(tmp_path))


def test_vault_change_notifies(win):
    hits = []
    win.vault.on_change = lambda: hits.append(1)
    win.vault.add_notebook("x")
    assert hits


def test_reload_after_sync_refreshes_list_and_open_notebook(win):
    from notevault import cloudmerge
    win.new_notebook()
    item = win.nb_list.item(0)
    nb = item.data(0x0100)
    win._open_item(item)
    win.view.data["entries"].append(win.view._new_entry("mine.com", "我的"))
    win.view._mark_dirty()
    win.view.flush()

    # 模擬「另一台」在雲端改了這本、又新增一本
    other = win.vault.sync_index()
    other["notebooks"].append({"id": "remote000001", "name": "雲端新增", "color": "#00e5ff", "created": 1.0, "updated": 1.0, "nu": 9})
    win.vault.apply_index(cloudmerge.merge_index(win.vault.sync_index(), other))
    local = win.vault.load_notebook(nb)
    remote = dict(local, entries=local["entries"] + [entry(5, "別台加的")])
    remote = cloudmerge.stamp_notebook(local, remote, 1_900_000_000_000)
    win.vault.save_notebook(nb, cloudmerge.merge_notebook(local, remote, 1_900_000_000_000), stamp=False)

    win._reload_after_sync({"vault", nb})
    assert win.nb_list.count() == 2
    assert {e["memo"] for e in win.view.data["entries"]} == {"我的", "別台加的"}       # 正在看的那本已更新


def test_reload_after_sync_when_open_notebook_deleted_elsewhere(win):
    win.new_notebook()
    item = win.nb_list.item(0)
    nb = item.data(0x0100)
    win._open_item(item)
    win.vault.delete_notebook(nb)                              # 別台刪了它（同步下來的效果）
    win._reload_after_sync({"vault"})
    assert win.stack.currentIndex() == 0 and win._open_id is None and win.nb_list.count() == 0


def test_end_to_end_two_machines_over_http(qapp, monkeypatch, tmp_path, cloud):
    """機器 A 建立並上傳 → 機器 B（新電腦，視窗）登入後下載 → 解鎖看得到內容。"""
    monkeypatch.setattr(settings, "user_data_dir", lambda: tmp_path)
    from notevault import app as main
    monkeypatch.setattr(main, "save_settings", lambda s: None)

    va = Vault(tmp_path / "A")
    va.create(PW)
    nb = va.add_notebook("公司帳號")["id"]
    d = va.load_notebook(nb)
    d["entries"].append(entry(1, "後台"))
    va.save_notebook(nb, d)
    ca = cloudsync.SupabaseClient(tmp_path / "A" / "cloud.json", cloud.url, "k")
    ca.sign_in("me@example.com", "pass-1")
    assert cloudsync.Syncer(va, ca, tmp_path / "A" / "sync.json").sync()[0] == "saved"

    vb = Vault(tmp_path / "B")                               # 新電腦：什麼都沒有
    assert not vb.is_setup
    w = main.MainWindow.__new__(main.MainWindow)             # 只借用 _on_synced / _reload_after_sync，不需要真的建整個視窗
    ctl_client = cloudsync.SupabaseClient(tmp_path / "B" / "cloud.json", cloud.url, "k")
    ctl_client.sign_in("me@example.com", "pass-1")
    sync_b = cloudsync.Syncer(vb, ctl_client, tmp_path / "B" / "sync.json")
    assert sync_b.sync()[0] == "saved" and vb.is_setup
    vb.unlock(PW)
    assert vb.load_notebook(nb)["entries"][0]["memo"] == "後台"
    assert [n["name"] for n in vb.notebooks()] == ["公司帳號"]
    del w
