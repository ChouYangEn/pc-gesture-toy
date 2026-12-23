# 打包成 GestureToy.exe（與 Windows CI）

不想裝 Python、不想跑 start.bat 的話：下載建好的 **GestureToy.exe**（一個資料夾），解壓、雙擊就好。
exe 是 GitHub Actions 在 Windows 上建的，建完會先自我檢查（`--selftest`），全部過了才發成 **GitHub Release**（預覽版）。

- 想從原始碼跑、改程式：照 [README](../README.md) 的 `start.bat`。exe 與 start.bat 功能一樣，設定檔格式也一樣。
- 這份文件：怎麼下載、第一次執行會遇到什麼、使用者資料放哪裡、自己怎麼建、CI 做了什麼、為什麼這樣選。

---

## 下載與第一次執行

1. GitHub 上這個 repo → 右邊 **Releases** → 最新的 **GestureToy vX.Y.Z (Windows x64)**（標著 Pre-release）→
   **Assets** → **GestureToy-windows-x64.zip**。Release 說明的最後有這個 zip 的 SHA-256，可以用
   `Get-FileHash .\GestureToy-windows-x64.zip` 核對。
2. 還沒發成 Release 的版本（例如還沒改版本號的新 commit）：**Actions** → 左邊 **windows** → 最新一次**綠色勾勾**的 run →
   頁面最下面 **Artifacts** → **GestureToy-windows-x64.zip**（要登入 GitHub；保留 14 天）。
3. （建議）解壓前：對 zip 按右鍵 → **內容** → 勾 **解除封鎖** → 確定。從網路下載的檔案帶著「來自網路」的標記，
   不解除的話裡面每個檔都會被 SmartScreen 盯一次。
