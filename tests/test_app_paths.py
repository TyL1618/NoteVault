import json
import sys
from pathlib import Path

from notevault import app_paths
from notevault import settings
from version import APP_NAME, APP_VERSION


def test_version_is_semver_like():
    assert APP_VERSION.count(".") == 2


def test_resource_path_dev_mode_points_at_project():
    assert app_paths.resource_path("icon.ico") == Path(app_paths.__file__).resolve().parent.parent / "icon.ico"
    assert app_paths.resource_path("icon.ico").is_file()


def test_resource_path_frozen_uses_meipass(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert app_paths.resource_path("icon.ico") == tmp_path / "icon.ico"


def test_user_data_dir_dev_mode_is_project_dir():
    assert app_paths.user_data_dir() == Path(app_paths.__file__).resolve().parent.parent


def test_user_data_dir_frozen_is_appdata(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path))
    d = app_paths.user_data_dir()
    assert d == tmp_path / APP_NAME and d.is_dir()


def test_vault_dir_never_in_project(monkeypatch, tmp_path):
    monkeypatch.delenv("NOTEVAULT_DATA", raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert app_paths.vault_dir() == tmp_path / APP_NAME          # 開發模式也放 AppData
    monkeypatch.setenv("NOTEVAULT_DATA", str(tmp_path / "x"))
    assert app_paths.vault_dir() == tmp_path / "x"


def test_settings_roundtrip(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "user_data_dir", lambda: tmp_path)
    assert settings.load_settings({"a": 1}) == {"a": 1}      # 檔案不存在 -> 預設值
    settings.save_settings({"名稱": "測試", "n": 2})
    assert settings.load_settings() == {"名稱": "測試", "n": 2}
    (tmp_path / settings.CONFIG_NAME).write_text("{壞掉", encoding="utf-8")
    assert settings.load_settings({"ok": True}) == {"ok": True}  # 壞檔不丟例外


def test_legacy_config_migrates_once(monkeypatch, tmp_path):
    exe_side = tmp_path / "exe"
    data_side = tmp_path / "data"
    exe_side.mkdir()
    data_side.mkdir()
    (exe_side / settings.CONFIG_NAME).write_text(json.dumps({"old": 1}), encoding="utf-8")
    monkeypatch.setattr(settings, "is_frozen", lambda: True)
    monkeypatch.setattr(settings, "exe_dir", lambda: exe_side)
    monkeypatch.setattr(settings, "user_data_dir", lambda: data_side)
    assert settings.migrate_legacy_config() is True
    assert not (exe_side / settings.CONFIG_NAME).exists()
    assert settings.load_settings() == {"old": 1}
    assert settings.migrate_legacy_config() is False      # 已搬過，不重複
