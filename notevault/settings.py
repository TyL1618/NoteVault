"""使用者設定（config.json）讀寫：放在 user_data_dir()，不放 exe 旁。"""
import json
import shutil
from pathlib import Path

from notevault.app_paths import exe_dir, is_frozen, user_data_dir

CONFIG_NAME = "config.json"


def config_path() -> Path:
    return user_data_dir() / CONFIG_NAME


def migrate_legacy_config() -> bool:
    """舊版把 config.json 放在 exe 旁：exe 模式第一次啟動時搬到 user_data_dir()。回傳是否有搬。"""
    if not is_frozen():
        return False
    old = exe_dir() / CONFIG_NAME
    new = config_path()
    if old.is_file() and not new.exists():
        shutil.move(str(old), str(new))
        return True
    return False


def load_settings(default: dict | None = None) -> dict:
    """讀設定；檔案不存在或壞掉就回傳 default（不丟例外，避免啟動就掛）。"""
    try:
        data = json.loads(config_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else dict(default or {})
    except (OSError, ValueError):
        return dict(default or {})


def save_settings(data: dict) -> None:
    """先寫暫存檔再換名，避免寫到一半當機把設定弄壞。"""
    p = config_path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)
