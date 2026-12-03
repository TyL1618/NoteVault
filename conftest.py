"""pytest 設定：把專案根目錄放進 sys.path，讓 tests/ 能直接 import 根目錄的模組。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _never_touch_real_supabase(monkeypatch):
    """安全網：測試只准連本機假的 Supabase。任何連到 *.supabase.co 的請求直接失敗，避免測試不小心註冊 / 登入到真實的雲端。"""
    import urllib.request
    real = urllib.request.urlopen

    def guarded(req, *a, **k):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if ".supabase.co" in url:
            raise AssertionError(f"測試不可連真實 Supabase：{url}")
        return real(req, *a, **k)
    monkeypatch.setattr(urllib.request, "urlopen", guarded)
