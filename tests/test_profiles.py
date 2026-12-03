"""多帳號（profile）：資料夾配置、登入狀態搬家、移除、切換對話框、主視窗切換請求。全在暫存資料夾，假的 Supabase。"""
import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtWidgets import QApplication, QDialog, QMessageBox

from notevault import cloudsync, cloudui
from notevault.profiles import DEFAULT_ID, ProfileRegistry, slugify
from notevault.vault import Vault
from test_cloudsync import PW, FakeSupabase


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def cloud():
    c = FakeSupabase()
    yield c
    c.close()


def signed_in_client(tmp_path, cloud, email, pw):
    c = cloudsync.SupabaseClient(tmp_path / "probe" / "cloud.json", cloud.url, "k")
    c.sign_in(email, pw)
    return c


def test_slugify_is_filesystem_safe():
    assert slugify("Me@Example.com") == "me@example.com"
    assert slugify("a/b\\c:d*e?.com") == "a_b_c_d_e_.com"
    assert slugify("..") == "account" and slugify("") == "account" and slugify("  . ") == "account"
    for evil in ("../../etc/passwd", r"..\..\x", "a/../b"):
        s = slugify(evil)
        assert "/" not in s and "\\" not in s and not s.startswith(".")


def test_default_registry_has_only_default(tmp_path):
    r = ProfileRegistry(tmp_path)
    assert r.active == DEFAULT_ID and r.active_dir == tmp_path
    assert [p["id"] for p in r.list()] == [DEFAULT_ID]
    assert r.list()[0]["label"] == "本機（未登入雲端）" and r.list()[0]["active"]


def test_default_profile_label_uses_cloud_login_email(tmp_path):
    (tmp_path / "cloud.json").write_text(json.dumps({"email": "Home@Example.com", "refresh_token": "r"}), encoding="utf-8")
    r = ProfileRegistry(tmp_path)
    p = r.list()[0]
    assert p["label"] == "Home@Example.com" and p["signed_in"]


def test_adopt_new_account_creates_its_own_folder_and_survives_restart(tmp_path, cloud):
    r = ProfileRegistry(tmp_path)
    c = signed_in_client(tmp_path, cloud, "other@example.com", "pass-2")
    pid = r.adopt(c)
    assert pid == "other@example.com" and r.dir_of(pid) == tmp_path / "accounts" / "other@example.com"
    saved = json.loads((r.dir_of(pid) / "cloud.json").read_text(encoding="utf-8"))
    assert saved["email"] == "other@example.com" and saved["refresh_token"] and "pass-2" not in json.dumps(saved)
    r.set_active(pid)
    again = ProfileRegistry(tmp_path)                                  # 重開程式：還記得用哪一個
    assert again.active == pid and again.active_dir == r.dir_of(pid)
    assert [p["id"] for p in again.list()] == [DEFAULT_ID, pid]


def test_adopt_same_email_as_default_does_not_create_duplicate(tmp_path, cloud):
    (tmp_path / "cloud.json").write_text(json.dumps({"email": "me@example.com", "refresh_token": ""}), encoding="utf-8")
    r = ProfileRegistry(tmp_path)
    c = signed_in_client(tmp_path, cloud, "me@example.com", "pass-1")
    assert r.adopt(c) == DEFAULT_ID and r.ids == []
    assert json.loads((tmp_path / "cloud.json").read_text(encoding="utf-8"))["refresh_token"]      # 預設那份重新有了登入狀態


def test_adopt_twice_reuses_the_same_account(tmp_path, cloud):
    r = ProfileRegistry(tmp_path)
    a = r.adopt(signed_in_client(tmp_path, cloud, "other@example.com", "pass-2"))
    b = r.adopt(signed_in_client(tmp_path, cloud, "other@example.com", "pass-2"))
    assert a == b and r.ids == [a]
    assert r.find_by_email("  OTHER@Example.com ") == a                 # 比對不分大小寫、忽略前後空白


def test_accounts_are_isolated_vaults(tmp_path, cloud):
    """兩個帳號各自一個密碼庫、各自的雲端資料；互相看不到。"""
    r = ProfileRegistry(tmp_path)
    pid = r.adopt(signed_in_client(tmp_path, cloud, "other@example.com", "pass-2"))
    v_default, v_other = Vault(r.dir_of(DEFAULT_ID)), Vault(r.dir_of(pid))
    v_default.create(PW)
    v_default.add_notebook("個人")
    v_other.create("another-pass-9")
    v_other.add_notebook("公司")
    assert [n["name"] for n in Vault(r.dir_of(DEFAULT_ID)).notebooks()] == ["個人"]
    assert [n["name"] for n in Vault(r.dir_of(pid)).notebooks()] == ["公司"]
    assert (r.dir_of(pid) / "vault.json").is_file() and r.info(pid)["has_vault"]


def test_remove_deletes_only_that_account_folder(tmp_path, cloud):
    r = ProfileRegistry(tmp_path)
    pid = r.adopt(signed_in_client(tmp_path, cloud, "other@example.com", "pass-2"))
    (tmp_path / "vault.json").write_text("{}", encoding="utf-8")
    (r.dir_of(pid) / "vault.json").write_text("{}", encoding="utf-8")
    r.set_active(pid)
    r.remove(pid)
    assert not r.dir_of(pid).exists() and r.ids == [] and r.active == DEFAULT_ID
    assert (tmp_path / "vault.json").exists()                          # 預設那份不受影響
    with pytest.raises(KeyError):
        r.remove(DEFAULT_ID)


