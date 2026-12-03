"""打包規範守門員：確認 .spec / build_exe.bat / requirements / icon / .gitignore 沒有偏離全域 CLAUDE.md 的規範。

這些測試只讀檔案，不需要 PyInstaller，也不會真的打包。改壞規範時會在這裡先被擋下來。
"""
import re
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = "NoteVault"


def read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def code(name: str) -> str:
    """檔案內容去掉註解（整行 # / REM，以及 .spec 的行尾 # 註解），避免註解裡提到 COLLECT / explorer 被誤判。"""
    keep = []
    for l in read(name).splitlines():
        if l.lstrip().lower().startswith("rem "):
            continue
        if name.endswith(".spec"):
            l = l.split("#")[0]
        if l.strip():
            keep.append(l)
    return "\n".join(keep)


def test_spec_is_onefile_gui_noupx():
    spec = code(f"{NAME}.spec")
    assert "COLLECT" not in spec, "onefile 不可用 COLLECT"
    assert "exclude_binaries=True" not in spec
    assert re.search(r"console\s*=\s*False", spec)
    assert re.search(r"upx\s*=\s*False", spec)
    assert f"name='{NAME}'" in spec


def test_spec_bundles_and_uses_icon():
    spec = read(f"{NAME}.spec")
    assert "datas=[('icon.ico', '.')]" in spec, "icon.ico 要附進包裡給視窗圖示用"
    assert "icon='icon.ico'" in spec, "EXE(icon=...) 讓 exe 檔案本身有圖示"


def test_build_bat_uses_spec_not_inline_flags():
    bat = code("build_exe.bat")
    assert f"pyinstaller {NAME}.spec --noconfirm --clean" in bat
    assert "--onefile" not in bat and "--add-data" not in bat
    assert 'call "%~dp0setup_env.bat"' in bat
    # 先檢查 errorlevel，再檢查 exe 存在
    i_err = bat.index("if errorlevel 1 goto :build_failed")
    i_exist = bat.index(f'if not exist "dist\\{NAME}.exe" goto :build_failed')
    assert i_err < i_exist
    assert "explorer" not in bat.lower(), "打包完不要自動開資料夾"


def test_bat_rem_lines_are_ascii():
    for bat in ROOT.glob("*.bat"):
        for line in bat.read_text(encoding="utf-8").splitlines():
            if line.lstrip().lower().startswith("rem "):
                assert line.isascii(), f"{bat.name}: REM 行要純 ASCII -> {line!r}"


def test_requirements_fully_pinned():
    lines = [l.split("#")[0].strip() for l in read("requirements.txt").splitlines()]
    pkgs = [l for l in lines if l]
    assert pkgs, "requirements.txt 是空的"
    for l in pkgs:
        assert "==" in l, f"要用 == 釘死版本：{l}"
    names = {l.split("==")[0].lower() for l in pkgs}
    assert {"pyinstaller", "pillow", "pytest"} <= names


def test_ico_has_all_sizes():
    data = (ROOT / "icon.ico").read_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", data, 0)
    assert (reserved, kind) == (0, 1)
    sizes = set()
    for i in range(count):
        w, h = struct.unpack_from("<BB", data, 6 + 16 * i)
        sizes.add(256 if w == 0 else w)
    assert {16, 24, 32, 48, 64, 128, 256} <= sizes


def test_gitignore_keeps_spec_and_ignores_venv():
    lines = [l.strip() for l in read(".gitignore").splitlines() if not l.strip().startswith("#")]
    assert ".venv/" in lines
    assert not any(l in ("*.spec", ".spec", "/*.spec") for l in lines)


def test_main_sets_all_three_icon_places():
    main = read("notevault/app.py")
    assert "SetCurrentProcessExplicitAppUserModelID" in main, "工作列圖示要設 AppUserModelID"
    assert "app_paths" in main and "resource_path" in main
    assert ("setWindowIcon" in main) or ("iconbitmap" in main), "視窗左上角圖示"
    # AppUserModelID 必須在建立視窗之前
    created = [i for i in (main.find("QApplication(sys.argv)"), main.find("win = MainWindow()")) if i >= 0]
    assert created, "main() 裡找不到建立視窗的那一行（QApplication(sys.argv) 或 win = MainWindow()）"
    assert main.index("SetCurrentProcessExplicitAppUserModelID(") < min(created)


def test_user_data_not_next_to_exe():
    paths = read("notevault/app_paths.py")
    assert "APPDATA" in paths
