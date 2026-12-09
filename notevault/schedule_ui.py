"""行程表頁（桌面版）：獨立的一頁，依日期排出哪一天哪個時段要做什麼。

行程預設存在專屬的「行程表」系統筆記本（vault.SCHEDULE_ID，不出現在筆記本清單）；新增時也可以選填放進某一本筆記本，
那樣它會跟著那本筆記本（例如旅遊筆記本裡的行程）。這一頁把兩種來源集中顯示 / 編輯（kind == "event"，資料規則見 schedule.py），
改完立刻存回所在的檔案（vault.on_change 會排程雲端同步）。使用這一頁時主視窗不會同時開著某一本筆記本，所以不會互相覆蓋。
被隱藏的筆記本（vault.notebooks() 不回傳的）裡的行程不顯示，免得連標題都洩漏。
"""
from __future__ import annotations

from datetime import datetime

from PyQt6.QtCore import QDate, QTime, QTimer, Qt, pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDateEdit, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu,
                             QGraphicsOpacityEffect, QMessageBox, QScrollArea, QTimeEdit, QVBoxLayout, QWidget)

from notevault import schedule as S
from notevault.dialogs import _Base, _btn, _hint, _title, confirm
from notevault.fx import Panel
from notevault.theme import Colors
from notevault.vault import SCHEDULE_ID, Vault, VaultError, notebook_color
from notevault.widgets import make_btn

RANGES = [(7, "7 天"), (14, "14 天"), (30, "30 天"), (0, "全部")]
PERIOD_COLOR = {"allday": Colors.ACCENT_DIM, "dawn": Colors.NEON_PURPLE, "morning": Colors.AMBER,
                "afternoon": Colors.ACCENT, "evening": Colors.NEON_PINK}


# ───────────────────────── 編輯對話框 ─────────────────────────
class EventDialog(_Base):
    """新增 / 編輯一筆行程。「放進筆記本」是選填：預設「不指定」= 獨立存在行程表；編輯時固定（顯示但不能改）。"""

    def __init__(self, notebooks: list[dict], event: dict | None = None, default_nb: str | None = None,
                 default_date: str | None = None, parent=None):
        super().__init__(parent, 480)
        self.deleted = False
        e = event or {}
        self.setWindowTitle("編輯行程" if event else "新增行程")
        self.lay.addWidget(_title("編輯行程" if event else "新增行程"))
        form = QFormLayout()
        form.setSpacing(10)

        self.text = QLineEdit(e.get("text", ""))
        self.text.setPlaceholderText("要做什麼？（例如：和客戶開會）")
        self.text.setMaxLength(S.MAX_TEXT)
        form.addRow("標題", self.text)

        d = e.get("date") if S.valid_date(e.get("date")) else (default_date or S.today_str())
        self.date = QDateEdit(QDate.fromString(d, "yyyy-MM-dd"))
        self.date.setDisplayFormat("yyyy-MM-dd")
        self.date.setCalendarPopup(True)
        form.addRow("日期", self.date)

        start, end = S.clean_times(e.get("start"), e.get("end"))
        self.allday = QCheckBox("全天（沒有特定時間）")
        self.allday.setChecked(bool(event) and not start)
        form.addRow("", self.allday)
        self.start = QTimeEdit(QTime.fromString(start or "09:00", "HH:mm"))
        self.start.setDisplayFormat("HH:mm")
        form.addRow("開始", self.start)
        self.end_chk = QCheckBox("設定結束時間")
        self.end_chk.setChecked(bool(end))
        self.end = QTimeEdit(QTime.fromString(end or "10:00", "HH:mm"))
        self.end.setDisplayFormat("HH:mm")
        endrow = QHBoxLayout()
        endrow.addWidget(self.end_chk)
        endrow.addWidget(self.end, 1)
        form.addRow("結束", endrow)

        self.note = QLineEdit(e.get("note", ""))
        self.note.setPlaceholderText("地點、要帶的東西…（選填）")
        self.note.setMaxLength(S.MAX_NOTE)
        form.addRow("備註", self.note)

        self.nb = QComboBox()
        self.nb.addItem("不指定（只放在行程表）", None)
        for nb in notebooks:
            if nb["id"] != SCHEDULE_ID:
                self.nb.addItem(nb["name"], nb["id"])
        if default_nb:
            i = self.nb.findData(default_nb)
            if i >= 0:
                self.nb.setCurrentIndex(i)
        self.nb.setEnabled(not event)               # 編輯時不能換筆記本（要換就刪掉重建）
        form.addRow("放進筆記本（選填）", self.nb)
        self.lay.addLayout(form)
        self.lay.addWidget(_hint("行程預設獨立存放在「行程表」，一樣加密、會同步到手機；想讓它跟著某本筆記本的話再選。"))
        self.lay.addWidget(self.err)

        row = QHBoxLayout()
        if event:
            b_del = _btn("刪除", "danger")
            b_del.clicked.connect(self._delete)
            row.addWidget(b_del)
        row.addStretch()
        cancel = _btn("取消", "ghost")
        cancel.clicked.connect(self.reject)
        ok = _btn("儲存", "primary")
        ok.clicked.connect(self._submit)
        row.addWidget(cancel)
        row.addWidget(ok)
        self.lay.addLayout(row)

        self.allday.toggled.connect(self._sync_enabled)
        self.end_chk.toggled.connect(self._sync_enabled)
        self._sync_enabled()
        self.text.returnPressed.connect(self._submit)
        self.text.setFocus()

    def _sync_enabled(self, *_):
        timed = not self.allday.isChecked()
        self.start.setEnabled(timed)
        self.end_chk.setEnabled(timed)
        self.end.setEnabled(timed and self.end_chk.isChecked())

    def _delete(self):
        self.deleted = True
        self.accept()

    def _submit(self):
        if not self.text.text().strip():
            return self.show_error("請輸入標題")
        if not self.allday.isChecked() and self.end_chk.isChecked() and self.end.time() <= self.start.time():
            return self.show_error("結束時間要晚於開始時間")
        self.accept()

    def result_data(self) -> dict:
        timed = not self.allday.isChecked()
        return {"text": self.text.text().strip(), "date": self.date.date().toString("yyyy-MM-dd"),
                "start": self.start.time().toString("HH:mm") if timed else "",
                "end": self.end.time().toString("HH:mm") if timed and self.end_chk.isChecked() else "",
                "note": self.note.text().strip(), "nb_id": self.nb.currentData()}


