"""清單頁：把筆記本當成購物清單 / 待辦清單 / 片單用（新增項目、勾選完成、改字、刪除、清掉已完成、批次貼上、分組、評分）。

資料規則與批次貼上的解析在 itemtools.py（純函式，JS 版 docs/nvitems.js 行為一致）；
項目放在筆記本內容的 data["entries"] 裡，用 kind == "item" 跟網址區分，這樣雲端同步的逐筆合併 / 刪除墓碑不用另外處理
（見 cloudmerge.py），舊版程式讀到也只是多出幾筆空白網址、不會弄丟資料。
"""
from __future__ import annotations

from PyQt6.QtCore import QSize, QTimer, Qt, pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
                             QListWidgetItem, QMenu, QVBoxLayout, QWidget)

from notevault.dialogs import ChecklistImportDialog, confirm
from notevault.itemtools import (ITEM_KIND, MAX_GROUP, MAX_TEXT, SORT_MODES, build_import, counts, fill_pitch,  # noqa: F401
                                 group_of, grouped, is_item, new_item, ordered, parse_pitch, parse_rating,
                                 pitch_level, rating_text)
from notevault.theme import Colors
from notevault.widgets import make_btn

ROW_H = 40
HEAD_H = 34
SORT_LABELS = {"added": "加入順序", "len": "字數", "pitch": "最高音", "name": "名稱"}
DEFAULT_TOP_NOTE = "#A4"                 # 「我的最高音」預設值（可在清單頁底部改，只存在這台電腦）
LEVEL_COLORS = {"ok": Colors.SUCCESS, "edge": Colors.AMBER, "high": Colors.DANGER}


# ───────── 介面 ─────────
class _Label(QLabel):
    doubleClicked = pyqtSignal()

    def mouseDoubleClickEvent(self, e):
        self.doubleClicked.emit()


class ItemRow(QWidget):
    toggled = pyqtSignal(str, bool)
    editRequested = pyqtSignal(str)
    deleteRequested = pyqtSignal(str)

    def __init__(self, item: dict, parent=None, top_note: str = ""):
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
        # 注意：下面兩個標籤一定要帶 parent。沒有 parent 就 setVisible(True) 會變成獨立的小視窗閃一下（TitleBarStyler 還會幫它上色）
        pitch = item.get("pitch") or ""
        self.pitch_lab = QLabel(f"♪ {pitch}" if pitch else "", self)
        level = pitch_level(pitch, top_note)
        self.pitch_lab.setToolTip("最高音" + {"ok": "（唱得到）", "edge": "（比你的最高音高一點，勉強）", "high": "（比你的最高音高很多）"}.get(level, "")
                                  + "（右鍵 → 最高音… 可修改）")
        self.pitch_lab.setStyleSheet(f"color:{LEVEL_COLORS.get(level, Colors.TEXT_SECONDARY) if not done else Colors.TEXT_MUTED}; "
                                     "background:transparent; font-weight:bold;")
        lay.addWidget(self.pitch_lab)
        self.pitch_lab.setVisible(bool(pitch))
        self.rating_lab = QLabel(f"★ {rating_text(item.get('rating'))}" if rating_text(item.get("rating")) else "", self)
        self.rating_lab.setToolTip("評分（右鍵 → 評分… 可修改）")
        self.rating_lab.setStyleSheet(f"color:{Colors.AMBER if not done else Colors.TEXT_MUTED}; background:transparent;")
        lay.addWidget(self.rating_lab)
        self.rating_lab.setVisible(bool(self.rating_lab.text()))
        self.del_btn = make_btn("×", "ghost", "刪除這個項目")
        self.del_btn.setFixedSize(30, 30)
        self.del_btn.setStyleSheet("padding: 0; font-size: 18px;")
        self.del_btn.clicked.connect(lambda: self.deleteRequested.emit(self.item_id))
        lay.addWidget(self.del_btn)


