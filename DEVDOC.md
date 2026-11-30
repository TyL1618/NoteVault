# NoteVault 資料夾筆記本 開發文件（DEVDOC）

> 給自己 / 接手者看：架構、模組、資料結構、踩過的坑。由 ProjectScaffold 於 2026-11-30 產生（類型：`pyqt-gui`），同日完成 v0.1.0。
> 加了功能就更新對應章節；章節編號別重排（CLAUDE.md 會引用）。

## 1. 專案概觀
使用者家裡電腦有一個幾百 GB 的大資料夾，各層子資料夾裡各放了一份 Windows 記事本（網址、網站帳密、相關筆記），要找資訊得一層層翻。NoteVault 把這些集中：

- 左側**筆記本清單**（名稱明文、可改名、可拖曳排序）→ 雙擊要輸入主密碼 → 右側顯示該筆記本。
- 筆記本內容：**網址清單**（網址 + 備註，選填帳號 / 密碼）、**預覽面板**（縮圖 / 標題 / 描述）、**筆記**（純文字）。
- 技術：PyQt6 + `cryptography`（AES-GCM）+ 標準庫 `hashlib.scrypt` / `urllib` / `html.parser`。介面風格同 TOEIC（霓虹深色玻璃卡片，`theme.py` / `fx.py`）。

### 密碼與救援（設計決策）
- 隨機 256-bit **DEK** 加密所有筆記本；DEK 被兩把鑰匙各包一份存在 `vault.json`：**主密碼**（scrypt n=2^15,r=8,p=1）與**救援碼**（160-bit 隨機，base32 分 8 組）。改密碼只重包 DEK，不用重新加密資料。
- 忘記密碼 → 救援碼重設。兩者都丟 → 無解（`Vault.wipe_everything()` 清空重來）。
- **刻意沒有「寄信到信箱重設」**：資料是本機加密，信箱能重設就代表金鑰存在別處（要架伺服器 + 金鑰託管），等於削弱加密；所以改成救援碼。若日後真要，需另做 Cloudflare Worker / Supabase 託管並接受風險，先跟使用者討論。
- 筆記本**名稱是明文**（清單不用密碼就能看、能改名）。網址、備註、帳號、密碼、筆記全在密文裡。若要連名稱也藏，需改成解鎖後才顯示清單（會違反「雙擊才要密碼」的原始需求）。
- 每次雙擊都驗證密碼（`grace_minutes=0`）；設定可改 N 分鐘免再輸入。進設定、重新產生救援碼也要驗證。
- **刪除**：只有「存過內容」（有 `nb_*.dat`）的筆記本才要密碼，全新空筆記本不用（確認框會註明）；驗證一次後 `DELETE_GRACE_SECONDS`（180 秒）內連續刪除免再輸入，獨立於 `grace_minutes`，鎖定時清零；沒有開著的筆記本時驗證完立刻 `vault.lock()`（刪除不需要金鑰）。可多選一次刪。
- 複製密碼 30 秒後自動清剪貼簿（內容沒變才清）。

