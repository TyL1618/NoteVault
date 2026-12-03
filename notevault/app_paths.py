r"""路徑工具：打包後內嵌資源在哪、使用者可變的資料放哪。

規範（全域 CLAUDE.md）：
- 內嵌資源（icon.ico 等）：onefile 打包後解壓在 sys._MEIPASS，開發時就在腳本旁 -> resource_path()
- 使用者可變資料（config.json、log、DB）不放 exe 旁：exe 模式放 %AppData%\<APP_NAME>\，
  開發模式放專案資料夾 -> user_data_dir()
"""
import os
import sys
from pathlib import Path

from version import APP_NAME

_ROOT = Path(__file__).resolve().parent.parent          # 專案根目錄（本檔在 notevault/ 底下）


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def resource_path(name: str) -> Path:
    """內嵌資源的絕對路徑（打包後是 sys._MEIPASS，開發時是專案資料夾）。"""
    base = Path(getattr(sys, "_MEIPASS", _ROOT)) if is_frozen() else _ROOT
    return base / name


def user_data_dir() -> Path:
    """使用者可變資料夾（會自動建立）。exe 模式 = %AppData%\\<APP_NAME>，開發模式 = 專案資料夾。"""
    if is_frozen():
        appdata = os.environ.get("APPDATA") or str(Path.home())
        d = Path(appdata) / APP_NAME
        d.mkdir(parents=True, exist_ok=True)
        return d
    return _ROOT


def vault_dir() -> Path:
    """加密資料（vault.json、nb_*.dat）的資料夾（會自動建立）。

    與 user_data_dir() 不同：不管開發模式還是 exe 模式，一律放 %AppData%\\NoteVault\\，
    絕不放進專案資料夾（避免密文被 git 追蹤）。環境變數 NOTEVAULT_DATA 可覆蓋（測試 / 另開一份資料用）。
    """
    override = os.environ.get("NOTEVAULT_DATA")
    if override:
        d = Path(override)
    else:
        d = Path(os.environ.get("APPDATA") or str(Path.home())) / APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def exe_dir() -> Path:
    """exe 所在資料夾（開發模式 = 專案資料夾）。只用來找舊版留在 exe 旁的檔案，不要在這裡寫資料。"""
    return Path(sys.executable).resolve().parent if is_frozen() else _ROOT
