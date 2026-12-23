# 安裝程式（GestureToy-Setup）與 Windows CI

不想裝 Python、不想跑 start.bat 的話：下載 **GestureToy-Setup-x.y.z.exe** → 安裝 → 從**開始**功能表開 GestureToy。
安裝程式是 GitHub Actions 在 Windows 上建的：建完先讓程式自我檢查（`--selftest`），再**真的裝一次、跑一次、跑著的時候升級、
跑著的時候解除安裝**，全部過了才發成 **GitHub Release**（預覽版）。做法照擁有者另外兩個專案 KaraStrum、MuSheefacT 的安裝程式
（[下面有比較](#參考-karastrummusheefact-的做法)）。

- 想從原始碼跑、改程式：照 [README](../README.md) 的 `start.bat`。安裝版與 start.bat 功能一樣，**讀的是同一份設定**。
- 這份文件：怎麼裝、裝到哪裡、怎麼解除安裝、使用者資料放哪裡、`_internal` 是什麼、自己怎麼建、CI 做了什麼、為什麼這樣選。

---

## 下載、安裝、第一次執行

1. GitHub 上這個 repo → 右邊 **Releases** → 最新的 **GestureToy vX.Y.Z Beta (Windows x64)**（標著 Pre-release；**第一個公開的是 v0.4.0**，
   之前的是只有擁有者看得到的 draft）→
   **Assets** → **GestureToy-Setup-X.Y.Z.exe**。旁邊的 `GestureToy-Setup-X.Y.Z.exe.sha256` 與 Release 說明最後一段有它的 SHA-256，
   可以用 `Get-FileHash .\GestureToy-Setup-X.Y.Z.exe` 核對。
2. 還沒發成 Release 的版本（例如還沒改版本號的新 commit）：**Actions** → 左邊 **windows** → 最新一次**綠色勾勾**的 run →
   頁面最下面 **Artifacts** → **GestureToy-Setup-X.Y.Z.exe**（要登入 GitHub；保留 14 天）。
3. 雙擊安裝程式（SmartScreen 會擋一次，見下一節）→ 安裝精靈（繁體中文）→ 選要不要「建立桌面圖示」（預設勾）、
   「登入 Windows 時自動啟動 GestureToy」（預設不勾）→ 安裝。**不需要系統管理員權限**，只裝給你這個 Windows 使用者。
4. 裝完那一頁可以直接勾「啟動 GestureToy」；之後從 **開始** 功能表的 **GestureToy** 開。

### 「Windows 已保護您的電腦」（SmartScreen）

第一次執行安裝程式一定會跳出來，因為它**沒有程式碼簽章**（簽章憑證要花錢、要公司身分），Windows 不知道發行者是誰，
所以寫「不明的發行者」。確定檔案是從**這個 repo 的 Releases（或 Actions）**下載的，就：

**其他資訊** → **仍要執行**。

同一個檔案之後就不會再問；下載新版本的安裝程式會再問一次。裝好的 GestureToy.exe 是安裝程式在你電腦上寫出來的，
不帶「來自網路」的標記，所以開它不會再被 SmartScreen 擋。KaraStrum、MuSheefacT 的安裝程式也一樣沒有簽章、一樣這樣過。

### 防毒軟體說它有問題

PyInstaller 建的 exe 偶爾會被防毒（含 Windows Defender）誤判，因為很多惡意程式也用同一個打包工具的開機程式。
我們已經避開最常見的原因：**不用 UPX 壓縮、用 one-folder（不在暫存資料夾自我解壓）、exe 帶版本資訊**。真的被隔離的話：

1. 先確認安裝程式來自這個 repo 的 Releases／Actions（或你自己用 `tools\build-installer.bat` 建的），SHA-256 對得上。
2. Windows 安全性 → 病毒與威脅防護 → 保護歷程記錄 → 那一筆 → **還原**；再到「排除項目」加入 `%LOCALAPPDATA%\Programs\GestureToy`。
3. 也可以把檔案送給 Microsoft 回報誤判（Microsoft Security Intelligence 的 submit a file 頁面）。

### 跟 start.bat 不一樣的地方

- **沒有黑色主控台視窗**：GestureToy.exe 是視窗程式。啟動器視窗會自己打開；隨時用 **`Ctrl + Alt + Space`** 叫出／收起。
- **出錯時會跳訊息框**：例如設定檔有錯、port 被佔用——原本印在主控台上的字會顯示在框裡，也存在
  `%LOCALAPPDATA%\GestureToy\logs\last-exit.txt`；當掉的話是 `logs\crash.txt`。已經在跑了再開一次，只會把在跑的那個叫到前面。
- **鏡頭不用另外裝**：OpenCV、MediaPipe、手部模型都已經在裡面，第一次開鏡頭也不連網。
- **怎麼結束**：右下角系統匣的 GestureToy 圖示 →「結束」。用一般瀏覽器視窗（`[app] shell = "browser"`）
  時沒有系統匣，請用 工作管理員 → GestureToy → **結束工作**。（主控台版的 start.bat 是關掉黑色視窗。）
- `--doctor`（檢查這台電腦：設定檔、瀏覽器、port）在 exe 裡也能用，套件那幾項會顯示「bundled」；
  `--selftest` 檢查的是這一份程式本身（下面）。

---

## 裝在哪裡、使用者資料在哪裡

| 東西 | 位置 | 誰管 |
|---|---|---|
| 程式 | `%LOCALAPPDATA%\Programs\GestureToy\`：`GestureToy.exe`、`_internal\`、`LICENSE.txt`、`THIRD-PARTY-LICENSES.txt`、`unins000.exe` | 安裝程式（升級時 `_internal\` 整個換掉） |
| 開始功能表、桌面、開機啟動的捷徑 | 你的「開始」功能表（`GestureToy`）、桌面（有勾才有）、「啟動」資料夾的 `GestureToy.lnk`（有勾才有） | 安裝程式 |
| 解除安裝的登錄 | `HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\{C868061E-…}_is1`（只有你這個使用者，不寫 HKLM） | 安裝程式 |
| 你的設定檔 `actions.toml`（與 `backups\`、自己上傳的 `icons\`、自己錄的 `gestures\`） | `%APPDATA%\GestureToy\`（第一次執行時從範例建立；**跟 start.bat 版同一份**） | 你 |
| log（`gesture-toy.log`、`last-exit.txt`、`crash.txt`）、啟動器視窗的瀏覽器設定檔 | `%LOCALAPPDATA%\GestureToy\` | GestureToy |
| 在跑的時候的 `run\instance.json`（pid、執行檔路徑；給 `--stop` 用，沒有秘密） | `%LOCALAPPDATA%\GestureToy\run\` | GestureToy（結束就刪） |
| 手部模型 | 帶在程式裡（`_internal\models\`，每次開鏡頭前驗 SHA-256）；設定檔的 `[camera] model_path` 照樣可以改 | 安裝程式 |

- **程式絕不把東西寫在自己旁邊**（`gesture_toy/paths.py` 決定所有位置；CI 的冒煙測試會檢查程式資料夾跑完沒有多任何檔）。
- 打開設定的資料夾：`Win + R` → 輸入 `%APPDATA%\GestureToy` → Enter（log：`%LOCALAPPDATA%\GestureToy\logs`）。
  設定也可以直接在 GestureToy 的「設定」畫面改。
- 環境變數 `GESTURE_TOY_HOME` 會把設定與本機資料都改到那一個資料夾（測試用）；安裝程式的解除安裝也認得它。

### 路徑裡有中文

台灣很多 Windows 使用者名稱是中文，所以程式資料夾（`%LOCALAPPDATA%\Programs\GestureToy`）、設定、本機資料的路徑
**都可能有中文**；CI 的冒煙測試就裝在名稱有中文與空格的資料夾（runner 的系統編碼是 cp1252，中文全都不在裡面）。
v0.3.0 第一次這樣裝，裝好的 exe 開不了手部模型：MediaPipe 的原生程式在 Windows 上用系統的 ANSI 編碼開檔
（`FileNotFoundError: Unable to open file at …\GestureToy 程式\_internal\models\hand_landmarker.task`）。
之後盤點了每一個把路徑交給原生程式（或 COM）的地方：

| 交給誰 | 怎麼給 | 中文路徑 |
|---|---|---|
| MediaPipe：手部模型 | **Python 讀成 bytes、給 `model_asset_buffer`**（`camera.base_options`，鏡頭與 `--selftest` 都經過它；`test_rules.py` 擋 `model_asset_path`） | 修好了；冒煙測試看裝好的 exe 的 selftest 有沒有「Hand model (bundled, SHA-256 ok, from a non-ASCII folder) loads and runs」 |
| MediaPipe：CA 憑證（`BaseOptions` 自己帶 `certifi` 的路徑） | UTF-8 的路徑 | 沒看到本機模型會讀它（看起來是從網路拿模型才用）；同一個 selftest 從中文資料夾真的建 landmarker、跑一格，讀不到的話那一行會失敗 |
| 手部模型的下載、暫存檔（`.part`）、SHA-256 | Python 的 `open`、`os.replace` | 沒問題（Python 在 Windows 上一律用 Unicode 的 API） |
| OpenCV | 只開鏡頭（裝置編號）；隱私規矩本來就不准 `imwrite`／`VideoWriter`，也沒有 `imread`（`tools/perf_report.py` 用 `imdecode` 解 Python 讀的 bytes） | 沒有路徑 |
| pywebview／WebView2 | `private_mode`：資料夾是 pywebview 自己在 `%TEMP%` 開的，經 .NET 的字串（Unicode）給 WebView2；視窗圖示用 `ExtractIconW` | 沒問題 |
| pythonnet（`clr_loader`） | `Python.Runtime.dll` 的路徑用 UTF-8 給它自己的載入器 | selftest 的「pythonnet loads」在冒煙測試裡就是從中文資料夾載入 |
| 系統匣圖示（pystray） | 存成暫存的 .ico、`LoadImageW` | 沒問題 |
| Win32（`win32.py`、`instance.py`、launcher 的訊息框） | 全部是 `…W` 的 API；`win32.py` 不碰任何圖示或檔案路徑 | 沒問題 |
| 子行程、開檔案與網址 | argv list（`CreateProcessW`）、`os.startfile`（`ShellExecuteW`） | 沒問題 |
| 安裝程式的 `[Code]`：「啟動」資料夾的捷徑開的是不是這一份 | `Shell.Application` 讀捷徑的目標（Unicode）；原本的 `WScript.Shell` 走 ANSI，讀成 `??`、永遠對不上 | 修好了；冒煙測試升級時拿掉「自動啟動」，看捷徑有沒有被刪 |
| `tools/autostart.ps1`（原始碼版的開機啟動） | 用 `WScript.Shell` 建捷徑（ANSI） | **沒有修、沒有驗**：系統編碼（cp950）有的字（常用的繁體中文）應該沒問題；沒有的字（Big5 以外的罕用字）目標可能會壞。只影響原始碼版 |

新的地方要把路徑交給原生程式：先想能不能給 bytes；不行就要在冒煙測試（中文資料夾）裡真的跑到它。

### 升級

**下載新版的 GestureToy-Setup 直接執行就好**：同一個 AppId，所以它認得已經裝了、裝回同一個資料夾、沿用你上次勾的選項；
GestureToy 正在跑的話，它會先請它結束（`GestureToy.exe --stop`，見下）。設定與資料不在程式資料夾裡，不會動到。

從之前的 **zip 版（v0.2.0）** 換過來：先把它結束（系統匣 →「結束」）、刪掉解壓出來的資料夾，再裝 Setup。設定在 `%APPDATA%`，會直接沿用。

### 解除安裝

設定 →「應用程式」→ GestureToy →「解除安裝」（或開始功能表的 GestureToy 按右鍵 →「解除安裝」）。它會：

1. 先請在跑的 GestureToy 結束（`--stop`）；
2. 刪掉程式資料夾、開始功能表／桌面／開機啟動的捷徑、解除安裝的登錄；
3. **問你要不要一併刪除你的設定與資料**（`%APPDATA%\GestureToy` 與 `%LOCALAPPDATA%\GestureToy`），**預設「否」＝保留**，
   之後重裝（或改用 start.bat）直接沿用。選「是」也只刪 GestureToy 自己寫的東西（`actions.toml`、`backups`、`icons`、`gestures`、
   `logs`、`browser-profile`、`models`、`run`），而且只在資料夾名稱是 `GestureToy` 時；你自己放進去的檔案留著。

- 靜默解除安裝（`unins000.exe /VERYSILENT`）一律**保留**；加 `/DELETEUSERDATA` 才刪（給測試用）。
- 已經結束的 GestureToy 留下的 `run\` 一律清掉（那不是你的資料）。

### 開機自動啟動

安裝時勾「登入 Windows 時自動啟動 GestureToy」＝在你的「啟動」資料夾放 `GestureToy.lnk`。原始碼版的 `tools\autostart.ps1`
用的是**同一個資料夾、同一個檔名**，所以永遠只有一個（後設的那個贏）。升級時把勾拿掉，安裝程式只會刪「開的是這一份安裝版」的那個捷徑，
開原始碼版的不動。解除安裝會一起刪掉安裝程式建的捷徑。

### 安裝程式怎麼請在跑的 GestureToy 結束：`--stop`

照 KaraStrum、MuSheefacT 的做法，安裝與解除安裝前先跑程式自己的 `GestureToy.exe --stop`（`gesture_toy/instance.py`）：
GestureToy 跑起來時建一個 Windows 的具名事件（名字帶程式資料夾的雜湊，只認同一個資料夾的那一份），`--stop` 發這個事件，
GestureToy 走跟系統匣「結束」一樣的路收尾，`--stop` 等到它真的結束；15 秒還在，才照 `run\instance.json` 的 pid 強制結束，
而且只結束執行檔確實是同一個檔的行程。沒有新的 HTTP 端點、token 不落地（docs/security.md「安裝程式請它結束」）。
v0.2.0（zip 版）沒有 `--stop`，安裝程式不會叫它（看 exe 的版本資訊）。

---

## exe 怪怪的：自我檢查

```bat
start /wait "" "%LOCALAPPDATA%\Programs\GestureToy\GestureToy.exe" --selftest %TEMP%\gesturetoy-selftest.txt
type %TEMP%\gesturetoy-selftest.txt
```

它檢查的是**這一份程式**（不開鏡頭、不開視窗、不連網）：使用者資料夾寫不寫得進去、每個模組載不載得起來、
網頁檔案在不在、手勢庫、`--stop` 用的訊號建不建得起來、設定檔讀不讀得懂、本機 server 真的起一次（首頁、靜態檔、API）、
OpenCV 與 MediaPipe 的原生程式庫、打包進去的手部模型（驗 SHA-256、真的載入跑一張空白畫面）、選配的 pywebview／pystray。
一行一個結果，跟 start.bat 一樣 `[OK]`／`[!!]`／`[XX]`／`[--]`；全部過了結束碼是 0。exe 沒有主控台，所以結果寫進你給的檔案。

---

## `_internal` 是什麼？為什麼不「build 乾淨」成一個檔？

**`_internal\` 就是 GestureToy 自己帶的 Python**：python312.dll、FastAPI／Uvicorn、OpenCV、MediaPipe（`libmediapipe.dll`）、
numpy、pywebview 與 WebView2 的組件、網頁檔、手部模型。`GestureToy.exe` 只是一個小小的啟動器（PyInstaller 的 bootloader）＋
壓縮過的 Python 程式碼，沒有 `_internal` 它跑不起來。

- **為什麼叫 `_internal`**：PyInstaller 6.0 起，one-folder 模式把「exe 以外的所有檔」收進一個 *contents directory*，預設名字就是
  `_internal`（spec 的 `contents_directory` 可以改名）。6.0 以前這一千多個檔是直接散在 exe 旁邊的；收進一個資料夾，
  打開程式資料夾才只看到一個 exe。改名沒有好處（反而跟所有 PyInstaller 的文件對不上），所以保留預設。
- **為什麼不用 one-file（單一個 exe）**：one-file 是把同一包東西塞進 exe，**每次啟動**再解壓到 `%TEMP%`——
  GestureToy 要常駐、要開機啟動，每次多等好幾秒（MediaPipe＋OpenCV 兩百多 MB）、防毒最常盯「把自己解壓到暫存資料夾再執行」、
  暫存資料夾被清理工具清掉或被鎖住時還會啟動失敗。
- **安裝程式讓它隱形**：使用者拿到的是**一個** `GestureToy-Setup-x.y.z.exe`；裝好之後從開始功能表開、升級就是執行新的 Setup、
  解除安裝在「應用程式」裡——`_internal` 待在 `%LOCALAPPDATA%\Programs\GestureToy\` 裡，跟任何安裝好的程式的 DLL 資料夾一樣，
  使用者從來不用碰它、不用「記得整個資料夾一起帶著」。升級時安裝程式把它整個換掉（不會殘留舊版的檔）。
- **build 本身也變乾淨了**：見下面「瘦身」——PyInstaller 會把套件附帶、但 GestureToy 永遠不會載入的東西一起收進來，
  現在建置時就拿掉。

---

## 自己建：`tools\build-installer.bat`

在 Windows 上雙擊 `tools\build-installer.bat`（第一次約 10 分鐘，之後快很多）。它做的事跟 CI 一樣：

1. 找 Python 3.12（3.11～3.14 也可以，會提醒你 CI 用的是 3.12）。沒有的話：`winget install -e --id Python.Python.3.12 --scope user`。
2. 在 repo 資料夾建 `.venv-build`（**不是** `.venv`：那個是 start.bat 的，兩個互不干擾）。
3. `pip install` 每一個 `requirements*.txt` 加上 `packaging\requirements-build.txt`（PyInstaller 版本釘死）。
4. **Inno Setup**：`packaging\build.ps1 -FindIscc` 說它找到的 `ISCC.exe`（PATH、Inno Setup 6 的安裝登錄）；沒有的話是 `[!!]`——
   不用處理，第 7 步會下載**固定版本的 Inno Setup 6.7.4**（核對 SHA-256 與數位簽章）解到 `build\installer\tools\` 直接用
   （portable，不寫登錄、不建捷徑、什麼都不裝）。想自己裝也可以：`winget install -e --id JRSoftware.InnoSetup`。
5. `PyInstaller packaging\gesture_toy.spec`：第一次會用跟程式一樣的固定網址＋SHA-256 下載手部模型（存在 `build\model\`）。
6. 跑建好的 `GestureToy.exe --selftest`（用 `build\selftest-home`，不碰你真的設定），過了才往下。
7. `packaging\build.ps1` 用 Inno Setup 編譯 `packaging\gesture_toy.iss`，寫出安裝程式與它的 `.sha256`。

產物：**`dist\GestureToy-Setup-X.Y.Z.exe`**（給別人的就是它）、`dist\GestureToy-Setup-X.Y.Z.exe.sha256`、
`dist\GestureToy\`（安裝程式的原料：建出來的程式資料夾）。`build\`、`dist\`、`.venv-build\` 都不進版控。
建之前要先關掉從 `dist` 執行中的 GestureToy.exe（資料夾在用就換不掉）。

**先試裝、不碰你真的開始功能表與設定**：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File packaging\smoke_test.ps1
```

它把 `dist\` 最新的安裝程式靜默裝到 `%TEMP%\gesturetoy-smoke\` 底下**名稱有中文與空格**的資料夾（`%APPDATA%`、`%LOCALAPPDATA%`
也指到那裡、`/NOSHORTCUTS` 不建捷徑），跑一遍 CI 的同一套檢查（下面的表），最後解除安裝；結束碼＝失敗的項目數。
這台電腦真的裝了 GestureToy 時它會拒絕（同一個 AppId，會被它換掉）。

`packaging\build.ps1` 的參數：`-AppDir`（預設 `dist\GestureToy`）、`-OutDir`（`dist`）、`-WorkDir`（`build\installer`）、
`-Iscc`（指定 ISCC.exe）、`-PinnedInno`（不找已經裝的，一律用固定的 6.7.4；CI 用）、`-MaxMB`（安裝程式超過就失敗，預設 120）、
`-FindIscc`（只說 ISCC 在哪）。版本只從 `pyproject.toml` 來（跟 `gesture_toy/__init__.py` 不一樣就失敗）。

不在 Windows 上（只為了檢查 spec 有沒有漏東西；建出來的是那個系統的程式，不是 exe，也包不了安裝程式）：

```bash
python -m pip install -r requirements.txt -r requirements-camera.txt -r packaging/requirements-build.txt
python -m PyInstaller --noconfirm --clean --workpath build/pyinstaller --distpath dist packaging/gesture_toy.spec
GESTURE_TOY_HOME=/tmp/gt dist/GestureToy/GestureToy --selftest selftest.txt
```

### 打包了什麼

`packaging/gesture_toy.spec`（開頭有完整說明）：

- `gesture_toy` 的每一個模組與資料檔（`collect_submodules`／`collect_data_files`：之後新增的模組、網頁檔也不會漏）。
- `config/actions.example.toml`（第一次執行時複製成 `%APPDATA%\GestureToy\actions.toml`）、手部模型 `models/hand_landmarker.task`。
- MediaPipe：資料檔＋原生程式庫 `mediapipe/tasks/c/libmediapipe.dll`（它用 `importlib.resources`＋`ctypes` 載入，
  PyInstaller 自己看不到，spec 明寫 `collect_dynamic_libs`）；OpenCV、numpy、matplotlib（mediapipe 一 import 就載它，只帶 Agg）。
- pywebview、pystray（＋pythonnet）：**有裝才帶**——懸浮視窗、系統匣是選配，沒裝照樣建得起來。
- `THIRD-PARTY-LICENSES.txt`：被打包進去的每一個套件與 Python 本身的授權全文（`packaging/notices.py` 從 PyInstaller
  實際收進去的模組反查套件），以及本專案的 `LICENSE.txt`。安裝程式把這兩個檔放在**安裝資料夾的最上層**。
  套件 metadata 以外也被散布的，一樣寫進去：
  - **手部模型** `hand_landmarker.task`：名稱、來源網址、SHA-256，授權 Apache-2.0（Google 官方的 model card 寫的；全文＝`LICENSE.txt`）。
  - **WebView2 SDK**（pywebview 自己帶的 `Microsoft.Web.WebView2.Core.dll`、`…WinForms.dll`、`WebView2Loader.dll`）：
    微軟的 BSD 式授權與 NOTICE，原文從 NuGet 套件 `Microsoft.Web.WebView2` 拿、放在 `packaging/third_party/`（來源與版本寫在那裡的 README）。
    pywebview 升級、帶的 SDK 換版本時要一起換。
  - **pystray**（LGPL-3.0）：`COPYING`＋`COPYING.LGPL` 兩份全文；spec 用 `module_collection_mode={"pystray": "py"}`
    把它收成一般的 `.py` 檔（`_internal\pystray\`），不壓進 PYZ，使用者換得掉自己改過的版本（LGPL 的要求）。
- 入口是 `packaging/launcher.py`：視窗程式沒有主控台，它負責「出錯時跳框＋寫 log」，`--selftest`、`--stop` 時絕不跳框。
- 圖示 `packaging/gesture_toy.ico` 是原創的（一顆發光的球、往上滑的箭頭與拖影、一顆小星，顏色跟網頁一樣），
  由 `packaging/make_icon.py` 畫出來；改圖就改那支程式再跑一次。安裝程式、捷徑、「應用程式」清單都用 exe 裡的這個圖示。

### 瘦身：拿掉永遠不會載入的檔

PyInstaller 照「誰 import 了誰」收檔，套件附帶的外掛、範例、別的 CPU 架構用的 DLL 也一起進來了。
`packaging/prune.py` 列出每一條規則與理由，spec 在 COLLECT 之前套用、寫出 `build\pruned.txt`（CI 的 summary 也看得到）：

| 拿掉 | 大小 | 為什麼可以 |
|---|---|---|
| `cv2\opencv_videoio_ffmpeg*.dll` | 41 MB | OpenCV 讀影片檔、網路串流用的 FFmpeg 外掛；鏡頭用 DirectShow 開、打不開再換 Media Foundation（`gestures/camera.py`），兩個都內建在 OpenCV 裡，不會載入它 |
| `mediapipe\tasks\c\dxcompiler.dll` | 18 MB | DirectX 著色器編譯器，只有 MediaPipe 的 GPU 路徑會動態載入；手部模型跑在 CPU，`libmediapipe.dll` 的 import 表裡沒有它 |
| Pillow 的 AVIF／WebP／Tk | 8 MB | Pillow 只拿來畫系統匣圖示；那些外掛缺了它自己會接住 |
| matplotlib 的範例資料、工具列圖示、DejaVu Sans 以外的字型 | 6 MB、160 個檔 | MediaPipe 一 import 就載 matplotlib，但從不畫圖 |
| PortAudio（sounddevice） | 2 MB | MediaPipe 的錄音功能；GestureToy 不錄音（spec 直接排除 sounddevice，MediaPipe 會接住 ImportError） |
| `tzdata\` | 0.5 MB、**605 個檔** | pydantic 在 Windows 上依賴的時區資料庫；GestureToy 沒有任何時區欄位 |
| `ucrtbase.dll`、`api-ms-win-*.dll` | 2.4 MB、44 個檔 | Windows 10 起內建的 Universal CRT；Windows 10 一律用系統的那份（安裝程式要求 Windows 10） |
| WebView2／pythonnet 的 32 位元與 ARM64 版 | 0.3 MB | GestureToy 只建 x64 |

**手部模型、網頁、範例設定、任何授權檔永遠不准被拿掉**（`prune.NEVER`，有測試）。拿掉之後能不能用，由建好的 exe 跑
`--selftest`（真的 import MediaPipe 與 matplotlib、載入手部模型、起一次 server）＋安裝冒煙測試來證明。

| | 檔案 | 大小 |
|---|---|---|
| v0.2.0（zip 版） | 1018 個 | 356.5 MB（zip 145 MB） |
| 同一組套件，套上這些規則（`python packaging/prune.py GestureToy-windows-x64.zip` 量的） | 185 個 | 277.3 MB（LZMA2 壓縮約 80 MB） |
| v0.3.0 實際 | CI「Build the installer」的 summary 與 `installer` annotation | 同左 |

`python packaging/prune.py dist\GestureToy` 可以量任何一份建好的程式。再往下最大的是 `cv2.pyd`（opencv-contrib，117 MB）：
換成 `opencv-python-headless` 可以再省幾十 MB，但 MediaPipe 宣告依賴的就是 opencv-contrib-python，硬換等於裝一組 pip 認為壞掉的套件，
所以先不做。

---

## 參考 KaraStrum／MuSheefacT 的做法

擁有者另外兩個專案的安裝程式（`packaging/karastrum.iss`＋`build.ps1`＋`smoke_test.ps1`、`packaging/musheefact.iss`＋同樣的三件）。
它們做了什麼：

- **不用 PyInstaller**：帶一份可攜式 CPython 3.11（python-build-standalone，固定網址＋SHA-256，刪掉 `*.pdb`、`include\`、`libs\`、
  測試）＋原始碼，捷徑是 `python\pythonw.exe app\launcher.pyw`（一個 tkinter 小視窗＋瀏覽器）。安裝資料夾是 `python\`＋`app\`。
  KaraStrum 的大套件（PyTorch、模型）第一次啟動時才在設定頁下載；MuSheefacT 在建置時就把 wheel（雜湊鎖定）裝進那份 Python。
- **Inno Setup 6.7**：「目前使用者」安裝（`PrivilegesRequired=lowest`，`{autopf}`＝`%LOCALAPPDATA%\Programs\<名稱>`）、x64、
  Windows 10 以上、modern 精靈、`lzma2/ultra64` solid 壓縮、**只有繁體中文**（固定版本的非官方 `ChineseTraditional.isl`，補上它缺的三則訊息）。
- **升級**：固定的 AppId＋`UsePreviousAppDir`、`[InstallDelete]` 把程式資料夾整個換掉；`CloseApplications=no`，改在
  `PrepareToInstall`／`InitializeUninstall` 跑程式自己的 `launcher.pyw --stop`（run 檔裡的 port、token、PID；逾時才照 PID 結束，
  而且要比對執行檔）。
- **捷徑**：開始功能表直接放一個（沒有資料夾頁）、桌面可選（預設勾）、裝完可以直接啟動；MuSheefacT 多一個 `/NOSHORTCUTS` 給測試。
- **解除安裝**：自己在 `%LOCALAPPDATA%` 寫的東西逐項刪（只刪自己建的、資料夾名稱要對、認得環境變數覆寫），使用者的曲庫**問了才刪、預設保留、靜默一律保留**。
- **`packaging\build.ps1`**（Windows PowerShell 5.1、ASCII）：每個下載都固定網址＋SHA-256（curl.exe 重試）；找 `ISCC.exe`（參數、PATH、登錄），
  找不到就下載 Inno Setup 6.7.4、驗 Authenticode、portable 解開；把 `.iss` 轉成 UTF-8 BOM＋CRLF 的副本再編；寫 `<安裝檔>.sha256`
  （`<sha256> *<檔名>`）；超過 `-MaxMB` 就失敗；版本來自 `__version__`，`VersionInfoVersion` 只取數字。
- **`packaging\smoke_test.ps1`**：靜默裝到名稱有中文與空格的資料夾（資料夾也用環境變數導過去）、檢查、`--stop`、靜默解除安裝、
  確認程式、登錄、捷徑都清掉而使用者資料還在；真的裝了就拒絕；結束碼＝失敗數。
- **發版**：在擁有者電腦上建、手動 `gh release create`（安裝檔＋`.sha256`；MuSheefacT 另放一份固定檔名的 `MuSheefacT-Setup.exe`
  給 `releases/latest/download/` 的連結用）；沒有 CI、沒有可攜 zip、沒有程式碼簽章（文件教怎麼過 SmartScreen）。

GestureToy 怎麼對應：

| | 參考專案 | GestureToy | 為什麼 |
|---|---|---|---|
| 程式本體 | 可攜 CPython＋原始碼（`python\`＋`app\`） | **PyInstaller one-folder**（`GestureToy.exe`＋`_internal\`） | GestureToy 的介面就是它自己常駐的視窗與系統匣：行程叫 GestureToy.exe，Windows 的「相機隱私權」、工作管理員、開機啟動清單都顯示它的名字與圖示（換成 pythonw.exe 會全部變成「Python」）；鏡頭那一大包要離線就能用，而這一包 PyInstaller 版已經在 CI 上用 `--selftest` 驗過。`_internal` 由安裝程式藏起來（上面） |
| 安裝程式設定 | 見上 | **照做**：per-user、`{autopf}`、x64、Win10、modern、lzma2/ultra64、只有繁中＋同一個固定的 isl 與三則補充訊息、`ShowLanguageDialog=no` | 參考專案沒有英文，這裡也不加 |
| Inno Setup 與 isl 的版本、雜湊 | 6.7.4、固定 SHA-256＋Authenticode | **一樣的固定值** | 同一套工具鏈，擁有者電腦上的 portable 副本可以共用 |
| 升級 | AppId、`UsePreviousAppDir`、`[InstallDelete]`、`CloseApplications=no`＋`--stop` | **照做**；`[InstallDelete]` 換掉 `_internal\` | — |
| `--stop` 怎麼通知 | HTTP `POST /api/quit`＋run 檔裡的控制 token | **Windows 具名事件**＋run 檔只有 pid／路徑 | GestureToy 的安全規則：token 不落地、不為了這個加 HTTP 端點（docs/security.md） |
| 捷徑 | 開始功能表、桌面可選、`/NOSHORTCUTS` | **照做**，再加「登入 Windows 時自動啟動」（預設不勾） | 擁有者要它常駐；跟 `tools\autostart.ps1` 同一個 `GestureToy.lnk`，不會重複 |
| 解除安裝的資料 | 程式自己的快取自動刪，使用者的曲庫問了才刪 | `%APPDATA%\GestureToy` 與 `%LOCALAPPDATA%\GestureToy` **一起問、預設保留**；靜默保留，`/DELETEUSERDATA` 才刪；只刪自己寫的、資料夾要叫 GestureToy、認得 `GESTURE_TOY_HOME`／`APPDATA`／`LOCALAPPDATA` | 這兩個都小，裡面有你的設定、錄的手勢；保留才能「重裝直接沿用」。`/DELETEUSERDATA` 讓 CI 也驗得到刪除那條路 |
| 授權頁 | KaraStrum 有（它的授權不是常見的）、MuSheefacT 沒有 | 沒有授權頁；`LICENSE.txt`、`THIRD-PARTY-LICENSES.txt` 放在安裝資料夾最上層 | Apache-2.0 不需要「同意」，少按一頁 |
| build.ps1 | 見上 | **同一套**（找／下載 ISCC、BOM＋CRLF 副本、`.sha256`、`-MaxMB`、數字版本）；輸入是 PyInstaller 建好的 `dist\GestureToy`；另有 `-PinnedInno`、`-FindIscc` | 擁有者習慣雙擊 .bat：`tools\build-installer.bat` 做環境檢查、建 exe、自我檢查，再叫 build.ps1 |
| 大小上限 | 80／60 MB | 120 MB | 鏡頭那一包（MediaPipe、OpenCV）就在安裝檔裡 |
| smoke_test.ps1 | 見上 | **同一套**，多驗：跑著的時候升級、跑著的時候解除安裝、`/DELETEUSERDATA`、程式資料夾沒有多檔；CI 上真的建／刪三種捷徑（`-WithShortcuts`） | — |
| 發版 | 手動、`gh release create` | **CI 同一個 job 的最後一步**，全部綠了才發（預覽版）；附件＝安裝檔＋`.sha256` | 擁有者要「build 完幫我 release」 |
| 可攜 zip | 沒有 | **拿掉了** | 參考專案都沒有；一個 Setup 就夠，zip 正是「`_internal` 要自己帶著」的那個問題 |
| 固定檔名的 Setup | MuSheefacT 有（給 latest 連結） | 沒有 | 現在發的是預覽版，`releases/latest` 本來就不會指到預覽版 |

---

## Python 版本：3.12

2026-12-23 查 PyPI 的 JSON API（`https://pypi.org/pypi/<套件>/json`）看 **win_amd64** 的 wheel：

| 套件 | 最新版 | Windows（x64）wheel 支援的 Python |
|---|---|---|
| mediapipe（`requirements-camera.txt` 寫 `>=0.10.14`，現在會裝到這版） | 1.5.0 | `py3-none-win_amd64`：0.10.30 起原生程式改成 ctypes 載入的 `libmediapipe.dll`，wheel 不再綁 CPython 版本；套件宣告支援 3.9–3.14（0.10.21 以前是 cp39–cp312） |
| opencv-contrib-python（mediapipe 依賴的那個） | 5.1.0.95 | `cp37-abi3-win_amd64`：3.7 以上都能用 |
| opencv-python | 5.1.0.95 | `cp37-abi3-win_amd64` |
| numpy | 2.5.5 | cp312–cp315（3.11 會裝到比較舊的 numpy） |
| matplotlib（mediapipe 依賴） | 3.11.2 | cp311–cp315 |
| pythonnet（pywebview 在 Windows 上用） | 3.2.1 | cp311–cp315 |
| PyInstaller | 6.22.3 | 3.8–3.15 |

兩個鏡頭套件都有 wheel 的最新版本是 3.14（mediapipe 宣告到 3.14）。**CI 與 exe 選 3.12**，因為：

1. **start.bat 優先挑 3.12**：擁有者電腦上從原始碼跑的就是 3.12，CI 在 Windows 上測的就是同一個直譯器。
2. 每個相依套件都有成熟的 cp312 wheel，PyInstaller 的 hook 在 3.12 上被用得最多。
3. exe 自己帶 Python，使用者不需要裝、也不在乎是哪一版。

要換版本：一起改 `.github/workflows/windows.yml` 的 `python-version`、`tools/build-installer.bat` 找 Python 的順序、
這一節、`tests/test_packaging.py` 的 `CI_PYTHON`。

---

## CI：`.github/workflows/windows.yml`

觸發（repo 是公開的，Actions 的分鐘數免費；還是不要每推一次工作分支就跑一小時）：

| 事件 | 跑什麼 | 發 Release |
|---|---|---|
| push 到 `main` | 整套 | **會**（全部綠了、tag 還沒有才發） |
| `pull_request`（任何目標分支、含 fork） | 整套；同一個 PR 又推了就取消舊的那次 | 不會（Release 那一步的 `if` 擋住；fork 的 token 本來就唯讀） |
| `workflow_dispatch`（Actions 頁面按 **Run workflow**） | 整套 | 不會 |
| 推到其他分支（含 `claude/…` 的工作分支） | 不跑：要看結果就開 PR 或手動按 | — |

`main` 的 run 不互相取消（Release 不會被砍在半路）。一個 `windows-latest` job，依序：

| 步驟 | 做什麼 |
|---|---|
| Install packages | repo 根的每一個 `requirements*.txt`（本體、鏡頭、測試，以及之後新增的）＋ `packaging/requirements-build.txt` |
| Tests | 整套 pytest，**在真的 Windows 上**：Win32 結構與 SendInput 的程式路徑、UTF-8／系統編碼、.bat 的檢查 |
| start.bat check | `GESTURE_TOY_NONINTERACTIVE=1` ＋ `cmd /d /c "start.bat check < nul"`：不問、不 pause（stdin 接 nul 再保險一次）；會在 runner 上建 `.venv` |
| Build | PyInstaller one-folder、視窗程式、瘦身（log 在 `reports/pyinstaller.txt`，拿掉了什麼在 `reports/pruned.txt`） |
| Selftest | `dist\GestureToy\GestureToy.exe --selftest`，180 秒內要結束碼 0；`APPDATA`／`LOCALAPPDATA` 指到暫存資料夾，跑完 exe 資料夾**多一個檔都算失敗** |
| Build the installer | `powershell -File packaging\build.ps1 -PinnedInno`（Windows PowerShell 5.1，跟擁有者的 .bat 同一支）：下載固定的 Inno Setup 6.7.4、編出 `GestureToy-Setup-X.Y.Z.exe`＋`.sha256`；summary 列出程式資料夾與安裝檔的大小、`_internal` 裡最大的幾樣、瘦身拿掉了什麼 |
| Install, run, upgrade and uninstall it | `packaging\smoke_test.ps1 -WithShortcuts`（runner 用完就丟，所以捷徑都真的建、真的檢查），一項一行 `[OK]`／`[XX]`：裝（檔案、登錄、三種捷徑：目標用 Unicode 的 `IShellLinkW` 讀，開始功能表的那個真的打開一次、看跑起來的是不是裝好的 exe，再 `--stop`）→ 裝好的 exe `--selftest`（含「從中文資料夾載入手部模型」那一行）→ 真的起來（首頁、`run\instance.json`、設定檔出現）→ **跑著的時候再裝一次**（安裝程式先 `--stop`、仍是同一筆登錄、程式資料夾沒有多檔；這次不勾「自動啟動」：「啟動」資料夾的捷徑要被刪、另外兩個留著）→ **跑著的時候解除安裝**（先 `--stop`；程式、登錄、捷徑都不見、設定與 log 保留、run 檔不見）→ 再裝一次、`/DELETEUSERDATA` 解除安裝（設定與本機資料也不見）。安裝／解除安裝的 log 一起放進 `ci-reports` |
| Upload | 安裝程式本身（`archive: false`：下載下來就是那個 exe，不會再包一層 zip），冒煙測試過了才上傳 |
| Verdict | 一行看完全部；任何一區不是 success（包括被跳過）就讓 job 失敗 |
| Release | **只在 push 到 `main`、而且前面全部 success 才跑**：tag `v<版本>` 已經存在就只留一個 notice 跳過；不存在就 `gh release create`（預覽版、指到這次的 commit、附上安裝程式與 `.sha256`） |

- **刻意不設 `PYTHONUTF8`**：runner 的系統編碼是 cp1252，漏寫 `encoding=` 的中文讀寫會在這裡炸——跟擁有者的 cp950 一樣會出事的地方。
- 重要的步驟都是 `continue-on-error`：一步壞了後面照做，**推一次就看得到全部的結果**，最後由 Verdict 判定。
- 每個結果都寫成 **annotation**（不用下載 log，API 就讀得到）＋ run 頁面上的 **step summary**；
  原始輸出（junit、start.bat、PyInstaller、pruned、selftest、build.ps1、冒煙測試與安裝 log）另外上傳成 `ci-reports` artifact（保留 7 天）。
  要看的 annotation：`installer`（大小與 SHA-256）、`installer smoke test`（每一個 `[XX]`）、`verdict`、`release`。
- 用 API 看結果（`<owner>/<repo>` 換成這個 repo）：

```bash
gh api "repos/<owner>/<repo>/actions/runs?branch=main&per_page=5" \
  --jq '.workflow_runs[] | [.id, .head_sha[0:7], .status, .conclusion, .html_url] | @tsv'
gh api repos/<owner>/<repo>/actions/runs/<run_id>/jobs \
  --jq '.jobs[] | .id as $j | .steps[] | [$j, .number, .name, .conclusion] | @tsv'
gh api repos/<owner>/<repo>/check-runs/<job_id>/annotations \
  --jq '.[] | [.annotation_level, .title, .message] | @tsv'
```

CI 驗不到的（要在擁有者的 Windows 上手動看）：真的鏡頭、真的送鍵與視窗聚焦（runner 沒有使用者在操作）、
原生視窗（WebView2）＋系統匣模式下的 `--stop`（CI 的檢查都用不開視窗的 `--no-browser`；從捷徑打開的那一次是原生視窗，`--stop` 有沒有讓它自己結束只記一行 `[--]`，不算成敗）、安裝精靈的畫面與「要不要刪資料」的對話框
（CI 是靜默安裝）、SmartScreen 與防毒的反應、擁有者的 cp950 系統編碼（runner 是 cp1252，能抓到同一類錯，但不是同一個編碼）。

---

## 發 Release：同一個 run 的最後一步

- **不另外跑一次**：Release 是 windows.yml 的最後一步，用這個 run 剛建好、剛裝過一次的安裝程式，不多花 Windows 分鐘數。
- **只有 push 到 `main`、而且全部綠了才發**：測試、`start.bat check`、建置、`--selftest`、安裝程式、冒煙測試都 success
  （Verdict 也過了）。PR 與手動按的 run 建一樣的安裝程式（在 run 的 artifact 裡），但不發。
- **版本只有一個地方**：`pyproject.toml` 的 `version`（`gesture_toy/__init__.py` 的 `__version__` 要一樣，
  `ci_report.py version` 與 `build.ps1` 不一樣就失敗）。tag＝`v<版本>`，指到這次的 commit（`$GITHUB_SHA`）。
  v0.2.0 是 zip 版；**v0.3.0 起是安裝程式**。
- **0.4.0 之前的版本不公開**（擁有者，2026-12：還沒做好）：建成 **draft**（還是標 prerelease），只有 repo 的擁有者看得到、
  不會建出公開的 tag；說明的第一段寫「內部測試版（不公開）」（`packaging/release-notes.md` 的 `<!-- internal -->` 那一段，
  `ci_report.py notes` 只在 draft 留下）。**從 v0.4.0 起**才是公開的 prerelease。版本照 PEP 440 比（`ci_report.py release-kind`：
  `0.4.0rc1` 也算之前）；`tests/test_packaging.py::test_versions_before_0_4_0_are_never_public` 釘住。
  這個 session 自己的 token 不能建、改、刪 Release——只有 workflow 的 `GITHUB_TOKEN` 能（就是這一步）；draft 要公開或刪掉，
  擁有者在 GitHub 的 Release 頁面按。
- **同一個版本只發一次**：那個版本已經有 Release（**含 draft**：draft 沒有公開的 tag，只看 tag 會一直重複建 draft，所以先問
  `gh release view <tag>`，它找得到 draft）或 tag 已經在了，就跳過並留一個 notice（之後的 push 不會失敗、也不會重複發）。
  要發新版：把 `pyproject.toml` 與 `gesture_toy/__init__.py` 的版本一起往上加，再 push。
- **預覽版（prerelease）**：還沒在真的 webcam 上試過。真的用過、確定可以了，再到 GitHub 的 Release 頁面把「Set as a pre-release」取消。
- 附件：`GestureToy-Setup-X.Y.Z.exe`、`GestureToy-Setup-X.Y.Z.exe.sha256`（內容 `<sha256> *GestureToy-Setup-X.Y.Z.exe`，跟參考專案一樣）。
- 標題 `GestureToy vX.Y.Z Beta (Windows x64)`（測試版：說明的第一段也這樣寫）；說明來自 `packaging/release-notes.md`（繁體中文：是什麼、下載→安裝→開始功能表、
  SmartScreen、升級、解除安裝、資料放哪裡、已知限制），`ci_report.py notes` 在後面補上安裝程式的 **SHA-256**、commit、這次 run 的連結與建置環境的版本。
- 權限：job 有 `contents: write`，只有這一步用到（`GH_TOKEN` 是 runner 自己的 `secrets.GITHUB_TOKEN`）；不用第三方的 release action。
  fork 來的 PR，GitHub 一律只給唯讀的 token。
- 從 API 看有沒有發出去：

```bash
gh release view v0.3.0 --repo <owner>/<repo> --json tagName,isPrerelease,url,assets --jq '{tagName, isPrerelease, url, assets: [.assets[].name]}'
```

---

## 檔案一覽

| 檔案 | 是什麼 |
|---|---|
| `.github/workflows/windows.yml` | Windows CI（上面那張表） |
| `packaging/gesture_toy.spec` | PyInstaller 的設定：帶什麼、怎麼帶 |
| `packaging/prune.py` | 瘦身的規則與理由；`python packaging/prune.py <資料夾或 zip>` 量一份建好的程式 |
| `packaging/launcher.py` | exe 的入口：沒有主控台時的錯誤框、log、`--selftest`／`--stop` 不跳框 |
| `packaging/notices.py` | 產生 `THIRD-PARTY-LICENSES.txt`（套件、Python、手部模型、WebView2 SDK、pystray 的 LGPL） |
| `packaging/third_party/` | 套件 metadata 裡沒有的授權原文（WebView2 SDK 的 LICENSE／NOTICE，從 NuGet 拿的）與來源 |
| `packaging/gesture_toy.iss` | Inno Setup 的安裝程式腳本（UTF-8；AppId 永遠不准改） |
| `packaging/build.ps1` | 找／下載 Inno Setup、編安裝程式、`.sha256`、大小上限（ASCII） |
| `packaging/smoke_test.ps1` | 靜默裝、跑、升級、解除安裝一輪的冒煙測試（ASCII） |
| `packaging/ci_report.py` | CI 的結果 → annotation／step summary；也量大小、讀版本、寫 Release 說明 |
| `packaging/release-notes.md` | GitHub Release 說明的範本（`{version}` 會換掉；SHA-256 由 CI 補上） |
| `packaging/requirements-build.txt` | 釘死版本的 PyInstaller |
| `packaging/gesture_toy.ico`、`packaging/make_icon.py` | exe 與安裝程式的圖示與畫它的程式 |
| `tools/build-installer.bat` | 在 Windows 上一鍵自己建（環境檢查 → exe → 自我檢查 → 安裝程式） |
| `tools/autostart.ps1` | 原始碼版的開機啟動捷徑（跟安裝程式的選項同一個檔名） |
| `gesture_toy/paths.py` | 原始碼與 exe 各自把資源、設定、狀態放在哪裡（單一真理；安裝程式的解除安裝照同一條規則） |
| `gesture_toy/instance.py` | 一份在跑的 GestureToy：「請結束」訊號、run 檔、`--stop` |
| `gesture_toy/selftest.py` | `--selftest` |
| `tests/test_packaging.py`、`tests/test_instance.py` | 上面這些的測試（不真的建 exe、不真的裝） |
