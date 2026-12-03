"""桌面版雲端同步的介面層：背景同步控制器、登入 / 狀態對話框、衝突選擇、新電腦的「從雲端還原」。
同步演算法本身在 cloudsync.py（不依賴 Qt）；這裡只負責排程（防抖 / 每 5 分鐘 / 背景執行緒）與畫面。"""
from __future__ import annotations

import shutil
import tempfile
import threading
from pathlib import Path

from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (QApplication, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                             QMessageBox)

from notevault import cloudsync
from notevault.dialogs import PasswordEdit, _Base, _btn, _hint, _title, confirm
from notevault.profiles import DEFAULT_ID, ProfileRegistry
from notevault.theme import Colors
from notevault.vault import Vault

STATUS_TEXT = {"off": "未登入雲端", "saving": "同步中…", "saved": "已同步", "offline": "離線", "error": "同步錯誤",
               "mismatch": "雲端是不同的密碼庫", "needunlock": "待解鎖後合併"}
STATUS_COLOR = {"off": Colors.TEXT_MUTED, "saving": Colors.ACCENT, "saved": Colors.SUCCESS, "offline": Colors.AMBER,
                "error": Colors.DANGER, "mismatch": Colors.DANGER, "needunlock": Colors.AMBER}


class CloudController(QObject):
    """背景同步。vault 有任何寫入 → 防抖 1.5 秒後同步；另外每 5 分鐘同步一次（抓其他裝置的修改）。"""
    synced = pyqtSignal(str, str, object)       # 狀態, 說明, 這次被雲端改到的筆記本 id 集合
    _dirty = pyqtSignal()                        # vault 寫入時從任何執行緒發出，轉到介面執行緒排程

    def __init__(self, vault: Vault, data_dir: Path, parent=None):
        super().__init__(parent)
        self.vault = vault
        self.client = cloudsync.SupabaseClient(Path(data_dir) / "cloud.json")
        self.syncer = cloudsync.Syncer(vault, self.client, Path(data_dir) / "cloud_sync.json")
        self.status, self.text = ("off", "") if not self.client.signed_in else ("saved", "")
        self._thread: threading.Thread | None = None
        self._again = False
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.timeout.connect(self.sync_async)
        self._periodic = QTimer(self)
        self._periodic.timeout.connect(self.sync_async)
        self._periodic.start(5 * 60 * 1000)
        self._dirty.connect(lambda: self.request_sync(1500))
        vault.on_change = self._dirty.emit

    @property
    def enabled(self) -> bool:
        return self.client.signed_in

    def request_sync(self, delay_ms: int = 1500) -> None:
        if self.enabled:
            self._debounce.start(delay_ms)

    def sync_async(self) -> None:
        if not self.enabled:
            return
        if self._thread is not None and self._thread.is_alive():
            self._again = True
            return
        self._set("saving", "")

        def work():
            status, text = self.syncer.sync()
            changed = set(self.syncer.changed)
            self.synced.emit(status, text, changed)

        self._thread = threading.Thread(target=work, daemon=True, name="notevault-sync")
        self._thread.start()
        QTimer.singleShot(250, self._poll_again)

    def _poll_again(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            QTimer.singleShot(250, self._poll_again)
        elif self._again:
            self._again = False
            self.sync_async()

    def _set(self, status: str, text: str) -> None:
        self.status, self.text = status, text
        self.synced.emit(status, text, set())

    def sync_blocking(self) -> tuple[str, str]:
        """登入 / 還原後立即同步（會等網路；呼叫端自己顯示等待游標）。"""
        status, text = self.syncer.sync()
        self.status, self.text = status, text
        return status, text

    def sign_in(self, email: str, password: str) -> None:
        self.client.sign_in(email, password)
        self.syncer.reset()                       # 重新登入：所有本機檔案視為「待比對」

    def sign_up(self, email: str, password: str) -> None:
        self.client.sign_up(email, password)      # 要驗證信箱時會拋 ConfirmNeeded（此時還沒登入，不用 reset）
        self.syncer.reset()

    def sign_out(self) -> None:
        self.client.sign_out()
        self.syncer.reset()
        self._set("off", "")

    def shutdown(self, timeout: float = 4.0) -> None:
        """關閉程式前：把還沒上傳的修改送出（最多等幾秒，網路慢就放棄，下次開啟會補送）。"""
        self._debounce.stop()
        self._periodic.stop()
        if not self.enabled:
            return
        t = threading.Thread(target=self.syncer.sync, daemon=True)
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout)
            return
        t.start()
        t.join(timeout)


