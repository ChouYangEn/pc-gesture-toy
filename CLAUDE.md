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
- **HTTP API 只能用設定檔裡的 id 觸發動作。永遠不准加一個收指令、網址、路徑的端點**，也不准從請求內容讀這些。
  加端點要同時更新 `tests/test_server.py::test_there_is_no_arbitrary_command_endpoint` 的白名單，並在 security.md 寫一行。
- **指令一律 argv list、`shell=False`**，不准把指令 join 成字串給 shell，不准 `os.system`／`os.popen`
  （`tests/test_rules.py` 掃整個 repo）。
- **文字 I/O 一律明寫 UTF-8**：`read_text`／`write_text`／`open`／文字模式的 `subprocess` 都帶 `encoding=`；
  讀設定檔用 `utf-8-sig`（吃 BOM）。擁有者的 Windows 系統編碼是 cp950，靠預設一定出事。`test_rules.py` 守著。
- **鏡頭隱私**：影像只在記憶體裡，不寫檔、不編碼、不上網、不送給網頁（網頁只拿 21 個點）。
  不准在套件裡出現 `imwrite`／`imencode`／`VideoWriter`／`imshow`。鏡頭預設關、UI 一定看得到開關狀態。
  唯一的對外連線是第一次下載模型（固定版本＋SHA-256）。
- **不准放個人資料**：範例一律虛構（`C:/work/sandbox-app`、`C:/Users/me/…`、公開網站、example.com）；
  不放擁有者的名字、信箱、真的路徑。`config/actions.toml`（擁有者真正的設定）不進版控。
- **.ps1、.bat 只能 ASCII**（Windows PowerShell 5.1 與 cmd.exe 都用 cp950 讀）；**.bat 一定 CRLF**（`.gitattributes` 守著，
  LF 結尾的 .bat 會被 cmd.exe 解析錯）、只用 `goto` 不用多行 `( )` 區塊（路徑裡有 `)` 就壞）。`tests/test_doctor.py` 掃這些。
- **鏡頭是選配**：沒裝 OpenCV／MediaPipe 時其他功能一定要照常；`import cv2`／`mediapipe` 只能出現在真的開鏡頭的那條路上。
- **平台相關的東西只在 `gesture_toy/platform/`**：Windows 的 Win32（ctypes）在 `win32.py`，其他系統與測試用 `dryrun.py`。
  `win32.py` 在 Linux 上也要 import 得起來（不要在模組層碰 `ctypes.WinDLL`）。

## 慣例

- 文件、註解、UI 文字用**繁體中文**（英文補在自然的地方）；識別字用英文。
- **commit 訊息用英文**，標題寫「為什麼」不是「改了什麼」，內文補充細節。有 AI 參與的 commit 照實加署名。
- 技術棧：Python 3.11+、FastAPI、Uvicorn、原生 JS／CSS。**沒有 SPA 框架、沒有 build step**、不從網路載字型或腳本（CSP 也不准）。
- 網頁裡設定檔來的字一律 `textContent`，`innerHTML` 只放 `icons.js` 自己寫死的 SVG（`tests/test_web.py` 掃）。
- 網頁分兩層：`app.js` 是核心（token、API、事件、鏡頭狀態、紀錄、toast、抽屜、顯示／收起），畫面是 layout 的事——
  `orbs.js`（右邊一排球，預設）與 `grid.js`（方塊格），由 `[app] layout` 選；兩者的約定寫在 `orbs.js` 開頭。
  動畫一律 CSS transform＋自己算的彈簧（CSS `linear()`），沒有函式庫；`prefers-reduced-motion` 時不播。
