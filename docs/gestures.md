# 手勢庫：可以綁的手勢、自訂手勢、給整合的 API

程式在 `gesture_toy/gestures/library/`，測試是 `tests/test_library_*.py`。
舊的偵測器（`gestures/detector.py`）只認「張開手掌武裝 → 四個方向滑動」；這個手勢庫把能綁的手勢擴充成
**70 個內建手勢（30 個基本＋40 個手指組合滑動）＋使用者自己錄的手勢**，並且維持同一套「不要誤觸」的原則
（→ [research.md](research.md)）。

- **純 Python、不 import MediaPipe／OpenCV**：吃的是每一格的手部關鍵點（0～2 隻手、各 21 個 3D 點），
  所以 Linux 與測試都能完整跑；鏡頭只是把點餵進來的其中一個來源。
- **一個入口**：執行時每一格呼叫 `GestureEngine.update(frame)`，拿回這一格的事件。
- **一份目錄**：`catalog()` 是單一真理——設定畫面的綁定選單、練習模式的說明、引擎的預設參數都讀它。
- **只評估有綁的手勢**：`enabled` 只放有綁動作的手勢 id，其他偵測器不跑。
- **已經接進 GestureToy**（見最後「接進 GestureToy」）：目錄的 id 就是設定檔 `[gestures.bindings]` 的正式名稱，
  設定畫面「手勢」列出全部、錄自訂手勢，練習場顯示 `engine.snapshot()`。

不用鏡頭看它在做什麼：

```powershell
python -m gesture_toy.gestures.library --demo            # 合成的手做一串動作，印出觸發的手勢
python -m gesture_toy.gestures.library --demo --phases   # 連 start／hold／end 都印
python -m gesture_toy.gestures.library --catalog         # 目錄（JSON）
python -m gesture_toy.gestures.library --bench           # 每一格花多少時間
```

## 目錄

「前提」：**先武裝**＝先張開手掌、停住 0.5 秒（`arm_hold`，跟舊偵測器一樣的離合器），之後 2.5 秒內做才算（`arm_window`；靈敏度「一般」「嚴格」是 2 秒，都可以在 `[gestures]` 改）；
寫一個姿勢的＝要先比那個姿勢（例如畫圈要先比食指）。參數的單位：秒、手掌大小的倍數（`min_distance` 是畫面高度的倍數）、度。

### 靜態手勢

停住 `hold` 秒才觸發一次；要放掉再比才會再觸發。手要大致停住（晃動 < 0.5 個手掌、大小變化 < 20%），
所以「邊走邊變」的手不會誤觸。

| id | 名稱 | 怎麼做 | 誤觸風險 | 建議用途 | 預設參數 |
|---|---|---|---|---|---|
| `pose.open_palm` | 張開手掌 | 五指張開、掌心朝鏡頭，停住 | 中：跟武裝是同一個手勢。停 0.5 秒先武裝（之後可以滑動、推、拉），停滿 1.5 秒才算這個 | 叫出／收起啟動器 | hold=1.5、cooldown=1.0 |
| `pose.fist` | 握拳 | 四指握起、大拇指收在外側，停住 | 中：拿東西、托腮時手常常是握著的；停住時間別設太短 | 暫停、確認 | hold=0.8、cooldown=1.0 |
| `pose.point` | 食指 | 只伸出食指，其他手指與大拇指收起 | 中：指東西時很自然；也是畫圈的起手式 | 選取、下一個 | hold=0.6、cooldown=1.0 |
| `pose.v_sign` | 比 V | 伸出食指與中指，其他收起 | 低 | 截圖、切換模式 | hold=0.6、cooldown=1.0 |
| `pose.three` | 三 | 伸出食指、中指、無名指，大拇指壓住小指 | 中：無名指很難單獨伸直，人做起來不穩 | 第三個常用功能 | hold=0.6、cooldown=1.0 |
| `pose.four` | 四 | 四指伸直、大拇指收進掌心 | 中：大拇指是最不準的一根，跟「張開手掌」最常互相誤認 | 第四個常用功能 | hold=0.6、cooldown=1.0 |
| `pose.thumbs_up` | 讚 | 握拳、大拇指朝上（手側一點對鏡頭） | 低 | 確認、喜歡、音量加 | hold=0.6、cooldown=1.0 |
| `pose.thumbs_down` | 倒讚 | 握拳、大拇指朝下 | 低 | 取消、音量減 | hold=0.6、cooldown=1.0 |
| `pose.ok` | OK | 大拇指與食指圈成圈，其他三指伸直 | 低：圈圈正對鏡頭最準；側面時容易變成「捏」 | 確認、播放 | hold=0.6、cooldown=1.0 |
| `pose.pinch` | 捏 | 大拇指與食指指尖碰在一起，其他手指輕輕收起 | 中：拿筆、拿小東西的手指也是捏著的 | 點一下、抓取 | hold=0.6、cooldown=1.0 |
| `pose.rock` | 搖滾 | 伸出食指與小指（大拇指隨意） | 低 | 播放音樂、派對模式 | hold=0.6、cooldown=1.0 |
| `pose.call_me` | 打電話 | 伸出大拇指與小指，其他收起 | 低 | 開通訊軟體、打電話 | hold=0.6、cooldown=1.0 |
| `pose.l_shape` | L 形 | 伸出食指與大拇指成直角，其他收起 | 低 | 開瀏覽器、上一頁 | hold=0.6、cooldown=1.0 |

### 動態手勢

| id | 名稱 | 怎麼做 | 前提 | 誤觸風險 | 建議用途 | 預設參數 |
|---|---|---|---|---|---|---|
| `motion.swipe_up` | 向上滑 | 往上滑（滑出畫面上緣也算） | 先武裝 | 低 | 叫出啟動器、上一個 | 左右的距離打 `up_scale`（0.85）折：distance=1.19、stroke_distance=0.98、min_distance=0.102，其他同下 |
| `motion.swipe_down` | 向下滑 | 往下滑 | 先武裝 | 中：放下手的動作很像下滑；不建議綁重要的動作 | 收起、下一個 | 同下 |
| `motion.swipe_left` | 向左滑 | 往左滑（畫面上的左） | 先武裝 | 低 | 切到左邊的虛擬桌面、上一首 | distance=1.4、time=0.45、stroke_distance=1.15、stroke_time=1.0、stroke_speed=1.4、exit_ratio=0.65、min_distance=0.12、axis_ratio=1.6、blur_ratio=0.6、cooldown=0.8（`sensitivity = "easy"`） |
| `motion.swipe_right` | 向右滑 | 往右滑（畫面上的右） | 先武裝 | 低 | 切到右邊的虛擬桌面、下一首 | 同上 |
| `motion.push` | 往前推 | 手掌朝鏡頭推近（變大 1.3 倍） | 先武裝 | 中：前後只能從手變大變小看出來；手往前傾也會變大 | 開啟、播放／暫停 | ratio=1.3、time=0.6、max_shift=0.8、cooldown=0.8 |
| `motion.pull` | 往回拉 | 手掌往後拉遠 | 先武裝 | 中：手放下或往後靠也會變小 | 關閉、返回 | 同上 |
| `motion.circle_cw` | 順時針畫圈 | 伸出食指，在空中畫一整圈（畫面上看是順時針） | `pose.point` | 低 | 音量加、重新整理 | min_turn=300、min_radius=0.5、roundness=0.4、min_time=0.35、max_time=2.0、cooldown=1.0 |
| `motion.circle_ccw` | 逆時針畫圈 | 同上，逆時針 | `pose.point` | 低 | 音量減、復原 | 同上 |
| `motion.wave` | 揮手 | 張開手掌左右揮動兩下以上 | — | **高**：視訊時跟人打招呼就會觸發；只綁無害的動作 | 打招呼、喚醒 | amplitude=0.6、reversals=3、window=1.6、cooldown=1.5 |
| `motion.v_swipe_left` | V 手勢左滑 | 比 V 停一下（0.2 秒），快速往左滑 | `pose.v_sign` | 低 | 上一首、上一頁（不必先武裝） | hold=0.2、distance=1.3、min_distance=0.1、time=0.45、axis_ratio=1.6、blur_ratio=0.6、cooldown=0.8 |
| `motion.v_swipe_right` | V 手勢右滑 | 比 V 停一下（0.2 秒），快速往右滑 | `pose.v_sign` | 低 | 下一首、下一頁 | 同上 |
| `motion.pinch_drag` | 捏住拖曳 | 捏住之後移動手，放開結束（**連續，沒有 fire**） | `pose.pinch` | 中：拿東西時也會捏 | 捲動、拖曳、調音量 | confirm=0.1、release=0.12、min_cutoff=1.0、beta=1.0 |

滑動的門檻**直接讀舊偵測器的 `DetectorConfig` 預設值**（`test_swipe_thresholds_match_the_old_detector` 守著），
「算不算滑動」兩邊交給同一個裁判（`gestures/strokes.py`），所以手感一樣、練習場說的原因跟真的觸發一致。
四個滑動怎麼判、為什麼這樣定，見下面「滑動為什麼難」。

### 手指組合滑動

食指、中指、無名指、小指任一種「伸出／收起」的組合（**大拇指不管**），**停住 0.2 秒**，快速往**上、左、右**滑。
15 種組合（2×2×2×2 扣掉四根都收起的 0000）× 3 個方向＝45 種，每一種都能綁不同的動作，也都能只綁左手或右手
（`left.fingers.1000.swipe_right`）。程式在 `library/finger_swipes.py`，測試是 `tests/test_library_fingers.py`。

