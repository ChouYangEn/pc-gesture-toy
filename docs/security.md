# 安全與隱私

GestureToy 是一個**會在你電腦上執行指令、送快捷鍵、開程式**的本機 web server。
這種東西最大的風險不是「有人連進你的電腦」，而是**你正在瀏覽的某個網頁**偷偷叫你本機的 server 做事。
這份文件寫清楚擋了哪些路、怎麼擋、哪裡有測試守著。

## 威脅模型

| 誰 | 想做什麼 | 擋法 |
|---|---|---|
| 你開的任何一個網頁（惡意廣告、被駭的網站） | 用 `fetch`／表單 POST 到 `http://127.0.0.1:8765/api/...` 觸發動作 | token、Origin、Content-Type、沒有 CORS |
| DNS rebinding：攻擊者的網域先解析到自己、再改成 127.0.0.1，讓瀏覽器以為是同源 | 讀你的設定、觸發動作 | **Host header 檢查**＋token |
| 同一個網路的別台電腦 | 連你的 port | 只綁 `127.0.0.1` |
| 有人改了 HTTP 請求的內容 | 叫 server 執行**任意**指令、網址、路徑 | API 只收「設定檔裡的 id」，沒有收指令的端點 |
| 鏡頭 | 影像外流 | 影像不落地、不上網、不送給網頁 |

**不在範圍內**：已經能在你電腦上執行程式、或能改 `config/actions.toml` 的人——他本來就能做任何事。
設定檔是可信的（它就是「你允許 GestureToy 做什麼」的清單）。

## 本機 server 的規則（`gesture_toy/server.py`）

1. **只綁 `127.0.0.1`**（`__main__.py` 寫死，`tests/test_rules.py::test_server_binds_loopback_only` 守著）。
2. **Host 白名單**：每一個請求（包括首頁與靜態檔）的 `Host` 必須剛好是 `127.0.0.1:<port>` 或 `localhost:<port>`，
   否則 403。DNS rebinding 的請求帶的是攻擊者的網域，在這裡就被擋掉。
   （`test_bad_host_is_rejected_everywhere`：`evil.example:8765`、`127.0.0.1.nip.io:8765`、少了 port…）
3. **每次啟動一個隨機 token**（`secrets.token_urlsafe(24)`）。所有 `/api/*` 都要它，用 `hmac.compare_digest` 比對。
   - 一般 API：只收 header `X-GestureToy-Token`。跨來源的網頁要帶自訂 header 就得先過 CORS preflight，而我們不回 CORS。
   - 只有 SSE（`/api/events`）收 query `?token=`，因為瀏覽器的 `EventSource` 不能帶 header；它是唯讀的。
   - token 經由 GestureToy 自己開的視窗網址帶進頁面，頁面存進 `sessionStorage` 後**立刻把網址列的 token 拿掉**
     （`history.replaceState`）。token 只印在主控台、不寫進 log 檔（uvicorn 的 access log 關掉了）。
   - 重新啟動就換新的 token：舊的頁面會顯示「token 過期」。
4. **Origin**：有 `Origin` header 的請求，它必須是自己（`http://127.0.0.1:<port>` 或 `http://localhost:<port>`）；
   `Sec-Fetch-Site: cross-site` 的 API 請求一律拒絕。
5. **POST 一定要 `Content-Type: application/json`**，否則 415。HTML 表單與 `text/plain` 的「簡單請求」送不出這個型別，
   所以不經 preflight 的跨站 POST 一律進不來。
6. **沒有 CORS**：不送 `Access-Control-Allow-*`，preflight 不回應（403）。
7. **只能用 id 觸發設定檔裡的動作**：`POST /api/actions/{id}`。id 不在設定檔 → 404。請求內容就算塞了
   `argv`／`url`／`path` 也完全不看（`test_request_body_cannot_smuggle_a_command`）。
