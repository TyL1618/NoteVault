# NoteVault

家用電腦大資料夾裡「散落的記事本」的集中解法：加密筆記本（網址 + 備註 + 選填帳密 + 筆記）、雙擊驗證主密碼、救援碼、網站預覽。一律用**繁體中文**回覆。架構與決策在 `DEVDOC.md`，動工前先讀。

## 怎麼跑
- 一律用專案自己的 `.venv`：`setup_env.bat` 會用 `py -3.14` 建立並照 `requirements.txt` 安裝。
- 開發執行：`.venv\Scripts\python.exe main.py`
- 在這個環境執行 bat 要寫 `.\xxx.bat`。

## 怎麼測 / 打包
- 測試：`.venv\Scripts\python.exe -m pytest`（`test_packaging.py` 守打包規範）。
- 打包：`$env:BUILD_YES=1; .\build_exe.bat` → `dist\NoteVault.exe`（onefile）。bat 結尾有 `pause`，自動化請加 `< NUL`。

## 規範（來自全域 CLAUDE.md，別破壞）
- 只用 `==` 釘死版本；新 `import` 第三方套件要同步補進 `requirements.txt`。
- 打包一律 `pyinstaller NoteVault.spec ...`；onefile、`console=False`、`upx=False`。
- `main()` 必須在建立視窗前呼叫 `SetCurrentProcessExplicitAppUserModelID`；icon 走 `resource_path()`。
- bat 的 `REM` 行只寫 ASCII；巢狀 `if/else` 內不放中文 `echo`。
- 技術文件叫 `DEVDOC.md`。

## 地雷 / 刻意不做
- **不要用使用者真實的 `%AppData%\NoteVault` 做任何測試或截圖**（那是他的加密資料；設 `NOTEVAULT_DATA` 指到暫存資料夾）。不要把 `vault.json` / `nb_*.dat` 放進專案或 git。
- **沒有「寄信重設密碼」**，只有救援碼（原因見 DEVDOC §1）。不要為了方便偷偷把金鑰或救援碼存在明文或別處。
- 改 `vault.py` 的檔案格式前先想遷移：已存在的使用者資料必須仍可解開（`tests/test_vault.py` 守著）。
- 不要加持續動畫（使用者要求安靜、不讓風扇狂轉）；面板用 `fx.Panel` 靜態快取。
- 密碼 / 救援碼不要寫進 log、截圖、commit。

## DEVDOC 索引
- 1 概觀（含密碼與救援設計）｜2 檔案結構｜3 環境與相依｜4 打包｜5 Icon｜6 使用者資料｜7 測試｜8 踩雷｜9 變更紀錄
