"""使用者設定（config.json）讀寫：放在 user_data_dir()，不放 exe 旁。"""
import json
import os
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


# ───────── 介面大小（整個介面等比放大，給大螢幕 / 直立螢幕 / 眼睛吃力的人）─────────
UI_SCALES = (1.0, 1.25, 1.5, 1.75, 2.0)


def ui_scale(data: dict | None) -> float:
    """設定裡的介面倍率；沒設或亂填就 1.0，填了不在清單裡的值就取最接近的一個。"""
    try:
        v = float((data or {}).get("ui_scale", 1.0))
    except (TypeError, ValueError):
        return 1.0
    if v != v or v <= 0:          # NaN / 非正數
        return 1.0
    return min(UI_SCALES, key=lambda x: abs(x - v))


def apply_ui_scale(data: dict | None) -> float:
    """在建立 QApplication「之前」呼叫：用 Qt 內建的 QT_SCALE_FACTOR 把字體、按鈕、間距一起等比放大（需重新啟動才生效）。
    倍率是 1.0 時不碰環境變數（使用者自己設的 QT_SCALE_FACTOR 仍然有效）。"""
    s = ui_scale(data)
    if s != 1.0:
        os.environ["QT_SCALE_FACTOR"] = repr(s)
    return s
