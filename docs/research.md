# 參考了什麼、借了什麼

開工前先看別人做過的東西，目的是「不要重新發明已知的坑」，不是照抄。
限制：這個開發環境只能讀公開網頁與搜尋結果，**沒有 clone 或讀任何別人的 GitHub repo 的原始碼**；
下面的程式全部是照 MediaPipe 官方文件與套件的 API 自己寫的。（2026-12 查的）

## 結論先講

1. **別人做的大多是「手勢 → 固定動作」的 demo**；我們要的是「好看的啟動器 ＋ 資料綁定 ＋ 鏡頭可有可無」，
   所以手勢只是其中一種輸入，沒有找到可以直接拿來用的現成品。
2. **誤觸（Midas touch）是手勢介面最大的問題**，主流解法是「離合器（clutch）」——一個刻意、不自然的動作當開關。
   我們用「張開手掌停 0.5 秒＝武裝、之後 2 秒內才收滑動」。
3. **便宜 webcam 的動態模糊會讓 MediaPipe 在快速揮動時掉格**，偵測器必須容忍掉格，不能把「看不到手」當成手離開。
4. **平滑濾波是兩面刃**：抑制抖動但會落後。我們只在判斷「停住」時平滑，滑動用原始位置。
5. **本機 server 會被你瀏覽的網頁攻擊**（DNS rebinding、跨站 POST），Host 檢查＋token 是標配。

## 類似的專案