8. **端點白名單**：`test_there_is_no_arbitrary_command_endpoint` 列出全部的路由；多加一個端點，測試就會失敗，
   逼你回頭想它安不安全。FastAPI 自動產生的 `/docs`、`/openapi.json` 也關掉了。

   | 端點 | 做什麼 |
   |---|---|
   | `GET /` 、`/static/*` | 頁面本身（沒有秘密；沒有 token 只會顯示「請從 GestureToy 開啟」） |
   | `GET /api/state` | 目前的設定（給 UI 用）、鏡頭狀態 |
   | `GET /api/events` | SSE：狀態、手勢、動作結果、骨架座標 |
   | `POST /api/actions/{id}` | 執行設定檔裡的那一個動作 |
   | `POST /api/gestures/{name}/simulate` | 模擬一個**已知名稱**的手勢（跟真的手勢走同一條綁定） |
   | `POST /api/camera` | `{"on": true｜false}` |
   | `POST /api/camera/install` | 一鍵安裝鏡頭套件。**沒有參數**：argv 寫死成 `[這個 python, -m, pip, install, -r, <repo>/requirements-camera.txt]`（`camera_install.pip_argv`、`shell=False`），只在 `.venv` 裡、Python 3.11～3.15、不是 exe 時才提供；請求內容一律不看（`test_endpoint_takes_no_parameters`）。進度用 SSE 的 `camera_install` 事件推 |
   | `POST /api/ui/hide` | 把啟動器視窗縮小 |

9. **回應 header**：嚴格的 CSP（`default-src 'self'`、不准 inline script／style、`frame-ancestors 'none'`）、
   `X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、`Referrer-Policy: no-referrer`、`Cache-Control: no-store`。
   網頁裡設定檔來的文字一律用 `textContent` 放進畫面，不用 `innerHTML`。

## 執行指令的規則（`gesture_toy/platform/base.py`）

- `argv` 一定是 list，`shell=False`，**絕不**把指令 join 成字串給 shell。設定檔裡寫成一串字串會直接被拒絕。
  （`test_no_shell_true_anywhere` 掃整個 repo。）
- `argv[0]` 用 `shutil.which` 找完整路徑（Windows 上才找得到 `code.cmd` 這種）。
  注意：`.cmd`／`.bat` 在 Windows 上會隱含地經過 `cmd.exe`，參數裡的特殊字元可能被它解讀；
  因為參數只來自你自己的設定檔（不來自 HTTP），風險在你手上——能用 `.exe` 就用 `.exe`。
- 子行程的輸出一律明寫編碼解碼（預設 UTF-8、`errors="replace"`，可以每個動作改），不靠系統的 cp950。
- `capture` 有逾時（預設 15 秒），輸出最多回 2 萬字。同一個動作還在跑時不會再開第二個。
- 網址動作不接受 `javascript:`、`data:`、`vbscript:`、`file:`（檔案請用 `type = "open"`）。
- 網址動作指定了 `browser`（chrome／edge／firefox）時，argv 是固定的形狀，每一格都來自設定檔或這台機器上找到的瀏覽器路徑
  （`gesture_toy/platform/browsers.py::url_argv`，`shell=False`、`detach`）：
  `[chrome.exe, --profile-directory=<profile>, --incognito, <url>]`、`[msedge.exe, …, --inprivate, <url>]`、
  `[firefox.exe, -P, <profile>, -private-window, <url>]`。
  - 網址只能是 `http(s)://`（所以不可能以 `-` 開頭、被當成旗標）；`profile` 只收英數、中文、空白與 `. ( ) + - _`，
    不能用 `-` 或 `.` 開頭、最多 64 字（擋 `--user-data-dir=…` 這種注入、擋 `..`）。`url_argv` 自己也再擋一次。
  - HTTP 請求內容裡的 `browser`／`profile`／`private` 一律不看（`test_no_http_request_can_choose_the_browser`）。
  - Chrome／Edge 開之前先確認 `User Data\<profile>` 這個資料夾存在：不存在的話 Chrome 會默默建一個新的空白帳號，
    所以直接回錯誤、不開。
- `python -m gesture_toy --list-profiles` 只**讀** Chrome／Edge 的 `Local State`（JSON 的 `profile.info_cache`）與 Firefox 的
  `profiles.ini`，用明寫的 UTF-8。登入的信箱**只印在螢幕上**：這個指令在開 log 檔之前就結束，不寫任何檔案
  （`test_list_profiles_cli_shows_emails_on_screen_but_writes_nothing`）；位置用 `%LOCALAPPDATA%` 表示、不印出真的使用者路徑。

## 隱私：鏡頭

