"""霓虹深色主題：色盤與全域 QSS（風格同 TOEIC / GoTechIOT_Dashboard）。只有深色。"""


class Colors:
    BG_BASE = "#080d14"
    BG_SURFACE = "#0d1520"
    BG_ELEVATED = "#152030"
    BG_HOVER = "#1c2d42"
    BG_DARKER = "#0a1220"

    ACCENT = "#00e5ff"
    ACCENT_DIM = "#00aad4"
    ACCENT_DARK = "#005577"

    AMBER = "#ffbb00"
    SUCCESS = "#00ff99"
    DANGER = "#ff3355"

    TEXT_PRIMARY = "#ddeeff"
    TEXT_SECONDARY = "#99c0dd"
    TEXT_MUTED = "#6b8299"
    TEXT_DISABLED = "#44566a"

    BORDER = "#1e3a5f"
    BORDER_BRIGHT = "#2a5080"
    BORDER_SUBTLE = "#0d1f30"

    NEON_PINK = "#ff2d78"
    NEON_PURPLE = "#9d4edd"


class Fonts:
    UI = "Microsoft JhengHei"
    MONO = "Consolas"


def stylesheet() -> str:
    c = Colors
    return f"""
QWidget {{
    background-color: transparent;
    color: {c.TEXT_PRIMARY};
    font-family: "{Fonts.UI}";
    font-size: 15px;
}}
QMainWindow, QDialog, QMessageBox, QInputDialog {{ background-color: {c.BG_SURFACE}; }}
QToolTip {{
    background-color: {c.BG_ELEVATED}; color: {c.TEXT_PRIMARY};
    border: 1px solid {c.ACCENT}; border-radius: 6px; padding: 6px 10px; font-size: 13px;
}}

QPushButton {{
    background-color: {c.BG_ELEVATED}; color: {c.TEXT_PRIMARY};
    border: 1px solid {c.BORDER_BRIGHT}; border-radius: 6px; padding: 7px 16px;
}}
QPushButton:hover {{ border: 1px solid {c.ACCENT}; border-left: 2px solid {c.NEON_PINK}; color: #ffffff; }}
QPushButton:pressed {{ background-color: {c.ACCENT_DIM}; color: {c.BG_BASE}; }}
QPushButton:focus {{ border: 1px solid {c.ACCENT}; outline: none; }}
QPushButton:disabled {{ background-color: {c.BG_SURFACE}; color: {c.TEXT_DISABLED}; border-color: {c.BORDER_SUBTLE}; }}

QPushButton[cls="primary"] {{
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {c.ACCENT}, stop:1 {c.ACCENT_DIM});
    border: 1px solid {c.ACCENT}; color: #041018; font-weight: bold;
}}
QPushButton[cls="primary"]:hover {{
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #33f0ff, stop:1 {c.ACCENT});
    color: #041018; border-left: 1px solid {c.ACCENT};
}}
QPushButton[cls="primary"]:disabled {{
    background-color: {c.BG_ELEVATED}; color: {c.TEXT_DISABLED}; border-color: {c.BORDER};
}}
QPushButton[cls="danger"] {{ border: 1px solid #883344; color: {c.DANGER}; }}
QPushButton[cls="danger"]:hover {{ background-color: #cc1133; border-color: {c.DANGER}; color: #ffffff; }}
QPushButton[cls="ghost"] {{ background: transparent; border: 1px solid {c.BORDER}; color: {c.TEXT_SECONDARY}; }}
QPushButton[cls="ghost"]:hover {{ border: 1px solid {c.ACCENT}; color: #ffffff; }}
QPushButton[cls="chip"] {{
    background-color: {c.BG_DARKER}; border: 1px solid {c.BORDER_BRIGHT}; border-radius: 14px;
    padding: 4px 16px; color: {c.TEXT_SECONDARY}; font-size: 14px;
}}
QPushButton[cls="chip"]:hover {{ border: 1px solid {c.ACCENT}; color: #ffffff; }}
QPushButton[cls="chip"]:checked {{
    background-color: {c.ACCENT_DARK}; border: 1px solid {c.ACCENT}; color: #ffffff; font-weight: bold;
}}
QPushButton[cls="link"] {{
    background: transparent; border: none; color: {c.ACCENT_DIM}; padding: 2px 4px; text-decoration: underline;
}}
QPushButton[cls="link"]:hover {{ color: #ffffff; border: none; }}

QLineEdit, QPlainTextEdit, QTextEdit {{
    background-color: {c.BG_DARKER}; border: 1px solid {c.BORDER_BRIGHT}; border-radius: 6px;
    padding: 6px 10px; color: {c.TEXT_PRIMARY};
    selection-background-color: {c.ACCENT_DIM}; selection-color: {c.BG_BASE};
}}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus {{ border: 1px solid {c.ACCENT}; }}
QLineEdit:disabled {{ color: {c.TEXT_DISABLED}; }}

QListWidget {{ background: transparent; border: none; outline: none; }}
/* 筆記本清單的列由 widgets.NotebookDelegate 自繪（點選 = 青色、開啟中 = 粉紅框） */
QListWidget#notebooks QLineEdit {{ padding: 4px 6px; }}

QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{
    width: 16px; height: 16px; border: 1px solid {c.BORDER_BRIGHT}; border-radius: 4px; background: {c.BG_DARKER};
}}
QCheckBox::indicator:checked {{ background: {c.ACCENT}; border-color: {c.ACCENT}; }}
QSpinBox {{
    background-color: {c.BG_DARKER}; border: 1px solid {c.BORDER_BRIGHT}; border-radius: 6px; padding: 5px 8px;
}}
QComboBox, QDateEdit, QTimeEdit {{
    background-color: {c.BG_DARKER}; border: 1px solid {c.BORDER_BRIGHT}; border-radius: 6px; padding: 5px 8px;
}}
QComboBox:focus, QDateEdit:focus, QTimeEdit:focus {{ border: 1px solid {c.ACCENT}; }}
QComboBox:disabled, QDateEdit:disabled, QTimeEdit:disabled {{ color: {c.TEXT_DISABLED}; }}
QComboBox QAbstractItemView, QCalendarWidget QAbstractItemView {{
    background-color: {c.BG_ELEVATED}; color: {c.TEXT_PRIMARY}; border: 1px solid {c.BORDER_BRIGHT};
    selection-background-color: {c.ACCENT_DARK}; selection-color: #ffffff; outline: none;
}}
QCalendarWidget QWidget#qt_calendar_navigationbar {{ background-color: {c.BG_ELEVATED}; }}
QCalendarWidget QToolButton {{ background: transparent; border: none; color: {c.TEXT_PRIMARY}; padding: 4px 8px; }}
QCalendarWidget QToolButton:hover {{ color: {c.ACCENT}; }}
QCalendarWidget QMenu {{ background-color: {c.BG_ELEVATED}; }}

QMenu {{
    background-color: {c.BG_ELEVATED}; border: 1px solid {c.BORDER_BRIGHT}; border-radius: 6px; padding: 4px;
}}
QMenu::item {{ padding: 7px 26px; border-radius: 4px; }}
QMenu::item:selected {{ background-color: {c.ACCENT_DARK}; color: #ffffff; }}
QMenu::separator {{ height: 1px; background: {c.BORDER}; margin: 4px 8px; }}

QSplitter::handle {{ background: transparent; }}

QScrollBar:vertical {{ background: {c.BG_DARKER}; width: 10px; margin: 0; border-radius: 5px; }}
QScrollBar::handle:vertical {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {c.NEON_PINK}, stop:0.5 {c.NEON_PURPLE}, stop:1 {c.ACCENT});
    border-radius: 3px; min-height: 36px; margin: 2px;
}}
QScrollBar::handle:vertical:hover {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ff6699, stop:0.5 #b980ff, stop:1 #33f0ff);
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QScrollBar:horizontal {{ background: {c.BG_DARKER}; height: 10px; margin: 0; border-radius: 5px; }}
QScrollBar::handle:horizontal {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {c.NEON_PINK}, stop:0.5 {c.NEON_PURPLE}, stop:1 {c.ACCENT});
    border-radius: 3px; min-width: 36px; margin: 2px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}
"""
