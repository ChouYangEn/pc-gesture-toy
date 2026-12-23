# v0.4.0 的驗收：A1～A18（自動）與 M1～M13（手動）

「可以給陌生人用」的條件寫在 [plans/v040-experience.md](plans/v040-experience.md) 5.5；這份說**在哪裡量、怎麼跑、現在幾分**。

| | 在哪裡 | 誰跑 |
|---|---|---|
| A1～A18（合成的手、dry-run） | `tests/test_everyday.py`＋各包自己的測試檔 | 每一次 `python -m pytest`；整理成表：`python tools/acceptance_report.py` |
| A8、A10、A14、A15、A16 的網頁那一半 | `tests/e2e/e2e.cjs` 裡標了 `// A8` 之類的那一步 | `GESTURE_TOY_E2E=1 python -m pytest tests/test_e2e.py` |
| M1～M13（真人、真鏡頭、Windows） | [trial-week.md](trial-week.md) | 擁有者，發版前一輪 |

## 怎麼跑

```powershell
python tools/acceptance_report.py              # 跑 test_everyday.py＋各包的測試檔，印 A1～A18、§4、字串 的表（約 45 秒）
python tools/acceptance_report.py --only A3    # 只看某幾條
python tools/acceptance_report.py --json acceptance.json
python -m pytest tests/test_everyday.py -rxX   # 一樣的測試，pytest 的樣子（xfail 的原因寫著在等哪一包）
```

`test_everyday.py` 自己約 30 秒（A3、A4 各 13 分鐘的日常動作、A17 的 1000 次捏、A1 的 200 個人都照 5.5 寫的量）。
改別的東西、想快一點：`python -m pytest --ignore tests/test_everyday.py`；併回、發版前一定整套跑。

表上的狀態：**過**／**沒過**（真的退步，要修）／**等 Pn**（標了 xfail，等那一包併回）／**網頁**（只在 e2e）。
有 `XPASS`＝其實已經過了：把那個 `pending(...)` 拿掉。

## 怎麼量的

全部走**跟鏡頭一樣的路**：`runtime._on_frame`（HandTracker → 手勢庫 → 用手選／空中滑鼠 → 綁定），設定是全新安裝的種子
（`config/actions.example.toml`＝**預設綁定**，P5 換種子之後自動跟著換），平台是 DryRunPlatform、滑鼠是 DryRunMouse。
真的要執行的動作攔下來數、不跑。軌跡全部決定性（`SEED = 0`）：同一份程式一定量到同一個數字。

產生器在 `gesture_toy/gestures/library/realistic.py`（純 Python，給 seed）：

| | 內容 | 給哪幾條 |
|---|---|---|
| `EVERYDAY`（13 種日常動作） | 抓頭、推眼鏡（食指推／捏鏡框）、撥頭髮、喝水、拿手機（看／講電話）、打字（兩手在畫面下緣）、講話比手畫腳、伸懶腰、兩人入鏡（後面的人的小手）、調整坐姿與動到螢幕、托腮、用真的滑鼠、累了（手往下沉、甩手） | A3、A4 |
| `CONDITIONS` | 暗（15 fps、雜訊、信心分數低、掉一成）、動態模糊、掉格（每 3 格掉 1 格＋一陣一陣的）、左撇子（鏡像） | A2、§4 |
| `condition_swipe_set`、`small_swipe`、`finger_swipe_set`、`prompt_swipe` | 同樣的條件下的向上滑；累了手肘放桌上的小滑動；比 V 往上滑（第二個預設的叫出）；圈圈跑滿就滑的人 | A1、A2、A16、§4 |
| `pinch_set`（snap、lazy、adjust、hold）、`index_pinch_stream` | 快捏快放、放開後只鬆到「放鬆」的、捏住上下調位置、捏住不動；20 個人各捏 50 次 | A7、A17 |

`synth.py` 多了 `Track.score`（信心分數）、`drop_every`、`drop_bursts`、`pan`、`mirror`、`dim`、`concat`；沒寫 `score` 時產生的畫面
跟以前一模一樣（既有的測試數字不變）。

**合成的手不是 MediaPipe**：被擋住、反光、袖子、真的動態模糊、真人的抖動都只是近似。這裡過了不代表真鏡頭會過——所以有 M1～M13。

## 給各包與 integrator 的約定

- 測試名 `test_aNN_…`＝第 NN 條；`test_s4_…`＝第 4 節的難條件；`test_wording_…`＝畫面的字；`test_gen_…`＝產生器本身。
  量到的數字用 `numbers(record_property, …)` 記（`n_` 開頭的跨參數加總）。新增驗收測試照這個命名，`test_gen_every_acceptance_test_is_a_row_of_the_report` 會檢查。
- **一包併回之後**：跑 `python tools/acceptance_report.py`，把那一包的 `pending("Pn", …)` 拿掉（XPASS 的那些）；還沒過的留著、改原因。
  `A3_KINDS`、`A4_KINDS`、`DRAG_CASES` 是逐項標的，過了就改回純字串。
