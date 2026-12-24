# CLAUDE.md — pc-gesture-toy（GestureToy）

先讀 [README.md](README.md)（是什麼、怎麼用），再讀 [docs/security.md](docs/security.md)（這個專案最不能壞的地方），
要改手勢先讀 [docs/research.md](docs/research.md)（為什麼長這樣、試過什麼）。

## 這是什麼

Windows 上的「生活啟動器」MVP：一個 Python 行程＝本機 web server（FastAPI＋原生 HTML/CSS/JS）
＋選配的鏡頭執行緒（OpenCV＋MediaPipe Hand Landmarker）。動作、選單、手勢綁定全部是設定檔（TOML）裡的資料。
目的是一個實驗：「好不好用？一週後還開著嗎？」——**保持小**，不要為了假想的需求加架構。

## 不能壞的規矩

- **本機 server 的安全**（`gesture_toy/server.py`，細節 docs/security.md）：
  只綁 `127.0.0.1`；每個請求檢查 Host（擋 DNS rebinding）；有 Origin 就必須是自己；
  每個 `/api/*` 都要這次啟動的隨機 token（header；只有 SSE 收 query）；POST 一律 `application/json`；不送 CORS header。
- **HTTP API 只能用設定檔裡的 id「執行」動作。永遠不准加一個執行請求內容（指令、網址、路徑）的端點。**
  唯一收這些的是設定畫面的寫入（`settings.py`），而它**只寫檔、不執行**，而且一律過讀檔同一個驗證器（`config.parse`）、
  帶版本（rev）、先備份、原子寫入；「存檔並試跑」＝存檔＋用 id 跑。驗證器的規則（argv 是 list、擋 shell 字串、網址 scheme、
  帳號名稱、圖示名稱、長度上限）只寫在 `config.py`，讀與寫共用。
  加端點要同時更新 `tests/test_server.py::test_there_is_no_arbitrary_command_endpoint` 的白名單，並在 security.md 寫一行。
  v0.4.0 各包的端點只在自己的 `/api/<前綴>/`（`hooks.EXTENSIONS` 給的前綴），白名單是那一包的 `ROUTES`（每一條寫為什麼安全）＋
  security.md 自己那一節（`tests/test_contract.py` 比對真的掛上去的）。
- **檔案路徑從請求來的只有兩種，都要白名單**：自己的圖示（`icons.NAME_RE`＋一定在 `icons/` 裡）、備份（`settings.BACKUP_RE`＋只在 `backups/`）。
  選檔視窗（`/api/settings/browse`）只回傳人選的路徑，不讀、不開。
- **指令一律 argv list、`shell=False`**，不准把指令 join 成字串給 shell，不准 `os.system`／`os.popen`
  （`tests/test_rules.py` 掃整個 repo）。
- **文字 I/O 一律明寫 UTF-8**：`read_text`／`write_text`／`open`／文字模式的 `subprocess` 都帶 `encoding=`；
  讀設定檔用 `utf-8-sig`（吃 BOM）。擁有者的 Windows 系統編碼是 cp950，靠預設一定出事。`test_rules.py` 守著。
- **擴充組只開程式、送按鍵**（`gesture_toy/packs.py`、`config/packs/`、匯入的在你的設定旁邊的 `packs/`，docs/packs.md）：
  GestureToy 不准有操作別人網頁內容的程式（注入腳本、遠端除錯、讀寫網頁播放器的元素）；整合別的程式＝開它＋送使用者設定的快速鍵。
  唯一「替人按」網頁裡東西的是媒體控制按 YouTube 自己的「略過」（UI Automation，只在 `platform/uia.py`；`test_gesturetoy_never_scripts_web_pages` 釘住）。
  「加入這組」只寫設定檔（`settings.Store.add_pack`：只加沒有的 id、使用者改過的不蓋、不綁手勢）；匯入只收檔案**內容**、過同一個驗證器、
  先預覽；讀按鍵檔只讀那一組 `[pack.env_map]` 裡的 key、只存按鍵；偵測只問視窗標題、只給畫面（`tests/test_packs.py`）。
  **repo 是公開的：內建的擴充組不准寫私人的產品**（名字、執行檔、視窗標題、設定的 key）；私人的那一組留在使用者自己手上、用匯入的。
- **路徑可能有中文**（台灣很多 Windows 使用者名稱是中文，安裝位置與 `%APPDATA%`／`%LOCALAPPDATA%` 都在它底下）：
  **檔案交給原生程式庫一律給 bytes、不給路徑**——MediaPipe 在 Windows 上用 ANSI 開檔，手部模型一律經過 `camera.base_options`
  （Python 讀、`model_asset_buffer`；`test_rules.py` 擋 `model_asset_path`）；捷徑的目標用 Unicode 的 API 讀（`IShellLinkW`、
  `Shell.Application`），不用 `WScript.Shell`（讀成 `??`）。盤點與 CI 怎麼證明：docs/build.md「路徑裡有中文」。
