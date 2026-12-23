# GestureToy ✦ 生活啟動器

Windows 上的一個「生活啟動器」：貼在螢幕**右邊的一排發光的球**（側邊欄），叫出來的時候球會從下面彈上來；
點一顆球，它的選項就往左展開成一疊膠囊。每一顆球、每一個選項都是你在設定檔裡綁好的東西——
快捷鍵、CLI 工具、網址（影片連結、指定瀏覽器帳號、無痕視窗也可以）、資料夾、程式。

- **滑鼠鍵盤就能完整使用**，鏡頭是選配，關掉一樣好用。
- **鏡頭手勢**（選配）：張開手掌停 0.5 秒＝武裝，之後 2 秒內往上滑叫出啟動器、左右快揮切換虛擬桌面。
- **全部是資料**：動作、選單、手勢綁定都寫在 `config/actions.toml`，改完存檔幾秒內自動套用，不用改程式。
- **雙擊 `start.bat` 就能開始**：它會先檢查環境、缺什麼就說怎麼補。

這是一個實驗：「這東西用起來到底爽不爽？」成功的定義是——一週後它還開著。

| 收著 | 打開一顆球 | 再展開一層 | 鏡頭與手勢 |
|---|---|---|---|
| ![收著](docs/screenshots/sidebar.jpg) | ![打開「工具」](docs/screenshots/sidebar-open.jpg) | ![展開「開發」](docs/screenshots/sidebar-submenu.jpg) | ![已武裝](docs/screenshots/sidebar-camera.jpg) |

| 叫出來的那一下（球彈上來的途中） | 指令輸出 | 寬視窗：球還是在右邊 |
|---|---|---|
| ![升起來](docs/screenshots/sidebar-rise.jpg) | ![指令輸出](docs/screenshots/sidebar-output.jpg) | ![寬視窗](docs/screenshots/sidebar-wide.jpg) |

舊的方塊格版面還在（`[app] layout = "grid"`）：

![方塊格](docs/screenshots/grid.jpg)

> 截圖是在 Linux 上用 dry-run＋模擬鏡頭（合成的手）拍的：`node tools/screenshots.cjs`。

---

## Windows 快速開始

> 第一次試、以及一週的試用紀錄：照 [docs/trial-week.md](docs/trial-week.md) 的順序做。

1. 下載：`git clone https://github.com/ChouYangEn/pc-gesture-toy.git`，或在 GitHub 上 **Code → Download ZIP** 解壓縮。
2. **雙擊 `start.bat`**。要鏡頭手勢的話雙擊 **`start-camera.bat`**。

就這樣。它每次都會先檢查環境，一行一個結果，全部過了才啟動：

| 開頭 | 意思 |
|---|---|
| `[OK]` | 沒問題 |
| `[!!]` | 可以用，但你該知道（例如找不到 Edge／Chrome，就改用預設瀏覽器的一般分頁） |
| `[XX]` | 不修不能用：下面一行寫怎麼修，視窗會停住等你看完（不會一閃就不見） |
| `[--]` | 資訊 |

| 檢查 | 不過的時候 |
|---|---|
| Windows 版本 | Windows 10／11 以外只是提醒 |
| Python 3.11 以上（先找 `py -3`，再找 `python`） | 印出 `winget install Python.Python.3.12`，裝完**重開視窗**再雙擊一次。打 `python` 跳出 Microsoft Store 的那個只是捷徑，不算 |
| `.venv`（start.bat 旁邊的專用 Python 環境） | 第一次自動建；Python 升級後壞掉會自動重建 |
| 套件 | **只有第一次、`requirements*.txt` 改過、或套件不見了**才 `pip install`（記在 `.venv\gesture-toy-installed.json`），平常啟動不重裝 |
| 鏡頭模式：鏡頭套件、手部模型 | 第一次自動裝；模型第一次開鏡頭時下載 |
| 設定檔 | 跟 `--check` 一樣，列出哪一個動作、哪一個欄位錯了 |
| 瀏覽器 | 有沒有 Edge／Chrome；網址動作指定的瀏覽器、帳號在不在 |
| port | 沒人用 → 啟動。**GestureToy 已經在跑** → 不開第二個，直接把在跑的那個叫到前面。被別的程式佔用 → 告訴你改哪裡 |

- 全部裝在 `.venv` 裡：**不需要系統管理員權限、不動系統的 Python**。
- `start.bat check`：只檢查、不啟動。
- 結束：關掉那個黑色視窗，或在裡面按 `Ctrl + C`（cmd 會問「終止批次工作嗎」，按 `Y`）。