# ───────────────────────── 對話框 ─────────────────────────
class CloudLoginDialog(_Base):
    """登入雲端；allow_register=True 時多一個「註冊新帳號」切換（建立新的雲端帳號，用在例如公司電腦想用另一個獨立帳號）。"""

    def __init__(self, ctl: CloudController, parent=None, title: str = "登入雲端", allow_register: bool = True):
        super().__init__(parent, 460)
        self.ctl = ctl
        self.allow_register = allow_register
        self.register = False
        self.base_title = title
        self.setWindowTitle(title)
        self.title_lab = _title(title)
        self.lay.addWidget(self.title_lab)
        self.hint = _hint("")
        self.lay.addWidget(self.hint)
        self.form = QFormLayout()
        self.form.setSpacing(10)
        self.email = QLineEdit(ctl.client.email)
        self.email.setPlaceholderText("電子郵件")
        self.pw = PasswordEdit("雲端帳號密碼")
        self.pw2 = PasswordEdit("再輸入一次密碼")
        self.form.addRow("電子郵件", self.email)
        self.form.addRow("密碼", self.pw)
        self.form.addRow("確認密碼", self.pw2)
        self.lay.addLayout(self.form)
        self.lay.addWidget(self.err)
        row = QHBoxLayout()
        self.switch = _btn("", "ghost")
        self.switch.clicked.connect(lambda: self._set_mode(not self.register))
        self.switch.setVisible(allow_register)
        row.addWidget(self.switch)
        row.addStretch()
        cancel = _btn("取消")
        cancel.clicked.connect(self.reject)
        self.ok = _btn("登入", "primary")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self._go)
        self.pw.returnPressed.connect(self._go)
        self.pw2.returnPressed.connect(self._go)
        row.addWidget(cancel)
        row.addWidget(self.ok)
        self.lay.addLayout(row)
        self._set_mode(False)

    def _set_mode(self, register: bool):
        self.register = register and self.allow_register
        reg = self.register
        self.form.setRowVisible(self.pw2, reg)
        title = "註冊雲端帳號" if reg else self.base_title
        self.title_lab.setText(title)
        self.setWindowTitle(title)
        self.hint.setText(
            "建立一個新的「雲端帳號」（同一個 Supabase 專案）。這是雲端帳號的密碼，不是 NoteVault 的主密碼；"
            "新帳號的雲端是空的，資料與其他帳號完全隔開。若專案關閉了公開註冊，需要先到 Supabase 後台開啟，或直接在後台新增使用者。"
            if reg else
            "用 WealthMatrix / VaultMe 同一組 Supabase 帳號登入。這是「雲端帳號」的密碼，不是 NoteVault 的主密碼；"
            "雲端只會存加密後的資料，主密碼與金鑰不會離開這台電腦。")
        self.ok.setText("註冊並登入" if reg else "登入")
        self.switch.setText("← 已有帳號，改登入" if reg else "沒有帳號？註冊")
        self.show_error("")
        self.adjustSize()

    def _go(self):
        email, pw = self.email.text().strip(), self.pw.text()
        if not email or not pw:
            return self.show_error("請填寫電子郵件與密碼")
        if self.register:
            if "@" not in email:
                return self.show_error("電子郵件格式不正確")
            if len(pw) < 6:
                return self.show_error("密碼至少 6 個字元")
            if pw != self.pw2.text():
                return self.show_error("兩次輸入的密碼不一樣")
        self.ok.setEnabled(False)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            if self.register:
                self.ctl.sign_up(email, pw)
            else:
                self.ctl.sign_in(email, pw)
        except cloudsync.ConfirmNeeded:
            QApplication.restoreOverrideCursor()
            QMessageBox.information(self, "請先驗證信箱", f"已寄出驗證信到 {email}。\n\n點信裡的連結完成驗證後，回到這裡用同一組密碼登入。")
            self._set_mode(False)
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)       # 讓 finally 的 restore 成對
            return
        except cloudsync.SignupClosed:
            return self.show_error("這個雲端專案目前關閉了公開註冊。請先到 Supabase 後台 Authentication → Sign In / Providers，"
                                   "暫時開啟「Allow new users to sign up」，註冊完再關閉；或直接在後台 Users → Add user 新增。")
        except cloudsync.AuthError as e:
            return self.show_error(f"{'註冊' if self.register else '登入'}失敗：{e}")
        except cloudsync.OfflineError:
            return self.show_error("連不上網路，請稍後再試")
        except cloudsync.CloudError as e:
            return self.show_error(str(e))
        finally:
            QApplication.restoreOverrideCursor()
            self.ok.setEnabled(True)
        self.accept()


