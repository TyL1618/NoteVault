"""NoteVault 資料夾筆記本 -- 進入點與主視窗（PyQt6）。

左邊是筆記本清單（名稱可隨時改），點一下就打開（要輸入主密碼）；右邊是該筆記本的網址清單 + 預覽 + 筆記。

圖示三處都要生效（全域 CLAUDE.md 規範）：
  1. exe 檔案本身  -> NoteVault.spec 的 EXE(icon='icon.ico')
  2. 視窗左上角    -> setWindowIcon(QIcon(resource_path("icon.ico")))
  3. 工作列        -> main() 在建立任何視窗之前呼叫 SetCurrentProcessExplicitAppUserModelID
"""
import base64
import sys
import time
import traceback
from pathlib import Path

from PyQt6.QtCore import QByteArray, QEvent, QLockFile, Qt, QTimer
from PyQt6.QtGui import QColor, QGuiApplication, QIcon, QKeySequence, QPainter, QPixmap, QShortcut
from PyQt6.QtWidgets import (QAbstractButton, QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                             QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPushButton, QStackedWidget, QWidget)

from notevault.app_paths import resource_path, user_data_dir, vault_dir
from notevault.cloudui import (STATUS_COLOR, STATUS_TEXT, AccountDialog, CloudController, CloudDialog, first_launch_choice,
                               resolve_mismatch)
from notevault.dialogs import AuthDialog, HiddenDialog, LockPage, SettingsDialog, SetupDialog, confirm
from notevault.fx import Panel
from notevault.notebook_view import NotebookView
from notevault.profiles import DEFAULT_ID, ProfileRegistry
from notevault.schedule_ui import SchedulePage
from notevault.settings import apply_ui_scale, load_settings, migrate_legacy_config, save_settings
from notevault.theme import Colors, stylesheet
from notevault.vault import NOTEBOOK_PALETTE, Vault, VaultError, notebook_color
from version import APP_ID, APP_TITLE, APP_VERSION
from notevault.widgets import COLOR_ROLE, HIDDEN_ROLE, OPEN_ROLE, NotebookDelegate, make_btn
from notevault.winstyle import TitleBarStyler

NB_ROLE = Qt.ItemDataRole.UserRole
DELETE_GRACE_SECONDS = 180      # 刪除前驗證一次後，這段時間內連續刪除不用再輸入密碼


