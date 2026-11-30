# NoteVault 資料夾筆記本 開發文件（DEVDOC）

> 給自己 / 接手者看：架構、模組、資料結構、踩過的坑。由 ProjectScaffold 於 2026-11-30 產生（類型：`pyqt-gui`）。
> 加了功能就更新對應章節；章節編號別重排（CLAUDE.md 會引用）。

## 1. 專案概觀
（待補：用途、使用者、主要流程）

## 2. 檔案結構
| 檔案 | 用途 |
|---|---|
| `main.py` | 進入點 + 主視窗；`main()` 先設 AppUserModelID 再建視窗 |
| `version.py` | `APP_NAME` / `APP_TITLE` / `APP_ID` / `APP_VERSION` 單一來源 |
| `app_paths.py` | `resource_path()`（打包後讀 `sys._MEIPASS`）、`user_data_dir()`（exe 模式 `%AppData%\NoteVault\`） |
| `settings.py` | `config.json` 讀寫 + 舊版 exe 旁設定一次性搬家 |
| `NoteVault.spec` | PyInstaller 設定（onefile） |
| `build_exe.bat` / `setup_env.bat` / `run_tests.bat` | 打包 / 建 `.venv` / 測試 |
| `tools/make_icon.py` | 依 `APP_NAME` 確定性產生 `icon.ico`（16/24/32/48/64/128/256）與 `icon.png` |
| `tests/` | `test_packaging.py` 守規範、`test_app_paths.py`、`test_window.py` |

## 3. 環境與相依
- 一律用專案自己的 `.venv`（`setup_env.bat` 用 `py -3.14` 建立）；**不依賴電腦全域 Python / 套件**。
- `requirements.txt` 全部用 `==` 釘死。新 `import` 了第三方套件就要同步補進去。
- 換 Python 版本：改 `setup_env.bat` 的 `PYVER`、刪 `.venv` 後重跑。

## 4. 打包
- `build_exe.bat` 流程：`setup_env` → 顯示版號問 Y/N（設 `BUILD_YES=1` 可跳過，給自動化用）→ 刪舊 exe → 確認 icon → `pyinstaller NoteVault.spec --noconfirm --clean`（低優先權）→ **先檢查 errorlevel 再檢查 exe 存在**。
- 輸出固定 `dist\NoteVault.exe`；onefile、`console=False`、`upx=False`。
- 啟動慢可用 PyInstaller `Splash(...)` 蓋住解壓縮等待，不要改回 onedir。
- 不自動開 dist 資料夾（Explorer 會搶焦點）。

## 5. Icon（三處都要生效）
1. exe 檔案：spec 的 `EXE(icon='icon.ico')`
2. 視窗左上角 / Alt-Tab：`main.py` 讀 `resource_path('icon.ico')`；spec 的 `datas` 把 icon 附進包裡
3. 工作列：`main()` 在建立任何視窗前呼叫 `SetCurrentProcessExplicitAppUserModelID(APP_ID)`
- 想換成自己設計的圖：改 `tools/make_icon.py`，再執行一次並提交 `icon.ico`。

## 6. 使用者資料
- 設定 / log / DB 不放 exe 旁：exe 模式放 `%AppData%\NoteVault\`、開發模式放專案資料夾。
- 舊版 exe 旁若有 `config.json`，第一次啟動會搬過去（`settings.migrate_legacy_config()`）。

## 7. 測試
- `run_tests.bat`（或 `.venv\Scripts\python.exe -m pytest`）。`NO_PAUSE=1` 可跳過結尾 pause。
- `tests/test_packaging.py` 是**規範守門員**：spec 是 onefile / 無 COLLECT / `console=False` / `upx=False`、bat 用 spec 打包且先查 errorlevel、REM 行純 ASCII、requirements 全 `==`、ico 內含全部尺寸、`.gitignore` 沒忽略 `*.spec`。改壞規範會在這裡先被擋。

## 8. 踩雷與刻意不做的事
- bat 陷阱：①`REM` 註解行只寫 ASCII，中文只能放 `echo` 行；②巢狀 `if/else` 裡不要放中文 `echo`，改用 `goto :label`；③開頭 `chcp 65001 >nul`。
- 在這個環境執行 bat 要寫 `.\xxx.bat`。
- （之後踩到的坑記在這裡）

## 9. 變更紀錄
- 2026-11-30：由 ProjectScaffold 產生初版骨架。
