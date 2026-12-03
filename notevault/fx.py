"""手繪玻璃面板（沿用 TOEIC 的畫法）：發光描邊、鏡面高光、頂部全息光條。靜態快取，不做持續動畫（安靜、不吃 CPU）。"""
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import QFrame, QLabel, QVBoxLayout

from notevault.theme import Colors


class StaticPaintMixin:
    """把手繪結果快取成 pixmap：尺寸沒變就只做一次 blit。mixin 要放在繼承串列最前面。"""

    def paint_content(self, p):
        raise NotImplementedError

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._static_paint_cache = None

    def paintEvent(self, e):
        dpr = self.devicePixelRatioF()
        pm = getattr(self, "_static_paint_cache", None)
        key = (self.width(), self.height(), dpr)
        if pm is None or getattr(self, "_static_key", None) != key:
            if self.width() <= 0 or self.height() <= 0:
                return
            self._static_key = key
            img = QImage(int(self.width() * dpr), int(self.height() * dpr), QImage.Format.Format_ARGB32_Premultiplied)
            img.setDevicePixelRatio(dpr)
            img.fill(0)
            q = QPainter(img)
            q.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            q.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
            self.paint_content(q)
            q.end()
            pm = QPixmap.fromImage(img)
            pm.setDevicePixelRatio(dpr)
            self._static_paint_cache = pm
        p = QPainter(self)
        p.drawPixmap(0, 0, pm)
        p.end()


def draw_inner_glow(p, rect, color, radius=10, layers=3, max_inset=5, base_alpha=26):
    glow = QColor(color)
    for i in range(layers, 0, -1):
        glow.setAlpha(int(base_alpha * (layers - i + 1) / layers))
        p.setPen(QPen(glow, 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        inset = i * (max_inset / layers)
        r = max(radius - inset, 2)
        p.drawRoundedRect(rect.adjusted(inset, inset, -inset, -inset), r, r)


def draw_specular(p, rect, radius=10, opacity=0.05):
    h = rect.height() * 0.4
    g = QLinearGradient(0, rect.top(), 0, rect.top() + h)
    g.setColorAt(0, QColor(255, 255, 255, int(255 * opacity)))
    g.setColorAt(1, QColor(255, 255, 255, 0))
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    p.save()
    p.setClipPath(path)
    p.fillRect(QRectF(rect.left(), rect.top(), rect.width(), h), QBrush(g))
    p.restore()


def holo_gradient(x0, y0, x1, y1):
    g = QLinearGradient(x0, y0, x1, y1)
    g.setColorAt(0.0, QColor(Colors.NEON_PINK))
    g.setColorAt(0.5, QColor(Colors.NEON_PURPLE))
    g.setColorAt(1.0, QColor(Colors.ACCENT))
    return g


class Panel(StaticPaintMixin, QFrame):
    """玻璃面板：漸層底、發光邊框、頂部全息光條。內容加進 self.body（QVBoxLayout）。"""

    def __init__(self, title="", parent=None, margins=(16, 16, 16, 14), accent=None):
        super().__init__(parent)
        self._accent = accent or Colors.ACCENT_DIM
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*margins)
        lay.setSpacing(10)
        self.head = None
        if title:
            self.head = QLabel(title)
            self.head.setStyleSheet("font-size:16px; font-weight:bold; background:transparent;")
            lay.addWidget(self.head)
        self.body = QVBoxLayout()
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(8)
        lay.addLayout(self.body, 1)

    def paint_content(self, p):
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        draw_inner_glow(p, r, self._accent, radius=12)
        g = QLinearGradient(0, 0, 0, r.height())
        g.setColorAt(0, QColor("#101b2c"))
        g.setColorAt(1, QColor("#0b1420"))
        p.setBrush(QBrush(g))
        bg = QLinearGradient(0, 0, 0, r.height())
        bg.setColorAt(0, QColor(self._accent))
        bg.setColorAt(1, QColor(Colors.BORDER))
        p.setPen(QPen(QBrush(bg), 1))
        p.drawRoundedRect(r, 12, 12)
        draw_specular(p, r, 12)
        p.setPen(QPen(QBrush(holo_gradient(r.left() + 16, 0, r.left() + 66, 0)), 2))
        p.drawLine(QPointF(r.left() + 16, r.top() + 3), QPointF(r.left() + 66, r.top() + 3))
