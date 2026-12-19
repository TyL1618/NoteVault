# NoteVault 資料夾筆記本 開發文件（DEVDOC）

> 給自己 / 接手者看：架構、模組、資料結構、踩過的坑。由 ProjectScaffold 於 2026-11-30 產生（類型：`pyqt-gui`），同日完成 v0.1.0。
> 加了功能就更新對應章節；章節編號別重排（CLAUDE.md 會引用）。

## 1. 專案概觀
使用者家裡電腦有一個幾百 GB 的大資料夾，各層子資料夾裡各放了一份 Windows 記事本（網址、網站帳密、相關筆記），要找資訊得一層層翻。NoteVault 把這些集中：

- 左側**筆記本清單**（名稱明文、可改名、可拖曳排序）→ 點一下要輸入主密碼（v0.3.5 起點一下就開，不用雙擊）→ 右側顯示該筆記本。
- 筆記本內容：**網址清單**（網址 + 備註，選填帳號 / 密碼）、**預覽面板**（縮圖 / 標題 / 描述）、**筆記**（純文字）。
- 技術：PyQt6 + `cryptography`（AES-GCM）+ 標準庫 `hashlib.scrypt` / `urllib` / `html.parser`。介面風格同 TOEIC（霓虹深色玻璃卡片，`theme.py` / `fx.py`）。

### 密碼與救援（設計決策）
- 隨機 256-bit **DEK** 加密所有筆記本；DEK 被兩把鑰匙各包一份存在 `vault.json`：**主密碼**（scrypt n=2^15,r=8,p=1）與**救援碼**（160-bit 隨機，base32 分 8 組）。改密碼只重包 DEK，不用重新加密資料。
- 忘記密碼 → 救援碼重設。兩者都丟 → 無解（`Vault.wipe_everything()` 清空重來）。
- **刻意沒有「寄信到信箱重設」**：資料是本機加密，信箱能重設就代表金鑰存在別處（要架伺服器 + 金鑰託管），等於削弱加密；所以改成救援碼。若日後真要，需另做 Cloudflare Worker / Supabase 託管並接受風險，先跟使用者討論。
- 筆記本**名稱是明文**（清單不用密碼就能看、能改名）。網址、備註、帳號、密碼、筆記全在密文裡。若要連名稱也藏，需改成解鎖後才顯示清單（會違反「雙擊才要密碼」的原始需求）。
- **v0.3.0 起預設「輸入一次主密碼後，到關閉程式或按鎖定前不再詢問」**（設定 `stay_unlocked`，預設 True，每台裝置各自、不同步）：開別本、進設定、刪除有內容的筆記本都不再問，刪除後也不會把金鑰鎖掉。關掉這個選項才回到舊行為：每次雙擊都驗證（`grace_minutes=0`），或設 N 分鐘免再輸入。重新產生救援碼 / 變更密碼仍會要求輸入（對話框本身要密碼）。取捨：這台電腦解鎖後離開座位，別人就能直接看；要更保守就關掉該選項或用「鎖定」按鈕。
- **刪除**：只有「存過內容」（有 `nb_*.dat`）的筆記本才要密碼，全新空筆記本不用（確認框會註明）；驗證一次後 `DELETE_GRACE_SECONDS`（180 秒）內連續刪除免再輸入，獨立於 `grace_minutes`，鎖定時清零；沒有開著的筆記本時驗證完立刻 `vault.lock()`（刪除不需要金鑰）。可多選一次刪。
- 複製密碼 30 秒後自動清剪貼簿（內容沒變才清）。

## 2. 檔案結構
| 檔案 | 用途 |
|---|---|
| `main.py` | 極薄的進入點（開發 `python main.py`、PyInstaller 入口），只呼叫 `notevault.app.main()` |
| `notevault/app.py` | `MainWindow`（左側清單、開啟 / 鎖定 / 刪除流程、單一執行個體 `QLockFile`、excepthook 寫 `notevault_error.log`） |
| `notevault/vault.py` | **加密儲存層（不依賴 Qt）**：金鑰包裝、密碼 / 救援碼流程、筆記本清單、密文讀寫、`.bak` 備援、原子寫檔 |
| `notevault/schedule.py` / `notevault/schedule_ui.py` | **行程表**：`schedule.py` 是資料規則（不依賴 Qt，與 `docs/nvsched.js` 一致）；`schedule_ui.py` 是桌面版「📅 行程表」頁（`SchedulePage`）與 `EventDialog`，見 §10.8 |
| `notevault/notebook_view.py` | 右側筆記本頁：網址清單 / 搜尋 / 排序 / 增刪改 / 多選複製 / 預覽抓取排程 / 筆記 / 防抖自動儲存（700 ms） |
| `notevault/widgets.py` | `EntryList` + `EntryDelegate`（自繪列：網址在上、備註在下、帳號列）、`PreviewPanel`、`ThumbLabel`、`PreviewTask`（QRunnable） |
| `notevault/dialogs.py` | 設定主密碼、救援碼顯示、驗證、忘記密碼、網址編輯、批次貼上、變更密碼、設定 |
| `notevault/urltools.py` | `full_url` / `sort_key`（主網域→尾碼→子網域→路徑）/ `split_domain`（含 `com.tw`、`co.uk` 二級尾碼）/ `parse_bulk` |
| `notevault/preview.py` | 抓 title / og:* / favicon（只 http/https、512 KB 上限、8 秒逾時） |
| `notevault/winstyle.py` | 系統標題列配色（DWM：`DWMWA_CAPTION_COLOR` / `TEXT_COLOR` / `BORDER_COLOR` + 深色模式）；`TitleBarStyler` 裝在 QApplication，每個頂層視窗 Show 時套用。只改顏色，版面與系統行為不動；Win10 / 舊版 Win11 會被系統忽略 |
| `notevault/theme.py` `notevault/fx.py` | 色盤 + QSS、手繪玻璃 `Panel`（靜態快取，無持續動畫） |
| `version.py` `notevault/app_paths.py` `notevault/settings.py` | 版號；路徑（`vault_dir()` 一律 `%AppData%\NoteVault\`，`NOTEVAULT_DATA` 可覆蓋）；視窗位置等 `config.json` |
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
2. 視窗左上角 / Alt-Tab：`notevault/app.py` 讀 `resource_path('icon.ico')`；spec 的 `datas` 附進包裡
3. 工作列：`main()` 在建立任何視窗前呼叫 `SetCurrentProcessExplicitAppUserModelID(APP_ID)`
- 改圖：編輯 `tools/make_icon.py`，執行後提交 `icon.ico` / `icon.png`。

## 6. 使用者資料
- 加密資料：`%AppData%\NoteVault\vault.json`（金鑰包裝 + 筆記本清單 + 設定）、`nb_<id>.dat`（每本一個密文：`NV1` + 12 byte nonce + AES-GCM，AAD = 筆記本 id，所以密文不能互換）。每次寫入前舊檔複製成 `.bak`；讀取失敗會退回 `.bak`。
- 視窗位置：`config.json`（`user_data_dir()`；開發模式在專案資料夾，已 gitignore）。
- 筆記本內容 JSON：`{"entries":[{"id","url","memo","user","pw","added","meta":{title,description,site,status,error,fetched,image_url,icon(base64 PNG 32px)}}],"notes":"","sort":"asc|desc"}`。`entries` 裡 `kind == "item"` 的不是網址而是**清單項目**（`{id,kind,text,done,added,url:""}`，見變更紀錄 v0.3.6）；`kind == "event"` 的是**行程**（`{id, kind:"event", text, date, start, end, note, done, added, url:""}`，見 §10.8）。網站抓到的**縮圖只存在記憶體**（避免檔案膨脹），favicon 小圖存在 `meta.icon`。使用者自訂縮圖存在 `entry["thumb"]`（base64 JPEG，縮到 720x450 以內，約 30~100 KB，會跟著加密檔一起存）；顯示優先順序：自訂 > 網站抓到的 > 字母圓章。自訂縮圖來源：剪貼簿（Win+Shift+S 截圖）、圖片檔；入口在編輯對話框與預覽面板的「自訂縮圖 ▾」。
- 設計備份功能：設定 →「備份資料到…」複製加密檔；備份仍需密碼 / 救援碼。

## 7. 測試
- `run_tests.bat` 或 `.venv\Scripts\python.exe -m pytest`（47 項，2026-11-30 全過）。GUI 測試用 offscreen + 暫存資料夾，**絕不要拿真實 `%AppData%\NoteVault` 測**。
- 預覽測試用本機 `http.server`，不連外網。
- 沒有自動驗證的：真實網站抓取（各站結構不同）、真人操作手感（Ctrl+點擊多選、拖曳排序）、系統匣 / 高 DPI。

## 8. 踩雷與刻意不做的事
- bat 陷阱：`REM` 只寫 ASCII；巢狀 `if/else` 不放中文 `echo`；開頭 `chcp 65001`。在這個環境跑 bat 要寫 `.\xxx.bat`。
- **雙擊 vs 多選**（網址清單）：雙擊 = 開啟網站；一般點擊會把多選收成單選，所以「多選複製」靠按鈕 / Ctrl+C / 右鍵。
- `QListWidget` 預設雙擊會進入編輯，筆記本清單已關掉（`NoEditTriggers`），改名走 F2 / 右鍵 / 按鈕（`editItem`）。
- 網址儲存使用者輸入的原樣（可能沒有 `https://`）；開啟 / 抓預覽 / 排序時才 `full_url()` 補 scheme；只允許開 http/https。
- 預覽「縮圖」只抓 `og:image` / favicon，沒有真正的網頁截圖（需要內嵌 QtWebEngine，exe 會多 150 MB+，暫不做）。
- 預覽抓取會連到該網站（IP 會被對方看到）；只有使用者點選時才抓，同一次執行同一筆只抓一次。
- 沒做：全域跨筆記本搜尋（要先解鎖全部）、自動閒置鎖定。（雲端同步 v0.2.0 已做，見 §10）

