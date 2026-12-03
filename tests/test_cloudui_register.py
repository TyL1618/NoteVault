"""雲端登入對話框的「註冊新帳號」模式（offscreen，假的 Supabase，不碰真正的雲端）。"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtWidgets import QApplication, QDialog, QMessageBox

from notevault import cloudui
from test_cloudsync import PW, FakeSupabase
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
def ctl(qapp, tmp_path, cloud, monkeypatch):
    v = Vault(tmp_path / "vault")
    v.create(PW)
    c = cloudui.CloudController(v, tmp_path)
    c.client.url, c.client.key = cloud.url, "k"
    yield c
    c.shutdown(0.1)


def fill(dlg, email, pw, pw2=""):
    dlg.email.setText(email)
    dlg.pw.edit.setText(pw)
    dlg.pw2.edit.setText(pw2)


def test_register_mode_toggle_shows_confirm_row(ctl):
    d = cloudui.CloudLoginDialog(ctl)
    d.show()
    assert not d.pw2.isVisible() and d.ok.text() == "登入"
    d.switch.click()
    assert d.pw2.isVisible() and d.ok.text() == "註冊並登入"
    d.switch.click()
    assert not d.pw2.isVisible() and d.ok.text() == "登入"


def test_restore_dialog_has_no_register_option(ctl):
    d = cloudui.CloudLoginDialog(ctl, None, "從雲端還原：登入", allow_register=False)
    d.show()
    assert not d.switch.isVisible()


def test_register_validates_before_calling_cloud(ctl, cloud):
    d = cloudui.CloudLoginDialog(ctl)
    d.switch.click()
    fill(d, "company@example.com", "abc12345", "different")
    d._go()
    assert "不一樣" in d.err.text() and "company@example.com" not in cloud.users
    fill(d, "company@example.com", "123", "123")
    d._go()
    assert "至少 6" in d.err.text() and not ctl.client.signed_in


def test_register_success_signs_in(ctl, cloud):
    d = cloudui.CloudLoginDialog(ctl)
    d.switch.click()
    fill(d, "company@example.com", "abc12345", "abc12345")
    d._go()
    assert d.result() == QDialog.DialogCode.Accepted
    assert ctl.client.signed_in and ctl.client.email == "company@example.com" and "company@example.com" in cloud.users


def test_register_when_signup_closed_explains_what_to_do(ctl, cloud):
    cloud.signup_open = False
    d = cloudui.CloudLoginDialog(ctl)
    d.switch.click()
    fill(d, "company@example.com", "abc12345", "abc12345")
    d._go()
    assert "關閉了公開註冊" in d.err.text() and "Add user" in d.err.text() and not ctl.client.signed_in


def test_register_needing_email_confirmation_returns_to_login(ctl, cloud, monkeypatch):
    cloud.confirm_email = True
    shown = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: shown.append(a[2]))
    d = cloudui.CloudLoginDialog(ctl)
    d.switch.click()
    fill(d, "company@example.com", "abc12345", "abc12345")
    d._go()
    assert shown and "company@example.com" in shown[0]
    assert not ctl.client.signed_in and not d.register and d.ok.text() == "登入" and d.result() != QDialog.DialogCode.Accepted


def test_register_existing_email_shows_error(ctl):
    d = cloudui.CloudLoginDialog(ctl)
    d.switch.click()
    fill(d, "me@example.com", "abc12345", "abc12345")
    d._go()
    assert "已經註冊" in d.err.text() and not ctl.client.signed_in
