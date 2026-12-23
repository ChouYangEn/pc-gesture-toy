# 手的狀態：接手中／暫停／關（presence）

> v0.4.0 的 P1。程式：[`gesture_toy/gestures/presence.py`](../gesture_toy/gestures/presence.py)；
> 設計：[plans/settings-redesign.md](plans/settings-redesign.md) §11、[plans/v040-experience.md](plans/v040-experience.md) 第 4 節、
> [plans/camera-controller.md](plans/camera-controller.md) 4.1；契約：[plans/v040-contract.md](plans/v040-contract.md)。
> 測試：`tests/test_presence.py`（§11.10 的 18 條、4.3 的 6 條、A6），`tests/test_navigator.py`、`tests/test_hands.py`。

## 給使用者：一句話

**手放下或移出畫面＝暫停**（剛剛選到哪裡、游標在哪裡都留著）；手回來先穩一下（0.4 秒）就接著用，**帶著捏回來的那一下不算**。
想在畫面裡「拿起滑鼠」：握拳 0.3 秒（握著拳可以把手移回中間，再張開）。真的要停：Esc、雙手張開停住、Ctrl+Alt+M、停止鈕。

## 一個模型

用手選（捏住拖）、空中滑鼠、手勢盒的捏、滑動全部問同一個地方，不再各自數「手不見多久」。

| 整體（`state`） | 意思 | 什麼時候 |
|---|---|---|
| `off` | 沒有連續的控制開著（啟動器收著、空中滑鼠沒開），或鏡頭關了（`reason = "camera"`） | |
| `engaged` | 手正在控制（`mode`：`nav` 選、`mouse` 滑鼠、`scroll` 捲） | 擁有者的手在畫面裡、穩住了 |
| `paused` | 功能開著，但手不在或手說了「等一下」；**剛剛的狀態都留著** | 見下表的 `phase`／`reason` |

每一隻手：`away`（不在）→ `settling`（對位：在畫面裡、不是握拳、不在邊緣帶、不在鍵盤帶，穩 0.4 秒）→ `present`（接手中）
→ 看不到了 → `grace`（寬限：0.3 秒內回來當作沒離開；抓著東西時見「拖曳寬限」）→ 超過寬限 → `away`。

事件 `presence`（也在 `/api/state` 的 `presence`）。契約的欄位：`state`、`mode`、`hand`（擁有者）、`occupied`、`edge`、`reason`；
P1 加的：`phase`、`hold`、`keep_open`。

| `phase` | `state` | `reason` | 畫面可以說 |
|---|---|---|---|
| `off` | off | `""`／`camera`／空中滑鼠停下來的原因（`esc`、`both_palms`…） | |
| `locked` | paused | `locked` | 暫停全部手勢（⏸） |
| `wait` | paused | `wait` | 等你的手（這個 mode 裡還沒接手過） |
| `away` | paused | `lost`／`released` | 暫停中：手回到鏡頭前就繼續（`released`＝拖曳在這裡放開了） |
| `settling` | paused | `settling` | 對位中（0.4 秒） |
| `fist` | paused | `fist` | 握拳了：張開就回來 |
| `keyboard` | paused | `keyboard` | 手在鍵盤上 |
| `far` | paused | `far` | 這隻手比你的手小很多（後面的人？） |
| `yield` | paused | `yield` | 你在用滑鼠：空中滑鼠先讓開 |
| `grace` | engaged | （在忙的原因或 `""`） | `hold` 是 true：找不到手…拖曳先停在這裡 |
| `engaged` | engaged | `""`，或 `face`／`size`／`unsure`／`reach`／`jump`（`occupied` 是 true） | 接手中；在忙時「先不動」 |

`edge`：快出畫面了（`left`／`right`／`top`／`bottom`），手在畫面四周 8% 而且正在往外走（或已經在最邊上 4%）；`[presence] edge_warning`。
`keep_open`：用手選暫停之後 `keep_open` 秒（預設 20）內啟動器先別自己收——收起的那一邊（P3 的 `shell/edge.py`、P4 的 `idle_collapse`）
問 `ext["presence"].core.keeps_open()` 或看這個欄位。

## 會留著什麼、丟掉什麼