class MainWindow(QMainWindow):
    def __init__(self, vault: Vault, registry: ProfileRegistry | None = None):
        super().__init__()
        self.vault = vault
        self.registry = registry or ProfileRegistry(Path(vault.dir))      # 沒給（測試）就用密碼庫自己的資料夾，不會動到真實的 %AppData%
        self.switch_request: str | None = None                            # 要切換到的帳號 id；main() 的迴圈看到就重建視窗
        self.setWindowTitle(f"{APP_TITLE} v{APP_VERSION}")
        self.setWindowIcon(QIcon(str(resource_path("icon.ico"))))
        self.resize(1280, 760)
        self.setMinimumSize(760, 520)
        self.settings = load_settings({})
        self._last_auth = 0.0           # 上次密碼驗證成功的時間（給「免再輸入 N 分鐘」用）
        self._delete_ok_until = 0.0     # 刪除驗證的有效期限（連續刪很多本時不用每次輸入密碼）
        self._open_id: str | None = None

        # 中央是兩頁：0 = 主畫面（筆記本清單 + 內容）、1 = 鎖定畫面（解鎖前蓋住主畫面，不是彈出視窗，沒有「取消」可繞過）
        self.cstack = QStackedWidget()
        root = QWidget()
        self.cstack.addWidget(root)
        self.lockpage = LockPage(vault)
        self.lockpage.unlocked.connect(self._on_lockpage_unlocked)
        self.lockpage.quitRequested.connect(self.close)
        self.lockpage.wiped.connect(self._on_lockpage_wiped)
        self.cstack.addWidget(self.lockpage)
        self.setCentralWidget(self.cstack)
        lay = QHBoxLayout(root)
        lay.setContentsMargins(14, 14, 14, 10)
        lay.setSpacing(14)

        # ── 左：筆記本清單 ──
        left = Panel("", margins=(14, 14, 14, 12))
        self.left_panel = left
        left.setFixedWidth(290)               # 實際寬度由 resizeEvent 依視窗寬度調整（210~320）
        title_row = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(QIcon(str(resource_path("icon.ico"))).pixmap(30, 30))
        logo.setStyleSheet("background:transparent;")
        name = QLabel("筆記本")
        name.setStyleSheet("font-size:18px; font-weight:bold; background:transparent;")
        title_row.addWidget(logo)
        title_row.addWidget(name)
        title_row.addStretch()
        gear = make_btn("設定", "ghost", "變更密碼、救援碼、備份")
        gear.clicked.connect(self.open_settings)
        title_row.addWidget(gear)
        left.body.addLayout(title_row)

        # 行程表：把所有筆記本的行程集中成一頁（右邊顯示行程表時這顆是亮的）
        self.schedule_btn = make_btn("📅 行程表", "chip", "獨立的行程頁，依日期排列：一眼看出哪天哪個時段要做什麼（不必先選筆記本）")
        self.schedule_btn.setCheckable(True)
        self.schedule_btn.clicked.connect(self.open_schedule)
        left.body.addWidget(self.schedule_btn)

        self.nb_search = QLineEdit()
        self.nb_search.setPlaceholderText("搜尋筆記本…")
        self.nb_search.setClearButtonEnabled(True)
        self.nb_search.textChanged.connect(self._apply_nb_filter)
        left.body.addWidget(self.nb_search)
        # 暫時顯示隱藏的筆記本時才出現的提示條：點一下就恢復隱藏
        self.reveal_btn = make_btn("👁 顯示隱藏中　點此收回", "ghost", "恢復隱藏。鎖定或關閉程式也會自動恢復隱藏")
        self.reveal_btn.setStyleSheet(f"padding: 5px 10px; color:{Colors.AMBER};")
        self.reveal_btn.clicked.connect(self.hide_revealed)
        self.reveal_btn.setVisible(False)
        left.body.addWidget(self.reveal_btn)

        self.nb_list = QListWidget()
        self.nb_list.setObjectName("notebooks")
        self.nb_list.setItemDelegate(NotebookDelegate(self.nb_list))
        self.nb_list.setMouseTracking(True)
        self.nb_list.setFrameShape(QFrame.Shape.NoFrame)
        self.nb_list.setEditTriggers(QListWidget.EditTrigger.NoEditTriggers)
        self.nb_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)   # Ctrl / Shift 多選（可一次刪多本）
        self.nb_list.setDragDropMode(QListWidget.DragDropMode.InternalMove)
        self.nb_list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.nb_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.nb_list.customContextMenuRequested.connect(self._nb_menu)
        self.nb_list.itemActivated.connect(self._open_item)        # Enter（點一下已經會開啟）
        self.nb_list.itemClicked.connect(self._on_nb_clicked)       # 點一下 = 開啟；Ctrl / Shift + 點擊 = 多選（不開啟）
        self.nb_list.itemChanged.connect(self._on_renamed)
        self.nb_list.model().rowsMoved.connect(self._on_reordered)
        left.body.addWidget(self.nb_list, 1)
        tip = QLabel("點一下開啟（啟動時輸入一次密碼，之後不再詢問）　F2 改名　拖曳排序\nCtrl / Shift + 點擊可多選，一次刪除或隱藏")
        tip.setWordWrap(True)
        tip.setStyleSheet(f"color:{Colors.TEXT_MUTED}; font-size:12px; background:transparent;")
        left.body.addWidget(tip)
        row = QHBoxLayout()
        row.setSpacing(6)
        b_new = make_btn("＋ 新增", "primary")
        b_new.clicked.connect(self.new_notebook)
        b_ren = make_btn("改名", "ghost")
        b_ren.clicked.connect(self.rename_current)
        b_del = make_btn("刪除", "danger", "刪除選取的筆記本（Ctrl+點擊多選、Shift+點擊連選）")
        b_del.clicked.connect(self.delete_selected)
        self.b_del = b_del
        self.left_buttons = (b_new, b_ren, b_del)
        for b in self.left_buttons:                 # 左欄最窄只有 210px：預設的左右 16px 內距會讓「＋ 新增」等字被吃掉，縮成 5px
            b.setStyleSheet("padding: 7px 5px;")
        row.addWidget(b_new, 1)
        row.addWidget(b_ren)
        row.addWidget(b_del)
        left.body.addLayout(row)
        lay.addWidget(left)

        # ── 右：內容 ──
        self.stack = QStackedWidget()
        self.locked_page = Panel("", margins=(30, 30, 30, 30))
        self.locked_lab = QLabel()
        self.locked_lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.locked_lab.setStyleSheet(f"color:{Colors.TEXT_MUTED}; font-size:17px; background:transparent;")
        self.locked_page.body.addWidget(self.locked_lab, 1)
        self.view = NotebookView(vault)
        self.view.browser_pref = lambda: str(self.settings.get("browser") or "")
        self.view.checklist.pref_get = lambda key, default=None: self.settings.get(key, default)
        self.view.checklist.pref_set = self._set_pref
        self.view.lockRequested.connect(self.lock_all)
        self.view.toast.connect(self.toast)
        self.schedule = SchedulePage(vault)
        self.stack.addWidget(self.locked_page)
        self.stack.addWidget(self.view)
        self.stack.addWidget(self.schedule)            # 第 2 頁：行程表
        lay.addWidget(self.stack, 1)

        # ── 底部提示列 ──
        self.status = self.statusBar()
        self.status.setStyleSheet(f"color:{Colors.ACCENT_DIM}; background:transparent; font-size:13px;")
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(lambda: self.status.clearMessage())

        # ── 雲端同步（登入後才會動；沒登入完全不連網）──
        self._mismatch_open = False
        self.cloud = CloudController(vault, vault.dir, self)        # 用密碼庫自己的資料夾（測試時是暫存資料夾，不會碰真實的雲端登入）
        self.cloud_btn = QPushButton()
        self.cloud_btn.setFlat(True)
        self.cloud_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cloud_btn.clicked.connect(self.open_cloud)
        self.acct_btn = QPushButton()
        self.acct_btn.setFlat(True)
        self.acct_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.acct_btn.clicked.connect(self.open_accounts)
        self.status.addPermanentWidget(self.acct_btn)
        self.status.addPermanentWidget(self.cloud_btn)
        self.cloud.synced.connect(self._on_synced)
        self._on_synced(self.cloud.status, self.cloud.text, set())
        if self.cloud.enabled:
            QTimer.singleShot(1000, self.cloud.sync_async)

        QShortcut(QKeySequence("F2"), self.nb_list).activated.connect(self.rename_current)
        QShortcut(QKeySequence("Ctrl+L"), self).activated.connect(self.lock_all)

        self._restore_geometry()
        self._fit_to_screen()
        self.reload_notebooks()
        self._show_locked()
        QApplication.instance().installEventFilter(self)    # 點到清單以外的地方 -> 取消清單的點選高亮

    def resizeEvent(self, e):
        super().resizeEvent(e)
        w = max(210, min(320, int(self.width() * 0.23)))      # 左邊清單約佔視窗寬度 23%，夾在 210~320 之間
        if hasattr(self, "left_panel") and self.left_panel.width() != w:
            self.left_panel.setFixedWidth(w)

    def eventFilter(self, obj, ev):
        """在主視窗裡按下滑鼠：不是點在某個筆記本上，就取消清單的「點選」高亮。
        只清選取、不動 currentItem，所以「改名 / 刪除」按鈕仍然知道要作用在哪一本；
        「開啟中」的粉紅框是另外畫的，不受影響。"""
        if ev.type() == QEvent.Type.MouseButtonPress and isinstance(obj, QWidget) and obj.window() is self:
            lst = self.nb_list
            if obj is lst.viewport():
                it = lst.itemAt(ev.position().toPoint())
                plain = not (ev.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier))
                if it is None:
                    if plain:
                        lst.clearSelection()
                        self._set_multi(False)
                elif not it.isSelected() and plain:
                    # Qt 的特例：目前項目被取消選取後，再點它自己不會重新選取，這裡明確選回來
                    lst.setCurrentItem(it)
            elif obj is not lst and not lst.isAncestorOf(obj) and not isinstance(obj, QAbstractButton):
                # 按鈕（改名 / 刪除 / 設定…）是在「操作清單」，不算點到別處，否則刪除時選取會跳掉
                lst.clearSelection()
                self._set_multi(False)
        return super().eventFilter(obj, ev)

    # ───────── 小工具 ─────────
    def toast(self, text: str, ms: int = 3500):
        self.status.showMessage(text, ms)

    def _restore_geometry(self):
        g = self.settings.get("geometry")
        if g:
            try:
                self.restoreGeometry(QByteArray(base64.b64decode(g)))
            except (ValueError, TypeError):
                pass

    def _fit_to_screen(self):
        """放大介面後，螢幕能放的「邏輯寬高」會變小（1080 寬的直立螢幕開 150% 只剩 720）：
        最小尺寸與目前尺寸都不能超過螢幕可用範圍，否則視窗會超出螢幕、右邊被切掉。"""
        scr = self.screen() or QGuiApplication.primaryScreen()
        if scr is None:
            return
        a = scr.availableGeometry()
        self.setMinimumSize(min(760, a.width()), min(520, a.height()))
        self.resize(min(self.width(), a.width()), min(self.height(), a.height()))

    def _schedule_visible(self) -> bool:
        return self.stack.currentWidget() is self.schedule

    def _show_locked(self):
        self.schedule_btn.setChecked(False)
        n = self.nb_list.count()
        if not n:
            self.locked_lab.setText("還沒有任何筆記本\n\n按左下角「＋ 新增」建立第一本")
        elif self.vault.unlocked:
            self.locked_lab.setText("🔓\n\n點一下左邊的筆記本打開")
        else:
            self.locked_lab.setText("🔒\n\n點一下左邊的筆記本，輸入密碼後打開")
        self.stack.setCurrentIndex(0)

    # ───────── 筆記本清單 ─────────
    def reload_notebooks(self, select_id: str | None = None):
        self.nb_list.blockSignals(True)
        self.nb_list.clear()
        for nb in self.vault.notebooks():
            it = QListWidgetItem(nb["name"])
            it.setData(NB_ROLE, nb["id"])
            it.setData(COLOR_ROLE, notebook_color(nb))
            it.setData(HIDDEN_ROLE, bool(nb.get("hidden")))
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
            self.nb_list.addItem(it)
            if nb["id"] == (select_id or self._open_id):
                self.nb_list.setCurrentItem(it)
        self.nb_list.blockSignals(False)
        self._refresh_open_marks()
        self._apply_nb_filter()
        self.reveal_btn.setVisible(bool(self.vault.show_hidden))

    def _apply_nb_filter(self, *_):
        """依搜尋框隱藏不符合的筆記本。篩選時關閉拖曳排序（隱藏的列會讓排序結果難以預期）。"""
        q = self.nb_search.text().strip().lower()
        for i in range(self.nb_list.count()):
            it = self.nb_list.item(i)
            it.setHidden(bool(q) and q not in it.text().lower())
        self.nb_list.setDragEnabled(not q)
        self.nb_list.viewport().update()

    def _refresh_open_marks(self):
        """把「右邊正在顯示哪一本」標在清單上（粉紅框）。"""
        for i in range(self.nb_list.count()):
            it = self.nb_list.item(i)
            it.setData(OPEN_ROLE, it.data(NB_ROLE) == self._open_id)
        self.nb_list.viewport().update()

    def _item_for(self, nb_id: str):
        for i in range(self.nb_list.count()):
            if self.nb_list.item(i).data(NB_ROLE) == nb_id:
                return self.nb_list.item(i)
        return None

    def new_notebook(self):
        self.nb_search.clear()             # 篩選中新增的話，先清掉篩選，新的一本才看得到
        nb = self.vault.add_notebook("新筆記本")
        self.reload_notebooks(nb["id"])
        it = self._item_for(nb["id"])
        if it is not None:
            self.nb_list.setCurrentItem(it)
            self.nb_list.editItem(it)          # 直接進入改名，輸入完按 Enter
        self._show_locked_if_idle()

    def _show_locked_if_idle(self):
        if self._open_id is None and not self._schedule_visible():
            self._show_locked()

    def rename_current(self):
        it = self.nb_list.currentItem()
        if it is not None:
            self.nb_list.editItem(it)

    def _on_renamed(self, item: QListWidgetItem):
        nb_id = item.data(NB_ROLE)
        new = item.text().strip()
        if not new:
            names = {nb["id"]: nb["name"] for nb in self.vault.notebooks()}
            self.nb_list.blockSignals(True)
            item.setText(names.get(nb_id, "筆記本"))
            self.nb_list.blockSignals(False)
            return
        self.vault.rename_notebook(nb_id, new)
        if nb_id == self._open_id:
            self.view.set_name(new)

    def set_color(self, item: QListWidgetItem, color: str):
        self.vault.set_notebook_color(item.data(NB_ROLE), color)
        item.setData(COLOR_ROLE, color)
        self.nb_list.viewport().update()

    def _on_reordered(self, *args):
        QTimer.singleShot(0, self._save_order)

    def _save_order(self):
        ids = [self.nb_list.item(i).data(NB_ROLE) for i in range(self.nb_list.count())]
        self.vault.reorder_notebooks(ids)

    def _nb_menu(self, pos):
        item = self.nb_list.itemAt(pos)
        m = QMenu(self)
        if item is None:
            m.addAction("新增筆記本", self.new_notebook)
        else:
            if not item.isSelected():            # 在已多選的項目上按右鍵，要保留多選
                self.nb_list.setCurrentItem(item)
            targets = self._selected_items() or [item]
            multi = len(targets) > 1
            if not multi:
                m.addAction("開啟", lambda: self._open_item(item))
                m.addAction("改名  F2", self.rename_current)
            cur = item.data(COLOR_ROLE)
            sub = m.addMenu(f"變更 {len(targets)} 本的顏色" if multi else "變更顏色")
            for cname, ccode in NOTEBOOK_PALETTE:
                pm = QPixmap(16, 16)
                pm.fill(Qt.GlobalColor.transparent)
                qp = QPainter(pm)
                qp.setRenderHint(QPainter.RenderHint.Antialiasing)
                qp.setBrush(QColor(ccode))
                qp.setPen(Qt.PenStyle.NoPen)
                qp.drawEllipse(1, 1, 14, 14)
                qp.end()
                act = sub.addAction(QIcon(pm), cname + ("（目前）" if ccode == cur else ""))
                act.triggered.connect(lambda _=False, c=ccode, its=targets: [self.set_color(i, c) for i in its])
            m.addSeparator()
            unhide = all(i.data(HIDDEN_ROLE) for i in targets)          # 只有「暫時顯示」時才會看到已隱藏的；全是已隱藏的就改成取消隱藏
            if unhide:
                m.addAction(f"取消隱藏 {len(targets)} 本" if multi else "取消隱藏", lambda: self.set_hidden(targets, False))
            else:
                m.addAction(f"隱藏選取的 {len(targets)} 本" if multi else "隱藏", lambda: self.set_hidden(targets, True))
            m.addAction(f"刪除選取的 {len(targets)} 本…" if multi else "刪除…", self.delete_selected)
        m.exec(self.nb_list.viewport().mapToGlobal(pos))

    # ───────── 隱藏筆記本 ─────────
    def set_hidden(self, items: list[QListWidgetItem], hidden: bool):
        ids = [i.data(NB_ROLE) for i in items]
        self.vault.set_notebooks_hidden(ids, hidden)
        self._after_hidden_change()
        if hidden:
            self.toast(f"已隱藏 {len(ids)} 本筆記本（到「設定 → 隱藏筆記本」可以找回）", 6000)
        else:
            self.toast(f"已取消隱藏 {len(ids)} 本筆記本")

    def hide_revealed(self):
        """恢復隱藏（結束「暫時顯示」）。"""
        self.vault.show_hidden = False
        self._after_hidden_change()

    def open_hidden_manager(self):
        """設定裡的「隱藏筆記本…」。連名稱都是要藏的東西，所以這裡一律再輸入一次主密碼（即使已經解鎖）。"""
        if not self.authenticate("隱藏筆記本", "這裡會列出所有筆記本（包含被隱藏的），請再輸入一次主密碼。", force=True):
            return
        dlg = HiddenDialog(self.vault, self)
        dlg.exec()
        if dlg.changed:
            self._after_hidden_change()

    def _after_hidden_change(self):
        """隱藏狀態變了（或鎖定把「暫時顯示」收回去了）：重畫清單；正在看的那本若已看不到就關掉；行程表也要重算。"""
        self.reload_notebooks()
        visible = {nb["id"] for nb in self.vault.notebooks()}
        if self._open_id is not None and self._open_id not in visible:
            self.view.flush()
            self.view.nb_id = None
            self.view.clear()
            self._open_id = None
            self._refresh_open_marks()
            if not self._schedule_visible():
                self._show_locked()
        if self._schedule_visible():
            if self.vault.unlocked:
                self.schedule.reload()
            else:
                self.schedule.clear()

    # ───────── 開啟 / 鎖定 ─────────
    def _lockscreen_enabled(self) -> bool:
        """設定「啟動程式時輸入一次主密碼」開著時，鎖定狀態一律顯示整頁鎖定畫面（看不到筆記本清單，也沒有取消可繞過）。"""
        return self.vault.is_setup and self._stay_unlocked()

    def show_lockscreen(self):
        self.cstack.setCurrentIndex(1)
        self.lockpage.reset()

    def startup_unlock(self) -> bool:
        """啟動時：要解鎖才能看到任何東西 —— 蓋上鎖定畫面（在 show() 之前呼叫，所以主畫面連一格都不會閃出來）。
        回傳目前是否已解鎖。"""
        if self._lockscreen_enabled() and not self.vault.unlocked:
            self.show_lockscreen()
        return self.vault.unlocked

    def _on_lockpage_unlocked(self):
        self._last_auth = time.time()
        self.cstack.setCurrentIndex(0)
        self.nb_list.setFocus()
        self._show_locked_if_idle()                    # 右邊的提示換成 🔓
        self.toast("已解鎖")
        if self.cloud.status == "needunlock":          # 先前卡在「要金鑰才能合併」的筆記本，現在可以合併了
            self.cloud.request_sync(300)

    def _on_lockpage_wiped(self):
        """在鎖定畫面的「忘記密碼」裡選了清空重來：回到第一次設定流程。"""
        self.cstack.setCurrentIndex(0)
        self.restart_setup()

    def _stay_unlocked(self) -> bool:
        """設定「解鎖一次後不再詢問」：輸入過主密碼後，到關閉程式或手動鎖定前都不再問。"""
        return bool(self.vault.get_setting("stay_unlocked"))

    def _need_auth(self) -> bool:
        if self._stay_unlocked() and self.vault.unlocked:
            return False
        grace = int(self.vault.get_setting("grace_minutes") or 0)
        return not (grace > 0 and self.vault.unlocked and time.time() - self._last_auth < grace * 60)

    def authenticate(self, title: str, message: str = "", force: bool = False) -> bool:
        """force=True：不管有沒有解鎖 / 免輸入的設定，一律要再輸入一次主密碼（給「隱藏筆記本」這類敏感操作用）。"""
        if not force and not self._need_auth():
            return True
        dlg = AuthDialog(self.vault, title, message, self)
        ok = dlg.exec() == QDialog.DialogCode.Accepted and self.vault.unlocked
        if not self.vault.is_setup:          # 在「忘記密碼」裡選了清空重來
            self.restart_setup()
            return False
        if ok:
            self._last_auth = time.time()
            if self.cloud.status == "needunlock":      # 解鎖了：把先前卡在「要金鑰才能合併」的筆記本合併掉
                self.cloud.request_sync(300)
        return ok

    def _set_multi(self, on: bool):
        """多選模式：只有 Ctrl / Shift + 點擊之後才畫選取高亮（平常只畫「開啟中」的框）。"""
        if bool(self.nb_list.property("multi")) != on:
            self.nb_list.setProperty("multi", on)
            self.nb_list.viewport().update()

    def _on_nb_clicked(self, item: QListWidgetItem):
        if QApplication.keyboardModifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
            self._set_multi(True)
            return
        self._set_multi(False)
        self._open_item(item)

    def _open_item(self, item: QListWidgetItem):
        nb_id = item.data(NB_ROLE)
        if nb_id == self._open_id and self.vault.unlocked:
            return
        self.view.flush()
        name = item.text()
        if not self.authenticate(f"開啟「{name}」", "請輸入主密碼。"):
            return
        try:
            data = self.vault.load_notebook(nb_id)
        except VaultError as e:
            QMessageBox.warning(self, "無法開啟", str(e))
            return
        self._open_id = nb_id
        self.view.load(nb_id, name, data)
        self.schedule_btn.setChecked(False)
        self.stack.setCurrentIndex(1)
        self.nb_list.setCurrentItem(item)
        self._refresh_open_marks()

    def open_schedule(self):
        """顯示行程表（所有筆記本的行程）。要先驗證 / 解鎖；顯示時不開著任何一本筆記本，避免兩邊各存各的互相覆蓋。"""
        if not self.authenticate("行程表", "請輸入主密碼。"):
            self.schedule_btn.setChecked(self._schedule_visible())
            return
        self.view.flush()
        self.view.nb_id = None                         # 先 flush 再清掉，clear() 才不會又存一次
        self.view.clear()
        self._open_id = None
        self._refresh_open_marks()
        self.schedule.reload()
        self.schedule_btn.setChecked(True)
        self.stack.setCurrentWidget(self.schedule)

    def _set_pref(self, key: str, value):
        """清單頁的本機偏好（排序、我的最高音）：存在這台電腦的 config.json，不進加密資料、不同步。"""
        self.settings[key] = value
        save_settings(self.settings)

    def lock_all(self):
        self.schedule.clear()
        self.view.clear()
        revealed = self.vault.show_hidden
        self.vault.lock()                              # 同時收回「暫時顯示隱藏的筆記本」
        self._open_id = None
        self._last_auth = 0.0
        self._delete_ok_until = 0.0
        self._refresh_open_marks()
        if revealed:
            self.reload_notebooks()                    # 被隱藏的筆記本從清單上消失
        self._show_locked()
        if self._lockscreen_enabled():
            self.show_lockscreen()                     # 鎖定 = 整頁鎖定畫面，看不到筆記本清單
        self.toast("已鎖定")

    # ───────── 刪除（可多選；驗證一次後 3 分鐘內連續刪除免再輸入）─────────
    def _selected_items(self) -> list[QListWidgetItem]:
        items = sorted(self.nb_list.selectedItems(), key=lambda i: self.nb_list.row(i))
        if not items and self.nb_list.currentItem() is not None:
            items = [self.nb_list.currentItem()]       # 高亮被「點其他地方」清掉時，仍以目前那本為對象
        return items

    def _auth_for_delete(self, n_with_content: int) -> bool:
        if self.vault.is_setup and self.vault.unlocked and self._stay_unlocked():
            return True                      # 這次執行已經輸入過主密碼，不再問
        if time.time() < self._delete_ok_until and self.vault.is_setup:
            return True
        what = f"{n_with_content} 本有內容的筆記本" if n_with_content > 1 else "有內容的筆記本"
        dlg = AuthDialog(self.vault, "刪除前驗證",
                         f"要刪除{what}，請先輸入主密碼。\n驗證一次後，{DELETE_GRACE_SECONDS // 60} 分鐘內連續刪除不用再輸入。", self)
        ok = dlg.exec() == QDialog.DialogCode.Accepted and self.vault.unlocked
        if not self.vault.is_setup:          # 在「忘記密碼」裡選了清空重來
            self.restart_setup()
            return False
        if ok:
            self._delete_ok_until = time.time() + DELETE_GRACE_SECONDS
            if self._open_id is None and not self._stay_unlocked():
                self.vault.lock()            # 刪除不需要金鑰；沒有開著的筆記本就立刻把金鑰從記憶體拿掉
        return ok

    def delete_selected(self):
        items = self._selected_items()
        if not items:
            return
        ids = [i.data(NB_ROLE) for i in items]
        with_content = [i for i in ids if self.vault.has_content(i)]
        # 只有「存過內容」的筆記本需要密碼；全新還沒寫過任何東西的空筆記本不用（裡面沒有祕密）
        if with_content and not self._auth_for_delete(len(with_content)):
            return
        names = [i.text() for i in items]
        if len(items) == 1:
            msg = f"確定要刪除「{names[0]}」嗎？"
        else:
            shown = "\n".join(f"• {n}" for n in names[:8]) + (f"\n…還有 {len(names) - 8} 本" if len(names) > 8 else "")
            msg = f"確定要刪除這 {len(items)} 本筆記本嗎？\n\n{shown}"
        if with_content:
            msg += (f"\n\n其中 {len(with_content)} 本有內容，" if len(items) > 1 else "\n\n") + "網址與筆記會一起永久刪除，無法復原。"
        else:
            msg += "\n\n（空的筆記本，沒有內容，所以不需要密碼。）"
        if not confirm(self, "刪除筆記本", msg, "刪除", danger=True):
            return
        if self._open_id in ids:
            self.view.nb_id = None           # 避免 clear() 的 flush 又把剛刪掉的檔案寫回去
            self.view.clear()
            self._open_id = None
        for nb_id in ids:
            self.vault.delete_notebook(nb_id)
        self.reload_notebooks()              # 內含 _refresh_open_marks()
        if self._schedule_visible():
            self.schedule.reload()           # 行程表開著：被刪的筆記本裡的行程也要從表上消失
        elif self._open_id is None:
            if not self._stay_unlocked():
                revealed = self.vault.show_hidden
                self.vault.lock()
                if revealed:
                    self.reload_notebooks()
            self._show_locked()
        self.toast(f"已刪除 {len(ids)} 本筆記本")

    # ───────── 設定 / 重新設定 ─────────
    def open_settings(self):
        if not self.authenticate("設定", "請先輸入主密碼。"):
            return
        SettingsDialog(self.vault, vault_dir(), self, cloud=self.cloud, app_settings=self.settings,
                       hidden_cb=self.open_hidden_manager).exec()
        save_settings(self.settings)                # 瀏覽器偏好存在這台電腦的 config.json（不進加密資料、不同步）

    # ───────── 雲端同步 ─────────
    def open_cloud(self):
        CloudDialog(self.cloud, self).exec()
        self._update_account_ui()

    # ── 切換帳號 ──
    def _account_email(self) -> str:
        return self.cloud.client.email if self.cloud.client.signed_in else ""

    def _update_account_ui(self):
        email = self._account_email()
        self.setWindowTitle(f"{APP_TITLE} v{APP_VERSION}" + (f" — {email}" if email else ""))
        short = (email.split("@")[0][:16] + ("…" if len(email.split("@")[0]) > 16 else "")) if email else "本機"
        self.acct_btn.setText(f"👤 {short}")
        self.acct_btn.setToolTip((f"目前帳號：{email}" if email else "目前沒有登入雲端帳號") + "\n點一下：切換 / 新增帳號")
        self.acct_btn.setStyleSheet(f"QPushButton {{ color:{Colors.TEXT_SECONDARY}; background:transparent;"
                                    "border:none; padding:0 10px; font-size:13px; }")

    def open_accounts(self):
        dlg = AccountDialog(self.registry, self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.chosen is not None:
            self.switch_account(dlg.chosen)

    def switch_account(self, pid: str):
        """關掉目前的視窗（會先把未上傳的修改送出並鎖定），由 main() 的迴圈改開另一個帳號的密碼庫。"""
        if pid == self.registry.active:
            return
        self.switch_request = pid
        self.close()

    def _on_synced(self, status: str, text: str, changed):
        self._update_account_ui()
        self.cloud_btn.setText(f"☁ {STATUS_TEXT.get(status, status)}")
        self.cloud_btn.setToolTip(text or "點一下：雲端同步設定")
        self.cloud_btn.setStyleSheet(f"QPushButton {{ color:{STATUS_COLOR.get(status, Colors.TEXT_MUTED)}; background:transparent;"
                                     "border:none; padding:0 10px; font-size:13px; }")
        if status == "mismatch" and not self._mismatch_open:
            self._mismatch_open = True
            try:
                replaced = resolve_mismatch(self, self.cloud)
            finally:
                self._mismatch_open = False
            if replaced:
                self._reload_after_sync({"vault"})
            return
        if changed:
            self._reload_after_sync(changed)

    def _reload_after_sync(self, changed):
        """雲端的修改已經寫進本機檔案：重新整理清單；如果正在看的那本被別台改過，重新載入內容。"""
        if not self.vault.is_setup:                  # 本機被換成雲端的 / 清空了
            self.restart_setup()
            return
        open_id = self._open_id
        editing = open_id is not None and self.view._dirty      # 使用者正在打字、還沒存：不要蓋掉，存檔後會再同步
        if editing:
            self.view.flush()
        self.reload_notebooks()
        ids = {nb["id"] for nb in self.vault.notebooks()}
        if self._schedule_visible():
            if self.vault.unlocked:
                self.schedule.reload()                           # 行程表開著：用最新的內容重畫（雲端同步可能改到任何一本）
            else:
                self.schedule.clear()
        if open_id is None:
            return
        if open_id not in ids or not self.vault.unlocked:
            self.view.nb_id = None
            self.view.clear()
            self._open_id = None
            self._refresh_open_marks()
            self._show_locked()
        elif open_id in changed and not editing:
            try:
                data = self.vault.load_notebook(open_id)
            except VaultError:
                return
            name = next(nb["name"] for nb in self.vault.notebooks() if nb["id"] == open_id)
            self.view.load(open_id, name, data)
            self.toast("這本筆記本已用雲端的最新內容更新")

    def restart_setup(self):
        """資料被清空（或首次啟動）：重新走第一次設定流程。"""
        self.schedule.clear()
        self.view.nb_id = None
        self.view.clear()
        self._open_id = None
        self.reload_notebooks()
        self._show_locked()
        if not run_first_time_setup(self.vault, self):
            QTimer.singleShot(0, self.close)

    def closeEvent(self, e):
        QApplication.instance().removeEventFilter(self)
        self.view.flush()
        self.cloud.shutdown()          # 把還沒上傳的修改送出（最多等幾秒）
        self.vault.lock()
        self.settings["geometry"] = base64.b64encode(bytes(self.saveGeometry())).decode("ascii")
        try:
            save_settings(self.settings)
        except OSError:
            pass
        super().closeEvent(e)


def run_first_time_setup(vault: Vault, parent=None) -> bool:
    dlg = SetupDialog(vault, parent)
    ok = dlg.exec() == QDialog.DialogCode.Accepted and vault.is_setup
    vault.lock()        # 建立後金鑰還在記憶體裡；先鎖起來，開啟筆記本時才會要求輸入密碼
    return ok


def _install_excepthook():
    log = user_data_dir() / "notevault_error.log"

    def hook(exc_type, exc, tb):
        try:
            with open(log, "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + "".join(traceback.format_exception(exc_type, exc, tb)) + "\n")
        except OSError:
            pass
        sys.__excepthook__(exc_type, exc, tb)
    sys.excepthook = hook


def main() -> int:
    if sys.platform == "win32":  # 工作列圖示：要在建立任何視窗前設定，否則會顯示 python.exe 的圖示
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    migrate_legacy_config()
    apply_ui_scale(load_settings({}))      # 一定要在 QApplication 建立之前（Qt 只在啟動時讀 QT_SCALE_FACTOR）
    _install_excepthook()
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(str(resource_path("icon.ico"))))
    app.setStyleSheet(stylesheet() + f"\nQMainWindow {{ background-color: {Colors.BG_BASE}; }}")
    styler = TitleBarStyler(app)       # 系統標題列配合深色主題（Windows 11）
    app.installEventFilter(styler)

    reg = ProfileRegistry(vault_dir())
    while True:                                    # 切換帳號 = 關掉視窗、換一個帳號的資料夾重新開（同一個行程，不用重新啟動程式）
        pdir = reg.active_dir
        pdir.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(pdir / "app.lock"))   # 同一份資料只允許一個程式在寫，避免互相覆蓋
        if not lock.tryLock(200):
            QMessageBox.information(None, APP_TITLE, "這個帳號的 NoteVault 已經開著了（看一下工作列）。")
            if reg.active != DEFAULT_ID:
                reg.set_active(DEFAULT_ID)
                continue
            return 0

        vault = Vault(pdir)
        if not vault.is_setup and not first_launch_choice(vault, pdir, lambda: run_first_time_setup(vault), reg.info(reg.active)["email"]):
            lock.unlock()
            if reg.active != DEFAULT_ID:           # 新帳號的歡迎畫面按「離開」：退回預設帳號，而不是整個程式結束
                reg.set_active(DEFAULT_ID)
                continue
            return 0
        win = MainWindow(vault, reg)
        win.startup_unlock()                       # 在 show() 之前先蓋上鎖定畫面：解鎖前主畫面連一格都不會閃出來
        win.show()
        code = app.exec()
        lock.unlock()
        target = win.switch_request
        win.deleteLater()
        if target is None:
            return code
        reg.set_active(target)


if __name__ == "__main__":
    sys.exit(main())
