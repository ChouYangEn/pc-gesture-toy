> **預覽版（prerelease）**：GestureToy v{version} 由 GitHub Actions 在 Windows 上自動建置，通過了整套測試、`start.bat check`、
> exe 的自我檢查（`--selftest`）與實際啟動；但**還沒有在真的 webcam 上試過**。滑鼠、鍵盤、快捷鍵、設定畫面可以照常用，
> 鏡頭手勢請當成實驗。

## 這是什麼

Windows 上的「生活啟動器」：貼在螢幕右邊的一排發光的球，點一下就開你常用的網址、程式、CLI 指令或快捷鍵；
內容可以在設定畫面裡改。選配用 webcam 比手勢（例如手指由下往上滑叫出選單）。
整個程式只在你的電腦上跑（只聽 `127.0.0.1`）；鏡頭影像只在記憶體裡，不存檔、不上網。

## 下載與執行

1. 下載下面 **Assets** 裡的 **GestureToy-windows-x64.zip**。
2. （建議）對 zip 按右鍵 →「內容」→ 勾「解除封鎖」→「確定」，裡面的檔案就不會一個一個被 SmartScreen 盯。
3. 解壓到你想放的地方，例如 `C:\Users\me\Apps\GestureToy\`。**整個 GestureToy 資料夾一起留著**：
   `GestureToy.exe` 旁邊的 `_internal\` 是它自帶的 Python 與套件，只複製 exe 是跑不起來的。
4. 雙擊 `GestureToy.exe`。不用裝 Python、不用系統管理員權限；鏡頭套件與手部模型都已經在裡面，第一次開鏡頭也不連網。

### 「Windows 已保護您的電腦」（不明的發行者）

這個 exe **沒有程式碼簽章**，所以 Windows SmartScreen 第一次會擋下來、寫「不明的發行者」。
確定 zip 是從這個 repo 的 Releases 下載的，就按 **「其他資訊」→「仍要執行」**。
防毒軟體偶爾會誤判 PyInstaller 打包的程式；可以先用最下面的 SHA-256 核對檔案沒有被換過。

## 用起來

- **`Ctrl + Alt + Space`**：隨時叫出／收起。
- **結束**：右下角系統匣的 GestureToy 圖示 →「結束」。
- 出錯時會跳訊息框說明原因。懷疑 exe 本身有問題：在 GestureToy 資料夾裡開命令提示字元，執行
  `start /wait GestureToy.exe --selftest %TEMP%\gesturetoy-selftest.txt`，再打開那個檔案看 `[XX]` 的行。

## 你的資料在哪裡（不在 exe 旁邊）

| 什麼 | 在哪裡 |
|---|---|
| 設定檔 `actions.toml`、自動備份、自己上傳的圖示 | `%APPDATA%\GestureToy\`（第一次執行時從範例建立） |
| log、啟動器視窗的瀏覽器設定檔 | `%LOCALAPPDATA%\GestureToy\` |

- **升級**：刪掉舊的 GestureToy 資料夾、解壓新的 zip；設定在 `%APPDATA%`，不會不見。
- 用過原始碼版（`start.bat`）的話，exe 讀的是**同一份**設定。

## 已知限制、還沒驗證的

- **還沒在真的 webcam 上試過**：手勢的門檻與時間（設定檔的 `[gestures]`）可能要依你的鏡頭與光線調整。
- 真的送出按鍵、把視窗叫到前面、貼齊右邊、切換虛擬桌面：CI 只驗了程式路徑，還沒有人在這一版上實際操作過。
- 模擬按鍵送不到「以系統管理員身分執行」的視窗（Windows 的保護，不會繞過）。
- 只支援 Windows 10／11 的 64 位元（x64）。
- 沒有程式碼簽章（見上面的 SmartScreen 說明）。
- 打包進來的第三方軟體與授權全文：`_internal\THIRD-PARTY-LICENSES.txt`。