- 一個概念一個地方：
  手勢的判斷只在 `gestures/detector.py`（純 Python，不碰鏡頭）；動作怎麼執行只在 `actions.py`＋`platform/`；
  設定的驗證只在 `config.py`（錯誤一次列完、帶位置與「是不是打錯字」）；
  啟動器視窗的標題只有一個（`runtime.WINDOW_TITLE`＝`web/index.html` 的 `<title>`），找視窗靠它；
  東西放在哪裡（唯讀資源、你的設定、本機狀態；原始碼與打包好的 exe 不一樣）只在 `paths.py`——
  **exe 不准把任何東西寫在自己旁邊**：設定在 `%APPDATA%\GestureToy`、狀態在 `%LOCALAPPDATA%\GestureToy`（→ docs/build.md）。
- 手勢的數字（門檻、時間）是 `DetectorConfig` 的預設值，使用者可以在 `[gestures]` 覆寫；改預設值要跑 `test_detector.py`。

## 結構

```
gesture_toy/
  __main__.py   CLI 入口（python -m gesture_toy）
  doctor.py     環境檢查（start.bat 呼叫；只用標準庫，還沒裝套件時也要能跑）
  selftest.py   --selftest：這一份程式本身（打包好的 exe 建完一定跑）
  config.py     設定檔讀取與驗證
  actions.py    動作分派（只認 id）
  runtime.py    設定＋平台＋鏡頭＋偵測器＋事件
  server.py     本機 server（守門員 middleware、API、SSE）
  events.py     執行緒 → asyncio → SSE
  platform/     base（介面＋子行程）、keys（按鍵表）、win32、dryrun
  gestures/     landmarks、detector、camera（選配）、model、synthetic
  web/          index.html、app.css＋orbs.css、app.js（核心）＋orbs.js／grid.js（兩種版面）、icons.js、favicon.svg
config/actions.example.toml   範例設定（真的設定 config/actions.toml 不進版控）
tests/                        pytest
start.bat、start-camera.bat     雙擊啟動：先檢查環境（ASCII、CRLF）
tools/                        start.ps1、autostart.ps1（ASCII）、screenshots.cjs（Playwright）、build-exe.bat（自己建 exe）
packaging/                    GestureToy.exe：PyInstaller spec、入口 launcher.py、圖示、授權清單、CI 報告工具（docs/build.md）
.github/workflows/windows.yml Windows CI：pytest、start.bat check、建 exe、--selftest、上傳 zip
docs/                         research.md、security.md、screenshots/
var/                          本機狀態（模型、瀏覽器設定檔、log）；不進版控；GESTURE_TOY_HOME 可改
```

## 指令

```powershell
python -m gesture_toy                  # 起來（Windows 以外自動 dry-run）
python -m gesture_toy --doctor         # 檢查環境（start.bat 先跑它；--fix＝需要時在 .venv 裡 pip install）
python -m gesture_toy --check          # 只檢查設定檔
python -m gesture_toy --fake-camera    # 合成的手，整條手勢管線跑給你看（隱含 --dry-run）
python -m gesture_toy --selftest out.txt  # 檢查這一份程式（exe：GestureToy.exe --selftest out.txt）
tools\build-exe.bat                    # 在 Windows 上建 dist\GestureToy\GestureToy.exe（docs/build.md）
python -m pytest                       # 全部測試（不需要鏡頭、不送真的按鍵、幾秒內跑完）
node tools/screenshots.cjs             # 重拍 docs/screenshots/（需要 Node＋playwright）
```

## 測試

- 偵測器：`tests/test_detector.py` 用 `gestures/synthetic.py` 產生的關鍵點序列（武裝、逾時、四個方向、慢慢飄、抖動、
  掉格、模糊消失、跳動、冷卻）。新的手勢規則一定先寫一個「該觸發」和一個「不該觸發」的序列。
- 平台：測試一律 `DryRunPlatform`；`win32.py` 只驗結構大小與按鍵序列。真的 SendInput、視窗聚焦、鏡頭只能在 Windows 上手動驗。
- server：`TestClient(app, base_url="http://127.0.0.1:8765")`（Host 檢查會擋掉預設的 `testserver`）。
