"""介面大小（125% / 150% / 175% / 200%）：設定讀寫、QT_SCALE_FACTOR、設定對話框、視窗不超出螢幕。offscreen、暫存資料夾。"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtWidgets import QApplication

from notevault import settings
from notevault.dialogs import SettingsDialog
from notevault.vault import Vault


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("raw, want", [
    (None, 1.0), ({}, 1.0), ({"ui_scale": 1.25}, 1.25), ({"ui_scale": 2}, 2.0), ({"ui_scale": "1.5"}, 1.5),
    ({"ui_scale": 1.6}, 1.5), ({"ui_scale": 99}, 2.0), ({"ui_scale": 0}, 1.0), ({"ui_scale": -3}, 1.0),
    ({"ui_scale": "abc"}, 1.0), ({"ui_scale": None}, 1.0), ({"ui_scale": float("nan")}, 1.0),
])
def test_ui_scale_parsing(raw, want):
    assert settings.ui_scale(raw) == want


def test_apply_ui_scale_sets_env_only_when_not_100(monkeypatch):
    monkeypatch.delenv("QT_SCALE_FACTOR", raising=False)
    assert settings.apply_ui_scale({}) == 1.0 and "QT_SCALE_FACTOR" not in os.environ
    monkeypatch.setenv("QT_SCALE_FACTOR", "1.3")                      # 使用者自己設的，1.0 時不能被蓋掉
    settings.apply_ui_scale({"ui_scale": 1.0})
    assert os.environ["QT_SCALE_FACTOR"] == "1.3"
    assert settings.apply_ui_scale({"ui_scale": 1.75}) == 1.75 and os.environ["QT_SCALE_FACTOR"] == "1.75"


def _dlg(tmp_path, app_settings):
    v = Vault(tmp_path / "vault")
    if not v.is_setup:
        v.create("pass-1234")
    return SettingsDialog(v, tmp_path, None, app_settings=app_settings)


def test_settings_dialog_shows_current_scale_and_saves_choice(qapp, tmp_path, monkeypatch):
    from PyQt6.QtWidgets import QMessageBox
    shown = []
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: shown.append(a[2] if len(a) > 2 else "")))
    cfg = {"ui_scale": 1.25}
    d = _dlg(tmp_path, cfg)
    labels = {b.text(): b for b in d.scale_group.buttons()}
    assert list(labels) == ["100%", "125%", "150%", "175%", "200%"]
    assert labels["125%"].isChecked() and not labels["150%"].isChecked()
    d._close()
    assert cfg["ui_scale"] == 1.25 and not shown                       # 沒改就不存、不打擾
    d2 = _dlg(tmp_path, cfg)
    {b.text(): b for b in d2.scale_group.buttons()}["175%"].click()
    d2._close()
    assert cfg["ui_scale"] == 1.75 and len(shown) == 1 and "175%" in shown[0]


def test_settings_dialog_without_app_settings_has_no_scale_row(qapp, tmp_path):
    assert _dlg(tmp_path, None).scale_group is None


def test_main_window_fits_the_screen(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "user_data_dir", lambda: tmp_path)
    from notevault import app as main
    monkeypatch.setattr(main, "save_settings", lambda s: None)
    v = Vault(tmp_path / "vault")
    v.create("pass-1234")
    v.lock()
    win = main.MainWindow(v)
    a = win.screen().availableGeometry()
    assert win.width() <= a.width() and win.height() <= a.height()
    assert win.minimumWidth() <= a.width() and win.minimumHeight() <= a.height()
    win.close()
