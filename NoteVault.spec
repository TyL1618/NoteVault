# -*- mode: python ; coding: utf-8 -*-
#
# NoteVault.spec -- PyInstaller 打包設定（onefile 單一 exe）
#
# 使用方式：雙擊 build_exe.bat（內部跑 pyinstaller NoteVault.spec --noconfirm --clean）
# 產出：dist\NoteVault.exe
#
# icon.ico 除了當 exe 檔案圖示（EXE(icon=...)），也要附進包裡讓 main.py 執行期
# 讀得到（視窗左上角 / Alt-Tab）。icon 由 tools/make_icon.py 依專案名稱確定性產生。
# 規範（全域 CLAUDE.md）：onefile、不要 COLLECT、console=False、upx=False。

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[('icon.ico', '.')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'PIL', 'matplotlib'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,      # onefile：直接把 binaries / datas 塞進 EXE，不用 COLLECT
    a.datas,
    [],
    name='NoteVault',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,       # 未簽章 exe 被 UPX 壓過容易被防毒誤判
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,   # GUI 程式不彈黑窗
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='icon.ico',
)