- **名字** `fingers.<組合>.swipe_<方向>`：`<組合>` 是四個 0／1，**依序是食指、中指、無名指、小指**（1＝伸直），
  例如 `fingers.1100.swipe_up`＝食指＋中指（比 V）往上滑、`fingers.1001.swipe_left`＝食指＋小指（搖滾）往左滑；
  方向是畫面上的方向（`up`、`left`、`right`）。名字是固定的（四位數的組合不會變），中文名稱照手指拼出來（「食指＋中指 上滑」）。
  寫錯的名字（`0000`、不是四位、不是 0／1、`swipe_down`）讀設定檔時會說錯在哪。
- **停住就是離合器**：同一個組合、手大致不動，停 `hold` 秒（預設 0.2）才準備好；之後從停住的那一點滑出去才算。
  所以不必先張開手掌武裝，也不會因為「比著某個手型順手一揮」就觸發。離開停住的地方太久（超過一筆的時間）還沒滑成、
  或滑了但沒成（太慢、太短、斜掉），這次準備就作廢（要再停一次；收手不會變成反方向）。
- **滑多遠、多快跟主滑動同一組數字、同一個裁判**：直接讀 `motion.swipe_<方向>` 的參數（`[gestures]` 的 `sensitivity`、
  `swipe_distance`、`swipe_time`、`stroke_*`…，`[gestures.params]` 調了主滑動也一起變），算不算也是同一個
  `strokes.SwipeJudge`（`motions.judge_for`）：快的一下、完整的一筆（慢一點、短一點也行）、滑出畫面、動態模糊，
  所以手指組合跟武裝滑動一樣好滑（`test_a_slower_complete_stroke_counts_like_the_armed_swipe`、
  `test_swiping_up_out_of_the_top_counts`）。逐個手勢能調的只有 `hold` 與 `cooldown`。
- **跟原本的手勢是同一下動作的不重做**：四指全開（`1111`）就是張開手掌——它往上／左／右**就是** `motion.swipe_*`
  （先張開手掌停 0.5 秒武裝的那一套）；`1100` 往左／右**就是** `motion.v_swipe_left`／`_right`。
  這 5 個名字是別名：設定檔寫 `fingers.1111.swipe_up` 讀進來就是 `motion.swipe_up`，同一下動作只有一個偵測器在看、只觸發一次。
- **往下滑不做**：比完任何手勢把手放下、往上滑完把手收回來，都是「停住的手型往下快速移動」，跟真的往下滑分不開
  （舊的「V 手勢上下滑」也是因為這樣沒做）。往下的動作只拿來用掉這次準備：放下手再馬上舉起來不會被當成往上滑。
- **一個動作只算一個**：觸發之後同一隻手的反方向 1 秒內不算（滑完把手收回來）；別的手勢先觸發了（例如比 V 停滿 0.6 秒＝`pose.v_sign`），
  要先換個手型再比；捏著（大拇指碰食指，例如 OK）不算組合（那是捏、拖曳、縮放的事）。
- **快速移動時看錯手指**：動態模糊最常把無名指、小指看錯。滑的途中看成別的組合 0.3 秒內、判不出來 0.5 秒內都還算原本的組合；
  停住的時候則不讓步（換了組合就重新計時；已經準備好了、手還停著就換組合，0.15 秒後改算新的組合），所以手型一直變來變去不會觸發。
- **比食指（`1000`）又開著畫圈時**：滑到了再多看 0.1 秒，路線一直轉彎＝在畫圈，不算滑動（畫圈照常）；所以這時要滑得直一點、晚 0.1 秒觸發。

| 組合 | 伸出的手指 | 上滑 | 左滑 | 右滑 | 誤觸風險／好不好比 |
|---|---|---|---|---|---|
| `1000` | 食指 | `fingers.1000.swipe_up` | `fingers.1000.swipe_left` | `fingers.1000.swipe_right` | 中：指東西時很自然；也是畫圈的起手式：開著畫圈時要滑得直一點（走弧線＝在畫圈），而且晚 0.1 秒才觸發 |
| `0100` | 中指 | `fingers.0100.swipe_up` | `fingers.0100.swipe_left` | `fingers.0100.swipe_right` | 中：只伸中指是罵人的手勢：視訊、直播時小心 |
| `0010` | 無名指 | `fingers.0010.swipe_up` | `fingers.0010.swipe_left` | `fingers.0010.swipe_right` | 高：很難比：多數人的無名指沒辦法單獨伸直，鏡頭也常把它跟中指、小指看錯 |
| `0001` | 小指 | `fingers.0001.swipe_up` | `fingers.0001.swipe_left` | `fingers.0001.swipe_right` | 中：無名指常會跟著小指一起伸出來，要刻意壓住 |
| `1100` | 食指＋中指 | `fingers.1100.swipe_up` | ＝ `motion.v_swipe_left` | ＝ `motion.v_swipe_right` | 低（左右滑＝V 手勢左右滑：大拇指要收起） |
| `1010` | 食指＋無名指 | `fingers.1010.swipe_up` | `fingers.1010.swipe_left` | `fingers.1010.swipe_right` | 高：很難比：中指要壓住、無名指要伸直，鏡頭常看錯 |
| `1001` | 食指＋小指 | `fingers.1001.swipe_up` | `fingers.1001.swipe_left` | `fingers.1001.swipe_right` | 低：跟「搖滾」同一個手型 |
| `0110` | 中指＋無名指 | `fingers.0110.swipe_up` | `fingers.0110.swipe_left` | `fingers.0110.swipe_right` | 高：很難比：食指與小指壓住、中間兩根伸直，鏡頭常看錯 |
| `0101` | 中指＋小指 | `fingers.0101.swipe_up` | `fingers.0101.swipe_left` | `fingers.0101.swipe_right` | 高：很難比：無名指要單獨壓住，鏡頭常看錯 |
| `0011` | 無名指＋小指 | `fingers.0011.swipe_up` | `fingers.0011.swipe_left` | `fingers.0011.swipe_right` | 高：很難比：食指、中指壓住，只伸無名指與小指，鏡頭常看錯 |
| `1110` | 食指＋中指＋無名指 | `fingers.1110.swipe_up` | `fingers.1110.swipe_left` | `fingers.1110.swipe_right` | 中：無名指很難伸直、小指很難單獨壓住（跟「三」同一個手型） |
| `1101` | 食指＋中指＋小指 | `fingers.1101.swipe_up` | `fingers.1101.swipe_left` | `fingers.1101.swipe_right` | 高：很難比：無名指要單獨壓住，鏡頭常看錯 |
| `1011` | 食指＋無名指＋小指 | `fingers.1011.swipe_up` | `fingers.1011.swipe_left` | `fingers.1011.swipe_right` | 高：很難比：中指要單獨壓住，鏡頭常看錯 |
| `0111` | 中指＋無名指＋小指 | `fingers.0111.swipe_up` | `fingers.0111.swipe_left` | `fingers.0111.swipe_right` | 中：食指壓住、其他三根伸直；大拇指碰到食指（OK）時算捏，不算這個 |
| `1111` | 四指全開 | ＝ `motion.swipe_up` | ＝ `motion.swipe_left` | ＝ `motion.swipe_right` | 就是武裝後的滑動：先張開手掌（含大拇指）停 0.5 秒 |

「高」在這一族主要是**很難比穩**：無名指沒辦法單獨伸直、中指或無名指要單獨壓住的組合，多數人做起來會帶到旁邊的手指，
鏡頭也常看錯——不會亂觸發，但會時靈時不靈。好比的是 `1000`、`1100`、`1001`、`1110`、`0111`、`0001`。

### 雙手

| id | 名稱 | 怎麼做 | 誤觸風險 | 建議用途 | 預設參數 |
|---|---|---|---|---|---|
| `two.zoom` | 雙手縮放 | 兩手都捏住，拉開或靠近（**連續**送 `data.ratio`，沒有 fire） | 低 | 縮放 | confirm=0.15、release=0.12 |
| `two.spread` | 雙手拉開 | 兩手都捏住，往兩邊拉開（比例 ≥ 1.4、多了 1 個手掌） | 低 | 放大、全螢幕 | ratio=1.4、min_change=1.0、cooldown=1.0 |
| `two.together` | 雙手靠近 | 兩手都捏住，往中間靠攏 | 低 | 縮小、離開全螢幕 | ratio=0.7、min_change=1.0、cooldown=1.0 |
| `two.both_open` | 雙手張開停住 | 兩隻手都張開、掌心朝鏡頭，停住 | 低 | **停止一切、隱私模式**（關鏡頭／靜音） | hold=0.8、cooldown=1.5 |
| `two.both_fists` | 雙手握拳停住 | 兩隻手都握拳，停住 | 低：雙手同時握拳很少是無意的 | 鎖定、專注模式 | hold=0.8、cooldown=1.5 |

雙手比同一個姿勢、而且對應的雙手手勢有開時，單手的那個姿勢暫停計時（不會「雙手張開」觸發一次、左右手的「張開手掌」又各觸發一次）。

### 拿掉的手勢

| id | 為什麼不做 |
|---|---|
| `two.clap` | 拍手：兩手碰在一起的那一瞬間，MediaPipe 常把兩隻手合成一隻或整個跟丟；拍手又是最快的動作（動態模糊最嚴重），便宜鏡頭幾乎抓不到；而且跟「雙手靠近」只差在速度，容易互相誤認。 |

也刻意沒做：比「七」「八」這類要看手指交疊的姿勢（關鍵點互相遮住時不穩）、「上下揮手」（跟放下手太像）、
手指組合的**往下滑**（跟「比完手勢把手放下」分不開；往上滑有做：要先停住 0.2 秒再滑，見上面「手指組合滑動」）。