- **PyQt 的 `QListWidgetItem.setData(role, dict)` 會把 dict 轉成 QVariantMap 並「複製」**，之後從 `item.data()` 拿到的是複本，改它不會改到真正的資料（v0.1.0 的「編輯網址」就因此存不進去，v0.1.1 修掉）。所以 `EntryList` 的項目只存 id，用 `entry()` / `entry_of()` 回查原始 dict；`tests/test_window.py::test_edit_entry_persists` 守著。
- 筆記本清單由 `widgets.NotebookDelegate` 自繪：**點選（青色高亮）** 與 **開啟中（`OPEN_ROLE`，粉紅框 + 「開啟中」標籤）** 是兩個獨立狀態——右邊顯示 A、左邊單擊 C 時，A 有粉紅框、C 是青色高亮。
- 點主視窗裡清單以外的地方會取消點選高亮（`MainWindow.eventFilter`；**按鈕（QAbstractButton）不算「別處」**，否則按「刪除」會讓選取跳掉；帶 Ctrl / Shift 的點擊不套用「單選補回」以免破壞多選），只清選取、不動 currentItem，所以「改名 / 刪除」仍知道目標；Qt 特例：目前項目被取消選取後再點它自己不會重新選取，eventFilter 內明確 `setCurrentItem` 補回。
- 筆記本顏色：`vault.NOTEBOOK_PALETTE`（8 色，刻意不含 #ff2d78 粉紅，那是「開啟中」框的顏色）；`add_notebook` 挑用得最少的色，存在 `vault.json` 的 `color` 欄位；舊資料沒有該欄位時 `notebook_color()` 依 id 算出固定色，不用搬移。右鍵「變更顏色」→ `set_notebook_color`。
- 筆記本搜尋框只依名稱篩選（名稱是明文，不需要解鎖）；篩選中關閉拖曳排序、新增筆記本會先清掉篩選。
- 標題列目前是「做法 A」（只改色）。若要完全自繪（把按鈕放進標題列），需 frameless + 處理 `WM_NCHITTEST` 才能保留拖曳 / 貼邊分割 / 縮放，工作量大，尚未做。