起來之後：

- **全域快捷鍵 `Ctrl + Alt + Space`**：隨時叫出／收起啟動器。
- 滑鼠：點球＝打開它的選項（一般動作的球＝直接執行）、點選項＝執行、點外面＝收回去。
- 鍵盤：`↑ ↓` 在球之間移動、`←`／`Enter` 打開選項並走進去、`↑ ↓` 選、`Enter` 執行（選單就往下展開）、
  `→`／`Esc` 退回一層、`1`–`9` 直接按、`Esc`（什麼都沒開時）收起、`C` 開關鏡頭。
- 第一次開鏡頭會下載 MediaPipe 的手部模型（約 7.8 MB，只有一次，驗過 SHA-256 後存在 `var\models\`）。

### 不想裝 Python：直接下載 GestureToy.exe

GitHub 上這個 repo 的 **Releases** → 最新的 **GestureToy vX.Y.Z (Windows x64)** → **Assets** → **GestureToy-windows-x64.zip**
（還沒發成 Release 的最新版：**Actions** → **windows** → 綠色勾勾的 run → **Artifacts**）。
解壓後雙擊 `GestureToy\GestureToy.exe`：

- 第一次會被 SmartScreen 擋（沒有程式碼簽章）：**其他資訊 → 仍要執行**。
- **整個資料夾一起留著**（`_internal\` 是它的 Python 與套件）；鏡頭套件與手部模型都已經在裡面，不用另外裝、不連網。
- 設定檔在 `%APPDATA%\GestureToy\actions.toml`（第一次執行時從範例建立；跟 start.bat 版用的是同一份）、
  log 在 `%LOCALAPPDATA%\GestureToy\logs\`——都不在 exe 旁邊，升級不會不見。
- 沒有黑色主控台；出錯會跳訊息框。結束：系統匣的 GestureToy 圖示 →「結束」。
  自我檢查：`start /wait GestureToy.exe --selftest %TEMP%\gt.txt`。

下載、第一次執行（SmartScreen、防毒誤判）、自己用 `tools\build-exe.bat` 建、CI 做了什麼：[docs/build.md](docs/build.md)。

### 用 PowerShell 或手動

```powershell
.\tools\start.ps1            # 等於 start.bat
.\tools\start.ps1 -Camera    # 等於 start-camera.bat
.\tools\start.ps1 -Check     # 等於 start.bat check
.\tools\autostart.ps1        # 開機登入時自動啟動（沒有主控台視窗；-Remove 取消）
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
python run.py                          # 等於 python -m gesture_toy
```

---

## 改設定：綁快捷鍵、CLI 工具、網址

```powershell
Copy-Item config\actions.example.toml config\actions.toml
notepad config\actions.toml
```

`config/actions.toml` 不進版控，是你自己的。存檔後**幾秒內自動重新載入**；寫錯的話網頁上方會列出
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
- 內建圖示：`desktop-prev desktop-next desktop grid stack music play play-pause next volume-up volume-down mute
  note folder terminal git globe gear scissors camera hand arrow-up arrow-down arrow-left arrow-right bolt star
  home search lock clock moon toolbox code`。

選單首頁的順序寫在 `[launcher] items = [...]`；不寫的話就是「不在子選單裡的動作」照檔案順序。

### 右邊那一排球

`[launcher] items` 的每一個就是右邊的一顆球，由上往下：

- `type = "menu"` 的球：點了往左展開一疊選項（`items`）。選項裡又是 `menu` 的，會在原地**再往下展開一層**；
  再更深的會整疊換頁（上面有「‹ 返回」）。
- 其他動作的球：點了直接執行（例如範例的「Windows 設定」、「截圖」）。
- 球太多會自動縮小，再多就可以捲動；**4～7 顆最好看**——把相關的東西收進 `menu`，像範例那樣分成桌面、媒體、工具、網路。
- 球與選項的顏色是那個動作的 `color`，圖示是 `icon`。
- 最上面那顆小球是**鏡頭／手勢的狀態**：顏色＝狀態（關閉、偵測中、停住…、已武裝、觸發！），開著的時候右上角有紅點、
  看得到手的時候裡面畫骨架。點開是鏡頭開關、每個手勢的「試試」、最近的動作。
- 最下面：「收起」，以及指令輸出的抽屜關掉後叫回來的按鈕。

視窗與版面：

```toml
[app]
window = "sidebar"     # sidebar＝貼在主螢幕右邊、整個高度（預設）| app＝一般小視窗 | fullscreen＝全螢幕
sidebar_width = 440    # 側邊欄的寬度，單位是「100% 縮放時的像素」；Windows 縮放 150% 時實際是 660 個像素
layout = "orbs"        # orbs＝右邊一排球（預設）| grid＝舊的方塊格（配 window = "app" 最好看）
```

- 側邊欄：開 Edge／Chrome 的 app 視窗時先用參數告訴它位置，視窗一出現再用 Win32 把它**精確貼齊**
  主螢幕工作區（扣掉工作列）的右邊；每次叫出來都會重新貼齊（換過解析度、被拖走都會回去）。
- 只會搬 GestureToy 自己開的那個視窗；找不到 Edge／Chrome、退回成預設瀏覽器的一般分頁時，**不會**去動你的瀏覽器。
- `layout` 改了存檔馬上生效；`window` 要重新啟動。

### 手勢綁定也是資料

```toml
[gestures.bindings]
swipe_up = "ui.show"          # 內建：ui.show／ui.hide／ui.toggle
swipe_left = "desktop-prev"
swipe_right = "desktop-next"
swipe_down = "media"          # 綁到一個 menu＝叫出啟動器並直接打開那一顆球（第二層的選單會打開它的球並展開它）
```

可用的手勢：`swipe_up`、`swipe_down`、`swipe_left`、`swipe_right`。狀態球點開後，每個手勢旁的「試試」
可以不開鏡頭就試綁定（grid 版面在左邊的卡片上）。

### 其他設定

```toml
[app]
port = 8765
browser = "auto"     # auto | edge | chrome | default（一般分頁）| none（不自動開視窗）
window = "sidebar"   # sidebar＝右邊側邊欄 | app＝獨立小視窗 | fullscreen＝全螢幕沉浸（F11 可切換）
sidebar_width = 440
layout = "orbs"      # orbs | grid
open_on_start = true
summon_hotkey = ["ctrl", "alt", "space"]   # [] 關掉