## 滑動為什麼難（擁有者回報：「往上拉超級困難」）

**量出來的原因**：舊規則是「武裝之後，任何 0.45 秒內走 1.6 個手掌、夠直」。把比較像真人的滑動
（`gestures/library/realistic.py`）走一遍跟鏡頭一樣的路（`HandTracker` → `link` → 手勢庫，`gestures/swipelab.py`），
舊規則的成功率只有：**往上 37%、往左 48%、往右 58%**（每個方向 100 次）。失敗幾乎都是同兩種：

- **短一點的**（1.0～1.4 個手掌，約 9～13 公分）：往上只有 3/49 滑得成。往上本來就比較短——手舉在胸前、前臂繞手肘往上轉，
  手同時往鏡頭靠，畫面上看起來走得比左右短（合成的手往上的距離打 85 折）；手很大（靠近鏡頭）時往上滑不到兩個手掌，手指就出了畫面上緣。
- **慢一點的**（0.5～0.9 秒）：往上 16/58。真人的速度是鐘形的（起步慢、中間快、收尾慢），0.45 秒的窗口只框得到中間那一段。

手指邊滑邊放鬆、先往下沉一點再往上、斜 15° 以內、滑出畫面——這些舊規則大多已經接受（武裝之後就不看手掌有沒有張開）。

「比較像真人的滑動」怎麼做的：隨機的人（手掌大小 0.11～0.25 個畫面高、左右手、手斜 ±20°）、張開手掌停住 0.6～1.2 秒，
然後一筆 minimum-jerk（鐘形速度）的滑動：3 成短的（1.0～1.4 個手掌）、4 成快的（0.2～0.45 秒）／4 成中等／2 成慢的（0.7～0.9 秒）、
偏 ±12°（最多 28°）、帶一點弧、4 成先往反方向沉 0.1～0.3 個手掌、一半的人手指邊滑邊放鬆；
滑完停住、放下，或已經滑出畫面。鏡頭模型：手有 4 成以上的點在畫面外就看不到（MediaPipe 找不到大半在外面的手），
手掌每秒快過 5 個手掌開始有機會因動態模糊掉格（越快越容易，最多 45%）。

**現在的規則**（`gestures/strokes.py` 的 `SwipeJudge`；手勢庫與練習場共用）：

1. **快的一下**（舊規則）：`time` 秒內走 `distance` 個手掌 → 滑到一半就觸發。
2. **完整的一筆**：從停著開始動、到慢下來為止算一筆；整筆 ≥ `stroke_distance` 個手掌、≤ `stroke_time` 秒、
   平均 ≥ `stroke_speed` 個手掌／秒 → 收尾時觸發。**整筆超過 `stroke_time` 的永遠不算**：慢慢把手挪過去（2 秒、3 個手掌）不會變成滑動。
3. **滑出畫面**：還在動的一筆、手碰到它正要去的那個邊（或照速度 0.12 秒內會碰到）就不見了 → 走了 `exit_ratio` 的距離就算。
4. **動態模糊**（舊規則）：高速中在畫面中間消失、走了 `blur_ratio` 的 `distance`、最後一段夠快。

另外：武裝之後手指可以放鬆；有在試（走了門檻的 6 成）卻沒滑成的一筆會**用掉這次武裝**（收手不會變成反方向的滑動）；
武裝時間到的那一刻還在滑的那一筆可以滑完。

**靈敏度**（`[gestures] sensitivity`，設定畫面「手勢」最上面）：

| | 完整的一筆 | 快的一下 | 往上 | 滑出畫面 | 解鎖後 | 成功率 上／左／右 | 日常動作誤觸 |
|---|---|---|---|---|---|---|---|
| **easy**（預設） | 1.15 個手掌、1.0 秒內、≥ 1.4／秒 | 1.4 個手掌、0.45 秒 | 打 85 折 | 走 65% 就算 | 2.5 秒 | **91% ／ 92% ／ 89%** | 2／240 |
| normal | 1.35、0.8 秒、≥ 1.8／秒 | 1.6、0.45 秒 | 打 9 折 | 80% | 2.0 秒 | 70% ／ 76% ／ 77% | 1／240 |
| strict（＝舊規則） | 1.6、0.45 秒 | 1.6、0.45 秒 | 不打折 | 100% | 2.0 秒 | 37% ／ 48% ／ 58% | 1／240 |

「日常動作」：抓頭、伸手拿杯子、揮手打招呼、舉著手（武裝了）然後放下、武裝了又只是挪一下手、講話比手畫腳，各 40 次，
綁著上／左／右滑（預設的綁法）。誤觸的那兩次：拿杯子時手剛好張開停在杯子旁邊夠久（武裝了）、收手那一下（舊規則也一樣）；
武裝之後把手往上挪了一個手掌（easy 才有）。**往下滑**：武裝了又把手放下＝往下滑，三種靈敏度都是 39／40——這就是往下滑預設不綁的原因。

`[gestures]` 裡逐個寫的數字（`swipe_distance`、`stroke_time`、`up_scale`…）蓋過那一組；
舊的設定檔寫著 `swipe_distance = 1.6`、`swipe_time = 0.45`、`arm_window = 2.0`（舊範例）的話，「完整的一筆」照樣生效，
但「快的一下」與解鎖時間還是舊的——在設定畫面重新選一次靈敏度就會拿掉這幾行。

自己量：`python -m gesture_toy.gestures.swipelab`（三種靈敏度、每一種「難」的成功率、誤觸、沒成的原因）。
`tests/test_swipe_realism.py` 守著預設的下限（上／左／右各 ≥ 80%、日常動作誤觸 ≤ 3／120）。
**這是合成的手**：證明的是「規則能接受這些樣子、不會因為放寬而亂觸發」，真的手感還是要用練習場試。

**練習場**的「上滑／左揮／右揮」那幾步：一段示範（停住 → 圈變綠 → 滑出去）、即時的量表（這一筆走了幾公分、花了幾秒，跟要的比；
沒滑成時停在那一次），沒滑成的原因用白話說：

| 原因 | 練習場說 |
|---|---|
| `too_slow` | 太慢了：0.8 秒內滑完（這次用了 1.2 秒） |
| `too_short` | 距離不夠：再往上 3 公分（一個手掌約 9 公分） |
| `diagonal` | 斜掉了：直直地往上 |
| `exited_early` | 手跑出畫面太早：從畫面中間開始滑，或坐遠一點 |
| `too_early` | 還沒解鎖就滑了：先停住，等圈跑滿、變綠再滑 |
| `closed` | 手掌一動就合起來了：解鎖前要張開停住；解鎖後滑的時候手可以放鬆 |

![練習場：上滑沒滑成——量表停在那一次（走了 6／9 公分），提示說再往上 3 公分](screenshots/practice-swipe-miss.jpg)

## 鏡頭偵測範圍

擁有者看到狀態球裡只有一隻放大的手，擔心「沒開練習場的時候只偵測一隻手、一小塊範圍」。查過整條路（`tests/test_camera_coverage.py` 守著）：

- **整張畫面**送進 MediaPipe：只有鏡像翻轉、換色彩順序，**沒有裁切、沒有只看某一塊、沒有縮小**；
  MediaPipe（VIDEO 模式）在整張畫面找手掌，再追蹤每隻手，跟丟了就回頭在整張畫面重找。
- **預設兩隻手**（`num_hands = 2`），不管有沒有開練習場。「只評估有綁的手勢」只是少算一些手勢規則，**兩隻手照樣追蹤**、
  左右手照樣分好（`link.enabled_for` 只決定算哪些手勢，不決定看哪些手）。
  比較慢的電腦可以寫 `[camera] num_hands = 1`（v0.4.0）：MediaPipe 只找一隻手，每一格的推論少三分之一左右
  （開發機、真的 MediaPipe、兩隻手的照片：13 ms → 9.9 ms），代價是**雙手手勢比不出來**（`two.*`，包括預設的
  「雙手張開停住＝手勢鎖」與空中滑鼠的「雙手張開停住＝停」）。不會默默失靈：設定的「手勢」頁最上面說哪幾個綁了動作、
  現在不會有反應，每個雙手手勢標「只看一隻手：不會觸發」；練習場的雙手手勢也這樣說；狀態那一句多一段「只看一隻手」。
  單手手勢、`left.`／`right.` 的綁定照常（那一隻手的左右照樣分得出來）。
- 手有一部分出了畫面時，點照原樣送（可以在 0～1 外面），手勢庫才知道手正在滑出去。
- **狀態球裡那顆圓只是畫面**：放大、跟著手走（看得清楚、快速滑動時看得出往哪衝），所以只畫一隻手。
  點開狀態球，下面的**小地圖**是整個鏡頭畫面：每隻手一個點（左／右），兩隻都看到時寫「看到 2 隻手」（截圖 `sidebar-coverage.jpg`）。
  只畫座標，沒有影像。

  ![狀態球點開：上面是放大跟著手的圓，下面的小地圖是整個畫面，左右手各一個點](screenshots/sidebar-coverage.jpg)