- **鏡頭隱私**：影像只在記憶體裡，不寫檔、不編碼、不上網、不送給網頁（網頁只拿 21 個點）。
  不准在套件裡出現 `imwrite`／`imencode`／`VideoWriter`／`imshow`。鏡頭啟動就開（擁有者決定的預設），但**只在套件與模型都已經在本機時**
  （`runtime.camera_ready`；啟動時不為它連網，`[camera] enabled = false` 照樣不開、`--camera on` 才會順便下載）；UI 一定看得到開關狀態
  （啟動時狀態那一疊是打開的、「鏡頭開啟中」）。
  唯一的對外連線是第一次下載模型（固定版本＋SHA-256）。
- **不准放個人資料**：範例一律虛構（`C:/work/sandbox-app`、`C:/Users/me/…`、公開網站、example.com）；
  不放擁有者的名字、信箱、真的路徑。`config/actions.toml`（擁有者真正的設定）不進版控。
- **.ps1、.bat 只能 ASCII**（Windows PowerShell 5.1 與 cmd.exe 都用 cp950 讀）；**.bat 一定 CRLF**（`.gitattributes` 守著，
  LF 結尾的 .bat 會被 cmd.exe 解析錯）、只用 `goto` 不用多行 `( )` 區塊（路徑裡有 `)` 就壞）。`tests/test_doctor.py` 掃這些。
- **安裝程式（`packaging/gesture_toy.iss`，Inno Setup，照 KaraStrum／MuSheefacT 的做法，docs/build.md）**：
  **AppId 永遠不准改**（升級、解除安裝靠它；`tests/test_packaging.py` 釘住）；「目前使用者」安裝、不要系統管理員；
  升級與解除安裝前一律跑 `GestureToy.exe --stop`（`instance.py`：具名事件，**不加 HTTP 端點、token 不落地**）；
  解除安裝只刪 GestureToy 自己寫的東西、只在叫 `GestureToy` 的資料夾、**使用者資料預設保留**（靜默一律保留，`/DELETEUSERDATA` 才刪），
  找資料夾的規則跟 `paths.py` 一樣（`GESTURE_TOY_HOME` → `APPDATA`／`LOCALAPPDATA` 環境變數 → 已知資料夾）——改 `paths.py` 的位置或
  新增寫進使用者資料夾的東西，要一起改 .iss 的刪除清單（測試會比對）。版本只在 `pyproject.toml`（＝`__init__.py`），
  安裝檔名 `GestureToy-Setup-<版本>.exe`＋`.sha256`。.iss 是 UTF-8（build.ps1 編譯前轉 BOM＋CRLF）；`build.ps1`、`smoke_test.ps1` 是 ASCII。
- **打包瘦身只在 `packaging/prune.py`**：每條規則寫理由；手部模型、網頁、範例設定、任何授權檔永遠不准拿掉（`NEVER`）。
  拿掉什麼要靠 exe 的 `--selftest` 證明還能用。
- **鏡頭是選配**：沒裝 OpenCV／MediaPipe 時其他功能一定要照常；`import cv2`／`mediapipe` 只能出現在真的開鏡頭的那條路上。
- **平台相關的東西只在 `gesture_toy/platform/`**：Windows 的 Win32（ctypes）在 `win32.py`，其他系統與測試用 `dryrun.py`，
  選檔視窗在 `dialogs.py`。游標、主螢幕、搬視窗、拿掉工作列按鈕也是平台層的方法（`cursor_pos`、`primary_screen`、
  `place_window`、`set_tool_window`）。實驗室的空中滑鼠動游標、按鍵只在 `platform/mouse.py`（Windows `SendInput`、其他 dry-run、
  macOS 是丟 `NotImplementedError` 的 stub）。`win32.py` 在 Linux 上也要 import 得起來（不要在模組層碰 `ctypes.WinDLL`）。
  之後要支援 macOS：加一個 `platform/macos.py`，不要把 Windows 的假設寫進別的地方。
- **使用者的資料只有一個地方決定**：`paths.py`（設定、備份、圖示、自己錄的手勢 `gestures_dir()`、匯入的擴充組 `user_packs_dir()` 在 `config_dir()`；模型、log 在 `state_dir()`）。
  測試一律有自己的 `GESTURE_TOY_HOME`（conftest 的 autouse fixture），**絕不**搬開發者 repo 裡的 `config/actions.toml`。
