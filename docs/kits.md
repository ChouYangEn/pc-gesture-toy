# 內建工具組（kit）：做好的球，跟著新版本更新

> v0.4.0（P5 做機制；每一組的內容是 P6、P7 的：瀏覽器、視窗與桌面、截圖、常用編輯、簡報在[下面](#四組用鍵的工具瀏覽器視窗與桌面截圖編輯簡報p6)）。設計：[plans/v040-experience.md](plans/v040-experience.md) 1.2～1.12、3.2；
> 約定：[plans/v040-contract.md](plans/v040-contract.md) 7.1、7.2。程式：`gesture_toy/kits.py`；檔案：`config/kits/<組>.toml`。

目錄：[跟擴充組的差別](#跟擴充組的差別) · [你的設定](#你的設定kits) · [寫一組](#寫一組configkits組toml) ·
[升級](#升級少一項多一項改名) · [沒送出](#沒送出) · [執行之後](#執行之後after_run) · [規矩](#規矩teststest_kitspy-守著) ·
[給寫程式的人](#給寫程式的人api) ·
[四組用鍵的工具（P6）](#四組用鍵的工具瀏覽器視窗與桌面截圖編輯簡報p6)

## 跟擴充組的差別

同一種檔案（`[pack]`＋`[launcher]`＋`[[actions]]`，[packs.md](packs.md)）、同一個讀法（`packs.parse`，工具組是 `kit=True`）、
同一個動作驗證器。差別只在**用法**：

| | 擴充組（`config/packs`、你匯入的） | 內建工具組（`config/kits`） |
|---|---|---|
| 加進來 | 「加入這組」＝**複製**進你的 `actions.toml` | **引用**：`[kits] enabled` 寫組名，內容每次啟動從出貨的檔讀 |
| 新版本改了、加了項目 | 不會跟著變 | 自動拿到；你改過的永遠贏 |
| id | `<組>`、`<組>.<項>` | `kit.<組>`（球）、`kit.<組>.<項>`；也可以直接放內建的 `media.*`（同一件事只有一個 id） |
| 改它 | 隨便改（它就是你的 `[[actions]]`） | 只能改外觀與「執行之後」（`[kits.item."<id>"]`）；要改送什麼就「變成我自己的」 |

「**變成我自己的**」＝擴充組的「加入這組」：整組（現在的樣子）複製成你的 `[[actions]]`（`kit.windows…` → `my-windows…`），
首頁、選單、手勢都換到新的 id，關掉內建的那一組。之後不再跟著更新。

## 你的設定：`[kits]`

```toml
[kits]
enabled = ["media", "browser", "windows", "capture", "sound", "edit"]   # 開著哪幾組
choose = true            # 種子才有：第一次啟動問一次要放哪幾組（選完、跳過都會拿掉這一行）

[kits.media]             # 都是選配；沒寫＝照內建的
hide = ["media.target_next"]   # 這幾項收起來（不刪，手勢照樣可以綁）
show = ["media.faster"]        # 「預設收起」的我要放出來
extra = ["my.youtube"]         # 接上我自己的動作（在這一組的最後面）
order = ["media.next", "media.play_pause"]   # 排過才寫；沒列到的照內建順序接在後面
thumbnail = false              # 這一組自己的選項（kits.KIT_OPTIONS 登記的）

[kits.item."kit.windows.show_desktop"]   # 改一項：只能改 label、icon、color、hint、after_run、confirm
label = "回到桌面"
```

- **沒有 `[kits]`**（0.3.0 的設定檔）＝沒開任何一組，行為不變；設定首頁問一次「0.4.0 有做好的工具組：[看看]」。
- **球只在那一組開著時出現**（首頁、你的選單、別組裡）；**每一組的項目隨時都可以用**（綁手勢、放進你的選單），跟 `media.*` 一樣是內建動作。
  關掉一組＝它的球從首頁、你的選單拿掉；綁在球上的手勢留在檔裡、這一次不算（設定裡標「沒在用」），再開就回來。
- `hide` 只能收、不能放出「預設收起」的（那個用 `show`）：新版本多一個有後果的項目，寫過 `hide` 的人也不會直接看到它。

## 寫一組：`config/kits/<組>.toml`

```toml
[pack]
id = "browser"                 # 組名＝檔名（小寫英數字與 - _）
name = "瀏覽器"
summary = "重新整理、分頁（只送給瀏覽器）"
menu = "kit.browser"           # 這一組的球

[pack.suggested_bindings]      # 建議的手勢：預設一個都不綁（設定 → 內建工具組 → 一組 →「綁上」）
"fingers.1000.swipe_left" = "mouse.back"   # 也可以指到球裡放的內建動作

[kit]                          # 工具組才有的（kits.check_meta 驗）
order = 20                     # 清單、第一次的選擇裡的順序
home = true                    # 開的時候放在首頁（false：開著但不佔一顆球，例如編輯、聲音）
default = true                 # 新使用者預設開著（種子的 [kits] enabled 要跟它一致：測試守著）
version = "0.4.0"              # 這一組第一次出貨的版本
hidden = ["kit.browser.downloads"]       # 預設收起
danger = ["kit.browser.close_tab"]       # 有後果（1.9）：預設收起＋從啟動器按要 3 秒內再按一次＋兩次之間 2 秒
renamed = { "kit.browser.reload" = "kit.browser.refresh" }   # 改名表：舊 id = 新 id（新的可以是內建的 media.*）
since = { "kit.browser.zoom_in" = "0.4.1" }                  # 哪一版加的：那一版的設定畫面標「新」

[kit.foreground]               # 選配：只送給最前面是這些程式的時候（1.5）
apps = ["chrome", "msedge", "firefox"]   # 執行檔名（小寫，.exe 可寫可不寫）
name = "瀏覽器"                 # 「現在最前面的不是瀏覽器（是 notepad），沒有送出」
skip = ["mouse.back"]          # 不檢查的項目（滑鼠側鍵：送到游標底下的視窗）
option = "any_app"             # [kits.browser] any_app = true 時不檢查（KIT_OPTIONS 要登記成 bool）

[launcher]
items = ["kit.browser"]

[[actions]]
id = "kit.browser"
type = "menu"
label = "瀏覽器"
icon = "globe"
color = "#60a5fa"
items = ["mouse.back", "kit.browser.refresh", "kit.browser.close_tab", "kit.browser.downloads"]

[[actions]]
id = "kit.browser.refresh"
type = "hotkey"
label = "重新整理"
icon = "refresh"
hint = "F5"
keys = ["f5"]
# after_run = "stay"           # 每一項可以寫執行之後（不寫＝照類型）
```

- 每一項過**跟你的設定檔同一個動作驗證器**（argv 是 list、擋 shell 字串、網址 scheme、長度上限…）。
- 球（或這一組的子選單）裡可以放：這一組自己的、內建的（`ui.*`、`media.*`、`sound.*`、之後的 `mouse.*`）、**別組的球**
  （媒體放 `"kit.sound"`：聲音那一組開著才出現）。
- 這個資料夾整個帶進 exe（`packaging/gesture_toy.spec`）；`--selftest` 檢查每一組讀得起來、種子開的都在。
- repo 是公開的：只放通用的東西，不放私人的產品（跟擴充組一樣）。

## 升級：少一項、多一項、改名

**指到已經沒有的 `kit.*` 不是錯誤**（不然升級就壞）。`config.from_dict` 在檢查參照**之前**叫 `kits.resolve`：

| 情況 | 這一次的設定 | 設定檔 | 設定畫面 |
|---|---|---|---|
| 改名（`renamed`） | 換成新的 id（手勢、選單、首頁、順序、外觀都跟過去） | 不動 | 「改名成 …：[換成新的]」 |
| 沒有了（新版本拿掉、整組拿掉） | 拿掉那個參照 | 不動 | 「已經沒有了：[拿掉]」（`kits_tidy`） |
| 那一組沒開（它的球） | 拿掉那個參照 | 不動 | 「沒在用」 |
| 新版本多一項 | 出現在那一組（你排過順序＝接在最後）；`since` 是這一版的標「新」 | 不動 | 「新」 |

只對 `kit.*` 寬鬆：你自己的 id 指到沒有的，照樣整份拒絕（錯誤一次列完）。

## 沒送出

`ActionResult.skipped`（黃色、不是錯誤、啟動器不收、空中滑鼠不接手；契約 4.3）。工具組的三種（`KitsExt.before_action`）：

1. **最前面不是那一組要的程式**（`[kit.foreground]`）：讀 `platform.last_foreground()`；不是、讀不到 → 不送。原因只寫執行檔名，
   **不寫視窗標題、路徑**（原因會進 log）。打開那一顆球不算送鍵、不檢查。
2. **有後果的項目從啟動器按**（`source == "ui"`）：第一下回「再按一次確認：…（3 秒內）」，3 秒內再按才做。手勢、全域快捷鍵、
   設定的「試試」不問（手勢本身就是確認）。單一項可以關掉（`[kits.item."<id>"] confirm = false`）或打開（`confirm = true`）。
3. **有後果的項目兩次之間至少 2 秒**（任何來源）。

送鍵的路上還有兩種（`gesture_toy/kitsend.py`，P6；`actions.Dispatcher` 叫它）：

4. **從啟動器按、焦點還不回去**：先收起、等啟動器真的不見、把焦點還給叫出之前的視窗（`system.give_back_focus`）；還不回去而且
   GestureToy 自己還在最前面 → 對最前面那個視窗做的鍵不送（不然 F5 會重新載入啟動器、Alt+F4 會關掉它；顯示桌面、截一塊照送）。
5. **滑鼠側鍵、游標底下是系統管理員的視窗**（`mouse.*`）：Windows 會默默丟掉，不假裝成功。

別的地方要說「這次不送」：執行**之前**就知道 → 自己那一包的 `before_action` 回一句話；執行**途中**才知道 → 丟
`actions.NotSent("原因")`（平台層、媒體控制都可以），`Dispatcher.run` 就回 skipped。媒體控制的結果物件有 `skipped=True` 也照搬。

## 執行之後（after_run）

`kits.after_run(action, cfg)` 是唯一決定的地方（3.2）：

動作自己寫的（含 `[kits.item.*]`）＞ 舊的 `hide_first = true`（＝先收）＞ `[launcher] after_run` ＞ 照類型：

| 類型 | 預設 |
|---|---|
| 網址、開啟、開了就不管的指令（`detach`／`console`）、送給別的視窗的快捷鍵 | `collapse` |
| 媒體（`media.*`、只有媒體鍵的快捷鍵）、顯示輸出的指令（`capture`） | `stay` |
| 選單、GestureToy 自己的（`ui.*`） | 永遠 `stay` |

- 會收起的快捷鍵，從啟動器按的時候**先收、再送**（`Dispatcher._hide_first`；舊的 `hide_first` 照舊一定先收）。
  其他的**做成功才收**（`KitsExt.after_action`）。只管**從啟動器執行的**（點、鍵盤、用手選：來源都是 `ui`）；手勢、全域快捷鍵
  直接觸發的不動啟動器。失敗、沒送出、設定或練習場開著（「存檔並試跑」）、啟動器本來就看不到：都不收（`kits.launcher_showing`）。
- `hide`（整個藏起來、連那條光也不留，直到下次叫出；S-A）：`ui_hide(來源, how="hide")`——原生外殼這一次不管 `[app] dock`
  都把視窗藏起來（`WebviewShell.collapse(full=True)`；全螢幕變來變去也不會把那一條放回來），叫出時照樣「顯示但不拿焦點」；
  瀏覽器視窗版＝縮到工作列（跟收起一樣）。先收再送的鍵也照它收（`kitsend.hide`）。
- `stay` 的快捷鍵（換分頁、捲頁）從啟動器按：**不收**；啟動器拿著焦點時（快捷鍵叫出的、用滑鼠點過它）先把焦點還給叫出之前的
  視窗再送（`kitsend.stay_back`：`system.give_back_focus` → `platform.restore_foreground`）；還不回去而且是對最前面那個視窗做的鍵
  ＝沒送出。用手勢、滑鼠碰邊叫出的本來就沒拿焦點（顯示但不拿焦點），鍵直接到原本的視窗。媒體鍵、音量鍵不用還。
- **沒做成、沒送出＝啟動器不收**；先收再送的鍵送不出去（焦點還不回去、游標底下是系統管理員的視窗）：叫回來（不拿焦點），
  那一列變色、下面一行寫原因與「改這個工具」「再試一次」（`web/orbs.js`，S-A）。
- 執行成功、啟動器讓開之後 1 秒內叫出啟動器的手勢不執行（`handoff.SUMMON_QUIET`；選球的最後一下不會又把它叫回來）。
  手控電腦開著時手怎麼從選球回到游標：[presence.md](presence.md)「選球 ↔ 游標」。
- 0.3.0 的人要回到「一律留著」：`[launcher] after_run = "stay"`。

## 規矩（`tests/test_kits.py` 守著）

1. 每一組讀得起來；id 是 `kit.<組>`、`kit.<組>.<項>`；每一項有名字、圖示、一句說明。
2. **預設開著的項目沒有一個會弄丟東西**（1.9 的鍵：Ctrl+W、Alt+F4、Win+L、Ctrl+X…）；`danger` 一定預設收起。
3. 沒有 `command`（開發者那一組例外）；不依賴某個路徑、帳號、裝了什麼程式——做不到的那一項在執行當下說為什麼（沒送出），不是錯誤。
4. 建議的手勢不是高風險的、預設一個都不綁。
5. 種子開的組＝每一組的 `[kit] default`；全新的設定資料夾，首頁每一項在 dry-run 執行都成功或「沒送出＋原因」（A9）。
6. 升級（少一項、多一項、改名、整組拿掉）照樣讀得進來、你的修改都在（A13）；0.3.0 的設定檔不改一個字、行為相同（A12）。

## 給寫程式的人：API

**Python**（`gesture_toy/kits.py`）

| 名字 | 是什麼 |
|---|---|
| `catalog()` → `Catalog` | 現在的目錄：`.kits`（組名 → `Kit`，照 `order`）、`.ids`、`.owner`（動作 id → 組）、`.rename(id)`、`.ball_kit(id)`、`.problems` |
| `Kit` | `.id .name .summary .ball .actions .members .home .default .hidden .danger .renamed .since .foreground .suggested`、`.items()`、`.is_new(id, 版本)` |
| `cfg.kits`（`KitsConfig`） | 寫的：`.enabled .kits .items .choose`；算的：`.declared .active .notes`、`.kit_of(id)`、`.confirm(id)`、`.danger(id)`、`.option(組, 名字)`、`.view` |
| `after_run(action, cfg)` | `collapse`｜`stay`｜`hide` |
| `launcher_showing(rt)` | 啟動器真的看得到、沒開著設定／練習場 |
| `describe(cfg)` | `GET /api/kits/list` 的內容（設定畫面、第一次的選擇） |
| `KIT_OPTIONS` | 每一組自己的選項（名字 → 型別）：加一個＝在這裡登記（`config._kits` 照它驗、`kits_options` 照它收） |
| `load_catalog(folder=None, texts=None)`、`set_catalog(cat)` | 測試用：換一份目錄（例如升級前後兩版），測完換回來（`tests/test_kits.py` 的 `use_kits`） |
| `rewrite_refs(doc, fn)` | 設定檔裡每一個「指到動作 id」的地方過一次 `fn`（改名、拿掉） |
| `kitsend.hand_back(ui, platform)`（P6） | 從啟動器按、已經叫收起之後：等啟動器真的不見、把焦點還給叫出之前的視窗；還不回去而且 GestureToy 在最前面＝丟 `NotSent` |
| `kitsend.target(rt)`（P6） | 鍵會送到哪個視窗（`[kit.foreground]` 的檢查也看它）：現在最前面的、不是 GestureToy 的；不然＝叫出之前的那一個 |
| `kitsend.click(d, action, source)`（P6） | `type = "mouse"` 的內建動作（`config.MOUSE_ACTIONS`：`mouse.back`＝X1、`mouse.forward`＝X2） |
| `kitsend.note(platform, keys)`（P6） | 切虛擬桌面而且只有一個桌面：結果多一句（讀不到桌面數＝空字串） |
| `kitsend.stay_back(ui, platform, keys)`（S-A） | 留著的鍵從啟動器按：GestureToy 拿著焦點就先還給叫出之前的視窗（還不回去＝`NotSent`）；不收 |
| `kitsend.hide(ui, source, how)`（S-A） | 先收再送：`collapse` 或 `hide`（整個藏起來） |

`config.BUILTIN_ACTIONS` 也收每一組的球與項目（出貨的樣子：設定畫面的名字、圖示、選項目的清單）；每一份設定的樣子在 `cfg.actions`。
`config.from_dict` 呼叫 `config._kit_view`（＝`kits.resolve`）的那一行是這一包唯一動到的共用程式（契約外，報告裡寫明）。

**設定的修改**（`POST /api/settings/apply` 的 `ops`；`hooks.settings_op` 登記，只改文件、寫檔前過同一個驗證器）

| op | 欄位 | 做什麼 |
|---|---|---|
| `kits_enable` | `kit`、`home?` | 開一組；`home`（預設＝`[kit] home`）＝球放到首頁最後 |
| `kits_disable` | `kit` | 關一組；球從首頁、你的選單拿掉，手勢與修改留著 |
| `kits_choose` | `enabled?` | 第一次的選擇／0.3.0 的「不用了」（`[]`）：開這幾組、首頁＝這幾組的球＋你的球；沒給＝只拿掉 `choose` |
| `kits_hide` | `kit`、`item`、`hidden` | 收起／放回一項（預設收起的放出來寫 `show`） |
| `kits_extra` | `kit`、`add?`／`remove?`／`items?` | 接上／拿掉自己的動作（精靈的「＋ 新增到這裡」用 `add`） |
| `kits_order` | `kit`、`items` | 排順序（空的＝回到內建的順序） |
| `kits_options` | `kit`、`values` | 這一組的選項（null＝回到預設） |
| `kits_item` | `id`、`values` | 改一項的外觀／執行之後／確認（null 或空字串＝拿掉那一欄） |
| `kits_reset` | `kit` | 回到內建的樣子（拿掉 `[kits.<組>]` 與這一組的 `[kits.item.*]`） |
| `kits_own` | `kit` | 變成我自己的 |
| `kits_tidy` | `id?` | 改名的換成新的、沒有的拿掉（給 `id` 只整理那一個） |

**網頁**（`gesture_toy/web/kits.js`）：設定的「內建工具組」兩頁、首頁的提示、編輯動作的「執行之後」、第一次的選擇（對話框）。
別包用 `core.parts.call('kitsChooser', box, done)` 把「要放哪幾組」畫進自己的畫面（導覽第 4 張，P11）；要接手第一次的選擇，
在自己的 part 實作 `kitsFirstRun() { return true; }`（這一包就不自己問）。

**第二波各包從這裡接**

- **P6**（**做完了**，[下面](#四組用鍵的工具瀏覽器視窗與桌面截圖編輯簡報p6)）：`browser`／`windows`／`capture`／`edit` 補完、
  新的 `slides`（`default = false`、`[kit.foreground]` 是簡報軟體與瀏覽器）、側鍵 `mouse.back`／`mouse.forward`。
  還沒做的：`dev`（唯一能有 `command` 的組，Should）；`config/packs/slides.toml` 決定**留著當擴充組的寫法範例**（名字改成「擴充組範例：簡報遙控」，見下面）。
  換分頁、捲頁已經是 `after_run = "stay"`（S-A：顯示但不拿焦點、有焦點時先還回去）。
- **P7**（做完了，docs/media.md「聲音」）：`media.toml`、`sound.toml`（項目是內建的 `sound.volume_up`／`volume_down`／`volume_mute`／`mic_mute`，
  P5 空殼的 `kit.sound.*` 寫在 `renamed`）；播放器不支援、沒有在播、讀不到麥克風＝結果帶 `skipped=True`；
  `[kits.media] thumbnail`（預設 true：`KIT_OPTION_DEFAULTS`，設定畫面照它顯示）由 `media.controller.media_orbs` 讀。
- **P8**：精靈的「＋ 新增到這裡」→ `kits_extra add`；「內建的工具」＝`describe()` 的每一組每一項（沒開的組的項目也能綁）。
- **P11**：導覽第 4 張 → `kitsChooser`＋`kitsFirstRun`；「常用」的使用次數照動作 id 記（工具組的項目就是它的 `kit.*`／`media.*` id）。

## 四組用鍵的工具：瀏覽器、視窗與桌面、截圖、編輯、簡報（P6）

> 設計：[plans/v040-experience.md](plans/v040-experience.md) 1.5～1.10。檔：`config/kits/browser.toml`、`windows.toml`、`capture.toml`、
> `edit.toml`、`slides.toml`；送鍵的路：`gesture_toy/kitsend.py`；測試：`tests/test_kit_contents.py`（每一項的按鍵序列、只送給誰、
> 有後果的確認、焦點、桌面數、建議的手勢、圖示）＋ e2e 的「p6」那一段（`E2E_ONLY=p6 node tests/e2e/e2e.cjs`）。

| 組 | 新使用者 | 首頁一顆球 | 鍵送給誰 |
|---|---|---|---|
| 瀏覽器 `kit.browser` | 開 | ✓ | **只有瀏覽器**（`[kit.foreground]`：chrome、msedge、firefox、brave、opera、vivaldi、arc、chromium、whale、librewolf、waterfox、floorp、zen、thorium）；側鍵不看 |
| 視窗與桌面 `kit.windows` | 開 | ✓ | 啟動器出現之前在最前面的視窗 |
| 截圖 `kit.capture` | 開 | ✓ | 同上（「這個視窗」截的就是它） |
| 常用編輯 `kit.edit` | 開 | —（給手勢用） | 同上 |
| 簡報 `kit.slides` | **關**（第一次的選擇沒勾） | ✓（開了才有） | **只有簡報軟體、看 PDF 的程式、瀏覽器**（powerpnt、pptview、soffice、soffice.bin、wpp、acrord32、acrobat、sumatrapdf＋瀏覽器那幾個） |

只送給某些程式的那兩組，最前面不是、或讀不到 → **沒送出**＋原因（只寫執行檔名）；用別的程式的人：`[kits.browser] any_app = true`、
`[kits.slides] any_app = true`（`KIT_OPTIONS`）。

| 瀏覽器 | 球 | 截圖 |
|---|---|---|
| ![瀏覽器](screenshots/kit-browser.jpg) | ![視窗與桌面](screenshots/kit-windows.jpg) | ![截圖](screenshots/kit-capture.jpg) |

| 常用編輯（拉到首頁的樣子） | 簡報（開了之後） |
|---|---|
| ![編輯](screenshots/kit-edit.jpg) | ![簡報](screenshots/kit-slides.jpg) |

### 每一組有什麼

粗體＝預設收起（設定 → 內建工具組 → 那一組，勾出來才在球裡）；⚠＝有後果（[1.9](plans/v040-experience.md)：預設收起、
從啟動器按要 3 秒內再按一次、兩次之間至少 2 秒；手勢觸發不問）。**預設開著的沒有一個會弄丟東西**。

**瀏覽器**（`kit.browser`）

| 項目 | id | 鍵 |
|---|---|---|
| 上一頁／下一頁 | `mouse.back`／`mouse.forward` | 滑鼠側鍵 X1／X2（**游標底下**的視窗；下面） |
| 重新整理 | `kit.browser.refresh` | F5 |
| 新分頁 | `.new_tab` | Ctrl+T |
| 下一個分頁／上一個分頁 | `.next_tab`／`.prev_tab` | Ctrl+Tab／Ctrl+Shift+Tab（會連按：啟動器留著，S-A） |
| 重開分頁（剛關的） | `.reopen_tab` | Ctrl+Shift+T |
| 放大／縮小／回到 100% | `.zoom_in`／`.zoom_out`／`.zoom_reset` | Ctrl+=／Ctrl+-／Ctrl+0 |
| 網址列（打字搜尋） | `.address` | Ctrl+L |
| 在這一頁找字 | `.find` | Ctrl+F |
| 往下／往上捲一頁 | `.page_down`／`.page_up` | PageDown／PageUp（會連按：啟動器留著，S-A） |
| ⚠ **關掉這個分頁** | `.close_tab` | Ctrl+W |
| **新視窗**、**無痕視窗**、**下載清單**、**全螢幕** | `.new_window`、`.private`、`.downloads`、`.fullscreen` | Ctrl+N、Ctrl+Shift+N（Firefox 是 Ctrl+Shift+P）、Ctrl+J、F11 |

**視窗與桌面**（`kit.windows`；全部是「再按一次、或按相反的那一項就回來」）

| 項目 | id | 鍵 |
|---|---|---|
| 顯示桌面 | `kit.windows.show_desktop` | Win+D |
| 所有視窗（工作檢視） | `.task_view` | Win+Tab |
| 切到上一個程式 | `.switch_app` | Alt+Tab（按一下） |
| 靠左半邊／靠右半邊 | `.snap_left`／`.snap_right` | Win+←／Win+→ |
| 最大化／還原（再按一次最小化） | `.maximize`／`.restore` | Win+↑／Win+↓ |
| 上一個桌面／下一個桌面 | `.desktop_prev`／`.desktop_next` | Ctrl+Win+←／Ctrl+Win+→（只有一個桌面：照送，結果多一句「只有一個桌面…」） |
| 搬到另一螢幕 | `.other_screen` | Win+Shift+→ |
| **新的桌面** | `.new_desktop` | Ctrl+Win+D |
| ⚠ **關掉這個桌面** | `.close_desktop` | Ctrl+Win+F4（視窗搬到旁邊的桌面） |
| ⚠ **關閉視窗** | `.close` | Alt+F4 |

沒有「鎖定電腦」：Windows 不讓程式模擬 Win+L（按了沒反應的不放進來）。

**截圖**（`kit.capture`）

| 項目 | id | 鍵 |
|---|---|---|
| 截一塊（進剪貼簿） | `kit.capture.snip` | Win+Shift+S |
| 整個螢幕到剪貼簿 | `.clipboard` | PrtScn（Windows 11 的「用 PrtScn 開啟螢幕擷取」開著時＝截一塊） |
| 整個螢幕存成檔案 | `.screen` | Win+PrtScn（「圖片\螢幕擷取畫面」） |
| 這個視窗到剪貼簿 | `.window` | Alt+PrtScn |
| **打開截圖的資料夾** | `.folder` | 網址 `shell:Screenshots`（Windows 的已知資料夾：搬到 OneDrive 的也找得到；第一次存成檔案之後才有） |
| **開始／停止錄影**、**錄下剛剛 30 秒**、**打開 Game Bar** | `.record`、`.record_last`、`.game_bar` | Win+Alt+R、Win+Alt+G、Win+G（Xbox Game Bar：公司電腦常被關掉、桌面與檔案總管錄不了、檔案很大） |

**常用編輯**（`kit.edit`；預設不佔首頁：給手勢用）

| 項目 | id | 鍵 |
|---|---|---|
| 複製、貼上、復原、重做、全選 | `kit.edit.copy`、`.paste`、`.undo`、`.redo`、`.select_all` | Ctrl+C、Ctrl+V、Ctrl+Z、Ctrl+Y（有些程式是 Ctrl+Shift+Z）、Ctrl+A |
| ⚠ **剪下** | `.cut` | Ctrl+X |
| **存檔** | `.save` | Ctrl+S |

**簡報**（`kit.slides`；選配）

| 項目 | id | 鍵 |
|---|---|---|
| 從頭放映 | `kit.slides.start` | F5（PowerPoint、LibreOffice、WPS；在瀏覽器裡 F5 是重新整理，Google 簡報用它自己的「投影播放」） |
| 下一張／上一張 | `.next`／`.prev` | PageDown／PageUp（簡報筆送的也是這兩個） |
| 黑畫面 | `.black` | B（再按一次回來） |
| 結束放映 | `.end` | Esc |
| **從這一張放映**、**白畫面** | `.from_here`、`.white` | Shift+F5、W |

擴充組那邊的「擴充組範例：簡報遙控」（`config/packs/slides.toml`）是同一組鍵的**擴充組寫法範例**——決定（v0.4.0 整合）：**留著、名字說清楚**，
不拿掉。要用簡報的鍵就開這一組（只送給簡報軟體與瀏覽器、跟著版本更新）；那一組是給人照著寫自己的擴充組、也讓 0.3.0 加過它的人「再加一次」
認得出已經有的（id 不改，`test_packs.py` 釘住）。P5 的 `test_packs.py`、P10 的 `test_controls.py`、e2e 的擴充組那一段照舊拿它當內建的那一組；
`test_packs.py::test_the_builtin_pack_is_only_the_format_example` 守著它的名字與說明指到這一組、這一組送得出它的每一個鍵。

### 從啟動器按：讓開、把焦點還回去、才送（`kitsend.hand_back`）

手勢觸發的鍵本來就送到最前面的視窗。**從啟動器按**的不一樣：外殼收起要先播 0.28 秒的「沉下去」才縮成一條，縮成一條的視窗**還拿著焦點**。
所以送給別的視窗的快捷鍵（執行之後＝收起的那些，P5 的 `after_run`）：

1. P5 先叫收起（`Dispatcher._hide_first`）；
2. **等它真的不見**（`kits.launcher_showing` 變成否，最多再等 0.6 秒，不見之後再 0.05 秒讓畫面重畫）——截圖不會拍到它；
3. **把焦點還給叫出之前在最前面的那個視窗**（P3 的 `system.give_back_focus`）——Alt+F4 關的是你的視窗、Win+← 搬的是你的視窗；
4. 還不回去（不知道是哪一個、它不在了）而且 GestureToy 自己還在最前面 → 對最前面那個視窗做的鍵（Win+←、Alt+F4、Ctrl+…、F5）**沒送出**
   （不送給自己）；顯示桌面、所有視窗、換桌面、截一塊、PrtScn 這種 Windows 殼層自己處理的鍵照送（`kitsend.ANYWHERE`）；
5. 送。

「最前面是不是瀏覽器」看的也是同一個視窗（`kitsend.target`：現在最前面的、不是 GestureToy 自己的；GestureToy 在最前面＝叫出之前的那一個）。
所以啟動器是瀏覽器的 app 視窗（沒有 WebView2 時的退路）也不會被當成「最前面是瀏覽器」。

### 上一頁／下一頁＝滑鼠側鍵（`mouse.back`、`mouse.forward`）

照研究（v040-experience.md 第 10 節第 8 條）：送滑鼠的側鍵（X1／X2），**送到游標底下的視窗**——不用切過去、檔案總管也認、
在別的程式裡不會變成別的意思，所以不檢查最前面是什麼（`[kit.foreground] skip`）。是內建動作（`config.MOUSE_ACTIONS`，`type = "mouse"`，
你的設定檔不能自己造；可以綁手勢、放進你自己的選單）。從啟動器按：先收起（游標可能就在啟動器上）。游標底下是系統管理員的視窗＝沒送出。
用的是跟空中滑鼠同一個滑鼠（`platform/mouse.py`；dry-run 只記下來）。

### 建議的手勢（預設一個都不綁；精靈的推薦排第一個，P8）

| 組 | 手勢 | 動作 | 為什麼 |
|---|---|---|---|
| 瀏覽器 | 食指停一下往左滑／往右滑（`fingers.1000.swipe_left`／`_right`） | 上一頁／下一頁 | 研究；方向就是意思 |
| 瀏覽器 | 比 V 往右滑／往左滑（`motion.v_swipe_right`／`_left`） | 下一個／上一個分頁 | 兩根手指＝比一頁大一層 |
| 視窗與桌面 | 準備後向左滑／向右滑（`motion.swipe_left`／`_right`） | 上一個／下一個桌面 | 0.3.0 的預設（擁有者的用法），一鍵套用 |
| 視窗與桌面 | 雙手拉開／靠近（`two.spread`／`two.together`） | 最大化／還原（最小化） | 拉開＝變大 |
| 截圖 | 比 V 停住（`pose.v_sign`） | 截一塊 | |
| 常用編輯 | L 形停住（`pose.l_shape`） | 複製 | |
| 常用編輯 | 準備後往前推／往回拉（`motion.push`／`motion.pull`） | 貼上／復原 | 會改東西：只給**要先準備**的（2.2 第 4 條）；不給向下滑（放下手很像下滑） |
| 簡報 | 食指停一下往右滑／往左滑 | 下一張／上一張 | |

沒有建議手勢的項目（重新整理、縮放、網址列…）：從球裡點、用「操作與按鍵」綁快捷鍵，或精靈自己推薦。同一個手勢可以出現在兩組的建議裡
（食指左右滑：瀏覽器、媒體、簡報），先綁的那一組贏、後面的「綁上」是灰的。

### 要在 Windows 上驗的（發版前的 M10，trial-week.md）

Linux 上只驗得到 dry-run 的按鍵序列與順序；下面這些只能在真的 Windows 上看：

- 每一個預設項目做的事跟名字一樣（M10），**記事本在前面時瀏覽器組不送鍵**；
- 從啟動器按：收起之後焦點真的回到原本的視窗（`restore_foreground`）、截圖裡沒有啟動器（含 Win+Shift+S 凍結畫面的那一下）；
- 側鍵：`SendInput` 的 X1／X2 在 Chrome、Edge、Firefox、檔案總管是上一頁／下一頁；
- Ctrl+= 在非美式鍵盤上也是放大（VK_OEM_PLUS）；
- 只有一個桌面時 `desktop_count()` 讀到 1（登錄的 `VirtualDesktopIDs`；Windows 10 可能讀不到＝不說）；
- `shell:Screenshots` 打得開（還沒截過圖時 Windows 會說找不到：這一項預設收起）；
- Xbox Game Bar 的三個鍵（預設收起）。

沒過的單一項目照 §11.5：收起來（`[kit] hidden`）或拿掉，不留按了沒反應的。