| 東西 | 暫停時 | 回來時 |
|---|---|---|
| 空中滑鼠的游標 | 留在原地 | 從那裡**相對接續**（不跳） |
| 按著的滑鼠鍵 | 放開（同一格）；例外見「拖曳寬限」 | — |
| 還沒送出的點擊 | 取消（看不到手的時候不點） | — |
| 用手選的焦點、打開的那一疊 | 留著（網頁） | 從那一格繼續 |
| 進行中的捏 | 結束，**不進入、不執行** | 還捏著回來的要先放開 |
| 準備好的滑動（武裝） | 丟掉（手勢庫自己會留到 `arm_window`，這裡叫它丟） | 要重新準備 |

## 拖曳寬限（4.3）

拖到一半手不見了，先分「追蹤閃了」還是「手真的走了」：

| 情況 | 行為 |
|---|---|
| 手在畫面中間跟丟 | 按著的鍵繼續按著、游標定住，最多 **1.0 秒**（`DRAG_GRACE`）；`phase = grace`、`hold = true` |
| …1 秒內回來、**還捏著**、離不見的地方 ≤ 1.5 個手掌 | **接著拖**：從回來的位置、現在的游標重新算位移（不跳），不送任何放開／按下 |
| …回來、沒捏著 | 在定住的位置放開（＝拖到那裡放下） |
| …回來但離很遠 | 先在定住的位置放開，再照一般的回來流程對位（重新捏才是新的拖曳） |
| …超過 1 秒 | 在定住的位置放開，進暫停（`reason = "released"`） |
| 從邊緣出去（不見之前在邊緣帶而且往外） | 0.3 秒（`EDGE_EXIT`）後放開 |
| 握拳、Esc、雙手張開、暫停全部、實體滑鼠動了 | 立刻放開（握拳要先確認 0.3 秒） |
| 拖曳按住超過 30 秒 | 放開（`DRAG_MAX`），還捏著的要先放開才算新的 |

用手選的捏用同一套（同一個 `presence.Grace`）：選到一半追蹤閃了 ≤ 1 秒、回來還捏著＝這次捏繼續（焦點不動、不進入）；
跟丟過的那一次捏放開也不進入。

## 手在忙（4.1～4.4）

下面任何一個成立，這隻手**不觸發、不點、游標定住，但不進暫停**（不用再對位 0.4 秒），直到連續 0.3 秒都不成立：

| 原因 | 訊號 | 擋一下的手勢嗎 |
|---|---|---|
| `face` | 手掌中心在頭的區域（預設畫面 30%～70% × 0%～45%，校正過用 `[presence] face_zone`）而且（手掌 < 這隻手平常的 0.75 倍，或可信度 < 0.6），手慢 | 擋 |
| `size` | 手掌超出這隻手平常的 0.6～1.6 倍（這一次進畫面最近 10 秒的中位數；慢慢靠近、往後靠會跟上），手慢 | 擋 |
| `unsure` | 可信度 < 0.6，或 1 秒內左右手說反 2 次 | 擋 |
| `reach` | 手掌中心 > 4 個手掌／秒、抓握的手型、往畫面外或往下（伸手拿杯子、手機），而且不是準備好的滑動 | 不擋（滑動要先準備；只擋游標與捏） |
| `jump` | 一格之間跳太快（> 40 個手掌／秒：追蹤跳走、鏡頭被動到） | 不擋 |

另外：**鍵盤帶**（`[presence] keyboard_line`，校正過才有）以下的手＝暫停、手勢不執行；**遠的手**（比最近 30 秒你的手小 0.6 倍以下；
10 秒沒看到你的手就重新認）不能接手游標與用手選，一下的手勢在**同時**有你的手在時不執行（兩人入鏡）；`ignore_far_hands = false` 關掉。
**擁有權**：接手中的那隻手是擁有者，別的手要等擁有者離開 0.5 秒以上、自己穩 0.4 秒才接得走（空中滑鼠 `hand = "any"` 時；固定一隻手就永遠接不走）；
兩隻手都在時 `[presence] main_hand` 優先。**讓位**：空中滑鼠開著時，游標跟我們最近 0.5 秒送出的位置都差 8 像素以上＝你自己動了滑鼠
（不裝鉤子）：放開、讓開，實體滑鼠停 1 秒、手再穩 0.4 秒才接回。

## 設定

```toml
[presence]
main_hand = "right"          # right | left：兩隻手都在時誰先接手（空中滑鼠 hand = "any" 時）
disengage = "fist"           # fist | none：握拳 0.3 秒＝暫停（手放下永遠算離開）
keep_open = 20               # 用手選暫停之後，啟動器再開幾秒
edge_warning = true
face_guard = true
# face_zone = [0.30, 0.00, 0.70, 0.45]   # 校正過才寫（P12）
# keyboard_line = 0.9                    # 校正過才寫（P12）
ignore_far_hands = true
pause_in_games = true        # P3 看這個
```

