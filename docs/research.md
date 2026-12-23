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
