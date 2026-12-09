"""網址清單（自繪列）與右側預覽面板。"""
from __future__ import annotations

import base64

import math

from PyQt6.QtCore import QObject, QPointF, QRect, QRectF, QRunnable, QSize, Qt, pyqtSignal
from PyQt6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QImage, QLinearGradient, QPainter, QPainterPath,
                         QPen, QPixmap, QTextOption)
from PyQt6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton,
                             QScrollArea, QSizePolicy, QStackedWidget, QStyle, QStyledItemDelegate, QTextEdit,
                             QVBoxLayout, QWidget)

from notevault import preview
from notevault import urltools
from notevault.theme import Colors, Fonts

ENTRY_ROLE = Qt.ItemDataRole.UserRole


def make_btn(text: str, cls: str = "", tip: str = "") -> QPushButton:
    b = QPushButton(text)
    if cls:
        b.setProperty("cls", cls)
    if tip:
        b.setToolTip(tip)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


_PM_CACHE: dict[str, QPixmap] = {}


def pixmap_from_b64(b64: str) -> QPixmap | None:
    """base64 圖片 -> QPixmap（有快取：清單每次重繪都會用到，不能每次都重新解碼）。"""
    if not b64:
        return None
    pm = _PM_CACHE.get(b64)
    if pm is None:
        pm = QPixmap()
        try:
            ok = pm.loadFromData(base64.b64decode(b64))
        except ValueError:
            ok = False
        if not ok:
            return None
        if len(_PM_CACHE) > 300:
            _PM_CACHE.clear()
        _PM_CACHE[b64] = pm
    return pm


def icon_pixmap(entry: dict) -> QPixmap | None:
    """從 entry['meta']['icon']（base64 PNG）還原小圖示；沒有就回 None。"""
    return pixmap_from_b64((entry.get("meta") or {}).get("icon", ""))


def thumb_pixmap(entry: dict) -> QPixmap | None:
    """使用者自己掛上去的縮圖（entry['thumb']）；沒有就回 None。"""
    return pixmap_from_b64(entry.get("thumb", ""))


THUMB_MAX_W, THUMB_MAX_H = 720, 450
IMAGE_FILTER = "圖片 (*.png *.jpg *.jpeg *.bmp *.gif *.webp *.ico);;所有檔案 (*.*)"