4. 解壓到你想放的地方，例如 `C:/Users/me/Apps/GestureToy/`。**整個資料夾一起留著**：
   `GestureToy.exe` 旁邊的 `_internal\` 是它的 Python、套件、網頁、手部模型，只複製 exe 是跑不起來的。
5. 雙擊 `GestureToy.exe`。

### 「Windows 已保護您的電腦」（SmartScreen）

第一次執行一定會跳出來，因為這個 exe **沒有程式碼簽章**（簽章憑證要花錢、要公司身分），Windows 不知道發行者是誰，
所以寫「不明的發行者」。確定 zip 是從**你自己 repo 的 Actions** 下載的，就：

**其他資訊** → **仍要執行**。

同一個 exe 之後就不會再問。換新版本（新的 zip）會再問一次。

### 防毒軟體說它有問題

PyInstaller 建的 exe 偶爾會被防毒（含 Windows Defender）誤判，因為很多惡意程式也用同一個打包工具的開機程式。
我們已經避開最常見的原因：**不用 UPX 壓縮、用 one-folder（不在暫存資料夾自我解壓）、exe 帶版本資訊**。
真的被隔離的話：

1. 先確認 zip 來自你自己 repo 的 Actions run（或你自己用 `tools\build-exe.bat` 建的）。
2. Windows 安全性 → 病毒與威脅防護 → 保護歷程記錄 → 那一筆 → **還原**；再到「排除項目」加入 GestureToy 的資料夾。
3. 也可以把檔案送給 Microsoft 回報誤判（Microsoft Security Intelligence 的 submit a file 頁面）。

### 跟 start.bat 不一樣的地方

- **沒有黑色主控台視窗**：exe 是視窗程式。啟動器視窗（Edge／Chrome 的 app 視窗）會自己打開；
  隨時用 **`Ctrl + Alt + Space`** 叫出／收起。
- **出錯時會跳訊息框**：例如設定檔有錯、port 被佔用——原本印在主控台上的字會顯示在框裡，也存在
  `%LOCALAPPDATA%\GestureToy\logs\last-exit.txt`；當掉的話是 `logs\crash.txt`。已經在跑了再雙擊一次，只會把在跑的那個叫到前面。
- **鏡頭不用另外裝**：OpenCV、MediaPipe、手部模型都已經在 exe 裡，第一次開鏡頭也不連網。
- **怎麼結束**：右下角系統匣的 GestureToy 圖示 →「結束」。用一般瀏覽器視窗（`[app] shell = "browser"`）
  時沒有系統匣，請用 工作管理員 → GestureToy → **結束工作**。（主控台版的 start.bat 是關掉黑色視窗。）
- `--doctor`（檢查這台電腦：設定檔、瀏覽器、port）在 exe 裡也能用，套件那幾項會顯示「bundled」；
  `--selftest` 檢查的是這一份程式本身（下面）。

---

## 使用者資料在哪裡

exe **不會**把任何東西寫在自己旁邊：exe 可能放在唯讀的地方（例如 Program Files），換版本時整個資料夾會被換掉。
位置只由 `gesture_toy/paths.py` 決定（原始碼與 exe 共用同一份規則）：

| 東西 | 從原始碼跑（start.bat） | GestureToy.exe |
|---|---|---|
| 你的設定檔 `actions.toml`（與 `backups\`、自己上傳的 `icons\`） | `%APPDATA%\GestureToy\` | `%APPDATA%\GestureToy\`（**同一份**；第一次執行時從範例建立，之後只改這份） |
| log（`gesture-toy.log`；exe 另有 `last-exit.txt`、`crash.txt`） | `var\logs\` | `%LOCALAPPDATA%\GestureToy\logs\` |
| 手部模型 | `var\models\`（第一次開鏡頭時下載） | 帶在 exe 裡（`_internal\models\`，驗過 SHA-256 才用）；設定檔的 `[camera] model_path` 照樣可以改 |
| 啟動器視窗的瀏覽器設定檔 | `var\browser-profile\` | `%LOCALAPPDATA%\GestureToy\browser-profile\` |

- 打開設定的資料夾：`Win + R` → 輸入 `%APPDATA%\GestureToy` → Enter（log：`%LOCALAPPDATA%\GestureToy\logs`）。
- 設定檔在 GestureToy 裡的「設定」畫面就能改，不一定要開記事本。
- 環境變數 `GESTURE_TOY_HOME` 會把上面全部都改到那一個資料夾（測試、CI、`tools\build-exe.bat` 的自我檢查用它隔離）。
- **升級**：刪掉舊的 GestureToy 資料夾、解壓新的 zip。設定在 `%APPDATA%`，不會不見；從 start.bat 版換到 exe 也一樣，
  兩邊讀的是同一份設定。

---

## exe 怪怪的：自我檢查

```bat
start /wait GestureToy.exe --selftest %TEMP%\gesturetoy-selftest.txt
type %TEMP%\gesturetoy-selftest.txt
```

它檢查的是**這一份程式**（不開鏡頭、不開視窗、不連網）：使用者資料夾寫不寫得進去、每個模組載不載得起來、
網頁檔案在不在、設定檔讀不讀得懂、本機 server 真的起一次（首頁、靜態檔、API）、OpenCV 與 MediaPipe 的原生程式庫、
打包進去的手部模型（驗 SHA-256、真的載入跑一張空白畫面）、選配的 pywebview／pystray。一行一個結果，跟 start.bat 一樣
`[OK]`／`[!!]`／`[XX]`／`[--]`；全部過了結束碼是 0。exe 沒有主控台，所以結果寫進你給的檔案。

---

## 自己建：`tools\build-exe.bat`

在 Windows 上雙擊 `tools\build-exe.bat`（第一次約 5–10 分鐘，之後快很多）。它做的事跟 CI 一樣：

1. 找 Python 3.12（3.11～3.14 也可以，會提醒你 CI 用的是 3.12）。沒有的話：`winget install -e --id Python.Python.3.12 --scope user`。
2. 在 repo 資料夾建 `.venv-build`（**不是** `.venv`：那個是 start.bat 的，兩個互不干擾）。
3. `pip install` 每一個 `requirements*.txt` 加上 `packaging\requirements-build.txt`（PyInstaller 版本釘死）。
4. `PyInstaller packaging\gesture_toy.spec`：第一次會用跟程式一樣的固定網址＋SHA-256 下載手部模型（存在 `build\model\`）。
5. 跑建好的 `GestureToy.exe --selftest`（用 `build\selftest-home`，不碰你真的設定），過了才壓 zip。

產物：`dist\GestureToy\GestureToy.exe`（整個 `dist\GestureToy` 資料夾就是程式）與 `dist\GestureToy-windows-x64.zip`。
`build\`、`dist\`、`.venv-build\` 都不進版控。建之前要先關掉從 `dist` 執行中的 GestureToy.exe（資料夾在用就換不掉）。

不在 Windows 上（只為了檢查 spec 有沒有漏東西；建出來的是那個系統的程式，不是 exe）：

```bash
python -m pip install -r requirements.txt -r requirements-camera.txt -r packaging/requirements-build.txt
python -m PyInstaller --noconfirm --clean --workpath build/pyinstaller --distpath dist packaging/gesture_toy.spec
dist/GestureToy/GestureToy --selftest selftest.txt
```

### 打包了什麼

`packaging/gesture_toy.spec`（開頭有完整說明）：

- `gesture_toy` 的每一個模組與資料檔（`collect_submodules`／`collect_data_files`：之後新增的模組、網頁檔也不會漏）。
- `config/actions.example.toml`（第一次執行時複製成 `%APPDATA%\GestureToy\actions.toml`）、手部模型 `models/hand_landmarker.task`。
- MediaPipe：資料檔＋原生程式庫 `mediapipe/tasks/c/libmediapipe.dll`（它用 `importlib.resources`＋`ctypes` 載入，
  PyInstaller 自己看不到，spec 明寫 `collect_dynamic_libs`）；OpenCV、numpy、matplotlib（mediapipe 一 import 就載它，只帶 Agg）。
- pywebview、pystray（＋pythonnet）：**有裝才帶**——懸浮視窗、系統匣是選配，沒裝照樣建得起來。
- `THIRD-PARTY-LICENSES.txt`：被打包進去的每一個套件與 Python 本身的授權全文（`packaging/notices.py` 從 PyInstaller
  實際收進去的模組反查套件），以及本專案的 `LICENSE.txt`——都在 `_internal\` 裡。
- 入口是 `packaging/launcher.py`：視窗程式沒有主控台，它負責「出錯時跳框＋寫 log」，`--selftest` 時絕不跳框。
- 圖示 `packaging/gesture_toy.ico` 是原創的（一顆發光的球、往上滑的箭頭與拖影、一顆小星，顏色跟網頁一樣），
  由 `packaging/make_icon.py` 畫出來；改圖就改那支程式再跑一次。

### 為什麼是 one-folder，不是單一個 exe

- **啟動快**：one-file 每次啟動都要把幾百 MB（MediaPipe、OpenCV）解壓到暫存資料夾，要好幾秒；one-folder 直接跑。
- **比較少被防毒誤判**：「把自己解壓到 %TEMP% 再執行」正是防毒最常盯的行為。
- **比較不會莫名壞掉**：暫存資料夾被清理工具清掉、或被防毒鎖住時，one-file 會啟動失敗。
- 代價只有「要整個資料夾一起帶」——所以 CI 直接給一個 zip。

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

要換版本：一起改 `.github/workflows/windows.yml` 的 `python-version`、`tools/build-exe.bat` 找 Python 的順序、
這一節、`tests/test_packaging.py` 的 `CI_PYTHON`。

---

## CI：`.github/workflows/windows.yml`

觸發：推到 `claude/peaceful-heisenberg-vxnfbc`，或在 Actions 頁面按 **Run workflow**。一個 `windows-latest` job
（私有 repo 的 Windows 分鐘數算兩倍，所以只有一個 job、pip 有快取），依序：

| 步驟 | 做什麼 |
|---|---|
| Install packages | repo 根的每一個 `requirements*.txt`（本體、鏡頭、測試，以及之後新增的）＋ `packaging/requirements-build.txt` |
| Tests | 整套 pytest，**在真的 Windows 上**：Win32 結構與 SendInput 的程式路徑、UTF-8／系統編碼、.bat 的檢查 |
| start.bat check | `GESTURE_TOY_NONINTERACTIVE=1` ＋ `cmd /d /c "start.bat check < nul"`：不問、不 pause（stdin 接 nul 再保險一次）；會在 runner 上建 `.venv` |
| Build | PyInstaller one-folder、視窗程式（log 在 `reports/pyinstaller.txt`） |
| Selftest | `GestureToy.exe --selftest`，180 秒內要結束碼 0；`APPDATA`／`LOCALAPPDATA` 指到暫存資料夾，建完記下 exe 資料夾的檔案清單，跑完**多一個檔都算失敗**（＝寫在 exe 旁邊） |
| Live start | 照使用者的方式起一次（`--no-browser --port 8799`），等首頁出來再關掉；一樣檢查 exe 旁邊沒有多出檔案，並列出它寫到 `%APPDATA%`／`%LOCALAPPDATA%` 的檔（annotation「user data」） |
| Zip ＋ Upload | `GestureToy-windows-x64.zip`（`archive: false`：下載下來就是那個 zip，不會 zip 包 zip），selftest 過了才上傳 |
| Verdict | 一行看完全部；任何一區不是 success（包括被跳過）就讓 job 失敗 |
| Release | **前面全部 success 才跑**：tag `v<版本>` 已經存在就只留一個 notice 跳過；不存在就 `gh release create`（預覽版、指到這次的 commit、附上 zip） |

- **刻意不設 `PYTHONUTF8`**：runner 的系統編碼是 cp1252，漏寫 `encoding=` 的中文讀寫會在這裡炸——跟擁有者的 cp950 一樣會出事的地方。
- 重要的步驟都是 `continue-on-error`：一步壞了後面照做，**推一次就看得到全部的結果**，最後由 Verdict 判定。
- 每個結果都寫成 **annotation**（不用下載 log，API 就讀得到）＋ run 頁面上的 **step summary**；
  原始輸出（junit、start.bat、PyInstaller、selftest）另外上傳成 `ci-reports` artifact（保留 7 天）。
- 用 API 看結果（`<owner>/<repo>` 換成這個 repo）：

```bash
gh api "repos/<owner>/<repo>/actions/runs?branch=claude/peaceful-heisenberg-vxnfbc&per_page=5" \
  --jq '.workflow_runs[] | [.id, .head_sha[0:7], .status, .conclusion, .html_url] | @tsv'
