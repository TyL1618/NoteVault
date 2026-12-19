"""對話框：第一次設定密碼、救援碼、驗證密碼、忘記密碼、網址編輯、批次貼上、設定。"""
from __future__ import annotations

import shutil
import time
from pathlib import Path

from PyQt6.QtCore import Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QGuiApplication, QIcon, QPixmap
from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QLabel,
                             QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSpinBox, QVBoxLayout,
                             QWidget)

from notevault import browser, itemtools, urltools
from notevault import widgets
from notevault.app_paths import resource_path
from notevault.settings import UI_SCALES, ui_scale
from notevault.theme import Colors, Fonts
from notevault.vault import MIN_PASSWORD_LEN, BadRecoveryKey, Vault, VaultError, WrongPassword


def _btn(text: str, cls: str = "", tip: str = "") -> QPushButton:
    b = QPushButton(text)
    if cls:
        b.setProperty("cls", cls)
    if tip:
        b.setToolTip(tip)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def _title(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setStyleSheet("font-size:20px; font-weight:bold; background:transparent;")
    return lab


def _hint(text: str, color: str = Colors.TEXT_SECONDARY) -> QLabel:
    lab = QLabel(text)
    lab.setWordWrap(True)
    lab.setStyleSheet(f"color:{color}; font-size:13px; background:transparent;")
    return lab


def confirm(parent, title: str, text: str, ok_text: str = "確定", cancel_text: str = "取消", danger: bool = False) -> bool:
    """中文按鈕的確認框；預設停在「取消」，避免手滑按 Enter 就刪掉。"""
    box = QMessageBox(QMessageBox.Icon.Warning if danger else QMessageBox.Icon.Question, title, text,
                      QMessageBox.StandardButton.NoButton, parent)
    ok = box.addButton(ok_text, QMessageBox.ButtonRole.AcceptRole)
    cancel = box.addButton(cancel_text, QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(cancel)
    box.setEscapeButton(cancel)
    box.exec()
    return box.clickedButton() is ok


class PasswordEdit(QWidget):
    """密碼輸入框 + 顯示/隱藏按鈕。"""

    def __init__(self, placeholder: str = "", parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.edit = QLineEdit()
        self.edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit.setPlaceholderText(placeholder)
        self.toggle = _btn("顯示", "ghost")
        self.toggle.setCheckable(True)
        self.toggle.setFixedWidth(64)
        self.toggle.toggled.connect(self._on_toggle)
        lay.addWidget(self.edit, 1)
        lay.addWidget(self.toggle)
        self.returnPressed = self.edit.returnPressed

    def _on_toggle(self, on: bool):
        self.edit.setEchoMode(QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password)
        self.toggle.setText("隱藏" if on else "顯示")

    def text(self) -> str:
        return self.edit.text()

    def setText(self, t: str):
        self.edit.setText(t)

    def setFocus(self, *a):
        self.edit.setFocus(*a)


class _Base(QDialog):
    def __init__(self, parent=None, width=460):
        super().__init__(parent)
        self.setMinimumWidth(width)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(26, 22, 26, 20)
        self.lay.setSpacing(12)
        self.err = QLabel("")
        self.err.setWordWrap(True)
        self.err.setStyleSheet(f"color:{Colors.DANGER}; font-size:13px; background:transparent;")
        self.err.hide()

    def show_error(self, msg: str):
        self.err.setText(msg)
        self.err.setVisible(bool(msg))


# ───────────────────────── 救援碼 ─────────────────────────
class RecoveryKeyDialog(_Base):
    """顯示救援碼（只在建立 / 重新產生時顯示一次）。一定要勾「我已保存」才能關。"""

    def __init__(self, key: str, parent=None, first_time: bool = True):
        super().__init__(parent, 520)
        self.key = key
        self.setWindowTitle("救援碼")
        self.lay.addWidget(_title("請保存你的救援碼"))
        self.lay.addWidget(_hint(
            "萬一忘記主密碼，只有這組救援碼能救回資料。它只會顯示這一次，程式裡不會再存明碼。\n"
            "建議：抄在紙上收好，或貼到只有你看得到的地方（例如密碼管理器、自己信箱的草稿）。\n"
            "不要跟筆記本放在同一台電腦的同一個資料夾。", Colors.TEXT_SECONDARY))
        box = QLabel(key)
        box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.setStyleSheet(f"font-family:{Fonts.MONO}; font-size:22px; font-weight:bold; color:{Colors.ACCENT};"
                          f"background:{Colors.BG_DARKER}; border:1px solid {Colors.ACCENT_DARK};"
                          "border-radius:8px; padding:16px 8px;")
        self.lay.addWidget(box)
        row = QHBoxLayout()
        copy = _btn("複製")
        copy.clicked.connect(self._copy)
        save = _btn("另存成文字檔…")
        save.clicked.connect(self._save)
        row.addWidget(copy)
        row.addWidget(save)
        row.addStretch()
        self.lay.addLayout(row)
        self.ok_chk = QCheckBox("我已經把救援碼保存好了")
        self.lay.addWidget(self.ok_chk)
        self.done = _btn("完成", "primary")
        self.done.setEnabled(False)
        self.ok_chk.toggled.connect(self.done.setEnabled)
        self.done.clicked.connect(self.accept)
        self.lay.addWidget(self.done)

    def _copy(self):
        QGuiApplication.clipboard().setText(self.key)

    def _save(self):
        path, _ = QFileDialog.getSaveFileName(self, "另存救援碼", "NoteVault-救援碼.txt", "文字檔 (*.txt)")
        if path:
            Path(path).write_text(
                f"NoteVault 救援碼（{time.strftime('%Y-%m-%d')}）\n{self.key}\n\n"
                "忘記主密碼時，在解鎖視窗按「忘記密碼？」輸入這組救援碼即可重設。請妥善保管。\n", encoding="utf-8")

    def reject(self):  # 沒勾「已保存」不准用 Esc 關掉
        if self.done.isEnabled():
            super().reject()


# ───────────────────────── 第一次設定 ─────────────────────────
class SetupDialog(_Base):
    def __init__(self, vault: Vault, parent=None):
        super().__init__(parent, 480)
        self.vault = vault
        self.setWindowTitle("第一次使用：設定主密碼")
        self.lay.addWidget(_title("設定主密碼"))
        self.lay.addWidget(_hint(
            "開啟筆記本時需要輸入這組密碼，筆記本內容（網址、帳號、密碼、筆記）會用它加密。\n"
            "接下來會給你一組「救援碼」，忘記密碼時靠它救回。"))
        form = QFormLayout()
        form.setSpacing(10)
        self.p1 = PasswordEdit(f"至少 {MIN_PASSWORD_LEN} 個字元")
        self.p2 = PasswordEdit("再輸入一次")
        form.addRow("主密碼", self.p1)
        form.addRow("確認密碼", self.p2)
        self.lay.addLayout(form)
        self.lay.addWidget(self.err)
        row = QHBoxLayout()
        row.addStretch()
        cancel = _btn("離開程式", "ghost")
        cancel.clicked.connect(self.reject)
        self.go = _btn("建立", "primary")
        self.go.clicked.connect(self._submit)
        row.addWidget(cancel)
        row.addWidget(self.go)
        self.lay.addLayout(row)
        self.p1.returnPressed.connect(self.p2.setFocus)
        self.p2.returnPressed.connect(self._submit)
        self.p1.setFocus()

    def _submit(self):
        a, b = self.p1.text(), self.p2.text()
        if len(a) < MIN_PASSWORD_LEN:
            return self.show_error(f"密碼至少 {MIN_PASSWORD_LEN} 個字元")
        if a != b:
            return self.show_error("兩次輸入的密碼不一樣")
        try:
            key = self.vault.create(a)
        except VaultError as e:
            return self.show_error(str(e))
        RecoveryKeyDialog(key, self).exec()
        self.accept()


# ───────────────────────── 驗證密碼 ─────────────────────────
class AuthDialog(_Base):
    """要求輸入主密碼。成功後 vault 處於解鎖狀態。"""

    def __init__(self, vault: Vault, title: str = "輸入密碼", message: str = "", parent=None):
        super().__init__(parent, 420)
        self.vault = vault
        self.setWindowTitle("驗證")
        self.lay.addWidget(_title(title))
        if message:
            self.lay.addWidget(_hint(message))
        self.pw = PasswordEdit("主密碼")
        self.lay.addWidget(self.pw)
        self.lay.addWidget(self.err)
        row = QHBoxLayout()
        forgot = _btn("忘記密碼？", "link")
        forgot.clicked.connect(self._forgot)
        row.addWidget(forgot)
        row.addStretch()
        cancel = _btn("取消", "ghost")
        cancel.clicked.connect(self.reject)
        self.go = _btn("解鎖", "primary")
        self.go.clicked.connect(self._submit)
        row.addWidget(cancel)
        row.addWidget(self.go)
        self.lay.addLayout(row)
        self.pw.returnPressed.connect(self._submit)
        self.pw.setFocus()

    def _submit(self):
        self.go.setEnabled(False)
        self.go.setText("驗證中…")
        QGuiApplication.processEvents()
        try:
            self.vault.unlock(self.pw.text())
        except WrongPassword:
            self.go.setEnabled(True)
            self.go.setText("解鎖")
            self.pw.setText("")
            self.pw.setFocus()
            return self.show_error("密碼錯誤")
        self.accept()

    def _forgot(self):
        dlg = ForgotDialog(self.vault, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.accept()          # 用救援碼重設後 vault 已解鎖
        elif not self.vault.is_setup:
            self.reject()          # 清空重來後沒有 vault 了


class LockPage(QWidget):
    """整個主畫面的「鎖定畫面」：解鎖前蓋住筆記本清單與內容（不是彈出視窗，沒有「取消」可以繞過）。
    只能：輸入主密碼解鎖、用救援碼重設、離開程式。"""
    unlocked = pyqtSignal()
    quitRequested = pyqtSignal()
    wiped = pyqtSignal()           # 在「忘記密碼」裡選了清空重來 → 沒有密碼庫了

    def __init__(self, vault: Vault, parent=None):
        super().__init__(parent)
        self.vault = vault
        self.setObjectName("lockpage")
        self.setStyleSheet(f"#lockpage {{ background-color: {Colors.BG_BASE}; }}")
        outer = QVBoxLayout(self)
        outer.addStretch(2)
        box = QVBoxLayout()
        box.setSpacing(12)
        row_c = QHBoxLayout()
        row_c.addStretch()
        inner = QWidget()
        inner.setFixedWidth(380)
        inner.setLayout(box)
        row_c.addWidget(inner)
        row_c.addStretch()
        outer.addLayout(row_c)
        outer.addStretch(3)

        logo = QLabel()
        logo.setPixmap(QIcon(str(resource_path("icon.ico"))).pixmap(84, 84))
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo.setStyleSheet("background:transparent;")
        box.addWidget(logo)
        title = QLabel("NoteVault 已鎖定")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("font-size:22px; font-weight:bold; background:transparent;")
        box.addWidget(title)
        hint = _hint("輸入主密碼解鎖。解鎖前看不到任何筆記本。", Colors.TEXT_MUTED)
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(hint)
        self.pw = PasswordEdit("主密碼")
        box.addWidget(self.pw)
        self.err = QLabel("")
        self.err.setWordWrap(True)
        self.err.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.err.setStyleSheet(f"color:{Colors.DANGER}; font-size:13px; background:transparent;")
        box.addWidget(self.err)
        self.go = _btn("解鎖", "primary")
        self.go.setDefault(True)
        self.go.clicked.connect(self._submit)
        box.addWidget(self.go)
        row = QHBoxLayout()
        forgot = _btn("忘記密碼？", "link")
        forgot.clicked.connect(self._forgot)
        quit_ = _btn("離開程式", "ghost")
        quit_.clicked.connect(self.quitRequested)
        row.addWidget(forgot)
        row.addStretch()
        row.addWidget(quit_)
        box.addLayout(row)
        self.pw.returnPressed.connect(self._submit)

    def reset(self):
        self.pw.setText("")
        self.err.setText("")
        self.go.setEnabled(True)
        self.go.setText("解鎖")
        self.pw.setFocus()

    def _submit(self):
        if not self.pw.text():
            return
        self.go.setEnabled(False)
        self.go.setText("驗證中…")
        self.go.repaint()                    # 只重畫按鈕（scrypt 會卡住介面一下）；不用 processEvents，免得連帶處理別的事件、重入
        try:
            self.vault.unlock(self.pw.text())
        except WrongPassword:
            self.reset()
            self.err.setText("密碼錯誤")
            return
        self.pw.setText("")
        self.unlocked.emit()

    def _forgot(self):
        dlg = ForgotDialog(self.vault, self)
        if dlg.exec() == QDialog.DialogCode.Accepted and self.vault.unlocked:
            self.pw.setText("")
            self.unlocked.emit()                 # 用救援碼重設後 vault 已解鎖
        elif not self.vault.is_setup:
            self.wiped.emit()


class ForgotDialog(_Base):
    def __init__(self, vault: Vault, parent=None):
        super().__init__(parent, 500)
        self.vault = vault
        self.setWindowTitle("忘記密碼")
        self.lay.addWidget(_title("用救援碼重設密碼"))
        self.lay.addWidget(_hint("輸入第一次設定時拿到的救援碼（大小寫、橫線都不用管），再設定一組新的主密碼。資料不會遺失。"))
        form = QFormLayout()
        form.setSpacing(10)
        self.rec = QLineEdit()
        self.rec.setPlaceholderText("XXXX-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX")
        self.rec.setStyleSheet(f"font-family:{Fonts.MONO};")
        self.p1 = PasswordEdit(f"新密碼（至少 {MIN_PASSWORD_LEN} 個字元）")
        self.p2 = PasswordEdit("再輸入一次")
        form.addRow("救援碼", self.rec)
        form.addRow("新主密碼", self.p1)
        form.addRow("確認", self.p2)
        self.lay.addLayout(form)
        self.lay.addWidget(self.err)
        row = QHBoxLayout()
        wipe = _btn("救援碼也不見了…", "link")
        wipe.clicked.connect(self._wipe)
        row.addWidget(wipe)
        row.addStretch()
        cancel = _btn("取消", "ghost")
        cancel.clicked.connect(self.reject)
        self.go = _btn("重設密碼", "primary")
        self.go.clicked.connect(self._submit)
        row.addWidget(cancel)
        row.addWidget(self.go)
        self.lay.addLayout(row)
        self.rec.setFocus()

    def _submit(self):
        if self.p1.text() != self.p2.text():
            return self.show_error("兩次輸入的新密碼不一樣")
        if len(self.p1.text()) < MIN_PASSWORD_LEN:
            return self.show_error(f"密碼至少 {MIN_PASSWORD_LEN} 個字元")
        self.go.setEnabled(False)
        QGuiApplication.processEvents()
        try:
            self.vault.reset_password_with_recovery(self.rec.text(), self.p1.text())
        except BadRecoveryKey as e:
            self.go.setEnabled(True)
            return self.show_error(str(e))
        except VaultError as e:
            self.go.setEnabled(True)
            return self.show_error(str(e))
        QMessageBox.information(self, "完成", "密碼已重設，已為你解鎖。")
        self.accept()

    def _wipe(self):
        ok = QMessageBox.warning(
            self, "清空重來",
            "密碼和救援碼都沒了，資料是用它們加密的，任何人（包含我）都無法解開。\n\n"
            "唯一的辦法是「清空重來」：刪除所有筆記本與內容，回到第一次使用的狀態。\n"
            "這個動作無法復原。要繼續嗎？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel)
        if ok != QMessageBox.StandardButton.Yes:
            return
        self.vault.wipe_everything()
        self.reject()


# ───────────────────────── 網址編輯 ─────────────────────────
class EntryDialog(_Base):
    def __init__(self, entry: dict | None = None, parent=None):
        super().__init__(parent, 520)
        self.setWindowTitle("編輯網址" if entry else "新增網址")
        e = entry or {}
        self.lay.addWidget(_title("編輯網址" if entry else "新增網址"))
        self.url = QLineEdit(e.get("url", ""))
        self.url.setPlaceholderText("https://example.com  （可省略 https://）")
        self.memo = QPlainTextEdit(e.get("memo", ""))
        self.memo.setPlaceholderText("這個網址是做什麼用的？（選填）")
        self.memo.setFixedHeight(80)
        self.user = QLineEdit(e.get("user", ""))
        self.user.setPlaceholderText("帳號（選填）")
        self.pw = PasswordEdit("密碼（選填）")
        self.pw.setText(e.get("pw", ""))
        form = QFormLayout()
        form.setSpacing(10)
        form.addRow("網址", self.url)
        form.addRow("備註", self.memo)
        form.addRow("帳號", self.user)
        form.addRow("密碼", self.pw)

        # 自訂縮圖：網路抓不到預覽時，自己貼上截圖或選一張圖
        self._thumb = e.get("thumb", "")
        self.thumb_prev = QLabel()
        self.thumb_prev.setFixedSize(176, 110)
        self.thumb_prev.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb_prev.setStyleSheet(f"background:{Colors.BG_DARKER}; border:1px solid {Colors.BORDER};"
                                      f"border-radius:8px; color:{Colors.TEXT_MUTED}; font-size:12px;")
        tcol = QVBoxLayout()
        tcol.setSpacing(6)
        b_paste = _btn("貼上截圖", "", "先按 Win+Shift+S 框選螢幕，再回來按這個")
        b_paste.clicked.connect(lambda: self._set_thumb("paste"))
        b_file = _btn("選擇圖片檔…")
        b_file.clicked.connect(lambda: self._set_thumb("file"))
        b_clear = _btn("移除", "ghost")
        b_clear.clicked.connect(lambda: self._set_thumb("clear"))
        for b in (b_paste, b_file, b_clear):
            tcol.addWidget(b)
        tcol.addStretch()
        trow = QHBoxLayout()
        trow.addWidget(self.thumb_prev)
        trow.addLayout(tcol)
        trow.addStretch()
        form.addRow("縮圖", trow)
        self._update_thumb_prev()
        self.lay.addLayout(form)
        self.lay.addWidget(_hint("縮圖選填：沒設的話會自動用網站抓到的。截圖流程：Win+Shift+S 框選 → 回到這裡按「貼上截圖」。"))
        self.lay.addWidget(self.err)
        row = QHBoxLayout()
        row.addStretch()
        cancel = _btn("取消", "ghost")
        cancel.clicked.connect(self.reject)
        ok = _btn("儲存", "primary")
        ok.clicked.connect(self._submit)
        row.addWidget(cancel)
        row.addWidget(ok)
        self.lay.addLayout(row)
        self.url.setFocus()
        self.url.returnPressed.connect(self._submit)

    def _update_thumb_prev(self):
        pm = widgets.pixmap_from_b64(self._thumb)
        if pm is None:
            self.thumb_prev.setPixmap(QPixmap())
            self.thumb_prev.setText("沒有自訂縮圖")
        else:
            self.thumb_prev.setPixmap(pm.scaled(172, 106, Qt.AspectRatioMode.KeepAspectRatio,
                                                Qt.TransformationMode.SmoothTransformation))

    def _set_thumb(self, kind: str):
        if kind == "clear":
            self._thumb = ""
        else:
            if kind == "paste":
                img = widgets.clipboard_image()
                if img is None:
                    return self.show_error("剪貼簿裡沒有圖片：先按 Win+Shift+S 框選截圖，再按這個")
            else:
                path, _ = QFileDialog.getOpenFileName(self, "選擇縮圖", "", widgets.IMAGE_FILTER)
                if not path:
                    return
                img = widgets.load_image_file(path)
                if img is None:
                    return self.show_error("讀不了這個圖片檔")
            b64 = widgets.make_thumb_b64(img)
            if not b64:
                return self.show_error("圖片處理失敗")
            self._thumb = b64
        self.show_error("")
        self._update_thumb_prev()

    def _submit(self):
        if not self.url.text().strip():
            return self.show_error("請輸入網址")
        self.accept()

    def result_data(self) -> dict:
        return {"url": self.url.text().strip(), "memo": self.memo.toPlainText().strip(),
                "user": self.user.text().strip(), "pw": self.pw.text(), "thumb": self._thumb}


class BulkDialog(_Base):
    """一次貼上很多網址（一行一個，網址旁邊的文字當備註），方便把舊記事本的東西搬進來。"""

    def __init__(self, parent=None):
        super().__init__(parent, 560)
        self.setWindowTitle("批次貼上網址")
        self.lay.addWidget(_title("批次貼上網址"))
        self.lay.addWidget(_hint("一行一個網址；網址旁邊的文字會變成備註。例如：\n"
                                 "https://github.com  程式碼倉庫\n公司後台 https://admin.example.com"))
        self.text = QPlainTextEdit()
        self.text.setMinimumHeight(220)
        self.lay.addWidget(self.text)
        self.count = _hint("")
        self.lay.addWidget(self.count)
        self.text.textChanged.connect(self._update)
        row = QHBoxLayout()
        row.addStretch()
        cancel = _btn("取消", "ghost")
        cancel.clicked.connect(self.reject)
        self.ok = _btn("加入", "primary")
        self.ok.clicked.connect(self.accept)
        self.ok.setEnabled(False)
        row.addWidget(cancel)
        row.addWidget(self.ok)
        self.lay.addLayout(row)
        self.text.setFocus()

    def _update(self):
        n = len(urltools.parse_bulk(self.text.toPlainText()))
        self.count.setText(f"偵測到 {n} 個網址")
        self.ok.setEnabled(n > 0)

    def items(self) -> list[tuple[str, str]]:
        return urltools.parse_bulk(self.text.toPlainText())


class ChecklistImportDialog(_Base):
    """把手機筆記 / 舊記事本整篇貼進清單：分組標題、行尾 ✓（已完成）、✓ 後面的評分都會自動解析。"""

    def __init__(self, existing: list[dict], parent=None):
        super().__init__(parent, 600)
        self._existing = existing
        self.setWindowTitle("批次貼上清單")
        self.lay.addWidget(_title("批次貼上清單"))
        self.lay.addWidget(_hint("整篇貼進來就好，一行一個項目。會自動辨識：\n"
                                 "・***影集*** 這類標題 → 分組；=====  分隔線會略過\n"
                                 "・行尾的 ✓ → 已完成；✓ 後面的數字 → 評分（例如：沙丘1　✓ 8.3）\n"
                                 "・已經有的項目會略過，不會重複加入"))
        self.songs = QCheckBox("歌曲模式：歌名後面的音名（A4、#A4、C5）當成最高音；✓ 不算已完成")
        self.songs.setChecked(any(e.get("pitch") for e in existing))
        self.songs.toggled.connect(lambda _: self._update())
        self.lay.addWidget(self.songs)
        self.text = QPlainTextEdit()
        self.text.setMinimumHeight(260)
        self.lay.addWidget(self.text)
        self.count = _hint("")
        self.lay.addWidget(self.count)
        self.text.textChanged.connect(self._update)
        row = QHBoxLayout()
        row.addStretch()
        cancel = _btn("取消", "ghost")
        cancel.clicked.connect(self.reject)
        self.ok = _btn("加入", "primary")
        self.ok.clicked.connect(self.accept)
        self.ok.setEnabled(False)
        row.addWidget(cancel)
        row.addWidget(self.ok)
        self.lay.addLayout(row)
        self.text.setFocus()

    def parsed(self) -> list[dict]:
        return itemtools.parse_import(self.text.toPlainText(), songs=self.songs.isChecked())

    def _update(self):
        parsed = self.parsed()
        new, dup = itemtools.build_import(parsed, self._existing)
        groups = {p["group"] for p in parsed if p["group"]}
        done = sum(1 for p in new if p["done"])
        msg = f"偵測到 {len(parsed)} 個項目"
        if groups:
            msg += f"、{len(groups)} 個分組"
        msg += f"；將加入 {len(new)} 個（其中 {done} 個已完成）"
        if dup:
            msg += f"，{dup} 個已存在會略過"
        pitched = sum(1 for p in parsed if p.get("pitch"))
        if pitched:
            msg += f"；偵測到 {pitched} 個最高音（歌名相同的既有歌曲會自動補上）"
        self.count.setText(msg)
        self.ok.setEnabled(bool(new) or (pitched > 0 and dup > 0))


# ───────────────────────── 設定 ─────────────────────────
class ChangePasswordDialog(_Base):
    def __init__(self, vault: Vault, parent=None):
        super().__init__(parent, 460)
        self.vault = vault
        self.setWindowTitle("變更主密碼")
        self.lay.addWidget(_title("變更主密碼"))
        form = QFormLayout()
        form.setSpacing(10)
        self.old = PasswordEdit("目前的主密碼")
        self.p1 = PasswordEdit(f"新密碼（至少 {MIN_PASSWORD_LEN} 個字元）")
        self.p2 = PasswordEdit("再輸入一次")
        form.addRow("目前密碼", self.old)
        form.addRow("新密碼", self.p1)
        form.addRow("確認", self.p2)
        self.lay.addLayout(form)
        self.lay.addWidget(self.err)
        row = QHBoxLayout()
        row.addStretch()
        cancel = _btn("取消", "ghost")
        cancel.clicked.connect(self.reject)
        self.go = _btn("變更", "primary")
        self.go.clicked.connect(self._submit)
        row.addWidget(cancel)
        row.addWidget(self.go)
        self.lay.addLayout(row)
        self.old.setFocus()

    def _submit(self):
        if self.p1.text() != self.p2.text():
            return self.show_error("兩次輸入的新密碼不一樣")
        try:
            self.vault.change_password(self.old.text(), self.p1.text())
        except WrongPassword:
            return self.show_error("目前的密碼錯誤")
        except VaultError as e:
            return self.show_error(str(e))
        QMessageBox.information(self, "完成", "主密碼已變更。救援碼不受影響，仍然有效。")
        self.accept()


class HiddenDialog(_Base):
    """隱藏筆記本的管理：每本一列，眼睛按鈕切換「顯示 / 隱藏」；另有「暫時顯示隱藏的筆記本」（鎖定或關閉程式後自動恢復）。
    被隱藏的筆記本不會出現在清單 / 行程表（連名稱都看不到）；旗標跟名稱一樣會同步，手機版也跟著隱藏。
    注意：這是畫面上的遮蔽，名稱仍以明文存在 vault.json（內容才是加密的）。"""

    def __init__(self, vault: Vault, parent=None):
        super().__init__(parent, 460)
        self.vault = vault
        self.changed = False
        self.setWindowTitle("隱藏筆記本")
        self.lay.addWidget(_title("隱藏筆記本"))
        self.lay.addWidget(_hint("被隱藏的筆記本不會出現在清單與行程表裡，連名稱都看不到（手機版也一樣）。\n"
                                 "按眼睛切換：👁 = 顯示在清單，🙈 = 隱藏。也可以在清單上選取（可多本）→ 按右鍵 →「隱藏」。"))
        self.rows: dict[str, QPushButton] = {}
        box = QWidget()
        col = QVBoxLayout(box)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(6)
        nbs = vault.notebooks(include_hidden=True)
        for nb in nbs:
            row = QHBoxLayout()
            name = QLabel(nb["name"])
            name.setStyleSheet("background:transparent; font-size:14px;")
            eye = QPushButton()
            eye.setCheckable(True)
            eye.setCursor(Qt.CursorShape.PointingHandCursor)
            eye.setMinimumWidth(96)
            eye.setChecked(bool(nb.get("hidden")))
            eye.clicked.connect(lambda _=False, i=nb["id"], b=eye: self._toggle(i, b))
            self._style(eye)
            self.rows[nb["id"]] = eye
            row.addWidget(name, 1)
            row.addWidget(eye)
            col.addLayout(row)
        if not nbs:
            col.addWidget(_hint("還沒有任何筆記本。", Colors.TEXT_MUTED))
        col.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setMinimumHeight(min(260, 40 + 38 * len(nbs)))
        scroll.setWidget(box)
        self.lay.addWidget(scroll, 1)

        self.reveal = QCheckBox("暫時顯示隱藏的筆記本（鎖定或關閉程式後自動恢復隱藏）")
        self.reveal.setChecked(vault.show_hidden)
        self.reveal.toggled.connect(self._on_reveal)
        self.lay.addWidget(self.reveal)
        row = QHBoxLayout()
        row.addStretch()
        ok = _btn("完成", "primary")
        ok.clicked.connect(self.accept)
        row.addWidget(ok)
        self.lay.addLayout(row)

    @staticmethod
    def _style(eye: QPushButton):
        hidden = eye.isChecked()
        eye.setText("🙈 已隱藏" if hidden else "👁 顯示中")
        eye.setToolTip("按一下" + ("取消隱藏" if hidden else "隱藏"))
        eye.setStyleSheet(f"QPushButton {{ padding:5px 10px; border-radius:6px; border:1px solid "
                          f"{Colors.AMBER if hidden else Colors.BORDER_BRIGHT};"
                          f"color:{Colors.AMBER if hidden else Colors.TEXT_PRIMARY}; background:transparent; }}")

    def _toggle(self, nb_id: str, eye: QPushButton):
        self.vault.set_notebooks_hidden([nb_id], eye.isChecked())
        self._style(eye)
        self.changed = True

    def _on_reveal(self, on: bool):
        self.vault.show_hidden = bool(on)
        self.changed = True


class SettingsDialog(_Base):
    def __init__(self, vault: Vault, data_dir: Path, parent=None, cloud=None, app_settings: dict | None = None,
                 hidden_cb=None):
        super().__init__(parent, 500)
        self.vault = vault
        self.hidden_cb = hidden_cb                        # 開「隱藏筆記本」管理（主視窗提供：會先強制再輸入一次主密碼）；None = 不顯示
        self.data_dir = data_dir
        self.cloud = cloud
        self.app_settings = app_settings                  # 這台電腦的設定（config.json）；None = 不顯示瀏覽器選項
        self.setWindowTitle("設定")
        self.lay.addWidget(_title("設定"))

        self.stay = QCheckBox("啟動程式時輸入一次主密碼，到關閉程式或按「鎖定」前不再詢問")
        self.stay.setChecked(bool(vault.get_setting("stay_unlocked")))
        self.lay.addWidget(self.stay)
        self.grace = QSpinBox()
        self.grace.setRange(0, 120)
        self.grace.setSuffix(" 分鐘")
        self.grace.setValue(int(vault.get_setting("grace_minutes") or 0))
        self.grace.setEnabled(not self.stay.isChecked())
        self.stay.toggled.connect(lambda on: self.grace.setEnabled(not on))
        self.lay.addWidget(QLabel("（關閉上面那個選項時）解鎖後免再輸入密碼的時間"))
        self.lay.addWidget(self.grace)
        self.lay.addWidget(_hint("0 = 每次開啟筆記本都要輸入密碼（最安全）。設成 5 就是 5 分鐘內再開別本不用重打。"))

        self.browser_box = None
        self.scale_group = None
        if app_settings is not None:
            self.lay.addSpacing(6)
            self.lay.addWidget(QLabel("介面大小（字體、按鈕、間距一起放大）"))
            self._scale0 = ui_scale(app_settings)
            self.scale_group = QButtonGroup(self)
            self.scale_group.setExclusive(True)
            srow = QHBoxLayout()
            for sc in UI_SCALES:
                b = _btn(f"{round(sc * 100)}%", "chip")
                b.setCheckable(True)
                b.setChecked(abs(sc - self._scale0) < 0.01)
                b.setProperty("scale", sc)
                self.scale_group.addButton(b)
                srow.addWidget(b)
            srow.addStretch()
            self.lay.addLayout(srow)
            self.lay.addWidget(_hint("只影響這台電腦。選好按「完成」，重新啟動 NoteVault 後生效。"
                                     "螢幕不夠寬時，太大的倍率會讓版面變擠。"))
        if app_settings is not None:
            self.lay.addSpacing(6)
            self.lay.addWidget(QLabel("開啟網站（雙擊 / 右鍵）使用的瀏覽器"))
            dflt = browser.default_browser()
            self.browser_box = QComboBox()
            self.browser_box.addItem(f"跟隨系統預設（目前：{dflt.name if dflt else '未偵測到'}）", "")
            have = browser.installed(dflt)
            for exe_name, b in have:
                self.browser_box.addItem(b.name, exe_name)
            saved = str(app_settings.get("browser") or "").lower()
            if saved and all(saved != e for e, _ in have):          # 之前選的瀏覽器現在找不到：仍列出來，才不會默默被改掉
                self.browser_box.addItem(f"{browser.browser_for_exe(saved).name}（找不到）", saved)
            self.browser_box.setCurrentIndex(max(0, self.browser_box.findData(saved)))
            self.lay.addWidget(self.browser_box)
            self.lay.addWidget(_hint("只影響這台電腦。無痕開啟也會用這裡選的瀏覽器（Chrome / Edge / Firefox / Brave 都支援）。"))

        self.lay.addSpacing(6)
        items = [("變更主密碼…", self._change_pw), ("重新產生救援碼…", self._new_recovery)]
        if hidden_cb is not None:
            items.append(("隱藏筆記本…（選哪些筆記本不顯示在清單上）", self._hidden))
        if cloud is not None:
            items.append(("雲端同步…（換電腦 / 電腦壞掉也救得回來，手機也能用）", self._cloud))
        items += [("備份資料到…（把加密檔複製成一個資料夾）", self._backup), ("開啟資料資料夾", self._open_dir)]
        for text, slot in items:
            b = _btn(text)
            b.clicked.connect(slot)
            self.lay.addWidget(b)
        self.lay.addWidget(_hint(f"資料位置：{data_dir}", Colors.TEXT_MUTED))

        row = QHBoxLayout()
        row.addStretch()
        close = _btn("完成", "primary")
        close.clicked.connect(self._close)
        row.addWidget(close)
        self.lay.addLayout(row)

    def _close(self):
        self.vault.set_setting("grace_minutes", self.grace.value())
        self.vault.set_setting("stay_unlocked", self.stay.isChecked())
        if self.browser_box is not None:
            self.app_settings["browser"] = self.browser_box.currentData() or ""
        if self.scale_group is not None and self.scale_group.checkedButton() is not None:
            sc = float(self.scale_group.checkedButton().property("scale"))
            if abs(sc - self._scale0) > 0.01:
                self.app_settings["ui_scale"] = sc
                QMessageBox.information(self, "介面大小", f"已設為 {round(sc * 100)}%。\n請關閉 NoteVault 後重新開啟，就會套用。")
        self.accept()

    def _change_pw(self):
        ChangePasswordDialog(self.vault, self).exec()

    def _hidden(self):
        if self.hidden_cb is not None:
            self.hidden_cb()

    def _cloud(self):
        from notevault.cloudui import CloudDialog          # 延遲 import：cloudui 也會 import 這個模組
        CloudDialog(self.cloud, self).exec()

    def _new_recovery(self):
        d = AuthDialog(self.vault, "重新產生救援碼", "舊的救援碼會立刻作廢。請先輸入主密碼。", self)
        if d.exec() != QDialog.DialogCode.Accepted:
            return
        key = self.vault.new_recovery_key(d.pw.text())
        RecoveryKeyDialog(key, self).exec()

    def _backup(self):
        dest = QFileDialog.getExistingDirectory(self, "選擇備份要放的資料夾")
        if not dest:
            return
        target = Path(dest) / f"NoteVault-backup-{time.strftime('%Y%m%d-%H%M%S')}"
        try:
            target.mkdir()
            n = 0
            for p in self.data_dir.glob("*"):
                if p.is_file() and (p.name == "vault.json" or p.name.startswith("nb_")) and not p.name.endswith(".tmp"):
                    shutil.copy2(p, target / p.name)
                    n += 1
        except OSError as e:
            return QMessageBox.warning(self, "備份失敗", str(e))
        QMessageBox.information(self, "備份完成", f"已複製 {n} 個加密檔到：\n{target}\n\n備份一樣需要主密碼或救援碼才能開啟。")

    def _open_dir(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.data_dir)))