class _LoginProbe:
    """「新增帳號」用的暫時登入器：先在暫存資料夾登入 / 註冊，成功後才由 ProfileRegistry.adopt 把登入狀態放進帳號資料夾。
    介面與 CloudController 相同（給 CloudLoginDialog 用）。"""

    def __init__(self, tmp_dir: Path, **client_kw):
        self.client = cloudsync.SupabaseClient(Path(tmp_dir) / "cloud.json", **client_kw)

    def sign_in(self, email: str, password: str) -> None:
        self.client.sign_in(email, password)

    def sign_up(self, email: str, password: str) -> None:
        self.client.sign_up(email, password)


class AccountDialog(_Base):
    """切換帳號：列出這台電腦上的帳號（每個帳號各有獨立的筆記本），可切換、新增（登入或註冊）、移除本機資料。
    結果放在 self.chosen（要切換到的帳號 id；None = 沒有切換）。"""

    def __init__(self, registry: ProfileRegistry, parent=None, client_kw: dict | None = None):
        super().__init__(parent, 480)
        self.registry = registry
        self.client_kw = client_kw or {}                  # 測試用：指向假的 Supabase（url / key）
        self.chosen: str | None = None
        self.setWindowTitle("切換帳號")
        self.lay.addWidget(_title("切換帳號"))
        self.lay.addWidget(_hint("每個雲端帳號各有一份獨立的筆記本（各自的主密碼），彼此看不到對方的內容。"
                                 "切換後會重新開啟，並要求輸入該帳號的主密碼。"))
        self.listw = QListWidget()
        self.listw.setMinimumHeight(150)
        self.listw.itemDoubleClicked.connect(lambda *_: self._switch())
        self.lay.addWidget(self.listw)
        self.lay.addWidget(self.err)
        row = QHBoxLayout()
        self.b_add = _btn("＋ 新增帳號（登入／註冊）", "ghost")
        self.b_add.clicked.connect(self._add)
        self.b_rm = _btn("移除本機資料", "danger")
        self.b_rm.clicked.connect(self._remove)
        row.addWidget(self.b_add)
        row.addWidget(self.b_rm)
        row.addStretch()
        self.lay.addLayout(row)
        row2 = QHBoxLayout()
        row2.addStretch()
        close = _btn("關閉")
        close.clicked.connect(self.reject)
        self.b_switch = _btn("切換到選取的帳號", "primary")
        self.b_switch.setDefault(True)
        self.b_switch.clicked.connect(self._switch)
        row2.addWidget(close)
        row2.addWidget(self.b_switch)
        self.lay.addLayout(row2)
        self._fill(self.registry.active)

    def _fill(self, select_id: str | None = None):
        self.listw.clear()
        for p in self.registry.list():
            tags = []
            if p["active"]:
                tags.append("目前")
            if not p["has_vault"]:
                tags.append("尚無資料")
            if not p["signed_in"] and p["email"]:
                tags.append("已登出雲端")
            it = QListWidgetItem(("● " if p["active"] else "    ") + p["label"] + (f"　（{'、'.join(tags)}）" if tags else ""))
            it.setData(Qt.ItemDataRole.UserRole, p["id"])
            self.listw.addItem(it)
            if p["id"] == select_id:
                self.listw.setCurrentItem(it)

    def _selected(self) -> str | None:
        it = self.listw.currentItem()
        return None if it is None else it.data(Qt.ItemDataRole.UserRole)

    def _switch(self):
        pid = self._selected()
        if pid is None:
            return self.show_error("請先選一個帳號")
        if pid == self.registry.active:
            return self.show_error("目前就是這個帳號")
        self.chosen = pid
        self.accept()

    def _add(self):
        tmp = Path(tempfile.mkdtemp(prefix="nvacct_"))
        try:
            probe = _LoginProbe(tmp, **self.client_kw)
            if CloudLoginDialog(probe, self, "新增帳號：登入或註冊", allow_register=True).exec() != QDialog.DialogCode.Accepted:
                return
            pid = self.registry.adopt(probe.client)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        if pid == self.registry.active:
            QMessageBox.information(self, "切換帳號", "這個帳號就是目前使用中的帳號。")
            return self._fill(pid)
        self.chosen = pid
        self.accept()

    def _remove(self):
        pid = self._selected()
        if pid is None:
            return self.show_error("請先選一個帳號")
        if pid == DEFAULT_ID:
            return self.show_error("「預設」那份不能移除（要停用雲端請在「雲端同步」登出）")
        if pid == self.registry.active:
            return self.show_error("目前使用中的帳號不能移除，請先切換到別的帳號")
        label = self.registry.info(pid)["label"]
        if not confirm(self, "移除帳號的本機資料",
                       f"要把 {label} 在這台電腦上的筆記本資料刪除嗎？\n\n只刪除這台電腦上的那一份，雲端上的資料不受影響；之後可以再「新增帳號」登入並從雲端還原。",
                       "移除", danger=True):
            return
        self.registry.remove(pid)
        self._fill(self.registry.active)


