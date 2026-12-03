from notevault import winstyle


def test_colorref_is_bgr():
    assert winstyle.colorref("#080d14") == 0x140D08
    assert winstyle.colorref("#ff0000") == 0x0000FF
    assert winstyle.colorref("00e5ff") == 0xFFE500


def test_invalid_handle_does_not_raise():
    winstyle.style_titlebar(0, "#080d14", "#ddeeff", "#005577")     # 無效視窗：DWM 回傳錯誤碼，不丟例外