# ───────────────────────── 行程列 ─────────────────────────
class _Row(QFrame):
    doubleClicked = pyqtSignal()
    menuRequested = pyqtSignal(object)

    def mouseDoubleClickEvent(self, e):
        self.doubleClicked.emit()

    def contextMenuEvent(self, e):
        self.menuRequested.emit(e.globalPos())


class SchedulePage(Panel):
    """行程依日期分組：來源 = 行程表系統筆記本 + 看得到的筆記本裡的行程。reload() 重新從密碼庫讀；改動立刻存回所在的檔案。"""

    def __init__(self, vault: Vault, parent=None):
        super().__init__("", parent, margins=(18, 14, 18, 14))
        self.vault = vault
        self.days = 14
        self._loaded = False                                 # 已解鎖並讀過（沒讀過 / 已鎖定時不顯示任何東西）
        self._sources: list[tuple[dict, dict]] = []          # [(筆記本, 內容)]
        self._owner: dict[int, tuple[dict, dict]] = {}       # id(event dict) -> (筆記本, 內容)

        head = QHBoxLayout()
        head.setSpacing(10)
        title = QLabel("📅 行程表")
        title.setStyleSheet("font-size:20px; font-weight:bold; background:transparent;")
        head.addWidget(title)
        head.addStretch()
        self.add_btn = make_btn("＋ 新增行程", "primary")
        self.add_btn.clicked.connect(self.add_event)
        head.addWidget(self.add_btn)
        self.body.addLayout(head)

        chips = QHBoxLayout()
        chips.setSpacing(8)
        self.chips: dict[int, object] = {}
        for n, label in RANGES:
            b = make_btn(label, "chip")
            b.setCheckable(True)
            b.setAutoExclusive(True)
            b.clicked.connect(lambda _=False, n=n: self.set_days(n))
            chips.addWidget(b)
            self.chips[n] = b
        self.chips[self.days].setChecked(True)
        chips.addSpacing(12)
        self.summary_lab = QLabel("")
        self.summary_lab.setWordWrap(True)
        self.summary_lab.setStyleSheet(f"color:{Colors.TEXT_SECONDARY}; font-size:13px; background:transparent;")
        chips.addWidget(self.summary_lab, 1)
        self.body.addLayout(chips)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body.addWidget(self.scroll, 1)
        self._fill()

    # ── 資料 ──
    def clear(self):
        self._sources, self._owner, self._loaded = [], {}, False
        self._fill()

    def reload(self):
        """從密碼庫重新讀行程（要先解鎖）：行程表系統筆記本（如果有）+ 目前看得到的筆記本。"""
        self._sources, self._owner = [], {}
        self._loaded = bool(self.vault.unlocked)
        if self._loaded:
            books = [b for b in (self.vault.schedule_notebook(), *self.vault.notebooks()) if b is not None]
            for nb in books:
                try:
                    self._sources.append((nb, self.vault.load_notebook(nb["id"])))
                except VaultError:
                    continue
        self._fill()

    def set_days(self, n: int):
        self.days = n
        self.chips[n].setChecked(True)
        self._fill()

    def events(self) -> list[dict]:
        out = []
        self._owner = {}
        for nb, data in self._sources:
            for e in data.get("entries", []):
                if S.is_event(e):
                    out.append(e)
                    self._owner[id(e)] = (nb, data)
        return out

    def _save(self, nb: dict, data: dict):
        try:
            self.vault.save_notebook(nb["id"], data)
        except (VaultError, OSError) as ex:
            QMessageBox.warning(self, "儲存失敗", f"無法寫入加密檔：{ex}")
        self._fill()

    # ── 畫面 ──
    def _fill(self):
        evs = self.events()
        today = S.today_str()
        info = S.summary(evs, today, datetime.now().strftime("%H:%M"))
        self.add_btn.setEnabled(self._loaded)
        if not self._loaded:
            self.summary_lab.setText("")
        elif info["today"]:
            nxt = info["next"]
            tail = ""
            if nxt:
                di = S.day_info(nxt["date"], today)
                when = nxt["start"] if nxt["date"] == today else f"{di['rel']} {nxt['start']}"
                tail = f"　下一個：{when} {nxt['text']}"
            self.summary_lab.setText(f"今天 {info['today']} 件，還剩 {info['today_left']} 件{tail}")
        else:
            nxt = info["next"]
            self.summary_lab.setText("今天沒有行程" + (f"　下一個：{S.day_info(nxt['date'], today)['rel']} {nxt['start']} {nxt['text']}" if nxt else ""))

        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 4, 8, 8)
        lay.setSpacing(6)
        groups = S.agenda(evs, today, self.days)
        if not evs and self._loaded:
            lab = QLabel("還沒有任何行程\n按右上角「＋ 新增行程」；行程會加密、同步到手機")
            lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lab.setStyleSheet(f"color:{Colors.TEXT_MUTED}; font-size:14px; background:transparent; padding:30px;")
            lay.addWidget(lab)
        for g in groups if self._loaded else []:
            lay.addWidget(self._group_header(g, today))
            for e in g["events"]:
                lay.addWidget(self._row(e, today, show_date=g["overdue"]))
            if not g["events"]:
                none = QLabel("　沒有行程")
                none.setStyleSheet(f"color:{Colors.TEXT_DISABLED}; font-size:12px; background:transparent;")
                lay.addWidget(none)
        lay.addStretch(1)
        self.scroll.setWidget(box)

    def _group_header(self, g: dict, today: str) -> QLabel:
        if g["overdue"]:
            text, color = f"⚠ 已逾期（{len(g['events'])}）", Colors.AMBER
        else:
            di = S.day_info(g["date"], today)
            text = f"{di['rel']} · {di['md']} 週{di['wd']}" if di["diff"] in (0, 1, 2) else f"{di['md']} 週{di['wd']} · {di['rel']}"
            color = Colors.ACCENT if di["diff"] == 0 else (Colors.TEXT_SECONDARY if g["events"] else Colors.TEXT_MUTED)
        lab = QLabel(text)
        lab.setStyleSheet(f"color:{color}; font-size:15px; font-weight:bold; background:transparent; padding-top:8px;")
        return lab

    def _row(self, e: dict, today: str, show_date: bool) -> QWidget:
        nb, _data = self._owner[id(e)]
        standalone = nb["id"] == SCHEDULE_ID                   # 獨立的行程：中性色、不顯示筆記本標籤
        color = Colors.TEXT_MUTED if standalone else notebook_color(nb)
        done = bool(e.get("done"))
        past = (not done and not show_date and e.get("date") == today and bool(e.get("start"))
                and (e.get("end") or e["start"]) < datetime.now().strftime("%H:%M"))     # 今天已經結束的：淡化，視線留給接下來的
        row = _Row()
        row.setObjectName("evrow")
        row.setStyleSheet(f"QFrame#evrow {{ background:{Colors.BG_DARKER}; border:1px solid {Colors.BORDER};"
                          f"border-left:4px solid {color}; border-radius:8px; }}")
        lay = QHBoxLayout(row)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(12)
        chk = QCheckBox()
        chk.setChecked(done)
        chk.setToolTip("標示為完成")
        chk.toggled.connect(lambda on, e=e: QTimer.singleShot(0, lambda: self._set_done(e, on)))   # 延後：_fill 會把這一列整個換掉，不能在它自己的訊號裡做
        lay.addWidget(chk)

        p = S.period(e)
        pc = PERIOD_COLOR[p]
        tbox = QVBoxLayout()
        tbox.setSpacing(0)
        tl = QLabel(S.time_text(e) if p != "allday" else "全天")
        tl.setStyleSheet(f"color:{Colors.TEXT_MUTED if done else Colors.TEXT_PRIMARY}; font-size:15px; font-weight:bold; background:transparent;")
        di = S.day_info(e["date"], today)
        pl = QLabel(f"{di['md']} 週{di['wd']}" if show_date else (S.PERIODS[p] if p != "allday" else ""))
        pl.setStyleSheet(f"color:{pc}; font-size:11px; background:transparent;")
        tbox.addWidget(tl)
        tbox.addWidget(pl)
        tw = QWidget()
        tw.setLayout(tbox)
        tw.setFixedWidth(108)
        lay.addWidget(tw)

        mid = QVBoxLayout()
        mid.setSpacing(0)
        title = QLabel(e.get("text", ""))
        title.setWordWrap(True)
        f = title.font()
        f.setStrikeOut(done)
        title.setFont(f)
        title.setStyleSheet(f"color:{Colors.TEXT_MUTED if done else Colors.TEXT_PRIMARY}; font-size:15px; background:transparent;")
        mid.addWidget(title)
        if e.get("note"):
            nl = QLabel(e["note"])
            nl.setWordWrap(True)
            nl.setStyleSheet(f"color:{Colors.TEXT_MUTED}; font-size:12px; background:transparent;")
            mid.addWidget(nl)
        lay.addLayout(mid, 1)

        if not standalone:
            tag = QLabel(nb["name"])
            tag.setStyleSheet(f"color:{color}; font-size:11px; border:1px solid {color}; border-radius:4px;"
                              "padding:0 6px; background:transparent;")
            tag.setMaximumWidth(140)
            lay.addWidget(tag)

        if past:
            fx = QGraphicsOpacityEffect(row)
            fx.setOpacity(0.55)
            row.setGraphicsEffect(fx)
        tip = "雙擊編輯　右鍵更多"
        row.setToolTip(f"{e.get('text', '')}\n{tip}")
        row.doubleClicked.connect(lambda e=e: QTimer.singleShot(0, lambda: self.edit_event(e)))
        row.menuRequested.connect(lambda pos, e=e: QTimer.singleShot(0, lambda: self._menu(e, pos)))
        return row

    # ── 操作 ──
    def _set_done(self, e: dict, on: bool):
        nb, data = self._owner[id(e)]
        if bool(e.get("done")) != on:
            e["done"] = on
            self._save(nb, data)

    def _menu(self, e: dict, pos):
        m = QMenu(self)
        m.addAction("標示為未完成" if e.get("done") else "標示為完成", lambda: self._set_done(e, not e.get("done")))
        m.addAction("編輯…", lambda: self.edit_event(e))
        m.addAction("刪除", lambda: self.delete_event(e))
        m.exec(pos)

    def add_event(self, date: str | None = None):
        if not self.vault.unlocked:
            return
        dlg = EventDialog(self.vault.notebooks(), None, None, default_date=date if isinstance(date, str) else None, parent=self)
        if dlg.exec() != dlg.DialogCode.Accepted:
            return
        d = dlg.result_data()
        ev = S.new_event(d["text"], d["date"], d["start"], d["end"], d["note"])
        if ev is None:
            return
        nb_id = d["nb_id"] or SCHEDULE_ID
        src = next(((nb, data) for nb, data in self._sources if nb["id"] == nb_id), None)
        if src is None:
            try:
                nb = self.vault.schedule_notebook(create=True) if nb_id == SCHEDULE_ID else next(
                    b for b in self.vault.notebooks() if b["id"] == nb_id)
                src = (nb, self.vault.load_notebook(nb["id"]))
            except (VaultError, StopIteration) as ex:
                QMessageBox.warning(self, "無法新增", f"無法讀取要放的筆記本：{ex}")
                return
            self._sources.append(src)
        src[1].setdefault("entries", []).append(ev)
        self._save(*src)

    def edit_event(self, e: dict):
        nb, data = self._owner[id(e)]
        dlg = EventDialog([] if nb["id"] == SCHEDULE_ID else [nb], e, None if nb["id"] == SCHEDULE_ID else nb["id"], parent=self)
        if dlg.exec() != dlg.DialogCode.Accepted:
            return
        if dlg.deleted:
            return self.delete_event(e, ask=False)
        d = dlg.result_data()
        start, end = S.clean_times(d["start"], d["end"])
        e.update({"text": d["text"][:S.MAX_TEXT], "date": d["date"], "start": start, "end": end, "note": d["note"][:S.MAX_NOTE]})
        self._save(nb, data)

    def delete_event(self, e: dict, ask: bool = True):
        nb, data = self._owner[id(e)]
        if ask and not confirm(self, "刪除行程", f"確定要刪除「{e.get('text', '')}」嗎？", "刪除", danger=True):
            return
        data["entries"] = [x for x in data["entries"] if x is not e]
        self._save(nb, data)
