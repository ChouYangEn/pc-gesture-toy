# v0.4.0 的契約（P0）：十幾包同時開工的共同約定

> 2026-12-23。P0 的產出：[v040-experience.md](v040-experience.md) §11 的 14 包（＋S-A、S-B）可以同時做，而且**不改同一個檔**。
> 這份寫的是「已經在程式裡的東西」：事件名、平台層的方法、設定的空殼、掛載點、誰擁有哪個檔。`tests/test_contract.py` 釘住它。
> **改這份＝改契約**：先改這裡、改測試，跟會受影響的那幾包說。

目錄：[1 規矩](#1-每一包都要守的規矩) · [2 掛載點](#2-掛載點每一包從自己的檔接進來) · [3 事件](#3-事件) ·
[4 平台層](#4-平台層) · [5 設定](#5-設定的空殼) · [6 檔案的位置](#6-檔案的位置) · [7 決定](#7-p0-做的決定計畫書沒寫或寫得不一樣的) ·
[8 誰擁有哪個檔](#8-誰擁有哪個檔) · [9 波次](#9-波次與基準)

---

## 1. 每一包都要守的規矩

CLAUDE.md 的規矩全部照舊，另外：

1. **只改自己擁有的檔**（第 8 節）。共用的五個檔（`runtime.py`、`server.py`、`web/settings.js`、`web/app.js`、`web/index.html`）
   P0 已經開好掛載點：**各包不用改它們**。真的需要改共用檔＝契約不夠，先回來改這份。
2. **路徑可能有中文**（v0.3.0 的 Windows CI 抓到的）：**檔案交給原生程式庫一律給 bytes／buffer、或用 `…W` 的 API，不給路徑**。
   MediaPipe 的模型走 `camera.base_options`（`model_asset_buffer`；`test_rules.py` 擋 `model_asset_path`）；
   捷徑用 `IShellLinkW`／`Shell.Application`；之後的 Core Audio（P7）、光圈的視窗（P3）、UI Automation、選檔（P9）都一樣：
   字串一律 Unicode（`ctypes.c_wchar_p`、`…W` 結尾的函式），不經過 ANSI。細節：docs/build.md「路徑裡有中文」。
3. **沒有任何收指令、網址、路徑來執行的端點**。每一條新路由寫在自己那一包的 `ROUTES`（含「為什麼安全」），
   在 `docs/security.md` 自己那一節寫一行（第 2.2 節；測試會比對）。
4. 事件名只用 `events.EVENTS` 登記的（第 3 節）；新的事件名＝改契約。
5. 網頁：設定檔、別的程式來的字一律 `textContent`；`innerHTML` 只放 `icons.js` 的 SVG（`test_web.py` 掃）。主控台零錯誤（e2e）。
6. 平台相關的東西只在 `gesture_toy/platform/`；`win32.py` 在 Linux 上要 import 得起來。
7. 一包的 bug 不能拖垮別包：runtime／網頁叫掛載點時都包了 try（記一次 log／`console.error`），但**別靠它**——
   e2e 把 `console.error` 算失敗，`hooks.Registry` 把例外記進 log。

## 2. 掛載點：每一包從自己的檔接進來

### 2.1 runtime（`gesture_toy/hooks.py`）

`hooks.EXTENSIONS`：每一包一行（名字、模組、路由前綴、負責的包）。**P0 已經寫好每一行、模組先是空殼**（`make(rt)` 回傳一個什麼都不做的
`hooks.Extension`）：各包只改自己的模組。

| 名字（`/api/state` 的 key） | 模組 | 路由前綴 | 包 |
|---|---|---|---|
| `presence` | `gesture_toy/gestures/presence.py` | `/api/presence/` | P1 |
| `system` | `gesture_toy/system.py` | `/api/system/` | P3 |
| `kits` | `gesture_toy/kits.py` | `/api/kits/` | P5 |
| `controls` | `gesture_toy/controls.py` | `/api/controls/` | P10 |
| `myfiles` | `gesture_toy/myfiles.py` | `/api/myfiles/` | P9 |
| `history` | `gesture_toy/history.py` | `/api/history/` | P11 |
| `calibrate` | `gesture_toy/lab/calibrate.py` | `/api/calibrate/` | P12 |
| `wizard` | `gesture_toy/wizard.py` | `/api/wizard/` | P8（P8 加的一行：精靈的範本、推薦的手勢要從 server 算，只讀／只算） |

`hooks.Extension` 的方法（全部可選；只覆寫要用的——沒覆寫的每一格不花時間）。runtime、server 已經在這些地方叫：

| 方法 | 什麼時候 | 哪條執行緒 | 誰會用 |
|---|---|---|---|
| `start()` | `Runtime.start` 最後 | server | P3（`listen_session`）、P10（註冊全域快捷鍵） |
| `shutdown()` | `Runtime.shutdown` 一開始（空中滑鼠、鏡頭關之前） | server | 放開按著的鍵、停自己的執行緒 |
| `on_config(new, old)` | 設定套用完、推 `config` 事件之前 | 任何（拿著設定的鎖） | P10、P1 |
| `poll(now)` | server 的監看迴圈，每秒一次（自己控制頻率） | threadpool | P3（全螢幕）、P11 |
| `public()` | `/api/state`、SSE 的 `hello`：放在最上層，key＝名字；回 None＝不放 | 任何 | 全部 |
| `routes(router, kit)` | `create_app`：`APIRouter(prefix=/api/<前綴>)`，一定要 token；`kit`＝`json`、`threadpool`、`HTTPException`、`JSONResponse` | — | P9、P10、P11、P12 |
| `on_frame(t, hands, visible)` | 鏡頭每一格：手勢庫與畫面都算完、**不拿著** `_det_lock`；`hands`＝`{left｜right: HandFrame}` | 鏡頭 | P1 |
| `filter_samples(t, samples)` | 用手選、空中滑鼠拿到每隻手之前；回傳要給它們的（拿掉手在忙、暫停的手） | 鏡頭 | P1 |
| `skip_reason(action_id, source, hand)` | 手勢觸發、核心的原因（練習場、設定、手勢鎖）之後；回一個 code＝不執行，人話寫在自己的 `SKIP_WHY` | 鏡頭／server | P1（手在忙）、P3（`game`、`elevated`、`session`） |
| `before_action(action, source)` | 動作執行之前；回一句話＝**沒送出**（`ActionResult.skipped`） | action | P5／P6（最前面不是瀏覽器）、P3（系統管理員） |
| `after_action(result, source)` | 動作做完（成功、失敗、沒送出都會） | action | P5（after_run：收起）、P11（紀錄、使用次數） |
| `on_ui(op, source)` | `ui_show`／`ui_hide` 的一開始（還沒搶焦點、還沒收起） | 任何 | P3（記下 `last_foreground`）、S-A |

規則：`Registry.first`（`skip_reason`、`before_action`）照 `hooks.EXTENSIONS` 的順序、第一個不是 None 的贏；`filter_samples` 一包一包往下傳。
執行緒：`on_frame`、`filter_samples` 在鏡頭執行緒，**要快**（鏡頭 30 fps、整條 Python 管線的預算見 `test_perf_budget.py`），不准做 I/O、不准叫平台層會卡住的方法。

### 2.2 server 的路由

- 每一包的路由只在自己的 `/api/<前綴>/` 底下（前綴是表給的，不是自己寫的）、一定要 token、POST 一律 JSON（守門員 middleware 照舊）。
- 宣告：`ROUTES = ((("GET",), "/state", "為什麼安全"), …)`（相對前綴）。`tests/test_server.py::test_there_is_no_arbitrary_command_endpoint`
  的白名單＝核心的那張＋每一包的 `ROUTES`；`tests/test_contract.py` 比對真的掛上去的、檢查 `docs/security.md` 有寫每一條。
- 加路由不用改 `test_server.py` 的表（那是核心的）；改自己的 `ROUTES`＋自己在 security.md 的那一節。

### 2.3 設定畫面的寫入（`hooks.SETTINGS_OPS`）

`settings.apply_ops` 先認核心的修改（`put_action`、`delete_action`、`set_launcher`、`set_items`、`set_bindings`、`set_gesture_params`、
`set_section`），再查 `hooks.SETTINGS_OPS`。各包在自己的模組用 `@hooks.settings_op("kits_hide")` 登記 `fn(doc, op)`：**只改 tomlkit 文件**，
不寫檔、不執行；寫檔前照樣過同一個驗證器（`config.parse`）、要版本、先備份。名字不能跟核心的撞（撞了 import 時就丟）。
簡單的 key＝value 不用登記：`set_section` 已經收 `launcher`（`items` 以外）、`presence`、`hotkeys`、`privacy`、`lock`、`quick`，
P7 加了 `media`（`[media]` 本來就是 key＝value，設定畫面「媒體與聲音」用它）。

### 2.4 網頁（`window.GTParts`）

每一包一個 JS（＋一個 CSS），P0 已經放好空殼、`index.html` 的 `<script>`／`<link>` 也寫好了（順序：`media.js` 之後、`app.js` 之前）：

| 檔 | 包 | 檔 | 包 |
|---|---|---|---|
| `kits.js`、`kits.css` | P5 | `onboarding.js`、`log.js`、`help.js`、`guide.css` | P11 |
| `controls.js`、`controls.css` | P10 | `calibrate.js`、`calibrate.css` | P12 |
| `wizard.js`、`wizard.css` | P8 | （P4 改 `orbs.js`、`nav.js`、`*.css`；P7 改 `media.js`、`media.css`） | |
| `myfiles.js`、`myfiles.css` | P9 | | |

```js
(window.GTParts = window.GTParts || []).push({
  name: 'kits',
  make(core) { return { /* 下面這些都可選 */ }; },
});
```

| 方法 | 誰叫、什麼時候 |
|---|---|
| `applyState(st)` | `app.js`：拿到整份狀態（開機、重新連上） |
| `onEvent(ev)` | `app.js` 的 `handle()`：**每一個事件**都給，自己挑 `ev.type` |
| `frame(now)` | 每一個 animation frame |
| `onKey(e)` | 鍵盤：對話框之後、抽屜／設定／練習場／版面之前；回 `true`＝這一下是我的 |
| `settings(h)` | 設定畫面第一次打開時（`h`＝跟 `lab.js` 一樣的小零件），回 `{links, views, homeTop(el), menuTop(menu, el), editExtra(v, el), onEvent, frame}` |
| `stackHead(menu, el)` | `orbs.js` 畫一疊時：標題下面（媒體卡片的同一個位置） |
| `stackFoot(menu, el)` | `orbs.js` 畫一疊時：選項下面的 `#o-stack-foot`（**不在** ↑ ↓／捏住選的順序裡；要能選的跟 `orbs.js` 的主人說） |
| `panel()` | `app.js` 的 `currentPanel()`（P8 加的）：疊在最上面的一包現在算哪一種大畫面——回 `'settings'`＝手勢只顯示、不執行、外殼不自動收；`'practice'`＝全部手勢都評估、只回報（精靈的「試一次」）；空的＝沒有。開、關、換的時候叫 `core.syncPanel()` |
| `controlsTools(el)`、`sheetFoot(el, close)`、`searchEmpty(q, hits)` | `controls.js`（P10 的檔，P8 加的幾行）：「操作與按鍵」最上面那一排工具、小抄最下面（`close()`＝關小抄）、打字搜尋**沒找到**時（往 `hits` 推 `{kind, label, sub, icon, run}`，Enter／點了叫 `run()`）。精靈開著時 body 有 `has-wizard`（`controls.js` 的打字搜尋、小抄不搶鍵） |
| `openWizard(opts)`、`wizardPick(kind, done)`、`wizardFile(ctx)`、`wizardSave(ctx)` | `wizard.js`（P8）：別包打開精靈（`core.parts.call('openWizard', {dest, kind, text, action})`）；選檔案、程式那一下（`claim`：回 true＝自己選，之後 `done({path, source, label})`）；第 2 步、草稿是檔案時（P9 放「複製一份到我的東西」：`ctx.box`、`ctx.draft`、`ctx.set({path, source, label})`）；存檔之前（`{draft, ops, id}`，可以回 Promise、丟例外＝不存） |
| `feedList(ol, n)`（claim） | `orbs.js` 畫「最近」（首頁的 `#o-feed`、狀態那一疊的 `#o-panel-feed`）之前；回 `true`＝這一包畫了（P11 `log.js`：紀錄的單一來源、刪一筆、清除、不顯示） |
| `quietAction(ev)`（claim） | `app.js` 的 `onAction` 說一聲之前；回 `true`＝這一包接手（P11：`no_history` 的工具提示不說名字、不進紀錄） |

- `core.parts.call(name, …)`、`core.parts.claim(name, …)`、`core.parts.list()`；自己的畫面（精靈、導覽、小抄、校正）放在 `core.layer()`
  ＝`#parts-layer`：z-index 44，設定（40）、練習場（41）、疊在上面的抽屜（42）之上，空中滑鼠的橫幅（45）、toast（55）、對話框（60）之下；
  它本身不擋滑鼠，放進去的元素自己決定。
- `settings.js` 的 `asAction` 會帶著草稿裡的 `after_run`、`no_history`、`locked`（`open` 另帶 `source`）：`editExtra` 改 `v.draft` 就好。
- `presence`、`system` 事件核心已經存在 `S.presence`、`S.system`，也轉給 `nav.js` 與版面的 `onEvent`（P4 用）。
- 0.3.0 的 `window.GTSettingsExtra`（`lab.js` → `perf.js` → `packs.js` 一個包一個）照舊；v0.4.0 的新檔一律用 `GTParts`。

## 3. 事件

`events.EVENTS` 是 SSE 事件名的唯一一張表（`tests/test_contract.py` 掃 `gesture_toy` 裡每一個 `"type": "…"`、`app.js` 的每一個 `case`）。

| 事件 | 誰送 | 欄位（P0 定的；負責的包可以**加**欄位，改名、拿掉＝改契約） |
|---|---|---|
| `presence` | P1 | `state`（`off`｜`engaged`｜`paused`）、`mode`（`""`｜`nav`｜`mouse`｜`scroll`）、`hand`（`left`｜`right`｜null）、`occupied`（bool：手在忙）、`edge`（`""`｜`left`｜`right`｜`top`｜`bottom`）、`reason` |
| `system` | P3 | `session`（`active`｜`locked`｜`asleep`）、`fullscreen`（`none`｜`video`｜`game`）、`reason` |
| `history` | P11 | `op`（`add`｜`remove`｜`clear`）、`entry`（`add`：時間、手勢、動作 id、結果、原因——**沒有**名字以外的內容）、`id`（`remove`） |

`history` 的 `entry`（P11 定）：`id`（紀錄的編號）、`t`、`kind`（`action`｜`gesture`｜`miss`）、`action`、`type`、`gesture`、`hand`、`source`、
`result`（`ok`｜`err`｜`skipped`｜`ran`｜`suppressed`｜`unbound`｜`missed`）、`reason`（代號）、`why`（手勢沒執行的人話＝`SKIP_WHY`）、
`label`（只有 `keep` 才有字）、`message`（動作結果的那一句話，跟 `action` 事件同一句；**只在記憶體**，不寫檔、不進 log）。
同一個行程裡要看每一個事件的（P11 的紀錄）用 `EventHub.listen(fn)`：`publish` 之後在呼叫的那條執行緒上同步叫，要快、不做 I/O
（P11 加的掛載點；契約外，報告裡寫明）。
| `myfiles` | P9 | `op`（`progress`｜`done`｜`error`；P9 加的：`missing`＝`ids` 找不到檔案的動作、`dropped`＝原生視窗拖進來的檔換成的票＋檔名、大小）、`id`（動作 id）、`done`／`total`（位元組）、`message`、`code` |
| `quick` | 快選環（S） | `op`（`open`｜`dir`｜`close`）、`dir`（`QUICK_SLOTS` 之一）、`hand` |

既有的事件多的欄位：`action` 多一個 `skipped`（bool；**沒送出**，見 4.3）與 `confirm`（秒數：沒送出、要再按一次；整合時加的，見 4.3）；`gesture` 的 `suppressed`／`why` 也收各包的 code（`hooks.Extension.SKIP_WHY`）。
`/api/state` 最上層多每一包的 `public()`（`presence`、`system` 現在就有：空殼回「關」與「active／none」）。

## 4. 平台層

### 4.1 `Platform`（`platform/base.py`：預設＝不支援；`platform/dryrun.py`：假的、測試改得到）

| 方法 | 回傳 | 預設 | dry-run | Windows（誰做） |
|---|---|---|---|---|
| `last_foreground()` | `Foreground`（`exe`、`title`、`path`、`elevated`、`handle`）｜None | None | `self.foreground`（記事本） | P3 |
| `restore_foreground(fg)` | bool | False | 記一筆、換掉 `foreground` | P3（S-A 用） |
| `show_without_focus(title)` | bool | False | 記一筆 | P3（3.3） |
| `elevated_at(x, y)` | bool｜None | None | `self.elevated` | P3（P2 按下前問） |
| `fullscreen_state()` | `FULLSCREEN_STATES` 之一｜None | None | `self.fullscreen` | P3 |
| `secure_desktop()` | bool｜None | None | `self.secure` | P3 |
| `listen_session(callback)` | 停止的函式｜None；callback 收 `SESSION_EVENTS`（`lock`、`unlock`、`sleep`、`resume`） | None | `emit_session(kind)` 模擬 | P3 |
| `desktop_count()` | int｜None | None | `self.desktops` | P6（⟂，讀不到就不說） |

**呼叫的人一定要處理 None／False**：說「讀不到」、不送出，不能當成成功。`last_foreground()` 的標題、路徑是隱私：只在需要時讀、不進 log、不寫檔。

### 4.2 跟滑鼠一樣的「`for_platform(platform)`」（各自一個檔，Windows 的實作在那個檔裡，不改 `win32.py`）

- `platform/overlay.py`（P3）：`Overlay.show(x, y, state, label)`、`ring(slots, selected)`、`hide()`、`close()`；`STATES`、`RING_SLOTS`。
  dry-run＝`RecordingOverlay`（只記狀態的順序）；其他＝`NullOverlay`，直到 P3 加上 Windows 的分層、穿透、置頂、不拿焦點的小視窗。
- `platform/audio.py`（P7）：`Audio.volume()`、`set_volume(level)`、`mic_muted()`、`set_mic_muted(muted)`；做不到＝None／False（那一列不出現）。
  dry-run＝`DryRunAudio`；Windows 的 Core Audio 是 P7 的（COM 在自己的執行緒、有逾時，跟 `platform/uia.py` 同一套）。
  P7 加的：`muted()`／`set_muted(muted)`（喇叭的靜音）、`read()`（三個一起讀，`AudioState`）、`available()`；Windows＝`WindowsAudio`、macOS＝`MacAudio`（stub）。
- `platform/mouse.py`（P2 的檔；P0 加了詞彙）：`BUTTONS = ("left", "right", "middle", "x1", "x2")`、`Mouse.hscroll(notches)`；
  Windows 的 `SendInput` 旗標（中鍵、側鍵的 `mouseData`、水平滾輪）已經做好、在 Linux 上驗結構。側鍵＝瀏覽器組的上一頁／下一頁（P6）。

### 4.3 動作的結果

`ActionResult.skipped`（`actions.py`）：**沒送出**——故意不送（最前面不是瀏覽器、系統管理員的視窗、播放器不支援…；3.6），一定跟 `ok=False` 一起，
`message` 說為什麼。網頁畫成黃色（`data-state="skipped"`），啟動器不收、空中滑鼠不接手。`before_action` 回一句話時 runtime 就用它建這種結果。
**整合時加的**（v0.4.0 的修正包）：網頁的提示是黃色的「沒送出：原因」（`toast('skip', …)`，跟紅色的錯誤分開；P11 不記名的那一種也一樣）。
`before_action` 回 `hooks.AskAgain(一句話, 秒數)`＝沒送出、**要人再按一次**（1.9 有後果的項目）：結果多一個 `confirm`（秒數；其他的是 0），
`action` 事件也帶著；網頁不跳提示（球那一排的提示在最下面，會蓋住要再按的最下面那一列），由版面的 `layout.confirm(id, 秒數)` 把
「再按一次確認（3 秒）」＋倒數寫在那一列上（`orbs.js`；版面沒有這個方法、那一列看不到＝退回黃色提示）。

## 5. 設定的空殼

讀得進來、檢查形狀、只有預設值；**有沒有作用看負責的那一包**（打勾的是 P0 已經接上的）。每一節一個函式在 `config.py`，各包只改自己的：

| 設定 | dataclass（在哪） | 讀的函式 | 包 | 預設 |
|---|---|---|---|---|
| `[launcher] open_at`、`idle_collapse`、`after_run`、`frequent` | `LauncherOptions`（config.py） | `_launcher_opts` | P4（open_at、idle_collapse）、P5（after_run）、常用（frequent） | `"smart"`、5、`"auto"`、true |
| `[presence]` | `PresenceConfig`（gestures/presence.py） | `_presence` | P1（P3 讀 `pause_in_games`） | main_hand `"right"`、disengage `"fist"`、keep_open 20、edge_warning、face_guard、ignore_far_hands、pause_in_games 都 true；face_zone、keyboard_line 沒有（校正過才寫） |
| `[kits]`、`[kits.<組>]`、`[kits.item."<id>"]` | `KitsConfig`、`KitSettings`（kits.py） | `_kits` | P5 | 沒開任何一組（0.3.0 的設定檔行為不變） |
| `[hotkeys]` | `HotkeysConfig`（controls.py） | `_hotkeys` | P10 | 空的（全域快捷鍵照舊由 `[app] summon_hotkey`、`[air_mouse] hotkey` 註冊） |
| `[privacy]` | `PrivacyConfig`（history.py） | `_privacy` | P11 | history `"session"`、history_size 200、show_recent、log_actions、usage 都 true |
| `[lock]` | `LockConfig`（history.py） | `_lock` | 0.5（P11 只留位置） | auto_lock 10、scope `["settings"]` |
| `[quick]` | `QuickConfig`（config.py） | `_quick` | 快選環（S） | 關；down 固定是收起 |
| `[camera] num_hands`、`retry` | `CameraSettings` | `_camera` | P13 | 2、true（已經分類成「改了要重開鏡頭」：`camera.WORKER_FIELDS`） |
| 動作的 `after_run`、`no_history`、`locked`；`open` 的 `source` | `Action` | `_action` | P5、P11、0.5、P9 | `"auto"`、false、false、`""` |

- 保留的 id 前綴：`ui.`、`media.`，v0.4.0 加 `kit.`（P5）、`sound.`（P7）、`mouse.`（P6）。自己的動作不能用。
- `[kits]` 指到不存在的組、不存在的項目**不是錯誤**（升級時內建的檔少一項、改名照樣讀得進來；那一行提示是 P5 的）。`[kits.item.*]` 只能改
  `label`、`icon`、`color`、`hint`、`after_run`、`confirm`；各組自己的選項在 `kits.KIT_OPTIONS`（現在：`browser.any_app`、`media.thumbnail`、`slides.any_app`（P6））。
- `[air_mouse]` 的新鍵（`click`、`buttons`、`middle_click`、`more_hold`、`sticky_keys`、`zoom`、`speed`、`anchor`…）、`[navigation] select`、
  `[gestures] arm_pose`：**沒有先放**——各自只有一包會改那一節（P2、P1、之後），自己加就不會撞。
- 匯入：`settings.parse_pack` 認 `config.TOP_LEVEL`（含新的六節）；`[kits]` 的匯入怎麼合是 P5 的（`set_section` 不收它）。

## 6. 檔案的位置

`paths.py`（安裝程式的刪除清單已經跟著改，`tests/test_packaging.py` 比對）：

| 什麼 | 函式 | 在哪 | 包 |
|---|---|---|---|
| 我的東西 | `paths.files_dir()` | 設定資料夾 `files/<動作 id>/<檔名>` | P9 |
| 使用次數 | `paths.usage_file()` | 本機狀態 `usage.json`（＋`.tmp`） | P5、P8、P11 |
| 紀錄 | `paths.history_file()` | 本機狀態 `history.jsonl`（＋`.tmp`；`history = "keep"` 才寫） | P11 |
| 導覽 | `paths.onboarding_file()` | 本機狀態 `onboarding.json`（＋`.tmp`） | P11 |
| 內建工具組 | `paths.kits_dir()` | 唯讀 `config/kits/<組>.toml` | P5（第一個檔進來時一起在 `packaging/gesture_toy.spec` 帶上這個資料夾） |

寫檔一律先寫 `<名字>.tmp` 再 `os.replace`（`.iss` 也刪 `.tmp`）。密碼鎖的 `lock.json` 是 0.5 的，到時候再加。

## 7. P0 做的決定（計畫書沒寫、或寫得不一樣的）

1. **工具組建在擴充組上**（P5）。擴充組（`packs.py`，已經併進來）＝一個 TOML：一顆球＋它的項目，寫法跟 `actions.toml` 一樣、過同一個驗證器；
   「加入這組」＝**複製**進你的設定（之後隨你改、不跟著更新）。工具組用**同一種檔案格式、同一個讀法**（`packs.parse`），差別只在用法：
   **開著＝每次啟動從出貨的檔讀**（`config/kits/<組>.toml`），你的設定只記 `[kits]`（開了哪幾組、hide／extra／order、`[kits.item.*]`）。
   「變成我自己的」＝就是擴充組的「加入這組」（整組複製、id 改成 `my-…`、關掉那一組）。內建的 `config/packs/slides.toml` 由 P6 換成
   `config/kits/slides.toml`；`config/packs/` 留給匯入別人給的一組。**整合時的決定**：`config/packs/slides.toml` 不拿掉，留著當擴充組的
   **寫法範例**，名字改成「擴充組範例：簡報遙控」、說明指到「簡報」工具組（id `slides.*` 不改：0.3.0 加過的人再加一次要認得；docs/kits.md「簡報」）。設定畫面：「擴充組」那一頁留著（匯入），內建工具組在「我的球」（P5）。
2. **媒體工具組直接收內建的 `media.*`**（P7）：已經有 `media.play_pause`、`next`、`prev`、`seek_back`、`seek_forward`、`faster`、`slower`、
   `speed_reset`、`target_next`、`press_skip`。`kit.media` 是那顆球的 id；項目不另外造 `kit.media.play` 的別名——同一件事只有一個 id（1.5 也這樣說）。
   計畫書 1.3 表裡的 `kit.media.*` 名字以這裡為準。音量、麥克風照樣：`sound.*` 內建動作（P7）。
3. **P7 一半已經做完**（`work/media`）：`gesture_toy/media/`（控制器：哪一個、退回快捷鍵、媒體鍵）、`platform/media_smtc.py`（PyWinRT）、
   `platform/appwindows.py`、「正在播放」卡片與球的指示（`web/media.js`、`media.css`）、`[media]`、`/api/media*`、
   按 YouTube 自己的「略過」（`media/skip.py`＋`platform/uia.py`；不擋廣告、不提早跳過）。剩下的：`config/kits/media.toml`、`sound.toml`（等 P5）、
   `platform/audio.py` 的 Core Audio、卡片最下面的音量與麥克風、`[kits.media] thumbnail`、「套用建議的手勢」、`open_at = "smart"` 要的「正在播」
   （P4 讀 `/api/media` 的 `indicator.state`）。
4. **P9 叫 `myfiles`**，不叫 library：`gestures/library/` 是手勢庫、`tests/test_library_*.py` 是它的測試。模組 `myfiles.py`、`web/myfiles.js`、
   `tests/test_myfiles.py`、事件 `myfiles`、路由 `/api/myfiles/`。選檔回傳一次性的票＝P9 自己的路由（例如 `POST /api/myfiles/pick`），
   不改核心的 `/api/settings/browse`。
5. **P13 縮小**：v0.3.0 已經做了 `CAP_PROP_BUFFERSIZE = 1`、只處理最新的一格、拍到的時間戳、沒手時降速（`capture.Pacer`）、開鏡頭的退路與重試、
   MediaPipe 兩條執行緒、「效能」頁與 `--perf`。剩下：`[camera] num_hands`（1｜2）接到 landmarker、`[camera] retry`（開不到、睡眠回來每 30 秒安靜地再試＋
   「鏡頭被別的程式用著」＋開到了說一聲）、A11（假鏡頭在開、設定解析度、讀、釋放各丟一次例外 → 關＋人話＋重試）、
   「降速不能讓叫出的第一下變慢」的測試、（選）`--bench-air`。
6. **S-A、S-B 在 0.4.0 的範圍裡**（擁有者）：S-A「執行完讓開、手繼續控制」、S-B「更多」環＋中鍵＋環上的右鍵＋一次性與鎖住的 Ctrl／Shift＋兩手縮放。
   版本說明不用寫「沒有中鍵」。S-B 的中鍵、側鍵、水平捲動的詞彙 P0 已經放在 `platform/mouse.py`。
7. **跳過廣告**：計畫書 11.4 寫「之後再決定」——已經決定、已經做了，方式是 7.3 那一條：只按 YouTube 自己出現的「略過」（UI Automation）。
   `test_gesturetoy_never_scripts_web_pages`（不注入腳本、不遠端除錯、不碰播放器的元素；`Invoke()` 只在 `platform/uia.py`）與
   `test_nothing_skips_or_blocks_ads` 一起守。
8. 契約文件叫 `v040-contract.md`（計畫書寫 `v040-contracts.md`，已改）。
9. 所有掛載點都**先**有：沒輪到的包也有空殼（`myfiles`、`history`、`calibrate`、`wizard.js`…），所以後面幾波也不用改共用檔。

## 8. 誰擁有哪個檔

「擁有」＝只有這一包可以改；別包要動就跟它說（或回來改契約）。新檔都已經在（空殼），測試檔是新的就自己建。

| 包 | 擁有的檔 |
|---|---|
| **P1 手的狀態** | `gestures/presence.py`、`gestures/navigator.py`、`gestures/hands.py`、`gestures/navgate.py`；config.py 的 `_presence`；`tests/test_presence.py`、`tests/test_navigator.py`、`tests/test_hands.py`、`tests/test_nav_runtime.py` |
| **P2 空中滑鼠** | `lab/air_mouse.py`、`platform/mouse.py`、`lab/cursorlab.py`（新）；config.py 的 `_air_mouse`；`tests/test_air_mouse.py`、`tests/test_cursor_realism.py`、`tests/test_mouse_buttons.py`（新） |
| **P3 光圈與系統** | `system.py`、`platform/overlay.py`、`platform/win32.py`、`shell/webview.py`、`shell/edge.py`；`tests/test_system.py`（新）、`tests/test_win32.py`、`tests/test_shell.py` |
| **P4 指示、暫停、那條光** | `web/orbs.js`、`web/orbs.css`、`web/nav.js`、`web/nav.css`、`web/app.css`、`web/grid.js`；config.py 的 `_launcher_opts` 的 `open_at`、`idle_collapse`；`tests/test_sidebar.py` |
| **P5 工具組的機制** | `kits.py`、`actions.py`、`packs.py`、`config/kits/`（機制；每一組的檔見 P6、P7）、`config/actions.example.toml`、`web/kits.js`、`web/kits.css`；config.py 的 `_kits`、`BUILTIN_ACTIONS` 的表；`tests/test_kits.py`（新）、`tests/test_actions.py`、`tests/test_packs.py` |
| **P6 四組用鍵的工具** | `config/kits/browser.toml`、`windows.toml`、`capture.toml`、`edit.toml`、`slides.toml`（＋拿掉 `config/packs/slides.toml`：還沒，見 docs/kits.md「簡報」）、`kitsend.py`（送鍵的路：讓開、還焦點、側鍵）；config.py 的 `MOUSE_ACTIONS`（內建的 `mouse.*`）；`tests/test_kit_contents.py`（新） |
| **P7 媒體與聲音** | `media/`、`platform/media_smtc.py`、`platform/appwindows.py`、`platform/uia.py`、`platform/audio.py`、`web/media.js`、`web/media.css`、`config/kits/media.toml`、`sound.toml`；config.py 的 `_media`；`tests/test_media*.py` |
| **P8 新增工具的精靈** | `web/wizard.js`、`web/wizard.css`、`gestures/registry.py`；`tests/test_recommend.py`（新） |
| **P9 我的東西** | `myfiles.py`、`web/myfiles.js`、`web/myfiles.css`、`packaging/gesture_toy.iss`（之後要改的話）；`tests/test_myfiles.py`（新） |
| **P10 操作與按鍵** | `controls.py`、`web/controls.js`、`web/controls.css`；config.py 的 `_hotkeys`；`tests/test_controls.py`（新） |
| **P11 導覽、紀錄、隱私、說明** | `history.py`、`web/onboarding.js`、`web/log.js`、`web/help.js`、`web/guide.css`、`__main__.py` 的 log 設定；config.py 的 `_privacy`、`_lock`；`tests/test_history.py`（新） |
| **P12 校正與教學** | `lab/calibrate.py`、`web/calibrate.js`、`web/calibrate.css`、`web/practice.js`、`web/practice.css` |
| **P13 鏡頭與速度** | `gestures/camera.py`、`gestures/capture.py`、`gestures/link.py`；`tests/test_camera_lifecycle.py`、`tests/test_perf_budget.py` |
| **P14 驗收** | `gestures/library/realistic.py`、`gestures/library/synth.py`、`tests/test_everyday.py`（新）、`docs/trial-week.md` |
| **S-A／S-B** | 最後一波；那時候共用檔（runtime.py 的接線）由它們依序改。**S-A**（做完了）：新檔 `handoff.py`、`tests/test_handoff.py`；接線改了 `runtime.py`（`_hand_role`、`nav_possible`、`ui_hide(how=)`、瀏覽器視窗的 `_raise_window`、手控電腦打開時讓開）、`web/app.js`（`actionDone` 多帶結果）；別包的檔各改一小段、報告裡寫明：presence 的 `_context` 讀 `handoff.role`（P1）、`system.halo_want` 的光圈跟著 role、`shell/webview.py` 的整個藏起來、`shell/edge.py` 的 `rearm`（P3）、`kits.after_action` 的 hide 與 `handoff.ran()`、`actions.py` 的先收／留著的鍵（P5）、`kitsend.stay_back`／`hide`、`config/kits/browser.toml` 換分頁與捲頁 `stay`（P6）、`web/orbs.js`／`orbs.css`／`grid.js`／`app.css`／`nav.js` 的那一列原因與橫幅（P4）、`tests/test_nav_runtime.py` 一行（打開手控電腦不再叫出啟動器） |

共用、誰都**不**直接改的（要改＝改契約）：`runtime.py`、`server.py`、`hooks.py`、`events.py`、`web/app.js`、`web/settings.js`、`web/index.html`、
`platform/base.py`、`platform/dryrun.py`、`paths.py`、`settings.py`、config.py 的 `Config`／`TOP_LEVEL`／`from_dict`／`public()`、`tests/test_contract.py`。
例外：`platform/dryrun.py` 的假實作可以由實作那個方法的包（P3）調整，但不能改簽名。

每一包各自加的：`docs/security.md` 自己那一節（P0 已經留好標題）、`packaging/release-notes.md` 自己那一行（註解的位置）、
CLAUDE.md／README 的一句話（合併時最後一個併的人整理）。

## 9. 波次與基準

基準＝P0 併進 `work/v040` 的那一個 commit（交接時寫在報告裡）。每一包從它開分支，做完 `--no-ff` 併回，照 §11.2 的順序。

| 波 | 包 | 可以開始 |
|---|---|---|
| 第一波 | P1、P3、P4、P5、P10、P13、P14（軌跡） | 現在 |
| 第二波 | P2（等 P1 的介面＋P3 的光圈）、P6（等 P5，＋P3 的 `last_foreground`）、P7（等 P5）、P8（等 P5 的 `extra`）、P11（等 P5） | 那幾包併回之後 |
| 第三波 | P12（等 P1、P2）、P9（精靈那一步等 P8） | |
| 最後 | S-A（P1＋P2＋P3＋P5 併回之後）、S-B（P2＋P3） | |

併回的順序：P13 → P1 → P5 → P3 → P4 → P10 → P2 → P6 → P7 → P8 → P11 → P9 → P12 → S-A → S-B → P14。
