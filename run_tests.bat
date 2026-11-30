@echo off
chcp 65001 >nul
REM run_tests.bat -- run the pytest suite inside the project .venv.
REM
REM   run_tests.bat            run everything (pauses at the end when double-clicked)
REM   run_tests.bat -k foo     extra arguments go straight to pytest
REM   set NO_PAUSE=1           skip the final pause (for scripts / agents)
REM
REM Keep REM lines ASCII only (see build_exe.bat for why).

setlocal
cd /d "%~dp0"

set "RC=0"
call "%~dp0setup_env.bat"
if errorlevel 1 set "RC=1"
if "%RC%"=="1" goto :end

REM icon.ico is committed, but regenerate it if it is missing (fresh scaffold, deleted by accident)
if exist "icon.ico" goto :icon_ready
python tools\make_icon.py
if errorlevel 1 set "RC=1"
if "%RC%"=="1" goto :end
:icon_ready

python -m pytest %*
set "RC=%errorlevel%"

REM PWA (docs\*.js) tests need Node.js 20+; skipped with a notice when node is not installed
where node >nul 2>nul
if errorlevel 1 goto :no_node
node --test "tests/js/*.test.js"
if errorlevel 1 set "RC=1"
goto :end
:no_node
echo [skip] Node.js not found - PWA tests not run

:end
if not defined NO_PAUSE pause
exit /b %RC%