class CloudDialog(_Base):
    """設定 → 雲端同步：登入 / 登出 / 立即同步 / 目前狀態。"""

    def __init__(self, ctl: CloudController, parent=None):
        super().__init__(parent, 480)
        self.ctl = ctl
        self.setWindowTitle("雲端同步")
        self.lay.addWidget(_title("雲端同步"))
        self.lay.addWidget(_hint("筆記本加密後同步到你的 Supabase 雲端：換電腦、電腦壞掉都救得回來，手機的 NoteVault 網頁版也看得到同一份。"
                                 "雲端只存密文；兩台同時修改時會自動合併，真的衝突的網址會保留成「【衝突備份】」，不會丟資料。"))
        self.state = QLabel()
        self.state.setWordWrap(True)
        self.lay.addWidget(self.state)
        self.row = QHBoxLayout()
        self.lay.addLayout(self.row)
        close = _btn("關閉", "primary")
        close.clicked.connect(self.accept)
        self.lay.addWidget(close)
        self._refresh()

    def _refresh(self):
        while self.row.count():
            w = self.row.takeAt(0).widget()
            if w:
                w.deleteLater()
        c = self.ctl
        if c.enabled:
            self.state.setText(f"已登入：<b>{c.client.email}</b><br>狀態：{STATUS_TEXT.get(c.status, c.status)}"
                               + (f"（{c.text}）" if c.text else ""))
            for text, slot in (("立即同步", self._sync), ("登出", self._out)):
                b = _btn(text)
                b.clicked.connect(slot)
                self.row.addWidget(b)
        else:
            self.state.setText("尚未登入雲端。")
            b = _btn("登入…", "primary")
            b.clicked.connect(self._in)
            self.row.addWidget(b)
        self.row.addStretch()

    def _in(self):
        if CloudLoginDialog(self.ctl, self).exec() == QDialog.DialogCode.Accepted:
            self._sync()

    def _sync(self):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.ctl.sync_blocking()
        finally:
            QApplication.restoreOverrideCursor()
        self.ctl.synced.emit(self.ctl.status, self.ctl.text, set(self.ctl.syncer.changed))
        self._refresh()

    def _out(self):
        if confirm(self, "登出雲端", "登出後這台不再同步（本機資料不會被刪除）。確定嗎？", "登出"):
            self.ctl.sign_out()
            self._refresh()