def make_thumb_b64(img: QImage) -> str:
    """自訂縮圖：縮到 720x450 以內、壓成 JPEG（透明背景先墊深色底）再轉 base64；失敗回空字串。"""
    if img.isNull():
        return ""
    if img.width() > THUMB_MAX_W or img.height() > THUMB_MAX_H:
        img = img.scaled(THUMB_MAX_W, THUMB_MAX_H, Qt.AspectRatioMode.KeepAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    flat = QImage(img.size(), QImage.Format.Format_RGB32)
    flat.fill(QColor(Colors.BG_DARKER))
    q = QPainter(flat)
    q.drawImage(0, 0, img)
    q.end()
    from PyQt6.QtCore import QBuffer, QByteArray, QIODevice
    for fmt in ("JPEG", "PNG"):
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        if flat.save(buf, fmt, 82) if fmt == "JPEG" else flat.save(buf, fmt):
            return base64.b64encode(bytes(ba.data())).decode("ascii")
    return ""


def clipboard_image() -> QImage | None:
    """剪貼簿裡的圖片（Win+Shift+S 截圖、複製的圖片）或複製的圖片檔；沒有就回 None。"""
    from PyQt6.QtGui import QGuiApplication
    cb = QGuiApplication.clipboard()
    img = cb.image()
    if not img.isNull():
        return img
    md = cb.mimeData()
    if md is not None and md.hasUrls():
        for u in md.urls():
            if u.isLocalFile():
                im = QImage(u.toLocalFile())
                if not im.isNull():
                    return im
    return None


def load_image_file(path: str) -> QImage | None:
    im = QImage(path)
    return None if im.isNull() else im


def make_icon_b64(raw: bytes) -> str:
    """把抓到的 favicon（ico/png/…）縮成 32x32 PNG 再轉 base64；讀不了就回空字串。"""
    img = QImage()
    if not raw or not img.loadFromData(raw) or img.isNull():
        return ""
    img = img.scaled(32, 32, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    from PyQt6.QtCore import QBuffer, QByteArray, QIODevice
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    data = bytes(ba.data())
    return base64.b64encode(data).decode("ascii") if len(data) < 12000 else ""


# ───────────────────────── 網址清單 ─────────────────────────
class EntryDelegate(QStyledItemDelegate):
    BASE_H = 62
    ACCT_H = 22

    def _entry(self, index) -> dict:
        lst = self.parent()
        return (lst.entry(index.data(ENTRY_ROLE)) if lst is not None else None) or {}

    def sizeHint(self, option, index):
        e = self._entry(index)
        h = self.BASE_H + (self.ACCT_H if (e.get("user") or e.get("pw")) else 0)
        return QSize(option.rect.width(), h)

    def paint(self, p: QPainter, option, index):
        e = self._entry(index)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(option.rect).adjusted(3, 3, -3, -3)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        path = QPainterPath()
        path.addRoundedRect(r, 9, 9)
        if selected:
            g = QLinearGradient(r.topLeft(), r.bottomRight())
            g.setColorAt(0, QColor("#16304a"))
            g.setColorAt(1, QColor("#122338"))
            p.fillPath(path, QBrush(g))
            p.setPen(QPen(QColor(Colors.ACCENT), 1.4))
        else:
            p.fillPath(path, QColor(Colors.BG_ELEVATED if hover else Colors.BG_DARKER))
            p.setPen(QPen(QColor(Colors.BORDER_BRIGHT if hover else Colors.BORDER_SUBTLE), 1))
        p.drawPath(path)
        if selected:  # 左側霓虹色條
            bar = QPainterPath()
            bar.addRoundedRect(QRectF(r.left() + 1, r.top() + 9, 3.5, r.height() - 18), 1.7, 1.7)
            p.fillPath(bar, QColor(Colors.ACCENT))

        x0 = int(r.left()) + 16
        # 小圖示（抓過網站才有，否則畫字母圓章）
        icon_box = QRect(x0, int(r.top()) + 11, 28, 28)
        pm = icon_pixmap(e)
        custom = thumb_pixmap(e)
        if custom is not None:      # 自己掛的縮圖：置中裁成方形當小圖示
            clip = QPainterPath()
            clip.addRoundedRect(QRectF(icon_box), 6, 6)
            p.save()
            p.setClipPath(clip)
            s = custom.scaled(28, 28, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                              Qt.TransformationMode.SmoothTransformation)
            p.drawPixmap(icon_box.x() - (s.width() - 28) // 2, icon_box.y() - (s.height() - 28) // 2, s)
            p.restore()
            p.setPen(QPen(QColor(Colors.ACCENT_DARK), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(icon_box), 6, 6)
        elif pm is not None:
            p.drawPixmap(icon_box, pm.scaled(28, 28, Qt.AspectRatioMode.KeepAspectRatio,
                                             Qt.TransformationMode.SmoothTransformation))
        else:
            host = urltools.host_of(e.get("url", "")) or "?"
            main = urltools.split_domain(host)[0] or "?"
            p.setPen(QPen(QColor(Colors.ACCENT_DARK), 1.2))
            p.setBrush(QColor("#0c2236"))
            p.drawEllipse(icon_box)
            p.setPen(QColor(Colors.ACCENT_DIM))
            f = QFont(Fonts.UI, 11)
            f.setBold(True)
            p.setFont(f)
            p.drawText(icon_box, Qt.AlignmentFlag.AlignCenter, main[:1].upper())

        tx = x0 + 28 + 12
        tw = int(r.right()) - tx - 12
        y = int(r.top()) + 8

        f1 = QFont(Fonts.UI, 11)
        f1.setBold(True)
        p.setFont(f1)
        p.setPen(QColor(Colors.ACCENT))
        fm = QFontMetrics(f1)
        p.drawText(QRect(tx, y, tw, 22), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   fm.elidedText(e.get("url", ""), Qt.TextElideMode.ElideMiddle, tw))
        y += 24

        memo = (e.get("memo") or "").strip().replace("\n", "　")
        title = ((e.get("meta") or {}).get("title") or "").strip()
        f2 = QFont(Fonts.UI, 10)
        p.setFont(f2)
        fm2 = QFontMetrics(f2)
        if memo:
            p.setPen(QColor(Colors.TEXT_PRIMARY if selected else Colors.TEXT_SECONDARY))
            txt = memo
        elif title:
            p.setPen(QColor(Colors.TEXT_MUTED))
            txt = title
        else:
            p.setPen(QColor(Colors.TEXT_DISABLED))
            txt = "（沒有備註）"
        p.drawText(QRect(tx, y, tw, 20), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   fm2.elidedText(txt, Qt.TextElideMode.ElideRight, tw))
        y += 22

        if e.get("user") or e.get("pw"):
            f3 = QFont(Fonts.UI, 9)
            p.setFont(f3)
            p.setPen(QColor(Colors.AMBER))
            bits = []
            if e.get("user"):
                bits.append(f"帳號 {e['user']}")
            if e.get("pw"):
                bits.append("密碼 ••••••")
            fm3 = QFontMetrics(f3)
            p.drawText(QRect(tx, y, tw, 18), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       fm3.elidedText("　".join(bits), Qt.TextElideMode.ElideRight, tw))
        p.restore()


OPEN_ROLE = Qt.ItemDataRole.UserRole + 1
COLOR_ROLE = Qt.ItemDataRole.UserRole + 2
HIDDEN_ROLE = Qt.ItemDataRole.UserRole + 3          # True = 這本是「隱藏」的（只有在「暫時顯示隱藏的筆記本」時才會出現在清單上）


class NotebookDelegate(QStyledItemDelegate):
    """左側筆記本清單的自繪列。
    - 開啟中（OPEN_ROLE=True，右邊正在顯示這本）：粉紅色外框 + 左側色條 + 「開啟中」標籤（點一下就開啟，所以平常只有這一種框）
    - 多選（清單的 "multi" 屬性為 True，Ctrl / Shift + 點擊時）：被選到的列畫青色高亮，用來一次刪除多本。"""

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), 50)

    def updateEditorGeometry(self, editor, option, index):
        editor.setGeometry(option.rect.adjusted(32, 6, -6, -6))     # 左邊留給色點

    def paint(self, p: QPainter, option, index):
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(option.rect).adjusted(3, 3, -3, -3)
        # 點一下就開啟，所以平常不畫「選取框」，只有開啟中的粉紅框；Ctrl / Shift 多選（為了一次刪除）時才畫選取高亮
        selected = bool(option.state & QStyle.StateFlag.State_Selected) and bool(option.widget is not None and option.widget.property("multi"))
        # 鍵盤游標（方向鍵移動的目前列）用淡淡的 hover 樣式表示，不然看不出現在在哪
        hover = bool(option.state & (QStyle.StateFlag.State_MouseOver | QStyle.StateFlag.State_HasFocus))
        opened = bool(index.data(OPEN_ROLE))
        path = QPainterPath()
        path.addRoundedRect(r, 9, 9)
        if selected:
            g = QLinearGradient(r.topLeft(), r.bottomRight())
            g.setColorAt(0, QColor("#16304a"))
            g.setColorAt(1, QColor("#122338"))
            p.fillPath(path, QBrush(g))
        else:
            p.fillPath(path, QColor(Colors.BG_ELEVATED if hover else Colors.BG_DARKER))
        # 顏色標記：從左邊淡淡染進來（每本固定一個色）
        color = QColor(index.data(COLOR_ROLE) or Colors.ACCENT)
        tint = QLinearGradient(r.left(), 0, r.right(), 0)
        c0 = QColor(color)
        c0.setAlpha(52 if selected else 34)
        c1 = QColor(color)
        c1.setAlpha(0)
        tint.setColorAt(0, c0)
        tint.setColorAt(0.7, c1)
        tint.setColorAt(1, c1)
        p.fillPath(path, QBrush(tint))
        if opened:
            glow = QColor(Colors.NEON_PINK)
            glow.setAlpha(70)
            p.setPen(QPen(glow, 4))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r.adjusted(-1, -1, 1, 1), 10, 10)
            p.setPen(QPen(QColor(Colors.NEON_PINK), 1.6))
        elif selected:
            p.setPen(QPen(QColor(Colors.ACCENT), 1.4))
        else:
            p.setPen(QPen(QColor(Colors.BORDER_BRIGHT if hover else Colors.BORDER_SUBTLE), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        if opened:
            bar = QPainterPath()
            bar.addRoundedRect(QRectF(r.left() + 1, r.top() + 9, 3.5, r.height() - 18), 1.7, 1.7)
            p.fillPath(bar, QColor(Colors.NEON_PINK))

        # 色點（外圈柔光 + 實心點）
        cy = r.center().y()
        halo = QColor(color)
        halo.setAlpha(60)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(QPointF(r.left() + 22, cy), 8, 8)
        p.setBrush(color)
        p.drawEllipse(QPointF(r.left() + 22, cy), 5, 5)

        tag_w = 0
        hidden = bool(index.data(HIDDEN_ROLE))
        if opened or hidden:
            tag = "開啟中" if opened else "已隱藏"
            f = QFont(Fonts.UI, 8)
            f.setBold(True)
            p.setFont(f)
            tag_w = QFontMetrics(f).horizontalAdvance(tag) + 14
            p.setPen(QColor(Colors.NEON_PINK if opened else Colors.AMBER))
            p.drawText(QRectF(r.right() - tag_w - 4, r.top(), tag_w, r.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, tag)
        f = QFont(Fonts.UI, 11)
        f.setBold(selected or opened)
        p.setFont(f)
        if selected or opened:
            p.setPen(QColor("#ffffff"))
        else:   # 文字微微染上標記色（80% 白 + 20% 色），既保持對比又好區分
            p.setPen(QColor(int(color.red() * 0.2 + 255 * 0.8), int(color.green() * 0.2 + 255 * 0.8),
                            int(color.blue() * 0.2 + 255 * 0.8)))
        tx = int(r.left()) + 38
        tw = int(r.width()) - 38 - tag_w - 12
        p.drawText(QRect(tx, int(r.top()), tw, int(r.height())),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   QFontMetrics(f).elidedText(index.data(Qt.ItemDataRole.DisplayRole) or "",
                                              Qt.TextElideMode.ElideRight, tw))
        p.restore()


class EntryList(QListWidget):
    """Ctrl+點擊多選、Shift+點擊連選。沒有編輯觸發（雙擊 = 開啟網站）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setItemDelegate(EntryDelegate(self))
        self.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QListWidget.EditTrigger.NoEditTriggers)
        self.setMouseTracking(True)
        self.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.setUniformItemSizes(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setSpacing(0)
        self._by_id: dict[str, dict] = {}

    # 注意：項目只存 id。PyQt 會把 setData 的 dict 轉成 QVariantMap 並「複製」一份，
    # 之後改到的就是複本、不會進到真正的資料（編輯網址會存不進去）。一律用 id 回頭查原始 dict。
    def entry(self, entry_id) -> dict | None:
        return self._by_id.get(entry_id)

    def entry_of(self, item) -> dict | None:
        return self._by_id.get(item.data(ENTRY_ROLE)) if item is not None else None

    def set_entries(self, entries: list[dict], keep_ids: set[str] | None = None, current_id: str | None = None):
        self.blockSignals(True)
        self.clear()
        self._by_id = {e["id"]: e for e in entries}
        cur_item = None
        for e in entries:
            it = QListWidgetItem()
            it.setData(ENTRY_ROLE, e["id"])
            self.addItem(it)
            if keep_ids and e["id"] in keep_ids:
                it.setSelected(True)
            if current_id and e["id"] == current_id:
                cur_item = it
        if cur_item is not None:
            self.setCurrentItem(cur_item, self.selectionModel().SelectionFlag.NoUpdate)
        self.blockSignals(False)

    def selected_entries(self) -> list[dict]:
        items = sorted(self.selectedItems(), key=lambda i: self.row(i))
        return [e for e in (self.entry_of(i) for i in items) if e is not None]

    def refresh_rows(self):
        self.viewport().update()
        self.doItemsLayout()


# ───────────────────────── 預覽 ─────────────────────────
class _PreviewSignals(QObject):
    done = pyqtSignal(str, dict, bytes, bytes)    # entry_id, info, 縮圖 bytes, favicon bytes


class PreviewTask(QRunnable):
    def __init__(self, entry_id: str, url: str, signals: _PreviewSignals):
        super().__init__()
        self.entry_id, self.url, self.signals = entry_id, url, signals

    def run(self):
        img = icon = b""
        try:
            info = preview.fetch_preview(self.url)
            if info.get("ok") and info.get("image_url"):
                img = preview.fetch_bytes(info["image_url"]) or b""
            if info.get("icon_url"):
                icon = preview.fetch_bytes(info["icon_url"], 512 * 1024) or b""
        except Exception as e:  # 任何意外都不能讓執行緒帶著例外消失
            info = {"ok": False, "error": f"預覽失敗：{e}", "status": 0, "title": "", "description": "",
                    "site": "", "final_url": "", "image_url": "", "icon_url": ""}
        self.signals.done.emit(self.entry_id, info, img, icon)


def new_preview_signals(parent: QObject) -> _PreviewSignals:
    return _PreviewSignals(parent)


THUMB_MIN_H, THUMB_MAX_BOX_H = 96, 240
THUMB_ASPECT = 9 / 16                  # 縮圖區的寬高比：高度 = 寬度 × 9/16（夾在上下限之間），圖片在裡面等比縮放並置中


class ThumbLabel(QWidget):
    """縮圖區：高度跟著寬度走（16:9，有上下限），有圖就等比縮放、水平垂直置中，絕不裁切；沒有圖就畫網域字母圓章。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        sp = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        sp.setHeightForWidth(True)
        self.setSizePolicy(sp)
        self.setMinimumWidth(0)
        self._pm: QPixmap | None = None
        self._letter = "?"
        self._note = ""

    @staticmethod
    def box_height(width: int) -> int:
        return int(max(THUMB_MIN_H, min(width * THUMB_ASPECT, THUMB_MAX_BOX_H)))

    @staticmethod
    def fit_rect(pw: int, ph: int, r: QRectF) -> QRectF:
        """圖片（pw×ph）在區域 r 裡的位置與大小：等比縮放、水平垂直置中、不超出 r；小圖最多放大 2 倍。"""
        pw, ph = max(1, pw), max(1, ph)
        k = min(r.width() / pw, r.height() / ph, 2.0)
        tw, th = max(1.0, int(pw * k)), max(1.0, int(ph * k))
        return QRectF(r.left() + (r.width() - tw) / 2, r.top() + (r.height() - th) / 2, tw, th)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, w: int) -> int:
        return self.box_height(w)

    def sizeHint(self) -> QSize:
        return QSize(240, self.box_height(240))

    def minimumSizeHint(self) -> QSize:
        return QSize(40, THUMB_MIN_H)

    def set_content(self, pm: QPixmap | None, letter: str, note: str = ""):
        self._pm, self._letter, self._note = pm, (letter or "?")[:1].upper(), note
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(r, 10, 10)
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, QColor("#0e1d30"))
        g.setColorAt(1, QColor("#0a1422"))
        p.fillPath(path, QBrush(g))
        if self._pm is not None and not self._pm.isNull():
            p.save()
            p.setClipPath(path)
            # 等比縮放塞進區域（不裁切）；小圖（例如 favicon）最多放大 2 倍，避免糊成一團
            t = self.fit_rect(self._pm.width(), self._pm.height(), r)
            scaled = self._pm.scaled(int(t.width()), int(t.height()), Qt.AspectRatioMode.IgnoreAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation)
            p.drawPixmap(int(t.left()), int(t.top()), scaled)
            p.restore()
        else:
            c = r.center()
            rad = max(14.0, min(36.0, r.height() * 0.28, r.width() * 0.28))      # 圓章也跟著區域大小縮放
            show_note = bool(self._note) and r.height() >= 120
            if show_note:
                c = QPointF(c.x(), c.y() - 10)
            p.setPen(QPen(QColor(Colors.ACCENT_DARK), 2))
            p.setBrush(QColor("#0c2236"))
            p.drawEllipse(c, rad, rad)
            f = QFont(Fonts.UI)
            f.setPixelSize(max(10, int(rad * 0.72)))
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor(Colors.ACCENT))
            p.drawText(QRectF(c.x() - rad, c.y() - rad, rad * 2, rad * 2), Qt.AlignmentFlag.AlignCenter, self._letter)
            if show_note:
                p.setFont(QFont(Fonts.UI, 9))
                p.setPen(QColor(Colors.TEXT_MUTED))
                p.drawText(QRectF(r.left() + 6, r.bottom() - 28, r.width() - 12, 22), Qt.AlignmentFlag.AlignCenter, self._note)
        p.setPen(QPen(QColor(Colors.BORDER), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.end()


class AutoText(QTextEdit):
    """唯讀、可用滑鼠選取複製的文字區：連很長的網址（沒有空白）也會斷行，高度依目前寬度自動計算，
    最小寬度幾乎是 0 —— 所以不會把整個面板撐寬、也不會被切掉。取代會把版面撐破的 QLabel(wordWrap)。"""

    def __init__(self, color=Colors.TEXT_PRIMARY, size=13, bold=False, mono=False, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.document().setDocumentMargin(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        fam = f"font-family:{Fonts.MONO};" if mono else ""
        self.setStyleSheet(f"QTextEdit {{ color:{color}; font-size:{size}px; {'font-weight:bold;' if bold else ''} {fam}"
                           "background:transparent; border:none; padding:0; }")
        self.setFixedHeight(size + 6)

    def setText(self, text: str):
        self.setPlainText(text or "")
        self._fit()

    def text(self) -> str:
        return self.toPlainText()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit()

    def _fit(self):
        w = self.viewport().width()
        if w <= 0:
            return
        self.document().setTextWidth(w)
        h = int(math.ceil(self.document().size().height())) + 2
        if h != self.height():
            self.setFixedHeight(h)

    def sizeHint(self) -> QSize:
        return QSize(120, self.height())

    def minimumSizeHint(self) -> QSize:
        return QSize(20, self.height())


class ResponsiveButtons(QWidget):
    """一排按鈕：依「目前寬度」自動決定一排放幾顆（每顆至少 min_w 寬），放不下就換行，按鈕等寬、全部看得到。"""

    def __init__(self, buttons: list, min_w: int = 104, parent=None):
        super().__init__(parent)
        self._buttons = list(buttons)
        self._min_w = min_w
        self._cols = 0
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(6)
        self.setMinimumWidth(0)
        for b in self._buttons:
            b.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            b.setMinimumWidth(0)
        self._regrid(len(self._buttons))

    def columns_for(self, width: int) -> int:
        """放得下幾欄：先算「每顆至少 min_w 寬」的上限，再挑不超過上限的最大「約數」，這樣每一排都排滿（6 顆 → 6 / 3 / 2 / 1，不會出現 4+2）。"""
        n = len(self._buttons)
        limit = max(1, min(n, width // self._min_w))
        return max(d for d in range(1, limit + 1) if n % d == 0)

    def _regrid(self, cols: int):
        if cols == self._cols:
            return
        self._cols = cols
        for b in self._buttons:
            self._grid.removeWidget(b)
        for i, b in enumerate(self._buttons):
            self._grid.addWidget(b, i // cols, i % cols)
        for c in range(len(self._buttons)):
            self._grid.setColumnStretch(c, 1 if c < cols else 0)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._regrid(self.columns_for(self.width()))

    def sizeHint(self) -> QSize:
        return QSize(self._min_w * 2, self._grid.sizeHint().height())

    def minimumSizeHint(self) -> QSize:
        return QSize(self._min_w, self._grid.minimumSize().height())


def _sel_label(wrap=True, color=Colors.TEXT_PRIMARY, size=13, bold=False, mono=False):
    """可選取的文字：要換行的用 AutoText（長網址也會斷行、不撐寬面板）；不換行的（密碼）用 QLabel。"""
    if wrap:
        return AutoText(color, size, bold, mono)
    lab = QLabel()
    lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    fam = f"font-family:{Fonts.MONO};" if mono else ""
    lab.setStyleSheet(f"color:{color}; font-size:{size}px; {'font-weight:bold;' if bold else ''} {fam}"
                      "background:transparent;")
    lab.setMinimumWidth(0)
    return lab


def _caption(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setStyleSheet(f"color:{Colors.TEXT_MUTED}; font-size:12px; background:transparent;")
    return lab


class PreviewPanel(QWidget):
    openClicked = pyqtSignal()
    copyClicked = pyqtSignal()
    editClicked = pyqtSignal()
    deleteClicked = pyqtSignal()
    refreshClicked = pyqtSignal()
    copyUserClicked = pyqtSignal()
    copyPwClicked = pyqtSignal()
    copySelectedClicked = pyqtSignal()
    deleteSelectedClicked = pyqtSignal()
    thumbAction = pyqtSignal(str)       # "paste" | "file" | "clear"

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack)

        # 0 空白
        self.empty = QLabel("點選左邊的網址\n就會在這裡預覽")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setStyleSheet(f"color:{Colors.TEXT_MUTED}; font-size:15px; background:transparent;")
        self.stack.addWidget(self.empty)

        # 1 多選
        multi = QWidget()
        ml = QVBoxLayout(multi)
        ml.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.multi_lab = QLabel("")
        self.multi_lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.multi_lab.setStyleSheet(f"color:{Colors.ACCENT}; font-size:20px; font-weight:bold; background:transparent;")
        ml.addWidget(self.multi_lab)
        self.multi_btn = make_btn("複製選取的網址", "primary")
        self.multi_btn.clicked.connect(self.copySelectedClicked)
        self.multi_del = make_btn("刪除選取的網址", "danger")
        self.multi_del.clicked.connect(self.deleteSelectedClicked)
        ml.addWidget(self.multi_btn)
        ml.addWidget(self.multi_del)
        hint = QLabel("Ctrl+點擊 加選／取消　Shift+點擊 連選\nCtrl+C 也可以複製（雙擊 = 開啟網站）")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setStyleSheet(f"color:{Colors.TEXT_MUTED}; font-size:12px; background:transparent;")
        ml.addWidget(hint)
        self.stack.addWidget(multi)

        # 2 單筆詳細
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)   # 內容一律縮到面板寬度，不會左右溢出
        body = QWidget()
        scroll.setWidget(body)
        self.scroll, self.body = scroll, body
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 6, 0)
        v.setSpacing(6)
        self.thumb = ThumbLabel()
        v.addWidget(self.thumb)
        self.title = _sel_label(size=16, bold=True)
        v.addWidget(self.title)
        self.site = _sel_label(color=Colors.ACCENT_DIM, size=12)
        v.addWidget(self.site)
        self.desc = _sel_label(color=Colors.TEXT_SECONDARY, size=13)
        v.addWidget(self.desc)
        self.status = AutoText(Colors.TEXT_MUTED, 12)
        v.addWidget(self.status)

        v.addSpacing(4)
        v.addWidget(_caption("網址"))
        self.url = _sel_label(color=Colors.ACCENT, size=13, mono=False)
        v.addWidget(self.url)
        self.memo_cap = _caption("備註")
        v.addWidget(self.memo_cap)
        self.memo = _sel_label(size=13)
        v.addWidget(self.memo)

        self.acct_box = QWidget()
        al = QVBoxLayout(self.acct_box)
        al.setContentsMargins(0, 0, 0, 0)
        al.setSpacing(4)
        al.addWidget(_caption("帳號"))
        ur = QHBoxLayout()
        self.user = _sel_label(color=Colors.AMBER, size=14)
        self.user_copy = make_btn("複製", "ghost")
        self.user_copy.clicked.connect(self.copyUserClicked)
        ur.addWidget(self.user, 1)
        ur.addWidget(self.user_copy)
        al.addLayout(ur)
        al.addWidget(_caption("密碼"))
        pr = QHBoxLayout()
        self.pw = _sel_label(wrap=False, color=Colors.AMBER, size=14, mono=True)
        self.pw_show = make_btn("顯示", "ghost")
        self.pw_show.setCheckable(True)
        self.pw_show.toggled.connect(self._toggle_pw)
        self.pw_copy = make_btn("複製", "ghost", "複製後 30 秒自動清除剪貼簿")
        self.pw_copy.clicked.connect(self.copyPwClicked)
        pr.addWidget(self.pw, 1)
        pr.addWidget(self.pw_show)
        pr.addWidget(self.pw_copy)
        al.addLayout(pr)
        v.addWidget(self.acct_box)

        v.addSpacing(6)
        b_open = make_btn("開啟網站", "primary")
        b_open.clicked.connect(self.openClicked)
        b_copy = make_btn("複製網址")
        b_copy.clicked.connect(self.copyClicked)
        self.b_refresh = make_btn("重新抓取", "ghost", "重新抓取網站標題與縮圖")
        self.b_refresh.clicked.connect(self.refreshClicked)
        b_edit = make_btn("編輯")
        b_edit.clicked.connect(self.editClicked)
        self.b_thumb = make_btn("自訂縮圖 ▾", "ghost", "自己貼上截圖或選一張圖片當縮圖（優先於網站抓到的）")
        self.b_thumb.clicked.connect(self._thumb_menu)
        b_del = make_btn("刪除", "danger")
        b_del.clicked.connect(self.deleteClicked)
        # 六顆按鈕依面板寬度自動排成 1~6 欄，永遠不會被切掉
        self.buttons = ResponsiveButtons([b_open, b_copy, self.b_refresh, b_edit, self.b_thumb, b_del])
        v.addStretch()
        page = QWidget()
        pl = QVBoxLayout(page)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(8)
        pl.addWidget(scroll, 1)
        pl.addWidget(self.buttons)                 # 操作按鈕固定在面板底部（不跟著捲動），內容再長也一定看得到
        self.stack.addWidget(page)
        self._pw_plain = ""
        self._has_thumb = False

    def _thumb_menu(self):
        from PyQt6.QtWidgets import QMenu
        m = QMenu(self)
        m.addAction("從剪貼簿貼上截圖（先按 Win+Shift+S）", lambda: self.thumbAction.emit("paste"))
        m.addAction("選擇圖片檔…", lambda: self.thumbAction.emit("file"))
        if self._has_thumb:
            m.addSeparator()
            m.addAction("移除自訂縮圖", lambda: self.thumbAction.emit("clear"))
        m.exec(self.b_thumb.mapToGlobal(self.b_thumb.rect().bottomLeft()))

    def _toggle_pw(self, on: bool):
        self.pw.setText(self._pw_plain if on else "••••••••")
        self.pw_show.setText("隱藏" if on else "顯示")

    def show_empty(self, text: str = "點選左邊的網址\n就會在這裡預覽"):
        self.empty.setText(text)
        self.stack.setCurrentIndex(0)

    def show_multi(self, n: int):
        self.multi_lab.setText(f"已選取 {n} 個網址")
        self.multi_btn.setText(f"複製選取的 {n} 個網址")
        self.multi_del.setText(f"刪除選取的 {n} 個網址")
        self.stack.setCurrentIndex(1)

    def show_entry(self, entry: dict, pm: QPixmap | None, loading: bool):
        meta = entry.get("meta") or {}
        host = urltools.host_of(entry.get("url", ""))
        letter = urltools.split_domain(host)[0][:1] if host else "?"
        self._has_thumb = bool(entry.get("thumb"))
        self.b_thumb.setText("更換縮圖 ▾" if self._has_thumb else "自訂縮圖 ▾")
        self.thumb.set_content(pm, letter, "抓取中…" if loading else "沒有縮圖（可自己貼上截圖）")
        title = meta.get("title") or ""
        self.title.setText(title or host or entry.get("url", ""))
        self.title.setVisible(True)
        site_bits = [x for x in (meta.get("site"), host) if x]
        self.site.setText(" · ".join(dict.fromkeys(site_bits)))
        self.desc.setText(meta.get("description") or "")
        self.desc.setVisible(bool(meta.get("description")))
        if loading:
            self.status.setText("正在抓取網站資訊…")
        elif meta.get("error"):
            self.status.setText("⚠ " + meta["error"])
        elif meta:
            st = meta.get("status")
            self.status.setText(f"HTTP {st}" if st else "")
        else:
            self.status.setText("")
        self.url.setText(entry.get("url", ""))
        memo = (entry.get("memo") or "").strip()
        self.memo.setText(memo)
        self.memo.setVisible(bool(memo))
        self.memo_cap.setVisible(bool(memo))
        has_acct = bool(entry.get("user") or entry.get("pw"))
        self.acct_box.setVisible(has_acct)
        if has_acct:
            self.user.setText(entry.get("user") or "（未填）")
            self.user_copy.setEnabled(bool(entry.get("user")))
            self._pw_plain = entry.get("pw") or ""
            self.pw_copy.setEnabled(bool(self._pw_plain))
            self.pw_show.setEnabled(bool(self._pw_plain))
            self.pw_show.setChecked(False)
            self.pw.setText("••••••••" if self._pw_plain else "（未填）")
        self.b_refresh.setEnabled(not loading)
        self.stack.setCurrentIndex(2)

    def update_thumb(self, entry: dict, pm: QPixmap | None, loading: bool):
        """抓取完成後更新同一筆的顯示（不重設密碼顯示狀態）。"""
        show = self.pw_show.isChecked()
        self.show_entry(entry, pm, loading)
        if show and self._pw_plain:
            self.pw_show.setChecked(True)
