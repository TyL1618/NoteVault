"""pytest 設定：把專案根目錄放進 sys.path，讓 tests/ 能直接 import 根目錄的模組。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
