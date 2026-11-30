"""NoteVault 資料夾筆記本 -- 進入點與主視窗（PyQt6）。

左邊是筆記本清單（名稱可隨時改），雙擊要輸入主密碼才能打開；右邊是該筆記本的網址清單 + 預覽 + 筆記。

圖示三處都要生效（全域 CLAUDE.md 規範）：
  1. exe 檔案本身  -> NoteVault.spec 的 EXE(icon='icon.ico')
  2. 視窗左上角    -> setWindowIcon(QIcon(resource_path("icon.ico")))
  3. 工作列        -> main() 在建立任何視窗之前呼叫 SetCurrentProcessExplicitAppUserModelID
"""
import base64
import sys
import time
import traceback

from PyQt6.QtCore import QByteArray, QEvent, QLockFile, Qt, QTimer
from PyQt6.QtGui import QColor, QIcon, QKeySequence, QPainter, QPixmap, QShortcut
from PyQt6.QtWidgets import (QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                             QListWidgetItem, QMainWindow, QMenu, QMessageBox, QStackedWidget, QWidget)

from app_paths import resource_path, user_data_dir, vault_dir
from dialogs import AuthDialog, SetupDialog, SettingsDialog
from fx import Panel
from notebook_view import NotebookView
from settings import load_settings, migrate_legacy_config, save_settings
from theme import Colors, stylesheet
from vault import NOTEBOOK_PALETTE, Vault, VaultError, notebook_color
from version import APP_ID, APP_TITLE, APP_VERSION
from widgets import COLOR_ROLE, OPEN_ROLE, NotebookDelegate, make_btn
from winstyle import TitleBarStyler

NB_ROLE = Qt.ItemDataRole.UserRole


