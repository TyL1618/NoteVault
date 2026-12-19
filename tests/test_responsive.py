"""自適應版面（RWD）：縮圖等比置中不被吃掉、按鈕不被切掉、長網址會斷行不撐寬面板、窄視窗改上下分割。
全部在 offscreen 跑，用暫存資料夾，不碰真實資料。"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QPixmap
from PyQt6.QtWidgets import QApplication

from notevault import widgets
from notevault.vault import Vault

LONG_URL = ("https://3catslave.com/2016/10/27/%E5%8D%97%E6%96%B9%E5%9B%9B%E8%B3%A4%E5%AE%A2-%E4%B8%AD%E6%96%87%E9%85%8D"
            "%E9%9F%B3%E7%89%88%E7%AC%AC%E4%B8%80%E5%AD%A3/comment-page-1/#comments")
WIDTHS = (200, 240, 320, 480, 900, 1400)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _pixmap(w, h):
    pm = QPixmap(w, h)
    pm.fill(QColor("#ff2d78"))
    return pm


def _entry(**kw):
    e = {"id": "e1", "url": LONG_URL, "memo": "南方四賤客 " + "很長的備註" * 20, "user": "someone@example.com", "pw": "secret",
         "meta": {"title": "南方四賤客 – 中文配音第一季 1、2 集" * 2, "site": "三隻貓的高級奴隸", "description": "描述" * 60, "status": 200}}
    e.update(kw)
    return e


def test_thumb_height_follows_width_and_is_clamped():
    h = widgets.ThumbLabel.box_height
    assert h(100) == widgets.THUMB_MIN_H                                   # 很窄：不會小到看不見
    assert h(320) == int(320 * 9 / 16)                                     # 一般：16:9
    assert h(5000) == widgets.THUMB_MAX_BOX_H                              # 很寬：有上限，不會佔滿整個面板
    assert [h(w) for w in (200, 300, 400, 500)] == sorted(h(w) for w in (200, 300, 400, 500))   # 單調遞增


@pytest.mark.parametrize("pw,ph", [(1600, 900), (1000, 200), (200, 1000), (32, 32), (720, 450), (5, 5000)])
@pytest.mark.parametrize("bw,bh", [(160, 96), (300, 169), (700, 300), (90, 96)])
def test_thumb_image_is_centered_and_never_cropped(pw, ph, bw, bh):
    r = QRectF(1, 1, bw, bh)
    t = widgets.ThumbLabel.fit_rect(pw, ph, r)
    assert t.left() >= r.left() - 0.01 and t.top() >= r.top() - 0.01
    assert t.right() <= r.right() + 0.01 and t.bottom() <= r.bottom() + 0.01          # 完整放進區域（不被吃掉）
    assert abs((t.left() - r.left()) - (r.right() - t.right())) <= 1.0                # 左右留白相等 = 水平置中
    assert abs((t.top() - r.top()) - (r.bottom() - t.bottom())) <= 1.0                # 上下留白相等 = 垂直置中
    assert abs((t.width() / t.height()) - (pw / ph)) / (pw / ph) < 0.05 or min(t.width(), t.height()) <= 2   # 比例不變形


def test_small_icons_are_not_blown_up_more_than_2x():
    t = widgets.ThumbLabel.fit_rect(32, 32, QRectF(0, 0, 600, 300))
    assert t.width() <= 64 and t.height() <= 64


def test_autotext_wraps_long_url_and_has_tiny_minimum_width(qapp):
    a = widgets.AutoText()
    a.setText(LONG_URL)
    assert a.minimumSizeHint().width() <= 24                                # 不會因為網址很長而撐寬父層
    a.resize(150, 20)
    a.show()
    qapp.processEvents()
    narrow = a.height()
    a.resize(700, 20)
    qapp.processEvents()
    assert a.height() < narrow                                              # 變寬 → 行數變少 → 高度變小（高度跟著寬度算）
    assert a.document().size().width() <= a.viewport().width() + 1          # 文字沒有超出可視寬度
    assert a.text() == LONG_URL                                             # 內容沒被動過（複製出去的還是原網址）
    a.close()


@pytest.mark.parametrize("n,expect", [(6, {624: 6, 520: 3, 400: 3, 220: 2, 100: 1}), (5, {600: 5, 400: 1, 250: 1}), (4, {450: 4, 300: 2, 150: 1})])
def test_button_grid_columns_adapt_to_width(qapp, n, expect):
    from PyQt6.QtWidgets import QPushButton
    rb = widgets.ResponsiveButtons([QPushButton(f"b{i}") for i in range(n)], min_w=104)
    for w, cols in expect.items():
        assert rb.columns_for(w) == cols


@pytest.mark.parametrize("w", WIDTHS)
def test_preview_panel_never_overflows_or_clips_buttons(qapp, w):
    """任何面板寬度：內容寬度 = 可視寬度（沒有左右溢出），6 顆按鈕都完整在可視範圍內，縮圖在可視範圍內置中。"""
    panel = widgets.PreviewPanel()
    panel.resize(w, 720)
    panel.show_entry(_entry(), _pixmap(1280, 720), False)
    panel.show()
    for _ in range(3):
        qapp.processEvents()
    vp = panel.scroll.viewport().width()
    body = panel.body
    assert body.width() <= vp + 1, f"內容 {body.width()} 比可視寬度 {vp} 寬 → 會被切掉"
    assert body.minimumSizeHint().width() <= vp + 1
    for b in panel.buttons._buttons:
        left = b.mapTo(panel, b.rect().topLeft()).x()
        right = b.mapTo(panel, b.rect().topRight()).x()
        bottom = b.mapTo(panel, b.rect().bottomLeft()).y()
        assert left >= 0 and right <= panel.width() + 1, f"按鈕 {b.text()} 超出面板（{left}..{right} / {panel.width()}）"
        assert bottom <= panel.height() + 1, f"按鈕 {b.text()} 在面板底下（{bottom} / {panel.height()}）"
        assert b.width() >= 30
    t = panel.thumb
    assert t.width() <= vp + 1 and t.height() >= widgets.THUMB_MIN_H
    assert t.height() == widgets.ThumbLabel.box_height(t.width()) or t.height() >= widgets.THUMB_MIN_H
    for a in (panel.title, panel.desc, panel.url, panel.memo):
        assert a.document().size().width() <= a.viewport().width() + 1
    panel.close()


def test_buttons_reflow_when_panel_resized(qapp):
    panel = widgets.PreviewPanel()
    panel.show_entry(_entry(), None, False)
    panel.resize(900, 700)
    panel.show()
    qapp.processEvents()
    wide_cols = panel.buttons._cols
    panel.resize(230, 700)
    qapp.processEvents()
    qapp.processEvents()
    assert panel.buttons._cols < wide_cols and panel.buttons._cols >= 1
    panel.close()


def test_notebook_view_switches_to_vertical_split_when_narrow(qapp, tmp_path, monkeypatch):
    from notevault import settings
    monkeypatch.setattr(settings, "user_data_dir", lambda: tmp_path)
    from notevault.notebook_view import NotebookView
    v = Vault(tmp_path / "v")
    v.create("pass-1234")
    view = NotebookView(v)
    view.resize(1100, 600)
    view.show()
    qapp.processEvents()
    assert view.split.orientation() == Qt.Orientation.Horizontal
    assert view.add_btn.text() == "＋ 新增網址"
    view.resize(700, 600)
    qapp.processEvents()
    assert view.split.orientation() == Qt.Orientation.Vertical             # 窄 → 清單在上、預覽在下
    view.resize(600, 600)
    qapp.processEvents()
    assert view.add_btn.text() == "＋ 新增" and view.bulk_btn.text() == "批次"   # 更窄 → 工具列改短字
    view.resize(1100, 600)
    qapp.processEvents()
    assert view.split.orientation() == Qt.Orientation.Horizontal and view.bulk_btn.text() == "批次貼上"
    view.close()


def test_main_window_left_panel_scales_with_width(qapp, tmp_path, monkeypatch):
    from notevault import settings
    monkeypatch.setattr(settings, "user_data_dir", lambda: tmp_path)
    from notevault import app as main
    monkeypatch.setattr(main, "save_settings", lambda s: None)
    v = Vault(tmp_path / "v")
    v.create("pass-1234")
    v.lock()
    w = main.MainWindow(v)
    assert w.minimumWidth() <= 760
    widths = {}
    for ww in (720, 1000, 1280, 1800):
        w.resize(ww, 700)
        qapp.processEvents()
        widths[ww] = w.left_panel.width()
    assert all(210 <= x <= 320 for x in widths.values())
    assert widths[720] <= widths[1280] <= widths[1800]
    w.cloud.shutdown(0.1)
    w.view.nb_id = None
    w.close()


def test_resizing_window_does_not_cause_layout_oscillation(qapp, tmp_path, monkeypatch):
    """拖動視窗大小時，版面調整不能互相觸發（寬度剛好卡在門檻附近時不能一直在「左右 / 上下分割」之間來回）。"""
    from notevault import settings
    monkeypatch.setattr(settings, "user_data_dir", lambda: tmp_path)
    from notevault import app as main
    monkeypatch.setattr(main, "save_settings", lambda s: None)
    v = Vault(tmp_path / "v")
    v.create("pass-1234")
    nb = v.add_notebook("demo")["id"]
    data = v.empty_content()
    data["entries"] = [{"id": "a", "url": LONG_URL, "memo": "m", "user": "", "pw": "", "added": 1},
                       {"id": "b", "url": "example.org", "memo": "n", "user": "u", "pw": "p", "added": 2}]
    v.save_notebook(nb, data)
    v.lock()
    v.unlock("pass-1234")
    w = main.MainWindow(v)
    w.cstack.setCurrentIndex(0)
    w.show()
    w._open_item = w._open_item          # 直接載入，不經過密碼視窗
    w.view.load(nb, "demo", v.load_notebook(nb))
    w.stack.setCurrentIndex(1)
    qapp.processEvents()
    calls = {"n": 0}
    orig = w.view._apply_responsive_layout

    def counted():
        calls["n"] += 1
        return orig()
    w.view._apply_responsive_layout = counted
    seen = set()
    for width in list(range(1500, 700, -37)) + list(range(700, 1500, 37)):      # 來回掃過所有寬度（含 640 / 760 門檻附近）
        calls["n"] = 0
        w.resize(width, 640)
        for _ in range(4):
            qapp.processEvents()
        seen.add(w.view.split.orientation())
        assert calls["n"] <= 6, f"寬度 {width}：版面調整被觸發 {calls['n']} 次（疑似來回抖動）"
    assert seen == {Qt.Orientation.Horizontal, Qt.Orientation.Vertical}          # 兩種排法都有走到
    w.cloud.shutdown(0.1)
    w.view.nb_id = None
    w.close()


@pytest.mark.parametrize("ww,wh", [(540, 950), (617, 1085), (720, 1266), (760, 520), (800, 560), (1000, 640), (1280, 760), (1920, 1040)])
def test_toolbar_and_preview_fit_without_overlap_at_any_window_size(qapp, tmp_path, monkeypatch, ww, wh):
    """最小視窗（760x520）到大螢幕：工具列的每個元件都在可視範圍內、彼此不重疊；預覽的按鈕完整可見。"""
    from notevault import settings
    monkeypatch.setattr(settings, "user_data_dir", lambda: tmp_path)
    from notevault import app as main
    monkeypatch.setattr(main, "save_settings", lambda s: None)
    v = Vault(tmp_path / "v")
    v.create("pass-1234")
    nb = v.add_notebook("demo")["id"]
    data = v.empty_content()
    data["entries"] = [{"id": "a", "url": LONG_URL, "memo": "m", "user": "u", "pw": "p", "added": 1, "meta": {"title": "t" * 60}}]
    v.save_notebook(nb, data)
    v.lock()
    v.unlock("pass-1234")
    w = main.MainWindow(v)
    w.cstack.setCurrentIndex(0)
    w.setMinimumSize(300, 300)               # 介面放大 150~200% 時，1080 寬的直立螢幕只剩 540~720 邏輯像素寬
    w.resize(ww, wh)
    w.show()
    w.view.load(nb, "demo", v.load_notebook(nb))
    w.stack.setCurrentIndex(1)
    w.view.list.setCurrentRow(0)
    for _ in range(6):
        qapp.processEvents()
    view = w.view
    items = [view.tab_urls, view.tab_list, view.tab_notes, view.search, view.sort_btn, view.bulk_btn, view.add_btn]
    rects = [(b.mapTo(view, b.rect().topLeft()).x(), b.mapTo(view, b.rect().topRight()).x(),
              b.mapTo(view, b.rect().center()).y(), b.text() if hasattr(b, "text") else "search") for b in items]
    for left, right, _y, name in rects:
        assert left >= 0 and right <= view.width() + 1, f"{ww}px：工具列元件 {name!r} 超出範圍（{left}..{right} / {view.width()}）"
    rows = {}
    for r in rects:                                                    # 工具列窄的時候會折成 2~3 列：同一列的元件才比左右
        rows.setdefault(round(r[2] / 20), []).append(r)
    for row in rows.values():
        row.sort()
        for (l1, r1, _, n1), (l2, r2, _, n2) in zip(row, row[1:]):
            assert r1 < l2 + 1, f"{ww}px：工具列元件 {n1!r} 與 {n2!r} 重疊（{r1} > {l2}）"
    if ww >= 1280:
        assert len(rows) == 1, f"{ww}px：寬視窗工具列應該只有一列"
    if ww <= 720:
        assert len(rows) >= 2, f"{ww}px：窄視窗工具列應該折成多列"
    pv = view.preview
    for b in pv.buttons._buttons:
        left = b.mapTo(pv, b.rect().topLeft()).x()
        right = b.mapTo(pv, b.rect().topRight()).x()
        assert left >= 0 and right <= pv.width() + 1, f"{ww}px：預覽按鈕 {b.text()!r} 超出（{left}..{right} / {pv.width()}）"
        assert b.mapTo(pv, b.rect().bottomLeft()).y() <= pv.height() + 1, f"{ww}px：預覽按鈕 {b.text()!r} 在面板底下"
    w.cloud.shutdown(0.1)
    w.view.nb_id = None
    w.close()


@pytest.mark.parametrize("ww,wh", [(760, 520), (800, 560), (1000, 640), (1920, 1040)])
def test_left_panel_buttons_text_is_not_clipped(qapp, tmp_path, monkeypatch, ww, wh):
    """左邊清單底部的「新增 / 改名 / 刪除」在最小視窗（左欄只有 210px）也要放得下文字，不能被吃掉。"""
    from notevault import settings
    monkeypatch.setattr(settings, "user_data_dir", lambda: tmp_path)
    from notevault import app as main
    monkeypatch.setattr(main, "save_settings", lambda s: None)
    v = Vault(tmp_path / "v")
    v.create("pass-1234")
    v.lock()
    from notevault.theme import stylesheet
    qapp.setStyleSheet(stylesheet())                 # 要用真正的 QSS（按鈕內距來自它），否則量不到實際的吃字問題
    w = main.MainWindow(v)
    w.resize(ww, wh)
    w.show()
    for _ in range(4):
        qapp.processEvents()
    for b in w.left_buttons:
        need = b.fontMetrics().horizontalAdvance(b.text()) + 2
        assert b.width() >= need + 10, f"{ww}px：左欄按鈕 {b.text()!r} 寬 {b.width()} 放不下文字（需要 {need}+內距）"
        assert b.width() >= b.sizeHint().width(), f"{ww}px：左欄按鈕 {b.text()!r} 被壓縮到比建議寬度小（{b.width()} < {b.sizeHint().width()}）"
    w.cloud.shutdown(0.1)
    w.view.nb_id = None
    w.close()
