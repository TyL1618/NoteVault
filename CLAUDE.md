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
- 改 `notevault/vault.py` 的檔案格式前先想遷移：已存在的使用者資料必須仍可解開（`tests/test_vault.py` 守著）。
- 不要加持續動畫（使用者要求安靜、不讓風扇狂轉）；面板用 `fx.Panel` 靜態快取。
- 密碼 / 救援碼不要寫進 log、截圖、commit。

## 雲端同步 / PWA（v0.2.0，詳見 DEVDOC §10）
- 兩個實作**必須行為一致**：`notevault/cloudmerge.py` ↔ `docs/nvmerge.js`、`notevault/cloudsync.py` ↔ `docs/nvsync.js`、`notevault/vault.py` ↔ `docs/nvvault.js`、`notevault/urltools.py` ↔ `docs/nvurl.js`。改合併規則 → 改兩邊 → `python tools/make_merge_fixture.py` 重產 `tests/fixtures/merge_cases.json` → pytest 與 node 測試都要過。
- 跑測試：`run_tests.bat`（pytest + `node --test "tests/js/*.test.js"`）。Node 24 的 `--test` 不能直接吃資料夾，要用 glob。
- **不要用真實雲端 / 真實 `%AppData%\NoteVault` 測試**：測試一律用暫存資料夾與假 Supabase（`tests/test_cloudsync.py` 的 `FakeSupabase`）。`MainWindow` 的雲端檔放在 `vault.dir` 旁，所以測試不會碰到真實登入。
- 雲端只能有密文；**絕不上傳 DEK / 主密碼 / 救援碼**，也不要把它們寫進 log。`settings` 不同步。
- `Vault.save_notebook(..., stamp=False)` 只給「合併結果」用；一般修改用預設（會自動蓋時間戳）。介面直接改 `data` 後呼叫 `save_notebook` 即可，不用自己管 `u/p`。
- 例外：`tests/fixtures/compat/` 內的 `vault.json` / `nb_*.dat` 是**測試用假資料**（密碼 `test-password-123`），可以進 git。
- PWA 改了 `docs/` 任何檔案要把 `docs/sw.js` 的 `CACHE` 版號 +1（新增 js 檔也要加進 `SHELL`）。PWA 已部署：https://tyl1618.github.io/NoteVault/ （repo 已改**公開**，GitHub Pages 來源 `main` 的 `/docs`；見 DEVDOC §10.5）。因為 repo 公開，任何真實資料 / 金鑰 / token 都不能進 git。
- 在 Supabase 建表：`tools/notevault_cloud.sql`（使用者自己執行；RLS 要開著）。

## v0.3.0（DEVDOC §10.7）
- 桌面版設定 `stay_unlocked`（預設開）：輸入一次主密碼後不再詢問；舊的「每次都問」測試用 fixture 把它關掉。
- PWA `nvlock.js`：指紋（WebAuthn PRF）+ 6 位數 PIN，包的是 **DEK**（不是主密碼）。WebAuthn 的 `user.id` 要保持 `notevault:<vault_id>` 且 `residentKey:'discouraged'`，否則會蓋掉同網域 VaultMe 的憑證。manifest 是 `display: fullscreen`。

## v0.4.0 行程表（DEVDOC §10.8）
- 行程跟清單一樣放在筆記本 `entries` 裡（`kind == "event"`，欄位 `date/start/end/note/done`），不是另外的檔案。`notevault/schedule.py`（規則）↔ `docs/nvsched.js` **必須行為一致**，共用測資 `tests/fixtures/schedule_cases.json`（`python tools/make_schedule_fixture.py` 重產，只有規則改變才重跑）。
- 桌面版 `notevault/schedule_ui.py`（`SchedulePage` 彙整所有筆記本）；PWA 在 `app.js` 的 `agendaHtml` / `ACT.agenda`。顯示行程表時桌面版不同時開著某一本筆記本（避免兩邊各存各的互相覆蓋）。
- 合併：行程跟清單項目一樣不產生「【衝突備份】」副本（`cloudmerge.NO_CONFLICT_COPY_KINDS` ↔ `nvmerge.js`）；網址清單 `_urls()` / `NI.urlsOf` 一律排除 item 與 event。
- 日期是本機日曆日字串 `YYYY-MM-DD`（不帶時區），「今天」一律用本機時間算。

## v0.4.1 行程獨立 + 隱藏筆記本（DEVDOC §10.9）
- 行程預設存在「行程表系統筆記本」（`vault.SCHEDULE_ID = "_schedule"` ↔ `NVVault.SCHEDULE_ID`），**`Vault.notebooks()` 不會回傳它**；`schedule_notebook(create=False)` 取得、第一次新增才 `create=True`。選填放進某本筆記本的行程仍存在那本裡。
- 隱藏旗標是 `notebooks[i].hidden`，改動要更新 `nu`（沿用 `merge_index` 的 `nu` 較新者勝，**合併規則不用改**）。`notebooks(include_hidden=None)`：預設不回傳隱藏的；`vault.show_hidden`（`showHidden`）只在記憶體，`lock()` 會清掉。**所有畫面一律走 `notebooks()`**，別直接讀 `_index["notebooks"]`，否則會洩漏被隱藏的名稱。
- 隱藏管理（桌面 `HiddenDialog` / PWA `hiddenSheet`）一律**強制再輸入主密碼**（`authenticate(force=True)`）。名稱本來就是明文存在 `vault.json`，隱藏只是畫面遮蔽——別對使用者說成「加密了名稱」。

## v0.5.0 清單批次貼上 / 分組 / 評分（DEVDOC §10.13）
- 清單項目的資料規則與批次貼上解析在 `notevault/itemtools.py` ↔ `docs/nvitems.js`，**必須行為一致**，共用手寫測資 `tests/fixtures/checklist_import_cases.json`；改規則兩邊一起改、兩邊測試都要過。
- `group` / `rating` 是選填欄位，沒有就不寫（別寫 `null` / 空字串，會讓兩台比對內容時多出無謂的差異）。
- 這份測資是仿格式寫的；**不要把使用者真實的片單 / 筆記內容放進 repo**（repo 公開）。

## v0.6.0 歌曲：最高音 / 排序（DEVDOC §10.14）
- 項目多選填欄位 `pitch`；排序與「我的最高音」是**本機偏好**（桌面 `config.json`、PWA `notevault.cfg`），刻意不同步（`merge_notebook` 不保留筆記本層級的新欄位）。
- 音名規則（`parse_pitch / pitch_value / pitch_level`）與排序在 `itemtools.py` ↔ `nvitems.js`，同樣共用 `checklist_import_cases.json`。
- 清單列內 widget 一律帶 parent（見 §10.14 地雷）。

## DEVDOC 索引
- 1 概觀（含密碼與救援設計）｜2 檔案結構｜3 環境與相依｜4 打包｜5 Icon｜6 使用者資料｜7 測試｜8 踩雷｜9 變更紀錄｜10 雲端同步與 PWA（10.8 行程表、10.9 行程獨立與隱藏筆記本）