- 鏡頭**預設關閉**；UI 右上角隨時看得到狀態、隨時可以關；關掉＝`VideoCapture.release()`，裝置被釋放。
- 每一格畫面在 `gestures/camera.py` 的迴圈裡：翻轉 → 轉 RGB → 交給 MediaPipe → 拿到 21 個點 → **畫面就丟掉**。
  不寫檔、不編碼成圖片、不送到網路、不送給網頁。`test_camera_frames_never_leave_memory` 確認整個套件沒有
  `imwrite`／`imencode`／`VideoWriter`／`imshow`。
- 網頁的預覽只拿到 21 個點的座標（`test_landmarks_are_points_only_never_images`），可以用 `[camera] preview = false` 關掉。
- 頁面的 `Permissions-Policy` 是 `camera=()`：網頁本身不能開鏡頭（鏡頭只在 Python 這邊）。
- MediaPipe 在本機跑，不需要任何雲端服務。

## 啟動器視窗（側邊欄）

- 啟動器視窗的 argv 一樣是固定的 list（`browsers.launcher_argv`）：`--app=<本機網址含 token>`、自己的 `--user-data-dir`，
  側邊欄多兩個由螢幕工作區算出來的數字 `--window-position`、`--window-size`；沒有任何一格來自 HTTP 請求。
- 貼齊用 `SetWindowPos`，**只對 GestureToy 自己開的 app 視窗**（找視窗靠標題，跟叫出來是同一條路）。
  退回成預設瀏覽器的一般分頁時不搬任何視窗（`test_a_normal_browser_tab_is_never_moved`）。
- 網頁兩種版面（`orbs.js`、`grid.js`）一樣只用 `textContent` 放設定檔的字，`innerHTML` 只放 `icons.js` 的 SVG
  （`tests/test_web.py::test_innerhtml_only_gets_our_own_svg` 掃每一支 JS）。動畫的彈簧曲線是自己算的，不載任何函式庫。

## 啟動前的環境檢查（`start.bat`、`gesture_toy/doctor.py`）

- `start.bat` 只做三件事：找 Python（`py -3`／`python`，3.11 以上）、建或修 `.venv`、呼叫
  `python -m gesture_toy --doctor --fix`。**不裝任何東西到系統、不需要系統管理員**；沒有 Python 時只印出
  `winget install Python.Python.3.12`，不替你執行。
- `--fix` 只在 `.venv` 裡（`sys.prefix != sys.base_prefix`）才 `pip install -r requirements*.txt`，而且只在需要時
  （requirements 的雜湊對不上、或套件不見了）；argv list、`shell=False`。從 PyPI 下載套件是 pip 的事，
  第一次安裝與 requirements 改過時才會連網。
- 「port 上是不是 GestureToy」：連到 `127.0.0.1:<port>` 讀首頁（不帶 token、首頁沒有秘密），看 `<title>`。
  已經在跑就不開第二個，只用 Win32 把它的視窗叫到前面（找視窗靠標題，跟快捷鍵叫出來是同一條路）。
- 檢查**不開鏡頭**。

## 唯一的對外連線：模型下載

- 第一次開鏡頭時下載 `hand_landmarker.task`（約 7.8 MB）：
  `https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task`
- 固定在版本 1（不跟 `latest`），下載後驗 SHA-256
  `fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1`，對不上就丟掉、不使用。
  先寫到 `.part`，驗過再 `os.replace`，不會留下半個檔案。
- 存在 `var/models/`（或 `GESTURE_TOY_HOME`），之後都讀本機。
- 不想讓它連網：自己下載那個檔案放到 `var/models/hand_landmarker.task`，或寫 `[camera] model_path`。

## 其他

- **Windows 的 UIPI**：模擬按鍵送不到「以系統管理員身分執行」的視窗，這是 Windows 的保護，我們不繞過它。
  GestureToy 自己也不需要、不應該用系統管理員身分執行。
- **把視窗拉到前景**：用「按一下 Alt（中間夾一個沒有指派的鍵）」解除 Windows 的前景鎖，這是 Windows 文件
  （`LockSetForegroundWindow`）明講的機制，不是漏洞利用；只對我們自己的啟動器視窗做。
- **log**：`var/logs/gesture-toy.log`（UTF-8、最多 3 個 1 MB 的檔）。記錄執行了哪個動作 id，不記 token、不記影像。
- **這個 repo** 不放任何個人資料；範例一律虛構（`C:/work/sandbox-app`、公開網站）。`test_no_personal_data_in_repo` 守著。

回報安全問題：請開一個私人的 GitHub security advisory，不要開公開 issue。
