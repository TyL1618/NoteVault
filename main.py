"""NoteVault 進入點：開發時 `python main.py`；PyInstaller 也以此為入口。實作都在 notevault/ 套件裡（主視窗在 notevault/app.py）。"""
import sys

from notevault.app import main

if __name__ == "__main__":
    sys.exit(main())
