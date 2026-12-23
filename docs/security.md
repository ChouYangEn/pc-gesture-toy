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
| 實驗室的空中滑鼠（預設關） | 開著的時候手指就是滑鼠，誤觸可以點到任何東西 | 要先在設定裡打開、再按一下才開始；Esc／快捷鍵／雙手張開都會停；手不見＝暫停（鍵馬上放開、不動、不點）；不點剛進畫面或剛回來、在畫面邊上的手；點擊有頻率上限、點太快自動暫停（見下面「實驗室：空中滑鼠」） |
| 媒體控制的「退回快捷鍵」（預設關） | 切到別的程式、按鍵：按錯地方會打字進別的程式 | 要在設定檔打開；按什麼鍵、找哪個程式寫死在程式裡；搶不到前景就不按、焦點被搶走就停（見下面「媒體控制」） |
| 按 YouTube 的「略過」（UI Automation） | 按到網頁裡別的按鈕 | 只在目前分頁是 YouTube 的瀏覽器視窗、播放器那一塊裡；名字整個相等；按之前再確認按鈕與正在播的那一段都沒變；只 `Invoke` 那一顆（見下面「媒體控制」） |

**不在範圍內**：已經能在你電腦上執行程式、或能改你的設定檔（`%APPDATA%\GestureToy\actions.toml`）的人——他本來就能做任何事。
設定檔是可信的（它就是「你允許 GestureToy 做什麼」的清單）。

### 有了設定畫面之後：多了什麼風險（老實說）

以前網頁只能「用 id 跑設定檔裡已經有的東西」。現在網頁上的**設定畫面可以改設定檔**，等於可以新增一個 CLI 動作再用 id 跑它。
所以：**拿到這次啟動的 token 的人，就能在你的電腦上執行任意指令。** token 是唯一的一道鎖，下面說明它為什麼拿不到、
還有哪些東西在旁邊一起擋：

| 攻擊者想… | 為什麼不行 |
|---|---|
| 從他的網頁直接 `fetch` 設定 API | 沒有 token：403。帶自訂 header 的跨來源請求要先過 preflight，我們不回 CORS；有 Origin 而且不是自己就 403；`Sec-Fetch-Site: cross-site` 就 403 |
| 用 HTML 表單、`text/plain` 偷送 POST | 不是 `application/json`：415（簡單請求送不出這個型別） |
| DNS rebinding 讓他的網域變成同源 | Host 不是 `127.0.0.1:<port>`／`localhost:<port>`：403（連首頁都拿不到） |
| 偷 token | token 只在 GestureToy 自己開的視窗網址裡出現一次，頁面一載入就搬進 `sessionStorage`、從網址列拿掉；不寫進 log（access log 關掉）、只印在主控台。別的網站讀不到別的來源的 `sessionStorage`；我們的頁面不載入任何外部腳本（CSP `script-src 'self'`、沒有 inline script），設定檔來的字一律 `textContent`，所以沒有 XSS 的入口把它讀出去 |
| 上傳一個帶腳本的 SVG 圖示、讓它在我們的來源執行 | 見下面「自己的圖示」：白名單過濾、只用 token 拿（直接打開那個網址是 403）、送出時帶 `sandbox` 的 CSP、只放進 `<img>`（`<img>` 裡的 SVG 不跑腳本） |
| 塞一個看起來合法、其實危險的設定 | 寫入一律過**讀檔同一個驗證器**（`config.parse`）：argv 一定是 list（`"calc & del"` 這種一整串字串直接拒絕）、不認得的欄位拒絕、網址擋 `javascript:` `data:` `file:`、瀏覽器帳號名擋 `--user-data-dir=` 這種注入、圖示名稱只收 `img:<16 位十六進位>.<副檔名>`、長度與數量都有上限 |
| 塞一個超大的請求拖垮它 | 請求內容最大 1 MB（`server.MAX_BODY`，看 Content-Length，也數實際收到的位元組）；設定檔最大 512 KB；圖示 256 KB |
| 趁你用記事本改檔時覆蓋 | 寫入要帶讀到的版本（檔案內容的 SHA-256），對不上就 409，不寫 |

**還是不在範圍內**：已經能在你電腦上跑程式的人（他直接改檔案就好）、你自己把 token 貼給別人。
「存檔並試跑」**不是**一個執行請求內容的端點：它是「先存檔（過驗證）→ 再用 id 跑」兩個請求，執行的路跟以前一樣只有 `POST /api/actions/{id}`。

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
7. **執行只能用 id**：`POST /api/actions/{id}`。id 不在設定檔 → 404。請求內容就算塞了
   `argv`／`url`／`path` 也完全不看（`test_request_body_cannot_smuggle_a_command`）。
   **寫設定的端點只寫檔、不執行任何東西**（`test_save_then_test_run_by_id_and_saving_never_runs_anything`）。
