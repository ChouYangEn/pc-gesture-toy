# 內建工具組（kit）：做好的球，跟著新版本更新

> v0.4.0（P5 做機制；每一組的內容是 P6、P7 的）。設計：[plans/v040-experience.md](plans/v040-experience.md) 1.2～1.12、3.2；
> 約定：[plans/v040-contract.md](plans/v040-contract.md) 7.1、7.2。程式：`gesture_toy/kits.py`；檔案：`config/kits/<組>.toml`。

目錄：[跟擴充組的差別](#跟擴充組的差別) · [你的設定](#你的設定kits) · [寫一組](#寫一組configkits組toml) ·
[升級](#升級少一項多一項改名) · [沒送出](#沒送出) · [執行之後](#執行之後after_run) · [規矩](#規矩teststest_kitspy-守著) ·
[給寫程式的人](#給寫程式的人api)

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
"fingers.1000.swipe_left" = "kit.browser.back"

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
skip = ["kit.browser.back"]    # 不檢查的項目（滑鼠側鍵：送到游標底下的視窗）
option = "any_app"             # [kits.browser] any_app = true 時不檢查（KIT_OPTIONS 要登記成 bool）

[launcher]
items = ["kit.browser"]

[[actions]]
id = "kit.browser"
type = "menu"
label = "瀏覽器"
icon = "globe"
color = "#60a5fa"
items = ["kit.browser.refresh", "kit.browser.close_tab", "kit.browser.downloads"]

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
- `hide`（整個藏起來、連那條光也不留）：現在跟 `collapse` 一樣叫 `ui_hide`；外殼分得出兩者之後（P3／S-A）再分開。
- `stay` 的快捷鍵要送給別的視窗但啟動器有焦點時「先把焦點還回去」：S-A 的事（`platform.restore_foreground`）。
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

- **P6**：補完 `browser`／`windows`／`capture`／`edit` 四個檔（現在是空殼：幾項安全的鍵），`config/packs/slides.toml` 換成
  `config/kits/slides.toml`（`home = false`、`default = false`、`[kit.foreground]` 加簡報軟體）、`dev`（唯一能有 `command` 的組）。
  側鍵 `mouse.*` 寫進 `[kit.foreground] skip`；換分頁、捲頁改 `after_run = "stay"` 要等 S-A。
- **P7**（做完了，docs/media.md「聲音」）：`media.toml`、`sound.toml`（項目是內建的 `sound.volume_up`／`volume_down`／`volume_mute`／`mic_mute`，
  P5 空殼的 `kit.sound.*` 寫在 `renamed`）；播放器不支援、沒有在播、讀不到麥克風＝結果帶 `skipped=True`；
  `[kits.media] thumbnail`（預設 true：`KIT_OPTION_DEFAULTS`，設定畫面照它顯示）由 `media.controller.media_orbs` 讀。
- **P8**：精靈的「＋ 新增到這裡」→ `kits_extra add`；「內建的工具」＝`describe()` 的每一組每一項（沒開的組的項目也能綁）。
- **P11**：導覽第 4 張 → `kitsChooser`＋`kitsFirstRun`；「常用」的使用次數照動作 id 記（工具組的項目就是它的 `kit.*`／`media.*` id）。
