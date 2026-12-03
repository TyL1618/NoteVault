"""讓 Windows 11 的系統標題列配合程式配色（DWM 屬性）。

只改顏色，不改版面：拖曳、貼邊分割、Win+方向鍵、雙擊最大化等系統行為全部照舊。
Windows 10 / 舊版 Win11 不支援的屬性會被系統忽略（回傳錯誤碼，這裡直接略過），標題列維持預設樣子。
"""
from __future__ import annotations

import sys

from PyQt6.QtCore import QEvent, QObject
from PyQt6.QtWidgets import QMainWindow, QWidget

from notevault.theme import Colors

DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_BORDER_COLOR = 34
DWMWA_CAPTION_COLOR = 35
DWMWA_TEXT_COLOR = 36


def colorref(hex_color: str) -> int:
    """'#rrggbb' -> Windows COLORREF（0x00BBGGRR）。"""
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return (b << 16) | (g << 8) | r


def style_titlebar(hwnd: int, caption: str, text: str, border: str) -> None:
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes
    dwm = ctypes.windll.dwmapi
    dwm.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    for attr, value in ((DWMWA_USE_IMMERSIVE_DARK_MODE, 1),
                        (DWMWA_CAPTION_COLOR, colorref(caption)),
                        (DWMWA_TEXT_COLOR, colorref(text)),
                        (DWMWA_BORDER_COLOR, colorref(border))):
        v = ctypes.c_int(value)
        dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), attr, ctypes.byref(v), ctypes.sizeof(v))


class TitleBarStyler(QObject):
    """裝在 QApplication 上：每個頂層視窗（主視窗、對話框）第一次顯示時套用標題列配色。"""

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Show and isinstance(obj, QWidget) and obj.isWindow():
            try:
                bg = Colors.BG_BASE if isinstance(obj, QMainWindow) else Colors.BG_SURFACE
                style_titlebar(int(obj.winId()), bg, Colors.TEXT_PRIMARY, Colors.ACCENT_DARK)
            except Exception:  # 標題列配色只是裝飾，任何失敗都不能影響程式
                pass
        return False
