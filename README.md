# NoteVault 資料夾筆記本

> （一句話說明這個專案做什麼——請改寫這行）

## 執行與打包

```bat
setup_env.bat          :: 第一次：建立 .venv 並安裝 requirements.txt（build_exe.bat 會自動呼叫）
.venv\Scripts\python main.py
build_exe.bat          :: 打包成 dist\NoteVault.exe（單一 exe）
run_tests.bat          :: 跑測試
```

- 需要 Python 3.14（`py -3.14`），其餘套件由 `.venv` 管理，不依賴電腦全域環境。
- 使用者設定存在 `%AppData%\NoteVault\`（開發模式存在專案資料夾），exe 可以放在任何路徑。

開發者文件請看 [DEVDOC.md](DEVDOC.md)。