def resolve_mismatch(parent, ctl: CloudController) -> bool:
    """雲端和本機是不同的密碼庫：讓使用者選。回傳 True = 本機資料有被換掉（呼叫端要重新載入）。"""
    box = QMessageBox(QMessageBox.Icon.Warning, "雲端上是另一個密碼庫",
                      "雲端帳號裡已經有一個「不同的」NoteVault 密碼庫，和這台的不是同一個，所以沒有動任何資料。\n\n"
                      "• 改用雲端的：清除這台目前的筆記本，改下載雲端的（要用雲端那份的主密碼解鎖）\n"
                      "• 用這台覆蓋雲端：雲端現有的筆記本會被永久刪除\n"
                      "• 先不動：維持現狀，之後再處理", QMessageBox.StandardButton.NoButton, parent)
    use_cloud = box.addButton("改用雲端的", QMessageBox.ButtonRole.DestructiveRole)
    overwrite = box.addButton("用這台覆蓋雲端", QMessageBox.ButtonRole.DestructiveRole)
    later = box.addButton("先不動", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(later)
    box.setEscapeButton(later)
    box.exec()
    clicked = box.clickedButton()
    if clicked is use_cloud and confirm(parent, "改用雲端的密碼庫？", "這台目前的所有筆記本會被清除，換成雲端的。", "清除並下載", danger=True):
        ctl.syncer.use_cloud()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            ctl.sync_blocking()
        finally:
            QApplication.restoreOverrideCursor()
        return True
    if clicked is overwrite and confirm(parent, "用這台覆蓋雲端？",
                                        "雲端現有的筆記本會被永久刪除（其他裝置同步後也會被這台取代）。", "覆蓋雲端", danger=True):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            ctl.syncer.overwrite_cloud()
            ctl.sync_blocking()
        finally:
            QApplication.restoreOverrideCursor()
    return False


def first_launch_choice(vault: Vault, data_dir: Path, create_new, account: str = "") -> bool:
    """尚未設定密碼庫（新電腦）：問要「建立新的」還是「從雲端還原」。create_new() 是原本的第一次設定流程。
    回傳 True = 已經有可用的密碼庫（新建或還原），False = 使用者離開。"""
    while True:
        who = f"帳號 {account} 在" if account else ""
        box = QMessageBox(QMessageBox.Icon.Question, "歡迎使用 NoteVault",
                          f"{who}這台電腦還沒有 NoteVault 資料。\n\n如果你在別台電腦或手機已經用過，請選「從雲端還原」，不要建立新的。",
                          QMessageBox.StandardButton.NoButton)
        new = box.addButton("建立新的密碼庫", QMessageBox.ButtonRole.AcceptRole)
        restore = box.addButton("從雲端還原", QMessageBox.ButtonRole.ActionRole)
        quit_ = box.addButton("離開", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(new)
        box.exec()
        c = box.clickedButton()
        if c is new:
            return create_new()
        if c is quit_ or c is None:
            return False
        ctl = CloudController(vault, data_dir)
        if not ctl.client.signed_in and CloudLoginDialog(ctl, None, "從雲端還原：登入", allow_register=False).exec() != QDialog.DialogCode.Accepted:
            continue                                  # 已經登入（例如剛從「切換帳號」新增的帳號）就直接還原，不用再輸入一次
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            status, text = ctl.sync_blocking()
        finally:
            QApplication.restoreOverrideCursor()
        if vault.is_setup:
            vault.lock()
            return True
        QMessageBox.warning(None, "還原失敗", f"雲端上找不到 NoteVault 資料，或同步失敗。\n\n{text or STATUS_TEXT.get(status, status)}")