8. **端點白名單**：`test_there_is_no_arbitrary_command_endpoint` 列出全部的路由；多加一個端點，測試就會失敗，
   逼你回頭想它安不安全。FastAPI 自動產生的 `/docs`、`/openapi.json` 也關掉了。

   | 端點 | 做什麼 |
   |---|---|
   | `GET /` 、`/static/*` | 頁面本身（沒有秘密；沒有 token 只會顯示「請從 GestureToy 開啟」） |
   | `GET /api/state` | 目前的設定（給 UI 用）、鏡頭狀態 |
   | `GET /api/events` | SSE：狀態、手勢、動作結果、骨架座標 |
   | `GET /api/perf`、`POST /api/perf/reset` | 效能的數字（fps、每一段幾 ms、武裝的次數、最近幾次觸發）與純文字報告；reset 只把數字歸零。沒有參數；報告裡沒有路徑、使用者名稱、電腦名稱、影像（`gesture_toy/perf.py`） |
   | `POST /api/actions/{id}` | 執行設定檔裡的那一個動作 |
   | `POST /api/gestures/{name}/simulate` | 模擬一個**能綁的手勢名稱**（`gestures/registry.py`：目錄的 id、舊名字、格式正確的 `custom.<id>`，可以加 `left.`／`right.`），跟真的手勢走同一條綁定 |
   | `POST /api/camera` | `{"on": true｜false}` |
   | `POST /api/lab/air-mouse` | `{"on": true｜false}`：實驗室的空中滑鼠開始／停止。只收這一個欄位（多的、型別不對：422）；設定檔裡 `[air_mouse] enabled` 沒打開、手勢鎖著、鏡頭開不了：409。**不收任何座標、按鍵、目標**：游標只跟著鏡頭裡的手走（下面「實驗室：空中滑鼠」） |
   | `POST /api/camera/install` | 一鍵安裝鏡頭套件。**沒有參數**：argv 寫死成 `[這個 python, -m, pip, install, -r, <repo>/requirements-camera.txt]`（`camera_install.pip_argv`、`shell=False`），只在 `.venv` 裡、Python 3.11～3.15、不是 exe 時才提供；請求內容一律不看（`test_endpoint_takes_no_parameters`）。進度用 SSE 的 `camera_install` 事件推 |
   | `POST /api/ui/hide` | 收起（原生視窗：縮成右邊一條／藏到系統匣；瀏覽器視窗：縮小） |
   | `POST /api/ui/show` | 展開（點那一條光）。沒有參數 |
   | `POST /api/ui/panel` | `{"panel": "none"｜"settings"｜"practice"｜"box"}`：網頁開了哪個大畫面（開著時不自動收起；練習場、設定開著而且看得到時手勢只顯示、不執行——設定自己的「試試」照舊） |
   | `GET /api/gestures` | 手勢目錄（內建＋自己錄的：名字、怎麼比、分類、誤觸風險、要不要武裝、參數範圍）、綁定、參數、錄製狀態 |
   | `POST /api/gestures/record/start` | `{"kind": "pose"｜"motion", "name", "samples": 3～8, "start": "still"｜"clutch"}`：開始錄自訂手勢。名字 1～24 字、不能跟現有的同名；多的欄位 422；**鏡頭沒開就 409**。錄的期間手勢不觸發任何動作 |
   | `POST /api/gestures/record/discard`、`/cancel`、`/finish` | 沒有參數：丟掉上一次、不錄了、做出定義並存檔（太像別的手勢＝409，`conflicts` 說跟誰） |
   | `POST /api/gestures/custom/{id}/rename` | `{"name"}`：只改顯示的名字。`id` 要符合 `^[a-z0-9][a-z0-9_-]{0,31}$` 而且是存在的自訂手勢，否則 404 |
   | `POST /api/gestures/custom/{id}/delete` | 沒有參數：刪掉 `gestures/<id>.json`（同一個 id 規則；只在那個資料夾裡） |
   | `GET /api/settings` | 設定檔的內容（給設定畫面）、版本、備份清單、自己的圖示清單 |
   | `POST /api/settings/apply` | `{"rev", "ops": [...]}`：一串修改（新增／改／刪動作、排序、綁定、`[app]` 等表）。過驗證器才寫，寫之前先備份 |
   | `GET /api/settings/profiles` | 這台電腦上的瀏覽器帳號：**只有資料夾名與顯示名稱，沒有信箱** |
   | `POST /api/settings/icons` | 上傳一張圖示（base64）。回 `img:<名字>` |
   | `GET /api/icons/{name}` | 讀自己的圖示。名字要完全合格、檔案要在 `icons/` 裡；帶 `sandbox` CSP |
   | `GET /api/settings/export` | 匯出整份（原樣）或 `?orb=<id>` 一顆球 |
   | `POST /api/settings/import/preview`、`/import/apply` | 匯入 TOML／JSON：先算差異與驗證結果，套用時一樣過驗證器、要版本、先備份 |
   | `POST /api/settings/backups/restore` | `{"name", "rev"}`：名字要符合 `actions-<時間>.toml`，只在 `backups/` 裡找 |
   | `POST /api/settings/browse` | `{"kind": "file"｜"folder"｜"program"｜"audio"}`：開原生的選檔視窗，回傳**人選的**路徑；不讀、不開、不執行它 |
   | `GET /api/media` | 媒體控制的狀態：控制誰、正在播什麼（標題、歌手、時間、速度）、哪些播放器、每個動作做不做得到（下面「媒體控制」） |
   | `POST /api/media/command` | `{"op": <固定的幾個，含 press_skip＝按 YouTube 自己的「略過」>}` 或 `{"op": "seek_to"｜"rate"｜"volume"｜"volume_mute"｜"mic_mute", "value": 數字}`（`media.VALUE_OPS` 的範圍：系統音量 0～1、喇叭與麥克風 1＝靜音 0＝打開；`NaN`、布林、字串、多的欄位：422）。**不收按鍵、程式、視窗、裝置** |
   | `POST /api/media/target` | `{"target": "auto"｜清單上的播放器｜media/apps.py 認得的名字}`：換控制的播放器（這次啟動有效）。不在清單上：422 |
   | `GET /api/media/skip` | YouTube 現在有沒有出現「略過」按鈕（**只看、不按**；沒有參數） |
   | `GET /api/media/thumbnail` | 現在控制的那個播放器的縮圖：**只從記憶體送、不寫檔**；種類看檔頭決定（PNG／JPEG／GIF／BMP／WebP，不是圖就 404）；帶 `sandbox` CSP |
   | `GET /api/settings/packs` | 擴充組（內建的 `config/packs/*.toml`＋你匯入的 `packs/*.toml`）：每一組有什麼、加了沒、現在的按鍵、建議的手勢、那個程式開著嗎（只看視窗標題） |
   | `POST /api/settings/packs/import/preview` | `{"text"}`：人選的 .toml 的**內容**（沒有路徑，最多 64 KB）。過同一個驗證器、算出加進來會怎樣；不寫任何東西 |
   | `POST /api/settings/packs/import/apply` | `{"text", "rev"}`：同上，再加進設定（同一個驗證器、版本、備份），然後存成你設定旁邊的 `packs/<id>.toml`（檔名只來自驗過的 id） |
   | `POST /api/settings/packs/{id}/add` | `{"rev", "keys_text"?}`：「加入這組」／「讀按鍵檔」。`id` 要符合 `^[a-z][a-z0-9_-]{0,31}$` 而且是已經載入的那一組（沒有路徑）；多的欄位 422。只寫設定檔；`keys_text` 只收文字、最多 16 KB，只解析那一組 `[pack.env_map]` 裡的 key、只存按鍵 |
   | `POST /api/settings/packs/{id}/forget` | 沒有參數：從清單拿掉**你匯入的**那一組（刪 `packs/<id>.toml`；同一個 id 規則、只在那個資料夾裡）。已經加進設定的東西不動；內建的 404 |