gh api repos/<owner>/<repo>/actions/runs/<run_id>/jobs \
  --jq '.jobs[] | .id as $j | .steps[] | [$j, .number, .name, .conclusion] | @tsv'
gh api repos/<owner>/<repo>/check-runs/<job_id>/annotations \
  --jq '.[] | [.annotation_level, .title, .message] | @tsv'
```

CI 驗不到的（要在擁有者的 Windows 上手動看）：真的鏡頭、真的送鍵與視窗聚焦（runner 沒有使用者在操作）、
SmartScreen 與防毒的反應、擁有者的 cp950 系統編碼（runner 是 cp1252，能抓到同一類錯，但不是同一個編碼）。

---

## 發 Release：同一個 run 的最後一步

- **不另外跑一次**：Release 是 windows.yml 的最後一步，用這個 run 剛建好、剛自我檢查過的 zip，不多花 Windows 分鐘數。
- **只有全部綠了才發**：測試、`start.bat check`、建置、`--selftest`、實際啟動、壓 zip 都 success（Verdict 也過了）。
- **版本只有一個地方**：`pyproject.toml` 的 `version`（`gesture_toy/__init__.py` 的 `__version__` 要一樣，
  `ci_report.py version` 不一樣就失敗）。tag＝`v<版本>`，指到這次的 commit（`$GITHUB_SHA`）。
  第一個打包版是 **v0.2.0**。
- **同一個版本只發一次**：那個 tag 已經在了就跳過並留一個 notice（之後的 push 不會失敗、也不會重複發）。
  要發新版：把 `pyproject.toml` 與 `gesture_toy/__init__.py` 的版本一起往上加，再 push。
- **預覽版（prerelease）**：還沒在真的 webcam 上試過。真的用過、確定可以了，再到 GitHub 的 Release 頁面把「Set as a pre-release」取消。
- 標題 `GestureToy vX.Y.Z (Windows x64)`；說明來自 `packaging/release-notes.md`（繁體中文：是什麼、下載→解壓→執行、
  SmartScreen、資料放哪裡、已知限制），`ci_report.py notes` 在後面補上 zip 的 **SHA-256**、commit、這次 run 的連結與建置環境的版本。
- 權限：job 有 `contents: write`，只有這一步用到（`GH_TOKEN` 是 runner 自己的 `secrets.GITHUB_TOKEN`）；不用第三方的 release action。
- 從 API 看有沒有發出去：

```bash
gh release view v0.2.0 --repo <owner>/<repo> --json tagName,isPrerelease,url,assets --jq '{tagName, isPrerelease, url, assets: [.assets[].name]}'
```

---

## 檔案一覽

| 檔案 | 是什麼 |
|---|---|
| `.github/workflows/windows.yml` | Windows CI（上面那張表） |
| `packaging/gesture_toy.spec` | PyInstaller 的設定：帶什麼、怎麼帶 |
| `packaging/launcher.py` | exe 的入口：沒有主控台時的錯誤框、log、`--selftest` 不跳框 |
| `packaging/notices.py` | 產生 `THIRD-PARTY-LICENSES.txt` |
| `packaging/ci_report.py` | CI 的結果 → annotation／step summary；也負責壓 zip、量大小、讀版本、寫 Release 說明 |
| `packaging/release-notes.md` | GitHub Release 說明的範本（`{version}` 會換掉；SHA-256 由 CI 補上） |
| `packaging/requirements-build.txt` | 釘死版本的 PyInstaller |
| `packaging/gesture_toy.ico`、`packaging/make_icon.py` | exe 的圖示與畫它的程式 |
| `tools/build-exe.bat` | 在 Windows 上一鍵自己建 |
| `gesture_toy/paths.py` | 原始碼與 exe 各自把資源、設定、狀態放在哪裡（單一真理；跟設定畫面共用） |
| `gesture_toy/selftest.py` | `--selftest` |
| `tests/test_packaging.py` | 上面這些的測試（不真的建 exe） |