寫死、不給調（安全）：寬限 0.3、對位 0.4、握拳 0.3、`DRAG_GRACE` 1.0、`EDGE_EXIT` 0.3、接著拖 1.5 個手掌、拖曳最長 30 秒、
邊緣帶 8%／4%、擁有者 0.5、手在忙的門檻、讓位 8 像素／1 秒。

## 給其他包（接點）

- **P2（空中滑鼠）**：現在 presence 經過 `filter_samples` 管空中滑鼠拿到哪隻手（只有擁有者、凍住的手、拿掉「捏」），
  並在兩個時候碰 `AirMouse` 的內部（`presence._air_regrab`：拖曳的起點 `press["drag_tip"]／["drag_cursor"]`＋1€ 重來；
  `presence._air_rebase`：`prev_uv`＋1€ 重來，用 `region_raw`）。讀的是 `active`、`dragging`、`press`、`pending`、`owner`、
  `sent`、`cursor`、`scroll_ref`、`mouse.position()`、`reason`。P2 改錨點、對應時把這兩個接點換成 `AirMouse` 的方法，
  也可以把自己的 `BLIP`／`SETTLE`／`OWNER_GRACE` 拿掉、只問 presence（現在空中滑鼠自己也還有一份 0.4 秒的對位，跟 presence 同時開始）。
- **P3**：`keep_open`、`[presence] pause_in_games`。
- **P4**：畫 `state`／`mode`／`phase`／`reason`／`edge`／`hold`（三處同色）；`keep_open` 時別自己收。
- **P12（校正）**：寫 `[presence] face_zone`、`keyboard_line`、`main_hand`（同一個驗證器）；手勢盒的指標「定住、移動超過半格才換格」是
  `practice.js` 的事（presence 已經讓「捏著回來」不算快速捏一下：`HandTracker.veto`）。
- **P14**：`realistic.py` 的抓頭、推眼鏡、拿杯子、兩人入鏡的軌跡接上 runtime 時，presence 會擋掉的會在 `gesture` 事件的 `suppressed`。

## 要在 Windows、真的鏡頭上驗的（P1 的手動檢查；P14 收進 trial-week.md）

| # | 做什麼 | 要的結果 |
|---|---|---|
| P1-M1 | 手離開再回來 10 次（空中滑鼠開著；＝M7） | 游標 0 次跳動、0 次點擊；指示：暫停（琥珀）→ 對位 → 接手中 |
| P1-M2 | 拖 5 個檔案，拖的途中手快速移動到追蹤掉格 | 掉格時不會放開；記下跟丟的長度分布，定 `DRAG_GRACE`（0.5～1.0） |
| P1-M3 | 握拳 20 次、捏 20 次（另外三指放鬆、也試三指收起的「緊捏」） | 握拳都變成暫停、捏都不是；分不開就把預設改成 `disengage = "none"` |
| P1-M4 | 側面、背光、動態模糊下比手勢 5 分鐘 | 「看不清楚」（`unsure`）不常出現；可信度的門檻 0.6 要量 |
| P1-M5 | 抓頭、推眼鏡、撥頭髮、喝水、拿手機各 1 分鐘（預設綁定、空中滑鼠開與關） | 0 個執行的動作、0 個點擊；鏡頭很低、在頭的區域前操作的人不會一直被擋 |
| P1-M6 | 空中滑鼠開著時用實體滑鼠；125%／150% 縮放、兩個螢幕 | 一動實體滑鼠就讓開、放開按著的鍵；空中滑鼠自己動游標時**不會**被當成實體滑鼠 |
| P1-M7 | 第二個人站在後面揮手、捏 | 接不走游標、不觸發；自己往後靠（手變小）還能用 |
| P1-M8 | 校正鍵盤帶後打字 1 分鐘 | 0 點擊、0 觸發 |
| P1-M9 | 手往畫面邊走、往回走 | 往外有預警（不閃）、往回沒有；從邊緣出去的拖曳 0.3 秒內放開 |
| P1-M10 | 往上滑叫出啟動器 20 次（結束的地方在頭的區域） | 成功率跟 `face_guard = false` 一樣（手在忙不能擋掉叫出） |