9. **回應 header**：嚴格的 CSP（`default-src 'self'`、不准 inline script／style、`frame-ancestors 'none'`）、
   `X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、`Referrer-Policy: no-referrer`、`Cache-Control: no-store`。
   網頁裡設定檔來的文字一律用 `textContent` 放進畫面，不用 `innerHTML`。

## 設定畫面的寫入（`gesture_toy/settings.py`）

- 同一個驗證器：`Store.apply` 把修改套到 tomlkit 文件上，`tomlkit.dumps` 之後交給 `config.parse`，有任何問題就丟出、**一個字都不寫**
  （`test_the_same_validator_as_the_loader_rejects_everything_bad`）。
- 原子寫入（`.tmp` → `os.replace`、UTF-8）；寫之前先備份到 `backups/actions-<時間>.toml`，留 10 份
  （`test_backups_are_kept_pruned_and_restorable`）。
- 範例檔（`--config` 指到 repo 的 `actions.example.toml`）一律唯讀（`test_the_seed_is_never_written`）。
- 保留註解：只改那一張表、那一個欄位（`test_edit_keeps_comments_and_layout`）。

## 自己的圖示（`gesture_toy/icons.py`）

- 看檔頭判斷格式（PNG、JPEG、ICO、WebP、SVG），不信副檔名；最大 256 KB；檔名是內容雜湊的前 16 位，上傳的檔名一個字都不用。
- 讀的時候：名字要完全符合 `^[0-9a-f]{16}\.(png|jpg|svg|ico|webp)$`，解析後的路徑一定要在 `icons/` 裡（`..`、絕對路徑、大寫都 404）。
- SVG：拒絕 `<!DOCTYPE>`／`<!ENTITY>`；只留畫圖用的元素與屬性，拿掉 `<script>`、`foreignObject`、`on*`、外部的 `href`、
  `javascript:`／`data:`／外部 `url(...)`（`test_svg_is_sanitized`）。送出時 `Content-Security-Policy: default-src 'none'; sandbox`、`nosniff`。
- 網頁用 token 把圖拿成 blob，再放進 `<img>`（頁面 CSP 的 `img-src` 加了 `blob:`）。

## 自訂手勢（`gesture_toy/gestures/library/custom.py`、`runtime.py` 的 `record_*`）

- **只存數字，從來不存影像**：定義檔是從 21 個點算出來的特徵（關節角度、手掌單位的距離）或軌跡，加上門檻、名字、建立時間
  （`test_record_a_custom_pose_end_to_end` 檢查檔案裡只有這些欄位、樣本全是數字）。錄的時候影像照樣只在記憶體裡。
- **放在哪裡只有一個地方決定**：`paths.gestures_dir()`＝你的設定旁邊（`%APPDATA%\GestureToy\gestures\`）。exe 不會寫在自己旁邊。
- **檔名不從請求來**：新的 id 是程式產生的（`c` ＋ 8 個十六進位）；改名、刪除的 id 一律過 `custom.ID_RE`（`check_id`），
  路徑是 `gestures/<id>.json`，所以跳不出那個資料夾。名字只是 JSON 裡的一個字串。
- **錄製端點不執行任何東西**：開始／丟掉／取消／完成／改名／刪除，只動引擎的狀態與 `gestures/` 裡的檔案；
  綁定還是要走設定畫面的寫入（同一個驗證器、備份）。刪掉一個自訂手勢時，網頁另外送一次 `set_bindings` 把它的綁定拿掉。
- 原子寫入（暫存檔＋`os.replace`）、UTF-8；壞掉的檔案跳過、列在設定畫面，不會讓程式起不來；`schema` 比這一版新的不讀。
- 引擎不是執行緒安全的：server 執行緒（錄製、改設定）跟鏡頭執行緒（每一格）共用 `runtime._det_lock`。

## 擴充組（`gesture_toy/packs.py`、`settings.Store.add_pack`）

一組＝一顆現成的球（一組常用按鍵，或另一個程式的「開它＋它自己註冊的快速鍵」）。寫法：[packs.md](packs.md)。

- **兩個地方，位置只在 `paths.py`**：內建的 `paths.packs_dir()`（`config/packs/`，唯讀，exe 裡也有一份）、你匯入的
  `paths.user_packs_dir()`（你的設定旁邊的 `packs/`）。請求只帶 id（過 `PACK_ID_RE`、而且要是載入了的）或**檔案的內容**，
  從來沒有路徑；存匯入的那一組時檔名只來自驗過的 id，跳不出那個資料夾（跟自訂手勢一樣）。
- **同一個驗證器**：一組只准帶 `[launcher]` 與 `[[actions]]`（不能改你的 `[app]`、鏡頭、手勢綁定），id 一律是「`<id>`」或「`<id>.`」開頭，
  而且跟你的設定檔過同一個 `config.from_dict`；匯入先預覽（會新增什麼、保留你的什麼、加完過不過得了驗證器），人按了才寫。
- **「加入這組」只寫設定檔**：同一個驗證器、要版本、先備份、什麼都沒變就不寫；**只加你還沒有的 id，你改過的不蓋**；
  手勢一個都不綁（建議的手勢要一個一個按「綁上」，走一般的 `set_bindings`）。加完不執行任何東西
  （`test_the_endpoints_list_import_add_and_never_run_anything`）。
- **讀按鍵檔**（選配，那一組的 `[pack.env_map]` 有寫才有）：檔案是人在網頁上自己選的，網頁在本機讀、**只把對照表裡那幾個 key 的行送出來**；
  server 也只解析那幾個 key，存下來的只有換好的按鍵（`keys`）。server 不讀使用者磁碟上的任何檔，所以「從請求來的檔案路徑」還是只有圖示與備份兩種。
- **偵測**：加了那一組、而且它有寫視窗標題才問，最多每 2 秒一次，只問平台層「有沒有標題完全是 X 的視窗」（`Platform.has_window`），
  不讀那個程式的任何東西；結果只改給畫面的那一份設定（球的說明、「開它」標亮），不影響執行。
- **撞到 GestureToy 自己的全域快捷鍵**（`[app] summon_hotkey`、`[air_mouse] hotkey`）時在那一頁與預覽裡警告：
  `RegisterHotKey` 誰先註冊誰拿到，而且送出去的按鍵可能按到 GestureToy 自己。
- **GestureToy 不操作別人的網頁**：套件與設定裡沒有注入腳本、遠端除錯、讀寫網頁播放器元素（跳到哪一秒、廣告的元素）的程式
  （`test_gesturetoy_never_scripts_web_pages`）；一組裡的「快速鍵」只是把你設定的按鍵送出去，那個程式收到之後做什麼是它的事。
  唯一「替人按」網頁裡東西的是媒體控制按 YouTube 自己的「略過」（UI Automation 的 `Invoke()`，只在 `platform/uia.py` 一個地方，
  同一個測試釘住；邊界見下面「媒體控制」）。
- **repo 是公開的**：內建的擴充組不寫私人產品（`test_no_private_product_names_in_the_repo`），私人的那一組留在使用者手上、用匯入的。

## 用手操作工具列（`gesture_toy/gestures/navigator.py`）

- 捏住上下選、快速捏一下進入、左右換頁：**它不執行任何東西**，只送 `nav` 事件（SSE）給網頁，網頁照鍵盤那一套移動焦點；
  「進入」跟按 Enter、用滑鼠點一樣，用 id 呼叫 `POST /api/actions/{id}`。沒有新的執行路徑、沒有新的端點。
- 只在鏡頭開著、啟動器展開、沒有開設定／練習場／手勢盒、手勢沒鎖、沒在錄手勢時才導覽；`--fake-camera` 的合成手不導覽。
- 只有「快速捏一下」（0.4 秒內放開、手幾乎沒動、這一次捏沒選過也沒換過頁）會進入；其他的放開（選好、換頁、捏住一陣子、捏著拖了）
  什麼都不做，所以捏住調位置不會誤點。手剛伸進畫面就捏的不算；捏著時手離開畫面＝結束；用手捏關不了鏡頭（`orbs.js` 的 `navGuard`）。
  手勢盒用同一條規則（`navigator.is_snap`）。
- 只有停著、故意的捏才導覽（`gestures/navgate.py`：開始捏時手在動、剛滑完一筆的不算；頭 0.15 秒是試用期，事件先扣著）：
  滑動途中手指靠在一起不會變成一次「選」或「進入」。
- 球那一排最後一站是內建的「收起」：用手往下拉到底再快速捏一下只會收起啟動器（跟 `Esc` 一樣，`core.hide()`），不執行任何動作。
- 正在操作的那隻手不觸發手勢（一個動作不會同時是導覽又是手勢）；手勢沒執行時紀錄與 log 寫原因（`runtime.SKIP_WHY`：
  練習場／設定開著、手勢鎖、這隻手正在操作工具列、冷卻中）。細節在 [gestures.md](gestures.md)「用手操作工具列」。

## 實驗室：空中滑鼠（`gesture_toy/lab/air_mouse.py`、`gesture_toy/platform/mouse.py`）

開著的時候**你的手就是滑鼠：它可以點到任何東西**（包括「刪除」「送出」）。所以：

- **預設關**（`[air_mouse] enabled = false`）。打開之後還要再按一下才開始：全域快捷鍵（預設 Ctrl+Alt+M，只有打開了才註冊）、
  或設定「實驗室」那一頁的「開始」（`POST /api/lab/air-mouse`，只收 `{"on": bool}`）。手勢、HTTP 都不能指定游標去哪、點哪。
- **一定看得到它開著**：開始時把啟動器叫出來，最上面一條橫幅＋停止鍵——在動＝紅黃色會閃的「空中滑鼠開啟中」，
  暫停＝灰藍色的「暫停中：手回到鏡頭前就繼續」（還開著：停止鍵、Esc 照樣在）；收成右邊一條時那一條變色（在動紅黃、暫停黃灰）。
  Windows 上游標旁還有光圈（P3 畫、`[air_mouse] overlay`；空中滑鼠用 `halo_state()` 說現在是什麼樣子）。
- **手在不在只問 presence**（P1，docs/presence.md）：手離開鏡頭、握拳、讓位、系統暫停＝暫停（不是停），沒有手的那一格
  **馬上放開按著的鍵**、取消還沒送出的點擊、停掉捲動的慣性（`tests/test_air_mouse.py::test_losing_the_hand_releases_the_button_the_same_frame_and_pauses`）。
  回來先對位 0.4 秒（不動、不點），然後從游標現在的位置接著走、不跳；**回來的時候還捏著的那一次不算**（食指 presence 管、
  中指空中滑鼠自己再看一次：`tests/test_mouse_buttons.py::test_coming_back_with_the_middle_finger_pinched_needs_a_release`）。
  拖曳中追蹤閃了：最多 1 秒照樣按著、游標定住，回來還捏著就接著拖（presence 的拖曳寬限＋`AirMouse.regrab`）。
  要「很久沒手就關掉」：`idle_off` 分鐘（預設 0＝不關）。舊設定檔的 `lost_stop` 照收、不用。
- **停下來的方法很多，而且馬上停**：Esc（開著的時候註冊成全域快捷鍵，停了就放掉，Esc 回到原本的用途）、Ctrl+Alt+M、雙手張開停住
  （那一下只停空中滑鼠，不會同時把手勢鎖上）、橫幅的「停止」、手勢鎖鎖上、設定裡關掉、錄自訂手勢、鏡頭關了或壞了、鎖定或睡眠（P3）、
  結束 GestureToy、滑鼠送不出去、`idle_off`。**停的時候一定先放開按著的鍵**
  （`tests/test_nav_runtime.py::test_every_explicit_stop_turns_it_off_and_lets_go_of_the_button`：每一種都測）。
- **不會亂點、不會按錯鍵**（數字寫死在 `lab/air_mouse.py`，不給調；v040-experience.md 9.1 的「寧可漏、不可錯鍵」）：
  - **延後按下**：捏的那一刻什麼鍵都不送；放開才點（再等 0.1 秒，手不見了就取消）、移出 0.25 個手掌的死區才按下去拖。
    捏住不動不會按住任何鍵（`test_nothing_is_pressed_while_the_pinch_is_held_still`）。
  - **哪一根要贏得明顯**：拇指碰到的那一根要比另外每一根近 1.5 倍以上、別根也沒碰到，開頭 0.1 秒每一格都要是同一根；
    分不清楚＝什麼都不送（`test_a_thumb_between_two_fingers_sends_nothing_and_says_so`；1000 次食指捏 0 次右鍵、1000 次中指捏 0 次左鍵：
    `test_a_thousand_index_pinches_never_send_right_or_middle`、`test_a_thousand_middle_pinches_never_send_left`、A17）。
  - 不點的時候：手剛進畫面或剛回來（對位中）、指尖或手掌在畫面邊上 4% 以內（橫幅同時提示「快出畫面了」）、手在動（> 1.5 個手掌／秒）、
    手指一直在碰（1 秒內兩次沒變成點擊的碰到：打字、講話）、拇指只是靠著（拿手機、杯子：碰著的中位數 > 0.22 個手掌）。
    日常動作開著空中滑鼠 13 分鐘：0 個按下（A4，`tests/test_everyday.py`）。
  - **點擊群**：第 2、3 下在系統的連按兩下時間內（`GetDoubleClickTime`）、送在第一下的同一個點；群與群之間至少 0.35 秒
    （`test_double_and_triple_clicks_land_on_the_first_point`）。3 秒內最多按下 6 次，第 7 次不送、自動暫停一下
    （`test_clicking_too_fast_pauses_for_a_moment`）。拖曳放開要連續兩格都分開、最久按 30 秒。
  - **按下之前問游標底下是不是系統管理員的視窗**（`Mouse.elevated_at` → P3 的 `platform.elevated_at`）：是＝不送、光圈說
    「系統管理員：點不到」（Windows 會默默丟掉，不能假裝點到了；`test_an_elevated_window_under_the_cursor_gets_no_press`）。
- 控制游標的那隻手不觸發任何手勢；空中滑鼠開著（含暫停）時不導覽工具列；錄自訂手勢時自動停。
- **平台層才動游標**：`platform/mouse.py`。Windows：`SendInput` 的 `MOUSEINPUT`（絕對座標、`MOUSEEVENTF_VIRTUALDESK`、
  per-monitor DPI 讀螢幕大小；滾輪可以小於一格、水平捲動用 `MOUSEEVENTF_HWHEEL`；結構大小在 Linux 上測）；手回來時用 `GetCursorPos`
  **讀**游標在哪（只讀，從那裡接著走）；其他系統與測試只記錄（`DryRunMouse`）；macOS 是還沒做的 stub。
- 影像的規矩照舊：空中滑鼠只用 21 個點裡的指尖、指根、手掌中心、拇指到指尖的距離；設定頁的預覽一樣只畫點。

## 媒體控制（`gesture_toy/media/`、`platform/media_smtc.py`、`platform/appwindows.py`）

- 先用 Windows 的媒體控制（WinRT 的 SMTC：播放器自己註冊的那些，工作列音量旁那張卡片）。它只能「請播放器做它說它能做的事」
  （播放、暫停、上下一首、跳到某個位置、改速度），不碰任何視窗、不送任何鍵。
- **退回快捷鍵**（`[media] fallback_keys`，預設關、可以只開某幾個動作）：找那個程式的視窗（看**執行檔名**，瀏覽器另外要求
  目前的分頁標題有 YouTube）、叫到前景、按**寫死在 `media/apps.py` 的**快捷鍵、叫回原本的視窗。
  **一定要真的搶到前景才按**（搶不到就不按、回訊息）；按的途中焦點被別的程式搶走就停；同一時間只有一組。
  網頁、HTTP 請求、設定檔都**不能指定**按什麼鍵、找哪個程式：設定檔只能選「哪幾個動作可以退」。
- 系統的媒體鍵（播放／暫停、上下一首）是最後一招，只在「自動」時用（固定控制某一個時，媒體鍵可能停到別的播放器）。
- 縮圖只在記憶體裡（最多 2 MB）：不寫檔、種類看檔頭（`tests/test_media.py` 守著）。標題、歌手只給自己的網頁，用 `textContent` 顯示。
- **按 YouTube 自己的「略過」**（`media/skip.py`、`platform/uia.py`；手動，或預設關的 `auto_press_skip`）：用 UI Automation，
  只在 Windows 媒體控制裡那個瀏覽器、目前分頁是 YouTube 的視窗裡找，先找影片播放器那一塊；只找**名字整個等於**清單上的 **Button**、
  按得下去、看得到；按之前再確認一次按鈕（名字、按得下去、看得到）與正在播的那一段（標題、長度）都沒變，才 `InvokePattern.Invoke()`。
  不送鍵、不點座標、不切視窗；Chromium 的無障礙樹是有人來問才打開，**不會**用任何旗標重開瀏覽器。COM 呼叫在自己的執行緒、有逾時。
- **不擋廣告、不提早跳過**（docs/media.md）：沒有注入腳本、遠端除錯、跳到結尾、改速度、靜音、碰播放器廣告元素的程式；
  按「略過」那條路只呼叫 UI Automation 的找與按（`tests/test_media_web.py::test_nothing_skips_or_blocks_ads`、`tests/test_media_skip.py`）。
  「聲音」那一組的靜音是人自己按的系統開關，「略過」與自動按那條路碰不到它（`tests/test_media_sound.py::test_the_skip_path_never_touches_the_sound`）。
- **聲音**（`media/sound.py`、`platform/audio.py`，P7）：只碰 Windows 的**預設**輸出裝置（音量、靜音）與預設的錄音裝置（一般、通訊兩個角色的靜音），
  用 Core Audio 的 `IAudioEndpointVolume`；不列舉、不開別的裝置，不錄音、不讀音訊內容。HTTP 只收範圍內的數字（音量 0～1、靜音 0／1），
  設定檔、請求都不能指定裝置。COM 在自己的執行緒、每次最多 1 秒；comtypes 只用核心、介面手寫，不產生、不寫任何檔案（`GetModule` 不准用）。
  讀不到音量時退回的鍵是寫死的（鍵盤的大聲、小聲、靜音）；麥克風讀不到就不送任何東西。

## 一鍵安裝鏡頭套件（`gesture_toy/camera_install.py`）

- argv 寫死：`[這個 python, -m, pip, install, --disable-pip-version-check, --progress-bar, off, -r, <repo>/requirements-camera.txt]`，
  `shell=False`；端點沒有參數（`test_endpoint_takes_no_parameters`）。只在 `.venv` 裡、Python 3.11～3.15、不是 exe 時提供。
- 從 PyPI 下載是 pip 的事（跟 start-camera.bat 一樣）；模型照舊固定版本＋SHA-256。

## 原生視窗（`gesture_toy/shell/`）

- pywebview 載入的是同一個本機網址（含 token），所以上面所有的檢查照樣適用；`private_mode=True`（不留 cookie、快取）。
- 讀游標（`GetCursorPos`）只拿座標、不記錄；搬視窗只搬我們自己的（找視窗靠標題）。系統匣選單只呼叫 runtime 自己的函式。

## 安裝程式請它結束：`--stop`（`gesture_toy/instance.py`）

安裝程式（`packaging/gesture_toy.iss`）在升級、解除安裝之前跑 `GestureToy.exe --stop`，免得檔案還在用、換不掉。

- **沒有新的 HTTP 端點、不碰 token**：「請結束」是 Windows 的具名事件（`Local\GestureToy-stop-<程式資料夾的雜湊>`），
  只有同一個 Windows 使用者、同一個登入工作階段的程式打得開；它只能做一件事——讓 GestureToy 走跟系統匣「結束」一樣的路關掉。
  能發這個訊號的程式本來就能直接結束這個行程，所以沒有多給誰任何能力。
- `<狀態資料夾>\run\instance.json` 只有 pid、執行檔路徑、版本，**沒有 token、沒有秘密**；結束時刪掉。
- 15 秒內沒結束才強制結束，而且只結束**執行檔就是同一個檔**的那個 pid（pid 會被別的程式重用，`QueryFullProcessImageNameW` 比對）。
- 名字帶程式資料夾的雜湊：解除安裝 A 資料夾的 GestureToy 不會去關 B 資料夾（或原始碼版）的那一份。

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

- 鏡頭**啟動就開**（`[camera] enabled = true`，擁有者 2026-12 決定：試用時一直都要開）——但**只在鏡頭套件與手部模型都已經在這台電腦上**時
  （`runtime.camera_ready`：安裝版包在裡面；從原始碼跑則是裝過、下載過之後）；**啟動時不會為了它連網下載**，沒裝就照常啟動、按鏡頭開關一鍵安裝。
  不想一開就開：寫 `enabled = false`（舊的設定檔寫的是 `false`，照樣不開）。開著時一定看得到：啟動時狀態那一疊是打開的，
  寫著「● 鏡頭開啟中 · 影像不存檔、不上傳」，狀態球右上角紅點、收成一條時上面也有紅點；隨時可以關（狀態球、`C`、系統匣），
  關掉＝`VideoCapture.release()`，裝置被釋放。
- 每一格畫面在 `gestures/camera.py` 的迴圈裡：翻轉 → 轉 RGB → 交給 MediaPipe → 拿到 21 個點 → **畫面就丟掉**。
  不寫檔、不編碼成圖片、不送到網路、不送給網頁。v0.4.0 的「太暗了」提示：鏡頭執行緒每秒從一格裡隔幾個像素取點算**一個平均亮度**
  （`capture.brightness`），只留那個數字、不留像素。`test_camera_frames_never_leave_memory` 確認整個套件沒有
  `imwrite`／`imencode`／`VideoWriter`／`imshow`。
- 網頁的預覽只拿到每隻手 21 個點的座標、指標位置、有沒有捏（`test_landmarks_are_points_only_never_images`），
  可以用 `[camera] preview = false` 關掉（練習場、手勢盒開著時還是會送座標，它們就是要畫手）。
- **手勢鎖**（雙手張開停住，或狀態球裡的開關）：鎖著時鏡頭還開著（才看得到解鎖的手勢），但任何手勢都不做事。
  想讓鏡頭真的放開裝置，用鏡頭開關（關掉＝釋放裝置）。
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

- `start.bat` 只做三件事：找 Python（先 `py -3.12`，範圍 3.11～3.15）、建或修 `.venv`、呼叫
  `python -m gesture_toy --doctor --fix`。**不需要系統管理員**；沒有合適的 Python 時會**問你**（`choice`，Y／N）要不要執行
  `winget install -e --id Python.Python.3.12 --scope user`，只有按 Y 才裝，而且只裝給這個 Windows 使用者；
  `GESTURE_TOY_NONINTERACTIVE=1` 時一律不問、不裝。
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
- **打包好的 GestureToy.exe 完全不連網**：同一個檔案在建 exe 時用同樣的網址＋SHA-256 下載、帶在 `_internal\models\`；
  每次開鏡頭前照樣驗 SHA-256，對不上就退回上面的快取／下載流程（`gestures/model.py`、docs/build.md）。

## v0.4.0 各包（P0 留的位置：每一包只寫自己那一節）

v0.4.0 的每一包從自己的檔接進 runtime 與 server（`gesture_toy/hooks.py`、docs/plans/v040-contract.md）。路由只在自己的 `/api/<前綴>/` 底下、
一定要 token；**每一條都寫在那一包的 `ROUTES`（含為什麼安全）、也寫在下面自己那一節**（`tests/test_contract.py` 比對）。
規矩照舊：沒有任何收指令、網址、路徑來執行的端點；檔案路徑交給原生程式庫一律給 bytes 或用 `…W` 的 API（路徑可能有中文）。

### 手的狀態（P1，`gestures/presence.py`，`/api/presence/`）

沒有路由（`ROUTES` 是空的）：狀態只在 `/api/state` 的 `presence` 與 SSE 的 `presence` 事件，內容只有狀態與原因的代號
（沒有座標、沒有影像）。不能壞的（settings-redesign.md 11.9；`tests/test_presence.py` 每一格都檢查，docs/presence.md）：

- **回來絕不點**：對位的 0.4 秒內、帶著捏回來的、在畫面最邊上開始的捏一律不點、不進入、手勢盒不執行（放開再捏才算）。
- **暫停、關的時候絕不按著任何鍵**：進暫停的同一格空中滑鼠就放開、待送的點擊取消。唯一按著的情況是拖曳寬限（手在畫面中間跟丟，
  還算「接手中」）：最多 1.0 秒、從邊緣出去 0.3 秒、一次拖曳最長 30 秒——數字寫死、不給調。
- Esc、雙手張開、Ctrl+Alt+M、停止鈕永遠是完全關掉（空中滑鼠那一邊），presence 不會把它變成暫停。
- 讓位（你自己動了滑鼠）只拿游標位置跟我們送的比，**不裝鍵盤、滑鼠鉤子**；位置、手掌大小的統計只在記憶體，不寫檔、不進 log。

### 系統與光圈（P3，`system.py`、`platform/overlay.py`，`/api/system/`）

**沒有路由**（狀態只放在 `/api/state` 的 `system`＝`{session, fullscreen}` 與 `system` 事件；沒有任何端點收座標、視窗、指令）。

- **前景視窗是隱私**：`last_foreground()` 的標題、路徑只在被問的時候讀（叫出啟動器之前、送快捷鍵之前），只放在記憶體
  （`system.py` 的 `foreground()`、`win32.py` 的最後一個不是我們的視窗），**不進 log、不寫檔、不放進 `/api/state`**；
  「沒送出」的訊息也不帶視窗的名字（`tests/test_system.py` 守著）。讀行程只開「查有限資訊」的權利（`PROCESS_QUERY_LIMITED_INFORMATION`、
  `TOKEN_QUERY`），不讀它的記憶體、不改它；權限等級只從 token 那一塊緩衝區裡讀（不碰任意的指標，`integrity_from_label`）。
- **鎖定、切換使用者、睡眠＝關鏡頭**（鎖著的電腦前面不該有鏡頭開著）、停空中滑鼠、**放開所有按著的鍵**；不給關。
  解鎖、喚醒只把鏡頭還原成鎖定前的樣子，空中滑鼠不會自己重開（要人再按一次）。
- **安全桌面**（UAC 的確認、Ctrl+Alt+Del）：手勢不執行、空中滑鼠拿不到手（自己暫停、放開按著的鍵）。全螢幕遊戲（`[presence] pause_in_games`）一樣。
- **系統管理員的視窗（UIPI）**：Windows 會默默丟掉送給權限較高的視窗的鍵與滑鼠，`SendInput` 不會說。我們**事先查**（權限等級比我們高、
  或打不開＝當成較高），快捷鍵的結果是「沒送出」（黃色）、不假裝成功；空中滑鼠的光圈變紅說「點不到」。**我們不繞過 UIPI**
  （不做 uiAccess、不要求用系統管理員執行）。
- **焦點**：`AllowSetForegroundWindow(ASFW_ANY)` 只在開網址、檔案之前叫（讓你開的那個程式到前面；我們自己不在前景時這一下什麼都不做）；
  還焦點給原本的視窗（`restore_foreground`）只在 handle 還在、而且還是同一個程式的視窗時。
- **光圈的視窗**：分層、滑鼠穿透（`WS_EX_TRANSPARENT`、`WM_NCHITTEST` 回 `HTTRANSPARENT`）、不拿焦點（`WS_EX_NOACTIVATE`、`MA_NOACTIVATE`）、
  不在工作列；它只畫，不收任何輸入。

### 內建工具組（P5，`kits.py`，`/api/kits/`）

- `GET /api/kits/list`：只讀。出貨的工具組（`config/kits/*.toml`，唯讀的資源）× 你的設定 `[kits]` 的樣子（開了哪幾組、收起的、
  接上的、改過的外觀、指到已經沒有的）。不收任何參數、不執行任何東西。
- 工具組的內容是**出貨的資料**，讀的時候過**同一個動作驗證器**（`packs.parse(kit=True)` 逐項過 `config._action`：argv 是 list、
  擋 shell 字串、網址 scheme、長度上限都一樣）。`kit.` 是保留的前綴，你的設定檔不能自己造一個 `kit.*` 動作。
- 你的設定只記 `[kits]`；`[kits.item."<id>"]` **只能改外觀**（`label`、`icon`、`color`、`hint`、`after_run`、`confirm`），
  不能改它送什麼鍵、跑什麼指令（驗證器擋；要改就「變成我自己的」＝複製成你自己的 `[[actions]]`）。
- 設定畫面的修改走核心的 `POST /api/settings/apply`（`kits_*` 這幾種 op，`hooks.settings_op` 登記）：**只改 tomlkit 文件、不寫別的檔、
  不執行**；寫檔前照樣過同一個驗證器、要版本、先備份。沒有新的執行端點（執行照樣只用 id：`POST /api/actions/{id}`）。
- **沒送出**（`ActionResult.skipped`）：有 `[kit.foreground]` 的組（瀏覽器）只在最前面是那幾個程式時送鍵；讀不到最前面是什麼也**不送**。
  給你看的原因只寫執行檔名（例如 `notepad`），**不寫視窗標題、路徑**（原因會進 log）。有後果的項目（`[kit] danger`：關分頁、關視窗、
  鎖定…）預設收起、從啟動器按要 3 秒內再按一次、兩次之間至少 2 秒；手勢觸發不再問（手勢本身就是確認）。
- 指到已經沒有的 `kit.*`（升級少一項、改名、那一組沒開）**不是錯誤**：改名的照工具組的改名表換、沒有的從這一次的設定拿掉
  （設定檔不動），設定畫面列出來讓你「拿掉」。只對 `kit.*` 寬鬆：其他指到沒有的 id 照樣整份拒絕。

### 四組用鍵的工具（P6，`config/kits/`、`kitsend.py`）

**沒有路由**（執行照樣只用 id：`POST /api/actions/{id}`）。

- 瀏覽器、視窗與桌面、截圖、編輯、簡報五組的內容是**出貨的資料**，過 P5 同一個驗證器；只有快捷鍵、一個網址（`shell:Screenshots`：
  Windows 的已知資料夾名，不是路徑）、兩個滑鼠側鍵。**沒有 `command`、沒有路徑**。預設開著的項目沒有一個會弄丟東西；
  關分頁、關視窗、關桌面、剪下預設收起、要確認（P5 的 `danger`）。沒有「鎖定電腦」：模擬 Win+L 沒有用，不放按了沒反應的。
- **鍵只送到你原本在用的那個視窗**：從啟動器按，先收起、等它不見、把焦點還給叫出之前的視窗（P3 的 `restore_foreground`：handle 還在、
  還是同一個程式才還）才送；**還不回去而且 GestureToy 自己還在最前面＝不送**（不把 Alt+F4、F5 送給自己；顯示桌面、截一塊這種
  Windows 殼層自己處理的鍵照送）。瀏覽器、簡報的鍵只送給
  `[kit.foreground]` 那幾個執行檔名（只比對執行檔名；原因只寫執行檔名，不寫標題、路徑）。
- **滑鼠側鍵**（`mouse.back`／`mouse.forward`）：只有這兩個內建動作會按側鍵（X1／X2，`platform/mouse.py`），你的設定檔不能造
  `type = "mouse"`；送到游標底下的視窗、游標底下是系統管理員的視窗＝不送（不繞過 UIPI）。

### 操作與按鍵（P10，`controls.py`，`/api/controls/`）

- `GET /api/controls/state`：只讀。「操作與按鍵」那一頁、小抄、全域快捷鍵註冊得怎樣，**從設定檔算**（不是第二份資料）；不寫檔、不執行。
- `POST /api/controls/check`：`{"ops": [...]}`（跟 `/api/settings/apply` 同一種修改）**只算不寫**：套在記憶體裡的設定副本上、
  過讀檔同一個驗證器（`config.parse`）、列出會撞到什麼（同一組鍵、同一個手勢、系統在用的手型…）。不寫檔、不註冊、不執行任何東西；
  真的存檔照舊走 `/api/settings/apply`（版本、先備份）。
- `POST /api/controls/retry`：沒有參數。照設定檔裡的按鍵重新註冊全域快捷鍵（別的程式放掉之後）；不收按鍵、不執行動作。
- 全域快捷鍵（`[hotkeys]`）按下去＝**用 id 執行**設定檔裡的那個動作（`Runtime.run_action`，跟按一顆球一樣）。設定畫面改快捷鍵只寫
  `[hotkeys]`（`controls_set_hotkey`：只改設定檔、同一個驗證器）。驗證器擋：同一組鍵兩格、沒有 Ctrl／Alt／Win 的打字鍵
  （會吃掉每個程式的打字）、Windows 保留的（Ctrl+Alt+Del、Win+L）、動作送的就是它自己的快捷鍵（會一直觸發自己）。
  註冊不了（別的程式先拿走了）不重試到成功、不搶：說一句中文、等人按「重試」。

### 新增工具的精靈（P8，`wizard.py`、`gestures/registry.py` 的 `recommend`，`/api/wizard/`）

精靈**沒有自己寫設定檔的路**：存檔照舊是核心的 `POST /api/settings/apply`（一批 ops：`put_action`＋放進球＋`set_bindings`，
同一個驗證器、要版本、先備份；任何一個不合格整批不寫），存之前問 P10 的 `POST /api/controls/check`（只算不寫）。
「試一次」不執行：那一步網頁告訴 server 開著的是練習場（`/api/ui/panel`，手勢只回報、不執行；「模擬一次」也一樣），沒存之前那個手勢也還沒綁。

- `GET /api/wizard/start`：只讀。常用的範本（`wizard.TEMPLATES`：按鍵一樣的動作已經有了就用那一個）、內建工具組的每一項、設定檔能不能寫。
  不收參數、不寫檔、不執行。
- `POST /api/wizard/plan`：`{"action": 草稿或動作 id, "hand": "any|left|right"}` **只算不寫**：草稿（網址、路徑、按鍵、指令）只拿來
  比對「已經有一樣的嗎」、取名字與 id、問 `registry.recommend` 推薦哪幾個手勢。只收認得的欄位、有長度上限；**不執行、不開、不讀那個路徑**。
- `GET /api/wizard/foreground`：只讀、不收參數。「加我剛剛在用的程式」：P3 記的叫出啟動器之前最前面的那個程式（沒有就問平台、
  不是我們自己的視窗），**只回執行檔的路徑與名字，不回視窗標題**（那是你正在看的文件名字）；不記錄、不寫檔、不進 log、不執行它。
  讀不到（系統管理員的視窗、商店的 app）就說「改用『選一個程式』」。選了之後跟手動選的一樣：只寫進設定檔（`type = "open"`）。
- `POST /api/wizard/tried`：`{"gesture": "pose.ok", "ok": true}`：試一次成了沒有 → `usage.json` 的 `gestures.<手勢>` 加一次
  （只有手勢 id 與次數；手勢名稱過 `registry` 的白名單、不收 `left.`／`right.`；`[privacy] usage = false` 時不記）。先寫 `.tmp` 再換過去。
- **有後果的動作只配要準備的手勢**（`registry.prep_problem`：要先張開手掌武裝、或要停 0.8 秒以上，而且誤觸風險不是高）：
  內建工具組標 `danger` 的、送 Alt+F4／Ctrl+W／Delete／Enter／Win+L 這類鍵的、貼上／復原／剪下。精靈不推薦、也不讓你選別的；
  靜態手勢可以「調成停 1 秒」（`set_gesture_params`，跟「操作與按鍵」的「鈍」同一個數字）。
- 拖進來、貼上（Ctrl+V）的網址或路徑**只填進精靈的輸入框**，人按下一步、完成才存；拖檔案拿不到完整路徑時退回「選檔案」（核心的選檔視窗）。

### 我的東西（P9，`myfiles.py`，`/api/myfiles/`）

「我的東西」把人選的檔**複製**進 `%APPDATA%\GestureToy\files\<動作 id>\`（不是安裝資料夾：升級會整個換掉；解除安裝預設保留，
`/DELETEUSERDATA` 或人按「是」才連 `files\` 一起刪），或「只連過去」（設定檔寫原本的路徑，跟以前一樣）。這是 GestureToy 第一個**讀任意檔案**的地方，所以：

- **路徑不從網頁請求來。** 選檔視窗（server 這邊開系統的視窗）或原生視窗的拖放只給網頁一張**一次性的票**（`secrets.token_urlsafe`、
  只在記憶體、5 分鐘、用一次就丟、綁用途：加進來／匯入）。複製、取代、匯入都只收票；**每一條路由只收寫明的欄位**，多一個（`path`、`source`…）就 422
  （`tests/test_myfiles.py::test_no_myfiles_route_accepts_a_path_from_the_request`）。路徑會**回給**網頁（顯示、「只連過去」要寫進設定檔），
  但網頁送回來的路徑一律不讀、不複製。
- **拖放**：WebView2 裡頁面的 JS 拿不到檔案的完整路徑；pywebview 在 Python 這一側從 WebView2 的 `CoreWebView2File` 拿到、放在 drop 事件的
  `pywebviewFullPath`。`myfiles.py` 在原生視窗載入時掛 DOM 的 `drop` 事件（每次頁面載入換掉舊的，不會掛兩次），拿到就換成票、送
  `myfiles` 事件（`op: dropped`）。瀏覽器外殼沒有這條路：拖檔案進來退回「選檔案」。
- **`@files/…` 的檢查只在 `myfiles.split_ref`**（設定檔的驗證器、`config.expand_path` 都叫它）：剛好兩段（資料夾＝動作 id 那一套字、
  不能用 `.` 結尾；檔名一定是 `safe_name` 洗過的樣子：沒有 `\ / : * ? " < > |`、控制字元、看不見的方向字元、結尾的點與空白、
  `CON` 之類的保留名，最多 120 字）、`..` 一律拒絕、解析後一定在 `files_dir()` 裡、不在 `.trash` 裡（跟圖示、備份同一套「解析後在資料夾裡」）。
  `:` 不收也擋掉了 NTFS 的資料流（`x.txt:stream`）。
- **複製只是複製**：Python 一塊一塊讀寫（不叫 shell、不解壓縮、不讀內容、不執行、不開），上限 2 GB（50 MB 以上先說、500 MB 以上預設改「只連過去」），
  複製前看剩多少空間，先寫 `.gt-part-*.tmp` 再改名（取消、失敗不留半個檔），可以取消。**加的時候絕不執行、不開**；要按了那一格才開（跟以前一樣只用 id）。
- **會執行的檔案**（`myfiles.EXEC_EXTS`：`.exe .bat .cmd .ps1 .lnk .vbs .js .msi .scr .com .hta .reg .url` 等）：預設「只連過去」；要複製，
  請求要帶 `exec_ok: true`（畫面上多勾一行「我知道這是一個程式，按了就會執行」），沒帶就 422、票不用掉。精靈裡從「選檔案」或拖放進來的程式，
  連「只連過去」也要先勾那一行才存（「選一個程式」本來就是在選程式，只提醒）。
- **下載標記（Mark-of-the-Web）一起帶過去**：原本的檔有 `Zone.Identifier` 資料流就原樣寫到暫存檔上再改名（`platform/motw.py`，Unicode 路徑）；
  從 .zip 匯入的檔蓋上 .zip 自己的標記。複製一份不會幫下載來的程式洗掉 SmartScreen 的警告。
- **拿掉不是馬上刪**：搬進 `files/.trash/<時間>-<亂數>/<資料夾>/<檔名>`，30 天後或按「清空」才刪；還原舊的備份、設定又指到它時自己搬回來。
  只搬沒有別的工具在用的檔；「清掉沒有工具在用的」只動 `files/<資料夾>/<檔名>` 這一層（資料夾名不合格的、你自己放的不碰）。
- **匯入的 .zip**：也是用票選的。任何一個項目跑出資料夾（`../`、絕對路徑、`\`、磁碟代號、`:`）**整包拒絕**；只認得 `actions.toml`、
  `files/<資料夾>/<檔名>`、`icons/<雜湊>.<副檔名>`、`gestures/<id>.json`，其他略過；每個檔名都洗過、目的地一定在 `files_dir()` 裡；
  實際解出來比宣告的大＝不收（zip bomb）；總大小超過 1 GB 要再確認、超過 4 GB 不收；會執行的檔預設不勾。設定的部分走 `settings.Store.apply_import`
  （同一個驗證器、要版本、先備份）；圖示過 `icons.IconStore.save`（看檔頭、SVG 白名單）；手勢過 `CustomGesture.from_json`、已經有的不蓋。
- **log 只寫動作 id**：不寫檔名、路徑（P11 的 Redactor 也會洗）。
- **假的選檔視窗**（`GESTURE_TOY_FAKE_PICK`，端到端測試用）**只在 dry-run** 有用：真的平台一律是系統的視窗。

路由（`myfiles.MyFilesExt.ROUTES`）：

- `GET /api/myfiles/state`：只讀。每一個開檔案的工具：複製的那一份在哪（`%APPDATA%` 縮寫）、多大、什麼時候複製的、從哪裡複製來的、找不找得到；
  總大小、沒有工具在用的、垃圾桶。不收參數、不寫檔、不執行。
- `POST /api/myfiles/pick`：`{"kind": "file|folder|program|import"}`。開系統的選檔視窗；選了＝回一張票＋檔名、大小、是不是程式、建議複製還是連過去。不讀內容、不開、不執行。
- `POST /api/myfiles/add`：`{"ticket", "id", "exec_ok"}`。用票複製進 `files/<id>/`（id 過動作 id 的正則、不能是保留的前綴；別的工具在用那個資料夾就加 `-2`），
  回 `@files/…`。**不寫設定檔**：設定照樣由網頁送核心的 `POST /api/settings/apply`（精靈的那一批 ops）。
- `POST /api/myfiles/cancel`：`{"id"}`。取消那個工具正在複製的檔。
- `POST /api/myfiles/replace`：`{"id", "ticket", "rev", "exec_ok"}`。換成新的版本：先看版本、用票複製、改那個動作的 `path`／`source`
  （`settings.Store.apply`：驗證器、版本、備份）、舊的進 `.trash`。
- `POST /api/myfiles/remove`：`{"id", "rev", "delete_copy"}`。拿掉這個工具（`settings.Store` 的 `delete_action`）；`delete_copy` 才把那一份搬進 `.trash`。
- `POST /api/myfiles/reveal`：`{}` 或 `{"id"}`。在檔案總管打開「我的東西」的資料夾或那個工具的檔所在的資料夾——位置從設定檔算、一定是資料夾，這條路不開檔案。
- `POST /api/myfiles/clean`、`POST /api/myfiles/trash/empty`：不收參數。沒有工具在用的搬進 `.trash`／清空 `.trash`（只動 `files/` 裡）。
- `GET /api/myfiles/export`：只讀。`actions.toml`＋用到的 `files/`＋用到的自己上傳的圖示＋自己錄的手勢打成 .zip（暫存資料夾，送完就刪）。
- `POST /api/myfiles/import/preview`：`{"ticket"}`（匯入用的票）。只看不寫：.zip 裡有什麼、設定會怎麼變。
- `POST /api/myfiles/import/apply`：`{"ticket", "rev", "files", "big_ok"}`。`files` 是 .zip 裡要解開的項目名——只能是那個 .zip 自己有的，對不上的略過；不是路徑。

### 紀錄與隱私（P11，`history.py`，`/api/history/`）

- `GET /api/history/list`：只讀。記憶體裡的紀錄（每一筆只有 id：動作 id、手勢 id、哪隻手、來源、結果、原因的代號）＋每個手勢
  「不是我要的」可以怎麼改（調鈍一點、只認一隻手、拿掉＝**一批設定的修改**，網頁照樣送核心的 `POST /api/settings/apply`：
  版本、先備份、同一個驗證器）。不收參數、不寫檔、不執行。
- `POST /api/history/remove`：`{"id": 整數}`——只收紀錄的編號，從記憶體與 `history.jsonl` 拿掉那一筆。不收路徑、不執行。
- `POST /api/history/clear`：不收任何參數（多一個欄位就 422）。清掉紀錄（記憶體與 `history.jsonl`）。
- `POST /api/history/purge`：「清除紀錄與 log」，不收任何參數。清紀錄、刪 `usage.json`、清空 GestureToy **自己的** log
  （只在本機狀態的 `logs/`、只動固定的檔名 `gesture-toy.log*`、`crash.txt`、`last-exit.txt`；開著的那一個在 handler 的鎖裡截成 0）。
- `POST /api/history/onboarding`：`{"op": open|step|done|skip|close, "step"?: 0～3}`——只收固定的字與小整數，寫 `onboarding.json`；
  導覽開著時手勢只顯示、不執行（`skip_reason` → `onboarding`；網頁不見 30 秒或 15 分鐘後自己解除）。
- **紀錄只有 id**：`[privacy] history = "session"`（預設）只在記憶體、結束就沒了，硬碟上**不留**（舊的 `history.jsonl` 一併刪掉）；
  `"keep"` 寫 `history.jsonl`（原子寫、UTF-8、最多 `history_size` 筆；多存一份當時的名字，給之後那個動作被刪掉時用）；
  `"off"` 什麼都不記（`tests/test_history.py`、A18：硬碟上 0 筆）。動作結果的那一句話只在記憶體，不寫檔。
  動作的 `no_history = true`：不進最近、事件紀錄、log。
- **log 永遠只寫 id**：`__main__` 的每一個 log handler（檔案、主控台）先過 `history.REDACTOR`——設定裡的名字、網址、路徑、
  指令的參數、自訂手勢的名字，以及任何長得像網址、`C:\…`／`\\server\…`／使用者資料夾的路徑，寫出去之前換成
  `‹名字›`、`‹網址›`、`‹路徑›`、`‹參數›`（只改 `%s` 帶進來的字與例外的內容）。`log_actions = false` 或 `history = "off"`：
  「做了什麼」的那幾行不寫，錯誤裡的動作 id 換成 `‹動作›`。媒體的標題、視窗標題本來就不進 log（P3、P7 那兩節）。
- `[lock]`、動作的 `locked`：0.4.0 **只留位置**（讀得進來、沒有作用），密碼鎖是 0.5（v040-experience.md 8.2）。

### 空中滑鼠的「更多」環、中鍵、黏鍵、兩手縮放（S-B，`lab/more.py`；沒有路由）

建在 P2 的延後按下上：捏住不動的時候什麼鍵都還沒按，所以「捏住不動 0.6 秒」可以安全地叫環。數字寫死、不給調（`lab/more.py` 開頭）。

- **環上選的鍵只在凍住的那一點送**（捏之前游標的位置），跟一般的點擊同一套：等 0.1 秒、手不見就取消、群與群之間的間隔、
  3 秒 6 次的爆量上限、按下前問系統管理員的視窗。原地放開、往下、3 秒沒選＝取消（0 個事件）；手已經在動的那一下不開環（照樣是拖）。
- **鍵盤**：只有環開著的那幾秒把 ↑ ↓ ← → Enter 註冊成全域快捷鍵（游標在別的程式上，鍵盤本來送不到我們），環收起來、空中滑鼠停了
  就放掉；註冊不了的鍵就用手選。Esc 照舊是「停」。**HTTP 沒有選格的端點**：網頁只畫（`air_mouse` 事件帶著環與黏鍵）。
- **黏鍵（Ctrl／Shift）不是一直按著的鍵**：點的時候跟點擊**一次 SendInput 送完**（按下修飾鍵、點、一下沒有指派的鍵、放開修飾鍵——
  單按 Shift 不會切換輸入法的中英）；拖的時候跟拖曳一起按、放開拖曳時一起放開（每一條放開拖曳的路都經過 `AirMouse._drag_up`）。
  一次的 5 秒沒點、鎖住的 30 秒沒點、任何暫停、離開、讓位、點太快、停＝放掉。只有 Ctrl、Shift（Alt、Win 會叫出選單、開始畫面）。
  捲動不帶黏鍵（Ctrl＋捲動＝縮放，會嚇到）。
- **中鍵拖**跟左鍵拖同一套：死區、30 秒上限、P1 的拖曳寬限（追蹤閃一下按著最多 1 秒、從邊緣出去、Esc 馬上放開），放開的是中鍵。
  選了「下一下拖用中鍵」卻只點一下＝什麼都不送（寧可漏）。
- **兩手縮放**：Ctrl＋滾輪也是一次送完；每 10% 一格、最多每 0.1 秒一格、最多欠兩格；送給游標底下的視窗（Windows 的預設），
  游標底下是系統管理員的視窗＝不送。另一隻手要過 presence 的規則（對好位、不在忙、不在講話、不是遠的手），兩隻手的捏要差不多
  同時開始（0.6 秒內）、開始時是慢的、捏住停 0.25 秒才開始；縮放的時候兩隻手的手勢都不觸發、游標不動。
- **拇指碰無名指＝中鍵**（進階、預設關）：`middle_click = "ring_pinch"` 而且校正量過（`ring_pinch_ok`，P12 寫）才有；
  無名指要贏得明顯（食指、中指都 > 0.55 而且 > 1.5 倍），不然什麼都不送（中指 ↔ 無名指認錯＝右鍵 ↔ 中鍵，在分頁上會關掉分頁）。
- 測試：`tests/test_more.py`（環的開／選／取消、鍵盤、黏鍵的順序與到期、中鍵拖的寬限、縮放的開關與速率、講話不縮放、日常動作 0 個修飾鍵、
  S-B 全開時 1000 次食指捏 0 個中鍵）。**還沒在 Windows、真的鏡頭上驗過**：SendInput 的修飾鍵＋點擊、中文輸入法下的 Shift＋點、
  環的方向分不分得出來、縮放的手勢會不會被當成講話。

### 校正與教學（P12，`lab/calibrate.py`，`/api/calibrate/`）

校正**只寫設定檔**（`settings.Store.apply`：同一個驗證器、要版本、先備份），而且寫進去的數字**只從 server 自己量到的來**——
請求裡只有步驟的名字與「哪隻手」，沒有任何數字、路徑、指令。錄的時候鏡頭執行緒只在記憶體裡留每一格手的幾個數字
（手掌中心、錨點、手掌大小、拇指到食指的距離），**沒有影像**、不寫檔、不進 log；算完就丟。教學只在 GestureToy 自己的視窗上真的點。

- `GET /api/calibrate/state`：只讀。現在設定裡校正管的那幾個值、這一次量到的結果（數字）、教學開著沒有。不收參數、不寫檔、不執行。
- `POST /api/calibrate/record`：`{"step": "region|keyboard|still|pinch|face", "hand"?: "left|right"}`——只收固定的字。開始錄那一步
  （秒數寫死在 `RECORD`），鏡頭關著回 409。不寫檔、不執行。
- `POST /api/calibrate/cancel`：不收參數（多一個欄位就 422）。不錄了。
- `POST /api/calibrate/apply`：`{"rev": "…", "steps": [固定的步驟名], "hand"?: "left|right"}`。把這一次**量到的**那幾步寫進設定檔
  （`[presence] main_hand`、`keyboard_line`、`face_zone`、`palm`；`[air_mouse] margin_x`、`margin_y`、`speed`、`min_cutoff`；
  `[gestures] pinch_on`、`pinch_off`）。版本不對 409、驗證器不收 422，跟設定畫面一樣；不執行任何東西。
- `POST /api/calibrate/reset`：`{"rev": "…"}`。拿掉上面那幾個鍵（回到預設；`speed` 寫回「中」）。同一個驗證器、要版本、先備份。
- `POST /api/calibrate/tutorial`：`{"on": true|false}`（網頁每 10 秒說一次「還開著」）。**教學開著時空中滑鼠只在 GestureToy 自己的
  視窗上按下、捲動**：按下前看游標是不是在 `runtime.WINDOW_TITLE` 那個視窗的方框裡、而且那個視窗在最前面（讀不到＝不是），
  不是就**不送**（游標照樣動），網頁說「這一下在視窗外面」。放開一定送（我們按下的、或開始之前就按著的），教學收掉時按著的一律放開；
  30 秒沒說「還開著」或開了 15 分鐘就自己收掉。這條路只會讓空中滑鼠**點得更少**：不收座標、不開空中滑鼠、不執行。

## 其他

- **Windows 的 UIPI**：模擬按鍵送不到「以系統管理員身分執行」的視窗，這是 Windows 的保護，我們不繞過它。
  GestureToy 自己也不需要、不應該用系統管理員身分執行。
- **把視窗拉到前景**：用「按一下 Alt（中間夾一個沒有指派的鍵）」解除 Windows 的前景鎖，這是 Windows 文件
  （`LockSetForegroundWindow`）明講的機制，不是漏洞利用；只對我們自己的啟動器視窗做。
- **log**：`var/logs/gesture-toy.log`（UTF-8、最多 3 個 1 MB 的檔）。記錄執行了哪個動作 id，不記 token、不記影像。
- **這個 repo** 不放任何個人資料；範例一律虛構（`C:/work/sandbox-app`、公開網站）。`test_no_personal_data_in_repo` 守著。

回報安全問題：請開一個私人的 GitHub security advisory，不要開公開 issue。
