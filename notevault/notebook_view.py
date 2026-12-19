"""筆記本內容頁：網址清單（依主網域排序）+ 預覽、購物 / 待辦清單，以及純文字筆記。"""
from __future__ import annotations

import time
import uuid

from PyQt6.QtCore import QThreadPool, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QGuiApplication, QKeySequence, QPixmap, QShortcut
from PyQt6.QtWidgets import (QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox, QPlainTextEdit,
                             QSplitter, QStackedWidget, QVBoxLayout, QWidget)

from notevault import browser, urltools
from notevault.checklist import ChecklistPage, is_item
from notevault.dialogs import BulkDialog, EntryDialog, confirm
from notevault.schedule import is_event
from notevault.fx import Panel
from notevault.theme import Colors
from notevault.vault import Vault, VaultError
from notevault.widgets import (IMAGE_FILTER, EntryList, PreviewPanel, PreviewTask, clipboard_image, load_image_file,
                     make_btn, make_icon_b64, make_thumb_b64, new_preview_signals, thumb_pixmap)

SAVE_DELAY_MS = 700
CLIPBOARD_CLEAR_SECONDS = 30


class NotebookView(Panel):
    lockRequested = pyqtSignal()
    toast = pyqtSignal(str)

    def __init__(self, vault: Vault, parent=None):
        super().__init__("", parent, margins=(18, 14, 18, 14))
        self.vault = vault
        self.browser_pref = lambda: ""             # 回傳設定裡指定的瀏覽器 exe 檔名（"" = 跟隨系統預設）；由 MainWindow 接上
        self.nb_id: str | None = None
        self.data: dict = Vault.empty_content()
        self._dirty = False
        self._images: dict[str, QPixmap] = {}      # 本次執行期間的縮圖快取（不寫入檔案）
        self._fetched: set[str] = set()            # 本次執行已抓過預覽的 entry id
        self._loading: set[str] = set()
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(4)
        self._signals = new_preview_signals(self)
        self._signals.done.connect(self._on_preview_done)
        self._clip_token = 0

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(SAVE_DELAY_MS)
        self._save_timer.timeout.connect(self.flush)
        self._fetch_timer = QTimer(self)
        self._fetch_timer.setSingleShot(True)
        self._fetch_timer.setInterval(250)
        self._fetch_timer.timeout.connect(self._fetch_current_if_needed)

        # ── 標題列 ──
        head = QHBoxLayout()
        head.setSpacing(10)
        self.name_lab = QLabel("")
        self.name_lab.setStyleSheet("font-size:20px; font-weight:bold; background:transparent;")
        head.addWidget(self.name_lab)
        head.addStretch()
        self.saved_lab = QLabel("")
        self.saved_lab.setStyleSheet(f"color:{Colors.TEXT_MUTED}; font-size:12px; background:transparent;")
        head.addWidget(self.saved_lab)
        lock = make_btn("🔒 鎖定", "ghost", "關閉這本筆記本並清除記憶體中的金鑰")
        lock.clicked.connect(self.lockRequested)
        head.addWidget(lock)
        self.body.addLayout(head)

        # ── 分頁 chip + 工具列 ──
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.tab_urls = make_btn("網址", "chip")
        self.tab_list = make_btn("清單", "chip", "購物清單 / 待辦清單：新增項目、勾選完成")
        self.tab_notes = make_btn("筆記", "chip")
        for b in (self.tab_urls, self.tab_list, self.tab_notes):
            b.setCheckable(True)
            b.setAutoExclusive(True)
        self.tab_urls.setChecked(True)
        self.tab_urls.clicked.connect(lambda: self._set_tab(0))
        self.tab_notes.clicked.connect(lambda: self._set_tab(1))
        self.tab_list.clicked.connect(lambda: self._set_tab(2))
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜尋網址 / 備註 / 帳號…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _: self.refresh_list())
        self.sort_btn = make_btn("排序 A→Z", "ghost", "依主網域名稱排序，點一下切換方向")
        self.sort_btn.clicked.connect(self._toggle_sort)
        self.bulk_btn = make_btn("批次貼上", "ghost", "一次貼上多個網址（舊記事本搬家用）")
        self.bulk_btn.clicked.connect(self._bulk_add)
        self.add_btn = make_btn("＋ 新增網址", "primary")
        self.add_btn.clicked.connect(self._add_entry)
        # 工具列依寬度排成 1 / 2 / 3 列（放大介面或窄視窗時一排放不下）：_place_toolbar() 負責搬
        self.bar = bar
        self.bar2 = QHBoxLayout()
        self.bar2.setSpacing(8)
        self.bar3 = QHBoxLayout()
        self.bar3.setSpacing(8)
        self._tool_rows = -1
        self._place_toolbar(1)
        self.body.addLayout(bar)
        self.body.addLayout(self.bar2)
        self.body.addLayout(self.bar3)

        # ── 內容 ──
        self.pages = QStackedWidget()
        self.body.addWidget(self.pages, 1)

        urls_page = QWidget()
        ul = QVBoxLayout(urls_page)
        ul.setContentsMargins(0, 0, 0, 0)
        ul.setSpacing(6)
        split = QSplitter(Qt.Orientation.Horizontal)
        self.split = split
        split.setChildrenCollapsible(False)
        self.list = EntryList()
        self.list.itemSelectionChanged.connect(self._on_selection)
        self.list.itemDoubleClicked.connect(self._on_double_click)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._context_menu)
        split.addWidget(self.list)
        self.preview = PreviewPanel()
        self.preview.setMinimumWidth(200)
        self.preview.setMinimumHeight(200)
        split.addWidget(self.preview)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setSizes([560, 360])
        self.list.setMinimumWidth(160)
        self.search.setMinimumWidth(80)
        ul.addWidget(split, 1)
        self.count_lab = QLabel("")
        self.count_lab.setStyleSheet(f"color:{Colors.TEXT_MUTED}; font-size:12px; background:transparent;")
        ul.addWidget(self.count_lab)
        self.pages.addWidget(urls_page)

        self.notes = QPlainTextEdit()
        self.notes.setPlaceholderText("在這裡寫這本筆記本的筆記……（自動儲存）")
        self.notes.textChanged.connect(self._on_notes_changed)
        self.pages.addWidget(self.notes)

        self.checklist = ChecklistPage()                 # pages 的第 2 頁（分頁順序是 網址 / 清單 / 筆記，頁碼是 0 / 2 / 1）
        self.checklist.changed.connect(self._on_checklist_changed)
        self.checklist.message.connect(self.toast)
        self.pages.addWidget(self.checklist)

        self.preview.openClicked.connect(self._open_current)
        self.preview.copyClicked.connect(self._copy_current_url)
        self.preview.editClicked.connect(self._edit_current)
        self.preview.deleteClicked.connect(self._delete_selected)
        self.preview.refreshClicked.connect(self._refresh_current)
        self.preview.copyUserClicked.connect(lambda: self._copy_field("user"))
        self.preview.copyPwClicked.connect(lambda: self._copy_field("pw", secret=True))
        self.preview.thumbAction.connect(self._thumb_action)
        self.preview.copySelectedClicked.connect(self._copy_selected_urls)
        self.preview.deleteSelectedClicked.connect(self._delete_selected)

        sc = QShortcut(QKeySequence.StandardKey.Copy, self.list)
        sc.setContext(Qt.ShortcutContext.WidgetShortcut)
        sc.activated.connect(self._copy_selected_urls)
        sd = QShortcut(QKeySequence.StandardKey.Delete, self.list)
        sd.setContext(Qt.ShortcutContext.WidgetShortcut)
        sd.activated.connect(self._delete_selected)
        se = QShortcut(QKeySequence(Qt.Key.Key_F2), self.list)
        se.setContext(Qt.ShortcutContext.WidgetShortcut)
        se.activated.connect(self._edit_current)

    # ───────── 載入 / 儲存 ─────────
    def load(self, nb_id: str, name: str, data: dict):
        self.flush()
        self.nb_id = nb_id
        self.data = data
        self._images.clear()
        self._fetched.clear()
        self._loading.clear()
        self.name_lab.setText(name)
        self.saved_lab.setText("")
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.notes.blockSignals(True)
        self.notes.setPlainText(data.get("notes", ""))
        self.notes.blockSignals(False)
        self.checklist.nb_id = nb_id
        self.checklist.set_data(data)
        self.tab_list.setText(self.checklist.summary())
        self._set_tab(0)
        self.refresh_list()
        self.list.setFocus()

    def set_name(self, name: str):
        self.name_lab.setText(name)

    def clear(self):
        self.flush()
        self.nb_id = None
        self.data = Vault.empty_content()
        self._images.clear()
        self.list.clear()
        self.notes.blockSignals(True)
        self.notes.clear()
        self.notes.blockSignals(False)
        self.checklist.set_data(None)
        self.tab_list.setText("清單")
        self.preview.show_empty()

    def _mark_dirty(self):
        self._dirty = True
        self.saved_lab.setText("儲存中…")
        self._save_timer.start()

    def _on_notes_changed(self):
        if self.nb_id is None:
            return
        self.data["notes"] = self.notes.toPlainText()
        self._mark_dirty()

    def _on_checklist_changed(self):
        if self.nb_id is None:
            return
        self.tab_list.setText(self.checklist.summary())
        self._mark_dirty()

    # ───────── RWD：依目前寬度調整版面 ─────────
    NARROW_W = 760            # 窄於這個寬度：清單在上、預覽在下（上下分割）；寬的時候左右分割
    COMPACT_W = 700           # 更窄：工具列按鈕改短字、分頁鈕縮小邊距（必須大於「未縮小時的最小寬度」，不然永遠縮不進去）

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._apply_responsive_layout()

    ONE_ROW_W = 600           # 寬於這個：分頁鈕 + 搜尋 + 三顆按鈕排一列；窄於這個（放大介面 / 窄視窗）：分頁鈕一列、搜尋 + 按鈕一列
    THREE_ROW_W = 350         # 再更窄：搜尋、按鈕各自一列（分頁鈕 / 搜尋 / 按鈕 共三列）

    def _place_toolbar(self, rows: int):
        """把搜尋框與三顆按鈕搬到第 1 / 2 / 3 列。只在列數改變時才動，避免縮放視窗時來回重排。"""
        if rows == self._tool_rows:
            return
        self._tool_rows = rows
        for lay in (self.bar, self.bar2, self.bar3):
            while lay.count():
                lay.takeAt(0)                      # 只取出（widget 仍屬於這個畫面，不會被刪）；spacer 直接丟掉
        for b in (self.tab_urls, self.tab_list, self.tab_notes):
            self.bar.addWidget(b)
        if rows == 1:
            self.bar.addSpacing(10)
            self.bar.addWidget(self.search, 1)
            for b in (self.sort_btn, self.bulk_btn, self.add_btn):
                self.bar.addWidget(b)
            return
        self.bar.addStretch()
        if rows == 2:
            self.bar2.addWidget(self.search, 1)
            for b in (self.sort_btn, self.bulk_btn, self.add_btn):
                self.bar2.addWidget(b)
        else:
            self.bar2.addWidget(self.search, 1)
            self.bar3.addWidget(self.sort_btn)
            self.bar3.addWidget(self.bulk_btn)
            self.bar3.addStretch()
            self.bar3.addWidget(self.add_btn)

    def _apply_responsive_layout(self):
        w = self.width()
        self._place_toolbar(1 if w >= self.ONE_ROW_W else 2 if w >= self.THREE_ROW_W else 3)
        want = Qt.Orientation.Vertical if w < self.NARROW_W else Qt.Orientation.Horizontal
        if self.split.orientation() != want:
            self.split.setOrientation(want)
            h = max(self.split.height(), 300)
            self.split.setSizes([560, 360] if want == Qt.Orientation.Horizontal else [int(h * 0.36), int(h * 0.64)])
        compact = w < self.COMPACT_W
        desc = getattr(self, "data", {}).get("sort") == "desc"
        self.sort_btn.setText(("Z→A" if desc else "A→Z") if compact else ("排序 Z→A" if desc else "排序 A→Z"))
        self.bulk_btn.setText("批次" if compact else "批次貼上")
        self.add_btn.setText("＋ 新增" if compact else "＋ 新增網址")
        for b in (self.tab_urls, self.tab_list, self.tab_notes):          # 三個分頁鈕：窄視窗縮小邊距，才塞得下
            b.setStyleSheet("padding: 6px 8px;" if compact else "")

    def flush(self):
        """立刻把還沒存的變更寫進加密檔。"""
        self._save_timer.stop()
        if not self._dirty or self.nb_id is None or not self.vault.unlocked:
            return
        try:
            self.vault.save_notebook(self.nb_id, self.data)
        except (VaultError, OSError) as e:
            self.saved_lab.setText("⚠ 儲存失敗")
            QMessageBox.warning(self, "儲存失敗", f"無法寫入加密檔：{e}")
            return
        self._dirty = False
        self.saved_lab.setText("已儲存 " + time.strftime("%H:%M:%S"))

    # ───────── 清單 ─────────
    def _set_tab(self, i: int):
        self.pages.setCurrentIndex(i)
        self.tab_urls.setChecked(i == 0)
        self.tab_notes.setChecked(i == 1)
        self.tab_list.setChecked(i == 2)
        for w in (self.search, self.sort_btn, self.bulk_btn, self.add_btn):
            w.setVisible(i == 0)
        if i == 1:
            self.notes.setFocus()
        elif i == 2:
            self.checklist.input.setFocus()

    def _urls(self) -> list[dict]:
        """網址（不含清單項目、行程）。"""
        return [e for e in self.data["entries"] if not is_item(e) and not is_event(e)]

    def _sorted_filtered(self) -> list[dict]:
        entries = self._urls()
        entries.sort(key=lambda e: urltools.sort_key(e.get("url", "")), reverse=(self.data.get("sort") == "desc"))
        q = self.search.text().strip().lower()
        if q:
            entries = [e for e in entries if q in " ".join(
                (e.get("url", ""), e.get("memo", ""), e.get("user", ""),
                 (e.get("meta") or {}).get("title", ""))).lower()]
        return entries

    def refresh_list(self, select_ids: set[str] | None = None):
        keep = select_ids if select_ids is not None else {e["id"] for e in self.list.selected_entries()}
        cur = self.list.currentItem()
        cur_entry = self.list.entry_of(cur)
        cur_id = cur_entry["id"] if cur_entry else None
        shown = self._sorted_filtered()
        self.list.set_entries(shown, keep, cur_id)
        total = len(self._urls())
        self.count_lab.setText(f"共 {total} 個網址" + (f"，符合 {len(shown)} 個" if len(shown) != total else ""))
        self._apply_responsive_layout()          # 排序鈕文字（窄視窗時用短字）
        self._on_selection()

    def _toggle_sort(self):
        self.data["sort"] = "desc" if self.data.get("sort") != "desc" else "asc"
        self._mark_dirty()
        self.refresh_list()

    def _on_selection(self):
        sel = self.list.selected_entries()
        if not sel:
            if not self._urls():
                self.preview.show_empty("這本筆記本還沒有網址\n按右上角「＋ 新增網址」")
            else:
                self.preview.show_empty()
        elif len(sel) > 1:
            self.preview.show_multi(len(sel))
        else:
            self._show_entry(sel[0])
            self._fetch_timer.start()

    def _current_entry(self) -> dict | None:
        sel = self.list.selected_entries()
        if len(sel) == 1:
            return sel[0]
        it = self.list.currentItem()
        return self.list.entry_of(it)

    def _best_pixmap(self, e: dict):
        """縮圖優先順序：使用者自己掛的 > 網站抓到的（只在記憶體）> 沒有。"""
        return thumb_pixmap(e) or self._images.get(e["id"])

    def _show_entry(self, e: dict):
        self.preview.show_entry(e, self._best_pixmap(e), e["id"] in self._loading)

    def _thumb_action(self, kind: str):
        e = self._current_entry()
        if e is None:
            return
        if kind == "clear":
            e.pop("thumb", None)
            self.toast.emit("已移除自訂縮圖")
        else:
            if kind == "paste":
                img = clipboard_image()
                if img is None:
                    self.toast.emit("剪貼簿裡沒有圖片：先按 Win+Shift+S 框選截圖，再回來貼上")
                    return
            else:
                path, _ = QFileDialog.getOpenFileName(self, "選擇縮圖", "", IMAGE_FILTER)
                if not path:
                    return
                img = load_image_file(path)
                if img is None:
                    self.toast.emit("讀不了這個圖片檔")
                    return
            b64 = make_thumb_b64(img)
            if not b64:
                self.toast.emit("圖片處理失敗")
                return
            e["thumb"] = b64
            self.toast.emit("已設定自訂縮圖")
        self._mark_dirty()
        self.list.refresh_rows()
        self._show_entry(e)

    # ───────── 新增 / 編輯 / 刪除 ─────────
    def _new_entry(self, url: str, memo: str = "", user: str = "", pw: str = "") -> dict:
        return {"id": uuid.uuid4().hex[:10], "url": url, "memo": memo, "user": user, "pw": pw,
                "added": time.time(), "meta": {}}

    def _add_entry(self):
        dlg = EntryDialog(None, self)
        if dlg.exec() != dlg.DialogCode.Accepted:
            return
        d = dlg.result_data()
        e = self._new_entry(d["url"], d["memo"], d["user"], d["pw"])
        if d["thumb"]:
            e["thumb"] = d["thumb"]
        self.data["entries"].append(e)
        self._mark_dirty()
        self.search.clear()
        self.refresh_list({e["id"]})
        self._select_id(e["id"])

    def _bulk_add(self):
        dlg = BulkDialog(self)
        if dlg.exec() != dlg.DialogCode.Accepted:
            return
        have = {e.get("url", "").strip().lower() for e in self._urls()}
        added, skipped = [], 0
        for url, memo in dlg.items():
            if url.strip().lower() in have:
                skipped += 1
                continue
            have.add(url.strip().lower())
            e = self._new_entry(url, memo)
            self.data["entries"].append(e)
            added.append(e["id"])
        if added:
            self._mark_dirty()
            self.search.clear()
            self.refresh_list(set(added))
        self.toast.emit(f"已加入 {len(added)} 個網址" + (f"（略過 {skipped} 個重複）" if skipped else ""))

    def _select_id(self, entry_id: str):
        for i in range(self.list.count()):
            if self.list.entry_of(self.list.item(i))["id"] == entry_id:
                self.list.clearSelection()
                self.list.setCurrentRow(i)
                self.list.item(i).setSelected(True)
                self.list.scrollToItem(self.list.item(i))
                return

    def _edit_current(self):
        e = self._current_entry()
        if e is None:
            return
        old_url = e.get("url", "")
        dlg = EntryDialog(e, self)
        if dlg.exec() != dlg.DialogCode.Accepted:
            return
        d = dlg.result_data()
        thumb = d.pop("thumb")
        e.update(d)
        if thumb:
            e["thumb"] = thumb
        else:
            e.pop("thumb", None)
        if e["url"].strip().lower() != old_url.strip().lower():
            e["meta"] = {}                      # 網址換了，舊的預覽資料作廢
            self._images.pop(e["id"], None)
            self._fetched.discard(e["id"])
        self._mark_dirty()
        self.refresh_list({e["id"]})
        self._select_id(e["id"])

    def _delete_selected(self):
        sel = self.list.selected_entries()
        if not sel:
            return
        what = f"這 {len(sel)} 個網址" if len(sel) > 1 else f"「{sel[0]['url']}」"
        if not confirm(self, "刪除", f"確定要刪除{what}嗎？", "刪除", danger=True):
            return
        ids = {e["id"] for e in sel}
        self.data["entries"] = [e for e in self.data["entries"] if e["id"] not in ids]
        for i in ids:
            self._images.pop(i, None)
        self._mark_dirty()
        self.refresh_list(set())

    # ───────── 複製 / 開啟 ─────────
    @staticmethod
    def _clip(text: str):
        QGuiApplication.clipboard().setText(text)

    def _copy_selected_urls(self):
        sel = self.list.selected_entries()
        if not sel:
            return
        self._clip("\n".join(e["url"] for e in sel))
        self.toast.emit(f"已複製 {len(sel)} 個網址" if len(sel) > 1 else f"已複製網址：{sel[0]['url']}")

    def _copy_current_url(self):
        e = self._current_entry()
        if e:
            self._clip(e["url"])
            self.toast.emit(f"已複製網址：{e['url']}")

    def _on_double_click(self, item):
        """雙擊 = 用預設瀏覽器開啟這個網址（複製請用右鍵 / 「複製」按鈕 / Ctrl+C）。"""
        e = self.list.entry_of(item)
        if e:
            self._open_entry(e)

    def _copy_field(self, key: str, secret: bool = False):
        e = self._current_entry()
        if not e or not e.get(key):
            return
        text = e[key]
        self._clip(text)
        self.toast.emit("已複製密碼（30 秒後自動清除剪貼簿）" if secret else "已複製帳號")
        if secret:
            self._clip_token += 1
            token = self._clip_token

            def wipe():
                if token == self._clip_token and QGuiApplication.clipboard().text() == text:
                    QGuiApplication.clipboard().clear()
            QTimer.singleShot(CLIPBOARD_CLEAR_SECONDS * 1000, wipe)

    def _open_current(self, private: bool = False):
        e = self._current_entry()
        if e:
            self._open_entry(e, private)

    def _open_entry(self, e: dict, private: bool = False):
        """開啟網址：private=True 用無痕視窗（瀏覽器種類見 browser.py）。結果用提示列告訴使用者。"""
        if not urltools.is_http(e["url"]):
            self.toast.emit("只能開啟 http / https 網址")
            return
        ok, msg = browser.open_url(urltools.full_url(e["url"]), private, preferred=self.browser_pref())
        self.toast.emit(msg)

    def _context_menu(self, pos):
        item = self.list.itemAt(pos)
        if item is None:
            return
        if not item.isSelected():
            self.list.clearSelection()
            item.setSelected(True)
            self.list.setCurrentItem(item)
        sel = self.list.selected_entries()
        m = QMenu(self)
        if len(sel) > 1:
            m.addAction(f"複製選取的 {len(sel)} 個網址", self._copy_selected_urls)
            m.addAction(f"刪除選取的 {len(sel)} 個網址", self._delete_selected)
        else:
            e = sel[0]
            m.addAction("開啟網站", self._open_current)
            m.addAction("無痕開啟網站", lambda: self._open_current(True))
            m.addAction("複製網址", self._copy_current_url)
            if e.get("memo"):
                m.addAction("複製網址＋備註", lambda: (self._clip(f"{e['url']}  {e['memo']}"),
                                                      self.toast.emit("已複製網址＋備註")))
            if e.get("user"):
                m.addAction("複製帳號", lambda: self._copy_field("user"))
            if e.get("pw"):
                m.addAction("複製密碼", lambda: self._copy_field("pw", secret=True))
            m.addSeparator()
            m.addAction("編輯…", self._edit_current)
            m.addAction("重新抓取預覽", self._refresh_current)
            m.addSeparator()
            m.addAction("刪除", self._delete_selected)
        m.exec(self.list.viewport().mapToGlobal(pos))

    # ───────── 預覽抓取 ─────────
    def _fetch_current_if_needed(self):
        e = self._current_entry()
        sel = self.list.selected_entries()
        if e is None or len(sel) != 1:
            return
        if e["id"] in self._fetched or e["id"] in self._loading:
            return
        self._start_fetch(e)

    def _refresh_current(self):
        e = self._current_entry()
        if e:
            self._images.pop(e["id"], None)
            self._start_fetch(e)

    def _start_fetch(self, e: dict):
        if not urltools.is_http(e["url"]):
            e["meta"] = {"error": "只支援 http / https 網址", "title": "", "description": ""}
            self._fetched.add(e["id"])
            self._show_entry(e)
            return
        self._loading.add(e["id"])
        self._show_entry(e)
        self._pool.start(PreviewTask(e["id"], e["url"], self._signals))

    def _on_preview_done(self, entry_id: str, info: dict, img: bytes, icon: bytes):
        self._loading.discard(entry_id)
        self._fetched.add(entry_id)
        e = next((x for x in self.data["entries"] if x["id"] == entry_id), None)
        if e is None:
            return
        meta = {k: info.get(k, "") for k in ("title", "description", "site", "final_url", "error")}
        meta["status"] = info.get("status", 0)
        meta["fetched"] = time.time()
        meta["image_url"] = info.get("image_url", "")
        old_icon = (e.get("meta") or {}).get("icon", "")
        icon_b64 = make_icon_b64(icon) if icon else ""
        meta["icon"] = icon_b64 or old_icon
        if not info.get("ok") and (e.get("meta") or {}).get("title"):
            # 這次連不上：保留之前成功抓到的標題與描述，只記錄錯誤
            for k in ("title", "description", "site"):
                meta[k] = e["meta"].get(k, "")
        e["meta"] = meta
        if img:
            pm = QPixmap()
            if pm.loadFromData(img):
                self._images[entry_id] = pm
        self._mark_dirty()
        self.list.refresh_rows()
        cur = self._current_entry()
        if cur is not None and cur["id"] == entry_id and len(self.list.selected_entries()) <= 1:
            self.preview.update_thumb(e, self._best_pixmap(e), False)