- **原生視窗（`shell/`）**：GUI 迴圈佔主執行緒，server 與鏡頭在背景執行緒（macOS 也要這樣）。展開／收起的規則只在
  `shell/edge.py`（純 Python），視窗擺在哪只用平台層的實體像素。沒有 pywebview／WebView2 一定要能退回瀏覽器視窗。

- **v0.4.0 的每一包從自己的檔接進來**（契約：[docs/plans/v040-contract.md](docs/plans/v040-contract.md)，`tests/test_contract.py` 釘住）：
  runtime／server 的掛載點只在 `hooks.py`（`hooks.EXTENSIONS` 一包一個模組、`Extension` 的方法、`SETTINGS_OPS`），
  網頁的只在 `app.js` 的 `window.GTParts`（`settings.js` 的 `homeTop`／`menuTop`／`editExtra`、`orbs.js` 的 `stackHead`／`stackFoot`、
  `#parts-layer`）；事件名只用 `events.EVENTS`；`ActionResult.skipped`＝沒送出（不是錯誤：網頁是黃色的「沒送出：原因」；`confirm`＞0＝要再按一次，寫在那一列上）。共用的 `runtime.py`、`server.py`、`app.js`、
  `settings.js`、`index.html` 各包不直接改；誰擁有哪個檔看契約第 8 節。

## 慣例

- 文件、註解、UI 文字用**繁體中文**（英文補在自然的地方）；識別字用英文。
- **commit 訊息用英文**，標題寫「為什麼」不是「改了什麼」，內文補充細節。有 AI 參與的 commit 照實加署名。
- 技術棧：Python 3.11+、FastAPI、Uvicorn、原生 JS／CSS。**沒有 SPA 框架、沒有 build step**、不從網路載字型或腳本（CSP 也不准）。
- 網頁裡設定檔來的字一律 `textContent`，`innerHTML` 只放 `icons.js` 自己寫死的 SVG（`tests/test_web.py` 掃）。
- 網頁：`settings.js`（設定畫面）與 `practice.js`（練習場、手勢盒）是兩個獨立的疊層，由 `app.js` 的 core 叫起來
  （`lab.js` 用 `window.GTSettingsExtra` 往設定畫面加「用手操作工具列」「實驗室」兩頁，`perf.js` 再把它包起來加「效能」一頁；
  `nav.js` 畫用手操作的焦點、空中滑鼠的橫幅）；
  開著時要告訴 server（只經過 `app.js` 的 `core.syncPanel()`：一個接一個送、重新連上時更正）：外殼不自動收起、
  練習場與設定開著（而且看得到：`runtime.panel_shown()`）時手勢只顯示、不執行（設定自己的「試試」照舊）。
- 網頁分兩層：`app.js` 是核心（token、API、事件、鏡頭狀態、紀錄、toast、對話框、抽屜、顯示／收起），畫面是 layout 的事——
  `orbs.js`（右邊一排球，預設）與 `grid.js`（方塊格），由 `[app] layout` 選；兩者的約定寫在 `orbs.js` 開頭。
  動畫一律 CSS transform＋自己算的彈簧（CSS `linear()`），沒有函式庫；`prefers-reduced-motion` 時不播。
  **效能優先是預設**（`[app] effects = "light"`；`tests/test_web_lean.py` 守著，數字用 `node tools/page_perf.cjs` 量）：
  不准 `backdrop-filter`、`filter: blur`、`will-change`；一直重複的動畫只准在 `body[data-effects="full"]` 底下，或是「事情正在發生、做完就停」
  的（登記在測試的 `TRANSIENT`）；畫面的節拍只在 `app.js` 的 `frame()`（最多 20 fps、沒事時睡覺；改了狀態卻不是從事件、按鍵、`api()` 來的要叫
  `core.wake()`）；每一格都會經過的 DOM 寫入先比較再寫；一秒更新很多次的東西不掛 layout 屬性的 transition；骨架沒換（`S.rev`）不重畫。