- **鏡頭的視野：預設用最寬的**（2026-12 擁有者：「偵測的範圍變小很多」）。以前固定要 640×480（4:3），
  而 16:9 的鏡頭給 4:3 時常常是**從感光元件中間切一塊**——左右各少 1/8，手很快就出了畫面，上滑、左右滑都比較難成功。
  現在 `[camera] width`／`height` 不寫（或寫 0）＝**自動**：從**最小的 16:9**（640×360）試起（再來 848×480、960×540、1280×720），
  第一個「寬畫面、至少 20 fps」的就用。**先求快、再求寬**（2026-12-23 擁有者：「只有八 FPS」「寧可弄小一點」）：16:9 都不夠快時用
  夠快的 4:3，狀態寫「16:9 只有 N fps，改用比較快的…」。MediaPipe 只吃 640 寬，所以 640×360 跟 1280×720 看到的一樣多、還少解壓縮與縮小；
  要大畫面時 MJPG **最後**才設（DirectShow 改大小、fps 都會重接，先設的 MJPG 會被沒壓縮的蓋掉——0.3.0～0.4.0 的 720p 只有 8 fps 就是這樣）。
  DirectShow 只給得出 4:3 的話換 Media Foundation 比比看。**不裁切**：整個視野縮到 640 寬送進 MediaPipe。
  距離都用手掌當尺、x 乘上寬高比，所以 16:9 跟 4:3 量出來的滑動一樣長（`test_camera_coverage.py` 用「16:9 跟從它中間切出來的 4:3」證明）；
  代價是找手掌的那一步看到的手小一點（整張畫面變寬），離鏡頭很遠時可能比較慢才找到手。
- **舊版預設的 640×480 當成自動**：設定檔裡還寫著 `width = 640`、`height = 480`（自己照舊版的預設抄進去的）一律當自動，
  不然升級之後視野還是窄的。真的要小畫面（舊電腦 CPU 不夠）寫 **640×360**：一樣是完整的 16:9 視野。其他大小照你寫的；
  `width`、`height` 要一起寫。指定 4:3（例如 800×600）會照做，但狀態會提醒「16:9 的鏡頭給 4:3 常常是從中間切的」。
- 鏡頭真的給的大小、寬高比、fps 寫在狀態裡，點開狀態球的小地圖下面也看得到（「整個畫面 640×360（16:9，寬視野） · 30 fps」）；
  只拿得到 4:3 的話會說「這支鏡頭沒有給 16:9：如果它是寬螢幕的鏡頭，兩邊被切掉了」。
- 門檻：`min_detection_confidence = 0.6`（找手）、`min_tracking_confidence = 0.5`（追蹤），跟 MediaPipe 的預設差不多；
  手很糊、大半在畫面外時信心掉到門檻以下就看不到——滑出畫面的規則就是為了這個。

**左右手的綁定**：`left.`／`right.` 綁的是**你的**左右手（照 `[camera] mirror` 換算），mirror 開或關都對得上；
方向是**畫面上的**方向（mirror 關著時，你往自己的左邊揮，畫面上是往右）。`test_camera_coverage.py` 從 MediaPipe 結果的樣子開始一路測到綁定。

### 鏡頭開不起來、開到一半斷掉

擁有者在 Windows 上撞過（2026-12）：存了設定、設定檔重新載入、鏡頭重開，主控台出現
`cap.set(cv2.CAP_PROP_FRAME_HEIGHT, …)` → `cv2.error: Unknown C++ exception from OpenCV code`，接著 `cap.release()` 也丟一樣的錯。
原因是重開時舊的鏡頭執行緒只被叫停、沒人等它放開，新的執行緒就用 DirectShow 打開同一支鏡頭來改解析度。現在（`tests/test_camera_lifecycle.py` 守著）：

- **一次只有一個人拿著鏡頭**：開、關、重開都在同一把鎖裡做完，重開＝叫停舊的、**等它放開**、再開新的（`runtime.camera_restart`）；
  打開之前還要過一道門（`camera.DEVICE_GATE`：放開之後至少隔 0.5 秒才給下一個），舊的卡在驅動裡也不會有第二個打開同一支鏡頭。
- **只有鏡頭真的會用到的設定改了才重開**（`[camera]` 的 device、width、height、mirror、模型、兩個門檻）；改動作、綁定、`preview`、
  手勢的數字（`[gestures]`）都不重開鏡頭。
- **解析度是盡力而為**：鏡頭不接受指定的大小就用它自己的，狀態寫「整個畫面 1280×720（16:9，寬視野） · 這支鏡頭不支援 1024×768，
  已改用它預設的解析度」；已經是要的大小就不改（DirectShow 每改一次都要重建一次）。
- **換後端**：先用 DirectShow，打不開或讀不到畫面就換 Media Foundation，再換 OpenCV 自己挑；log 寫用了哪一個。
- **自動重試**：被別的程式佔用、還沒放開、沒畫面時，狀態寫「…，2 秒後自動重試（1/3）」。
- **還是不行、或鏡頭執行緒丟了任何例外**（v0.4.0，`[camera] retry = true`，預設）：程式不掛，鏡頭**關著＋一句人話的原因**
  （「鏡頭 #0 被別的程式用著（可能是視訊會議）…」；例外的英文只寫進 log），裝置放開（視訊會議用得到），
  之後**每 30 秒安靜地再試一次**（狀態不閃）；視訊會議結束、睡眠回來就自己接上，跳一句「鏡頭開好了」。
  **按鏡頭開關（或 `C`）＝馬上再試**。打開、設定解析度、讀取、放開、推論丟的例外都走這條（`test_camera_lifecycle.py` 的 A11）；
  打得開但一推論就壞的，等第一格真的走完整條路才說「偵測中」（不會每 30 秒閃一次）。手部模型找不到、建不起來不自動重試
  （要人處理）。`retry = false`＝0.3.0 的樣子：三次都不行就停下來（鏡頭錯誤），按鏡頭開關才重試；一直這樣就換 `[camera] device` 的號碼。
- **太暗、太慢就說**（計畫 4.7）：鏡頭執行緒每秒算一次平均亮度（隔幾個像素取一個點、只留一個數字）、數送來的 fps；
  太暗持續 3 秒，狀態那一句的最後多一段「太暗了：手會看不清楚，開個燈」，太慢（< 20 fps）則是「鏡頭有點慢（12 格／秒）：
  滑慢一點、距離長一點」（打開時已經說過這支鏡頭慢就不再說）；好了 3 秒就拿掉，同一句 10 分鐘最多說一次（`capture.Hints`）。
  門檻還沒在真鏡頭上量過。

## 怎麼判斷的

- **尺**：一律用「手掌大小」（手腕到三個指根、食指根到小指根的 3D 長度平均）。人離鏡頭遠近一樣用，手往前後傾也比 2D 穩。
- **靜態姿勢**（`poses.py`）：每根手指先算「伸直程度」（三個關節彎曲角度的總和＋指尖離手腕的比例），
  再用**遲滯**判成「伸直／彎起／不確定」三態；大拇指另外看離小指根部多遠。然後照表：
  哪幾根伸直 → 哪個姿勢；有一根「不確定」就回「認不出來」。**寧可漏掉也不要認錯**。
  只有「讚／倒讚」看大拇指在畫面上朝上還是朝下（那本來就是它們的意思）；其他都跟旋轉無關。
- **停住**（`tracking.PoseHold`）：連續出現 0.1 秒＝`start`；停住 `hold` 秒＝`fire`；放掉＝`end`。
  短暫判錯（< 0.15 秒）、手短暫消失（< 0.25 秒）都不算放掉。
- **動態手勢**（`motions.py`）：武裝後的滑動交給 `strokes.SwipeJudge`（上面「滑動為什麼難」的四條規則）；
  其他的軌跡只看一小段時間窗，所以慢慢飄移累積不了距離；
  掉幾格不算手離開；高速移動中消失（動態模糊）、已經走了 6 成距離、而且最後一段速度夠快就算數；
  一格之內跳太遠＝追蹤跳到別的東西上，軌跡作廢。
  畫圈看指尖軌跡的切線方向累積轉了 300°，而且那一段夠圓、夠大；來回揮手在折返處會一次轉 180°，超過 120° 的急轉就不算圈。
- **手指組合**（`finger_swipes.py`）：四根手指用上面同一套遲滯三態拼成組合（有一根不確定＝不知道，捏著＝不算），
  停住 `hold` 秒＝準備好，從停住的地方照主滑動的規則找滑動；細節在上面「手指組合滑動」。
- **一個動作只算一個手勢**：每個手勢有自己的冷卻（左右手分開算）；同一隻手觸發後 0.5 秒內不再觸發別的，
  而且那隻手所有偵測器的進度歸零（例如 V 手勢滑完、手停在 V，不會再觸發 `pose.v_sign`）。
  武裝後的滑動不管方向有沒有綁，都會用掉這次武裝（收手的反方向不會被算成另一個手勢）。

## 自訂手勢

使用者可以錄自己的**靜態姿勢**或**動態動作**。資料只留在本機，定義檔裡只有從 21 個點算出來的數字，**從來沒有影像**。

### 怎麼錄

1. 設定畫面呼叫 `engine.start_recording("pose" 或 "motion", "名字")`。錄的期間引擎**不送任何手勢事件**（不會誤觸動作）。
2. 每一格照常 `engine.update(frame)`；畫面上顯示 `engine.snapshot()["recording"]`：
   `state`、`sample`／`total`、`progress`（這一次錄到哪裡）、`message`（現在該怎麼做）、`log`（最近幾則）。
   會看到的提示：「手不在畫面中」「停住…」「手在動，請停住再錄一次」「姿勢不穩定（手指在動），這一次重來」
   「動作太快／太短，再做一次（動作大一點）」「動作太長」「第 3/5 次 OK，換個角度或距離，再做一次」
   「看起來像內建的『讚』，完成時可能會被拒絕」。
