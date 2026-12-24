# GestureToy ✦ 生活啟動器

> **測試版（Beta）· v0.4.1**（第一個公開的版本是 v0.4.0）：可以裝、可以每天用，但還在實驗。滑鼠、鍵盤、設定畫面都測得很完整；**鏡頭手勢、用手操作工具列、
> 實驗室的空中滑鼠只用合成的手測過，還沒在真的 webcam 上試過**（門檻可能要依你的鏡頭與光線調：設定 → 手勢 → 滑動的靈敏度）。
> 遇到問題請開 [issue](https://github.com/ChouYangEn/pc-gesture-toy/issues/new/choose)。 *Beta: works with mouse and keyboard;
> webcam gestures are tested on synthetic hands only so far.*

Windows 上的一個「生活啟動器」：貼在螢幕**右邊的一排發光的球**（側邊欄），叫出來的時候球會從下面彈上來；
點一顆球，它的選項就往左展開成一疊膠囊。每一顆球、每一個選項都是你在設定檔裡綁好的東西——
快捷鍵、CLI 工具、網址（影片連結、指定瀏覽器帳號、無痕視窗也可以）、資料夾、程式。

- **滑鼠鍵盤就能完整使用**，鏡頭是選配，關掉一樣好用。
- **每一顆球、每一個選項都是你的**：右下角的齒輪「設定」可以新增、改名、換圖示與顏色、拖拉排序、搬到別顆球；
  CLI、網址（哪個瀏覽器、哪個帳號、無痕／有痕）、檔案、快捷鍵、媒體鍵與你自己的音樂都有表單；可以匯入匯出、每次存檔自動備份。
- **一直都在，但不擋路**（Windows）：原生視窗永遠在最上層，收起時縮成螢幕右邊的一條光，滑鼠碰右邊停一下就展開、離開就收回；
  也可以整個藏到系統匣。
- **鏡頭手勢**（選配，一鍵安裝）：張開手掌停 0.5 秒＝準備，之後 2.5 秒內往上滑叫出啟動器
  （慢一點、短一點、滑出畫面上緣都算；靈敏度有「容易」（預設）、「一般」、「嚴格」）；預設只綁三個（兩種往上滑、雙手張開＝暫停），
  其他照每一組工具的「建議的手勢」一個一個綁（例如左右揮＝切換虛擬桌面）；
  **70 個內建手勢**（讚、比 V、OK、握拳、畫圈、推、拉、揮手、雙手拉開，加上**伸出任幾根手指往上／左／右滑**…）
  都能綁任何動作，**也可以自己錄**（比 5 次就學會）；
  兩隻手各自綁不同的事、雙手張開停住＝暫停手勢；**練習場**看得到偵測到什麼，**手勢盒**用食指指、快速捏一下就執行。
- **用手操作工具列**（鏡頭開著時預設就能用）：停一下再捏住，往上／往下＝一格一格選、快速捏一下＝進入、捏住往左右＝換頁，跟鍵盤的 ↑ ↓ ← → Enter 同一套；放開本身什麼都不做，捏住可以慢慢調。
  選項很多時選到哪裡就捲到哪裡；往下拉到底是「收起」，快速捏一下就收起來。
- **實驗室：空中滑鼠**（測試中、預設關）：手移動電腦的游標，拇指碰食指＝左鍵（兩下雙擊、捏住移動＝拖）、碰中指＝右鍵／捏住移動＝捲。手離開鏡頭只是暫停，回來接著移；Esc、Ctrl+Alt+M、雙手張開停住才是停。
- **一打開就能用**：啟動時側邊欄展開、狀態那一疊打開（鏡頭狀態、手勢），鏡頭套件與手部模型都在的話鏡頭直接打開（安裝版都包好了）。
- **做好的工具組**（新裝的人）：首頁五顆球——媒體（含音量）、瀏覽器、視窗與桌面、截圖、我的；另外有給手勢用的「常用編輯」、選配的「簡報」。
  每一項不用設定就能用，**預設開著的沒有一個會弄丟東西**（關分頁、關視窗、剪下都預設收起、要再按一次確認）；見下面「[預設的工具列](#預設的工具列新裝的人)」。
- **全部是資料**：動作、選單、手勢綁定都在你自己的 `actions.toml`（`%APPDATA%\GestureToy\`），設定畫面寫的就是它，
  記事本改了存檔幾秒內也會自動套用。
- **下載 `GestureToy-Setup-x.y.z.exe` → 安裝 → 從開始功能表開**：不用裝 Python、不用系統管理員；或從原始碼**雙擊 `start.bat`**，它會先檢查環境、缺什麼就說怎麼補。

這是一個實驗：「這東西用起來到底爽不爽？」成功的定義是——一週後它還開著。

| 收著 | 打開一顆球（視窗與桌面） | 「我的」裡自己加的一層（開發） | 鏡頭與手勢 |
|---|---|---|---|
| ![收著](docs/screenshots/sidebar.jpg) | ![打開「視窗與桌面」](docs/screenshots/sidebar-open.jpg) | ![展開「開發」](docs/screenshots/sidebar-submenu.jpg) | ![準備好](docs/screenshots/sidebar-camera.jpg) |

| 叫出來的那一下（球彈上來的途中） | 指令輸出 | 寬視窗：球還是在右邊 |
|---|---|---|
| ![升起來](docs/screenshots/sidebar-rise.jpg) | ![指令輸出](docs/screenshots/sidebar-output.jpg) | ![寬視窗](docs/screenshots/sidebar-wide.jpg) |

| 設定：右邊的球 | 編輯一個 CLI | 網址：瀏覽器、帳號、無痕 | 圖示 | 匯入前先看差異 |
|---|---|---|---|---|
| ![設定](docs/screenshots/settings.jpg) | ![CLI](docs/screenshots/settings-cli.jpg) | ![網址](docs/screenshots/settings-url.jpg) | ![圖示](docs/screenshots/settings-icons.jpg) | ![匯入](docs/screenshots/settings-import.jpg) |

| 選單裡直接改（筆、右鍵） | 一鍵安裝鏡頭套件 | 安裝中 | 手勢盒：指＋捏 |
|---|---|---|---|
| ![筆](docs/screenshots/sidebar-pen.jpg) | ![要不要裝](docs/screenshots/camera-install.jpg) | ![安裝中](docs/screenshots/camera-install-progress.jpg) | ![手勢盒](docs/screenshots/gesture-box.jpg) |

| 新增一個工具：一疊最下面「＋ 新增到這裡」 | ① 貼網址、按快捷鍵、選檔案 | ② 名字、放在哪裡 | ③ 推薦的手勢（還沒用掉、不容易誤觸） | ④ 試一次（不會真的開） |
|---|---|---|---|---|
| ![新增到這裡](docs/screenshots/wizard-entry.jpg) | ![第 1 步](docs/screenshots/wizard-1.jpg) | ![第 2 步](docs/screenshots/wizard-2.jpg) | ![第 3 步](docs/screenshots/wizard-3.jpg) | ![第 4 步](docs/screenshots/wizard-4.jpg) |

| 設定 → 手勢：內建＋自己錄的 | 一個手勢：綁動作、分左右手、門檻 | 誤觸風險高的先問一次 |
|---|---|---|
| ![手勢目錄](docs/screenshots/settings-gestures.jpg) | ![綁定](docs/screenshots/settings-gesture.jpg) | ![揮手的提醒](docs/screenshots/settings-gesture-risk.jpg) |

| 錄一個自己的手勢（錄到一半） | 太像內建的：說跟誰太像 |
|---|---|
| ![錄製中](docs/screenshots/settings-record.jpg) | ![被拒絕](docs/screenshots/settings-record-conflict.jpg) |

| 手指組合：四根手指＋方向選一個，分左右手綁 | 哪些綁了（點一格＝選它） |
|---|---|
| ![手指組合](docs/screenshots/settings-fingers.jpg) | ![手指組合的小表](docs/screenshots/settings-fingers-matrix.jpg) |

| 用手操作工具列：停住再捏，往下三格、往左進到「視窗與桌面」、再往下一格 | 往下拉到底：最後一站是「收起」，快速捏一下就收起來 |
|---|---|
| ![用手操作工具列](docs/screenshots/sidebar-nav.jpg) | ![往下拉到底是收起](docs/screenshots/sidebar-hide.jpg) |

| 設定 → 用手操作工具列 | 實驗室：空中滑鼠（開著，最下面那一條隨時可以停） |
|---|---|
| ![手勢操作的設定](docs/screenshots/settings-nav.jpg) | ![空中滑鼠](docs/screenshots/settings-lab.jpg) |

收起來縮成右邊一條光、滑鼠碰右邊就展開（原生視窗；示意圖是把兩張截圖放進一個假的桌面）：

![收起與展開](docs/screenshots/edge-strip.jpg)

練習場：兩隻手、每隻手現在的狀態、一步一步練；右下是手勢庫看到的（姿勢、五根手指、停住的進度）：

![練習場](docs/screenshots/practice.jpg)

練習場「任選一個手勢」：挑一個（這裡是「讚」），照著比，看它停住到幾成：

![練習一個手勢](docs/screenshots/practice-pose.jpg)

練習場也能挑手指組合（同一個選擇器）；右下寫著看到哪幾根手指（這裡是「食指＋中指（1100）停好了：滑！」）：

![練習手指組合](docs/screenshots/practice-fingers.jpg)

練習場的上滑：沒滑成時量表停在那一次（走了幾公分、花了幾秒），提示說還差多少；狀態球點開，小地圖是整個鏡頭畫面、兩隻手各一個點：

| 上滑沒滑成：差幾公分 | 整個畫面、兩隻手 |
|---|---|
| ![上滑沒滑成](docs/screenshots/practice-swipe-miss.jpg) | ![小地圖](docs/screenshots/sidebar-coverage.jpg) |

舊的方塊格版面還在（`[app] layout = "grid"`）：

![方塊格](docs/screenshots/grid.jpg)

> 截圖是在 Linux 上用 dry-run＋模擬鏡頭（合成的手）拍的：`node tools/screenshots.cjs`。

---

## Windows 快速開始

> 第一次試、以及一週的試用紀錄：照 [docs/trial-week.md](docs/trial-week.md) 的順序做。

兩條路，選一條：

- **安裝程式（不用裝 Python，建議）**：**下載 `GestureToy-Setup-x.y.z.exe` → 安裝 → 從開始功能表開**。
  GitHub 上這個 repo 的 **Releases** → 最新的 **GestureToy vX.Y.Z Beta (Windows x64)** → **Assets** → **GestureToy-Setup-X.Y.Z.exe**
  （第一個公開的安裝程式是 v0.4.0），
  雙擊、照著精靈按下一步（不用系統管理員），裝完從 **開始** 功能表的 **GestureToy** 開。鏡頭套件與手部模型都包在裡面。
  細節在下面「[不想裝 Python：安裝程式](#不想裝-python安裝程式)」。
- **start.bat（從原始碼跑、要改程式）**：`git clone https://github.com/ChouYangEn/pc-gesture-toy.git`（或 **Code → Download ZIP**），
  **雙擊 `start.bat`**。要鏡頭手勢的話雙擊 **`start-camera.bat`**，或之後在 GestureToy 裡按鏡頭開關，它會問你要不要一鍵安裝。

start.bat 每次都會先檢查環境，一行一個結果，全部過了才啟動：

| 開頭 | 意思 |
|---|---|
| `[OK]` | 沒問題 |
| `[!!]` | 可以用，但你該知道（例如找不到 Edge／Chrome，就改用預設瀏覽器的一般分頁） |
| `[XX]` | 不修不能用：下面一行寫怎麼修，視窗會停住等你看完（不會一閃就不見） |
| `[--]` | 資訊 |

| 檢查 | 不過的時候 |
|---|---|
| Windows 版本 | Windows 10／11 以外只是提醒 |
| Python 3.11～3.15，**先找 3.12**（`py -3.12` → 3.11 → 3.13 → 3.14 → 3.15 → `py -3`／`python`，最後找剛裝好、這個視窗的 PATH 還不知道的 `%LOCALAPPDATA%\Programs\Python\Python312`） | **問你要不要幫你裝 Python 3.12**（`winget install -e --id Python.Python.3.12 --scope user`，只裝給你這個 Windows 使用者、不用系統管理員），你按 `Y` 才裝，裝完**不用重開**直接繼續。只有更新的 Python（3.16 以上）時：滑鼠鍵盤模式照樣跑，但鏡頭會關著並說明原因（鏡頭套件還沒有那一版的 wheel）。打 `python` 跳出 Microsoft Store 的那個只是捷徑，不算 |
| `.venv`（start.bat 旁邊的專用 Python 環境） | 第一次自動建；Python 升級後壞掉會自動重建；用太新的 Python 建的、現在有 3.12 了，也會重建 |
| 套件 | **只有第一次、`requirements*.txt` 改過、或套件不見了**才 `pip install`（記在 `.venv\gesture-toy-installed.json`），平常啟動不重裝 |
| 鏡頭模式：鏡頭套件、手部模型 | 第一次自動裝；模型第一次開鏡頭時下載 |
| 設定檔 | 跟 `--check` 一樣，列出哪一個動作、哪一個欄位錯了 |
| 瀏覽器 | 有沒有 Edge／Chrome；網址動作指定的瀏覽器、帳號在不在 |
| port | 沒人用 → 啟動。**GestureToy 已經在跑** → 不開第二個，直接把在跑的那個叫到前面。被別的程式佔用 → 告訴你改哪裡 |

- 全部裝在 `.venv` 裡：**不需要系統管理員權限、不動系統的 Python**（唯一的例外是你按 `Y` 讓它用 winget 裝 Python 3.12，
  也只裝給你這個 Windows 使用者）。
- 腳本、CI 用：`set GESTURE_TOY_NONINTERACTIVE=1` 之後跑 `start.bat check`，不會問任何問題、不會停下來等按鍵（問題一律當成「不要」）。
- `start.bat check`：只檢查、不啟動。
- 結束：關掉那個黑色視窗，或在裡面按 `Ctrl + C`（cmd 會問「終止批次工作嗎」，按 `Y`）。

起來之後：

- **全域快捷鍵 `Ctrl + Alt + Space`**：隨時叫出／收起啟動器。收起來時它縮成螢幕右邊中間的一條光（原生視窗），
  **滑鼠碰螢幕最右邊停 0.25 秒**也會展開，滑鼠離開 0.8 秒後自動收回。
- 滑鼠：點球＝打開它的選項（一般動作的球＝直接執行）、點選項＝執行、點外面＝收回去。
- 鍵盤：`↑ ↓` 在球之間移動、`←`／`Enter` 打開選項並走進去、`↑ ↓` 選、`Enter` 執行（選單就往下展開）、
  `→`／`Esc` 退回一層、`1`–`9` 直接按、`Esc`（什麼都沒開時）收起（或 `↓` 走到最下面那顆「收起」按 `Enter`）、`C` 開關鏡頭、`,` 設定。
- 選單裡任何一列：滑鼠停著右上角會出現一支筆（或按右鍵）＝直接編輯它；網址會直接跳到網址那一格。
- 第一次開鏡頭會下載 MediaPipe 的手部模型（約 7.8 MB，只有一次，驗過 SHA-256 後存在 `var\models\`；安裝版已經包好了）。

### 不想裝 Python：安裝程式

1. GitHub 上這個 repo 的 **Releases** → 最新的 **GestureToy vX.Y.Z Beta (Windows x64)** → **Assets** → 下載 **GestureToy-Setup-X.Y.Z.exe**
   （還沒發成 Release 的最新版：**Actions** → **windows** → 綠色勾勾的 run（`main` 或某個 PR 的）→ **Artifacts**）。
2. 雙擊它。第一次會被 SmartScreen 擋（沒有程式碼簽章）：**其他資訊 → 仍要執行**。
3. 安裝精靈（繁體中文）→ 可以勾「建立桌面圖示」「登入 Windows 時自動啟動 GestureToy」→ 安裝。**不需要系統管理員權限**，
   裝在你自己的 `%LOCALAPPDATA%\Programs\GestureToy`。
4. 從 **開始** 功能表的 **GestureToy** 開（裝完那一頁也可以直接勾「啟動 GestureToy」）。

- 鏡頭套件與手部模型都已經在裡面，不用另外裝、不連網。沒有黑色主控台；出錯會跳訊息框。結束：系統匣的 GestureToy 圖示 →「結束」。
- **設定檔在 `%APPDATA%\GestureToy\actions.toml`**（第一次執行時從範例建立；跟 start.bat 版用的是同一份）、
  log 在 `%LOCALAPPDATA%\GestureToy\logs\`——都不在程式資料夾裡。
- **升級**：下載新版的 Setup 直接執行（裝回同一個地方，先請在跑的 GestureToy 結束，設定不動）。
- **解除安裝**：設定 →「應用程式」→ GestureToy。它會問要不要一併刪除你的設定與資料，**預設保留**。
- 自我檢查：`start /wait "" "%LOCALAPPDATA%\Programs\GestureToy\GestureToy.exe" --selftest %TEMP%\gt.txt`。

下載與安裝（SmartScreen、防毒誤判）、裝在哪裡、解除安裝、`_internal` 是什麼、自己用 `tools\build-installer.bat` 建、CI 做了什麼：
[docs/build.md](docs/build.md)。

### 用 PowerShell 或手動

```powershell
.\tools\start.ps1            # 等於 start.bat
.\tools\start.ps1 -Camera    # 等於 start-camera.bat
.\tools\start.ps1 -Check     # 等於 start.bat check
.\tools\autostart.ps1        # 開機登入時自動啟動（沒有主控台視窗；-Remove 取消；安裝版用 Setup 的選項，同一個捷徑）
```

如果 PowerShell 說不能執行指令碼：`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`。完全手動：

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt          # 只要滑鼠鍵盤
.\.venv\Scripts\python -m pip install -r requirements-camera.txt   # 要鏡頭手勢的話
.\.venv\Scripts\python -m gesture_toy                              # --camera on 開鏡頭
```

### 其他參數

```powershell
python -m gesture_toy --doctor         # 檢查環境（start.bat 每次先跑這個；--fix 需要時才在 .venv 裡 pip install）
python -m gesture_toy --check          # 只檢查設定檔（列出所有錯誤）
python -m gesture_toy --list-profiles  # 列出 Chrome／Edge／Firefox 的帳號（網址動作的 profile 要寫的名字）
python -m gesture_toy --port 8800      # 換 port
python -m gesture_toy --no-browser     # 不自動開視窗（網址會印在主控台，含這次的 token）
python -m gesture_toy --dry-run        # 什麼都不真的做，只記錄（試設定用）
python -m gesture_toy --fake-camera    # 用合成的手示範整條手勢管線（隱含 --dry-run）
python -m gesture_toy --perf 20        # 覺得慢：開鏡頭 20 秒、印效能報告（動作不會真的執行；GestureToy 開著的話先結束它）
python run.py                          # 等於 python -m gesture_toy
```

---

## 讓它變成你的：設定畫面

右邊最下面的**齒輪**（或按 `,`、或狀態球點開 →「設定」）。改完按「儲存」**馬上生效**。

| 想做 | 在哪裡 |
|---|---|
| 加一顆球、改名字、換顏色、換圖示 | 首頁「新增一顆球」（一組選項＝點了往左展開；一個動作＝點了直接執行）；點一顆球 →「外觀」 |
| 排順序 | 拖左邊的把手，或用每一列的上下箭頭（鍵盤也行） |
| 球裡放東西、搬到別顆球、拿掉、刪除 | 點一顆球 →「新增項目」；每一列右邊的盒子圖示 →「搬過去／從這顆球拿掉／刪除」（刪除前會告訴你哪些地方會跟著變） |
| 一個 CLI 工具 | 類型選「CLI／程式」：程式（可以「瀏覽…」）、**參數一格一個**（不會經過 shell）、在哪個資料夾跑、怎麼跑（顯示輸出／開了就不管／新主控台）；「存檔並試跑」 |
| 一個網址、影片、播放清單 | 類型選「網址」：網址、**哪個瀏覽器**、**哪個帳號**（下拉選單列出這台電腦上的 Chrome／Edge／Firefox 帳號）、**有痕／無痕** |
| 打開檔案、資料夾、程式 | 類型選「開啟」，「瀏覽…」會開 Windows 的選檔視窗 |
| 快捷鍵 | 類型選「快捷鍵」→「按下組合鍵」直接錄；Win 鍵的組合瀏覽器錄不到，用打的（`ctrl + win + right`） |
| 音樂 | 類型選「媒體」：媒體鍵（播放／暫停、上一首、下一首、停止、大小聲、靜音，不要的直接刪）、**我的音樂（網址）**、**我的音樂（檔案）** |
| 子選單 | 類型選「選單」；選單裡的選單在右邊會原地再往下展開一層 |
| 圖示 | 內建 70 多個（可以搜尋）、emoji，或**上傳自己的圖**（PNG／JPG／SVG／ICO，最大 256 KB） |
| 手勢綁哪個動作 | 「手勢」：內建手勢＋你錄的，照分類列出、標誤觸風險；點一個 → 綁動作、「分左右手」、調門檻（停幾秒、滑多遠…）、「試試」不用開鏡頭；手指組合用四根手指＋方向的選擇器挑 |
| 錄一個自己的手勢 | 「手勢」→「錄一個自己的手勢」：靜態姿勢或動作、取名、比 5 次（要開鏡頭）；完成後就跟內建的一樣能綁 |
| 分享一整組、搬到另一台 | 「匯入／匯出、備份」：匯出全部（原樣，含註解）或一顆球（連同它裡面所有東西）；匯入 TOML 或 JSON，**先看差異**（新增、取代、首頁多了什麼、手勢、設定）再套用 |
| 改壞了 | 同一頁的「備份」：每次存檔前自動備份，留最近 10 份，一鍵還原（還原前也會先備份） |
| 一組現成的球（選配） | 「擴充組」：內建的寫法範例（擴充組範例：簡報遙控；要用簡報請開「簡報」工具組）或**匯入一個 .toml**（別人給的、自己寫的），先看預覽、按「加入這組」才加（你改過的不蓋）；寫法在 [docs/packs.md](docs/packs.md) |

- **你的設定檔在 `%APPDATA%\GestureToy\actions.toml`**（macOS `~/Library/Application Support/GestureToy/`、Linux `~/.config/gesture-toy/`；
  `GESTURE_TOY_HOME` 或 `--config` 可以改）。旁邊是 `backups\`（備份）與 `icons\`（你上傳的圖）。
- 第一次啟動會從範例複製一份；以前放在 `config\actions.toml` 的會**自動搬過去**（舊的改名成 `actions.toml.moved` 留著），
  主控台與畫面都會告訴你一次。repo 裡的 `config/actions.example.toml` 只是種子。
- 設定畫面寫回檔案時**保留你的註解與排版**（只改那一張表、那一個欄位），先寫暫存檔再換掉（不會留下半個檔案）。
  每次寫之前都用**跟讀檔同一個驗證器**檢查，有任何問題就整批不寫、把問題列給你。
- 你同時用記事本改了檔案的話，設定畫面會說「在別的地方被改過了」並重新讀，不會蓋掉你手改的內容。

### 整合別的程式（擴充組）

- 另一個程式有自己的全域快速鍵？寫一個擴充組（開它＋送它的快速鍵，選配：讀它的按鍵檔、偵測它開著沒）匯入就好：[docs/packs.md](docs/packs.md)。

## 手改設定檔（進階）

記事本、VS Code 直接改 `%APPDATA%\GestureToy\actions.toml` 也可以。存檔後**幾秒內自動重新載入**；寫錯的話網頁上方會列出
「哪一個動作、哪一個欄位、是不是打錯字」，舊的設定繼續用。也可以先跑 `python -m gesture_toy --check`。
檔案用 UTF-8 存（VS Code、記事本預設都是；有沒有 BOM 都可以）。

每個動作長這樣：

```toml
[[actions]]
id = "desktop-next"          # 小寫英數與 - _ .
type = "hotkey"
label = "下一個桌面"          # 方塊上的字
icon = "desktop-next"        # 內建圖示名稱，或直接放一個 emoji
color = "#7c5cff"            # 方塊的主色
category = "桌面"
keys = ["ctrl", "win", "right"]
```

| type | 欄位 | 做什麼 |
|---|---|---|
| `hotkey` | `keys = ["ctrl","win","right"]`、`hide_first = true`（先把選單收起來，快捷鍵才會送到原本的視窗） | 用 Win32 SendInput 送出快捷鍵 |
| `command` | `argv = ["git","status"]`、`cwd = "C:/work/sandbox-app"`、`mode = "capture" \| "detach" \| "console"`、`timeout = 15`、`encoding = "utf-8"` | 執行 CLI。`capture` 的輸出會顯示在網頁右邊；`detach` 開了就不管（GUI 程式）；`console` 開一個新主控台視窗 |
| `url` | `url = "https://…"`；選填 `browser`、`profile`、`private`（見下面） | 用預設瀏覽器開（影片連結、`ms-settings:` 也可以）；也可以指定瀏覽器、帳號、無痕 |
| `open` | `path = "C:/work"`、`"~"`、`"%USERPROFILE%/Downloads"` | 開檔案、資料夾或程式 |
| `menu` | `items = ["play-pause","vol-up"]` | 子選單 |

幾個例子：

```toml
[[actions]]
id = "lofi"
type = "url"
label = "Lo-fi 音樂"
icon = "🎧"
url = "https://www.youtube.com/results?search_query=lofi+hip+hop"

[[actions]]
id = "code-here"
type = "command"
label = "用 VS Code 開專案"
argv = ["code", "C:/work/sandbox-app"]   # code.cmd 也找得到
mode = "detach"

[[actions]]
id = "big-log"
type = "command"
label = "最近的 commit"
argv = ["git", "log", "--oneline", "-15"]
cwd = "C:/work/sandbox-app"
```

### 用哪個瀏覽器、哪個帳號、要不要無痕

網址動作可以多寫三個欄位（不寫＝跟以前一樣，用系統預設的瀏覽器開）：

```toml
[[actions]]
id = "mail-work"
type = "url"
label = "工作信箱"
url = "https://mail.example.com/"
browser = "chrome"        # default（不寫）| chrome | edge | firefox
profile = "Profile 1"     # 那個瀏覽器的哪個帳號
private = false           # true＝無痕（Chrome）／InPrivate（Edge）／私密視窗（Firefox）
```

| 你想要 | 這樣寫 | 實際上 |
|---|---|---|
| 用平常的瀏覽器開 | 只寫 `url` | 系統預設的瀏覽器、上次用的帳號 |
| 用某個**已登入的帳號**開（例如工作的 Google 帳號） | `browser = "chrome"`、`profile = "Profile 1"` | 那個帳號的視窗，**帶著它的登入**、書籤、歷史 |
| 一個**乾淨的視窗**：不登入、不留紀錄 | `browser = "edge"`、`private = true` | InPrivate 視窗：沒有任何登入，關掉就什麼都不留 |
| 某個帳號的無痕視窗 | `browser = "chrome"`、`profile = "Profile 1"`、`private = true` | 用那個帳號的設定（書籤、擴充功能）開無痕視窗，但**不會帶著那個帳號的登入**——無痕本來就不帶 cookie，這是瀏覽器的規則，不是 GestureToy 做不到 |

**`profile` 要寫什麼**：跑一次

```powershell
.\.venv\Scripts\python -m gesture_toy --list-profiles
```

它會列出這台電腦上 Chrome、Edge 的帳號（資料夾名、顯示名稱、登入的信箱）與 Firefox 的設定檔名稱，左邊那一欄就是要寫的值。

- **Chrome／Edge 寫的是資料夾名**（`Default`、`Profile 1`、`Profile 2`…），不是你取的顯示名稱、也不是信箱。
  寫錯的話 GestureToy 會直接說找不到、不會開——因為 Chrome 遇到不存在的資料夾名會**默默建一個新的空白帳號**。
- **Firefox 寫的是設定檔名稱**（`default-release`、或你自己取的名字，可以是中文）。GestureToy 用 `-P <名稱>` 開；
  那個設定檔已經開著的話，新版 Firefox 會把網址送進那個視窗，沒開著就另開一個 Firefox。
  我們**不加** `-no-remote`：加了的話，那個設定檔已經開著時 Firefox 會跳「已在執行」的錯誤。
- 信箱只會顯示在 `--list-profiles` 的那個視窗裡，GestureToy 不會把它寫進 log 或任何檔案。
- 指定了 `browser` 就只能開 `http://`／`https://` 網址（`ms-settings:` 這種請不要寫 `browser`）。
- `profile`／`private` 一定要配 `browser = "chrome" | "edge" | "firefox"`：系統預設的瀏覽器沒有共通的方法指定帳號或無痕。

- **`argv` 一定是 list**，每個參數一格；程式不會把它拼成一串交給 shell（所以 `&&`、`|`、重新導向都不會作用）。
  真的需要 shell 功能，就自己寫明 `argv = ["cmd", "/c", "…"]` 或 `["pwsh", "-File", "C:/work/my-script.ps1"]`。
- 舊工具輸出 cp950 亂碼的話，在那個動作加 `encoding = "cp950"`。
- 按鍵名稱：`ctrl alt shift win`、`a`–`z`、`0`–`9`、`f1`–`f24`、`left right up down`、`enter esc tab space`、
  `home end pageup pagedown insert delete backspace`、`printscreen`、
  媒體鍵 `playpause nexttrack prevtrack mediastop mute volumeup volumedown`、標點 `comma period slash minus equal …`。
- 內建圖示：設定畫面的圖示庫裡看得到全部（可以搜尋）；常用的有 `desktop-prev desktop-next desktop grid stack music
  play play-pause next prev volume-up volume-down mute headphones radio note folder terminal git globe gear scissors
  camera hand mail chat calendar book cloud download coffee game star home search lock clock moon toolbox code`。
  自己上傳的圖寫成 `icon = "img:<16 位雜湊>.png"`（由設定畫面產生）。

選單首頁的順序寫在 `[launcher] items = [...]`；不寫的話就是「不在子選單裡的動作」照檔案順序。

### 右邊那一排球

`[launcher] items` 的每一個就是右邊的一顆球，由上往下：

- `type = "menu"` 的球：點了往左展開一疊選項（`items`）。選項裡又是 `menu` 的，會在原地**再往下展開一層**；
  再更深的會整疊換頁（上面有「‹ 返回」）。
- 其他動作的球：點了直接執行（例如一顆只開記事本的球）。
- 球太多會自動縮小，再多就可以捲動；**4～7 顆最好看**——把相關的東西收進 `menu`，像預設那樣分成媒體、瀏覽器、視窗與桌面、截圖、我的。
  選項（或球）多過畫面時，鍵盤、用手捏著選到哪裡就捲到哪裡：選到的那一列一定整個看得到，上一列、下一列露出一截，
  還有東西的那一邊淡出、旁邊的捲軸跟著動。
- 球與選項的顏色是那個動作的 `color`，圖示是 `icon`。
- 最上面那顆小球是**鏡頭／手勢的狀態**：顏色＝狀態（關閉、偵測中、停住…、準備好、觸發！），開著的時候右上角有紅點、
  看得到手的時候裡面畫骨架。點開是鏡頭開關、每個手勢的「試試」、最近的動作。
- 球那一排的**最後一顆是小的「收起」**（內建、永遠在最後、不能刪、不佔 `1`–`9`）：用手捏著往下拉到底就停在它上面，
  快速捏一下就收起來（鍵盤是 `↓` 到底再 `Enter`，或直接 `Esc`）。
- 最下面：設定的齒輪，以及指令輸出的抽屜關掉後叫回來的按鈕。

視窗與版面：

```toml
[app]
window = "sidebar"     # sidebar＝貼在主螢幕右邊、整個高度（預設）| app＝一般小視窗 | fullscreen＝全螢幕
sidebar_width = 440    # 側邊欄的寬度，單位是「100% 縮放時的像素」；Windows 縮放 150% 時實際是 660 個像素
layout = "orbs"        # orbs＝右邊一排球（預設）| grid＝舊的方塊格（配 window = "app" 最好看）
effects = "light"      # light＝效能優先（預設：畫面靜止，沒有一直在動的裝飾）| full＝會動的背景、呼吸的光（比較吃 CPU／GPU）
```

- 側邊欄：開 Edge／Chrome 的 app 視窗時先用參數告訴它位置，視窗一出現再用 Win32 把它**精確貼齊**
  主螢幕工作區（扣掉工作列）的右邊；每次叫出來都會重新貼齊（換過解析度、被拖走都會回去）。
- 只會搬 GestureToy 自己開的那個視窗；找不到 Edge／Chrome、退回成預設瀏覽器的一般分頁時，**不會**去動你的瀏覽器。
- `layout`、`effects` 改了存檔馬上生效；`window` 要重新啟動。

### 手勢綁定也是資料

```toml
[gestures.bindings]
"motion.swipe_up" = "ui.show"       # 內建：ui.show／ui.hide／ui.toggle
"motion.swipe_left" = "desktop-prev"
"motion.swipe_right" = "desktop-next"
"motion.swipe_down" = "media"       # 綁到一個 menu＝叫出啟動器並直接打開那一顆球（第二層的選單會打開它的球並展開它）
"pose.thumbs_up" = "play-pause"     # 比讚停住 0.6 秒：播放／暫停
"motion.circle_cw" = "vol-up"       # 比食指畫一圈（順時針）：大聲一點
"two.both_open" = "ui.lock"         # 雙手張開停住 1 秒：暫停手勢（暫停時手勢不做任何事，再比一次繼續）
"custom.c1a2b3c4" = "terminal"      # 你自己錄的手勢（id 在設定畫面看得到）
```

**能綁的手勢**＝手勢庫的目錄（[docs/gestures.md](docs/gestures.md) 有每一個怎麼比、誤觸風險、建議用途、預設門檻）：

| 分類 | 名字 |
|---|---|
| 靜態（停住才算） | `pose.open_palm` 張開手掌、`pose.fist` 握拳、`pose.point` 食指、`pose.v_sign` 比 V、`pose.three` 三、`pose.four` 四、`pose.thumbs_up` 讚、`pose.thumbs_down` 倒讚、`pose.ok` OK、`pose.pinch` 捏、`pose.rock` 搖滾、`pose.call_me` 打電話、`pose.l_shape` L 形 |
| 動態 | `motion.swipe_up/down/left/right` 滑動（先武裝）、`motion.push` 往前推、`motion.pull` 往回拉（先武裝）、`motion.circle_cw`／`circle_ccw` 畫圈、`motion.wave` 揮手（**誤觸風險高**）、`motion.v_swipe_left/right` V 手勢左右滑 |
| 手指組合（停一下再滑） | `fingers.<組合>.swipe_up/left/right`：`<組合>` 是四個 0／1，依序是食指、中指、無名指、小指（1＝伸出），例如 `fingers.1100.swipe_up` 比 V 往上滑、`fingers.1001.swipe_left` 食指＋小指往左滑（15 種組合 × 3 個方向） |
| 雙手 | `two.spread` 雙手拉開、`two.together` 雙手靠近、`two.both_open` 雙手張開停住、`two.both_fists` 雙手握拳停住 |
| 自己錄的 | `custom.<id>` |

`motion.pinch_drag`（捏住拖曳）與 `two.zoom`（雙手縮放）是連續的（只送位置、比例，沒有「觸發」的那一下），不能綁動作；
練習場看得到它們的數值。**只有綁了動作的手勢會被偵測**：綁得少、誤觸少（練習場開著時例外：全部都看，但不執行）。

**舊名字照樣能用**：第一版的名字讀檔時換成正式名稱，舊的設定檔不用改；設定畫面存檔時寫的是正式名稱（會把舊的那一行換掉）。
同一個手勢新舊名字都寫了＝設定檔錯誤（不知道聽哪一個）。

| 舊名字 | 正式名稱 |
|---|---|
| `swipe_up`、`swipe_down`、`swipe_left`、`swipe_right` | `motion.swipe_up`、`motion.swipe_down`、`motion.swipe_left`、`motion.swipe_right` |
| `both_palms` | `two.both_open` |
| `right.swipe_left`（任何 `left.`／`right.` 加舊名字） | `right.motion.swipe_left` |

**分左右手**：名字前面加 `left.` 或 `right.`，只綁那一隻手；沒加的＝哪隻手都可以。先找有手的、再找沒手的。
雙手手勢（`two.*`）不能加：

```toml
[gestures.bindings]
"motion.swipe_left" = "desktop-prev"        # 哪隻手都可以
"right.motion.swipe_left" = "media"         # 但右手的左揮改成打開媒體（有點的名字在 TOML 裡要加引號）
"left.pose.v_sign" = "snip"                 # 左手比 V：截圖
"right.pose.v_sign" = "next-track"          # 右手比 V：下一首
```

**逐個手勢調門檻**：`[gestures.params]`（設定畫面「手勢」→ 點一個手勢 →「參數」會幫你寫；範圍檢查跟手勢庫同一套）。
`[gestures]` 的 `arm_hold`、`swipe_distance`、`swipe_time`、`cooldown`、`both_hold`… 照樣是武裝、四個滑動、雙手張開的預設：

```toml
[gestures.params]
"pose.thumbs_up" = { hold = 0.8 }               # 比讚要停 0.8 秒才算
"motion.swipe_left" = { distance = 1.3 }        # 左揮短一點也算（只有左揮；其他滑動照 swipe_distance）
"motion.wave" = { reversals = 4, cooldown = 3 } # 揮手要來回 4 次
```

**自己錄一個手勢**：設定 →「手勢」→「錄一個自己的手勢」（要開著鏡頭）：

1. 選「靜態姿勢」（一個手型，例如爪子、食指＋中指＋大拇指）或「一個動作」（有形狀的：打勾、Z、三角形），取個名字。
2. 照畫面說的做 5 次：姿勢是停住 0.4 秒後自動錄 1 秒；動作是先停住、做完再停住。每一次換個角度或距離。
   畫面會說「手不在畫面中」「動作太快／太短」「第 3/5 次 OK」；錄壞的那次可以「丟掉上一次」。錄的期間手勢不會觸發任何動作。
3. 按「完成」：跟內建的或你之前錄的太像會被拒絕，並告訴你跟哪一個太像（例如「跟『讚』太像」）——換一個明顯不一樣的手勢。
4. 存好之後它就在「自訂」那一類，跟內建的一樣綁動作、分左右手、在練習場練；也可以改名、刪除（綁定會一起拿掉）。

錄好的手勢在 `%APPDATA%\GestureToy\gestures\<id>.json`（跟設定檔放在一起），裡面**只有從 21 個點算出來的數字，沒有任何影像**。
沒有鏡頭時錄不了（畫面會說），可以先到練習場用「模擬一次」看內建的手勢怎麼比。

內建動作：`ui.show`、`ui.hide`、`ui.toggle`、`ui.lock`（暫停手勢）、`ui.box`（手勢盒）、`ui.practice`（練習場）。
狀態球點開後，每個手勢旁的「試試」可以不開鏡頭就試綁定（grid 版面在左邊的卡片上）。

### 浮動、收起、系統匣（Windows 的原生視窗）

Windows 上啟動器住在一個**原生的無邊框視窗**（pywebview＋WebView2，Windows 11 內建、Windows 10 通常跟 Edge 一起裝了）：
永遠在最上層、不佔工作列與 Alt+Tab。

| 怎麼叫出來 | 怎麼收起來 |
|---|---|
| 滑鼠碰**主螢幕最右邊**停 `edge_dwell` 秒（不搶焦點，你原本的視窗還是在前面） | 滑鼠離開視窗 `collapse_delay` 秒（只有 `dock = "edge"`；開著設定、練習場時不收） |
| 點右邊那一條光 | `Esc`、球那一排最下面的「收起」（用手捏著往下拉到底、快速捏一下）、再按一次快捷鍵 |
| `Ctrl+Alt+Space`、上滑手勢、系統匣「顯示」（會拿到焦點，鍵盤可以直接用） | |

```toml
[app]
shell = "auto"         # auto（Windows 上用原生視窗）| webview | browser（以前的 Edge／Chrome app 視窗）
dock = "edge"          # 收起時：edge＝縮成右邊一條 | tray＝整個藏到系統匣 | minimize＝縮到工作列
edge_reveal = true     # 滑鼠碰右邊就展開
edge_dwell = 0.25      # 停多久（秒）
collapse_delay = 0.8   # 離開多久收起（秒）
tray = true            # 系統匣圖示：顯示／設定／鏡頭開關／結束
start_view = "status"  # 啟動時：status＝展開、狀態那一疊打開（鏡頭狀態、手勢清單）| rail＝只有一排球
```

也可以在「設定 → 浮動與收起」改。沒有 pywebview 或 WebView2 時會自動退回瀏覽器視窗（`start.bat check` 會說）。
系統匣的「結束」會關掉整個 GestureToy；從 start.bat 跑的話關掉那個黑色視窗也可以。

### 其他設定

```toml
[app]
port = 8765
browser = "auto"     # auto | edge | chrome | default（一般分頁）| none（不自動開視窗）
window = "sidebar"   # sidebar＝右邊側邊欄 | app＝獨立小視窗 | fullscreen＝全螢幕沉浸（F11 可切換）
sidebar_width = 440
layout = "orbs"      # orbs | grid
open_on_start = true
# summon_hotkey = ["ctrl", "alt", "space"]   # 舊的寫法，照讀；現在寫在下面的 [hotkeys]

[hotkeys]            # 全域快捷鍵集中在這裡（設定 →「操作與按鍵」會幫你寫、存之前先說撞到什麼）
"ui.toggle" = ["ctrl", "alt", "space"]   # 叫出／收起；[] 關掉
"ui.lock" = ["ctrl", "alt", "p"]         # 暫停全部手勢（預設不設）
# "play-pause" = ["ctrl", "alt", "o"]    # 也可以給自己的動作；要有 Ctrl、Alt 或 Win

[camera]
enabled = true       # 啟動就開鏡頭（只在鏡頭套件與手部模型都在的時候；沒裝就照常啟動）。不要就寫 false
device = 0           # 第幾支鏡頭
mirror = true
preview = true       # 狀態球裡畫手的骨架（只有 21 個點，沒有影像）

[gestures]
sensitivity = "easy" # 滑動的靈敏度：easy（預設）| normal | strict，決定下面這幾個滑動數字的起點
arm_hold = 0.5       # 停幾秒武裝
arm_window = 2.5     # 武裝後幾秒內有效（easy 是 2.5；normal、strict 是 2）
cooldown = 0.8
swipe_distance = 1.4 # 快的一下至少幾個「手掌」遠（人離鏡頭遠近都一樣；easy 1.4、normal／strict 1.6）
swipe_time = 0.45    # 而且要在幾秒內滑完
```

上面都是不寫時的預設（`sensitivity = "easy"`）：只寫你要改的那一行，其他照靈敏度。設定畫面的「手勢」頁顯示的是實際生效的數字。

---

## 鏡頭：安裝、開、關、隱私

- **還沒裝鏡頭套件**：按鏡頭開關（或 `C`）會問「要現在幫你裝嗎？」（MediaPipe＋OpenCV 約 130 MB，再加手部模型 8 MB）。
  按「幫我裝」就在 GestureToy 自己的 `.venv` 裡 `pip install -r requirements-camera.txt`、下載模型，**不用重開**鏡頭就打開了；
  過程一步一步顯示。失敗的話會列出 pip 的最後幾行與手動指令。安裝版（GestureToy-Setup）已經包好，不會問。

- **啟動就開**（預設 `[camera] enabled = true`）：鏡頭套件與手部模型都已經在這台電腦上時（安裝版都包好了；從原始碼跑則是裝過一次之後），
  啟動就打開，狀態那一疊也是打開的，一眼看得到「● 鏡頭開啟中」。還沒裝的話照常啟動、**啟動時不會自己下載任何東西**，
  按鏡頭開關一鍵安裝（下面）。你的設定檔寫了 `enabled = false`（以前的版本預設是這樣）就照你的，不開。
- **開關**：點右邊最上面的狀態球 → 「鏡頭」那一列、鍵盤 `C`、`start-camera.bat`（或 `--camera on|off`：這一次照這個，模型還沒下載就下載），
  或設定檔 `[camera] enabled`（grid 版面是右上角的 `CAM` 開關）。關掉＝釋放鏡頭裝置（鏡頭燈會熄）。
- **視野：預設自動、先求快**：`[camera] width`／`height` 不寫＝自動，從 640×360 開始試 16:9（完整視野；寬螢幕的鏡頭給 4:3 時常常是從中間切一塊、
  左右少一截，手很快就出畫面）；16:9 都不夠快（< 20 fps）就用夠快的 4:3。手部模型只吃 640 寬，大畫面只會更慢。
  舊版預設的 640×480 也當成自動。點開狀態球，小地圖下面寫著鏡頭真的給的大小與 fps。
- **不會因為重開而當掉**：一次只有一個執行緒拿著鏡頭（重新載入設定時先等舊的放開）；只有鏡頭用得到的設定改了才重開；
  鏡頭被別的程式佔用會自動重試，DirectShow 打不開就換 Media Foundation；還是不行（或鏡頭那條執行緒出了任何錯）就先關著、
  說一句人話的原因（英文細節只寫進 log），狀態是「等鏡頭」：每 30 秒安靜地再試一次，按 `C` 或「鏡頭」那一列＝現在就試
  （`[camera] retry = false`＝以前的樣子：停下來寫「出錯了 · 按 C 或這裡重試」）。手部模型下載失敗這種要你處理的才是「出錯了」。
- **看得到它開著**：狀態球的顏色與下面的字（鏡頭關／偵測中／停住…／準備好／觸發！）、右上角的紅點；
  時鐘下面那一列寫著現在的狀態；狀態球點開後有紅字「鏡頭開啟中 · 影像不存檔、不上傳」。
- **影像不落地、不上網**：畫面只在記憶體裡交給 MediaPipe 算出 21 個點就丟掉，不存檔、不送到網路，
  連網頁都拿不到影像——狀態球裡的骨架是用那 21 個點畫的。整個程式唯一會連網的是第一次下載模型。
  細節：[docs/security.md](docs/security.md)。

### 預設的工具列（新裝的人）

第一次啟動的一分鐘導覽（第 3 張）問一次要放哪幾組（之後在設定 →「內建工具組」隨時加、隨時拿掉）。內建工具組**不複製進你的設定檔**：
新版本改了、加了項目你自動拿到，你收起、改名、排過的都留著；也可以「變成我自己的」（[docs/kits.md](docs/kits.md)）。

| 球 | 預設開著的 | 預設收起（勾出來才有） |
|---|---|---|
| 🎵 媒體（含音量） | 播放／暫停、上下首、倒退快轉、按 YouTube 自己的「略過」、換控制的播放器、大小聲、靜音（[docs/media.md](docs/media.md)） | 播放速度 |
| 🌐 瀏覽器 | 上一頁／下一頁（滑鼠側鍵，送到游標底下的視窗）、重新整理、新分頁、上／下一個分頁、重開分頁、放大／縮小／100%、網址列、找字、捲一頁 | ⚠ 關掉分頁、新視窗、無痕視窗、下載清單、全螢幕 |
| 🖥 視窗與桌面 | 顯示桌面、所有視窗、切到上一個程式、靠左／靠右、最大化、還原／最小化、上／下一個桌面、搬到另一螢幕 | 新的桌面、⚠ 關掉這個桌面、⚠ 關閉視窗 |
| ✂ 截圖 | 截一塊、整個螢幕到剪貼簿、整個螢幕存成檔案、這個視窗到剪貼簿 | 截圖的資料夾、錄影、錄下剛剛 30 秒、Game Bar（Xbox Game Bar） |
| ⭐ 我的 | 你自己的：種子放了下載、文件、YouTube、搜尋當例子 | |
| （不佔一顆球）常用編輯 | 複製、貼上、復原、重做、全選——給手勢用（「操作與按鍵」綁） | ⚠ 剪下、存檔 |
| （選配，預設沒開）簡報 | 從頭放映、下一張、上一張、黑畫面、結束 | 從這一張放映、白畫面 |

- **鍵送到你原本在用的那個視窗**：從啟動器按，它先收起、等自己真的不見、把焦點還給你原本的視窗才送（截圖裡不會有它）；用手勢觸發的直接送。
- **瀏覽器、簡報的鍵只送給瀏覽器（簡報軟體）**：Ctrl+W、F5 在別的程式裡是別的意思。最前面不是 → 不送、說為什麼（「現在最前面的不是瀏覽器（是 notepad）」）。
  用瀏覽器核心的 app 的人：`[kits.browser] any_app = true`。
- ⚠＝有後果：預設收起；勾出來之後從啟動器按，那一列會寫「再按一次確認（3 秒）」並倒數，3 秒內再按一次才送，兩次之間至少 2 秒
  （手勢觸發的不問第二次）。
- 沒送出（最前面不是瀏覽器、系統管理員的視窗、播放器不支援…）是**黃色**的「沒送出：原因」，不是紅色的錯誤；啟動器不收起。
- 每一組有「建議的手勢」（例如食指往左／右滑＝上一頁／下一頁、比 V 停住＝截一塊），**預設一個都不綁**：設定 → 內建工具組 → 那一組 →「綁上」。

| 瀏覽器 | 視窗與桌面 | 截圖 | 常用編輯（拉到首頁） | 簡報（開了之後） |
|---|---|---|---|---|
| ![瀏覽器](docs/screenshots/kit-browser.jpg) | ![視窗與桌面](docs/screenshots/kit-windows.jpg) | ![截圖](docs/screenshots/kit-capture.jpg) | ![編輯](docs/screenshots/kit-edit.jpg) | ![簡報](docs/screenshots/kit-slides.jpg) |

## 手勢

預設綁好的幾個（其他 60 多個與你錄的，在「設定 → 手勢」綁）：

| 手勢 | 怎麼比 | 預設做什麼 |
|---|---|---|
| ✋ 武裝 | 對著鏡頭**張開手掌（五指打開）停住 0.5 秒**；狀態球的黃色圈會跑滿、變綠 | 之後 2.5 秒內的滑動才算數 |
| ↑ 上滑 | 武裝後，手**由下往上**滑一段（大約一個手掌、9～10 公分，1 秒內；不用很快，滑出畫面上緣也算，手指可以放鬆） | 叫出選單（把視窗拉到最前面） |
| ← → 左右揮 | 武裝後，手**往左／往右**揮一段（一個多手掌） | **0.4.0 預設不綁**（伸懶腰就切桌面）；設定 → 內建工具組 → 視窗與桌面「綁上」＝上／下一個虛擬桌面（0.3.0 的預設） |
| ✌️↑ 比 V 往上滑 | **比 V（食指＋中指）停一下（0.2 秒）**，快速往上滑；不必先張開手掌 | 叫出選單（跟上滑一樣） |
| ✋✋ 雙手張開停住 | **兩隻手都張開、停住 1 秒** | 暫停手勢：暫停時任何手勢都不做事（隱私、不想被誤觸），再比一次繼續；狀態球與那條光變琥珀色＋⏸ |
| 🤏 捏 | 拇指尖碰食指尖再放開 | 只在**手勢盒**裡用：食指尖是指標，停在哪一格就亮哪一格，快速捏一下＝執行（捏住不放、捏著拖都不算） |

- **手指組合**：伸出食指、中指、無名指、小指的任一種組合（大拇指不管；15 種），**停住 0.2 秒當開關**，再快速往上、左、右滑——
  45 種，每一種都能綁不同的事、也能只綁左手或右手（`right.fingers.1000.swipe_right` ＝右手比食指往右滑）。
  滑多遠、多快跟武裝後的滑動是同一組數字、同一個裁判（一樣好滑：慢一點、短一點、滑出畫面也算）。四指全開就是原本的「武裝後滑動」、比 V 左右滑就是「V 手勢左右滑」（同一下只觸發一次）；
  **往下滑不做**（跟比完手勢把手放下分不開）。無名指單獨伸直這類很難比的組合，設定畫面標「誤觸風險：高」＝很難比穩、時靈時不靈。
  設定畫面「手勢 → 手指組合」用四根手指的開關＋方向挑一個來綁，下面的小表看得到哪些綁了；細節在 [docs/gestures.md](docs/gestures.md)。
- **滑動的靈敏度**（設定 → 手勢，最上面）：**容易**（預設：比較像真人的滑動約 9 成滑得成）、一般（約 7 成）、嚴格（舊版的規則，約 4 成，
  最不會誤觸）。數字怎麼量的、為什麼往上滑以前特別難：[docs/gestures.md](docs/gestures.md)「滑動為什麼難」。
- **兩隻手、整個畫面**：最多同時看兩隻手，整個鏡頭畫面都偵測（狀態球點開，下面的**小地圖**每隻手一個點），各自解鎖、各自滑動，
  綁定可以分左右手（見上面「分左右手」）。左右照 MediaPipe 的判斷，
  `[camera] mirror = false` 時會自動換過來；兩隻手說成同一邊時照畫面上的位置分。
- **練習場**（狀態球 →「練習場」，或綁 `ui.practice`）：畫出兩隻手的骨架（只有 21 個點，沒有影像）、每隻手現在的狀態
  （「張開手掌…穩住 0.3s」「已解鎖 1.8s：滑！」「看到：讚」「捏住」），觸發的那一下大字顯示。兩種練法：
  「一步一步」（解鎖、上滑、左揮、右揮、捏、雙手張開，各做 3 次；滑動那幾步有示範動畫、**即時的量表**（這一筆走了幾公分、
  花了幾秒），沒滑成會用白話告訴你為什麼：太慢、還差幾公分、斜掉、手太早出畫面、還沒解鎖、手掌合起來）、
  「任選一個手勢」（內建的、手指組合、你錄的，挑一個照著說明比，數成功幾次）。右下「手勢庫看到的」：每隻手現在的姿勢、
  看到哪幾根手指（「看到：食指＋中指（1100）」）、五根手指伸直多少、停住到幾成、武裝、拖曳、雙手縮放。**練習場開著時所有手勢都會被偵測，但不會真的執行**（設定畫面開著時也一樣只顯示、不執行；紀錄、log 會寫「上滑被略過：設定開著…」）；
  沒有鏡頭也能按「模擬一次」學流程。原生視窗裡會自動變寬。
- **手勢盒**（狀態球 →「手勢盒」，或綁 `ui.box`）：一顆球的項目排成大格子（哪一顆球在盒子上方選，或 `[gesture_box] menu`）；
  畫面中間 70% 的範圍對到整個盒子，手不用伸到鏡頭邊上。滑鼠點也可以。

### 用手操作工具列（不用武裝）

開著鏡頭、啟動器展開的時候，用捏來選工具——跟鍵盤是同一套：

| 手 | 等於 | 做什麼 |
|---|---|---|
| 捏住（大拇指碰食指）往上／往下 | `↑` `↓` | 一格一格選（一格大約 1/3 個手掌，有段落感；手動得快會一下走好幾格） |
| 快速捏一下（0.4 秒內放開、手沒動） | `Enter` | 進入：打開那顆球、執行那個選項 |
| 捏住往左 | `←` | 往裡面一頁：打開選項、展開子選單（選項就在球的左邊，手跟著它走） |
| 捏住往右 | `→` `Esc` | 退回上一頁 |
| 在球那一排捏住往下拉到底 | `↓` … `Enter` | 停在最下面那顆「收起」，快速捏一下＝收起來 |
| 放開 | — | 什麼都不做：選好、換好頁、捏久了、捏著調了一下位置再放開，焦點都留在原地 |

- 收成右邊一條的時候：**捏住不動一下**就展開（或照舊用上滑、快捷鍵）。
- 選項很多、畫面放不下：選到哪裡就捲到哪裡（食指模式一下跳回最上面也一樣），手勢盒的指標指到上下緣也會往那邊捲。
- 正在捏的那隻手不會觸發別的手勢；另一隻手照常。暫停手勢、開著設定或練習場時不導覽。用手捏關不了鏡頭（按 `C`）。
- 要**停著**捏住一下才算（約 0.15 秒）：滑動途中手指剛好靠在一起不算，上滑不會被它吃掉。手勢沒執行的時候紀錄會寫為什麼
  （「這隻手正在操作工具列」「暫停手勢中」「設定開著」），選單已經開著又上滑，球會閃一下、紀錄寫「選單已經開著」。
- 設定 →「用手操作工具列」：開關、哪隻手（任一／左／右）、加速（不加速／一點／很多）、一格多遠、快速捏一下要多快、手最多動多少、
  **食指模式**（食指指著選、快速捏一下進入）。
  設定檔是 `[navigation]`；細節與為什麼這樣對應：[docs/gestures.md](docs/gestures.md)「用手操作工具列」。

### 實驗室：空中滑鼠（測試中、預設關）

手移動電腦的游標（照手移動幾公分算、慢＝準快＝遠）：拇指碰食指一下＝左鍵（兩下雙擊、三下選一整段）、捏住移動＝拖曳；拇指碰中指一下＝右鍵、捏住上下左右移動＝捲（甩一下會繼續滑）。分不清楚是哪根手指就什麼都不送。
**它可以點到任何東西**，所以：設定 →「實驗室：空中滑鼠」先打開它，再按 **Ctrl+Alt+M**（或那一頁的「開始」）才開始；
開著的時候最上面一條紅黃色的橫幅，**Esc**、Ctrl+Alt+M、**雙手張開停住**、橫幅的「停止」都會馬上停。
**手離開鏡頭只是暫停**（橫幅變灰藍色「暫停中：手回到鏡頭前就繼續」）：按著的鍵馬上放開，手放下休息、換個位置都沒關係；
手回來等一下下，就從游標現在的位置接著移（像滑鼠，不會跳到手指的地方；設定裡可以改成「指哪到哪」）。
手指走到範圍的邊、游標還沒到螢幕邊時會提示「到邊了」：放下手、回到中間再來，像把滑鼠拿起來放回滑鼠墊中間。
捏的那一刻不按、放開才點（游標不會被捏帶走）。手剛伸進來、在畫面邊上、手在動、拿著手機時不會點，點太快會先暫停一下。
**其他的鍵在「更多」環上**：拇指碰食指**捏住不動一下**（0.6 秒），游標旁長出一圈——往上＝中鍵、往右＝右鍵、往左＝下一下加 Ctrl
（左上＝Shift；多選、範圍選，同一格再選一次＝鎖住）、右上＝下一下拖用中鍵（自動捲動、平移畫布）、往下或原地放開＝取消；
環開著時 ↑ ↓ ← → Enter 也可以選。**兩手都捏住、停一下，拉開／靠近＝放大／縮小**（Ctrl＋滾輪；講話、拿東西的手不算）。
![「更多」環（橫幅上跟游標旁同一份）](docs/screenshots/air-ring.jpg)
只在 Windows 上真的動游標（其他系統只記錄；macOS 還沒做）。
設定檔是 `[air_mouse]`；安全的細節：[docs/security.md](docs/security.md)「實驗室：空中滑鼠」。

為什麼要先武裝：抓頭、拿杯子、揮手打招呼都很像手勢（HCI 裡叫 Midas touch 問題）。
「張開手掌停住」是日常很少做的動作，當成開關，誤觸會少很多。觸發後有 0.8 秒冷卻，揮完把手收回來不會被當成反方向。
不用武裝的手勢（靜態姿勢要停住、畫圈要先比食指、V 手勢滑要先比 V）各有自己的「起手式」；**揮手**什麼都不用，
所以設定畫面綁它之前會先提醒你只綁無害的動作。**一個動作只會觸發一個手勢**：同一隻手觸發後 0.5 秒內不觸發別的，
武裝的動畫與「沒滑成」的提示跟真正觸發的是同一組數字。

---

## 已知限制（請先讀）

- **只在 Windows 上真的會動**。其他系統一律 dry-run（只記錄）。
- **鏡頭、真的送鍵、視窗聚焦，在開發環境（Linux 容器、沒有鏡頭）都沒辦法實測**；
  手勢偵測是用合成的關鍵點序列測的。第一次在 Windows 上用，`[gestures]` 的數字可能要調。
- **便宜的 webcam 揮太快會糊掉**，MediaPipe 會「看不到手」幾格。偵測器有容忍（掉幾格沒關係；
  手在高速中消失、已經走了六成距離也算），但光線暗的時候還是會漏。房間亮一點、鏡頭 30 fps 最好。
- **覺得慢、要試好幾次**：設定 →「效能」看鏡頭真的給幾 fps（暗的時候常常只剩一半）、推論幾 ms、武裝被打斷幾次，
  按「複製效能報告」貼給我們（只有數字，沒有影像、路徑、名字）。量法與開發機上的數字：[docs/research.md](docs/research.md)「效能」。
- **把視窗叫到前面**：Windows 只讓「剛收到使用者輸入」的程式搶前景。用手勢叫的時候會先送一下 Alt 解鎖，
  大多數情況可以；不行的話視窗會在工作列閃，按一下就好。
- **虛擬桌面**：啟動器視窗在哪個桌面，叫出時 Windows 可能會跳回那個桌面。想讓它在每個桌面都出現：
  `Win + Tab` → 在 GestureToy 視窗上按右鍵 →「在所有桌面上顯示這個視窗」（視窗開著就一直有效）。
- **送不到系統管理員權限的視窗**：前景是「以系統管理員身分執行」的程式時，Windows（UIPI）會擋掉模擬按鍵。
- 全域快捷鍵如果被別的程式佔用，網頁會跳出一句中文（是哪一組、做什麼的）：設定 →「操作與按鍵」換一組，或關掉那個程式之後按「重試」。
- **側邊欄貼齊在開發環境沒辦法實測**：位置用 `SystemParametersInfo(SPI_GETWORKAREA)`（暫時切成 per-monitor DPI）
  算、用 `SetWindowPos` 搬，並扣掉 Windows 10／11 視窗四周看不見的邊框；這些呼叫順序用假的 user32 測過，
  但真的螢幕、真的縮放（125%、150%）、Edge／Chrome app 視窗能縮到多窄，要在 Windows 上看。
  瀏覽器不肯縮到 `sidebar_width` 那麼窄的話，會保持它的寬度、往左挪到右邊貼齊。只用**主螢幕**。
- **原生視窗、收成一條、滑鼠碰邊、系統匣、選檔視窗在開發環境（Linux）都沒辦法實測**：展開／收起的規則用假的時鐘與游標測過
  （`tests/test_shell.py`），pywebview 的 API 對過 6.2 版的簽名，但真的 WebView2 視窗、縮放 125%／150%、多螢幕要在 Windows 上看。
  只看**主螢幕**的右邊；主螢幕右邊還接著另一台螢幕的話，滑鼠會直接滑過去（停在邊上才會展開）。
- 用瀏覽器視窗（`shell = "browser"` 或沒有 WebView2）時，側邊欄是一般視窗，不會永遠在最上層：被蓋住了就用快捷鍵或上滑手勢叫回來。
- 兩隻手的左右判斷、捏、雙手張開都是用合成的手測的；真的鏡頭下門檻（`pinch_on`、`pinch_off`、`both_hold`）可能要調。
- **用手操作工具列、空中滑鼠也只用合成的手測過**：段落（一格 0.35 個手掌）、加速、快速捏一下與「停一下再捏」的門檻，
  空中滑鼠的範圍、平滑、點擊與拖曳，都要在真的鏡頭前試過再調（`[navigation]`、`[air_mouse]`）；真的 `SendInput` 移動游標、
  125%／150% 縮放、多螢幕只能在 Windows 上看。
- **70 個手勢庫的手勢與自己錄手勢，也只用合成的 3D 手測過**（規則、狀態機、從鏡頭那條路一路到執行動作）；
  真的鏡頭下哪幾個準、哪幾個要調門檻（`[gestures.params]`），要在 Windows 上用練習場「任選一個手勢」試。
  大拇指是最不準的一根：「四」跟「張開手掌」、「食指」跟「L 形」最容易認不出來（不會認錯，只是不觸發）。

## 專案結構

```
gesture_toy/
  __main__.py        python -m gesture_toy：讀設定、起 server、開視窗（原生外殼或瀏覽器）
  doctor.py          環境檢查（start.bat 呼叫；只用標準庫）；Python 版本範圍 PY_MIN／CAMERA_PY_MAX
  paths.py           你的設定、備份、圖示、本機狀態放在哪（第一次從範例複製、搬舊的 config/actions.toml）
  selftest.py        --selftest：檢查這一份程式本身（打包好的 exe 建完就跑它）
  config.py          設定檔讀取與驗證（一次列出所有錯誤）；手勢綁定只在 Config.resolve_binding 查
  settings.py        設定畫面的寫入：tomlkit 保留註解、同一個驗證器、樂觀鎖、備份、匯入匯出
  packs.py           擴充組（內建的 config/packs、你匯入的 packs/）：讀、存、按鍵檔只讀對照表裡的 key、偵測只給畫面；「加入這組」寫檔在 settings.add_pack
  icons.py           自己上傳的圖示（看檔頭、雜湊命名、SVG 白名單）
  camera_install.py  一鍵安裝鏡頭套件（固定的 pip argv、進度事件）
  actions.py         動作分派：只認 id（HTTP、手勢、快捷鍵共用）
  kits.py            內建工具組（config/kits/：媒體、聲音、瀏覽器、視窗與桌面、截圖、編輯、簡報）與「執行之後」（docs/kits.md）
  kitsend.py         工具組的鍵送給誰：從啟動器按先讓開、把焦點還回去；滑鼠側鍵（上一頁／下一頁）；只有一個桌面時說一聲
  hooks.py           v0.4.0 各包接進 runtime／server 的地方（Extension、EXTENSIONS、SETTINGS_OPS；docs/plans/v040-contract.md）
  system.py          鎖定、睡眠、全螢幕的遊戲、系統管理員的視窗（暫停手勢、不送進去）；叫出之前在最前面的視窗、把焦點還回去
  controls.py        操作與按鍵：[hotkeys]（全域快捷鍵的唯一一張表）、衝突、小抄
  history.py         紀錄（[privacy]：只在這次開著時｜一直記著｜不要記）、「不是我要的」、第一次的導覽、[lock]
  wizard.py          新增一個工具的精靈（範本、一樣的動作、推薦的手勢）
  myfiles.py         我的東西（P9）
  indicator.py       一個指示、一套顏色（接手中／暫停／關）：給游標旁的光圈用的 Python 那一半（網頁那一半在 web/nav.js）
  runtime.py         把設定、平台、鏡頭、偵測器、事件、外殼綁在一起
  server.py          本機 server（Host／token／Origin 檢查、請求大小上限、SSE）
  events.py          事件匯流排（執行緒 → 網頁）
  shell/             原生視窗：edge.py（滑鼠碰邊的狀態機）、webview.py（pywebview＋系統匣）、art.py（系統匣圖示）
  platform/          Windows（SendInput、視窗、游標、工作區）、dry-run、瀏覽器、選檔視窗（dialogs.py）、滑鼠（mouse.py：空中滑鼠用）
  gestures/          library/（手勢庫：70 個內建手勢（含手指組合）＋自訂手勢，唯一會觸發的地方，docs/gestures.md）、link（鏡頭的手接到手勢庫）、
                     registry（能綁的名字、舊名字）、landmarks、detector（武裝動畫、沒滑成的原因）、strokes（滑動的裁判）、
                     hands（兩隻手、捏、指標）、navigator（捏住上下選、快速捏一下進入：只送 nav 事件、不執行）、
                     navgate（哪一次捏是故意的：滑動途中手指靠在一起的不算）、presence（手的狀態：接手中／暫停／關，docs/presence.md）、
                     camera（鏡頭）、
                     capture（鏡頭只讀、推論只拿最新的一格）、model（模型快取）、synthetic（合成的手）、
                     swipelab（量滑動的成功率、誤觸、不同 fps 下要幾秒）
  perf.py            效能的數字與報告（設定的「效能」頁、--perf）
  lab/               實驗室（測試中、預設關）：air_mouse.py（空中滑鼠；真的動游標的是 platform/mouse.py）、calibrate.py（校正與教學）
  media/             媒體控制（控制哪一個、退回快捷鍵、按 YouTube 自己的「略過」）與聲音（音量、麥克風；docs/media.md）
  web/               index.html、app.css＋orbs.css＋settings.css＋practice.css＋nav.css、app.js（核心）＋orbs.js／grid.js（版面）＋
                     settings.js（設定）＋practice.js（練習場、手勢盒）＋fingers.js（手指組合的選擇器，兩邊共用）＋
                     nav.js（用手操作的焦點圈、空中滑鼠的橫幅）＋lab.js（設定裡的「用手操作工具列」「實驗室」）＋
                     perf.js（設定裡的「效能」）＋packs.js（設定裡的「擴充組」）＋media.js（媒體球的「正在播放」與卡片）＋
                     v0.4.0 各包（window.GTParts）：kits、controls、wizard、myfiles、onboarding、log、help、calibrate、
                     icons.js（原生，沒有 build）
config/actions.example.toml   範例（第一次啟動時複製成你的設定）
config/kits/                  內建工具組（開著＝每次啟動從這裡讀，不複製進你的設定；docs/kits.md）
config/packs/                 擴充組的寫法範例（slides.toml「擴充組範例：簡報遙控」；要用簡報請開「簡報」工具組）
tests/               pytest（不需要鏡頭、不送真的按鍵、不開真的視窗）
tools/               start.ps1、autostart.ps1、screenshots.cjs、build-installer.bat（自己建 exe 與安裝程式）、perf_report.py（量哪裡花時間）、
                     acceptance_report.py（v0.4.0 的驗收表：A1～A18 每一條過了沒、量到的數字；docs/acceptance.md）
start.bat            雙擊啟動（先檢查環境；沒有 Python 3.11～3.15 會問要不要裝 3.12）；start-camera.bat 連鏡頭一起
packaging/           PyInstaller spec、瘦身規則、入口、圖示、授權清單；Inno Setup 安裝程式（gesture_toy.iss、build.ps1、smoke_test.ps1）（docs/build.md）
.github/workflows/   windows.yml：Windows 上跑測試、start.bat check、建 exe 並自我檢查、包安裝程式並實際裝／升級／解除安裝、發 prerelease
docs/                research.md、security.md、trial-week.md、roadmap.md、build.md（安裝程式與 CI）、gestures.md（手勢目錄）、
                     packs.md（擴充組的寫法與匯入）、kits.md（內建工具組）、media.md（媒體與聲音）、presence.md（手的狀態）、
                     acceptance.md（v0.4.0 的驗收：在哪裡量、怎麼跑）、plans/（v0.4.0 的計畫與契約）、screenshots/
```

## 開發

```powershell
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python -m pytest
```

慣例見 [CLAUDE.md](CLAUDE.md)；參考過的專案與文章見 [docs/research.md](docs/research.md)。

## 授權

[Apache-2.0](LICENSE)。相依套件：FastAPI（MIT）、Uvicorn（BSD-3-Clause）、tomlkit（MIT）、Windows 上的 pywebview（BSD-3-Clause）
與 pystray（LGPL-3.0）、選配的 MediaPipe（Apache-2.0）與 OpenCV（Apache-2.0）；從原始碼跑時用 pip 安裝，不重新散布它們。
安裝程式（GestureToy.exe）例外：它把 Python 與這些套件一起打包，每一個的授權全文在安裝資料夾的 `THIRD-PARTY-LICENSES.txt`
（[docs/build.md](docs/build.md)）。

## 參與貢獻

歡迎回報問題、提點子、送 PR。開始之前請看：

- [CONTRIBUTING.md](CONTRIBUTING.md)：開發環境、測試、規矩（範例一律虛構、UTF-8、argv、不准執行請求內容的端點…）、
  怎麼加一種動作或一個手勢、PR 要過什麼。
- [SECURITY.md](SECURITY.md)：發現安全問題**不要開公開 issue**，用 GitHub 的私下漏洞回報。
- [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)：Contributor Covenant 2.1。
- 開 issue 有兩種表單：回報問題（會問版本、Windows、顯示縮放、鏡頭）、功能建議或新手勢。

## English

[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

**GestureToy** is a small "life launcher" for Windows: a column of glowing orbs docked to the right edge of the screen.
Click an orb and its items fan out to the left: hotkeys, CLI tools, URLs (in a chosen browser profile, or private/incognito),
folders and programs. Everything is data in your own `actions.toml`, editable from a built-in settings screen.
Optionally, a webcam lets you trigger the same actions with hand gestures (70 built-in gestures including finger-combination
swipes, two hands with per-hand bindings, plus gestures you record yourself), pinch to move through the orbs, and a
practice area that shows what the camera sees and why a swipe missed. **This is a beta (v0.4.1; the first public release was v0.4.0)**: mouse, keyboard and
settings are well tested; the webcam features are tested on synthetic hands only so far. Mouse and keyboard work fully without a
camera. It is an experiment: success means it is still running a week later.

- **Screenshots**: see the top of this README and [docs/screenshots/](docs/screenshots/)
  (taken on Linux with `--dry-run` and a synthetic hand).

  <img src="docs/screenshots/sidebar-open.jpg" alt="GestureToy sidebar with an orb's items fanned out" width="260">

- **Install (Windows 10/11, x64)**: download the latest build from
  [Releases](https://github.com/ChouYangEn/pc-gesture-toy/releases) and run it; no Python and no admin rights needed.
  The build is not code-signed, so SmartScreen will say "unknown publisher" the first time
  (*More info → Run anyway*); each release lists a SHA-256 to verify the download. Press **Ctrl + Alt + Space** to show or
  hide the launcher; quit from the tray icon.
- **Run from source**: Python 3.11+ (3.12 recommended). On Windows, double-click `start.bat`: it checks the machine,
  creates `.venv` and installs what is missing. Or:
  `python -m venv .venv`, `pip install -r requirements.txt` (add `requirements-camera.txt` for gestures),
  `python -m gesture_toy`. On macOS/Linux it runs in dry-run mode (actions are only logged); `--fake-camera` shows the
  whole gesture pipeline on a synthetic hand.
- **Build the exe yourself**: see [docs/build.md](docs/build.md) (PyInstaller; the same steps CI runs on Windows).
- **Develop**: `pip install -r requirements-dev.txt` and `python -m pytest` (seconds, no camera, no real key presses).
  See [CONTRIBUTING.md](CONTRIBUTING.md#english).
- **Privacy**: camera frames **never leave your machine**: they stay in memory only, are never saved, encoded, uploaded
  or sent to the page (the UI only receives 21 landmark points per hand). The camera turns on at launch only when the camera packages and
  the hand model are already on the machine (it never downloads anything at startup), and its state is always visible. The local server listens on `127.0.0.1` only and requires a random per-launch token. The only outbound
  connection is the one-time, SHA-256-pinned hand model download (the packaged app ships the model and never goes
  online). There is no telemetry. Details: [docs/security.md](docs/security.md); report vulnerabilities privately per
  [SECURITY.md](SECURITY.md).
- **License**: [Apache-2.0](LICENSE). The packaged app bundles Python and third-party packages under their own licenses;
  their full texts ship with it as `THIRD-PARTY-LICENSES.txt`. The MediaPipe hand landmark model is published by Google
  under Apache-2.0.

Docs, comments and UI text are in Traditional Chinese; issues and pull requests in English are welcome.