- 一個概念一個地方：
  **會觸發動作的手勢只從手勢庫來**（`gestures/library/`：70 個內建（含手指組合 `fingers.*`，`finger_swipes.py`）＋自訂，目錄 `catalog()` 是單一真理，純 Python）；
  鏡頭的手怎麼接進去、引擎的參數、評估哪些（有綁的；練習場全部）只在 `gestures/link.py`；
  `gestures/detector.py`（一隻手的武裝動畫、沒滑成的原因）與 `gestures/hands.py`（兩隻手、捏、指標）只給畫面用，**不執行動作**
  （一個動作只會觸發一次：`tests/test_gesture_link.py`）；武裝後「算不算滑動」只在 `gestures/strokes.py`
  （`SwipeJudge`：手勢庫與偵測器共用，練習場說的原因跟真的觸發一致）；
  能綁的名字、舊名字（`swipe_up` → `motion.swipe_up`、`both_palms` → `two.both_open`）只在 `gestures/registry.py`
  （設定畫面、驗證器、模擬都讀它）；手勢庫不是執行緒安全的：鏡頭執行緒與 server 執行緒共用 `runtime._det_lock`；
  **哪一隻手**（同一隻手一直是同一個名字）只在 `hands.Identity`：看位置接續，MediaPipe 的左右手是每一格各自猜的、手一動就常說反，
  只在手慢、連續說反 0.5 秒才改名（`tests/test_hands.py`、`realistic.flip_labels`；mirror 時對調是用官方照片實測過的，別再翻）；
  查綁定只在 `Config.resolve_binding(手勢, 手)`（先 `left.`／`right.`，再不分手）；動作怎麼執行只在 `actions.py`＋`platform/`；
  設定的驗證只在 `config.py`（錯誤一次列完、帶位置與「是不是打錯字」）；
  **用手操作工具列**（捏住上下選、快速捏一下進入、左右換頁；放開本身什麼都不做）只在 `gestures/navigator.py`：它**不執行動作**，只送 `nav` 事件，
  網頁照鍵盤那一套走（`orbs.js` 的 `nav()`＝↑ ↓ ← → Enter），正在導覽的那隻手的手勢由 runtime 拿掉；
  球那一排的最後一站是內建的「收起」（`orbs.js` 的 `hideOrb`，不在設定檔裡、不佔 1～9）；焦點移到哪裡就捲到哪裡只在 `orbs.js` 的 `reveal()`；
  一次捏結束（`end`）算不算操作過工具列（要不要把那隻手的武裝作廢）只在 `runtime.NAV_END_TAKES`；
  **哪一次捏算導覽**（停著捏住才算，滑動途中手指靠在一起的不算）只在 `gestures/navgate.py`（runtime 在 tracker 與 navigator 之間過它）；
  **手在不在、能不能接手**（接手中／暫停／關、對位、握拳、拖曳寬限、手在忙、遠的手、擁有權、讓位）只在 `gestures/presence.py`（P1：用手選、空中滑鼠經過 `filter_samples`、手勢經過 `skip_reason` 問它，數字寫死；docs/presence.md）；
  手勢觸發了卻沒執行的原因只在 `runtime.SKIP_WHY`（記一行 INFO、紀錄看得到）；
  **手在選球還是當游標**（S-A：啟動器展開＝選、收起＝游標，手控電腦開著時；剛收起 0.4 秒的保護期；執行完 1 秒內不再叫出）只在
  `handoff.py`（runtime 每一格算一次 `handoff.role`，用手選、空中滑鼠、presence 的指示都只讀它；docs/presence.md「選球 ↔ 游標」）；
  **空中滑鼠**（實驗室、預設關）只在 `lab/air_mouse.py`＋`platform/mouse.py`，停下來的方法與不亂點的數字寫死、不給調（docs/security.md）；
  **媒體控制**只在 `media/`（控制哪一個、Windows 的媒體控制 → 退回快捷鍵 → 媒體鍵）＋`platform/media_smtc.py`（WinRT，PyWinRT 4.x）
  ＋`platform/appwindows.py`（找別的程式的視窗、切焦點、送鍵）；按什麼鍵寫死在 `media/apps.py`；縮圖只在記憶體；
  **不擋廣告、不提早跳過**：唯一跟廣告有關的是 YouTube 自己出現「略過」之後，用 UI Automation 按那一顆（`media/skip.py`＋
  `platform/uia.py`，名字整個相等、按前再確認；自動按預設關）（docs/media.md）；
  啟動器視窗的標題只有一個（`runtime.WINDOW_TITLE`＝`web/index.html` 的 `<title>`），找視窗靠它；
  東西放在哪裡（唯讀資源、你的設定、本機狀態；原始碼與打包好的 exe 不一樣）只在 `paths.py`——
  **exe 不准把任何東西寫在自己旁邊**：設定在 `%APPDATA%\GestureToy`、狀態在 `%LOCALAPPDATA%\GestureToy`（→ docs/build.md）。
- 手勢的數字（門檻、時間）是 `DetectorConfig` 的預設值，使用者可以在 `[gestures]` 覆寫（武裝、四個滑動、`both_hold`）；
  觸發後冷卻中停住的時間先算著（`_prehold`：偵測器與手勢庫同一條，連續兩下 0.8 秒、不是 1.3 秒；被工具列打斷的不算）；
  滑動那幾個數字的起點是 `[gestures] sensitivity`（easy｜normal｜strict，`detector.PRESETS`；預設 easy）。
  逐個手勢的在 `[gestures.params]`（手勢庫的 `validate_overrides` 檢查）。改預設值要跑 `test_detector.py`、`test_library_*.py`
  與 `test_swipe_realism.py`（比較像真人的滑動的成功率下限、日常動作的誤觸上限；數字用 `python -m gesture_toy.gestures.swipelab` 量）。