- **Gestop**（[paper, arXiv:2010.13197](https://arxiv.org/abs/2010.13197)、[PyPI](https://pypi.org/project/gestop/)）：
  用 MediaPipe 取手部關鍵點，靜態手勢＋動態手勢（其中「Swipe Right／Left」對應切換工作區），Linux 上靠 xdotool 送鍵；
  手勢到動作的對應寫成可改的設定。**借了**：「動態滑動對應切換虛擬桌面」這個最直覺的用法，以及「手勢→動作是資料」的想法。
  **沒借**：它用一個小型分類模型辨識動態手勢；我們只有 4 個方向滑動，用幾何規則就夠，比較好調、可以單元測試。
- **W.A.V.E 一類「MediaPipe Hand Landmarker ＋ Windows 原生 API」的專案**：架構跟我們一樣——Python 跑 Hand Landmarker、
  手勢判斷後呼叫 Win32（`SendInput`）。搜尋時只找到概念與 MediaPipe 官方文件，沒有讀到它的原始碼。
  **借了**：只用 ctypes 呼叫 `SendInput`、不另外裝 pywin32 的做法。
- 其他搜尋結果（手勢控制媒體、滑鼠的各種 hobby repo）大多是「一支 while 迴圈＋if 判斷」，
  共同的痛點：沒有開關、誤觸多、揮太快就抓不到。

## MediaPipe（官方）

- [Hand Landmarker 指南](https://ai.google.dev/mediapipe/solutions/vision/hand_landmarker)：
  模型是「手掌偵測＋手部 21 點」兩段式，輸出 21 個 0～1 的正規化座標、handedness。
  三種模式：IMAGE／VIDEO／LIVE_STREAM。**我們用 VIDEO 模式**（同步、每格都處理、時間戳要遞增），
  比 LIVE_STREAM 的 callback 好推理，30 fps 下一格約 10～20 ms。
- 官方說 handedness 假設輸入是**鏡像**的自拍畫面——我們也是先 `cv2.flip(frame, 1)` 再送進去，
  這樣「你往右揮」在畫面上也是往右。
- **新版 `mediapipe`（1.x，2026）已經拿掉舊的 `mp.solutions.hands`**，只剩 Tasks API，而且需要一個模型檔
  `hand_landmarker.task`（約 7.8 MB）。我們固定用
  `https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task`、
  驗 SHA-256，第一次開鏡頭時下載（→ [security.md](security.md)）。
- MediaPipe Hands 的論文（[arXiv:2006.10214](https://arxiv.org/abs/2006.10214)）與
  [Google 的部落格](https://research.google/blog/on-device-real-time-hand-tracking-with-mediapipe/)：
  手掌偵測器只在第一格或「追丟」時才跑，快速移動時會追丟、要重新偵測——這就是揮太快會掉格的原因。
- **授權**：`mediapipe` 套件的中繼資料是 Apache-2.0（裝好後 `pip show mediapipe` 可以看到）。
  官方模型卡我們沒辦法從這個環境直接打開（developers.google.com 不在允許的網域），第三方整理
  （例如 [Unity 的移植](https://huggingface.co/unity/sentis-hand-landmark)、Luxonis 的模型庫）都寫 Apache-2.0。
  **建議擁有者在 Windows 上打開官方 Hand Landmarker 頁面的 Model card 再確認一次。**
  我們不在 repo 裡放模型檔，只在使用者電腦上下載。

## 動態模糊與掉格

- [MediaPipe Holistic 的部落格](https://ai.googleblog.com/2020/12/mediapipe-holistic-simultaneous-face.html)
  提到快速移動時追蹤器會跟丟、需要偵測器重新定位。
- 第一人稱影片標註的經驗談（[labellerr](https://www.labellerr.com/blog/mediapipe-hand-tracking-egocentric-video/)）：
  動態模糊時關鍵點會閃、骨架會消失好幾格。[Warudo 的文件](https://docs.warudo.app/docs/mocap/mediapipe) 建議確認鏡頭真的有 30 fps。
- **我們的對策**（`gestures/detector.py`，測試在 `tests/test_detector.py`）：
  - 掉幾格（< 0.25 秒）不算手離開；回來時接著算位移（`test_dropped_frames_mid_swipe_still_count`）。
  - 武裝中、手**正在高速朝某個方向移動時消失**，只要已經走了 6 成距離就算數（`test_motion_blur_vanish_mid_swipe_counts`）；
    慢慢移動之後消失不算（`test_vanish_after_slow_motion_does_not_count`）。
  - 手離開超過 0.25 秒就把軌跡作廢，從旁邊再進來不會被當成滑動（`test_reentering_from_the_side_is_not_a_swipe`）。
  - 一格之內跳太遠（> 8 個畫面高度／秒）視為追蹤跳到別的東西上，不算滑動（`test_tracking_teleport_is_not_a_swipe`）。

## 誤觸：Midas touch 與離合器

- 「Midas touch」：日常動作被誤認成指令。中空手勢（mid-air gesture）特別嚴重，因為使用者偏好的手勢
  往往就跟日常動作一模一樣；門檻調嚴→難用，調鬆→誤觸。
  （例：[Gunslinger, CHI 2015](https://www.lri.fr/~anab/teaching/evaluation/papers/gunslinger.pdf)、
  [SoloFinger, CHI 2021](https://hci.cs.uni-saarland.de/wp-content/uploads/projects/micro-gestural-input/solofinger/sharma_chi21_soloFinger.pdf)。）
- 主流解法是 **clutch（離合器）**：一個明確的「我要下指令了」的動作。
- **我們的設計**：
  - 離合器＝「**五指張開、停住 0.5 秒**」。抓頭、拿杯子的手不是張開的；揮手打招呼的手是張開的但一直在動。
  - 武裝只維持 2 秒。過期要重來。
  - 滑動要在 0.45 秒內走完 1.6 個手掌的距離，而且主方向要比另一個方向大 1.6 倍（斜的不算）。
  - 觸發後 0.8 秒冷卻，而且要**重新武裝**，所以揮完把手收回來不會變成反方向的手勢（`test_return_stroke_is_ignored`）。
  - 距離用「手掌大小」（手腕到中指根部）當尺，人離鏡頭遠近都一樣（`test_swipe_is_scale_invariant`）。
  - 「下滑」預設不綁：放下手的動作很像下滑。

## 平滑：1€ filter

- [1€ Filter（Casiez, Roussel, Vogel, CHI 2012）](https://cristal.univ-lille.fr/~casiez/1euro)：依速度調整截止頻率——
  慢的時候多平滑（去抖動）、快的時候少平滑（減延遲）。重點是：任何濾波都有延遲。
- **我們沒有實作 1€**（MVP 不需要），但吸收了它的結論：**判斷「停住」用指數平滑；判斷「滑動」用原始位置**。
  一開始兩者都用平滑，結果「手在半路模糊消失」的測試失敗——平滑的位置落後，少算了距離。
  滑動門檻（> 1 個手掌）比關鍵點的抖動大好幾倍，原始位置就夠穩。

## Windows：送鍵、把視窗拉到前面、開瀏覽器

- **送鍵**：`SendInput`（ctypes）。`INPUT` 結構的 union 一定要包含 `MOUSEINPUT`，大小才會對（64 位元是 40 bytes），
  否則 `SendInput` 整批拒收。我們用固定寬度的 ctypes 型別定義結構，Linux 上的測試也能驗大小。
  方向鍵、Win、媒體鍵要帶 `KEYEVENTF_EXTENDEDKEY`。
- **前景鎖**：[`SetForegroundWindow`](https://learn.microsoft.com/windows/win32/api/winuser/nf-winuser-setforegroundwindow)
  只有「目前前景的行程」或「剛收到最後一個輸入事件的行程」才能用；
  [`LockSetForegroundWindow`](https://learn.microsoft.com/windows/win32/api/winuser/nf-winuser-locksetforegroundwindow)
  的文件說使用者按 Alt 時系統會自動解鎖。常見做法（例如 [CodeProject 的這篇](https://www.codeproject.com/Tips/76427/How-to-Bring-Window-to-Top-with-SetForegroundWindo)）
  是模擬一下 Alt。**我們借了這招，加一點**：Alt 中間夾一個沒有指派的虛擬鍵（`0xE8`），
  免得前景程式把「單按 Alt」當成打開選單列；還不行就 `AttachThreadInput`。這段**沒辦法在 Linux 上驗**。
- **全域快捷鍵**：`RegisterHotKey`＋同一條執行緒上的 `GetMessage` 迴圈，停止時 `PostThreadMessage(WM_QUIT)`。
- **開啟動器視窗**：`msedge --app=<url>` 開出沒有網址列的獨立視窗。Edge 的參數幾乎都只在「所有 Edge 都關著」時才生效
  （[Eric Lawrence 的整理](https://textslashplain.com/2022/01/05/edge-command-line-arguments)），
  所以我們**一定帶 `--user-data-dir=var/browser-profile`**：自己一個設定檔＝自己一個瀏覽器行程，參數一定生效，
  也不會混進你平常的分頁。`--window-size` 在 app 模式會套到同設定檔的所有視窗
  （[Microsoft Q&A](https://learn.microsoft.com/en-us/answers/questions/789851/how-can-i-make-msedge-in-app-mode-doesnt-rember-wi)），
  反正那個設定檔只有我們。找視窗靠精確的標題（`GestureToy ✦ Launcher`）。
- **一開始為什麼不用 Electron／WebView2／托盤程式**：要 build、要多裝東西；MVP 先用「本機 server ＋ 瀏覽器 app 模式」。
  第二輪（擁有者要「永遠浮在旁邊、縮在邊上、系統匣」）改用 **pywebview**：純 Python、Windows 上用系統內建的 WebView2，
  載入同一個本機網頁，所以前端一行都不用改；系統匣用 **pystray**（純 Python）。瀏覽器 app 模式留著當退路。
  視窗位置不用 pywebview 的 move／resize（不同縮放下單位不一致），一律用 Win32 的實體像素擺。

## 效能：哪裡花時間（2026-12）

擁有者：「他反應很慢，我開了很多次以後，他才辨識出來，然後才慢悠悠打開。」整條路一段一段量過
（`python tools/perf_report.py [--infer --image 有手的照片]` 可以重跑；擁有者電腦上的真數字：`python -m gesture_toy --perf 20`、
或設定的「效能」頁 →「複製效能報告」）。開發機是 4 核心的 Linux 容器、沒有鏡頭：鏡頭本身（fps、曝光）只能在擁有者的電腦上量，
推論用真的 MediaPipe 1.4＋官方範例照片裡的手貼進鏡頭大小的畫面量。

| 段 | 量到的（開發機） | 結論 |
|---|---|---|
| 推論（num_hands=2，一隻手） | 1 條執行緒 24 ms、**2 條 17 ms**、4 條 16 ms；沒有手 12 ms；兩隻手 22 ms；num_hands=1 一隻手 11 ms | MediaPipe 預設只用 1 條執行緒：改用 2 條（`camera.inference_threads`）。num_hands=2 而畫面裡只有一隻手時，每一格都要在整張畫面再找一次手掌（所以是 1 隻手時的兩倍）——這是「預設兩隻手」（擁有者的決定）的代價，預設沒改；0.4.0 給比較慢的電腦一個選項 `[camera] num_hands = 1`（兩隻手的照片：13 ms → 9.9 ms，雙手手勢就不能用；效能報告在「推論跟不上鏡頭」時會建議它） |
| 只看到一隻手（2026-12-23） | num_hands=2、一隻手：640 寬一格 18.7 ms；num_hands=1：約 10 ms | **兩個模型**（`camera.HandSearch`）：上一格剛好一隻手就用只追一隻手的那個，每 6 格再用兩隻手的找一次第二隻手——那一格先跑只追一隻的（兩隻手的那個隔了幾格、手動了，它舊的追蹤框會把新找到的手掌當成重複、整格回 0 隻：量過一隻手走過畫面時每 7 格丟 1 格），兩隻手的只有找到兩隻才換；只追一隻的跟丟了同一格改用兩隻手的；手掌中心在畫面邊上 15% 以內每一格都用兩隻手的（只追一隻的在最邊上比較早跟丟）。一隻手走過整個畫面 18.7 → 14.3 ms（平均；中位數 10.7），每一格找到的手一樣多（1.00）；沒手、兩隻手不變；往邊上走追得到的距離跟兩隻手的一樣。MediaPipe 不能中途改 num_hands，所以是兩個。代價：第二隻手伸進來最多晚 6 格（0.2 秒） |
| 推論吃的解析度 | 640×480 → 1280×720 只多 ~1 ms（MediaPipe 內部本來就縮成 192／224）。2026-12-23 重量（交錯量、程式畫的手）：1280×720 一格 19.7 ms、縮到 640×360 18.7 ms（沒手 11.6／11.0、兩隻手 17.5／16.6）；畫出來的手在 117 個位置找得到的格子，640 寬在每一個大小（手掌 0.05～0.22 個畫面高度）都不比 1280 寬少 | **縮到 640 寬、整個視野不裁切**（`camera.infer_size`；2026-12-23 熱修）：省得不多，但慢的筆電上換色、鏡像、交給 MediaPipe 的那幾份 720p 複製省下來，遠的手也沒變難找（`tests/test_area_perf.py` 守著）。真正的大頭是下一列的「只看到一隻手」 |
| 鏡像＋換色 | 每格新配記憶體：480p 0.33、720p 1.4、1080p 2.4 ms；寫進重複使用的緩衝區：0.10／0.44／0.82 ms | 重複使用緩衝區 |
| Python 管線（`runtime._on_frame`） | 平均 0.1～0.15 ms、p95 0.2～0.3 ms（練習場 70 個手勢全開也一樣） | 不是瓶頸。快照改成要推給網頁的那一格才算（10／15 次／秒） |
| GIL | 推論的時候另一條 Python 執行緒的延遲 p50 0.1 ms | MediaPipe 推論時有放掉 GIL，server 不會被卡 |
| 推論比鏡頭慢的時候（模型：30 fps、驅動排 4 格） | 以前讀一格做一格：推論 40 ms 時處理到的畫面舊 142 ms、60 ms 時 225 ms，時間戳也錯同樣多；只拿最新的一格：15～19 ms、時間戳 0 | **鏡頭執行緒只讀、推論執行緒只拿最新的一格、時間戳用拍到的時間**（`gestures/capture.py`）。時間戳被拉長的時候（推論 60 ms、畫面排隊）比較像真人的滑動成功率 89% → 73% |
| 手勢要幾秒（比較像真人的滑動，easy） | 30 fps：成功 90%、開始滑 → 觸發 p50 0.37 s；15 fps±12 ms 抖動：88%、0.34 s；10 fps：88% | 門檻本來就是秒數，fps 掉一半幾乎沒差。三個「每一格固定比例」的平滑（停住的手掌中心、捏的距離、指標）改成照時間算（`strokes.ema_weight`）：捏下去到認出來，以前 30 fps 0.07 s、15 fps 0.13 s、10 fps 0.2 s，現在都在 0.07 s 以內 |
| 開始滑 → 觸發的下限（乾淨的滑動） | 快的一下（2 個手掌、0.25 s）滑到一半就觸發：0.1～0.17 s；慢的一筆（1.2 個手掌、0.7 s）收尾才觸發：0.57～0.63 s；30／15 fps 差不到一格 | 慢的滑動本來就要等它滑完才知道是不是滑動（不然放下手也會算） |
| 推論的信心門檻 | 追蹤 0.3／0.5／0.7、找手 0.5／0.6：推論時間差不到 1 ms（一隻手時本來就每一格都找手掌）；追蹤 0.3 快速掃過時反而掉了 6/72 格；手剛進來那一格 ≈ 一般的一格（15 ms） | 維持 0.6／0.6／0.5 |
| 規則本身要等的 | 張開停住 0.5 s 才武裝；工具列收起時捏住 0.8 s 展開；冷卻 0.8 s | 這是防誤觸的設計，不是延遲；報告裡的「武裝：開始 → 武裝好」看得出停住常常被打斷（要試好幾次的主因之一） |
| 叫出來 → 看得到 | 「升起來」的彈簧 0.62 s、每顆球晚 52 ms：最後一顆約 0.7 s 才到、整段 1.4 s（headless Chromium 量：全部到位 1.04～1.15 s） | 彈簧 0.36 s（0.19 s 到 95%）、每顆晚 16 ms 最多 110 ms、從半透明開始：全部到位 0.44～0.66 s。視窗先擺好、網頁馬上播，搶焦點（Windows 前景鎖，20～60 ms）放到最後 |
| 網頁每一格 | 每一格都寫一樣的 `data-state`／`aria-label`、讀一次 `getComputedStyle`：樣式重算 29 次／秒 | 值變了才寫、顏色只在狀態變的時候讀：16 次／秒 |

- **便宜的鏡頭在暗的地方會掉到一半 fps**：自動曝光把每一格的曝光時間拉長（33 ms 放不下），驅動程式就改成 15 fps，揮快的時候也比較糊。
  我們**不去改曝光**（`CAP_PROP_AUTO_EXPOSURE` 在 DirectShow／MSMF 的意思不一樣，關掉自動曝光的畫面常常太暗、反而看不到手）；
  報告裡「送來的畫面」低於要的 75% 時會直接提示「開燈、或關掉鏡頭設定裡的低光源補償」。手勢的門檻都是秒數，15 fps 也滑得成（上表）。
  0.4.0 也直接說在狀態上（`capture.Hints`）：平均亮度 < 45／255 持續 3 秒＝「太暗了：手會看不清楚，開個燈」、送來的 < 20 fps＝
  「鏡頭有點慢」（亮度每秒算一次、隔幾個像素取一個點：720p 約 25 µs）。**沒有**自動放寬門檻（計畫 4.7 的「更新率 < 20 時滑動的
  時間門檻 ×1.5」）：上表 15 fps 的成功率跟 30 fps 差不到兩成，門檻本來就是秒數；真鏡頭上量到真的差才加。
- **沒看到手的時候省一點**：MediaPipe 沒看到手的每一格都要在整張畫面找手掌（12 ms），是鏡頭開著時最大的固定成本。
  連續 3 秒沒看到手就降到 15 fps，看到手立刻回到每一格；沒有任何東西要用手（沒綁手勢、工具列導覽關著、沒開畫面、空中滑鼠沒開）
  時 5 fps（`capture.Pacer`）。2026-12-23 起降速的等待裡**畫面一動就馬上處理**（`camera.Stir`：每一格取 32×18 個點跟上一次
  處理的那一格比，幾微秒）：手伸進來的那一格不再等 1/15 秒（或 1/5 秒）。
- **VIDEO 還是 LIVE_STREAM**：LIVE_STREAM 是「送進去就回來、結果從 callback 來、忙的時候它自己丟格」；
  我們自己的推論執行緒＋只拿最新的一格是同一件事。量過（30 fps、真的 MediaPipe、2 條執行緒）：LIVE_STREAM 送進去 → 結果
  p50 15.7 ms、VIDEO＋最新一格 拍到 → 結果 p50 17.8 ms（1 條執行緒：24.9 對 25.6 ms）——差不到一兩 ms，
  但 VIDEO 的結果在同一條執行緒、時間戳是我們給的（拍到的時間），比較好推理、好測。留在 VIDEO。
- 效能的數字只在記憶體裡（`gesture_toy/perf.py`），報告只有數字、手勢 id、動作 id：沒有路徑、名字、影像。

## 偵測範圍與效能不准退步（2026-12-23）

擁有者在 Windows 上用真的鏡頭試 v0.4.0（9660f62）：「螢幕偵測的範圍越改越小，然後效能越改越差」。每一包的測試都只量自己，
所以抓不到——v0.4.0 加了一層「手在不在、能不能接手」（presence，P1），每一條規則都擋掉一塊畫面，加起來沒人看過。

**量法**：`python tools/area_perf_compare.py --repo <舊的 checkout> --repo .`（`--quick` 小份、`--infer` 加上真的 MediaPipe、
`--md` 寫成報告；完整的一份在 [docs/perf/area-perf.md](perf/area-perf.md)）。同一份合成的手（這一份 checkout 產生、存成數字）
餵給**每一份 checkout 自己的** `Runtime._on_frame`（HandTracker → 手勢庫 → presence → 工具列／空中滑鼠 → 要不要執行），
預設設定、沒有校正，畫面上 11 × 7 個位置 × 三種大小的手（手掌是畫面高度的 0.09／0.15／0.22：往後靠／一般坐姿／手往前伸）
× 左右手 × 鏡像開關，三件事做不做得出來：往上滑叫出啟動器、快速捏一下（工具列的「進入」）、空中滑鼠動游標；做不出來的
每一格記下是哪一條規則擋的。

| 有效範圍（全部格子） | v0.3.0（97ecd47；68e1e1d 同一棵樹） | 9660f62（擁有者試的） | 61fe91d（熱修＋P2、S-A、P12） | 修好之後 |
|---|---|---|---|---|
| 往上滑叫出啟動器 | 100% | 100% | 100% | 100% |
| 快速捏一下 | 85% | **2%** | **2%** | **100%** |
| 空中滑鼠動游標 | 77% | 77% | 66% | 78% |
| 比較像真人的往上滑（整個 runtime，第一次就成功） | 54/60 | 54/60 | 54/60 | 54/60 |

**為什麼**（「擋住的原因」那張表）：

1. **放鬆、半彎的手被當成握拳**（9660f62 做不到的 904 格裡 892 格）：presence 的「握拳＝離開」只看四根手指都沒伸直，捏之前最常見的
   放鬆的手也算，0.3 秒就把用手選暫停。修：用手選要真的拳頭（四個指尖都收回手腕 1.3 個手掌以內，跟手勢庫的「握拳」同一個數字）；
   空中滑鼠照舊（打字、講話、拿東西的手都是四指收起，算離開才不會點——`tests/test_everyday.py` 的 A4 靠它）。
2. **畫面四周 8% 一圈不對位**：手掌中心在預警帶裡就一直「對位中」，用手選、空中滑鼠在那一圈都不能用（61fe91d 的空中滑鼠 252 格）。
   修：預警帶只預警；最邊上 4% 才不對位——空中滑鼠四邊都是，用手選只有下緣（鍵盤、桌上的手）。
3. **指尖在最邊上開始的捏一律不算**：左右兩欄、最上面一列的快速捏一下都被擋。修：只對空中滑鼠的點擊（四邊）與用手選的下緣。
4. 對位 0.4 秒：用手選改 0.25 秒（`SETTLE_NAV`；回來絕不進入的是「帶著捏回來要先放開」，不是這個時間）；空中滑鼠維持 0.4 秒
   （打字的手不點靠它）。
5. 熱修（35af19c，先推上去的）：「碰臉」只在校正過臉的位置才擋（預設的頭的區域會擋掉往上滑的終點）、「看不清楚」的門檻 0.6 → 0.35、
   「大小不對」0.6～1.6 → 0.4～2.5、「遠的手」0.6 → 0.45（往後靠的自己不再被當成後面的人）。合成的手的可信度是 0.97、大小穩定，
   所以上表量不到這幾條；真鏡頭上側著的手、邊上的手可信度常常低於 0.6。

**效能**（每一格；開發機 4 核心，跟別的工作共用，所以一律**交錯量**：同一批畫面、各版本輪流跑；MediaPipe 是程式畫的手、Python 是三輪取最快）：

| | v0.3.0 | 9660f62 | 修好之後 |
|---|---|---|---|
| MediaPipe 拿到的畫面 | 1280×720 | 1280×720 | 640×360（整個視野） |
| 推論＋前處理，一隻手走過整個畫面 | 19.7 ms | 19.7 ms | **14.3 ms**（中位數 10.7；只看到一隻手時用只追一隻手的模型，上面「效能」的表；只縮到 640 寬是 18.7） |
| 推論＋前處理，沒有手 | 11.6 ms | 11.6 ms | 10.8 ms |
| 推論＋前處理，兩隻手 | 17.5 ms | 17.5 ms | 16.7 ms |
| 閒置之後第一隻手 | 最多晚 1/15 秒（沒東西要用手時 1/5 秒） | 同左 | 那一格馬上處理（`camera.Stir`） |
| 每一格的 Python（`_on_frame`，dry-run） | 0.086 ms | 0.147 ms | 0.107 ms（presence 每一格約 0.02 ms；跟上面省下來的 5 ms 比是零頭） |
| 網頁沒連上時 | 每秒二十幾次叫醒 server 的 loop | 同左 | 不叫醒（`EventHub._send`） |

- **鏡頭本身的 fps 是另一件事**：擁有者的 log「1280×720 · 8 fps」當時以為是房間暗（加了「太慢就改固定快門」，`camera._fast_shutter`）。
  **猜錯了**：真正的原因是 DirectShow 把 MJPG 蓋掉、而挑大小又是「寬的優先」——見下一節「8 fps、左右手一直換、要等好幾秒」。
- **追蹤到畫面邊上**：`min_hand_presence_confidence` 0.6 時，手往四個邊慢慢移，手掌中心離邊 0.3%～5% 還追得到；改 0.5／0.4
  只多 0～1.5%（而且更容易把雜物當成手），維持 0.6。
- **沒做的**：把 MediaPipe 的畫面裁成手附近的一塊（ROI）——偵測範圍一定變小，不准；把「遠的手」「看不清楚」整個拿掉——後面的人、
  模糊的手真的會誤觸（`tests/test_everyday.py`）。

**守門**（`tests/test_area_perf.py`，CI 跑、決定性、十幾秒）：5 × 3 個位置 × 遠／一般 × 左右手的小份，三種動作做得出來的格子數
釘在 60／60／50（v0.3.0：60／52／46）、真人的往上滑 17/20；每一格 Python 的平均 ≤ 0.35 個「單位」（同一台機器跑一段固定的 Python
的時間：慢的 CI 也公平比）；每一包的 `on_frame`／`filter_samples` 一格最多叫一次；空中滑鼠關著時每一格不問平台；MediaPipe
拿到的畫面最寬 640、寬高比不變；`HandSearch` 的排程；網頁沒連上不叫醒 loop；閒置時畫面一動就處理。有手部模型
（`GESTURE_TOY_TEST_MODEL`）時再加一條真的 MediaPipe：程式畫的遠、小的手，640 寬找得到的格子不比 1280 寬少。
**加任何一條擋手的規則、任何掛在每一格上的東西之前先跑上面的工具**；數字真的要變，先跟擁有者說。

## 8 fps、左右手一直換、要等好幾秒（2026-12-23）

擁有者：「0.2.0 的效能比現在好」「整個畫面現在只有八 FPS」「左右手一直分辨不清楚」「同一隻手往上下拉動，它一直換來換去，
要等好幾秒才能夠執行下一個動作」「寧可弄小一點，讓它的速度一樣」。四個原因，照影響排：

1. **鏡頭 8 fps：DirectShow 的 MJPG 被蓋掉＋挑大小「寬的優先」**。0.2.0 固定 640×480（30 fps）；0.3.0 起自動從 1280×720 試起。
   讀 OpenCV 的 `cap_dshow.cpp`（4.x）：`set(CAP_PROP_FRAME_HEIGHT)`（寬高都有了）與 `set(CAP_PROP_FPS)`（跟現在的不一樣）都會
   `setupDevice` 重接一次鏡頭，格式用預設的清單——RGB24、…、**YUY2（第 5 個）**、…、MJPG（第 16 個）。我們先設 MJPG 再設寬高，
   MJPG 就在重接時被蓋掉，720p 變成沒壓縮的 YUY2：USB 2.0 一格 1.84 MB，只有 8～10 fps。接著 `Shot.rank` 是「寬的優先」，
   8 fps 的 720p 贏過 30 fps 的 640×480，「太慢就改固定快門」也救不了（不是曝光的問題）。Media Foundation 不受影響
   （`cap_msmf.cpp`：它自己挑大小最接近、fps 最接近要求的格式，FOURCC 只管輸出）。
   **修**（`camera._apply`、`_auto_size`、`Shot.rank`）：MJPG 最後設；**從 640×360 試起**（MediaPipe 只吃 `INFER_WIDTH`＝640 寬，
   更寬只是多花：開發機上 720p 一格多 3.25 ms 解 MJPG＋0.26 ms 縮小，USB 多 4 倍）；**夠快的優先**（16:9 都不夠快就用夠快的 4:3，
   狀態說「16:9 只有 N fps，改用比較快的…」）；換回最好的那一個時用鏡頭真的給的大小。測試的假鏡頭照 DirectShow 做
   （`FakeCap._renegotiate`：設了高、改了 fps 就重接成沒壓縮的；不支援的大小接到最接近的），舊的程式在它上面就是 8 fps。
2. **左右手是每一格各自猜的**。拿 MediaPipe 官方範例照片（`woman_hands.jpg`，看手臂接到哪一邊肩膀分得出左右）實測 Tasks 1.5：
   **沒翻過的**畫面它說的就是真的左右手，翻過的剛好反——所以 `handedness_label`（mirror 時對調，c552a16）是對的。
   問題在**每一格**：手一動（動態模糊、側面、捏）它常常說反。以前只有「一隻手、幾乎沒動（0.6 個手掌內）」才不信它，
   滑動中一格就走好幾個手掌，一說反就當成換手：武裝、滑到一半那一筆、捏、手勢庫的狀態全部換到另一隻手從頭來，
   而且 1 秒內說反 2 次，presence 就說「看不清楚」擋掉。**修**（`hands.Identity`）：上一格的手在它跑得到的地方（照速度預測、
   最快每秒 4 個畫面高度）就是它，名字不變；MediaPipe 的說法只在手慢（< 2 個手掌／秒）、連續 0.5 秒時才改名，也只有那時才算「說反」。
   例外：斷過幾格又被說成另一隻手時，停著的手要在原地、在動的手要在預測的地方附近（右手放下、左手馬上舉起來，左手不能接走
   右手的名字——空中滑鼠的擁有權）。合成的鏡頭模型加了 `realistic.flip_labels`（動的時候四成的格子說反、停著 3%）。
3. **連續兩下要 1.3 秒以上**：觸發之後冷卻 0.8 秒，冷卻**結束之後**才開始算「張開手掌停住 0.5 秒」。**修**（`ClutchMotions._prehold`、
   `GestureDetector._prehold`，兩邊同一條規則，狀態球的動畫才對得上）：冷卻中停住的時間先算著，冷卻一結束、停夠了就武裝。
   冷卻本身不變（0.8 秒內不會再觸發；收手的那一下沒武裝，不算）；只在自己剛觸發過時——捏住操作工具列之後（`engine.interrupt`）
   照舊等冷卻結束才算（放開後停著看工具列不是武裝）。
4. **骨架 10 次／秒**：推給網頁的間隔是 1/15 秒，30 fps 的兩格是 0.0666…（差一點點），要等第三格。**修**：早 4 ms 也算到了（`PUSH_SLACK`）。

量到的（同一隻手不離開畫面上下來回 6 下 × 20 個人＝120 下，`realistic.back_and_forth`，走 `swipelab.play`；「說反」＝`flip_labels`）：

| 每下停多久 | 鏡頭 | 之前（9d85492） | 之後 |
|---|---|---|---|
| 1.6 秒 | 30 fps，沒說反 | 120 | 120 |
| 1.6 秒 | 30 fps，說反 | 65 | 120 |
| 1.6 秒 | 15 fps，說反 | 49 | 110 |
| 1.6 秒 | 8 fps，說反 | 34 | 114 |
| 1.0 秒 | 30／15／8 fps，沒說反 | 0／0／0 | 119／114／120 |
| 1.0 秒 | 30／15／8 fps，說反 | 6／2／8 | 119／97／108 |

比較像真人的單一下滑動（`condition_swipe_set`，60 個人）說反時：上／左／右 48／42／43 → 54／53／51（沒說反的是 54／54／52，不變）。
日常動作的誤觸（`test_everyday.py` A3／A4、`test_swipe_realism.py`）全部照舊過。網頁（`tools/page_perf.cjs`）本來就不是瓶頸：
收著 1.4% CPU、手在動 18～23%、60 fps；骨架 9.6 → 13 次／秒（假的鏡頭有抖動，30 fps 的真鏡頭是 15）。

## 畫面的效能（2026-12-23）

擁有者在 Windows 上試 v0.4.0：「用起來超級卡超級當，我沒有要你作精美的畫面，然後犧牲整體的速度」。
`node tools/page_perf.cjs <python>` 真的起 GestureToy、用 headless Chromium（沒有 GPU，全部軟體畫：當「最壞的那一台」）量三個情境。
CPU 是一顆核心的 %（不節流）；fps 與主執行緒是 CPU 節流 ×4。

| | 改之前（c552a16） | 改之後 |
|---|---|---|
| 收著不動、鏡頭關：Chromium CPU | 106% | 3% |
| 　正在跑的動畫／每秒重算樣式 | 9 個／32 次 | 0 個／2 次 |
| 手在動（合成的手）：Chromium CPU | 115% | 34% |
| 　fps（p95 一格） | 29（50 ms） | 60（17 ms） |
| 練習場：Chromium CPU | 135% | 66% |
| 　fps（p95 一格）／long task | 13（117 ms）／13 個共 758 ms | 55（33 ms）／0 個 |
| 從一條光展開（0.9 秒裡畫出幾格） | 43 | 59 |
| Python 每一格（`tools/area_perf_compare.py`） | 0.10 ms | 0.10 ms（本來就不是它） |
| server → 網頁：鏡頭開著、沒有手 | detector 10 筆／秒 | 0 筆（不變就不推） |
| server → 網頁：手在動 | 19 筆／秒、16 KB／秒 | 19 筆／秒、16 KB／秒（本來就不多） |

原因照大小排：

1. **一直在動的背景**：一片 7106×1956 的格子地板（遮罩＋透視）一直往前走、三團 700 px 的光一直飄、標題的 `drop-shadow` 一直閃——
   收著不動也每一格重畫、每秒重算 32 次樣式。現在預設是靜止的，會動的只在 `[app] effects = "full"`。
2. **18 個 `backdrop-filter`**（每一列選項、那一排球的底、每一個疊層）＋兩個 `filter: blur`：底下一有東西動就整塊重新模糊。全部拿掉，底色不透明一點。
3. **不管有沒有事都一秒 60 格的 render 迴圈**：每一格重畫兩個 canvas（帶 `shadowBlur`）、重寫狀態、問版面（`getBoundingClientRect`、
   `getComputedStyle`）——骨架一秒最多才來 15 次。現在最多 20 fps、沒事時睡覺（半秒看一次）、骨架沒換不重畫。
4. **每一格沒比較就寫 DOM**：練習場光是手指長條的 `data-tone` 每秒寫 195 次，長條與偵測範圍的點還掛著 `height`／`left` 的 transition
   （兩次更新之間每一格重排版面）。現在先比較再寫，transition 拿掉。
5. **鏡頭開著、沒有手**時 server 照樣每秒推 10 筆一模一樣的 detector（只有時鐘在走），網頁每一筆都醒來。現在不變就不推。

沒量到的：真的 WebView2、真的顯示卡（有 GPU 時模糊便宜很多，所以上面的倍數在擁有者的機器上會小一點；方向一樣）。
守門：`tests/test_web_lean.py`（CSS 與節拍的規則）、`tests/test_perf_budget.py::test_detector_events_are_only_sent_when_something_changed`。

## 本機 server 的安全

- DNS rebinding 的說明與防法：[GitHub Blog](https://github.blog/security/application-security/dns-rebinding-attacks-explained-the-lookup-is-coming-from-inside-the-house/)、
  [NCC Group Singularity wiki](https://github.com/nccgroup/singularity/wiki/Preventing-DNS-Rebinding-Attacks)（Host 白名單只放 localhost 與 127.0.0.1；
  不要只靠 DNS 過濾）、Go 的 [issue #23993](https://golang.org/issue/23993)（只綁 loopback 不夠，handler 要自己驗 Host）、
  MCP SDK 的 [hostHeaderValidation](https://ts.sdk.modelcontextprotocol.io/v2/api/@modelcontextprotocol/express/middleware/hostHeaderValidation.html)。
- **借了**：Host 白名單、Origin 檢查、每次啟動的 token。細節在 [security.md](security.md)。

## 架構上的決定（跟委託時的建議比）

- 建議是「一個 Python 行程：web server ＋ 選配的鏡頭執行緒」——**照做**。偵測器是純 Python、不碰 MediaPipe，
  所以可以用合成的關鍵點完整測試；鏡頭只是把 21 個點餵進去的一個來源（另一個來源是 `--fake-camera`）。
- **多做的**：全域快捷鍵（`Ctrl+Alt+Space`）。鏡頭關著的時候也要能「從背景叫出來」，不然只剩滑鼠點工作列。
- **多做的**：`POST /api/gestures/{name}/simulate`——不開鏡頭也能試手勢綁定；它只收已知的手勢名稱，
  跟真的手勢走同一條綁定，不是後門。
- **網頁的預覽只畫骨架、不傳影像**：比較酷，也比較安全（隱私）。
- **改了的**：建議用 Edge app 模式＋把事件推給已經開著的頁面——兩個都做：有視窗就聚焦它並推事件（頁面播「滑上來」動畫），
  沒有就開一個新的。收起＝把視窗縮小（不是關掉），下次叫出來很快，也保住「在所有桌面上顯示」的設定。