## 9. 變更紀錄
- 2026-12-19 v0.6.2（只有桌面版）：介面放大 150% 以上時，網址頁右上工具列（分頁鈕 / 搜尋 / 排序 / 批次 / 新增）被擠到文字被吃掉。改成依寬度折列：寬 ≥ 600 一列、≥ 350 兩列（分頁鈕一列、搜尋 + 按鈕一列）、更窄三列（`NotebookView._place_toolbar()`，只在列數改變時才搬，不會來回重排）。`tests/test_responsive.py` 的工具列測試加上 540 / 617 / 720 寬（對應 200 / 175 / 150%）並改成只比同一列的元件。**已知問題（原本就有，v0.6.0 也一樣）：`pytest tests/test_responsive.py` 整個檔案一起跑會卡死不動（單獨跑單項會過），原因還沒查；分組跑 `test_window*.py`、`test_ui_scale.py` 都過。**
- 2026-12-19 v0.6.1（只有桌面版）：**介面大小 100% / 125% / 150% / 175% / 200%**。起因：24 吋直立螢幕（1080×1920）上字太小、眼睛吃力。設定 → 「介面大小」選倍率，存在這台電腦的 `config.json`（`ui_scale`，不同步），**重新啟動後生效**。做法：`settings.apply_ui_scale()` 在建立 `QApplication` 之前設 `QT_SCALE_FACTOR`，字體、按鈕、間距、固定寬高一起等比放大（不用改各處寫死的 px）；`MainWindow._fit_to_screen()` 把最小 / 目前尺寸夾在螢幕可用的邏輯範圍內（1080 寬開 150% 只剩 720 邏輯像素，不夾的話視窗會超出螢幕）。倍率不在清單內就取最接近的，亂填回 100%；使用者自己設的 `QT_SCALE_FACTOR` 在 100% 時不會被蓋掉。測試：`tests/test_ui_scale.py`。offscreen 實測 1080×1900 在 100/150/200% 版面都不破（無 CJK 字型只能看版面）；**未在實體 24 吋螢幕看過。** PWA 沒動。
- 2026-12-18 v0.6.0：**歌曲用法（桌面版 + PWA）**——清單項目可有「最高音」、排序（加入順序 / 字數 / 最高音 / 名稱）、「我的最高音」顏色標示、批次貼上的「歌曲模式」。起因：使用者的歌曲表與音高表（手機筆記手打）要合併進來。詳見 §10.14。
- 2026-12-18 v0.5.2（桌面版）：修掉清單頁載入 / 每次修改存檔時，畫面閃出一堆超小「NoteVault」視窗的 bug。原因：`ItemRow` 的評分標籤 `QLabel()` 沒帶 parent 就先 `setVisible(True)`，沒 parent 的 widget 被 show 就是獨立視窗（`TitleBarStyler` 還會把它當視窗上色）；有評分的項目有幾筆就閃幾個，每次 `refresh()` 重建列都再閃一輪。已加回歸測試（監看頂層視窗的 Show 事件，必須為零）。**地雷：在 `refresh()` 裡建立的列內 widget 一律要帶 parent 或先加進 layout 再 setVisible。**（PWA 版號 0.5.1 不動，沒有這個問題。）
- 2026-12-18 v0.5.1（只有 PWA）：點清單項目開「編輯項目」面板，可改文字 / 評分 / 分組（補上手機版缺的移分組、補評分）；桌面版不變，exe 仍是 0.5.0。
- 2026-12-18 v0.5.0：**清單批次貼上 + 分組 + 評分（桌面版 + PWA）**。目的：把手機筆記裡手打的片單 / 清單整篇貼進來，不用一筆一筆輸入。詳見 §10.13。
- 2026-12-09 v0.4.1：**行程獨立、不必選筆記本 + 隱藏筆記本**。①新增行程不再強迫選筆記本：預設「不指定」，存到專屬的「行程表」系統筆記本（固定 id `_schedule`，不出現在清單）；「放進筆記本」變成選填。②筆記本可隱藏（可多本）：隱藏的不出現在清單 / 行程表 / 搜尋，連名稱都看不到；設定 → 隱藏筆記本（強制再輸入主密碼）管理，也可在清單右鍵直接隱藏。細節見 §10.9。測試：`tests/test_vault.py`（隱藏 / 系統筆記本）、`tests/test_schedule.py`（獨立行程 / 隱藏）、`tests/test_cloudsync.py`、`tests/js/hidden.test.js`、`tests/js/sync.test.js`。
- 2026-12-08 v0.4.0：**行程表（桌面版 + PWA）**。目標：手機打開點一下，就能一目瞭然近期「哪一天、哪個時段要做什麼」。行程存在筆記本裡（`kind == "event"`），「行程表」頁把所有筆記本的行程集中依日期排列：今天標亮 + 「今天 N 件，還剩 M 件，下一個…」摘要、近 7 天沒行程也列出、逾期未完成的置頂標黃、今天已結束的淡化、完成的畫刪除線；可看 7 / 14 / 30 天或全部。細節與設計取捨見 §10.8。測試：`tests/test_schedule.py`、`tests/js/sched.test.js`（Python 與 JS 用同一份 `schedule_cases.json` 比對）。**「切換帳號」在 v0.3.4 就已經做好（桌面版狀態列 👤、PWA 標題列 👤），這版沒有再動。**
- 2026-12-03 v0.3.6：**清單（購物 / 待辦）+ 指定開啟網站用的瀏覽器**。(1) 筆記本多了第三個分頁「清單」（網址 / 清單 / 筆記）：輸入項目按 Enter 新增、勾選 = 完成（刪除線 + 沉到最下面）、雙擊 / 右鍵修改、✕ 刪除、「全部取消勾選」（重複使用的購物清單）、「清除已完成」；分頁鈕上顯示還剩幾項沒完成。一本筆記本一份清單，要多份清單就多開幾本筆記本。**資料放在 `entries` 裡、用 `kind == "item"` 跟網址區分**：`{id, kind:"item", text, done, added, url:""}`——這樣逐筆合併 / 刪除墓碑 / 衝突規則全部沿用，不用另外加一套同步；`url:""` 是給舊版看的（舊版會當成一筆空網址顯示，不會因缺欄位出錯、也不會在合併時弄丟資料）。**合併特例**：清單項目兩台同時改（例如一邊勾選、一邊改字）→ 留較新的，**不產生「【衝突備份】」副本**（`cloudmerge.py` 與 `nvmerge.js` 都加了 `kind != item` 判斷，`tools/make_merge_fixture.py` 新增兩個共用測資）。網址清單的筆數 / 搜尋 / 批次貼上去重一律只看網址（桌面 `NotebookView._urls()`、PWA `NI.urlsOf`）。桌面版：`notevault/checklist.py`（資料規則 + `ChecklistPage`）；PWA：`docs/nvitems.js`（資料規則，Node 可測）+ `app.js` 的 `listHtml` / `ACT.addItem…`，輸入框在畫面重建時保留打到一半的字與焦點，中文輸入法選字的 Enter 不會誤送出。桌面版分頁鈕多一顆後最小寬度變大，所以窄版門檻 `COMPACT_W` 640→700，且窄版時分頁鈕縮小邊距（不然永遠縮不進窄版）。(2) 設定頁新增「開啟網站使用的瀏覽器」：跟隨系統預設（預設）或指定 Chrome / Edge / Firefox / Brave / Vivaldi / Opera（只列這台電腦找得到的）；雙擊與右鍵（含無痕）都用選的那個。偏好存在這台電腦的 `config.json`（`browser` 欄位，值是 exe 檔名如 `chrome.exe`），不進加密資料、不同步；指定的瀏覽器被解除安裝時退回系統預設並在提示列說明。起因：Windows 預設瀏覽器被改成 Edge 時，無痕開啟會開 Edge（程式照系統設定走，沒有偵測錯）。`browser.py` 新增 `KNOWN_PATHS` / `find_browser` / `installed`，`open_url(..., preferred=)`。測試：`tests/test_checklist.py`、`tests/js/items.test.js`、`tests/test_browser.py`。
- 2026-12-03 v0.3.5：**操作手感調整**。(1) 筆記本清單改成**點一下就開啟**（不用雙擊）：連選取框也拿掉，平常只畫「開啟中」的粉紅框；Ctrl / Shift + 點擊仍是多選（為了一次刪除），這時才畫青色選取高亮（清單的 `multi` 屬性，`NotebookDelegate` 讀它），點一下或點別處就離開多選；方向鍵移動的目前列用淡淡的 hover 樣式表示，Enter 仍可開啟（`itemActivated`）。(2) 網址清單**雙擊 = 用預設瀏覽器開啟網址**（原本是複製；複製改用右鍵 / 「複製」按鈕 / Ctrl+C）。(3) 網址右鍵新增**「無痕開啟網站」**：`notevault/browser.py` 從登錄檔（https 的 UserChoice → ProgId → 開啟指令）找預設瀏覽器，依 exe 檔名決定無痕參數（Chrome / Brave / Vivaldi `--incognito`、Edge `--inprivate`、Firefox `-private-window`、Opera `--private`）；預設瀏覽器不支援或找不到時，退而求其次用有裝的 Edge / Chrome / Firefox / Brave 並在提示列說明。網址以引數陣列傳給瀏覽器（不經 shell），且只接受 http / https，不會被塞入額外參數。測試：`tests/test_browser.py`（假登錄檔與假啟動器，不會真的開瀏覽器）、`tests/test_window.py`。
- 2026-12-03 v0.3.4：**切換帳號（桌面版 + PWA，含註冊）**。每個雲端帳號各有一份獨立的本機密碼庫（各自的主密碼、各自的雲端資料），可隨時切換來看不同帳號的筆記本；帳號之間完全分開，不會互相覆蓋，也不會觸發「雲端是不同密碼庫」。(1) **桌面版**：`notevault/profiles.py`（`ProfileRegistry`，不依賴 Qt）。「預設」那份就是原本的 `%AppData%\NoteVault\`（升級後原有資料不用搬）；之後新增的帳號放 `%AppData%\NoteVault\accounts\<電子郵件>\`（各自的 `vault.json`、`nb_*.dat`、`cloud.json`、`app.lock`）；`profiles.json` 記目前用哪一份與有哪些帳號。`app.main()` 改成迴圈：`MainWindow.switch_account()` 設 `switch_request` 並 close()（走原本的 closeEvent：送出未上傳修改、鎖定），迴圈改開另一個帳號的資料夾，不用重新啟動程式。狀態列左下新增「👤 帳號」按鈕（視窗標題也會顯示目前帳號）→ `cloudui.AccountDialog`：列出帳號、切換、「＋ 新增帳號（登入／註冊）」（沿用 `CloudLoginDialog` 的註冊模式；先在暫存資料夾登入，成功才由 `ProfileRegistry.adopt` 搬進帳號資料夾；同一個電子郵件不會重複建立）、移除本機資料（只刪 `accounts\<id>`，預設與使用中的不能移除）。新帳號沒有密碼庫時走既有的 `first_launch_choice`（建立新的 / 從雲端還原），已登入就不用再輸入一次密碼；在新帳號的歡迎畫面按「離開」會退回預設帳號而不是結束程式。(2) **PWA**：`docs/nvprofiles.js`（純邏輯，Node 可測）定義每個帳號的儲存名稱：預設沿用舊名稱，其他帳號加 `.p.<id>` 後綴（IndexedDB `notevault` / `notevault-lock`、localStorage `notevault.sync` / `notevault.lock`、Supabase 登入 `notevault.auth`）；切換 = 改註冊表的 active 後 `location.reload()`。標題列新增 👤 按鈕、歡迎畫面與設定的雲端區塊也有入口；「新增帳號」可登入或註冊（用該帳號自己的儲存名稱建立暫時的 supabase client，所以登入狀態切過去就在）；全新、什麼都沒有的預設帳號登入 / 註冊會直接用預設那份，不另外開。測試：`tests/test_profiles.py`、`tests/js/profiles.test.js`；`conftest.py` 加了安全網，測試連到真實 `*.supabase.co` 會直接失敗（測試只准連本機假的 Supabase）。⚠ 註冊能不能用取決於 Supabase 後台的「Allow new users to sign up」（目前專案是開的，且開著 Confirm email：註冊後要先點信箱連結；連結預設導向 Site URL＝localhost 會顯示連線錯誤，但帳號其實已驗證，回 App 登入即可）。
- 2026-12-03 v0.3.3：**左欄底部「＋ 新增 / 改名 / 刪除」在最小視窗（左欄 210px）會被吃字**：三顆按鈕改 `padding: 7px 5px`（預設 16px），`tests/test_responsive.py::test_left_panel_buttons_text_is_not_clipped` 用真正的 QSS 守著。**桌面版登入對話框加「註冊新帳號」**（`CloudLoginDialog` 右下角切換，註冊模式多一欄確認密碼；`cloudsync.SupabaseClient.sign_up` 呼叫 `/auth/v1/signup`）。用途：家裡 / 手機用個人帳號、公司電腦用另一個獨立帳號（雲端資料表靠 `auth.uid()` 隔離，帳號之間互看不到）。三種結果：專案沒要求驗證信箱 → 註冊後直接登入；要求驗證 → 拋 `ConfirmNeeded`，提示去信箱點連結再回來登入（重複註冊時 Supabase 會回沒有 `identities` 的假使用者，已當成「已註冊」處理）；專案關閉公開註冊 → 拋 `SignupClosed`，介面說明要去 Supabase 後台暫時開啟「Allow new users to sign up」或直接 Users → Add user。**⚠ 與下面 §10 的「關閉公開註冊」取捨：預設仍是關閉，註冊功能只在你暫時開啟後才會成功；註冊完請關回去**（同專案還有 WealthMatrix / VaultMe / WorkPulse，開著等於任何人拿公開金鑰都能建帳號）。「從雲端還原」的登入框不提供註冊。測試：`tests/test_cloudui_register.py`、`tests/test_cloudsync.py` 的 sign_up 三組。PWA 尚未加註冊。 **同版另外整理專案結構：根目錄 15 個 .py 全進 `notevault/` 套件（`main.py` 的主視窗搬到 `notevault/app.py`，根目錄 `main.py` 變成薄進入點；`version.py` 留在根目錄供 bat 讀取；`app_paths._ROOT` 改為套件的上一層）。**
- 2026-12-02 v0.3.2：**桌面版自適應版面（RWD）**。(1) 縮圖區 `ThumbLabel` 不再固定 180px 高，改成高度跟寬度走（16:9，夾在 96~240px），圖片等比縮放、水平垂直置中、絕不裁切（`fit_rect`；小圖最多放大 2 倍）；沒圖時的字母圓章也依區域縮放。(2) 預覽面板的文字改用 `AutoText`（唯讀 QTextEdit，`WrapAtWordBoundaryOrAnywhere`，高度依寬度計算、最小寬度≈0），長網址會斷行、不再把面板撐寬而被切掉；內容區關掉水平捲軸，一律縮到面板寬度。(3) 六顆操作按鈕改 `ResponsiveButtons`：依面板寬度排成 6 / 3 / 2 / 1 欄（只挑能排滿每一排的約數），並**固定在預覽面板底部、不跟著內容捲動**，永遠完整可見。(4) `NotebookView`：寬度 < 760 改上下分割（清單在上、預覽在下），< 640 工具列按鈕改短字。(5) `MainWindow`：最小視窗 980x560 → 760x520，左邊清單寬度 ≈ 視窗 23%（210~320）；窄視窗工具列按鈕改短字，確保最小視窗下不重疊。另修：`LockPage._submit` 不再呼叫 `processEvents()`（會連帶處理別的事件、重入，曾讓整套測試卡死），改成只重畫按鈕。測試：`tests/test_responsive.py`（縮圖置中不裁切 36 組、長網址斷行、六種寬度下按鈕 / 內容不溢出、分割方向切換、掃過所有視窗寬度不會來回抖動、760~1920 寬度下工具列與按鈕不重疊）。
- 2026-12-02 v0.3.1：桌面版**啟動時整頁鎖定畫面**（`dialogs.LockPage`，中央 `cstack` 第 1 頁；`MainWindow.startup_unlock` 在 `show()` 之前蓋上，主畫面連一格都不會閃）。設定 `stay_unlocked` 開著（預設）時：啟動 / 按「鎖定」/ Ctrl+L 都顯示鎖定畫面，**看不到筆記本清單、沒有「取消」可繞過**，只能 解鎖 / 忘記密碼（救援碼，含清空重來）/ 離開程式；輸入一次主密碼後整次執行開筆記本不再詢問。關掉該設定則回到「雙擊筆記本才問、清單可見」。v0.3.0 曾是「雙擊才問」，後來的第一版 v0.3.1 又只是彈出視窗（取消後主畫面照樣可用），都不符期望。測試：`tests/test_window.py` 新增 3 項（鎖定畫面遮住主畫面、無法繞過、手動鎖定 / 設定關閉）。
- 2026-12-02 v0.3.0：**不用每次輸入密碼 + PWA 全螢幕 + PWA 指紋 / PIN 解鎖**。桌面版新增設定 `stay_unlocked`（預設開，輸入一次主密碼後直到關閉 / 鎖定都不再問）；PWA `manifest.json` 改 `display: fullscreen`（`display_override` fullscreen → standalone → minimal-ui，同 VaultMe）；PWA 新增 `nvlock.js`：開啟 App 先用指紋（WebAuthn PRF）或 6 位數備援 PIN 解鎖，詳見 §10.7。`sw.js` CACHE → `nv-v2`。
- 2026-11-30 v0.2.0：**雲端同步 + PWA**。桌面版新增雲端同步（設定 → 雲端同步 / 狀態列；新電腦可「從雲端還原」）；新增手機 / 電腦網頁版 `docs/`；新增無狀態合併（`cloudmerge.py` ↔ `nvmerge.js`）；`vault.json` 與筆記本內容多了向下相容的同步欄位；Python 與 JS 共用測試資料。詳見 §10。
- 2026-11-30 v0.1.3：筆記本清單可多選（Ctrl / Shift）一次刪除；刪除驗證一次後 3 分鐘內免再輸入；修正按「刪除」按鈕會讓選取高亮消失；確認框改中文按鈕（`dialogs.confirm`）。
- 2026-11-30 v0.1.2：筆記本固定顏色標記（色點 + 左側淡染，右鍵可改色）、筆記本搜尋框。
- 2026-11-30 v0.1.1：筆記本清單「開啟中」粉紅框與點選高亮分開；點其他地方取消高亮；自訂縮圖（貼上截圖 / 選圖片檔）；修掉「編輯網址存不進去」的 bug。
- 2026-11-30：標題列配色（`winstyle.py`），Win11 上與介面融為一體。
- 2026-11-30：v0.1.0 初版——加密筆記本、救援碼、網址清單（主網域排序）、預覽、多選複製、筆記、批次貼上、備份。

## 10. 雲端同步與 PWA（v0.2.0）

**目的**：換電腦 / 電腦壞掉救得回來、手機也能用、多台不衝突。桌面版（PyQt）與手機 / 電腦網頁版（PWA，`docs/`）**並存**，兩邊是同一套格式、同一套協定，用同一個雲端。

### 10.1 架構
- **雲端**：與 WealthMatrix / VaultMe / WorkPulse **同一個 Supabase 專案與帳號**，自己一張表 `notevault(uid, key, payload, rev, updated)`（建表 SQL：`tools/notevault_cloud.sql`，RLS 只能讀寫 `auth.uid() = uid`，**RLS 必須維持開啟、關閉公開註冊**）。URL 與 publishable key 寫在 `cloudsync.py` / `docs/app.js`（公開值）。
- **一個檔案一列**：`key='vault'` = 索引 JSON（不含這台的 `settings`）；`key='nb:<id>'` = 筆記本密文 base64（和 `nb_<id>.dat` 位元相同）。**雲端只有密文，主密碼與 DEK 從不上傳。** 筆記本名稱在索引裡是明文（和本機設計一致），所以 Supabase 後台看得到筆記本名稱。
- **PWA 與桌面版位元相容**：scrypt（n=2^15,r=8,p=1，參數記在 `vault.json` 的 `pw_kdf` / `rec_kdf`）→ AES-256-GCM 包 DEK；JS 自己實作 scrypt（Web Crypto 沒有），`tests/js/crypto.test.js` 用 Python `hashlib.scrypt` 的答案與桌面版真實產生的檔案驗證。PWA 可以直接匯入桌面版的 `vault.json` + `nb_*.dat`（不用重新加密）。
- **離線優先**：兩邊都先存本機，登入雲端後才同步；沒登入完全不連網。PWA 有 Service Worker（網路優先、離線退回快取）。

### 10.2 檔案
| 檔案 | 用途 |
|---|---|
| `notevault/cloudmerge.py` ↔ `docs/nvmerge.js` | **無狀態合併**（純函式，兩份行為必須完全一致）：`stamp_notebook`（蓋時間戳）/ `merge_notebook` / `merge_index` |
| `notevault/cloudsync.py` ↔ `docs/nvsync.js` | 同步引擎（同一個演算法）：Python 用 `urllib` 直接呼叫 Supabase REST/Auth（零新套件）；JS 用注入的 transport |
| `notevault/checklist.py` ↔ `docs/nvitems.js` | **清單（購物 / 待辦）**：資料規則（`kind=="item"`、排序、計數）與桌面版 `ChecklistPage`；JS 版只含資料規則，畫面在 `app.js` |
| `notevault/schedule.py` ↔ `docs/nvsched.js` | **行程表**資料規則（`kind=="event"`：分組 / 排序 / 摘要 / 日期標籤），共用測資 `tests/fixtures/schedule_cases.json`；桌面版畫面 `schedule_ui.py`、PWA 畫面在 `app.js`，見 §10.8 |
| `notevault/browser.py` | 開啟網址：預設瀏覽器偵測（登錄檔）、無痕視窗（各瀏覽器的參數與備案）、網址安全檢查；不依賴 Qt |
| `notevault/profiles.py` ↔ `docs/nvprofiles.js` | **多帳號**：每個雲端帳號各一份獨立的本機密碼庫；預設那份沿用舊路徑 / 舊儲存名稱，其他帳號放 `accounts\<電子郵件>\`（桌面）/ 加 `.p.<id>` 後綴（PWA）。桌面版 `ProfileRegistry`、PWA `createRegistry`，兩邊 slugify 規則一致 |
| `notevault/cloudui.py` | 桌面版：背景同步控制器（防抖 1.5 秒、每 5 分鐘、背景執行緒）、登入 / 狀態對話框、衝突選擇、新電腦「從雲端還原」 |
| `notevault/vault.py` ↔ `docs/nvvault.js` | 加密儲存層；Python 版新增同步用低階介面（`sync_index` / `apply_index` / `adopt_index` / `read_blob` / `write_blob` / `merge_remote_blob`），所有公開方法用 `RLock`（同步在背景執行緒） |
| `docs/nvcrypto.js` `nvurl.js` `nvcloud.js` `app.js` `app.css` `index.html` `sw.js` `manifest.json` | PWA：加密原語 / 網址排序（同 `urltools.py`）/ Supabase 傳輸 + IndexedDB / 介面 / 離線快取 |
| `tests/fixtures/merge_cases.json` `tools/make_merge_fixture.py` | Python 產生、兩邊共用的合併測試資料（173 組，含隨機模擬；改合併規則才重跑） |
| `tests/fixtures/compat/` `tools/make_compat_fixture.py` | 桌面版產生的**測試用**假密碼庫（密碼 `test-password-123`，不是真資料）＋ scrypt 標準答案 |
| `tests/js/*.test.js`、`tests/test_cloudmerge.py` `test_cloudsync.py` `test_window_cloud.py` | 測試（`run_tests.bat` 會一起跑；JS 需要 Node 20+） |

### 10.3 合併規則（不丟資料、可交換、可重複套用：merge(a,b)==merge(b,a)，merge(merge(a,b),a)==merge(a,b)）
筆記本是密文，伺服器合併不了，所以每筆資料自帶時間戳，兩份直接合併，不需要保存「上次同步的明文快照」：
- **網址**：`u`＝最後修改時間(ms)、`p`＝「我是從哪個版本改的」（修改前的 `u`）。刪除留**墓碑** `tomb:[{id,u,p}]`（保留 180 天）。存檔時由 `Vault.save_notebook(stamp=True)` 比對上次存的內容自動蓋章（介面程式不用管）；`meta`（網站預覽快取）不算修改。
- **同一筆兩台都改**：較新的留下；若較新那份的 `p` 早於較舊那份的 `u`（＝不是看過對方版本才改的）→ 較舊的存成 id=`<原id>~c<u>`、備註前綴「【衝突備份】」的副本（確定性 id，所以重複合併不會再生）。**編輯勝過刪除**：刪除墓碑的 `p` 早於存活版本的 `u`＝有人在刪除後（對舊版）編輯過 → 保留。
- **筆記文字**：`notes_u`/`notes_p` 同理；衝突時「較新版 + 分隔線 + 另一版」，不會重複附加。
- **索引**：筆記本逐本合併（名稱 / 顏色以 `nu` 較新者為準；刪除是 `deleted_nbs` 墓碑，永不復活）；`pw_u`/`rec_u` 各自決定用哪一組密碼 / 救援碼包裝（A 換密碼、B 換救援碼兩個都保留）；順序以 `order_u` 較新者為準；`settings` 不同步。`vault_id` 不同 → `VaultMismatch`，**絕不合併**。
- 欄位都向下相容：舊資料沒有 `u/p/vault_id…` 視為 0，`Vault._ensure_sync_fields` 載入時補上並存檔（舊版程式讀新檔案會忽略多出來的欄位）。
- 平手（時間完全相同、內容不同）用內容字串排序決定；Python 與 JS 對「非 BMP 字元（emoji）」的字串比較順序不同，只影響這種幾乎不可能發生的平手。

### 10.4 同步演算法（`Syncer` / `createSync`，逐檔案）
本機記錄每個 key 上次同步的 `{rev, hash}`（`cloud_sync.json` / localStorage `notevault.sync`）。每次：先 `list()` 取遠端版本號 → 先同步索引（取得墓碑）→ 清掉已刪筆記本的雲端列 → 逐本同步。單一 key：
1. 雲端沒有 → `insert`（重複鍵就重來）。
2. 雲端版本比上次同步新：本機沒改 → 直接採用雲端（**不需要金鑰**）；本機也改過 → 需要已解鎖才能合併（沒解鎖就回報 `needunlock`，解鎖後自動補做）→ 合併後若與雲端內容不同再寫回。
3. 雲端沒變、本機改了 → `UPDATE … WHERE rev = 我讀到的`；0 列 = 被別台搶先 → 重讀、合併、再寫（最多 5 次）。
- **新裝置沒有密碼庫 → 直接下載雲端的**，不會建立新的去覆蓋；**兩邊是不同密碼庫 → `mismatch`，兩邊都不動**，讓使用者選「改用雲端 / 用本機覆蓋雲端 / 先不動」（覆蓋要再確認）。
- 為什麼 `Vault.save_notebook(stamp=False)`（合併結果）**不更新** `_last`：`_last` 要代表「介面看到的那一版」，否則介面尚未重新載入就存檔，會把雲端的修改誤判成自己的修改而蓋回去。介面在收到同步完成通知時：若使用者正在打字（`view._dirty`）就先存檔、不重新載入；否則重新載入被改到的那本。

### 10.5 PWA 使用 / 部署
- 檔案在 `docs/`（純靜態，無建置）。**2026-11-30 已把 repo 改公開並部署到 GitHub Pages（來源 `main` 的 `/docs`）：https://tyl1618.github.io/NoteVault/** ，push 後約 1 分鐘生效。改公開前掃過完整歷史（7 個 commit）沒有金鑰 / 真實資料；程式碼本身沒有祕密，資料都是密文，Supabase 金鑰是公開的 publishable key。⚠ repo 是公開的：**絕不能把真實的 `vault.json` / `nb_*.dat` / `cloud.json` / 金鑰 commit 進來**（`tests/fixtures/compat/` 是假資料）。
- 第一次：到 Supabase SQL Editor 執行 `tools/notevault_cloud.sql` 建表；PWA 設定裡用雲端帳號登入。手機：用瀏覽器開網址 →「加到主畫面」。
- PWA 功能：建立 / 匯入（桌面版檔案或備份檔）/ 從雲端還原、筆記本 CRUD + 顏色 + 排序、網址清單（主網域排序、搜尋、批次貼上、多選刪除、複製帳密 30 秒後清剪貼簿、隨機密碼產生）、筆記、閒置自動鎖定（預設 5 分鐘；背景超過 2 分鐘回來也鎖）、改主密碼 / 重產救援碼、下載加密備份。
- PWA **沒有**：網站預覽抓取（瀏覽器 CORS 不允許；只顯示桌面版已存在 `meta.icon` 的小圖示）、自訂縮圖顯示 / 編輯、拖曳排序（用選單「往上 / 往下移」）。（指紋 / PIN 解鎖 v0.3.0 已做，見 §10.7。）
- 改了 `docs/` 內任何檔案要把 `sw.js` 的 `CACHE` 版號 +1。

### 10.6 已知限制 / 沒驗證到的
- **還沒對真的 Supabase 跑過**：所有測試用記憶體假雲端與本機假 Supabase HTTP 伺服器；PostgREST 的實際行為（例如 `Prefer: return=representation` 的 PATCH 在 0 列時回 `[]`）依文件實作。第一次實機同步後請確認 `notevault` 表出現 `vault` 與 `nb:*` 列，且手機 / 電腦互相看得到修改。
- **還沒在實體手機驗證**「加到主畫面」與 Service Worker（內嵌瀏覽器的 127.0.0.1 不能註冊 SW）。
- scrypt（32 MiB）在手機純 JS 約 1~4 秒（電腦 Node 約 0.5 秒），解鎖時會有等待；若太慢可改 PBKDF2（需桌面版配合，因為 DEK 包裝格式要變）。
- 雲端不是唯一備份：Supabase 免費方案專案閒置會暫停，請偶爾下載加密備份（PWA 設定 / 桌面版設定）並另外保存救援碼。
- 單一筆記本太大（含很多自訂縮圖 base64）時上傳整個密文會變慢；之後可把縮圖拆成獨立列。
- 桌面版把雲端登入的 refresh token 存在 `%AppData%\NoteVault\cloud.json`（不存密碼；該 token 只能讀寫你自己的密文列）；PWA 存在瀏覽器 localStorage。

### 10.7 PWA 快速解鎖與全螢幕（v0.3.0）
- **全螢幕**：`manifest.json` 的 `display: "fullscreen"`＋`display_override`；index.html 已有 `viewport-fit=cover`、`apple-mobile-web-app-status-bar-style=black-translucent`、頂欄用 `env(safe-area-inset-*)` 留邊。⚠ 已經「加到主畫面」的人要**移除圖示後重新加入**才會套用新的 display（Android 的 WebAPK 有時會自己更新，但不保證）；iOS 沒有真正的 fullscreen，只有 standalone 配 black-translucent 的滿版效果。
- **快速解鎖（`docs/nvlock.js`，Node 與瀏覽器共用，PIN 部分有 `tests/js/lock.test.js`）**：開啟 App 若已設定 → 蓋一個全螢幕鎖定畫面，指紋自動跳出，失敗或沒有指紋就用 6 位數 PIN；「改用主密碼」可退回原本流程。手動鎖定 / 閒置鎖定 / 背景超過 2 分鐘回來，都會回到這個畫面。
  - **包的是 DEK，不是主密碼**（VaultMe 包的是主密碼）：DEK 外洩不會連帶洩漏使用者可能在別處重複使用的主密碼；改主密碼 / 用救援碼重設都不影響已設定的快速解鎖（DEK 不變）。AES-GCM 的 AAD = `nv-quick:<vault_id>`，所以密碼庫被換掉（「改用雲端的」「清除重來」）後舊包裝自動失效，這兩個流程也會主動 `clear()`。
  - 指紋：WebAuthn PRF 擴充（`rpId = location.hostname`，與 VaultMe 同網域 tyl1618.github.io）；PRF 輸出只在通過生物辨識後取得、不落地。**`user.id` 刻意用 `notevault:<vault_id>`**（同 rpId + 同 user.id 才會互相覆蓋，所以不會蓋掉同網域 VaultMe 的指紋憑證）；**`residentKey` 必須是 `'preferred'`（和 VaultMe 一致）**：v0.3.0 曾寫成 `'discouraged'`，結果 Android 走到不支援 PRF 的螢幕鎖認證器，在 VaultMe 能用的手機上卻顯示「不支援 PRF」（v0.3.2 修，`tests/js/lock.test.js` 守著）。需要 Chrome / Android 較新版本或 iOS 18+；不支援時會提示改設 PIN。
  - **指紋相容模式（gate，v0.3.1）**：很多 Android 手機 / 瀏覽器不支援 PRF（建立時 `prf.enabled` 不成立，或拿不到 PRF 輸出）。這時退到：WebAuthn 驗證指紋（`userVerification: required`）只當**開鎖門檻**，DEK 用一把**不可匯出**的 AES-GCM 裝置金鑰（IndexedDB `notevault-lock` 裡的 CryptoKey）包起來。做法等同 VaultMe，但金鑰讀不出原始位元組、帶不走；缺點：能在該瀏覽器 origin 執行 JS 的人（例如 XSS）不用指紋也能解，所以比 PRF 弱。使用者取消驗證（NotAllowedError）不會退到相容模式，只有「沒有 PRF 輸出」才會；設定時畫面會明講目前是哪種模式（`Quick.status().bioMode` = `prf` | `gate`）。清除瀏覽器資料會讓裝置金鑰消失 → 提示改用主密碼並重新設定。
  - **鎖定畫面不可被繞過（v0.3.1 修）**：「改用主密碼」讓鎖定畫面一直留著，主密碼輸入框疊在它上面（`.overlay` z-index 35 > `.lockscreen` 30），輸入成功才收起，取消 / 輸錯都停在鎖定畫面；PIN 連錯 10 次清除快速解鎖後同樣留在鎖定畫面、只剩主密碼。（修正前：按「改用主密碼」會先收起鎖定畫面，取消就露出首頁。）
  - PIN：PBKDF2-SHA256 310,000 次；連續錯 10 次清除快速解鎖（只能用主密碼）。⚠ 6 位數只有 100 萬種組合，**拿到手機 localStorage 的人可以離線暴力破解 PIN**，所以 PIN 是「方便」不是「強」；指紋（PRF）才是綁定硬體的。VaultMe 同一個取捨。
  - 儲存：`localStorage['notevault.lock']`（`{vid, cred?, pin?, fails, optOut}`，只有密文包裝）。第一次用主密碼解鎖 / 建立密碼庫後會邀請設定；選「略過」就不再問（`optOut`），之後在 設定 →「快速解鎖」開。
  - `Vault.exportDek()` / `unlockWithDek(dek)` 是給這個功能用的；DEK 不寫檔、不上傳。

### 10.8 行程表（v0.4.0）
- **資料**：`{id, kind:"event", text, date:"YYYY-MM-DD", start:"HH:MM"|"", end:"HH:MM"|"", note, done, added, url:""}` 放在筆記本 `entries`（跟清單項目 §9 v0.3.6 同樣手法：逐筆合併 / 刪除墓碑 / 離線編輯全部沿用，不另加同步機制）。`start` 空 = 全天；`end` 必須晚於 `start`，否則視為沒有（`clean_times`）。**日期是本機日曆日字串（不帶時區）**，比較字串即先後；「今天」用本機時間算（JS `todayStr()` 取 `getFullYear/Month/Date`，不是 `toISOString`，否則台灣凌晨會算成昨天）。`url:""` 是給舊版看的（舊版把它當空網址顯示，不會出錯、也不會弄丟）。
- **（v0.4.1 起）行程預設不放在任何一本筆記本，見 §10.9；下面這段是 v0.4.0 的原始設計理由，「放進筆記本」現在是選填。**
- **為什麼放進筆記本、不是獨立的一份**：不用改 `vault.json` 格式與雲端表、舊資料零遷移、同步 / 加密 / 備份全部免費；代價是「行程表」要把每一本都解密讀一遍（筆記本不多，成本可忽略），且新增行程時要選放在哪一本（記住上次選的）。行程表每筆會標筆記本名稱與顏色。
- **規則（`schedule.py` ↔ `nvsched.js`，共用測資 `tests/fixtures/schedule_cases.json`，由 `tools/make_schedule_fixture.py` 產生：128 組 agenda 情境 + 摘要 / 排序 / 日期標籤等）**：`agenda(events, today, days)` 分組——逾期未完成的（日期 < 今天）在最前面 `overdue`；今天起 `days` 天（0 = 全部）依日期分組；**近 7 天即使沒行程也列出**（看得出哪天有空），之後只列有行程的日子；已完成的過去行程不顯示、已完成的今天 / 未來行程照常顯示（刪除線）。同一天排序：全天 → 開始 → 結束 → 加入順序 → id。`summary()`：今天幾件 / 還剩幾件 / 下一個「有時間且沒完成」的行程（正在進行中的算，結束時間 ≥ 現在）。時段（`period`）：全天 / 凌晨 <05 / 上午 <12 / 下午 <18 / 晚上。
- **合併**：兩台同時改同一筆行程 → 留較新的，**不產生「【衝突備份】」副本**（`cloudmerge.NO_CONFLICT_COPY_KINDS` ↔ `nvmerge.js`；那是給網址備註用的）；「改日期 vs 在舊版上刪除」→ 改日期勝過刪除（沿用編輯勝過刪除）。共用合併測資多 2 組。
- **桌面版**：左欄「📅 行程表」按鈕（chip，顯示行程表時是亮的）→ 右邊 stack 第 2 頁 `SchedulePage`。**進入行程表時會先 `view.flush()` 再把筆記本頁清掉（`_open_id = None`）**——否則「筆記本頁手上的 `data`」和「行程表手上的 `data`」是同一本的兩份複本，後存的會蓋掉先存的（`tests/test_schedule.py::test_window_schedule_edit_does_not_get_overwritten_by_notebook_view` 守著）。編輯後立刻 `vault.save_notebook`（`vault.on_change` 會排程雲端同步）。列上的勾選 / 雙擊 / 右鍵都用 `QTimer.singleShot(0, …)` 延後處理：處理完會整頁重建（`scroll.setWidget`），不能在被換掉那一列自己的訊號裡做。雲端同步完成時行程表開著 → `reload()`。對話框用的 `QComboBox / QDateEdit / QTimeEdit / QCalendarWidget` 樣式補進 `theme.py`。
- **PWA**：標題列 📅（`#schedBtn`）+ 側欄「📅 行程表」→ `ACT.agenda`（要先解鎖；有設定指紋 / PIN 就是「開 App → 指紋 → 點 📅」）。`S.agenda`（布林）和 `S.nbId` 互斥，窄螢幕時行程表佔滿畫面、‹ 返回筆記本清單；`allEvents()` 每次用目前的筆記本清單取名稱 / 顏色（改名、刪除後不用重讀）。FAB「＋」新增，底部面板編輯（`<input type=date|time>`，手機會跳原生選擇器）；勾選 / 編輯 / 刪除後 `saveAgendaNb()` → `touched()` 排程同步；同步完成（`onChanged`）行程表開著就重讀所有筆記本。從背景回來（`visibilitychange`）會重畫，所以跨日 / 時間過了「今天」「下一個」會更新。`sw.js` CACHE → `nv-v8`，`nvsched.js` 加進 `SHELL`。**已在 375px 手機寬度與桌面寬度各實測過新增 / 編輯 / 刪除 / 勾選 / 範圍切換 / 返回（內嵌瀏覽器 + 假資料）；尚未在實體手機上驗證。**
- **沒做（可以之後加）**：重複行程（每週三…）、提醒通知（PWA 沒有伺服器推播，離線排程通知不可靠）、月曆格狀檢視、行程可在筆記本之間移動（現在要刪掉重建）、桌面版從某一天直接「在這天新增」。

### 10.9 行程獨立 + 隱藏筆記本（v0.4.1）
- **行程表系統筆記本**：`vault.SCHEDULE_ID = "_schedule"`（JS `NVVault.SCHEDULE_ID`）。它是 `vault.json` 的 `notebooks` 裡一筆真正的筆記本（`system:"schedule"`），內容檔 `nb__schedule.dat` 跟一般筆記本同樣加密 / 合併 / 同步——**所以雲端、合併、備份完全沒改**。選固定 id 而不是隨機 id：兩台裝置離線時各自建立也會合成同一本，不會變兩份。`Vault.notebooks()` **一律不回傳它**（所以所有舊介面程式都不會把它當成筆記本顯示），`schedule_notebook(create=False)` 取得；顯示行程表時不建立（只是看，不該寫檔），第一次新增「不指定筆記本」的行程才 `create=True`。行程 `entries` 規則完全不變（`kind:"event"`），選填放進某本筆記本的行程仍存在那本裡（桌面版 / PWA 兩種來源集中顯示）；編輯時不能換位置（要換就刪掉重建）。獨立行程用中性灰色條、不顯示筆記本標籤。舊版程式（沒更新的 PWA 快取）看得到這一本叫「行程表」，無害。
- **隱藏旗標**：`notebooks[i].hidden = true`（取消隱藏就刪掉這個欄位），改動時跟改名 / 改色一樣更新 `nu` → 沿用 `cloudmerge.merge_index` 的「`nu` 較新的整筆勝出」，**不用改合併規則與共用測資**；旗標會同步，手機版跟著隱藏。`Vault.notebooks(include_hidden=None)`：預設不回傳被隱藏的，除非 `vault.show_hidden`（記憶體內的「暫時顯示」，**`lock()` 會清掉**、不寫檔）或明確 `include_hidden=True`（只有隱藏管理對話框用）。**所有介面一律走 `notebooks()`**，才不會有哪個畫面漏出被隱藏的名稱；`reorder_notebooks` 改成「沒列出的（隱藏的 / 系統的）留在原位」，取消隱藏後順序不亂。
- **介面（桌面版）**：清單右鍵「隱藏選取的 N 本」（Ctrl / Shift 多選）；設定 →「隱藏筆記本…」→ `dialogs.HiddenDialog`（每本一列，👁 顯示中 / 🙈 已隱藏 切換；勾「暫時顯示隱藏的筆記本」）。**進這個對話框一律強制再輸入一次主密碼**（`MainWindow.authenticate(..., force=True)`，不管「解鎖一次後不再詢問」有沒有開），因為它會列出所有名稱，也因為有人坐到你已解鎖的電腦前時不該能一鍵取消隱藏。暫時顯示時清單上隱藏的那幾本標「已隱藏」（`HIDDEN_ROLE`），搜尋框下出現「👁 顯示隱藏中　點此收回」，鎖定 / 關閉程式也自動收回（`lock_all` 偵測到有顯示才重載清單）。隱藏的是「正在開啟的那本」→ 立即關掉右邊的頁面（`_after_hidden_change`）。隱藏的筆記本裡的行程**不顯示在行程表**（`SchedulePage.reload` 只讀 `notebooks()` 回傳的），否則標籤會洩漏名稱。**PWA**：⋯ 選單「隱藏這本」、設定 →「隱藏筆記本…」（`hiddenSheet()`，`askPassword(..., {verifyOnly:true})` 強制再驗證）、側欄「👁 顯示隱藏中」。`sw.js` CACHE → `nv-v9`。
- **限制（誠實說明）**：隱藏只是**畫面上的遮蔽**。筆記本**名稱**一直是明文存在 `vault.json`（也在雲端 `vault` 那列；內容 `nb_*.dat` 才是加密的，見 §1），所以有人直接翻資料資料夾 / 雲端資料表仍看得到名稱；也擋不住拿到你「已解鎖且已暫時顯示」的電腦。要連名稱都加密的話得把名稱移進密文（會改 `vault.json` 格式與清單載入流程，需要遷移），目前沒做。
- **驗證**：Python / JS 單元測試、Python ↔ Node 互通同步（`test_python_and_pwa_sync_with_each_other`）；PWA 另在內嵌瀏覽器（本機 `http.server`、全新的測試密碼庫）實測：零筆記本時新增獨立行程、右鍵隱藏後頁面文字完全找不到該名稱、設定裡隱藏管理錯誤密碼會重問、暫時顯示 / 收回、把行程放進隱藏筆記本後收回就從行程表消失。**未在實體手機驗證。**

### 10.10 PWA 返回鍵（v0.4.2，Android 底部導覽 / 手勢）
- **問題**：PWA 是單頁，沒有任何歷史紀錄，按返回 = 直接離開 App。**目標：除了首頁（筆記本清單）以外，每一層按返回都退回上一層。**
- **做法**（`app.js` 的 `syncHist` / `backOneLayer`）：「層」= 開著的彈出視窗（每個一層）、多選模式、筆記本頁或行程表頁（二選一，算一層）；`layerCount()` 算目前有幾層。進入一層就 `history.pushState`，使用者按返回 → `popstate` → 關掉最上面一層（視窗 → 多選 → 筆記本 / 行程表）。反過來，用畫面上的按鈕關掉一層（取消、‹、完成、鎖定…）時，`render()` 與彈出視窗的開 / 關都會呼叫 `syncHist()`，用 `history.go(-n)` 把多出來的歷史退掉（`histBusy` 旗標吃掉那次自己造成的 popstate），所以歷史永遠和畫面對齊，不會累積。首頁沒有層、不推歷史 → 按返回照常離開 App。
- **救援碼視窗**（`noBack: true`）：按返回 / Esc 都不會關（沒保存就關掉會救不回）；會提示並把歷史補推回去。順便修掉原本 Esc 會關掉救援碼視窗的問題。
- **驗證**：內嵌瀏覽器（本機 `http.server` + 全新測試密碼庫）用 `history.back()` 逐一測：開筆記本 → 返回回清單；彈出視窗 → 返回只關視窗；按取消後再返回不會多退一層；行程表 → 新增視窗 → 返回 ×2；設定 → 帳號；多選模式 → 返回先結束多選再離開筆記本；鎖定後歷史歸零。首頁不會多退。**未在實體 Android 手機驗證。**
- 已知小限制：整頁重新整理後，瀏覽器裡殘留的舊歷史沒辦法清掉（PWA 從桌面圖示冷啟動不會有這個問題）。

### 10.11 PWA 筆記頁版面（v0.4.3）
- 問題：手機上筆記框固定 130px（約螢幕 1/5），沒有網址時下面一大片空白，還有一行「這本還沒有網址…」的提示。
- 現在：**筆記框開著時撐滿剩下的高度**（`.notes{flex:1}`，textarea `resize:none`）；網址清單只佔它需要的高度、最多 40%（`.main:has(> .notes) > .scroll`），沒有網址就整塊給筆記；筆記關著時清單撐滿。**拿掉「這本還沒有網址」提示**（搜尋沒結果的「沒有符合的網址」仍保留）。**搜尋列移到最底部**（`.search-foot`）：離螢幕下緣 18px + `safe-area`，右邊讓出 84px 給 ＋ 浮動按鈕。`sw.js` → `nv-v11`。
- 驗證：內嵌瀏覽器 375×812：筆記框 598px（約 74%）、搜尋列距下緣 18px；有 12 筆網址時筆記 295px / 清單 303px；關閉筆記後清單撐滿。**未在實體手機驗證。**

### 10.12 PWA 手機操作優化（v0.4.4）
- **瀏覽器不要亂跳「已儲存的密碼」**：原因是頁面上有 `type=password` 欄位（含 `index.html` 裡一直藏著的 `#lk-pin-input`），Chrome 會把附近的搜尋 / 新增文字框當成帳號欄，鍵盤上就跳出存好的密碼。做法：`hardenInput()` + `MutationObserver`（`app.js`）——所有輸入框一律 `autocomplete="off"`，**`type=password` 全部改成「遮罩文字框」**（`type=text` + `.pw-mask{-webkit-text-security:disc}`），頁面上不留任何 password 欄位；**只有「解鎖輸入主密碼」那一格**（`askPassword` 非 `verifyOnly`）與雲端登入 / 註冊欄位標 `data-autofill` 保留自動填入。驗證用的主密碼框（隱藏筆記本、刪除、改密碼）不再填入——否則「點一下就進去了」。「顯示 / 隱藏密碼」改切 `pw-mask` class。
- **隱藏筆記本的驗證改成指紋優先**：`strongAuth()`——有設指紋就先跳指紋（`S.quick.unlockBio`），取消 / 沒過 / 沒設才補輸入主密碼。
- **鍵盤蓋住視窗按鈕**：viewport meta 加 `interactive-widget=resizes-content`（鍵盤出現時版面跟著縮），並用 `visualViewport` 設 `--vvh/--vvt`，`.overlay` 高度 / 位置與 `.sheet` 的 `max-height` 跟著可視範圍走（雙保險）；輸入框 `focusin` 後 `scrollIntoView`。
- **筆記本長按多選**：手指壓著筆記本約 0.5 秒（移動超過 10px 或開始捲動就取消）進入多選，之後點一下切換選取；上方列「已選 N 本　全選 / 隱藏（或取消隱藏）/ 刪除 / 完成」。放開手指那一下點擊會被吃掉（`S.suppressClick`），不會順便打開筆記本。多選模式算一「層」，系統返回鍵先結束多選。刪除沿用原本的確認與驗證；取消刪除會保留選取。
- **首頁按返回要按兩次才離開**：`syncHist()` 的目標層數 +1——首頁底下永遠墊一筆「守門」歷史；首頁按第一次返回只彈出「再按一次返回鍵離開 NoteVault」（2 秒內有效，並把守門補推回去），2 秒內再按才 `history.back()` 真的離開。
- 驗證（內嵌瀏覽器 375×812，全新測試密碼庫）：頁面無任何 `type=password`（解鎖提示除外）；解鎖輸入有 `current-password` + `data-autofill`、驗證輸入是遮罩文字框；長按（模擬 pointer 事件）進入多選、釋放不開啟、點選累加、返回鍵結束多選；多選隱藏後名稱從頁面消失；首頁返回一次出現提示且歷史保持、連按兩次離開。**指紋流程、實際軟鍵盤高度、真實長按手感未在實體手機驗證（內嵌瀏覽器沒有指紋與軟鍵盤）。**

### 10.13 清單批次貼上、分組、評分（v0.5.0）
- **資料**：清單項目（`kind == "item"`）多兩個選填欄位 `group`（分組名稱，空 = 未分組）與 `rating`（0～10 的數字）；沒有就**不寫**欄位，所以舊資料與舊版程式不受影響，雲端合併把整筆當內容比較，`cloudmerge.py` / `nvmerge.js` 不用改（`tests/js/items.test.js` 有守「含分組評分的項目兩邊同時改」）。
- **規則只有一份**：`notevault/itemtools.py`（純函式）↔ `docs/nvitems.js`，共用手寫測資 `tests/fixtures/checklist_import_cases.json`（桌面 `tests/test_itemtools.py`、PWA `tests/js/items.test.js` 都讀它）。`checklist.py` 只剩介面，資料規則（`new_item / ordered / counts`）改從 itemtools 匯入。**改解析規則要兩邊一起改，並更新那份測資。**
- **批次貼上格式**：`***影集***` / `=== 水果 ===` / `# 飲料` → 分組標題（之後的項目歸這組；同名標題歸同一組）；`=====`、`-----` → 分隔線略過；行尾 `✓`（也認 ✔ ✅ ☑ √）→ 已完成，`✓` 後面 0～10 的數字 → 評分、不留在名稱裡；行首的項目符號、`1.` 編號、`[x]` / `☑` / `☐` 核取方塊會去掉。**沒打勾的數字一律留在名稱裡**（`沙丘 2`、`魔戒3 8.9` 不會被誤判成評分），避免吃掉片名 / 購物數量。
- **重複略過**：`dedupe_key` = 不分大小寫與空白、去掉含英文字母的括號（`怪醫豪斯 (house)`）與 ` - 英文名` 尾巴，所以手打的「怪醫豪斯 - House」跟筆記裡的「怪醫豪斯 (house)」算同一個；貼上內容自己重複的也略過。年份括號（`沙丘 (2021)`）不去掉。
- **順序**：批次加入時每筆的 `added` 依貼上順序錯開 0.001 秒（`ADDED_STEP`）。不錯開的話同一瞬間建立、排序會退回用隨機 id，順序會亂。
- **顯示**：有任何分組才出現標題列（點一下摺疊 / 展開，只存在記憶體、換筆記本就全部展開）；未分組排最前面（顯示為「未分組」），其餘依最早加入順序；組內「沒完成在上、完成沉底」。沒有任何分組時畫面與 v0.4.4 完全相同。
- **介面**：桌面版清單頁輸入框旁「批次貼上」（`ChecklistImportDialog`，即時顯示偵測結果）、右鍵「評分…」「移到分組…」；PWA 清單頁「批次貼上」按鈕與 ⋯ 選單；**點項目（或 ★ 標籤）開「編輯項目」面板，一次改文字 / 評分 / 分組**（分組欄有現有分組的建議清單，也可輸入新的；v0.5.1 補上）。新手動加的項目都是未分組。
- 驗證：用使用者真實的片單全文（81 行、3 組、21 個 ✓、20 個評分）跑解析：81 行全部解出、數量與 ✓ 數一致、`會計師2` / `刺激1995` / `決勝21點` 等名稱保持原樣；對已手打的 12 筆略過 11 筆重複。這份真實文字**沒有**放進 repo（repo 是公開的），測資是仿格式寫的。

### 10.14 歌曲：最高音、排序、歌曲模式匯入（v0.6.0）
- **為什麼不另做一種分頁**：歌曲表（想練 / 要錄音 / 歌手）與音高表本質上都是「一行一首、可分組」的清單，只缺「最高音」與排序。所以沿用清單項目（`kind == "item"`），多一個選填欄位 `pitch`（`"A4"` / `"#A4"`；沒有就不寫）。分組 = 狀態（要錄音 / 想練…）、歌手另放一組、沒進歌曲表的音高參考歌曲放「音高參考」組。✓ 的意思使用者已經不記得，歌曲模式一律當成「還沒錄」。
- **規則在 `itemtools.py` ↔ `nvitems.js`**（共用測資 `checklist_import_cases.json` 的 `songs_parse / pitch_* / songs_dedupe / sort`）：`parse_pitch`（`a4`、`A#4`、`A♯4` → `A4` / `#A4`，升記號一律放前面）、`pitch_value`（C0 = 0，A4 = 57，可比大小）、`pitch_level`（≤ 我的最高音 = ok；高 1～2 個半音 = edge；更高 = high）、`sorted_items(mode)`、`fill_pitch`。
- **歌曲模式（批次貼上要勾選）**：只有勾選才解析歌名後面的 `\s+#?[A-G]#?[0-8]$`（預設不開，免得購物清單的「維他命 B6」被吃掉）。再貼一次含音名的表：歌名相同的既有項目**只補沒有的最高音、不覆蓋**，不會重複新增（`fill_pitch`）。歌名比對沿用 `dedupe_key`（不分大小寫 / 空白，`Lemon` = `lemon`）。
- **排序**：完成的永遠沉底；字數 = 字元數少的在前、同字數依名稱；最高音由低到高、沒有的最後。**排序方式與「我的最高音」是本機偏好，不同步**（桌面版存 `config.json` 的 `item_sort`（依筆記本 id）與 `top_note`；PWA 存 `notevault.cfg` 的 `itemSort` / `topNote`；預設最高音 `#A4`）。原因：`cloudmerge.merge_notebook` 只會保留 `entries / notes / sort / tomb` 這幾個頂層欄位，要同步筆記本層級的新欄位就得連合併規則與測資一起改，這種顯示偏好不值得。
- **UI**：桌面版清單頁底部「排序」下拉與「♪ 我的最高音」按鈕（有最高音資料才顯示）、右鍵「最高音…」；PWA 清單頁輸入框下方排序下拉與最高音按鈕、「編輯項目」面板多一欄最高音。徽章顏色：綠 = 唱得到、黃 = 勉強、紅 = 太高。
- **地雷（v0.5.2 的教訓）**：`refresh()` 裡建立的列內 widget 一律要帶 parent，或先加進 layout 再 `setVisible`；`pitch_lab` / `rating_lab` 都是 `QLabel(..., self)`。回歸測試 `test_refresh_never_flashes_stray_top_level_windows` 也涵蓋最高音標籤與切換排序。