- 錄自訂手勢的端點（`/api/gestures/record/*`、`/api/gestures/custom/{id}/*`）只動 `gestures/` 裡的數字檔：id 過 `custom.ID_RE`、
  沒開鏡頭不能錄、錄的時候什麼都不觸發（docs/security.md「自訂手勢」）。

## 結構

```
gesture_toy/
  __main__.py   CLI 入口（python -m gesture_toy）；選外殼（原生視窗或瀏覽器）
  doctor.py     環境檢查（start.bat 呼叫；只用標準庫）；Python 範圍 PY_MIN／CAMERA_PY_MAX（start.bat 用同一組數字）
  paths.py      你的設定、備份、圖示、本機狀態放在哪；第一次複製範例、搬舊的 config/actions.toml
  selftest.py   --selftest：這一份程式本身（打包好的 exe 建完一定跑）
  instance.py   一份在跑的 GestureToy：「請結束」訊號、run 檔、--stop（安裝程式升級與解除安裝前用）
  config.py     設定檔讀取與驗證（讀寫共用）；resolve_binding
  settings.py   設定畫面的寫入（tomlkit、保留註解、版本、備份、匯入匯出）
  packs.py      擴充組（內建 config/packs、匯入的 packs/<id>.toml）：讀、存、按鍵檔（只讀對照表的 key）、偵測（只給畫面）、清單
  icons.py      自己上傳的圖示（看檔頭、雜湊命名、SVG 白名單）
  camera_install.py  一鍵安裝鏡頭套件（固定 argv）
  actions.py    動作分派（只認 id）
  runtime.py    設定＋平台＋鏡頭＋偵測器＋事件＋外殼
  server.py     本機 server（守門員 middleware、請求大小上限、API、SSE）
  events.py     執行緒 → asyncio → SSE；EVENTS＝事件名的唯一一張表
  hooks.py      v0.4.0 的掛載點：Extension（每一包接進 runtime／server 的方法）、EXTENSIONS（哪幾包、模組、路由前綴）、SETTINGS_OPS；
                before_action 回 AskAgain＝沒送出、要再按一次（結果帶 confirm 秒數，網頁寫在那一列上）
  （v0.4.0 各包的模組；還沒併回的那幾包是 P0 的空殼）system.py（P3：鎖定、全螢幕、系統管理員；叫出之前的前景視窗＝`SystemExt.target()`）、kits.py（P5：內建工具組、after_run）、
                kitsend.py（P6：工具組的鍵送給誰——從啟動器按先讓開、還焦點；滑鼠側鍵 mouse.*；只有一個桌面時說一聲；S-A：留著的鍵還焦點）、
                handoff.py（S-A：手在選球還是當游標——啟動器展開＝選、收起＝游標；剛收起的保護期、不連發）、
                controls.py（P10：操作與按鍵；[hotkeys]＝全域快捷鍵的唯一一張表，舊的 summon／空中滑鼠兩鍵是它的兩格；衝突、小抄）、myfiles.py（P9：我的東西）、history.py（P11：[privacy]、[lock]、紀錄、「不是我要的」、第一次的導覽 onboarding.json）、
                wizard.py（P8：新增工具的精靈：範本、一樣的動作、/api/wizard/；推薦哪幾個手勢是 registry.recommend，衝突只問 controls）
  perf.py       效能的數字（每一段幾 ms、fps、武裝的漏斗、最近幾次觸發）與純文字報告；--perf 的量法（只用標準庫）
  indicator.py  一個指示、一套顏色（關／接手中／暫停…）的 Python 那一半：游標旁的光圈用；跟 web/app.css 的 --ind-* 一模一樣（test_sidebar.py）
  shell/        edge（滑鼠碰邊的狀態機）、webview（pywebview＋系統匣）、art（系統匣圖示）
  platform/     base（介面＋子行程）、keys（按鍵表）、win32、dryrun、browsers、dialogs（選檔視窗）、mouse（空中滑鼠）、
                media_smtc（Windows 的媒體控制，WinRT）、appwindows（別的程式的視窗：媒體控制的退回快捷鍵）、
                uia（UI Automation：按 YouTube 自己的「略過」）、overlay（游標旁的光圈，P3）、audio（Core Audio：音量、喇叭與麥克風靜音，P7）
  gestures/     library/（手勢庫：唯一會觸發的）、link（鏡頭的手接到手勢庫）、registry（能綁的名字、舊名字）、
                landmarks、detector（武裝動畫）、strokes（滑動的裁判）、hands（兩隻手、捏、指標）、
                navigator（用手操作工具列：只送 nav 事件）、navgate（哪一次捏是故意的）、presence（手的狀態，P1）、camera（選配）、
                capture（鏡頭執行緒只讀、推論執行緒只拿最新的一格、沒手時省一點；純 Python）、model、
                synthetic、swipelab（量滑動成功率與誤觸；library/realistic 是比較像真人的滑動）
  lab/          實驗室（測試中、預設關）：air_mouse（空中滑鼠；動游標的是 platform/mouse.py）、more（S-B：「更多」環、黏鍵、
                中鍵拖、兩手縮放；純 Python 的小狀態機）、calibrate（校正與教學，P12）
  media/        媒體控制：controller（控制哪一個、怎麼退、媒體球的「正在播放」）、apps（認得的播放器、寫死的快捷鍵）、
                skip（按 YouTube 自己的「略過」：手動、預設關的自動按）、sound（sound.*：音量、喇叭與麥克風靜音；讀、設在 platform/audio.py）、
                runner（WinRT 的 asyncio loop＋逾時）、fake（測試與 dry-run 的示範播放器）、common（[media]、介面）
  web/          index.html、app.css＋orbs.css＋settings.css＋practice.css＋nav.css、app.js（核心）＋orbs.js／grid.js（版面）＋
                settings.js＋practice.js＋fingers.js（手指組合的選擇器，兩邊共用）＋nav.js＋lab.js＋perf.js（設定的「效能」頁）＋
                packs.js（設定的「擴充組」）＋media.js（＋media.css：媒體球的「正在播放」、「正在播放」卡片與音量／麥克風兩列、
                設定的「媒體與聲音」）、icons.js、favicon.svg；
                v0.4.0 各包（window.GTParts，P0 先放空殼）：kits、controls、wizard、myfiles、onboarding、log、help、calibrate（.js／.css）
config/actions.example.toml   種子（第一次啟動時複製成你的設定；你的設定不在 repo 裡）
config/packs/                 擴充組（選配；設定 →「擴充組」→「加入這組」才合進你的設定；spec 帶進 exe）。內建的只有寫法範例
                              slides.toml（「擴充組範例：簡報遙控」，id 不改；要用簡報＝「簡報」工具組）
config/kits/                  內建工具組（開著＝每次啟動從這裡讀，不複製進你的設定；docs/kits.md）
tests/                        pytest
start.bat、start-camera.bat     雙擊啟動：先檢查環境（ASCII、CRLF；GESTURE_TOY_NONINTERACTIVE=1 不問不停）
tools/                        start.ps1、autostart.ps1（ASCII）、screenshots.cjs（Playwright；v0.4.0 的種子）、build-installer.bat（自己建 exe 與安裝程式）、
                              perf_report.py（量哪裡花時間：Python 管線、手勢要幾秒、鏡頭排隊的模型、選配的 MediaPipe 推論）、
                              page_perf.cjs（量網頁畫面花多少：收著不動、手在動、練習場各幾 % CPU、幾 fps；docs/research.md「畫面的效能」）、
                              acceptance_report.py（v0.4.0 的驗收表：A1～A18 每一條過了沒、量到的數字；docs/acceptance.md）、
                              area_perf_compare.py（偵測範圍與效能：同一份輸入跑過每一個 commit 的整條管線，比較、熱圖、擋住的原因）
packaging/                    GestureToy.exe：PyInstaller spec、瘦身 prune.py、入口 launcher.py、圖示、授權清單（notices.py＋
                              third_party/：套件 metadata 以外的授權原文、手部模型的來源與授權）、CI 報告工具；
                              安裝程式：gesture_toy.iss（Inno Setup）、build.ps1（編它）、smoke_test.ps1（裝／升級／解除安裝一輪）（docs/build.md）
.github/workflows/windows.yml Windows CI：pytest、start.bat check、建 exe、--selftest、安裝程式、冒煙測試、發 prerelease（Setup＋.sha256）
docs/                         research.md、security.md、trial-week.md、roadmap.md、build.md、gestures.md、media.md、presence.md（手的狀態）、
                              packs.md（擴充組）、kits.md（內建工具組）、acceptance.md（v0.4.0 的驗收：A1～A18、M1～M13 在哪裡量、怎麼跑）、
                              plans/（v0.4.0 的計畫與契約）、screenshots/
var/                          從原始碼跑時的本機狀態（模型、瀏覽器設定檔、log）；不進版控；GESTURE_TOY_HOME 可改
```

