# v0.4.1：要不要 refactor（2026-12-23 盤點）

擁有者：「為了減少錯誤感覺加了很多 slop code……我覺得好爛」。這份是盤點的結果與建議；數字是 `gesture_toy/`（87 個 .py、33.8k 行）
＋ `gesture_toy/web/`（19 個 .js 13.1k 行、13 個 .css 3.3k 行）在 v0.4.0 收尾時掃出來的。

## 結論（先講）

**卡不是架構造成的，是畫面**（docs/research.md「畫面的效能」，已經修了）。Python 每一格 0.1 ms、事件一秒 19 筆，都不是問題。
所以 refactor **不是為了速度，是為了之後改得動**。建議：

- **現在（0.4.0 之前）不做大的。** 下面 R1～R3 都動到 15 個 agent 各自擁有的檔與 2265 個測試，釋出前做風險大於好處。
- **0.4.1 做 R1、R2**（各半天到一天，機械式、測試守得住），**R3 看一週試用後還要不要加功能再決定**。
- **R4～R6 不做**，除非撞到寫在那一條的條件。

## 這一輪已經做掉的（機械式、測試全過）

| 做了什麼 | 少幾行 |
|---|---|
| 42 個 `getattr(rt／cfg, "一定有的屬性", 預設)` 換成直接讀（`controls.py` 10、`myfiles.py` 11、`history.py` 4、`system.py` 4…） | 0（變短、變老實） |
| 沒人叫的函式：`poses.classify_once`、`hands.palm_distance`、`navigator.events_public`、`synth.shift_time`／`pan`、`realistic.iter_names`、`media.controller.publish_now`、`media.fake.set_current` | −41 |
| 一模一樣的 `min_jerk`（`lab/cursorlab.py` 抄 `library/realistic.py`） | −5 |
| CSS：18 個 `backdrop-filter`、`will-change`、live 值的 transition | −30 左右 |

## 盤點：slop 在哪裡

| 種類 | 數量 | 例子（檔:行） | 能拿掉多少 | 風險 |
|---|---|---|---|---|
| `getattr(x, "y", 預設)` 蓋住契約 | 221 → 179 | `gestures/presence.py:916 getattr(rt, "handoff", None)`（註解自己寫「測試的假物件」）、`:870 getattr(getattr(self.rt, "detector", None), "veto", None)`、`kitsend.py:49 getattr(rt, "ext", None)`、`lab/more.py:84 getattr(cfg, "middle_click", …)`、`lab/calibrate.py`（23 個） | 再 60～80 個（約 −60 行，另外每一個後面的 `if x is not None` 分支） | 中：剩下的多半是**為了測試的假 runtime／假 ui**（`tests/test_actions.py` 的 `FakeUi` 沒有 `ext`）——要先給測試一個共用的假物件（R2） |
| `except Exception` | 135（其中 33 個吞掉只 `pass`／`debug`／`return`） | `shell/webview.py:253`（邊緣偵測一圈失敗只記 debug）、`platform/media_smtc.py`（5 個）、`kitsend.py`（4 個）、`gestures/presence.py`（4 個） | 15～20 個（約 −50 行） | 中：平台層（Win32、WinRT、pywebview）那一半是該有的（別人的程式庫會丟任何東西）；純 Python 之間互叫的那一半（presence → runtime、kitsend → system）是 slop |
| 重複的小工具 | 6 組 | `_clamp01`：`lab/air_mouse.py:224`、`platform/mouse.py:175`、`library/geometry.py:56`；`_utf8_stdio`：`__main__.py:40`、`library/__main__.py:74`；`_keyset`／`_set`、`_catalog`：`controls.py:85`／`969` 與 `wizard.py:77`／`379`；`_dist`／`dist2`：`landmarks.py:42`、`library/tracking.py:84`；`_env`：`paths.py:47`、`platform/browsers.py:42` | −30 行 | 低（但好處也小；`doctor.frozen` 是故意的：只准用標準庫） |
| 沒人用的程式 | 清掉 8 個函式之後：文件上寫著的 API 2 個（`engine.reload_custom`、`set_overrides`，沒人叫）、只有測試在叫的 11 個（64 行，多半是 `synth` 的測試工具） | `gestures/library/engine.py:143`、`:194`；`kits.py:429 set_catalog`、`history.py:92 usage_allowed`、`config.py:316 bound_gestures` | −30 行 | 低 |
| 同一件事兩個答案 | 3 處 | **兩套偵測器**：`gestures/detector.py`＋`hands.py`（只給畫面）與 `gestures/library/`（真的觸發）每一格各算一次武裝與滑動（CLAUDE.md 已經寫明是故意的，可是每一格兩倍的工作、兩份要對齊的規則）；**畫面的狀態**：`app.js` 的 `S.det`／`S.presence`／`S.air`／`visualState()` 與 `nav.js` 的 `GTIndicator` 各自決定顏色；**誰拿手**：`handoff.role`、`presence._context` 的舊條件（沒有 handoff 的那一支 else）、`runtime.nav_possible` | 見 R3 | 高 |
| 註解／docstring 太長 | docstring 2933 行＋註解 704 行（≈ 11%） | 多半是「為什麼」（哪一次擁有者回報、量到什麼），不是重複程式——**不建議砍**；真的重複的是模組開頭把 CLAUDE.md 再抄一次的那幾段（`controls.py:1-30`、`lab/air_mouse.py:1-48`） | −150 行 | 低 |
| 舊名字／相容層 | `registry` 的舊手勢名、`NAV_RETIRED`、`AIR_OBSOLETE`、`paths` 搬舊的 `config/actions.toml`、`_frame()` 收 `None`／單一 `HandFrame` | `runtime.py:674-677`、`config.py:590`、`:616` | −40 行 | 中：使用者 0.3.0 的設定檔還在用舊名字——**0.5 之前不要拿** |

