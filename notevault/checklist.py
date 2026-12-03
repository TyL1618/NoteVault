"""清單頁：把筆記本當成購物清單 / 待辦清單用（新增項目、勾選完成、改字、刪除、清掉已完成）。

資料放在筆記本內容的 data["entries"] 裡，用 kind == "item" 跟網址區分：
    {"id", "kind": "item", "text", "done", "added", "url": ""}
這樣雲端同步的逐筆合併 / 刪除墓碑都不用另外處理（見 cloudmerge.py），舊版程式讀到也只是多出幾筆空白網址、不會弄丟資料。
`url: ""` 是給舊版看的：舊版會把它當成一筆空網址顯示，而不是因為缺欄位而出錯。
"""
from __future__ import annotations

import time
import uuid

from PyQt6.QtCore import QSize, QTimer, Qt, pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                             QMenu, QVBoxLayout, QWidget)

from notevault.dialogs import confirm
from notevault.theme import Colors
from notevault.widgets import make_btn

ITEM_KIND = "item"
MAX_TEXT = 500
ROW_H = 40


# ───────── 資料（不依賴 Qt，測試直接用）─────────
def is_item(e: dict) -> bool:
    return e.get("kind") == ITEM_KIND


def new_item(text: str) -> dict:
    return {"id": uuid.uuid4().hex[:10], "kind": ITEM_KIND, "text": text.strip()[:MAX_TEXT], "done": False,
            "added": time.time(), "url": ""}


def ordered(items: list[dict]) -> list[dict]:
    """沒完成的在上面（先加的在前），完成的沉到下面。"""
    return sorted(items, key=lambda e: (bool(e.get("done")), e.get("added") or 0, e.get("id", "")))


def counts(items: list[dict]) -> tuple[int, int]:
    """(已完成, 全部)"""
    return sum(1 for e in items if e.get("done")), len(items)


# ───────── 介面 ─────────
class _Label(QLabel):
    doubleClicked = pyqtSignal()

    def mouseDoubleClickEvent(self, e):
        self.doubleClicked.emit()


class ItemRow(QWidget):
    toggled = pyqtSignal(str, bool)
    editRequested = pyqtSignal(str)
    deleteRequested = pyqtSignal(str)

    def __init__(self, item: dict, parent=None):
        super().__init__(parent)
        self.item_id = item["id"]
        done = bool(item.get("done"))
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 0, 6, 0)
        lay.setSpacing(10)
        self.check = QCheckBox()
        self.check.setChecked(done)
        self.check.setCursor(Qt.CursorShape.PointingHandCursor)
        self.check.toggled.connect(lambda on: self.toggled.emit(self.item_id, on))
        lay.addWidget(self.check)
        text = item.get("text", "")
        self.label = _Label()
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setText(text)
        self.label.setToolTip(text + "\n（雙擊可修改）")
        font = self.label.font()
        font.setPointSizeF(font.pointSizeF() + 1)
        font.setStrikeOut(done)                         # 完成 = 刪除線 + 變淡
        self.label.setFont(font)
        self.label.setStyleSheet(f"color:{Colors.TEXT_MUTED if done else Colors.TEXT_PRIMARY}; background:transparent;")
        self.label.doubleClicked.connect(lambda: self.editRequested.emit(self.item_id))
        lay.addWidget(self.label, 1)
        self.del_btn = make_btn("×", "ghost", "刪除這個項目")
        self.del_btn.setFixedSize(30, 30)
        self.del_btn.setStyleSheet("padding: 0; font-size: 18px;")
        self.del_btn.clicked.connect(lambda: self.deleteRequested.emit(self.item_id))
        lay.addWidget(self.del_btn)


