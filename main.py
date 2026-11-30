"""NoteVault 資料夾筆記本 -- 進入點與主視窗（PyQt6）。

圖示三處都要生效（全域 CLAUDE.md 規範）：
  1. exe 檔案本身  -> NoteVault.spec 的 EXE(icon='icon.ico')
  2. 視窗左上角    -> 下面 setWindowIcon(QIcon(resource_path(...)))
  3. 工作列        -> main() 在建立任何視窗之前呼叫 SetCurrentProcessExplicitAppUserModelID
"""
import sys

from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication, QLabel, QMainWindow, QVBoxLayout, QWidget

from app_paths import resource_path
from settings import load_settings, migrate_legacy_config, save_settings
from version import APP_ID, APP_TITLE, APP_VERSION


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_TITLE} v{APP_VERSION}")
        self.setWindowIcon(QIcon(str(resource_path("icon.ico"))))
        self.resize(560, 360)

        self.settings = load_settings({"launch_count": 0})
        self.settings["launch_count"] = int(self.settings.get("launch_count", 0)) + 1
        save_settings(self.settings)

        body = QWidget()
        lay = QVBoxLayout(body)
        self.label = QLabel(f"{APP_TITLE}\n已啟動 {self.settings['launch_count']} 次（設定存在使用者資料夾）")
        lay.addWidget(self.label)
        self.setCentralWidget(body)


def main() -> int:
    if sys.platform == "win32":  # 工作列圖示：要在建立任何視窗前設定，否則會顯示 python.exe 的圖示
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    migrate_legacy_config()
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(str(resource_path("icon.ico"))))
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