## 指令

```powershell
python -m gesture_toy                  # 起來（Windows 以外自動 dry-run）
python -m gesture_toy --doctor         # 檢查環境（start.bat 先跑它；--fix＝需要時在 .venv 裡 pip install）
python -m gesture_toy --check          # 只檢查設定檔
python -m gesture_toy --fake-camera    # 合成的手，整條手勢管線跑給你看（隱含 --dry-run）
python -m gesture_toy --selftest out.txt  # 檢查這一份程式（exe：GestureToy.exe --selftest out.txt）
python -m gesture_toy --perf 20        # 開鏡頭 20 秒、印效能報告（dry-run；跟設定「效能」頁的「複製效能報告」同一份）
python tools/perf_report.py            # 開發用：量哪裡花時間（--infer 加上 MediaPipe；數字在 docs/research.md「效能」）
python tools/area_perf_compare.py --repo <舊的 checkout> --repo .   # 偵測範圍與效能跟舊版比（--infer 加上真的 MediaPipe；--quick 小份）
python -m gesture_toy --stop           # 請同一個資料夾在跑的那一份結束（安裝程式用；docs/security.md）
tools\build-installer.bat              # 在 Windows 上建 dist\GestureToy-Setup-<版本>.exe（docs/build.md）
powershell -NoProfile -ExecutionPolicy Bypass -File packaging\smoke_test.ps1   # 試裝、跑、升級、解除安裝（不碰真的設定）
python -m pytest                       # 全部測試（不需要鏡頭、不送真的按鍵、幾秒內跑完）
GESTURE_TOY_E2E=1 python -m pytest tests/test_e2e.py   # 端到端：Chromium 點真的網頁（dry-run），主控台零錯誤（要 Node＋Playwright）
node tools/screenshots.cjs             # 重拍 docs/screenshots/（需要 Node＋playwright）
```