3. 錄滿（預設 5 次）後 `engine.finish_recording()`：做出定義、存檔、立刻可以用。
   跟內建手勢或之前錄的太像會丟 `RecordingError`（`.conflicts` 列出跟誰太像、為什麼；錄到的東西還在，
   可以 `recorder.discard_last()` 重錄或 `engine.cancel_recording()`）。至少要 3 次才能完成。

**靜態姿勢**：停住 0.4 秒後自動錄 1 秒（`sample_seconds`），每一格算一個特徵向量
（轉到手掌座標、除以手掌大小、加上 15 個關節角度與大拇指到各指尖的距離），平均成這一次的樣本。
辨識＝跟樣本的距離（最近兩個的平均）；**拒絕門檻從樣本自己的分散程度算**（留一法的最近鄰距離、每一次錄製裡各格的抖動），
夾在 0.10～0.32 之間。自訂姿勢只在內建規則認不出來時才比，所以「比讚」永遠是讚。

**動態動作**：跟執行時同一段程式切段——「停住 → 動 → 再停住」。錄的時候要停 0.8 秒才算準備好
（做完一次馬上移回起點的那一下不會被當成下一次）。軌跡相對起點、除以手掌大小，加上**切線方向**
（同樣的路長、不同的筆順，例如 Z 跟 L，差很多）與五根手指的伸直程度（同一條路線，比食指跟張開手掌不一樣），
依弧長重新取樣成 32 點，用 **DTW** 比；門檻同樣從示範之間的距離學。另外比時間長短與路長：慢慢飄、太短的晃動不會進到 DTW。
`start="clutch"` 的動作要先張開手掌停滿 0.5 秒才開始比（更不容易誤觸）。

### 錄得好的技巧

- 每一次**稍微換個角度、距離、位置**（提示會提醒）：辨識時就不怕你換姿勢坐。
- 姿勢要跟內建的不一樣：例如「食指＋中指＋大拇指」「爪子」都可以；「比讚」會被拒絕。
- 動作要**有形狀**（打勾、Z、三角形），不要只是直線（直線就是內建的滑動，會被拒絕）；做完要停住。
- 光線要夠、手要整個在畫面裡；用平常會用的那隻手錄（左右手都認得，但同一隻手最準）。

### 存在哪裡、長什麼樣子

一個手勢一個 `<id>.json`，放在建構 `GestureEngine(custom_dir=…)` 時給的資料夾
（整合時：`%APPDATA%\GestureToy\gestures\`）。UTF-8、原子寫入（暫存檔＋`os.replace`），讀的時候吃 BOM。

```json
{
 "schema": 1, "feature_version": 1, "kind": "pose", "id": "c1a2b3c4", "name": "我的手勢",
 "created": "2026-12-23T10:00:00+00:00", "threshold": 0.12,
 "params": {"hold": 0.6, "cooldown": 1.0}, "meta": {"within_p90": 0.05, "loo_max": 0.01, "frames": 154},
 "samples": [[0.31, 0.12, …], …]
}
```

- `schema`：檔案格式。比這一版新的檔案不讀（「這個定義檔是比較新的版本存的」）。
- `feature_version`：特徵的算法。改了就要重錄（「特徵的算法改過了，這個手勢要重錄一次」）。
- `id`：小寫英數字、`-`、`_`，1～32 字；跟檔名一定要一樣（不能用 id 跳出資料夾）。
- 壞掉的檔案跳過、列在 `engine.custom_errors`，不會讓整個程式起不來。

## 給整合的 API

```python
from gesture_toy.gestures.library import (EngineConfig, Frame, GestureEngine, Hand, catalog,
                                          validate_overrides, RecordingError)

engine = GestureEngine(
    EngineConfig(mirrored=True, overrides={"pose.fist": {"hold": 1.0}}),
    custom_dir=appdata / "GestureToy" / "gestures",
    enabled=set(bindings),            # 只評估有綁的；None＝全部（練習模式、手勢盒）
)

# 鏡頭執行緒，每一格：
frame = Frame.from_mediapipe(now, result, aspect=w / h)   # 或 Frame(t, (Hand(landmarks, "Left", 0.9), …), aspect)
for ev in engine.update(frame):
    if ev.phase == "fire":
        run_binding(ev.name, ev.hand)        # ev.name：pose.thumbs_up／motion.circle_cw／two.spread／custom.<id>
    push_to_ui(ev.to_dict())                 # start／hold（data.progress 或連續值）／end 給畫面動畫