[camera]
enabled = false      # 啟動時要不要開鏡頭
device = 0           # 第幾支鏡頭
mirror = true
preview = true       # 狀態球裡畫手的骨架（只有 21 個點，沒有影像）

[gestures]
arm_hold = 0.5       # 停幾秒武裝
arm_window = 2.0     # 武裝後幾秒內有效
cooldown = 0.8
swipe_distance = 1.6 # 滑動至少幾個「手掌」遠（人離鏡頭遠近都一樣）
swipe_time = 0.45    # 而且要在幾秒內滑完
```

---

## 鏡頭：開、關、隱私

- **開關**：點右邊最上面的狀態球 → 「鏡頭」那一列、鍵盤 `C`、`start-camera.bat`（或 `--camera on|off`），
  或設定檔 `[camera] enabled`（grid 版面是右上角的 `CAM` 開關）。關掉＝釋放鏡頭裝置（鏡頭燈會熄）。
- **看得到它開著**：狀態球的顏色與下面的字（鏡頭關／偵測中／停住…／已武裝／觸發！）、右上角的紅點；
  時鐘下面那一列寫著現在的狀態；狀態球點開後有紅字「鏡頭開啟中 · 影像不存檔、不上傳」。
- **影像不落地、不上網**：畫面只在記憶體裡交給 MediaPipe 算出 21 個點就丟掉，不存檔、不送到網路，
  連網頁都拿不到影像——狀態球裡的骨架是用那 21 個點畫的。整個程式唯一會連網的是第一次下載模型。
  細節：[docs/security.md](docs/security.md)。

## 三個手勢

| 手勢 | 怎麼比 | 預設做什麼 |
|---|---|---|
| ✋ 武裝 | 對著鏡頭**張開手掌（五指打開）停住 0.5 秒**；狀態球的黃色圈會跑滿、變綠 | 之後 2 秒內的滑動才算數 |
| ↑ 上滑 | 武裝後，手**由下往上**快速滑一段（大約 1.5～2 個手掌的距離、半秒內） | 叫出選單（把視窗拉到最前面） |
| ← → 左右揮 | 武裝後，手**快速往左／往右**揮 | 切換到上一個／下一個虛擬桌面（Ctrl+Win+←／→） |

為什麼要先武裝：抓頭、拿杯子、揮手打招呼都很像手勢（HCI 裡叫 Midas touch 問題）。
「張開手掌停住」是日常很少做的動作，當成開關，誤觸會少很多。觸發後有 0.8 秒冷卻，揮完把手收回來不會被當成反方向。

---

## 已知限制（請先讀）

- **只在 Windows 上真的會動**。其他系統一律 dry-run（只記錄）。
- **鏡頭、真的送鍵、視窗聚焦，在開發環境（Linux 容器、沒有鏡頭）都沒辦法實測**；
  手勢偵測是用合成的關鍵點序列測的。第一次在 Windows 上用，`[gestures]` 的數字可能要調。
- **便宜的 webcam 揮太快會糊掉**，MediaPipe 會「看不到手」幾格。偵測器有容忍（掉幾格沒關係；
  手在高速中消失、已經走了六成距離也算），但光線暗的時候還是會漏。房間亮一點、鏡頭 30 fps 最好。
- **把視窗叫到前面**：Windows 只讓「剛收到使用者輸入」的程式搶前景。用手勢叫的時候會先送一下 Alt 解鎖，
  大多數情況可以；不行的話視窗會在工作列閃，按一下就好。
- **虛擬桌面**：啟動器視窗在哪個桌面，叫出時 Windows 可能會跳回那個桌面。想讓它在每個桌面都出現：
  `Win + Tab` → 在 GestureToy 視窗上按右鍵 →「在所有桌面上顯示這個視窗」（視窗開著就一直有效）。
- **送不到系統管理員權限的視窗**：前景是「以系統管理員身分執行」的程式時，Windows（UIPI）會擋掉模擬按鍵。
- 全域快捷鍵如果被別的程式佔用，網頁會跳出提示；改 `[app] summon_hotkey`。
- **側邊欄貼齊在開發環境沒辦法實測**：位置用 `SystemParametersInfo(SPI_GETWORKAREA)`（暫時切成 per-monitor DPI）
  算、用 `SetWindowPos` 搬，並扣掉 Windows 10／11 視窗四周看不見的邊框；這些呼叫順序用假的 user32 測過，
  但真的螢幕、真的縮放（125%、150%）、Edge／Chrome app 視窗能縮到多窄，要在 Windows 上看。
  瀏覽器不肯縮到 `sidebar_width` 那麼窄的話，會保持它的寬度、往左挪到右邊貼齊。只用**主螢幕**。
- 側邊欄是一般視窗，不會永遠在最上層：被蓋住了就用快捷鍵或上滑手勢叫回來。
- 只追蹤一隻手。

## 專案結構

```
gesture_toy/
  __main__.py        python -m gesture_toy：讀設定、起 server、開視窗
  doctor.py          環境檢查（start.bat 呼叫；只用標準庫）
  selftest.py        --selftest：檢查這一份程式本身（打包好的 exe 建完就跑它）
  config.py          設定檔讀取與驗證（一次列出所有錯誤）
  actions.py         動作分派：只認 id（HTTP、手勢、快捷鍵共用）
  runtime.py         把設定、平台、鏡頭、偵測器、事件綁在一起
  server.py          本機 server（Host／token／Origin 檢查、SSE）
  events.py          事件匯流排（執行緒 → 網頁）
  platform/          Windows（SendInput、os.startfile、視窗）與 dry-run
  gestures/          landmarks（手的幾何）、detector（狀態機）、camera（鏡頭）、model（模型快取）、synthetic（合成的手）
  web/               index.html、app.css＋orbs.css、app.js（核心）＋orbs.js（右邊一排球）＋grid.js（方塊格）、icons.js（原生，沒有 build）
