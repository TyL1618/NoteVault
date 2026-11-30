# NoteVault

> TODO：用一句話寫這個專案做什麼（改掉這行）。

## 怎麼跑
- 一律用專案自己的 `.venv`：`setup_env.bat` 會用 `py -3.14` 建立並照 `requirements.txt` 安裝。
- 開發執行：`.venv\Scripts\python.exe main.py`
- 在這個環境執行 bat 要寫 `.\xxx.bat`。

## 怎麼測 / 打包
- 測試：`$env:NO_PAUSE=1; .\run_tests.bat`（或 `.venv\Scripts\python.exe -m pytest`）。
- 打包：`$env:BUILD_YES=1; .\build_exe.bat` → `dist\NoteVault.exe`（onefile）。bat 結尾有 `pause`，自動化請加 `< NUL`。
- `tests/test_packaging.py` 守打包規範（onefile、icon 三處、requirements 全 `==`），改壞會紅燈。

## 規範（來自全域 CLAUDE.md，別破壞）
- 只用 `==` 釘死版本；新 `import` 第三方套件要同步補進 `requirements.txt`。
- 打包一律 `pyinstaller NoteVault.spec ...`，不要把 `--onefile --add-data` 寫進 bat。
- 使用者設定 / log / DB 不放 exe 旁：exe 模式 `%AppData%\NoteVault\`、開發模式專案資料夾（見 `app_paths.py`）。
- `main()` 必須在建立視窗前呼叫 `SetCurrentProcessExplicitAppUserModelID`；icon 走 `resource_path()`。
- bat 的 `REM` 行只寫 ASCII；巢狀 `if/else` 內不放中文 `echo`（用 `goto`）。
- 技術文件命名為 `DEVDOC.md`，不要另開 TECHNICAL.md 等。

## 地雷 / 刻意不做
- TODO：寫下這個專案特有的坑與「不要做什麼」。

## DEVDOC 索引
- 1 概觀｜2 檔案結構｜3 環境與相依｜4 打包｜5 Icon｜6 使用者資料｜7 測試｜8 踩雷｜9 變更紀錄