class GroupHeader(QWidget):
    """分組標題列：點一下摺疊 / 展開。"""
    clicked = pyqtSignal(str)

    def __init__(self, name: str, done: int, total: int, collapsed: bool, parent=None):
        super().__init__(parent)
        self.name = name
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 0)
        self.label = QLabel(f"{'▸' if collapsed else '▾'}  {name or '未分組'}")
        self.label.setStyleSheet(f"color:{Colors.ACCENT}; font-weight:bold; background:transparent;")
        lay.addWidget(self.label, 1)
        self.count = QLabel(f"{done} / {total}")
        self.count.setStyleSheet(f"color:{Colors.TEXT_MUTED}; font-size:12px; background:transparent;")
        lay.addWidget(self.count)
        self.setToolTip("點一下摺疊 / 展開這一組")

    def mousePressEvent(self, e):
        self.clicked.emit(self.name)


class ChecklistPage(QWidget):
    changed = pyqtSignal()          # 資料有改（外面收到就排程存檔）
    message = pyqtSignal(str)       # 要顯示給使用者的短訊息（批次貼上的結果），外面接 toast

    def __init__(self, parent=None):
        super().__init__(parent)
        self.data: dict | None = None
        self.nb_id: str | None = None                   # 目前的筆記本（排序偏好依筆記本分開記）；由 NotebookView.load 設定
        self.pref_get = lambda key, default=None: default       # 本機偏好（排序、我的最高音）；由 MainWindow 接上 config.json
        self.pref_set = lambda key, value: None
        self._collapsed: set[str] = set()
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
        self.bulk_btn = make_btn("批次貼上", "ghost", "把手機筆記 / 舊記事本整篇貼進來，一次加入很多項目（支援分組、✓ 已完成、評分）")
        self.bulk_btn.clicked.connect(self._bulk_add)
        top.addWidget(self.bulk_btn)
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
        self.sort_box = QComboBox()
        for m in SORT_MODES:
            self.sort_box.addItem("排序：" + SORT_LABELS[m], m)
        self.sort_box.setToolTip("清單的排列方式（只影響這台電腦的顯示；完成的項目永遠在最後）")
        self.sort_box.currentIndexChanged.connect(self._sort_changed)
        foot.addWidget(self.sort_box)
        self.top_btn = make_btn("♪ 我的最高音", "ghost", "設定你唱得到的最高音；歌曲的最高音會依此標示綠（唱得到）/ 黃（勉強）/ 紅（太高）")
        self.top_btn.clicked.connect(self._ask_top_note)
        foot.addWidget(self.top_btn)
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
        self._collapsed.clear()
        self.input.clear()
        self.sort_box.blockSignals(True)
        self.sort_box.setCurrentIndex(max(0, self.sort_box.findData(self.sort_mode())))
        self.sort_box.blockSignals(False)
        self.refresh()

    # ── 本機偏好 ──
    def sort_mode(self) -> str:
        m = (self.pref_get("item_sort", {}) or {}).get(self.nb_id or "", "added")
        return m if m in SORT_MODES else "added"

    def top_note(self) -> str:
        return self.pref_get("top_note", DEFAULT_TOP_NOTE) or ""

    def _sort_changed(self):
        if self.nb_id is None:
            return
        prefs = dict(self.pref_get("item_sort", {}) or {})
        prefs[self.nb_id] = self.sort_box.currentData()
        self.pref_set("item_sort", prefs)
        self.refresh()

    def _ask_top_note(self):
        while True:
            text, ok = QInputDialog.getText(self, "我的最高音", "你唱得到的最高音（例如 #A4、C5；留空 = 不標示）：", text=self.top_note())
            if not ok:
                return
            try:
                self.pref_set("top_note", parse_pitch(text) or "")
                self.refresh()
                return
            except ValueError as e:
                self.message.emit(str(e))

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

    def import_parsed(self, parsed: list[dict]) -> tuple[int, int, int]:
        """加入批次貼上解析出來的項目（已存在的略過；歌曲模式會把最高音補到歌名相同的項目）。
        回傳 (加入幾筆, 略過幾筆重複, 補了幾個最高音)。"""
        if self.data is None:
            return 0, 0, 0
        existing = self.items()
        new, dup = build_import(parsed, existing)
        filled = fill_pitch(parsed, existing, new)
        if new:
            self.data["entries"].extend(new)
        if new or filled:
            self._changed()
        return len(new), dup, filled

    def set_pitch(self, item_id: str, pitch: str | None):
        e = self._find(item_id)
        if e is None or (e.get("pitch") or None) == pitch:
            return
        if pitch is None:
            e.pop("pitch", None)
        else:
            e["pitch"] = pitch
        self._changed()

    def set_rating(self, item_id: str, rating: float | None):
        e = self._find(item_id)
        if e is None or e.get("rating") == rating:
            return
        if rating is None:
            e.pop("rating", None)
        else:
            e["rating"] = rating
        self._changed()

    def set_group(self, item_id: str, group: str):
        e, group = self._find(item_id), group.strip()[:MAX_GROUP]
        if e is None or group_of(e) == group:
            return
        if group:
            e["group"] = group
        else:
            e.pop("group", None)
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
        items = self.items()
        groups = grouped(items, self.sort_mode())
        top = self.top_note()
        headers = any(g for g, _ in groups)             # 有任何分組才顯示標題列；純單一清單的畫面跟以前完全一樣
        self.list.clear()
        for g, its in groups:
            if headers:
                done_g, total_g = counts(its)
                hdr = GroupHeader(g, done_g, total_g, g in self._collapsed)
                hdr.clicked.connect(lambda name: QTimer.singleShot(0, lambda: self._toggle_group(name)))
                li = QListWidgetItem(self.list)
                li.setSizeHint(QSize(0, HEAD_H))
                li.setFlags(Qt.ItemFlag.NoItemFlags)
                self.list.setItemWidget(li, hdr)
                if g in self._collapsed:
                    continue
            for it in its:
                row = ItemRow(it, self.list.viewport(), top)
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
        self.sort_box.setVisible(total > 1)
        self.top_btn.setVisible(any(e.get("pitch") for e in items))
        self.top_btn.setText(f"♪ 我的最高音 {top}" if top else "♪ 我的最高音")

    def _toggle_group(self, name: str):
        self._collapsed.symmetric_difference_update({name})
        self.refresh()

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

    def _ask_rating(self, item_id: str):
        e = self._find(item_id)
        if e is None:
            return
        while True:
            text, ok = QInputDialog.getText(self, "評分", "評分（0～10，留空 = 清除）：", text=rating_text(e.get("rating")))
            if not ok:
                return
            try:
                self.set_rating(item_id, parse_rating(text))
                return
            except ValueError:
                self.message.emit("評分要是 0 到 10 的數字，例如 8.5")

    def _ask_pitch(self, item_id: str):
        e = self._find(item_id)
        if e is None:
            return
        while True:
            text, ok = QInputDialog.getText(self, "最高音", "這首歌的最高音（例如 A4、#A4；留空 = 清除）：", text=e.get("pitch") or "")
            if not ok:
                return
            try:
                self.set_pitch(item_id, parse_pitch(text))
                return
            except ValueError as err:
                self.message.emit(str(err))

    def _ask_group(self, item_id: str):
        e = self._find(item_id)
        if e is None:
            return
        names = [g for g, _ in grouped(self.items()) if g]
        cur = group_of(e)
        text, ok = QInputDialog.getItem(self, "移到分組", "分組名稱（可直接輸入新的；留空 = 未分組）：", names,
                                        names.index(cur) if cur in names else 0, True)
        if ok:
            self.set_group(item_id, text)

    def _bulk_add(self):
        if self.data is None:
            return
        dlg = ChecklistImportDialog(self.items(), self)
        if dlg.exec() != dlg.DialogCode.Accepted:
            return
        added, dup, filled = self.import_parsed(dlg.parsed())
        self.message.emit(f"已加入 {added} 個項目" + (f"（略過 {dup} 個重複）" if dup else "")
                          + (f"，補上 {filled} 個最高音" if filled else ""))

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
        m.addAction("評分…", lambda: self._ask_rating(item_id))
        m.addAction("最高音…", lambda: self._ask_pitch(item_id))
        m.addAction("移到分組…", lambda: self._ask_group(item_id))
        m.addAction("刪除", lambda: self.delete(item_id))
        m.exec(self.list.viewport().mapToGlobal(pos))