合計：安全拿得掉的大約 **300～400 行（1%）**。這個 codebase 的問題不是「廢碼很多」，是下面這三件。

## 真正的結構問題（排名）

### R1　網頁：19 支 JS 各自決定什麼時候畫（半天，風險低）——0.4.1 做

現在 `app.js` 的 `frame()` 已經是唯一的節拍（最多 20 fps、沒事時睡覺），可是 `render()` 還是「每一格把每一包的 `frame()` 都叫一次，
各自比較、各自寫 DOM」。這一輪只修了量到最貴的（`practice.js`、`orbs.js`）。該做的：
`core` 給一個 `core.put(node, {text, data, style, hidden})`（先比較再寫，現在 `orbs.js:130 setData`、`practice.js` 的 `setD／setS／setH`、
`nav.js` 各有一套），每一包的 `frame()` 改成「訂閱它要的那幾種事件」而不是每一格問。`settings.js`（1886 行）、`orbs.js`（1472 行）、
`wizard.js`（1184 行）不用拆——沒有 build step，拆檔只是多幾個 `<script>`（現在已經 19 個），除非兩個人要同時改同一支。

### R2　`Runtime` 是 god object，各包用 `getattr` 摸它（一天，風險中）——0.4.1 做

`runtime.py` 1254 行、`Runtime` 84 個方法：設定、鏡頭、每一格、用手選、空中滑鼠、視窗、快捷鍵、錄手勢、擴充組。`hooks.Extension`
本來是為了不讓各包摸 runtime 內部，可是各包還是直接讀 `rt.air`、`rt.detector`、`rt.handoff`、`rt.shell`、`rt._det_lock`（`presence.py:865`），
而且因為測試各自做假的 runtime，才長出 179 個 `getattr(…, None)`。該做的（不是重寫）：

1. `hooks.py` 加一個 `RuntimeView` Protocol：各包**准讀的**那十幾個屬性寫明（`config`、`hub`、`platform`、`air`、`handoff`、`detector`、`engine`、`locked`、`panel_shown()`…）。
2. `tests/conftest.py` 給一個符合它的 `FakeRuntime`，各測試自己做的假物件換掉。
3. 然後 `getattr(rt, …)` 才能一個一個拿掉（機械式；這一輪拿掉的 42 個是「連假物件都有」的那些）。
4. `_frame()`／`_hands_ui()`（合起來 200 行、圈複雜度最高的地方）搬到 `gestures/pipeline.py` 的一個類別，`Runtime` 只留接線。

### R3　兩套偵測器（兩到三天，風險高）——試用一週後再決定

`HandTracker`（畫面用）與 `GestureEngine`（觸發用）每一格各跑一次，靠 `strokes.SwipeJudge` 共用裁判才沒有分歧。合成一套可以少 ~600 行、
每一格少 0.03 ms（不是為了速度），可是 `test_detector.py`、`test_library_*.py`、`test_swipe_realism.py` 的數字都要重量。
**只有在還要繼續加手勢時才值得**；如果試用結論是「手勢夠了」，就留著。

### 不做（除非…）

- **R4　拆 `config.py`（1249 行）**：長，但是一條直線（一節一個函式），驗證規則只准在這裡是安全規矩。除非加第三種設定來源，不動。
- **R5　`e2e.cjs` 3592 行一支**：慢（4 分鐘）但是抓得到東西（這一輪抓到一個）。除非要平行跑，不拆。
- **R6　換前端框架／加 build step**：CLAUDE.md 明文不准，也不是卡的原因——卡的是 CSS 與 60 fps 的迴圈，兩個都修了。

## 怎麼不再長回來

- 畫面：`tests/test_web_lean.py`（不准模糊、不准沒登記的無限動畫、節拍只有一個）＋釋出前跑一次 `node tools/page_perf.cjs`，數字貼進 docs/research.md。
- Python：新的 `getattr(rt, "…", 預設)` 要寫理由（哪個假物件沒有它）；R2 做完之後加一條 `test_rules.py` 的掃描。
- 多個 agent 同時做的時候：契約（`docs/plans/v040-contract.md`）要多一節「每一格的預算」——誰可以掛在 `frame()`／`on_frame` 上、要先比較再寫。
