"""網址清單（自繪列）與右側預覽面板。"""
from __future__ import annotations

import base64

from PyQt6.QtCore import QObject, QRect, QRectF, QRunnable, QSize, Qt, pyqtSignal
from PyQt6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QImage, QLinearGradient, QPainter, QPainterPath,
                         QPen, QPixmap)
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QScrollArea,
                             QStackedWidget, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget)

import preview
import urltools
from theme import Colors, Fonts

ENTRY_ROLE = Qt.ItemDataRole.UserRole


def make_btn(text: str, cls: str = "", tip: str = "") -> QPushButton:
    b = QPushButton(text)
    if cls:
        b.setProperty("cls", cls)
    if tip:
        b.setToolTip(tip)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def icon_pixmap(entry: dict) -> QPixmap | None:
    """從 entry['meta']['icon']（base64 PNG）還原小圖示；沒有就回 None。"""
    b64 = (entry.get("meta") or {}).get("icon")
    if not b64:
        return None
    pm = QPixmap()
    if pm.loadFromData(base64.b64decode(b64)):
        return pm
    return None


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

    def sizeHint(self, option, index):
        e = index.data(ENTRY_ROLE) or {}
        h = self.BASE_H + (self.ACCT_H if (e.get("user") or e.get("pw")) else 0)
        return QSize(option.rect.width(), h)

    def paint(self, p: QPainter, option, index):
        e = index.data(ENTRY_ROLE) or {}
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
        if pm is not None:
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


class EntryList(QListWidget):
    """Ctrl+點擊多選、Shift+點擊連選。沒有編輯觸發（雙擊 = 複製網址）。"""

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

    def set_entries(self, entries: list[dict], keep_ids: set[str] | None = None, current_id: str | None = None):
        self.blockSignals(True)
        self.clear()
        cur_item = None
        for e in entries:
            it = QListWidgetItem()
            it.setData(ENTRY_ROLE, e)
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
        return [i.data(ENTRY_ROLE) for i in items]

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


class ThumbLabel(QWidget):
    """縮圖區：有圖就等比縮放置中，沒有就畫網域字母圓章。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(180)
        self._pm: QPixmap | None = None
        self._letter = "?"
        self._note = ""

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
            scaled = self._pm.scaled(int(r.width()), int(r.height()), Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation)
            p.drawPixmap(int(r.left() + (r.width() - scaled.width()) / 2),
                         int(r.top() + (r.height() - scaled.height()) / 2), scaled)
            p.restore()
        else:
            c = r.center()
            p.setPen(QPen(QColor(Colors.ACCENT_DARK), 2))
            p.setBrush(QColor("#0c2236"))
            p.drawEllipse(c, 36, 36)
            f = QFont(Fonts.UI, 26)
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor(Colors.ACCENT))
            p.drawText(QRectF(c.x() - 36, c.y() - 36, 72, 72), Qt.AlignmentFlag.AlignCenter, self._letter)
            if self._note:
                p.setFont(QFont(Fonts.UI, 9))
                p.setPen(QColor(Colors.TEXT_MUTED))
                p.drawText(QRectF(r.left(), r.bottom() - 28, r.width(), 22), Qt.AlignmentFlag.AlignCenter, self._note)
        p.setPen(QPen(QColor(Colors.BORDER), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.end()


def _sel_label(wrap=True, color=Colors.TEXT_PRIMARY, size=13, bold=False, mono=False) -> QLabel:
    lab = QLabel()
    lab.setWordWrap(wrap)
    lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    fam = f"font-family:{Fonts.MONO};" if mono else ""
    lab.setStyleSheet(f"color:{color}; font-size:{size}px; {'font-weight:bold;' if bold else ''} {fam}"
                      "background:transparent;")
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
        hint = QLabel("Ctrl+點擊 加選／取消　Shift+點擊 連選\nCtrl+C 或雙擊 也可以複製")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setStyleSheet(f"color:{Colors.TEXT_MUTED}; font-size:12px; background:transparent;")
        ml.addWidget(hint)
        self.stack.addWidget(multi)

        # 2 單筆詳細
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        scroll.setWidget(body)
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
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setStyleSheet(f"color:{Colors.TEXT_MUTED}; font-size:12px; background:transparent;")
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
        r1 = QHBoxLayout()
        b_open = make_btn("開啟網站", "primary")
        b_open.clicked.connect(self.openClicked)
        b_copy = make_btn("複製網址")
        b_copy.clicked.connect(self.copyClicked)
        self.b_refresh = make_btn("重新抓取", "ghost", "重新抓取網站標題與縮圖")
        self.b_refresh.clicked.connect(self.refreshClicked)
        r1.addWidget(b_open)
        r1.addWidget(b_copy)
        r1.addWidget(self.b_refresh)
        v.addLayout(r1)
        r2 = QHBoxLayout()
        b_edit = make_btn("編輯")
        b_edit.clicked.connect(self.editClicked)
        b_del = make_btn("刪除", "danger")
        b_del.clicked.connect(self.deleteClicked)
        r2.addWidget(b_edit)
        r2.addWidget(b_del)
        v.addLayout(r2)
        v.addStretch()
        self.stack.addWidget(scroll)
        self._pw_plain = ""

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
        self.thumb.set_content(pm, letter, "抓取中…" if loading else "沒有縮圖")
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