```

- **`GestureEngine(config, custom_dir, enabled)`**：`update(frame) -> list[GestureEvent]`；`frame.t` 要單調遞增
  （時間倒退＝換了來源，引擎自己重設）。**不是執行緒安全的**：`start_recording`／`set_enabled` 從 server 執行緒呼叫時要跟鏡頭執行緒共用一把鎖。
- **`GestureEvent(name, hand, confidence, phase, data, t)`**：`hand` ∈ `left|right|both`（使用者自己的左右手）；
  `phase` ∈ `start|hold|end|fire`，**綁定的動作只看 `fire`**；`to_dict()` 可以直接送給網頁。
  另外有一個不在目錄裡、不能綁的 `clutch` 事件（武裝：start＝開始停住、hold＋`data.state == "armed"`＝武裝好了、end＝解除），給 UI 動畫用。
  連續的 `motion.pinch_drag`：`data.x／y`（0～1，1€ 濾波過）、`dx／dy`（從開始到現在，手掌單位）、`distance`；
  `two.zoom`：`data.ratio`、`change`。
- **`engine.snapshot()`**：手勢盒／練習模式用（`pose` 一律有，沒綁任何手勢也看得到現在比的是什麼；練習模式要連觸發都看，
  就 `set_enabled(None)` 或另開一個 `enabled=None` 的引擎）——每隻手的 `present`、`pose`、`confidence`、`center`、`fingers`（五根手指的伸直程度）、
  `pinched`、`mask`（四根手指的組合，例如 `"1100"`；有一根不確定＝`null`）、`hold`（哪個姿勢停到幾成）、`clutch`（武裝狀態）、
  `finger_swipe`（有開手指組合時：`state` ＝ `holding`＋`progress` 或 `ready`、`mask`）、`drag`；雙手的 `two`、`zoom`；最後一次觸發 `last`；錄製中的 `recording`。JSON 可序列化。
- **`catalog()`**（或 `engine.catalog()`，含自訂）：`list[dict]`，每筆有 `id`、`name`、`how`、`category`（static／motion／fingers／two／custom）、
  `category_label`（靜態手勢／動態手勢／手指組合／雙手／自訂）、`hands`、`params`、`clutch`、`gate`、`risk`／`risk_label`／`risk_note`、
  `uses`、`continuous`、`fires`、`phases`。
- **`validate_overrides(overrides, custom_ids)`**：給 `config.py` 用，回錯誤訊息清單（打錯的 id、參數名稱、超出範圍）。
- **錄製**：`engine.start_recording(kind, name, samples=5, sample_seconds=1.0, hold=None, start="still")` →
  `Recorder`（`status()`、`discard_last()`）；`engine.finish_recording(save=True)`、`engine.cancel_recording()`、
  `engine.delete_custom(id)`、`engine.reload_custom()`。
- **其他**：`engine.set_enabled(ids)`、`engine.set_overrides(dict)`、`engine.reset()`、`engine.custom_errors`、`engine.set_config(EngineConfig)`（設定檔重新載入時整個換掉）、`engine.rename_custom(id, name)`。

## 接進 GestureToy（做好了）

| 哪裡 | 做了什麼 | 測試 |
|---|---|---|
| `gestures/camera.py` | 整張畫面、預設兩隻手（`[camera] num_hands`，`landmarker_options`）；每隻手的 21 個點**連深度 z**、左右手（已照 `[camera] mirror` 換成你的手）、信心分數，放在 `HandFrame`（`z`、`score`；`hands_from_result`） | `test_gesture_link.py::test_camera_frames_carry_depth_and_handedness_into_the_library`、`test_camera_coverage.py` |
| `gestures/link.py` | `to_frame()`：`HandTracker` 分好的左右手 → `Frame`（引擎 `mirrored=True`，所以練習場的「左手」跟引擎的 `left` 一定是同一隻）；`engine_config()`：`[gestures]` 的武裝、滑動數字＋`[gestures.params]`；`enabled_for()`：有綁的手勢（練習場＝全部） | `test_params_reach_the_engine`、`test_ok_needs_depth_and_gets_it_from_the_camera_path` |
| `runtime.py` | 一個 runtime 一個 `GestureEngine`（自訂手勢的資料夾＝`paths.gestures_dir()`，`%APPDATA%\GestureToy\gestures\`）。鏡頭執行緒每一格先給 `HandTracker`（武裝動畫、沒滑成的原因、捏、指標、骨架），再給引擎；**只有引擎的 `fire` 會去執行動作**。兩個都在 `_det_lock` 裡（server 執行緒錄製、改設定也拿同一把）。綁定、參數、練習場開關一改就 `set_config`＋`set_enabled` | `test_one_swipe_fires_once`、`test_both_palms_lock_fires_once`、`test_enabled_set_follows_hot_reload_and_settings_save`、`test_practice_evaluates_everything_but_never_runs_anything` |
| `gestures/registry.py` | 能綁的名字＝目錄的 id（連續的 `two.zoom`、`motion.pinch_drag` 不能綁）＋格式正確的 `custom.<id>`；舊名字對照（下表）與手指組合的 5 個別名；`left.`／`right.` 前綴（雙手的不行）；寫錯的手指組合有自己的錯誤訊息 | `test_registry_knows_every_catalog_gesture_and_the_old_names` |
| `config.py` | `[gestures.bindings]` 讀進來一律是正式名稱；新舊名字都寫了＝錯誤；`[gestures.params]` 交給 `validate_overrides` | `test_old_config_keys_keep_working`、`test_binding_validation_covers_custom_ids_hands_and_continuous_gestures`、`test_params_are_checked_by_the_library_validator` |
| `settings.py` | 設定畫面寫綁定時寫正式名稱、把同一個手勢的舊名字那一行拿掉；`set_gesture_params` 寫 `[gestures.params]`；同一個驗證器 | `test_settings.py::test_bindings_and_sections` |
| `server.py` | `GET /api/gestures`（目錄＋自訂＋綁定＋參數＋正在偵測哪些＋錄製狀態）；錄自訂手勢的端點（`record/start`、`discard`、`cancel`、`finish`、`custom/{id}/rename`、`delete`），要 token、參數檢查、沒開鏡頭不能錄 | `test_catalog_endpoint_shape`、`test_recording_*`、`test_record_a_custom_pose_end_to_end` |
| `web/settings.js` | 「手勢」：分類列表、綁定（分左右手）、誤觸風險高又不用武裝的（揮手）綁之前先問、參數、錄製精靈、改名刪除；滑動的靈敏度（容易／一般／嚴格）；「手指組合」不一列一列列出 40 個，而是**選擇器**（四根手指的開關＋方向 → 一個手勢：綁定、分左右手、誤觸風險）＋一張「哪些綁了」的小表 | 截圖 `settings-gestures.jpg`、`settings-fingers.jpg`、`settings-record*.jpg` |
| `web/fingers.js` | 手指組合的選擇器與小表（設定畫面、練習場共用）：組合＋方向 → 正式名稱（含別名） | 同上、`practice-fingers.jpg` |
| `web/practice.js` | 「任選一個手勢」（手指組合用同一個選擇器挑）＋「手勢庫看到的」（`snapshot()`：姿勢、**看到的手指組合**、五根手指、停住進度、武裝、拖曳、縮放）；滑動的示範、量表、沒滑成的原因 | 截圖 `practice-pose.jpg`、`practice-fingers.jpg`、`practice-swipe-miss.jpg` |
| `selftest.py` | `--selftest` 用合成的手走一次同一條路（張開手掌停住→右滑、比讚），各觸發一次才算過 | `test_packaging.py::test_selftest_runs_the_gesture_library_on_synthetic_hands` |

**舊名字**（第一版的偵測器只有這幾個；讀檔時換成正式名稱，舊設定檔不用改）：

| 舊名字 | 正式名稱 |
|---|---|
| `swipe_up`／`swipe_down`／`swipe_left`／`swipe_right` | `motion.swipe_up`／`motion.swipe_down`／`motion.swipe_left`／`motion.swipe_right` |
| `both_palms` | `two.both_open` |
| `left.swipe_up`（任何手的前綴＋舊名字） | `left.motion.swipe_up` |
| `fingers.1111.swipe_up`／`_left`／`_right`（四指全開＝張開手掌） | `motion.swipe_up`／`motion.swipe_left`／`motion.swipe_right` |
| `fingers.1100.swipe_left`／`_right`（食指＋中指＝比 V） | `motion.v_swipe_left`／`motion.v_swipe_right` |

**為什麼不會觸發兩次**：舊的 `detector.py`／`hands.py` 跟手勢庫都看得到同一下右揮，但舊的只給畫面用（它的 `gesture` 事件不執行任何東西），
動作只從引擎的 `fire` 來；引擎裡同一隻手觸發後 `refractory` 秒內不觸發別的。兩邊的武裝、滑動用同一組數字（`link.engine_config`），
所以狀態球的「已武裝」動畫跟真的觸發對得上。`[gestures.params]` 逐個調了滑動的門檻時，「沒滑成的原因」還是照 `[gestures]` 的數字算（只是提示）。

**`[gestures]` 的舊數字**：`arm_hold`、`arm_window`、`still_tolerance`、`cooldown`、`smoothing`、`require_thumb`、`lost_grace` 是引擎的武裝規則；
`sensitivity` 選一組滑動的數字；`swipe_distance`、`min_swipe_distance`、`swipe_time`、`axis_ratio`、`blur_ratio`、`stroke_distance`、
`stroke_time`、`stroke_speed`、`exit_ratio`、`cooldown` 是四個滑動的預設（往上的距離再打 `up_scale` 折）；`both_hold` 是 `two.both_open` 的 `hold`
（所以 GestureToy 裡「雙手張開停住」預設是 1 秒，不是目錄的 0.8 秒）。`[gestures.params]` 再逐個蓋過去。

## 用手操作工具列：捏住上下選、快速捏一下進入（`gestures/navigator.py`）

這**不是**一個綁定的手勢，而是跟滑鼠、鍵盤一樣的「輸入」：開著鏡頭、啟動器展開的時候，用捏來移動右邊那一排的焦點。
`navigator.py` 是純 Python 的狀態機（吃 `HandTracker` 每隻手的捏、捏的那一點、手掌大小），**不執行任何動作**：
它只送 `nav` 事件給網頁，網頁用跟鍵盤**同一條路**移動焦點（`orbs.js` 的 `nav()`＝按 ↑ ↓ ← → Enter），
「進入」一個選項也跟按 Enter、用滑鼠點一樣，用 id 呼叫 `POST /api/actions/{id}`。

| 手 | 等於 | 做什麼 |
|---|---|---|
| 捏住往上／往下 | `↑` `↓` | 在現在這一排移動焦點（球之間；打開了選項就在選項裡）。一格＝`step` 個手掌（預設 0.35），有段落感：抖一下不會來回跳 |
| **快速捏一下**（0.4 秒內放開、手幾乎沒動） | `Enter` | 進入：打開那顆球（往左展開選項並走進去）、執行那個選項、展開子選單 |
| 捏住往左 | `←` | **往裡面一頁**：打開那顆球的選項、展開子選單 |
| 捏住往右 | `→` `Esc` | **退回上一頁**（往球那邊回去；最外層就把選項收起來） |
| 放開 | — | **什麼都不做**：選好、換好頁、捏住一陣子、捏著動了一點之後放開，焦點都留在原地 |
| 收成右邊一條時：捏住不動 0.8 秒 | — | 展開啟動器（這一次捏到放開為止不再做別的） |
| 在球那一排往下拉到底 | `↓` | 停在最後一站：內建的小球「收起」（`orbs.js` 的 `hideOrb`；不能刪、不佔 1～9）；快速捏一下＝收起（＝`Esc`） |

**選項多過畫面**（2026-12 擁有者：「選單有很多選項，旁邊 slider 也要可以動，讓我看到所有選項」）：焦點移到哪一列，
那一疊（或球那一排）就捲到哪裡，選到的那一列一定整個看得到、上一列下一列各露出大約半格；一下跳很遠（食指模式指回最上面、`Home`）也一樣。
平滑地捲，`prefers-reduced-motion` 時直接跳；還有東西的那一邊淡出（`data-more`），旁邊細的捲軸跟著走。
以前 `reveal()` 拿列的 `offsetTop` 減清單的 `offsetTop`：每一列的 `offsetParent` 是自己的 `<li>`（`position: relative`），
算出來永遠是負的，清單一長就一直捲回最上面、選到的那一列跑到畫面外（e2e 的「long list」那一步在 440×560 的視窗裡守著）。
手勢盒的指標只對到看得到的那一段，指到上下緣就往那邊捲。

**為什麼放開不進入**（2026-12，擁有者在 Windows 上實際用過之後改的）：捏住之後常常要先調位置、想一下，
「放開＝進入」會把還沒選好的那一個點下去。現在進入只有「快速捏一下」（snap）——`navigator.is_snap()`：
捏住到放開 `tap_max` 秒內（預設 0.4）、捏著的時候**手掌中心**最多動 `tap_move` 個手掌（預設 0.25；量手掌中心，
手指開合不會算成移動，也不受濾波延遲影響）、捏之前手已經在畫面裡 `settle` 秒（0.3），而且這一次捏**沒有選過、沒有換過頁**。
所以「捏住 → 上下選 → 放開 → 快速捏一下」＝選好再進入；捏住想一下再放開、捏著調一下位置再放開都不會誤點。
以前「捏住不動 3 秒再放開＝取消」的特例也拿掉了（沒有東西要取消）；舊設定檔裡的 `cancel_hold` 照樣讀得進來、沒有作用（log 說一聲）。
兩個數字的取法：`tap_max` 0.4 秒——刻意的快速一捏量起來大約 0.1～0.3 秒（捏的判斷有 hysteresis，兩端各慢一兩格），
想一下、調位置的捏通常超過半秒；`tap_move` 0.25 個手掌——手不動時鏡頭的抖動、捏的那一下手腕跟著動一點都在 0.1 上下，
而一格是 0.35 個手掌，捏著往任何方向調 0.27 個手掌以上就不算（`test_navigator.py` 掃過 0.12～0.38 秒、0.27～0.8 個手掌、五個方向）。

**為什麼往左是「進去」、往右是「退回」**：跟鍵盤一模一樣（`←` 打開選項、`→`／`Esc` 退回），一套規則就好；
而且選項本來就是從球**往左**展開的——手往左移，就是跟著那一疊走進去；往右是回到螢幕邊上那一排球。
鏡頭是鏡像的（`[camera] mirror = true`），你的手往你的左邊，畫面上也往左。
換頁之後放開一樣只是結束（換頁本身就是那一下）。

- **加速**（`acceleration`：off｜low｜high）：像滑鼠的指標加速。手的速度（手掌／秒）從 1.5 到 6，每移動一個手掌走的格數平滑地變成
  1～2 倍（low）或 1～3.5 倍（high）；慢慢動永遠是一格一格。一格畫面最多走 4 格（追蹤跳一下不會整排飛過去）。
- **斜的不算**：左右要是上下的 1.5 倍、而且超過 `page`（0.9 個手掌）才算換頁；上下要至少是左右的 0.6 倍才算選。
- **食指模式**（`pointer = true`）：比「食指」（只有食指伸直）停 0.15 秒，指尖的高度（畫面高度 20%～80% 那一段）對到清單的位置；
  快速捏一下＝進入。食指往大拇指彎的那一下會把位置拖下來，所以開始捏的時候焦點退回 0.2 秒前的位置。開著時「食指」這個手勢不會觸發。
- **安全**：手剛伸進畫面 0.3 秒內就捏的不算快速捏一下（多半是要拿東西）；捏著的時候手離開畫面＝結束、不會進入；
  一兩格的捏（< 0.08 秒）當成沒發生；**用手捏「進入」關不了鏡頭**（狀態那一疊的「鏡頭」那一列：關了就沒有手勢能把它開回來，按 `C` 或點）。
- **不跟手勢打架**：正在操作的那隻手（含放開後 0.3 秒、食指模式指著的時候）不觸發任何手勢，另一隻手照常；
  例外是**還沒選過、沒換過頁**的捏讓給手勢庫——綁了「OK」「捏」這種靜態手勢的人停住照樣觸發，那一次捏就不算導覽。
  那隻手一旦選了、換了頁、進入了、展開了、或一次導覽的捏結束了（`end`），它**之前的武裝也作廢**（`engine.interrupt`）：張開手舉起來本來就會武裝，
  不作廢的話「捏住選一個 → 放開 → 把手移開」的最後那一下會在 2.5 秒內被當成左右揮
  （`test_nav_runtime.py::test_moving_the_hand_away_after_navigating_is_not_a_swipe`）。
- **只有故意的捏才導覽**（`gestures/navgate.py`；擁有者：「練習場有上滑 ✓，但選單沒出來」）：真人往上滑時手指放鬆、拇指往食指靠，
  動態模糊時鏡頭也常把指尖估在一起，拇指到食指的距離會掉到「捏住」以下幾格。以前那幾格就是一次導覽——放開後 0.3 秒內「剛操作過」
  把剛滑成的上滑吃掉；啟動器開著時還會「點一下＝進入」、順便把武裝作廢（練習場裡導覽是關的，所以那裡一直有 ✓）。現在：
  開始捏的那一刻手正在動（手掌中心 1.5 個手掌／秒以上）、這隻手 0.5 秒內剛滑完一筆（成或沒成）的，都不算捏；
  捏住的頭 0.15 秒是試用期，手掌要停在 0.25 個手掌以內、不能快過 1.5 個手掌／秒，事件先扣著，過了才送、才把武裝作廢；
  試用期裡停著放開（捏一下）＝故意的，扣著的事件馬上送出去，「捏一下就進入」不會變慢。試用期裡這隻手觸發了手勢＝手勢贏，這次捏作廢。
  什麼都沒做的捏（收起來時捏一下又放開）放開後也不算「剛操作過」：沒有東西要保護，不能吃掉接著的上滑。
  比較像真人、拇指會往食指靠的上滑（`realistic.drift_swipe_set`）：導覽開著時從 51/60 回到跟關著一樣的 55/60，而且不再送任何選／進入
  （`tests/test_summon.py`）。
- **什麼時候不導覽**：手勢鎖著、開著設定／練習場／手勢盒（它們自己用捏）、正在錄自訂手勢、空中滑鼠開著、`--fake-camera`（示範裡的捏會亂點）。
  開著的畫面被快捷鍵收起來了（看不到）不算：照常導覽、手勢照常執行（收起來的練習場不該擋住叫出來的上滑）。
- 設定：`[navigation]`（`enabled`、`hand` any｜left｜right、`step`、`page`、`acceleration`、`pointer`、`summon_hold`、
  `tap_max` 0.15～1 秒、`tap_move` 0.05～0.6 個手掌），或「設定 → 用手操作工具列」（「快速捏一下（進入）」那兩格）。
  其他數字（剛進畫面、一兩格的捏、捏的試用期）刻意寫死在 `NavConfig`／`navgate.py`，調錯了會變危險。
- **手勢盒用同一條規則**：食指指一格、快速捏一下才執行；捏住不放、捏著拖都不算。放開的 `pinch` 事件由 server 帶 `snap`
  （`hands.py` 量捏了多久、手掌中心動了多少、捏之前在畫面裡多久，`runtime` 問 `is_snap`），網頁只看那個旗子。
  空中滑鼠（實驗室）是另一回事：捏一下＝點、捏住＝拖曳，本來就是滑鼠的語意。

畫面上（`web/nav.js`）：焦點圈更亮、每走一格「喀」一下、焦點旁邊一個小小的捏的指示（捏住時收緊），
左上角一行提示「停住再捏，上下選・快速捏一下進入・左右換頁」＋現在停在哪一個（球那一排的最後一站是「收起」，提示寫「最下面」）。

![用手操作工具列](screenshots/sidebar-nav.jpg)

![球那一排往下拉到底：最後一站是「收起」](screenshots/sidebar-hide.jpg)

## 實驗室：空中滑鼠（`lab/air_mouse.py`、`platform/mouse.py`；測試中、預設關）

手移動電腦的滑鼠游標，拇指碰食指＝左鍵、碰中指＝右鍵／捲。**它可以點到任何東西**，所以預設關（`[air_mouse] enabled = false`），
打開之後也要按一下才開始。設計：[plans/camera-controller.md](plans/camera-controller.md) 第 4 節、
[plans/v040-experience.md](plans/v040-experience.md) 第 9 節；手在不在由 presence 決定（[presence.md](presence.md)）。

**指向**
- **錨點**（`anchor`）：游標跟的是 0.6×食指根＋0.4×手掌中心（`knuckle`，預設），不是指尖——捏、點的時候動的是指尖，指根幾乎不動，
  游標就不會被拖走。`palm`＝只跟手掌中心（最穩、最鈍）；`tip`＝舊的指尖。
- **接著移**（`mapping = "relative"`，預設，像滑鼠）：手的位移換成**公分**（手掌≈9 公分、用慢的平均當尺），乘上 S 形的增益
  （螢幕寬／公分；慢＝準、快＝遠）：`speed = "slow" | "normal" | "fast" | "small"`（小動作＝只轉手腕），或 `gain = [g_min, g_max, v_mid, v_w]`
  自己寫一條。上下的增益多乘 `y_boost`（預設 1.2）。手離鏡頭遠近都一樣。游標頂到螢幕邊，多的位移丟掉（手往回游標馬上往回）。
  **停住自動精準**（`precision`）：慢於 1.5 公分／秒 0.25 秒 → 增益 ×0.6、濾波多平滑一點、加一點點輸出死區（靜止時游標不動）；
  快過 6 公分／秒（連續兩格）才解開。
- **指哪到哪**（`mapping = "absolute"`）：範圍（四周各扣 `margin_x`／`margin_y`）對到 −2%～102% 的螢幕（邊一定點得到）；手回來時游標 0.25 秒滑過去、這段時間不點。
- **平滑**：1€ 濾波在**手掌單位**上（`min_cutoff` 0.8、`beta` 1.5、`d_cutoff` 1.0）。舊設定檔的 `min_cutoff`／`beta`（沒寫 `d_cutoff`）是
  畫面座標的單位：以前的預設＝新的預設、自己調過的 `beta` 照手掌換算；設定頁按一次「儲存」就改寫成新的。
- 舊的 `acceleration` 照讀（沒寫 `speed` 的時候）：`off`＝固定增益、`low`＝中、`high`＝快。

**點的時候游標不動**（三層）：錨點在指根；拇指一開始往手指靠就凍住、退回 80 ms 前的位置（放開後再凍 80 ms）；
按下的死區 0.25 個手掌（約 2.2 公分）：沒移出去放開＝點在凍住的那一點，移出去＝拖，那 2.2 公分在 0.15 秒內慢慢還（不跳）。

**按鍵**（一句話：「拇指碰食指＝左鍵，碰中指＝右鍵；按著拖就是拖」）
| 做什麼 | 等於 |
|---|---|
| 拇指碰食指一下（0.6 秒內放開） | 左鍵 |
| 很快兩下／三下（系統的雙擊時間內） | 雙擊／三擊（第 2、3 下送在第一下的位置；`triple_click`） |
| 拇指碰食指捏住＋移動 | 拖（含拖著選字；捏住先停一下再移比較準） |
| 拇指碰食指捏住不動 `more_hold` 秒（0.6） | 「按住」：原地放開＝不點（S-B 的「更多」環從這裡接） |
| 拇指碰中指一下（0.35 秒內、沒移動） | 右鍵（`right_click`） |
| 拇指碰中指捏住＋上下或左右移動 | 捲（第一個 1 公分決定直的還是橫的；`scroll_speed` 像素／公分；`scroll_direction = "natural"` 內容跟著手走、`"wheel"` 像滾輪；可以小於一格） |
| 捲的時候甩一下放開 | 繼續滑（`momentum`；指數衰減，再捏一下、手不見就停） |

`scroll = "two_finger"` 是舊的「食指＋中指上下」（舊設定檔的 `scroll = true`），`"off"` 不捲。

**不按錯、不亂點**（寫死、不給調）：
- **延後按下**：捏的那一刻什麼都不送；放開才點（放開後再等 0.1 秒、手不見就取消）、移出死區才按下去拖。捏住不動不會按住任何鍵。
- **哪一根要贏得明顯**：拇指碰到的那一根比另外每一根近 1.5 倍以上、別根自己也沒碰到（中指贏：食指、無名指 > `pinch_off`；
  食指贏：中指、無名指 > `pinch_on`——中指會跟著食指一起彎），碰到後 0.1 秒內每一格都是同一根，決定了就不改。
  不然什麼都不送，光圈閃一下「沒認出是哪根手指」。
- **要碰實**：碰著的那幾格拇指尖到指尖的中位數 < 0.22 個手掌（拿手機滑螢幕、握杯子時拇指只是靠著，不算）。
- **手在動**（手掌 > 1.5 個手掌／秒）時開始的捏不算；要拖要先停 0.1 秒再捏。**手指一直在碰**（1 秒內已經兩次沒變成點擊的碰到：
  打字、按空白鍵、講話）時這一下也不算。
- 手剛進畫面或剛回來（presence 對位中）、指尖或手掌在畫面邊上 4% 以內的捏不點；帶著捏回來的那一次不算。
- 點擊群之間至少 0.35 秒；3 秒內最多按下 6 次，再多＝自動暫停 1.4 秒（「點太快了」，之後拇指要先放開）。
- 拖曳放開要連續兩格都分開（一格的抖動不算）；最久按 30 秒。
- 按下之前問游標底下是不是系統管理員的視窗：是＝不送、光圈說「系統管理員：點不到」。

**暫停、接著移**：手離開鏡頭、握拳、讓位、系統暫停＝暫停（不是停）：那一格放開按著的鍵、取消還沒送出的點擊、停掉慣性，游標留在原地。
跟丟一下或手在忙（碰臉…）：游標定住，拖曳照樣按著（最多 1 秒），回來接著。手回來對位 0.4 秒後 relative **從游標現在的位置接著走**
（暫停時用真的滑鼠移過也接得上）。到範圍的邊、游標還沒到螢幕邊：提示「到邊了」（放下手、回到中間再來）。`idle_off` 分鐘沒手才關（預設不關）。

**怎麼開始、怎麼停**：「設定 → 實驗室：空中滑鼠」打開它，然後按 **Ctrl+Alt+M**（`hotkey`）或那一頁的「開始」。
**Esc**、Ctrl+Alt+M、**雙手張開停住**、橫幅的「停止」、手勢鎖、設定裡關掉、錄自訂手勢、鏡頭關了、鎖定、結束 GestureToy、`idle_off` 都是停，
停之前一定先放開按著的鍵。

**看得到它開著**：最上面一條橫幅（在動＝紅黃色、暫停＝灰藍色）；Windows 上游標旁的光圈（`overlay`）：青＝接手、琥珀虛線＝暫停、
實心＝拖曳、紅＝點不到或沒認出手指。小抄（「現在可以做什麼」）只列開著的鍵（`controls.MOUSE_SHEET`）。

**平台**：Windows 用 `SendInput`（絕對座標、`MOUSEEVENTF_VIRTUALDESK`、per-monitor DPI；滾輪的原始單位可以小於一格、水平用 `MOUSEEVENTF_HWHEEL`）；
Linux 與測試只記錄（`DryRunMouse`）；**macOS 還沒做**。

**合成的實驗室**：`python -m gesture_toy.lab.cursorlab`（`--people`、`--clicks`、`--speed`、`--everyday`）跑合成的人點目標＋日常動作，
印成功率、點的偏移、錯鍵、誤點。測試：`tests/test_air_mouse.py`（指向、暫停、設定、平台）、`tests/test_mouse_buttons.py`（每一個鍵，9.10）、
`tests/test_cursor_realism.py`（研究 7.2 的 12 條）。**全部是合成的手**：真鏡頭的表在 [trial-week.md](trial-week.md)。

![實驗室：空中滑鼠](screenshots/settings-lab.jpg)

## 效能

每一格是純 Python。這台開發機（Linux）實測：一隻手、全部手勢都開，平均約 **40 µs／格**（p99 約 100 µs）；
兩隻手約 70 µs；沒有手約 4 µs。手指組合 40 個全開（只開它們）平均約 34 µs／格（p99 約 60 µs），
其中每隻手的幾何與姿勢分類本來就要算（什麼都沒綁也約 20 µs）——整族共用一個偵測器，沒綁任何一個時完全不跑。自訂動作的 DTW 只在一段動作結束時算一次（5 次示範 × 32 點，約 1～2 ms）。
`python -m gesture_toy.gestures.library --bench` 可以在你的電腦上量；`tests/test_library_catalog.py` 用很寬的上限守著（平均 < 1 ms）。

## 已知限制

- **大拇指是最不準的一根**：「四」（大拇指收進掌心）跟「張開手掌」、「食指」跟「L 形」的差別都在大拇指；
  便宜鏡頭、光線差、大拇指被其他手指擋住時，最先壞的就是這幾個。遲滯與「不確定就不認」可以避免認錯，但會比較常認不出來。
- **深度（z）**：MediaPipe 的 z 是模型猜的，雜訊比 x、y 大。手勢庫用 3D 算角度，手側著、往鏡頭彎的手指比較準；
  只有 2D 的來源（舊的 `HandFrame`）時，「OK」的食指往鏡頭彎、看不出碰到，會變成認不出來（不會認錯）。
- **往前推／往回拉**只能從手變大變小看出來：手往前傾、往後靠也會變大變小；所以要先武裝、要在 0.6 秒內變 1.3 倍、手不能同時大幅橫移。
- **畫圈**需要穩定的 30 fps：鏡頭掉到 15 fps 以下、或圈畫得太快（< 0.35 秒）時，指尖軌跡太稀，算不出轉了多少。
- **揮手**誤觸風險高（視訊打招呼）；**向下滑**跟放下手很像。這兩個建議只綁無害的動作。
- **手指組合**看的是每根手指伸直還是彎起：手側對鏡頭、手指互相擋住時最先看錯的是無名指與小指；
  很難比的組合（表裡「高」）在真的鏡頭上會時靈時不靈。`1100` 左右滑是原本的 V 手勢（大拇指要收起），其他組合大拇指隨意。
- **雙手**：兩隻手重疊、交叉時 MediaPipe 常跟丟一隻或左右對調；引擎會照上一格的位置把手分回去，但交叉的那一刻手勢會中斷。
  畫面沒有鏡像時 MediaPipe 的左右是反的——`EngineConfig(mirrored=False)`。
- **自訂姿勢**的門檻是從你錄的樣本學的：錄的時候都很僵硬、角度都一樣，之後換個坐姿就會比較難觸發；
  跟某個沒錄過、但長得很像的手型（例如「爪子」跟「放鬆的手」）也可能被接受。多換角度錄、選明顯不同的手型。
- **自訂動作**一定要「先停住」才開始比對（避免一直在比），所以比內建的滑動慢一點：動作做完、停住 0.25 秒才觸發。
- 合成的手（`synth.py`）是簡化的運動學模型，測試證明的是「規則與狀態機對、對旋轉／遠近／雜訊／掉格穩」，
  **不是**「在真的鏡頭上一定準」——真的準不準要在 Windows 上用練習模式試（→ [trial-week.md](trial-week.md)）。

## 測試

`tests/test_library_poses.py`（幾何、每個姿勢在旋轉／大小／雜訊／左右手下的混淆矩陣）、
`test_library_static.py`（停住、只觸發一次、掉格、判錯、冷卻、亂動不觸發）、
`test_library_motions.py`（每個動態手勢的「該觸發」與「不該觸發」、很多不同的人與速度）、
`test_library_twohands.py`（雙手、左右手分配、縮放）、
`test_library_fingers.py`（手指組合：每個組合 × 方向在很多人、左右手下都觸發；手型一直變、慢慢飄、別的組合、沒停住、收手、捏著、
畫圈都不觸發；別名只觸發一次；設定檔與設定畫面收新名字、擋寫錯的組合；左右手的綁定一路到執行動作；效能）、
`test_library_custom.py`（錄製流程、辨識沒看過的樣本、拒絕無關的、衝突、JSON 與版本）、
`test_library_catalog.py`（目錄、覆寫檢查、每個內建手勢都觸發得了、效能、CLI、文件）、
`test_swipe_realism.py`（比較像真人的滑動的成功率、日常動作的誤觸、靈敏度、裁判的規則與原因）、
`test_camera_coverage.py`（整個畫面、兩隻手、mirror 開關的左右手綁定）。
用手操作工具列：`tests/test_navigator.py`（段落、加速、快速捏一下＝進入、選過／換過頁／捏太久／捏著拖了之後放開都不進入、剛進畫面、換頁、斜的不算、哪隻手、忙、收起時展開、食指模式）；
空中滑鼠：`tests/test_air_mouse.py`（對應與邊、1€、relative／absolute、點擊／連按兩下（同一個點）／拖曳／右鍵／捲動、
一組一組的頻率上限、點太快了自動暫停、手不見＝暫停、
手回來等穩住再接著移不跳、每次暫停重新對、回來還捏著的不算、快出畫面了／到邊了、`idle_off`、SendInput 的結構與座標、讀游標位置）；
接上 GestureToy：`tests/test_nav_runtime.py`（快速捏一下才進入、手勢盒的 `snap`、不跟手勢打架、鎖、雙手張開停空中滑鼠、
手不見暫停再接著用、每一種明確的停、舊的 `lost_stop`／`cancel_hold`、端點、預設的啟動狀態、設定）。
