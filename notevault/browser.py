r"""開啟網址：用預設瀏覽器，或用無痕（私密）視窗開。不依賴 Qt。

無痕視窗沒有跨瀏覽器的標準做法，所以這裡：
  1. 從 Windows 登錄檔找出「預設瀏覽器」是誰（https 的 UserChoice → ProgId → 開啟指令的 exe）。
  2. 依 exe 檔名決定無痕參數：Chrome / Brave / Vivaldi `--incognito`、Edge `--inprivate`、Firefox `-private-window`、Opera `--private`。
  3. 預設瀏覽器不支援無痕（或找不到）→ 退而求其次，用有裝的 Edge / Chrome / Firefox / Brave，並告訴使用者實際用了哪個。
網址一律以「引數陣列」傳給瀏覽器（不經過 shell），而且只接受 http / https，不會被塞入額外參數。"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import webbrowser
from dataclasses import dataclass
from typing import Callable

# exe 檔名（小寫）→ (顯示名稱, 無痕參數)
KNOWN = {
    "chrome.exe": ("Chrome", "--incognito"),
    "msedge.exe": ("Edge", "--inprivate"),
    "firefox.exe": ("Firefox", "-private-window"),
    "brave.exe": ("Brave", "--incognito"),
    "vivaldi.exe": ("Vivaldi", "--incognito"),
    "opera.exe": ("Opera", "--private"),
    "chromium.exe": ("Chromium", "--incognito"),
    "librewolf.exe": ("LibreWolf", "-private-window"),
    "waterfox.exe": ("Waterfox", "-private-window"),
}

# 常見瀏覽器的安裝位置（依序嘗試）。順序也是「預設瀏覽器不支援無痕時」的備案順序（Edge 是 Windows 內建所以放第一個）
KNOWN_PATHS = {
    "msedge.exe": [
        r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
        r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
    ],
    "chrome.exe": [
        r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
        r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
        r"%LocalAppData%\Google\Chrome\Application\chrome.exe",
    ],
    "firefox.exe": [
        r"%ProgramFiles%\Mozilla Firefox\firefox.exe",
        r"%ProgramFiles(x86)%\Mozilla Firefox\firefox.exe",
    ],
    "brave.exe": [
        r"%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe",
        r"%LocalAppData%\BraveSoftware\Brave-Browser\Application\brave.exe",
    ],
    "vivaldi.exe": [
        r"%LocalAppData%\Vivaldi\Application\vivaldi.exe",
        r"%ProgramFiles%\Vivaldi\Application\vivaldi.exe",
    ],
    "opera.exe": [
        r"%LocalAppData%\Programs\Opera\opera.exe",
        r"%ProgramFiles%\Opera\opera.exe",
    ],
}
FALLBACK_PATHS = [pat for pats in KNOWN_PATHS.values() for pat in pats]

_HTTP = re.compile(r"^https?://\S+$", re.IGNORECASE)


@dataclass(frozen=True)
class Browser:
    exe: str
    name: str
    flag: str | None            # None = 不支援無痕


def browser_for_exe(exe: str) -> Browser:
    base = os.path.basename(exe).lower()
    name, flag = KNOWN.get(base, (os.path.splitext(os.path.basename(exe))[0] or exe, None))
    return Browser(exe, name, flag)


def parse_command(cmd: str) -> str | None:
    r"""從登錄檔的開啟指令取出 exe 路徑，例如 `"C:\Program Files\X\x.exe" --single-argument %1` → `C:\Program Files\X\x.exe`。"""
    cmd = os.path.expandvars((cmd or "").strip())
    if not cmd:
        return None
    m = re.match(r'^"([^"]+)"', cmd)
    if m:
        return m.group(1)
    m = re.match(r"^(.+?\.exe)\b", cmd, re.IGNORECASE)          # 沒加引號但路徑含空白：取到第一個 .exe 為止
    return m.group(1) if m else cmd.split(" ")[0]


# ───────── Windows 登錄檔（測試時用假的取代）─────────
def _reg_default_progid() -> str | None:
    if sys.platform != "win32":
        return None
    import winreg
    for scheme in ("https", "http"):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                rf"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\{scheme}\UserChoice") as k:
                return winreg.QueryValueEx(k, "ProgId")[0]
        except OSError:
            continue
    return None


def _reg_open_command(progid: str) -> str | None:
    if sys.platform != "win32" or not progid:
        return None
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"{progid}\shell\open\command") as k:
            return winreg.QueryValueEx(k, "")[0]
    except OSError:
        return None


def default_browser(read_progid: Callable[[], str | None] = _reg_default_progid,
                    read_command: Callable[[str], str | None] = _reg_open_command) -> Browser | None:
    progid = read_progid()
    exe = parse_command(read_command(progid) or "") if progid else None
    return browser_for_exe(exe) if exe else None


def private_capable(default: Browser | None, exists: Callable[[str], bool] = os.path.isfile) -> Browser | None:
    """能開無痕的瀏覽器：預設瀏覽器支援就用它，否則用有裝的 Edge / Chrome / Firefox / Brave 第一個。"""
    if default is not None and default.flag:
        return default
    for pattern in FALLBACK_PATHS:
        path = os.path.expandvars(pattern)
        if "%" not in path and exists(path):
            return browser_for_exe(path)
    return None


def find_browser(exe_name: str, default: Browser | None = None,
                 exists: Callable[[str], bool] = os.path.isfile) -> Browser | None:
    """找這台電腦上某個瀏覽器（exe_name 如 "chrome.exe"）：先看常見安裝位置，再看預設瀏覽器是不是它（裝在非常規位置時）。"""
    exe_name = (exe_name or "").lower()
    for pattern in KNOWN_PATHS.get(exe_name, []):
        path = os.path.expandvars(pattern)
        if "%" not in path and exists(path):
            return browser_for_exe(path)
    if default is not None and os.path.basename(default.exe).lower() == exe_name and exists(default.exe):
        return default
    return None


def installed(default: Browser | None = None, exists: Callable[[str], bool] = os.path.isfile) -> list[tuple[str, Browser]]:
    """這台電腦上找得到的瀏覽器，回傳 [(exe 檔名, Browser)]，給設定頁的下拉選單用。"""
    out = []
    for exe_name in KNOWN_PATHS:
        b = find_browser(exe_name, default, exists)
        if b is not None:
            out.append((exe_name, b))
    return out


def safe_url(url: str) -> str | None:
    u = (url or "").strip()
    return u if _HTTP.match(u) else None


def _launch(args: list[str]) -> None:
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(args, close_fds=True, creationflags=flags,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def open_url(url: str, private: bool = False, *, preferred: str = "", launch: Callable[[list[str]], None] = _launch,
             opener: Callable[[str], object] = webbrowser.open,
             default: Callable[[], Browser | None] = default_browser,
             exists: Callable[[str], bool] = os.path.isfile) -> tuple[bool, str]:
    """開啟網址。回傳 (成功與否, 要顯示給使用者的一句話)。private=True 用無痕視窗。

    preferred = 設定裡指定的瀏覽器 exe 檔名（如 "chrome.exe"）；空字串 = 跟隨系統預設。
    指定的瀏覽器找不到（例如被解除安裝）時，退回跟隨系統預設，並在訊息裡說明。"""
    u = safe_url(url)
    if u is None:
        return False, "只能開啟 http / https 網址"
    dflt = default()
    note = ""
    if preferred:
        pb = find_browser(preferred, dflt, exists)
        if pb is not None:
            return _launch_in(pb, u, private, launch)
        note = f"（找不到指定的瀏覽器 {browser_for_exe(preferred).name}，改用系統預設）"
    if not private:
        opener(u)
        return True, "已開啟網站" + note
    b = private_capable(dflt, exists)
    if b is None:
        return False, "找不到支援無痕視窗的瀏覽器（Chrome / Edge / Firefox / Brave）"
    ok, msg = _launch_in(b, u, True, launch)
    if ok and dflt is not None and dflt.exe.lower() != b.exe.lower():
        msg = f"已用 {b.name} 無痕開啟（預設瀏覽器 {dflt.name} 不支援無痕）"
    return ok, msg + note


def _launch_in(b: Browser, url: str, private: bool, launch: Callable[[list[str]], None]) -> tuple[bool, str]:
    args = [b.exe, b.flag, url] if private and b.flag else [b.exe, url]
    try:
        launch(args)
    except OSError as e:
        return False, f"無法啟動 {b.name}：{e}"
    return True, f"已用 {b.name} 無痕開啟" if private and b.flag else f"已用 {b.name} 開啟網站"
