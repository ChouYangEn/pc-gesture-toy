> **預覽版（prerelease）**：GestureToy v{version} 由 GitHub Actions 在 Windows 上自動建置，通過了整套測試、`start.bat check`、
> exe 的自我檢查（`--selftest`），並且在同一台機器上**真的安裝、啟動、跑著的時候升級、跑著的時候解除安裝**過一次；
> 但**還沒有在真的 webcam 上試過**。滑鼠、鍵盤、快捷鍵、設定畫面可以照常用，鏡頭手勢請當成實驗。

## 這是什麼

Windows 上的「生活啟動器」：貼在螢幕右邊的一排發光的球，點一下就開你常用的網址、程式、CLI 指令或快捷鍵；
內容可以在設定畫面裡改。選配用 webcam 比手勢（例如手指由下往上滑叫出選單）。
整個程式只在你的電腦上跑（只聽 `127.0.0.1`）；鏡頭影像只在記憶體裡，不存檔、不上網。

## 下載與安裝

1. 下載下面 **Assets** 裡的 **GestureToy-Setup-{version}.exe**。
2. 雙擊它 → 照著安裝精靈按「下一步」。**不需要系統管理員權限**，裝在你自己的
   `%LOCALAPPDATA%\Programs\GestureToy`；可以勾「建立桌面圖示」「登入 Windows 時自動啟動 GestureToy」。
3. 從 **開始** 功能表的 **GestureToy** 開啟（裝完那一頁也可以直接勾「啟動 GestureToy」）。
   不用裝 Python；鏡頭套件與手部模型都已經在裡面，第一次開鏡頭也不連網。

### 「Windows 已保護您的電腦」（不明的發行者）

這個安裝程式**沒有程式碼簽章**，所以 Windows SmartScreen 第一次會擋下來、寫「不明的發行者」。
確定檔案是從這個 repo 的 Releases 下載的，就按 **「其他資訊」→「仍要執行」**。
想先確認檔案沒有被換過：用最下面的 SHA-256 核對（或下載 `GestureToy-Setup-{version}.exe.sha256`）。

## 用起來

- **`Ctrl + Alt + Space`**：隨時叫出／收起。
- **結束**：右下角系統匣的 GestureToy 圖示 →「結束」。
- **升級**：下載新版的 Setup 直接執行就好——裝在同一個地方、先請在跑的 GestureToy 結束，你的設定都不會動。
- 出錯時會跳訊息框說明原因。懷疑程式本身有問題：開命令提示字元執行
  `start /wait "" "%LOCALAPPDATA%\Programs\GestureToy\GestureToy.exe" --selftest %TEMP%\gesturetoy-selftest.txt`，
  再打開那個檔案看 `[XX]` 的行。

## 你的資料在哪裡（不在程式資料夾裡）

| 什麼 | 在哪裡 |
|---|---|
| 程式 | `%LOCALAPPDATA%\Programs\GestureToy\`（安裝程式管理，升級時整個換掉） |
| 設定檔 `actions.toml`、自動備份、自己上傳的圖示、自己錄的手勢 | `%APPDATA%\GestureToy\`（第一次執行時從範例建立） |
| log、啟動器視窗的瀏覽器設定檔 | `%LOCALAPPDATA%\GestureToy\` |

- **解除安裝**：設定 →「應用程式」→ GestureToy →「解除安裝」（或開始功能表的 GestureToy 按右鍵 →「解除安裝」）。
  它會先請在跑的 GestureToy 結束、刪掉程式，再問你要不要**一併刪除你的設定與資料**——預設是「否」（保留），之後重裝直接沿用。
- 用過原始碼版（`start.bat`）或之前的 zip 版的話，讀的是**同一份**設定。換成安裝版前，先把舊的 zip 版結束（系統匣 →「結束」）、
  刪掉舊資料夾就好。

## 已知限制、還沒驗證的

- **還沒在真的 webcam 上試過**：手勢的門檻與時間（設定檔的 `[gestures]`）可能要依你的鏡頭與光線調整。
- 真的送出按鍵、把視窗叫到前面、貼齊右邊、切換虛擬桌面：CI 只驗了程式路徑，還沒有人在這一版上實際操作過。
- 模擬按鍵送不到「以系統管理員身分執行」的視窗（Windows 的保護，不會繞過）。
- 只支援 Windows 10／11 的 64 位元（x64）。
- 沒有程式碼簽章（見上面的 SmartScreen 說明）。
- 打包進來的第三方軟體與授權全文：安裝資料夾裡的 `THIRD-PARTY-LICENSES.txt`。