def test_corrupt_registry_falls_back_to_default(tmp_path):
    (tmp_path / "profiles.json").write_text("{壞掉", encoding="utf-8")
    assert ProfileRegistry(tmp_path).active == DEFAULT_ID
    (tmp_path / "profiles.json").write_text(json.dumps({"active": "../evil", "ids": ["../evil", "ok@x.com"]}), encoding="utf-8")
    r = ProfileRegistry(tmp_path)
    assert r.active == DEFAULT_ID and r.ids == ["ok@x.com"]            # 路徑穿越的 id 一律丟掉


# ───────────────────────── 對話框與主視窗（offscreen）─────────────────────────
def make_window(qapp, tmp_path, monkeypatch, cloud):
    from notevault import app as main
    from notevault import settings
    monkeypatch.setattr(settings, "user_data_dir", lambda: tmp_path)
    monkeypatch.setattr(main, "save_settings", lambda s: None)
    reg = ProfileRegistry(tmp_path)
    v = Vault(reg.active_dir)
    v.create(PW)
    v.lock()
    w = main.MainWindow(v, reg)
    return w, reg


def test_account_dialog_lists_and_switches(qapp, tmp_path, cloud):
    r = ProfileRegistry(tmp_path)
    pid = r.adopt(signed_in_client(tmp_path, cloud, "other@example.com", "pass-2"))
    d = cloudui.AccountDialog(r)
    labels = [d.listw.item(i).text() for i in range(d.listw.count())]
    assert "目前" in labels[0] and "尚無資料" in labels[1] and "other@example.com" in labels[1]
    d._switch()                                                         # 選到的是目前帳號 → 不動
    assert d.chosen is None and "目前就是" in d.err.text()
    d.listw.setCurrentRow(1)
    d._switch()
    assert d.chosen == pid and d.result() == QDialog.DialogCode.Accepted


def test_account_dialog_remove_rules(qapp, tmp_path, cloud, monkeypatch):
    r = ProfileRegistry(tmp_path)
    pid = r.adopt(signed_in_client(tmp_path, cloud, "other@example.com", "pass-2"))
    d = cloudui.AccountDialog(r)
    d.listw.setCurrentRow(0)
    d._remove()
    assert "不能移除" in d.err.text() and r.ids == [pid]               # 預設不能移除
    d.listw.setCurrentRow(1)
    monkeypatch.setattr(cloudui, "confirm", lambda *a, **k: False)
    d._remove()
    assert r.ids == [pid]                                              # 取消 → 不動
    monkeypatch.setattr(cloudui, "confirm", lambda *a, **k: True)
    d._remove()
    assert r.ids == [] and d.listw.count() == 1


def test_account_dialog_add_via_register_creates_account_and_switches(qapp, tmp_path, cloud, monkeypatch):
    r = ProfileRegistry(tmp_path)
    d = cloudui.AccountDialog(r, client_kw={"url": cloud.url, "key": "k"})

    def fake_exec(self):                                               # 模擬在登入視窗按「註冊」：新帳號
        self.switch.click()
        self.email.setText("brand-new@example.com")
        self.pw.edit.setText("abc12345")
        self.pw2.edit.setText("abc12345")
        self._go()
        return self.result()
    monkeypatch.setattr(cloudui.CloudLoginDialog, "exec", fake_exec)
    d._add()
    assert d.chosen == "brand-new@example.com" and "brand-new@example.com" in cloud.users
    assert json.loads((r.dir_of(d.chosen) / "cloud.json").read_text(encoding="utf-8"))["email"] == "brand-new@example.com"


def test_account_dialog_add_cancelled_changes_nothing(qapp, tmp_path, cloud, monkeypatch):
    r = ProfileRegistry(tmp_path)
    d = cloudui.AccountDialog(r)
    monkeypatch.setattr(cloudui.CloudLoginDialog, "exec", lambda self: QDialog.DialogCode.Rejected)
    d._add()
    assert d.chosen is None and r.ids == []


def test_main_window_switch_account_sets_request_and_closes(qapp, tmp_path, cloud, monkeypatch):
    w, reg = make_window(qapp, tmp_path, monkeypatch, cloud)
    pid = reg.adopt(signed_in_client(tmp_path, cloud, "other@example.com", "pass-2"))
    w.switch_account(DEFAULT_ID)                                       # 已經是目前帳號 → 不動
    assert w.switch_request is None
    w.show()
    w.switch_account(pid)
    assert w.switch_request == pid and not w.isVisible()               # close() 之後視窗已關閉，main() 迴圈會接手
    assert reg.active == DEFAULT_ID                                    # 實際改 active 由 main() 做


def test_main_window_shows_account_in_title_and_button(qapp, tmp_path, cloud, monkeypatch):
    w, reg = make_window(qapp, tmp_path, monkeypatch, cloud)
    assert "本機" in w.acct_btn.text() and "—" not in w.windowTitle()
    w.cloud.client.url, w.cloud.client.key = cloud.url, "k"
    w.cloud.client.sign_in("me@example.com", "pass-1")                 # 假雲端
    w.cloud.client.cfg_path = tmp_path / "cloud.json"
    w._update_account_ui()
    assert "me" in w.acct_btn.text() and "me@example.com" in w.windowTitle()
    w.cloud.shutdown(0.1)
    w.close()