## 開源（公開 repo）

這個 repo 是公開的，**歷史也是**：寫進 commit 的東西刪掉了還是看得到。

- 給外人看的文件：[CONTRIBUTING.md](CONTRIBUTING.md)（開發、規矩、怎麼加動作與手勢、PR）、[SECURITY.md](SECURITY.md)
  （私下回報漏洞，不放信箱）、[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)、`.github/ISSUE_TEMPLATE/`（回報問題、功能建議或新手勢）、
  `.github/PULL_REQUEST_TEMPLATE.md`。規矩改了，CONTRIBUTING 的表一起改。
- 個資守門員（`tests/test_rules.py`）：`test_no_personal_data_in_repo` 掃 **git 會公開的每一個文字檔**（追蹤的＋沒被 .gitignore
  擋的），抓真的使用者資料夾（Windows／macOS／Linux）、example 網域以外的信箱、各家 token 與私鑰、Claude session 連結、
  Windows 預設電腦名稱、內網 IP、高亂度的長字串；`test_personal_data_rules_catch_real_looking_data` 釘住正反例；
  `test_images_carry_no_metadata` 擋截圖裡的 EXIF／XMP；`test_gitignore_keeps_local_state_out` 確認設定、狀態、venv、
  建置產物、模型、log、`.env` 不會被 `git add`。誤判了就改虛構的範例或補正反例，**不要放寬成什麼都過**。
- 不寫進 repo 的：擁有者或任何人的名字（GitHub 帳號只出現在網址與發行者欄位）、信箱、真的路徑、帳號、私人專案的名字與內容。

## 測試

- 手勢庫接上 GestureToy：`tests/test_gesture_link.py`（一個動作只觸發一次、舊名字、只評估有綁的、參數、目錄端點、錄自訂手勢）；
  手勢庫本身：`tests/test_library_*.py`（`library/synth.py` 的 3D 合成手；`synthetic.library_frames` 換成鏡頭送出來的樣子）。
- 效能：`tests/test_perf_budget.py`（Python 管線的預算、門檻照秒數算：15／30 fps＋時間戳抖動、只處理最新的一格（假的鏡頭、
  假的 cv2／mediapipe）、沒手時省一點、給網頁的快照節流、報告沒有個人資料、`--perf`、叫出來時先擺視窗再搶焦點）。
  **鏡頭的時間戳是拍到的時間**、平滑照時間算（`strokes.ema_weight`）、新的門檻一律用秒不用格數（鏡頭在暗的地方會掉到 15 fps）。
