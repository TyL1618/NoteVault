"""主視窗冒煙測試（offscreen，不會真的彈視窗）。"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtWidgets import QApplication

import settings
from version import APP_VERSION


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_main_window_builds(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "user_data_dir", lambda: tmp_path)  # 不污染專案資料夾的 config.json
    import main
    win = main.MainWindow()
    assert APP_VERSION in win.windowTitle()
    assert not win.windowIcon().isNull(), "視窗左上角圖示沒載入（icon.ico 缺或 resource_path 錯）"
    assert win.settings["launch_count"] == 1
    assert (tmp_path / settings.CONFIG_NAME).is_file()