config/actions.example.toml
tests/               pytest（不需要鏡頭、不送真的按鍵）
tools/               start.ps1、autostart.ps1、screenshots.cjs、build-exe.bat（自己建 GestureToy.exe）
start.bat            雙擊啟動（先檢查環境）；start-camera.bat 連鏡頭一起
packaging/           GestureToy.exe 的 PyInstaller spec、入口、圖示、授權清單（docs/build.md）
.github/workflows/   windows.yml：Windows 上跑測試、start.bat check、建 exe 並自我檢查
docs/                research.md（參考了誰）、security.md、build.md（exe 與 CI）、screenshots/
```

## 開發

```powershell
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python -m pytest
```

慣例見 [CLAUDE.md](CLAUDE.md)；參考過的專案與文章見 [docs/research.md](docs/research.md)。

## 授權

[Apache-2.0](LICENSE)。相依套件：FastAPI（MIT）、Uvicorn（BSD-3-Clause）、選配的 MediaPipe（Apache-2.0）
與 OpenCV（Apache-2.0）；從原始碼跑時不重新散布它們，用 pip 安裝。GestureToy.exe 例外：它把 Python 與這些套件
一起打包，每一個的授權全文在 exe 旁邊的 `_internal\THIRD-PARTY-LICENSES.txt`（[docs/build.md](docs/build.md)）。