## 2. 檔案結構
| 檔案 | 用途 |
|---|---|
| `main.py` | 進入點 + `MainWindow`（左側清單、開啟 / 鎖定 / 刪除流程、單一執行個體 `QLockFile`、excepthook 寫 `notevault_error.log`） |
| `vault.py` | **加密儲存層（不依賴 Qt）**：金鑰包裝、密碼 / 救援碼流程、筆記本清單、密文讀寫、`.bak` 備援、原子寫檔 |
| `notebook_view.py` | 右側筆記本頁：網址清單 / 搜尋 / 排序 / 增刪改 / 多選複製 / 預覽抓取排程 / 筆記 / 防抖自動儲存（700 ms） |
| `widgets.py` | `EntryList` + `EntryDelegate`（自繪列：網址在上、備註在下、帳號列）、`PreviewPanel`、`ThumbLabel`、`PreviewTask`（QRunnable） |
| `dialogs.py` | 設定主密碼、救援碼顯示、驗證、忘記密碼、網址編輯、批次貼上、變更密碼、設定 |
| `urltools.py` | `full_url` / `sort_key`（主網域→尾碼→子網域→路徑）/ `split_domain`（含 `com.tw`、`co.uk` 二級尾碼）/ `parse_bulk` |
| `preview.py` | 抓 title / og:* / favicon（只 http/https、512 KB 上限、8 秒逾時） |
| `winstyle.py` | 系統標題列配色（DWM：`DWMWA_CAPTION_COLOR` / `TEXT_COLOR` / `BORDER_COLOR` + 深色模式）；`TitleBarStyler` 裝在 QApplication，每個頂層視窗 Show 時套用。只改顏色，版面與系統行為不動；Win10 / 舊版 Win11 會被系統忽略 |
| `theme.py` `fx.py` | 色盤 + QSS、手繪玻璃 `Panel`（靜態快取，無持續動畫） |
| `version.py` `app_paths.py` `settings.py` | 版號；路徑（`vault_dir()` 一律 `%AppData%\NoteVault\`，`NOTEVAULT_DATA` 可覆蓋）；視窗位置等 `config.json` |
| `NoteVault.spec` / `build_exe.bat` / `setup_env.bat` / `run_tests.bat` | 打包 / 環境 / 測試 |
| `tools/make_icon.py` | 產生 icon（深色底 + 霓虹筆記本 + 鎖孔） |
| `tests/` | `test_vault`（加密）、`test_urltools`、`test_preview`（本機假網站）、`test_window`（GUI 流程）、`test_packaging` / `test_app_paths` |

## 3. 環境與相依
- 一律用專案自己的 `.venv`（`setup_env.bat` 用 `py -3.14` 建立）；**不依賴電腦全域 Python / 套件**。
- `requirements.txt` 全部用 `==` 釘死（PyQt6、cryptography 50.0.2 + cffi + pycparser、pyinstaller、pillow、pytest）。新 `import` 第三方套件要同步補進去。
- 換 Python 版本：改 `setup_env.bat` 的 `PYVER`、刪 `.venv` 後重跑。

## 4. 打包
- `build_exe.bat`：`setup_env` → 顯示版號問 Y/N（`BUILD_YES=1` 可跳過）→ 刪舊 exe → `pyinstaller NoteVault.spec --noconfirm --clean` → 先查 errorlevel 再查 exe 存在。
- 輸出 `dist\NoteVault.exe`（約 40 MB）；onefile、`console=False`、`upx=False`。2026-11-30 實際打包並啟動驗證過（用暫存資料夾）。
- 自動化打包：`BUILD_YES=1 NO_PAUSE=1`，並把 stdin 導到 NUL。

## 5. Icon（三處都要生效）
1. exe 檔案：spec 的 `EXE(icon='icon.ico')`
2. 視窗左上角 / Alt-Tab：`main.py` 讀 `resource_path('icon.ico')`；spec 的 `datas` 附進包裡
3. 工作列：`main()` 在建立任何視窗前呼叫 `SetCurrentProcessExplicitAppUserModelID(APP_ID)`
- 改圖：編輯 `tools/make_icon.py`，執行後提交 `icon.ico` / `icon.png`。

## 6. 使用者資料
- 加密資料：`%AppData%\NoteVault\vault.json`（金鑰包裝 + 筆記本清單 + 設定）、`nb_<id>.dat`（每本一個密文：`NV1` + 12 byte nonce + AES-GCM，AAD = 筆記本 id，所以密文不能互換）。每次寫入前舊檔複製成 `.bak`；讀取失敗會退回 `.bak`。
- 視窗位置：`config.json`（`user_data_dir()`；開發模式在專案資料夾，已 gitignore）。
- 筆記本內容 JSON：`{"entries":[{"id","url","memo","user","pw","added","meta":{title,description,site,status,error,fetched,image_url,icon(base64 PNG 32px)}}],"notes":"","sort":"asc|desc"}`。網站抓到的**縮圖只存在記憶體**（避免檔案膨脹），favicon 小圖存在 `meta.icon`。使用者自訂縮圖存在 `entry["thumb"]`（base64 JPEG，縮到 720x450 以內，約 30~100 KB，會跟著加密檔一起存）；顯示優先順序：自訂 > 網站抓到的 > 字母圓章。自訂縮圖來源：剪貼簿（Win+Shift+S 截圖）、圖片檔；入口在編輯對話框與預覽面板的「自訂縮圖 ▾」。
- 設計備份功能：設定 →「備份資料到…」複製加密檔；備份仍需密碼 / 救援碼。

## 7. 測試
- `run_tests.bat` 或 `.venv\Scripts\python.exe -m pytest`（47 項，2026-11-30 全過）。GUI 測試用 offscreen + 暫存資料夾，**絕不要拿真實 `%AppData%\NoteVault` 測**。
- 預覽測試用本機 `http.server`，不連外網。
- 沒有自動驗證的：真實網站抓取（各站結構不同）、真人操作手感（Ctrl+點擊多選、拖曳排序）、系統匣 / 高 DPI。

## 8. 踩雷與刻意不做的事
- bat 陷阱：`REM` 只寫 ASCII；巢狀 `if/else` 不放中文 `echo`；開頭 `chcp 65001`。在這個環境跑 bat 要寫 `.\xxx.bat`。
- **雙擊 vs 多選**：一般雙擊的第一下會把多選收成單選，所以「多選複製」靠按鈕 / Ctrl+C / 右鍵；Ctrl+雙擊（已多選時）會複製全部選取。
- `QListWidget` 預設雙擊會進入編輯，筆記本清單已關掉（`NoEditTriggers`），改名走 F2 / 右鍵 / 按鈕（`editItem`）。
- 網址儲存使用者輸入的原樣（可能沒有 `https://`）；開啟 / 抓預覽 / 排序時才 `full_url()` 補 scheme；只允許開 http/https。
- 預覽「縮圖」只抓 `og:image` / favicon，沒有真正的網頁截圖（需要內嵌 QtWebEngine，exe 會多 150 MB+，暫不做）。
- 預覽抓取會連到該網站（IP 會被對方看到）；只有使用者點選時才抓，同一次執行同一筆只抓一次。
- 沒做：全域跨筆記本搜尋（要先解鎖全部）、自動閒置鎖定、雲端同步。