class MainWindow(QMainWindow):
    def __init__(self, vault: Vault):
        super().__init__()
        self.vault = vault
        self.setWindowTitle(f"{APP_TITLE} v{APP_VERSION}")
        self.setWindowIcon(QIcon(str(resource_path("icon.ico"))))
        self.resize(1280, 760)
        self.setMinimumSize(980, 560)
        self.settings = load_settings({})
        self._last_auth = 0.0           # 上次密碼驗證成功的時間（給「免再輸入 N 分鐘」用）
        self._open_id: str | None = None

        root = QWidget()
        self.setCentralWidget(root)
        lay = QHBoxLayout(root)
        lay.setContentsMargins(14, 14, 14, 10)
        lay.setSpacing(14)

        # ── 左：筆記本清單 ──
        left = Panel("", margins=(14, 14, 14, 12))
        left.setFixedWidth(290)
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

        self.nb_search = QLineEdit()
        self.nb_search.setPlaceholderText("搜尋筆記本…")
        self.nb_search.setClearButtonEnabled(True)
        self.nb_search.textChanged.connect(self._apply_nb_filter)
        left.body.addWidget(self.nb_search)

        self.nb_list = QListWidget()
        self.nb_list.setObjectName("notebooks")
        self.nb_list.setItemDelegate(NotebookDelegate(self.nb_list))
        self.nb_list.setMouseTracking(True)
        self.nb_list.setFrameShape(QFrame.Shape.NoFrame)
        self.nb_list.setEditTriggers(QListWidget.EditTrigger.NoEditTriggers)
        self.nb_list.setDragDropMode(QListWidget.DragDropMode.InternalMove)
        self.nb_list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.nb_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.nb_list.customContextMenuRequested.connect(self._nb_menu)
        self.nb_list.itemActivated.connect(self._open_item)        # 雙擊 / Enter
        self.nb_list.itemChanged.connect(self._on_renamed)
        self.nb_list.model().rowsMoved.connect(self._on_reordered)
        left.body.addWidget(self.nb_list, 1)
        tip = QLabel("雙擊開啟（需要密碼）　F2 改名　拖曳排序")
        tip.setWordWrap(True)
        tip.setStyleSheet(f"color:{Colors.TEXT_MUTED}; font-size:12px; background:transparent;")
        left.body.addWidget(tip)
        row = QHBoxLayout()
        row.setSpacing(6)
        b_new = make_btn("＋ 新增", "primary")
        b_new.clicked.connect(self.new_notebook)
        b_ren = make_btn("改名", "ghost")
        b_ren.clicked.connect(self.rename_current)
        b_del = make_btn("刪除", "danger")
        b_del.clicked.connect(self.delete_current)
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
        self.view.lockRequested.connect(self.lock_all)
        self.view.toast.connect(self.toast)
        self.stack.addWidget(self.locked_page)
        self.stack.addWidget(self.view)
        lay.addWidget(self.stack, 1)

        # ── 底部提示列 ──
        self.status = self.statusBar()
        self.status.setStyleSheet(f"color:{Colors.ACCENT_DIM}; background:transparent; font-size:13px;")
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(lambda: self.status.clearMessage())

        QShortcut(QKeySequence("F2"), self.nb_list).activated.connect(self.rename_current)
        QShortcut(QKeySequence("Ctrl+L"), self).activated.connect(self.lock_all)

        self._restore_geometry()
        self.reload_notebooks()
        self._show_locked()
        QApplication.instance().installEventFilter(self)    # 點到清單以外的地方 -> 取消清單的點選高亮

    def eventFilter(self, obj, ev):
        """在主視窗裡按下滑鼠：不是點在某個筆記本上，就取消清單的「點選」高亮。
        只清選取、不動 currentItem，所以「改名 / 刪除」按鈕仍然知道要作用在哪一本；
        「開啟中」的粉紅框是另外畫的，不受影響。"""
        if ev.type() == QEvent.Type.MouseButtonPress and isinstance(obj, QWidget) and obj.window() is self:
            lst = self.nb_list
            if obj is lst.viewport():
                it = lst.itemAt(ev.position().toPoint())
                if it is None:
                    lst.clearSelection()
                elif not it.isSelected():
                    # Qt 的特例：目前項目被取消選取後，再點它自己不會重新選取，這裡明確選回來
                    lst.setCurrentItem(it)
            elif obj is not lst and not lst.isAncestorOf(obj):
                lst.clearSelection()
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

    def _show_locked(self):
        n = self.nb_list.count()
        self.locked_lab.setText("🔒\n\n雙擊左邊的筆記本，輸入密碼後打開" if n else
                                "還沒有任何筆記本\n\n按左下角「＋ 新增」建立第一本")
        self.stack.setCurrentIndex(0)

    # ───────── 筆記本清單 ─────────
    def reload_notebooks(self, select_id: str | None = None):
        self.nb_list.blockSignals(True)
        self.nb_list.clear()
        for nb in self.vault.notebooks():
            it = QListWidgetItem(nb["name"])
            it.setData(NB_ROLE, nb["id"])
            it.setData(COLOR_ROLE, notebook_color(nb))
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
            self.nb_list.addItem(it)
            if nb["id"] == (select_id or self._open_id):
                self.nb_list.setCurrentItem(it)
        self.nb_list.blockSignals(False)
        self._refresh_open_marks()
        self._apply_nb_filter()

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
        if self._open_id is None:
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
            self.nb_list.setCurrentItem(item)
            m.addAction("開啟（需要密碼）", lambda: self._open_item(item))
            m.addAction("改名  F2", self.rename_current)
            cur = item.data(COLOR_ROLE)
            sub = m.addMenu("變更顏色")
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
                act.triggered.connect(lambda _=False, c=ccode, it=item: self.set_color(it, c))
            m.addSeparator()
            m.addAction("刪除…", self.delete_current)
        m.exec(self.nb_list.viewport().mapToGlobal(pos))

    # ───────── 開啟 / 鎖定 ─────────
    def _need_auth(self) -> bool:
        grace = int(self.vault.get_setting("grace_minutes") or 0)
        return not (grace > 0 and self.vault.unlocked and time.time() - self._last_auth < grace * 60)

    def authenticate(self, title: str, message: str = "") -> bool:
        if not self._need_auth():
            return True
        dlg = AuthDialog(self.vault, title, message, self)
        ok = dlg.exec() == QDialog.DialogCode.Accepted and self.vault.unlocked
        if not self.vault.is_setup:          # 在「忘記密碼」裡選了清空重來
            self.restart_setup()
            return False
        if ok:
            self._last_auth = time.time()
        return ok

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
        self.stack.setCurrentIndex(1)
        self.nb_list.setCurrentItem(item)
        self._refresh_open_marks()

    def lock_all(self):
        self.view.clear()
        self.vault.lock()
        self._open_id = None
        self._last_auth = 0.0
        self._refresh_open_marks()
        self._show_locked()
        self.toast("已鎖定")

    def delete_current(self):
        it = self.nb_list.currentItem()
        if it is None:
            return
        nb_id, name = it.data(NB_ROLE), it.text()
        has = self.vault.has_content(nb_id)
        if has and not self.authenticate("刪除前驗證", f"要刪除「{name}」，請先輸入主密碼。"):
            return
        ok = QMessageBox.warning(
            self, "刪除筆記本",
            f"確定要刪除「{name}」嗎？\n" + ("裡面的網址與筆記會一起永久刪除，無法復原。" if has else ""),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel)
        if ok != QMessageBox.StandardButton.Yes:
            return
        if nb_id == self._open_id:
            self.view.nb_id = None       # 避免 clear() 的 flush 又把剛刪掉的檔案寫回去
            self.view.clear()
            self._open_id = None
        self.vault.delete_notebook(nb_id)
        self.reload_notebooks()          # 內含 _refresh_open_marks()
        self._show_locked()

    # ───────── 設定 / 重新設定 ─────────
    def open_settings(self):
        if not self.authenticate("設定", "請先輸入主密碼。"):
            return
        SettingsDialog(self.vault, vault_dir(), self).exec()

    def restart_setup(self):
        """資料被清空（或首次啟動）：重新走第一次設定流程。"""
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
    vault.lock()        # 建立後金鑰還在記憶體裡；先鎖起來，雙擊筆記本時才會要求輸入密碼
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
    _install_excepthook()
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(str(resource_path("icon.ico"))))
    app.setStyleSheet(stylesheet() + f"\nQMainWindow {{ background-color: {Colors.BG_BASE}; }}")
    styler = TitleBarStyler(app)       # 系統標題列配合深色主題（Windows 11）
    app.installEventFilter(styler)

    lock = QLockFile(str(vault_dir() / "app.lock"))   # 同一份資料只允許一個程式在寫，避免互相覆蓋
    if not lock.tryLock(200):
        QMessageBox.information(None, APP_TITLE, "NoteVault 已經開著了（看一下工作列）。")
        return 0

    vault = Vault(vault_dir())
    if not vault.is_setup and not run_first_time_setup(vault):
        return 0
    win = MainWindow(vault)
    win.show()
    code = app.exec()
    lock.unlock()
    return code


if __name__ == "__main__":
    sys.exit(main())
