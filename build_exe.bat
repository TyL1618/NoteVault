@echo off
chcp 65001 >nul
REM build_exe.bat -- double-click to repackage dist\NoteVault.exe (onefile).
REM
REM Keep every REM (comment-only) line ASCII: cmd.exe misparses non-ASCII
REM bytes on bare REM lines even with chcp 65001 active, splitting the line
REM and throwing "is not recognized as an internal or external command".
REM "echo" lines with Chinese text are fine -- only bare REM lines broke.
REM Same reason there is no nested if/else with a Chinese echo inside: use
REM goto labels instead (same pattern as YungAnProject\M6000\build_exe.bat).
REM
REM What this does, in order:
REM   1. setup_env.bat: make sure .venv (pinned Python + requirements.txt) exists
REM   2. show APP_VERSION from version.py and ask Y/N (set BUILD_YES=1 to skip the question)
REM   3. delete the old dist\NoteVault.exe
REM   4. make sure icon.ico exists (tools\make_icon.py generates it if missing)
REM   5. pyinstaller NoteVault.spec --noconfirm --clean (low priority, keeps fans quiet)
REM   6. check the exit code first, then that the new exe actually exists
REM
REM Deliberately does NOT open the dist folder at the end -- Explorer steals
REM focus / switches the active window, which is annoying mid-work.

setlocal
cd /d "%~dp0"

call "%~dp0setup_env.bat"
if errorlevel 1 goto :end

echo ============================================
echo  目前版號（version.py 的 APP_VERSION）：
python -c "from version import APP_VERSION; print(APP_VERSION)"
if errorlevel 1 goto :bad_config
echo ============================================
if defined BUILD_YES goto :confirmed
set "GO="
set /p "GO=用這個版號繼續打包？(Y/N) "
if /i not "%GO%"=="Y" goto :cancelled

:confirmed
echo.
echo ============================================
echo  清除舊的 dist\NoteVault.exe...
echo ============================================
if exist "dist\NoteVault.exe" (
    del /f /q "dist\NoteVault.exe"
    echo 已刪除 dist\NoteVault.exe
) else (
    echo 沒有找到舊檔，略過
)
if exist "dist\NoteVault.exe" goto :delete_failed

if exist "icon.ico" goto :icon_ready
echo.
echo ============================================
echo  找不到 icon.ico，用 tools\make_icon.py 產生...
echo ============================================
python tools\make_icon.py
if errorlevel 1 goto :icon_failed
:icon_ready

echo.
echo ============================================
echo  開始打包（pyinstaller NoteVault.spec --noconfirm --clean）...
echo ============================================
start "" /low /wait cmd /c "pyinstaller NoteVault.spec --noconfirm --clean"

REM Check the real exit code first. A PyInstaller crash mid-build (transient
REM AV lock on the old exe, etc.) can leave a STALE exe from a previous run --
REM "if exist" alone would then falsely report success.
if errorlevel 1 goto :build_failed
if not exist "dist\NoteVault.exe" goto :build_failed

echo.
echo ============================================
echo  打包成功：dist\NoteVault.exe
echo ============================================
goto :end

:bad_config
echo.
echo ============================================
echo  讀不到 version.py 的 APP_VERSION，往上捲看錯誤訊息（已中止）。
echo ============================================
goto :end

:cancelled
echo.
echo ============================================
echo  已取消，沒有打包。
echo ============================================
goto :end

:delete_failed
echo.
echo ============================================
echo  舊的 dist\NoteVault.exe 刪不掉（可能正在執行或被防毒鎖住），已中止。
echo ============================================
goto :end

:icon_failed
echo.
echo ============================================
echo  icon.ico 產生失敗，往上捲看錯誤訊息（已中止）。
echo ============================================
goto :end

:build_failed
echo.
echo ============================================
echo  打包失敗，往上捲看錯誤訊息。
echo ============================================

:end
pause