- **PyQt 的 `QListWidgetItem.setData(role, dict)` 會把 dict 轉成 QVariantMap 並「複製」**，之後從 `item.data()` 拿到的是複本，改它不會改到真正的資料（v0.1.0 的「編輯網址」就因此存不進去，v0.1.1 修掉）。所以 `EntryList` 的項目只存 id，用 `entry()` / `entry_of()` 回查原始 dict；`tests/test_window.py::test_edit_entry_persists` 守著。
- 筆記本清單由 `widgets.NotebookDelegate` 自繪：**點選（青色高亮）** 與 **開啟中（`OPEN_ROLE`，粉紅框 + 「開啟中」標籤）** 是兩個獨立狀態——右邊顯示 A、左邊單擊 C 時，A 有粉紅框、C 是青色高亮。
- 點主視窗裡清單以外的地方會取消點選高亮（`MainWindow.eventFilter`；**按鈕（QAbstractButton）不算「別處」**，否則按「刪除」會讓選取跳掉；帶 Ctrl / Shift 的點擊不套用「單選補回」以免破壞多選），只清選取、不動 currentItem，所以「改名 / 刪除」仍知道目標；Qt 特例：目前項目被取消選取後再點它自己不會重新選取，eventFilter 內明確 `setCurrentItem` 補回。
- 筆記本顏色：`vault.NOTEBOOK_PALETTE`（8 色，刻意不含 #ff2d78 粉紅，那是「開啟中」框的顏色）；`add_notebook` 挑用得最少的色，存在 `vault.json` 的 `color` 欄位；舊資料沒有該欄位時 `notebook_color()` 依 id 算出固定色，不用搬移。右鍵「變更顏色」→ `set_notebook_color`。
- 筆記本搜尋框只依名稱篩選（名稱是明文，不需要解鎖）；篩選中關閉拖曳排序、新增筆記本會先清掉篩選。
- 標題列目前是「做法 A」（只改色）。若要完全自繪（把按鈕放進標題列），需 frameless + 處理 `WM_NCHITTEST` 才能保留拖曳 / 貼邊分割 / 縮放，工作量大，尚未做。

## 9. 變更紀錄
- 2026-11-30 v0.1.3：筆記本清單可多選（Ctrl / Shift）一次刪除；刪除驗證一次後 3 分鐘內免再輸入；修正按「刪除」按鈕會讓選取高亮消失；確認框改中文按鈕（`dialogs.confirm`）。
- 2026-11-30 v0.1.2：筆記本固定顏色標記（色點 + 左側淡染，右鍵可改色）、筆記本搜尋框。
- 2026-11-30 v0.1.1：筆記本清單「開啟中」粉紅框與點選高亮分開；點其他地方取消高亮；自訂縮圖（貼上截圖 / 選圖片檔）；修掉「編輯網址存不進去」的 bug。
- 2026-11-30：標題列配色（`winstyle.py`），Win11 上與介面融為一體。
- 2026-11-30：v0.1.0 初版——加密筆記本、救援碼、網址清單（主網域排序）、預覽、多選複製、筆記、批次貼上、備份。
