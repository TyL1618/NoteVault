"""開啟網址 / 無痕：預設瀏覽器偵測、無痕參數、備案、網址安全。全用假的登錄檔與假的啟動器，不會真的開瀏覽器。"""
from notevault import browser as B

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
FIREFOX = r"C:\Program Files\Mozilla Firefox\firefox.exe"


def test_parse_command_variants():
    assert B.parse_command(f'"{CHROME}" --single-argument %1') == CHROME
    assert B.parse_command(f'"{FIREFOX}" -osint -url "%1"') == FIREFOX
    assert B.parse_command(r"C:\Program Files\X Browser\x.exe --url %1") == r"C:\Program Files\X Browser\x.exe"
    assert B.parse_command("") is None and B.parse_command(None) is None


def test_private_flag_per_browser():
    assert B.browser_for_exe(CHROME) == B.Browser(CHROME, "Chrome", "--incognito")
    assert B.browser_for_exe(EDGE).flag == "--inprivate"
    assert B.browser_for_exe(FIREFOX).flag == "-private-window"
    assert B.browser_for_exe(r"C:\x\Brave.EXE").flag == "--incognito"            # 檔名不分大小寫
    assert B.browser_for_exe(r"C:\x\weirdbrowser.exe").flag is None


def test_default_browser_from_registry():
    b = B.default_browser(lambda: "ChromeHTML", lambda p: f'"{CHROME}" --single-argument %1')
    assert b.name == "Chrome" and b.exe == CHROME
    assert B.default_browser(lambda: None, lambda p: "x") is None
    assert B.default_browser(lambda: "ProgX", lambda p: None) is None


def test_private_uses_default_when_supported():
    launched = []
    ok, msg = B.open_url("https://a.com/x?y=1", True, launch=launched.append,
                         default=lambda: B.browser_for_exe(EDGE), exists=lambda p: False)
    assert ok and launched == [[EDGE, "--inprivate", "https://a.com/x?y=1"]] and msg == "已用 Edge 無痕開啟"


def test_private_falls_back_when_default_unsupported():
    launched = []
    unsupported = B.browser_for_exe(r"C:\x\weirdbrowser.exe")
    ok, msg = B.open_url("https://a.com", True, launch=launched.append, default=lambda: unsupported,
                         exists=lambda p: p.lower().endswith("chrome.exe") and "Program Files" in p and "(x86)" not in p)
    assert ok and launched and launched[0][1] == "--incognito" and "weirdbrowser" in msg and "不支援無痕" in msg


def test_private_no_browser_available():
    ok, msg = B.open_url("https://a.com", True, launch=lambda a: None, default=lambda: None, exists=lambda p: False)
    assert not ok and "找不到" in msg


def test_normal_open_uses_default_opener():
    seen = []
    ok, msg = B.open_url("http://a.com", False, opener=seen.append)
    assert ok and seen == ["http://a.com"]


def test_only_http_urls_and_no_argument_injection():
    launched, seen = [], []
    for evil in ("file:///c:/windows/system32/calc.exe", "javascript:alert(1)", "--user-data-dir=x", "https://a.com --new-window", "", "ftp://x"):
        ok, msg = B.open_url(evil, True, launch=launched.append, opener=seen.append, default=lambda: B.browser_for_exe(EDGE))
        assert not ok, evil
    assert launched == [] and seen == []


def test_launch_error_is_reported_not_raised():
    def boom(args):
        raise OSError("拒絕存取")
    ok, msg = B.open_url("https://a.com", True, launch=boom, default=lambda: B.browser_for_exe(EDGE))
    assert not ok and "無法啟動 Edge" in msg


def test_preferred_browser_used_for_normal_and_private_open():
    launched, seen = [], []
    only_chrome = lambda p: p == CHROME
    ok, msg = B.open_url("https://a.com", False, preferred="chrome.exe", launch=launched.append, opener=seen.append,
                         default=lambda: B.browser_for_exe(EDGE), exists=only_chrome)
    assert ok and launched == [[CHROME, "https://a.com"]] and seen == [] and msg == "已用 Chrome 開啟網站"
    launched.clear()
    ok, msg = B.open_url("https://a.com", True, preferred="chrome.exe", launch=launched.append,
                         default=lambda: B.browser_for_exe(EDGE), exists=only_chrome)
    assert ok and launched == [[CHROME, "--incognito", "https://a.com"]] and msg == "已用 Chrome 無痕開啟"


def test_preferred_missing_falls_back_to_system_default_with_note():
    launched, seen = [], []
    ok, msg = B.open_url("https://a.com", False, preferred="firefox.exe", launch=launched.append, opener=seen.append,
                         default=lambda: B.browser_for_exe(EDGE), exists=lambda p: False)
    assert ok and seen == ["https://a.com"] and launched == [] and "找不到指定的瀏覽器 Firefox" in msg
    ok, msg = B.open_url("https://a.com", True, preferred="firefox.exe", launch=launched.append,
                         default=lambda: B.browser_for_exe(EDGE), exists=lambda p: False)
    assert ok and launched == [[EDGE, "--inprivate", "https://a.com"]] and "找不到指定的瀏覽器" in msg


def test_preferred_url_still_validated():
    launched = []
    ok, _ = B.open_url("--user-data-dir=x", False, preferred="chrome.exe", launch=launched.append,
                       default=lambda: None, exists=lambda p: True)
    assert not ok and launched == []


def test_installed_lists_found_browsers_and_default_in_odd_location():
    odd = r"D:\Portable\chrome.exe"
    dflt = B.browser_for_exe(odd)
    names = [e for e, _ in B.installed(dflt, exists=lambda p: p == odd)]
    assert names == ["chrome.exe"]
    assert B.installed(None, exists=lambda p: False) == []