class ChecklistPage(QWidget):
    changed = pyqtSignal()          # 資料有改（外面收到就排程存檔）

    def __init__(self, parent=None):
        super().__init__(parent)
        self.data: dict | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.input = QLineEdit()
        self.input.setPlaceholderText("新增項目，按 Enter（例如：牛奶、倒垃圾）")
        self.input.setMaxLength(MAX_TEXT)
        self.input.returnPressed.connect(self._add_from_input)
        top.addWidget(self.input, 1)
        self.add_btn = make_btn("＋ 新增", "primary")
        self.add_btn.clicked.connect(self._add_from_input)
        top.addWidget(self.add_btn)
        lay.addLayout(top)

        self.list = QListWidget()
        self.list.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._context_menu)
        lay.addWidget(self.list, 1)

        self.empty_lab = QLabel("這本筆記本的清單還是空的\n在上面輸入項目、按 Enter 就會加進來；\n勾選表示完成，可以拿來當購物清單或待辦清單。")
        self.empty_lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_lab.setStyleSheet(f"color:{Colors.TEXT_MUTED}; font-size:14px; background:transparent;")
        lay.addWidget(self.empty_lab, 1)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.count_lab = QLabel("")
        self.count_lab.setStyleSheet(f"color:{Colors.TEXT_MUTED}; font-size:12px; background:transparent;")
        foot.addWidget(self.count_lab, 1)
        self.uncheck_btn = make_btn("全部取消勾選", "ghost", "把所有項目改回未完成（重複使用的購物清單很方便）")
        self.uncheck_btn.clicked.connect(self.uncheck_all)
        foot.addWidget(self.uncheck_btn)
        self.clear_btn = make_btn("清除已完成", "ghost", "刪掉所有已勾選的項目")
        self.clear_btn.clicked.connect(self._ask_clear_done)
        foot.addWidget(self.clear_btn)
        lay.addLayout(foot)

    # ── 資料 ──
    def set_data(self, data: dict | None):
        self.data = data
        self.input.clear()
        self.refresh()

    def items(self) -> list[dict]:
        if self.data is None:
            return []
        return [e for e in self.data.get("entries", []) if is_item(e)]

    def _find(self, item_id: str) -> dict | None:
        return next((e for e in self.items() if e["id"] == item_id), None)

    def add_text(self, text: str) -> dict | None:
        text = text.strip()
        if not text or self.data is None:
            return None
        it = new_item(text)
        self.data["entries"].append(it)
        self._changed()
        return it

    def set_done(self, item_id: str, done: bool):
        e = self._find(item_id)
        if e is not None and bool(e.get("done")) != done:
            e["done"] = done
            self._changed()

    def set_text(self, item_id: str, text: str):
        e, text = self._find(item_id), text.strip()[:MAX_TEXT]
        if e is not None and text and text != e.get("text"):
            e["text"] = text
            self._changed()

    def delete(self, item_id: str):
        if self.data is not None and self._find(item_id) is not None:
            self.data["entries"] = [e for e in self.data["entries"] if e["id"] != item_id]
            self._changed()

    def clear_done(self) -> int:
        done = {e["id"] for e in self.items() if e.get("done")}
        if done and self.data is not None:
            self.data["entries"] = [e for e in self.data["entries"] if e["id"] not in done]
            self._changed()
        return len(done)

    def uncheck_all(self):
        n = 0
        for e in self.items():
            if e.get("done"):
                e["done"] = False
                n += 1
        if n:
            self._changed()

    def _changed(self):
        self.refresh()
        self.changed.emit()

    # ── 畫面 ──
    def refresh(self):
        items = ordered(self.items())
        self.list.clear()
        for it in items:
            row = ItemRow(it)
            row.toggled.connect(lambda i, on: QTimer.singleShot(0, lambda: self.set_done(i, on)))
            row.editRequested.connect(lambda i: QTimer.singleShot(0, lambda: self._edit(i)))
            row.deleteRequested.connect(lambda i: QTimer.singleShot(0, lambda: self.delete(i)))
            li = QListWidgetItem(self.list)
            li.setSizeHint(QSize(0, ROW_H))
            li.setData(Qt.ItemDataRole.UserRole, it["id"])
            self.list.setItemWidget(li, row)
        done, total = counts(items)
        self.list.setVisible(bool(items))
        self.empty_lab.setVisible(not items and self.data is not None)
        self.count_lab.setText(f"已完成 {done} / {total}" + ("　🎉 全部完成" if total and done == total else "") if total else "")
        self.uncheck_btn.setEnabled(done > 0)
        self.clear_btn.setEnabled(done > 0)

    def summary(self) -> str:
        """分頁按鈕上的短字：還剩幾項沒完成。"""
        done, total = counts(self.items())
        return f"清單 {total - done}" if total - done else "清單"

    def _add_from_input(self):
        text = self.input.text()
        if self.add_text(text) is not None:
            self.input.clear()
        self.input.setFocus()

    def _edit(self, item_id: str):
        e = self._find(item_id)
        if e is None:
            return
        text, ok = QInputDialog.getText(self, "修改項目", "項目內容：", text=e.get("text", ""))
        if ok:
            self.set_text(item_id, text)

    def _ask_clear_done(self):
        done = sum(1 for e in self.items() if e.get("done"))
        if done and confirm(self, "清除已完成", f"確定要刪除已完成的 {done} 個項目嗎？", "刪除", danger=True):
            self.clear_done()

    def _context_menu(self, pos):
        li = self.list.itemAt(pos)
        if li is None:
            return
        item_id = li.data(Qt.ItemDataRole.UserRole)
        e = self._find(item_id)
        if e is None:
            return
        m = QMenu(self)
        m.addAction("標示為未完成" if e.get("done") else "標示為完成", lambda: self.set_done(item_id, not e.get("done")))
        m.addAction("修改…", lambda: self._edit(item_id))
        m.addAction("刪除", lambda: self.delete(item_id))
        m.exec(self.list.viewport().mapToGlobal(pos))