- **網頁才量得到的**（A8 精靈的點擊數、A10 440 px 每一頁、A14／A15 的反應時間、A16 的快選環／搜尋）：負責的包在 `tests/e2e/e2e.cjs`
  那一步旁邊寫 `// A8`（A10、A14…）；`test_a08_a10_a14_a15_a16_have_a_tagged_e2e_step` 只確定那一步在。
- 各包自己的測試檔也算進那一條（表上「各包的測試檔」）：A5 `test_presence.py`（P1）、A13／A9 `test_kits.py`（P5）、
  A17 `test_mouse_buttons.py`／`test_cursor_realism.py`（P2）、A18 `test_myfiles.py`（P9）／`test_history.py`（P11）。
- 門檻不准為了過而放寬；產生器改了要說明為什麼比較像真人（docstring），不是為了讓某一條過。

## 開工時（基準 6531090）量到的

| # | 狀態 | 數字 |
|---|---|---|
| A1 | 過 | 200 個人往上滑、收起來時一次就叫出：**91%**（左手 91%、右手 91%；左撇子 92%）；比 V 往上滑 91%——兩個都離 90% 很近 |
| A2 | 過 | 每 3 格掉 1 格：94.5% |
| A3 | 等 P5、P1 | 13.6 分鐘日常動作：**17 個動作**（撥頭髮、喝水、後面的人＝左右滑；講話＝右滑＋暫停手勢）、2 次「進入」（打字）、1 次展開（拿手機）；13 種裡 7 種是 0 |
| A4 | 等 P1、P2 | 空中滑鼠開著：43 個點擊（25 個右鍵：托腮、推眼鏡、講話）；13 種裡 6 種是 0 |
| A5 | 等 P1、P2 | 4.3 的六條：追蹤閃一下就放開（0.03 秒），接著拖、1.0 秒寬限、邊緣 0.3 秒寬限都還沒有；presence 是空殼 |
| A6 | 過 | 七種暫停／關之後都沒有按著的鍵 |
| A7 | 過 | 快捏快放 100%（60 次）；捏住調位置／不動再放開誤進入 0（80 次）；**放開後只鬆到「放鬆」的人 85%**（40 次） |
| A9 | 過 | 種子首頁 19 項：19 成功、0 錯誤、0 個有後果的鍵（4 個 `command` 是種子的；P5 的新種子沒有） |
| A11 | 等 P13 | 例外 → 狀態「出錯了」＋OpenCV 的英文原文（要「關」＋人話＋重試） |
| A12 | 過 | 一份加料的 0.3.0 設定檔：讀得進來，綁定、首頁、動作、數字都一樣 |
| A14 | 等 P4 | Python 那一半：觸發那一格 p95 0.22 ms（網頁那一半還沒有） |
| A16 | 等 P10、S | 直接手勢：張開停住 → 送出 p50 0.93 秒、p95 1.07 秒 |
| A17 | 等 P2 | 食指捏 1000 次：左鍵 991、右鍵 0、中鍵 0 |
| A18 | 等 P9 | 紀錄與隱私（P11）過：`history = "off"` 硬碟上 0 筆、`keep` 只有 id（沒有網址、路徑、指令）、`session` 結束後沒有 `history.jsonl`（`test_history.py`）；我的東西等 P9 |
| §4 | 等 P13、P1、P5 | 暗的時候向上滑 **68%**、模糊 85%、累了手肘放桌上 88%（各 40 個人）；難條件下的日常動作（每一種 6 秒）2～4 個誤觸 |
| 字串 | 等 P4、P12、契約 | 「解鎖」「手勢鎖」還在 app.js 8、settings.js 8、practice.js 26、orbs.js 2、nav.js 1 處 |

A8、A10、A15 還沒有東西可以量（精靈、440 px 的檢查、叫出的反應時間都還沒併回）；A13 只有「指到不存在的組、項目不是錯誤」
（P0 已經接上）過了，合併與保留使用者的修改等 P5。

**這些數字說的事**（要不要改預設，先在真鏡頭上看 M4～M7b）：

- 講話比手畫腳時兩手攤開停住會觸發「暫停手勢」，一拍一拍的手也會準備好再滑出去——「要先準備」擋不住講話的手，P1「手在忙」的
  四個條件（臉、大小、可信度、快速伸手）都不是為講話的手設計的，**這一種 P1 併回後可能還是不會過**（4.5 的「會議中」是另一條路）。
- 打字的手在畫面下緣，拇指按空白鍵＝快捏快放＝「進入」：沒校正過鍵盤帶的人靠「手在忙」擋。
- 放開捏之後手指只鬆到「放鬆」（拇指尖到食指尖約 0.6 個手掌，手一轉就落進捏住 0.35／放開 0.55 兩個門檻中間）時，
  導覽以為還捏著，快捏快放只剩 85%——真人的手是不是這樣，看 M6、M7b。
- 暗的時候（15 fps）向上滑只剩 68%：4.7 的自動放寬（Should）沒做的話，版本說明要寫。