- **偵測範圍與效能不准退步**（2026-12-23 擁有者：「螢幕偵測的範圍越改越小，然後效能越改越差」）：`tests/test_area_perf.py` 釘住
  預設設定、沒有校正時往上滑／快速捏一下／空中滑鼠在畫面上做得出來的格子數（每一個都 ≥ v0.3.0）、比較像真人的往上滑走整個 runtime
  第一次就成功的次數、每一格 Python 的預算（用同一台機器的一段固定 Python 換算）、MediaPipe 拿到的畫面最寬 `camera.INFER_WIDTH`
  （整個視野縮小、不裁切）、空中滑鼠關著時每一格不問平台、網頁沒連上時不叫醒 server 的 loop、閒置時畫面一動就馬上處理。
  **加任何「手在不在、能不能接手」的規則、任何掛在每一格上的東西之前**先跑 `python tools/area_perf_compare.py --repo <改之前> --repo .`
  看「擋住的原因」那張表；數字真的要變（新的安全規則必須擋掉某一塊）先跟擁有者說，再改測試的數字、在 docs/research.md 寫為什麼。
- 偵測器：`tests/test_detector.py` 用 `gestures/synthetic.py` 產生的關鍵點序列（武裝、逾時、四個方向、慢慢飄、抖動、
  掉格、模糊消失、跳動、冷卻）；`tests/test_hands.py` 用 `frames2` 測兩隻手、捏的 hysteresis、指標、雙手張開、左右手、
  沒滑成的原因。新的手勢規則一定先寫一個「該觸發」和一個「不該觸發」的序列。
- 滑動好不好滑：`tests/test_swipe_realism.py`（`library/realistic.py` 的真人滑動＋鏡頭模型，`swipelab` 走鏡頭的路）；
  鏡頭偵測範圍與左右手：`tests/test_camera_coverage.py`（兩隻手、整個畫面、mirror 開關的左右手綁定）。
  鏡頭的生命週期：`tests/test_camera_lifecycle.py`（假的 OpenCV：一次只有一個執行緒拿著鏡頭、OpenCV 丟例外撐得住、
  後端退路 DirectShow → Media Foundation、舊的 640×480 當成自動）。**鏡頭先求快**（2026-12-23 擁有者：「只有八 FPS」）：
  自動從 640×360 試起、夠快的優先（8 fps 的寬畫面輸給 30 fps 的 4:3）、MJPG 最後設（OpenCV 的 DirectShow 改大小、fps 都會用
  沒壓縮的格式重接）——假鏡頭照真的 DirectShow 重接（`FakeCap._renegotiate`），**別把它改回「設了就一直在」**，那正是 8 fps 沒被抓到的原因。
- 網頁端到端：`tests/e2e/e2e.cjs`（`tests/test_e2e.py` 叫它；`GESTURE_TOY_E2E=1` 才跑、沒有 Chromium 自動 skip）：真的起 dry-run 的
  GestureToy（鏡頭關、`--fake-camera` 各一份），點遍球、設定的每一種動作與流程、手勢分頁、練習場、手勢盒、小地圖、錄自訂手勢、
  用手操作工具列（nav 事件從頁面的 EventSource 注入）、實驗室；**主控台錯誤一律算失敗**（故意要 409／422 的那一步用 `allow()`）。
  改網頁就跑它；畫面疊層的順序另外有 `test_web.py` 的靜態檢查。
- 外殼：`tests/test_shell.py` 用假的時鐘、假的游標測滑鼠碰邊的狀態機，用 dry-run 平台測展開／收起的順序。
- 用手操作工具列：`tests/test_navigator.py`（合成的捏的軌跡：段落、加速、快速捏一下＝進入、放開不進入、換頁、哪隻手、食指模式）；
  「快速捏一下」的規則只在 `navigator.is_snap`（工具列與手勢盒共用；手勢盒的放開由 `hands.py` 量、runtime 在 `pinch` 事件帶 `snap`）；
  空中滑鼠：`tests/test_air_mouse.py`（DryRunMouse、SendInput 的結構與座標）；接上 runtime、端點、預設的啟動狀態：`tests/test_nav_runtime.py`。
- 設定：`tests/test_settings.py`（保留註解、同一個驗證器、版本衝突、備份、匯入匯出、圖示路徑、端點都要 token）。
- 平台：測試一律 `DryRunPlatform`；`win32.py` 只驗結構大小與按鍵序列。真的 SendInput、視窗聚焦、鏡頭只能在 Windows 上手動驗。
- server：`TestClient(app, base_url="http://127.0.0.1:8765")`（Host 檢查會擋掉預設的 `testserver`）。
- 安裝程式與 `--stop`：`tests/test_instance.py`（dry-run 的「請結束」訊號在同一個行程裡對話；win32.py 用假的 kernel32）；
  `tests/test_packaging.py` 用讀的驗 `.iss`、`build.ps1`、`smoke_test.ps1`、workflow 彼此一致（AppId、版本、檔名、刪除清單、
  [Code] 只呼叫認得的函式）。Inno Setup 只能在 Windows 上跑：真的編、真的裝是 CI 的「Build the installer」與冒煙測試。
