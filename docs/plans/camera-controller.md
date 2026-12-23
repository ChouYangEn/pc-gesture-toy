# 鏡頭控制電腦：GestureToy 自己的「空中控制器」設計

> 擁有者：「我會希望多一個非常方便的鏡頭控制電腦的工具！」「上網找一下有沒有人做類似的東西，然後把他的控制器跟我的比一下，
> 寫成我們自己的。」
>
> 這份是**計畫**（還沒有程式）。2026-12 查的：讀了公開網頁的搜尋結果，並且把 7 個公開的 repo **唯讀** clone 下來看原始碼
> （只讀、沒有執行；哪幾個、哪一版寫在第 9 節）。這個環境連不到 developers.meta.com、docs.ultraleap.com、
> gery.casiez.net 這幾個網站，那幾家的內容是從搜尋結果的摘要與它們公開的原始碼讀的；GitHub 的 issue 也讀不到（API 被擋），
> 所以「使用者回報的問題」多半來自評測、論壇與各專案自己的 README。
>
> 跟同時在做的三件事的關係（這份以它們為基準，不重複）：
> - **空中滑鼠暫停**（`work/airpause`）：手離開＝暫停、不關；預設相對對應，手回來從游標現在的位置接著走；`idle_off`。
> - **用手選只在「快速捏放」才進入**（`work/snap`）。
> - **設定重新設計**（`work/ux` 的 `docs/plans/settings-redesign.md`）：一張「操作與按鍵」表、接手／暫停／關一個模型、
>   食指微點的偵測法、`[presence]`。那份管「設定長怎樣、狀態怎麼顯示」；**這份管「控制器本身怎麼算」**：
>   指向點、增益曲線、濾波、點擊時游標怎麼不動、捲動、校正、效能與測試。兩份衝突的地方在第 4 節逐條說。

---

## 0. 一頁看完

**結論**

1. 別人做得好的「鏡頭滑鼠」都有三樣我們沒有的東西：**指向用一個不會被點擊帶走的穩定點**（Ultraleap TouchFree 用食指根附近、
   幾個 MediaPipe 滑鼠用中指根或手掌中心）、**游標旁邊看得到的回饋**（TouchFree 的圈、eViacam 的倒數條、Tracky Mouse 的 HUD）、
   **校正**（eViacam 的動作範圍精靈、Tracky Mouse 的頭部傾斜範圍）。
2. 我們做得比別人好的是**安全與可測**：停法多、剛進畫面不點、邊上不點、點擊頻率上限、手不見馬上放開按鍵、影像不落地、
   合成手的測試。別人在安全上普遍做得比較少（例如 Gameface 與一個熱門的 GPL 手勢滑鼠都把 pyautogui 的「滑鼠甩到角落就停」關掉了）。
3. **我們現在完全不能雙擊**：兩次點擊之間至少 0.35 秒（`CLICK_GAP`），快速捏兩下會被頻率上限擋掉。這是 v0.4 一定要修的。
4. 點擊方法：研究（Vogel 2005、Hennecke 2011）量不出「食指點」與「拇指點」的差別；XR 產品（Vision Pro、Quest）一律用**捏**當選取，
   因為兩指相碰有觸感、偵測最穩。所以 **v0.4 預設維持捏**，但先把「捏的時候游標會跑」從結構上解決；**食指微點**（擁有者想要的）
   做成實驗選項、有量表與校正，在 Windows 真鏡頭量過才翻成預設；**停住點擊**當無障礙選項。

**建議的控制器（十行）**

1. 三個狀態：**關**／**暫停**／**接手中**（加兩個短暫的子狀態：回來後的「對位 0.4 秒」、碰到實體滑鼠的「讓位」）。
2. 指示在**游標旁邊**：一個不擋點擊的小光圈（接手＝青、暫停＝琥珀、捏的進度＝圈縮小、拖曳＝實心、捲動＝↕）。
3. 指向點＝**食指根＋手掌中心**（不是指尖），所以捏、微點都不會帶走游標；點的那一下再加「凍結＋倒帶 80 ms」。
4. 對應**相對**為預設（像滑鼠），增益用**物理單位**（手的公分／秒）的 S 形曲線：慢＝準、快＝遠；停住會自動鎖進精準。
5. 「**軟回中**」：手往「它該在的地方」移動時增益大一點、反方向小一點，手不知不覺回到舒服的中間（借 Tracky Mouse 的想法）。
6. 主手（滑鼠手）只做四件事：**移、點（捏一下）、拖（捏住）、捲（拇指碰中指捏住拖＋慣性）**；拇指碰中指點一下＝右鍵；
   0.5 秒內捏兩下＝雙擊。
7. 非主手（指令手）照手勢庫做：**上一頁／下一頁（滑鼠的側鍵）、切 App、任何快捷鍵**。
8. 離開：手放下／移出畫面、握拳 0.3 秒、碰實體滑鼠或打字（讓位）；回來從游標原地接著走、不跳、不點。
9. 停一切：Esc、Ctrl+Alt+M、雙手張開、停止鈕、手勢鎖——永遠是完全關。
10. 60 秒校正＋教學：選手、畫一圈舒服範圍、手放鍵盤 2 秒（鍵盤帶不接手）、靜止 2 秒（量抖動定濾波）、點 3 個、拖 1 個、捲 1 頁、離開再回來。

**v0.4 一定要有的**（第 6 節）：穩定指向點＋點擊防跳、物理單位的增益曲線與濾波重調、雙擊、拇指碰中指的捲動（含慣性與水平）、
游標旁的光圈、握拳離合器與實體滑鼠讓位、系統管理員視窗偵測、校正與 60 秒教學、`cursorlab` 合成測試與延遲量測。

---

## 1. 別人怎麼做

每一項記：控制什麼／怎麼接手與離開／點擊家族（點、雙擊、右鍵、拖、捲）／平滑與加速／手（臉）離開畫面／校正與上手／
給調的設定／使用者回報的問題／授權。「讀了程式」＝這次 clone 下來看過原始碼。

### 1.1 無障礙的鏡頭滑鼠（臉或頭控制）

**Camera Mouse**（Boston College／BU，免費、Windows；原始碼沒公開）
- 控制：頭（臉上選一個點）移動游標。接手／離開：開關程式；沒有離合器。
- 點擊：**停住點擊（dwell）**，可以設停多久、多大範圍算停住、單擊或雙擊。研究建議 1 秒左右；手冊說 0.1 秒可以給遊戲用。
- 平滑與加速：水平、垂直各自的增益（gain）、平滑程度。手離開：沒有特別處理（看不到點就跟丟，要重新點選）。
- 回報的問題：停住時間短＝誤點多，長＝小目標很難點（Magee 2017）；光線要均勻。
- 來源：[BC 新聞](https://bc.edu/bc-web/bcnews/science-tech-and-health/technology/camera-mouse-boston-college.html)、
  [Zuniga & Magee 2017](https://mathcs.clarku.edu/~jmagee/papers/ZunigaMagee-UAHCI2017.pdf)、
  [MacKenzie 等 2015 的實驗設定](https://www.yorku.ca/mack/hcii2015b.html)。

**Enable Viacam（eViacam）**（GPL-3.0，C++／wxWidgets；讀了文件與原始碼結構，最後一次 commit 2022）
- 控制：臉的移動（光流）**相對**地移動游標。接手／離開：熱鍵、開機自動啟用；「找不到臉一段時間就停住游標」。
- 點擊：**停住點擊**（停多久〔以 0.1 秒為單位〕、停住範圍〔像素〕、要不要連點、嗶一聲、游標旁的倒數條）；
  **點擊視窗**：一條貼在螢幕邊的小工具列，先選「下一次停住要做什麼」——左鍵、右鍵、拖曳（第一次按下、第二次放開）、雙擊、
  **不點**（看文件時用）；**手勢點擊**：先停住，再把頭往上下左右其中一個方向動一下再停，那個方向綁的點擊就送出。
- 平滑與加速：X、Y 各自的速度、加速、平滑、**動作門檻**（小於幾像素不動，方便停住）；工作範圍限制、可以從邊繞到另一邊。
- 校正：**設定精靈**＋「自動校正」：請你左右搖頭、上下點頭，從你的動作範圍算 X、Y 速度，讓你試、接受或重來；設定檔（profile）。
- 回報的問題：誤點（論壇建議把停住範圍調小）；有人的電腦跑不起來（Tracky Mouse 作者寫的動機之一）；Windows 上沒有倒數條。
- 來源：[官網](https://eviacam.sourceforge.net)、[設定說明](https://svnlliurexnet.gva.es/focal/eviacam/trunk/fuentes/doc/help/en/options.htm)、
  [repo](https://github.com/cmauri/eviacam)。**GPL：只借想法，不碰程式碼。**

**Google Project Gameface**（Apache-2.0，Python／Windows＋Android；讀了程式，Windows 版最後一次 commit 2024-05）
- 控制：頭的移動（MediaPipe Face Landmarker 的一個點，或頭的方向）**相對**移動游標；**臉部表情**（52 個 blendshape）綁滑鼠鍵或鍵盤按鍵。
- 接手／離開：一個表情綁「暫停／繼續游標」；另外有「游標回到螢幕中間」（reset）、「換到下一台螢幕」（cycle）。
- 點擊：表情超過門檻＝按；**按住超過 `hold_trigger_ms`（500 ms）就變成按住**（拖曳）；鍵盤也一樣按住／放開。
  每個表情有自己的門檻（「動作大小」）。Android 版：張嘴＝點、嘴往左＝拖曳的起點與終點、首頁、通知、所有 App。
- 平滑與加速：對最近 N 格做 **Hamming 視窗加權平均**（`pointer_smooth` 預設 6 格），**上下左右四個方向各自的速度**；
  加速是一條 **S 形（sigmoid）**曲線（`shift_x=5, slope=0.3, multiply=1.2`）。滑鼠跑在自己的執行緒，每 16 ms 送一次。
- 手（臉）離開：沒有特別處理。校正與上手：Android 有教學頁、手機架的說明；Windows 版靠設定檔與 GUI。
- 回報的問題：issue 讀不到。從程式看：純相對、沒有對位，所以要一個「回中間」的綁定；`pyautogui.FAILSAFE = False`（把滑鼠甩到角落的緊急停止關掉了）。
- 來源：[Google 部落格](https://blog.google/technology/ai/google-project-gameface/)、
  [Android 版](https://developers.googleblog.com/en/project-gameface-launches-on-android/)、[repo](https://github.com/google/project-gameface)。

**Tracky Mouse**（MIT，JavaScript／Electron；讀了程式，2026-11 還在更新）
- 控制：頭（臉上的點用光流追＋臉的 3D 傾斜）移動游標；也可以當搖桿、方向鍵。
- 接手／離開：**F9**（全域）開關；**你一動實體滑鼠，它就自動讓位**，滑鼠停下來一陣子才接回（用「我送過的游標位置」的歷史來分辨是不是你自己動的）。
- 點擊：停住點擊（`dwellTime` 預設 0.5 秒）、眨眼（右眼左鍵、左眼右鍵）、張嘴（配閉一隻眼＝中鍵、右鍵）。
  **休息時段**：啟動後 1.5 秒、點完或拖完放開後 1 秒、切換 App 後 1 秒、目標被東西擋住後 1 秒都不點。
- 平滑與加速：X、Y 靈敏度（預設 Y 是 X 的兩倍）、加速。**「傾斜影響」滑桿**：在純相對（點追蹤，準但會跟頭的方向慢慢對不上，
  要把游標推到螢幕邊去重新對齊）與純絕對（頭的傾斜，不用對齊但比較抖）之間混合；中間的值＝**往「頭指的地方」反方向移動時放慢**，
  像自動校正。
- 校正：頭部傾斜的範圍與偏移（鏡頭在螢幕上方或下方都能用）。上手：網頁版 demo 先試，再裝桌面版。
- 回報的問題（README）：點追蹤模式會慢慢歪掉要重新對齊；鏡頭的自動對焦、自動亮度會干擾追蹤；**還沒有測試**。
- 來源：[repo](https://github.com/1j01/tracky-mouse)。

**macOS 頭部指標（Head Pointer）**、**Windows 眼控（Eye Control）**（系統內建，非開源）
- macOS：頭移動游標（「臉朝螢幕邊時才移動」或「跟著頭相對移動」兩種）；點擊、右鍵、雙擊、拖放用「開關」——可以是臉部表情
  （微笑、張嘴、吐舌…），表情的明顯程度分輕微／預設／誇張；**可以綁一個表情「暫停」或「重新校正」**。
  [Apple 說明](https://support.apple.com/guide/mac-help/mchlb2d4782b)
- Windows 眼控：看著＋停住；**「精確滑鼠」**：先停在發射台的按鈕上，再看目標，然後微調位置、選左鍵／右鍵／雙擊；看螢幕外＝取消。
  也就是「先選動作再指」或「先粗指再微調」兩段式。[Microsoft 說明](https://support.microsoft.com/windows/eye-control-basics-in-windows-97d68837-b993-8462-1f9d-3c957117b1cf)

### 1.2 用手的鏡頭滑鼠（MediaPipe／OpenCV）與商業產品

**NonMouse**（Apache-2.0，Python；讀了程式，2026-12 還在更新）
- 標語是「手放在桌上也好用的鏡頭滑鼠」。**鏡頭擺法**三選一：正常（對著你）、上方（俯拍桌面上的手）、背後。
- 接手／離開：**只有按住 Alt（macOS：Command）的時候手才控制滑鼠**——打字時不會亂動（「Works well with typing」）；
  食指尖碰中指尖＝游標停住（不動）。全域快捷鍵叫出來。
- 點擊：**大拇指尖碰食指的第二關節（側邊）＝左鍵按下**，分開＝放開；0.5 秒內兩次＝雙擊；**按住不動 1.5 秒＝右鍵**；
  食指彎起來上下移動＝捲動。指向用食指尖、**相對**（看位移、乘靈敏度），移動平均去抖。
- 回報的問題（README）：手邊要亮、手要盡量正對鏡頭；靈敏度太高游標會抖。
- 來源：[repo](https://github.com/takeyamayuki/NonMouse)。

**Gesture-Controlled-Virtual-Mouse**（GPL-3.0，Python；讀了程式）——MediaPipe 手勢滑鼠裡最常被參考的一個
- 張開手掌＝「中立」（停止現在的動作）；比 V 移動游標，**游標跟中指根（第 9 點）**而不是指尖；握拳＝按住拖曳；
  從 V 放下食指（只剩中指）＝左鍵、放下中指（只剩食指）＝右鍵；兩指併攏＝雙擊；**捏住後離起點越遠，捲動（或音量、亮度）越快**（速率控制）。
- 平滑：相對移動，位移 ≤ 5 像素＝不動（死區），之後倍率跟位移成比例、最多 2.1 倍。`pyautogui.FAILSAFE = False`。
- 問題：手勢多、要背；固定 Python 3.8.5。來源：[repo](https://github.com/Viral-Doshi/Gesture-Controlled-Virtual-Mouse)。
  **GPL：只借想法。**

**simple-virtual-mouse-using-mediapipe**（Apache-2.0；讀了程式）：游標跟**手掌中心（幾個掌根點的重心）**、畫面四周扣 20% 當操作範圍
（絕對對應），手從張開變握拳＝左鍵。[repo](https://github.com/Kazuhito00/simple-virtual-mouse-using-mediapipe)

**handsfree.js**（JavaScript，網頁用；授權沒查證）：`palmPointers`（手掌朝螢幕、手掌當指標）、`pinchScroll`（捏住拖＝捲，8.2.4 起是連續的）。
[文件](https://handsfreejs.netlify.app/ref/plugin/palmpointers)

**商業／Windows 產品**（多半只有廠商說明，當成宣傳看）
- **HandControl**（Microsoft Store）：捏＝點、拖、雙擊、右鍵；捲動、媒體模式；**看不到手就進省電狀態**。
  [Store](https://apps.microsoft.com/detail/9p7md73v1nx1)
- **Touch On Air**（Microsoft Store）：聲稱戴醫療手套也能用（顏色辨識模式）。[Store](https://apps.microsoft.com/detail/9nfjhcg67p1z)
- **Neural Lab AirTouch**：任何 RGB 鏡頭；手移動帶游標、捏＝點；每月訂閱；評測說偶爾不準、但學起來很快。
  [Engadget](https://www.engadget.com/computing/accessories/neural-labs-airtouch-brings-gesture-control-to-windows-and-android-devices-with-just-a-webcam-180031750.html)
- **UCL MotionInput v3**（非商業免費授權）：手、頭、臉、全身＋語音轉成滑鼠、鍵盤、搖桿；食指碰拇指＝觸控點按下；
  **非主手比一個手勢＝按住左鍵，主手移動游標**（兩手分工）；預設右手是主手，可以改。
  [UCL](https://www.ucl.ac.uk/news/2022/jun/students-develop-software-revolutionise-computer-use-millions)、
  [FAQ](https://students.cs.ucl.ac.uk/software/MotionInput/v2/MotionInput3-FAQ-HelpGuide.txt)
- **GiMeSpace Cam Control**、**Archand**：鏡頭移游標、模擬滑鼠鍵或方向鍵（只有一篇整理文提到）。
  [windowsnoticias 整理](https://en.windowsnoticias.com/Control-your-PC-with-gestures-and-head-tracking-in-Windows-with-webcam/)
- **Leap Motion「Touchless for Windows」**（2013，已停更）：前面一層「懸停區」移游標、伸進「觸碰區」準星縮小＝點。
  評測：很難用、游標亂跳、會突然點下去、在空中找看不見的觸碰區很累；商店評分約 2.5／5（665 則）。
  [Hanselman](https://www.hanselman.com/blog/leap-motion-amazing-revolutionary-useless)、
  [Computerworld](https://www.computerworld.com/article/2707661/leap-motion-controller-review--a-touchscreen-interface-without-the-touching.html)、
  [商店頁](https://www.leapmotiontechnology.com/apps-sub/apps/touchless-for-windows)
- Hacker News 上對另一個鏡頭手勢工具的評論：「手舉 5 分鐘不放下就是個問題」。[HN](https://news.ycombinator.com/item?id=24098874)

### 1.3 XR 與手勢裝置

**Apple Vision Pro**：**看＋捏**——眼睛指、拇指與食指點一下＝選取，所以捏不會移動指向；捏住拖＝移動、捲動；
**捏住往上甩＝快速捲動，點一下停**；雙手捏住拉開＝縮放。**手可以放在腿上或桌上做手勢**（下方的鏡頭看得到）。
無障礙的「指標控制」可以改用頭、手腕或**食指**當指標，也有停住控制（點、捲、長按、拖）。
[手勢說明](https://support.apple.com/en-asia/117741)、[手放哪裡](https://support.apple.com/en-gb/118511)、
[指標控制](https://support.apple.com/guide/apple-vision-pro/tan3869c8a85/)、[WWDC24 10094](https://developer.apple.com/videos/play/wwdc2024/10094/)

**Meta Quest 手部追蹤**：遠距離用一條「**濾過的指向姿勢（pointer pose）**」當射線、**捏＝選取**；
**觸發只看「捏住」那個位元（有遲滯），連續的捏的強度只拿來做視覺回饋**。**微手勢**：大拇指在食指側邊點一下（thumb tap）、
沿著食指往四個方向滑——像方向鍵；設計指南把一般的選取留給食指（捏），**拇指點只建議用在情境動作**（瞬移、播放暫停；
搜尋摘要裡 Meta 有一頁的說法不一致，引用前要對原文），
**滑動只建議拿來翻頁、不建議當連續捲動**。開源 demo 說滑動至少 2 公分、太慢或太猛的都抓不到。
[手部追蹤](https://developers.meta.com/horizon/documentation/native/android/mobile-hand-tracking/)、
[微手勢設計](https://developers.meta.com/horizon/design/design-microgestures/)、
[OpenXR 微手勢](https://developers.meta.com/horizon/documentation/native/android/mobile-openxr-hand-tracking-microgestures/)、
[facebookresearch/stmg](https://github.com/facebookresearch/stmg)（MIT demo）

**Ultraleap TouchFree**（Apache-2.0，C#；讀了程式，2023 之後沒更新）——「隔空觸控」的 kiosk 軟體，最值得借的一份程式
- 三種互動：**Air Push**（往螢幕推＝點，預設）、**Touch Plane**（穿過一層看不見的平面＝點，預設 5 公分）、
  **Hover & Hold**（停 0.5 秒開始、再停 0.6 秒完成＝點；不能拖、不能捲，適合離螢幕遠的時候）。另有 **AirClick**：
  **食指相對手掌彎下去 ≥ 30°、速度 ≥ 180°/秒＝點**（這就是「食指微點」）。
- **指向點 `INDEX_STABLE`**：食指掌骨末端與第一節指骨末端的中點（指根附近）——點的時候不會動。
- **按下的死區**：按下那一刻把位置的死區放大到「開始拖曳的距離」（30 mm），手要移出這麼遠才算拖；開始拖之後死區**慢慢縮**
  （每格 ×0.9）、累積的偏移也慢慢還回去——游標不會在「點」變成「拖」的那一下跳。
- 手不見＝**取消**現在的動作（不是放開在某處）。1€ 濾波（min cutoff 0.5、beta 0.1、d cutoff 0.5）與外插可以開。
- 來源：[互動說明](https://docs.ultraleap.com/TouchFree/touchless-interfaces/interactions.html)、[repo](https://github.com/ultraleap/TouchFree)。

**Mudra Band／Mudra Link**（手腕上的神經訊號手環）：點一下＝選、捏住＝捲、Air-Touch 指、點、拖放；評測說在空中精準移游標還是比滑鼠難。
[UploadVR](https://uploadvr.com/mudra-link-is-a-200-meta-neural-wristband-alternative-for-any-device)、
[Cybernews 上手](https://cybernews.com/gadgets/mudra-link-hands-on-ces-2025/)、
[GI 2026 的微手勢論文](https://cs.uwaterloo.ca/~dvogel/gi2026/papers/1053a.pdf)

### 1.4 研究：空中指向

| 題目 | 重點 | 對我們的意思 |
|---|---|---|
| 相對、絕對、離合器 | Vogel & Balakrishnan（UIST 2005）比了三種空中指向（射線、相對＋離合、混合）與兩種點擊（**AirTap**＝食指像按滑鼠鍵那樣點下、**ThumbTrigger**＝拇指往食指側邊點）。射線快但小目標不準；相對要離合器。 | 相對＋離合器是對的方向 |
| 點擊方法 | 原作者預期 ThumbTrigger 有「碰到」的觸感會比較好，探索性測試裡沒出現；Hennecke 等人重做：**兩者的時間與錯誤率量不出差別**，選 AirTap 是因為像滑鼠、觸控螢幕；也有人覺得拇指點不舒服、會累。 | 方法之間差別小，**偵測穩不穩才是重點** |
| 雙精度 | Nancel 等（TOCHI 2015）：單一模式的遠距指向在超大螢幕做不到高精度；提出可調的加速函數與「粗＋細」兩段的架構。 | 速度決定增益＋停住鎖精準 |
| 加速曲線 | Casiez & Roussel（UIST 2011）：Windows、macOS、X 的預設加速比固定增益快到 24%；提供量測與重現的工具。 | 不要用固定倍率 |
| 1€ 濾波 | Casiez 等（CHI 2012）：慢的時候截止頻率低（去抖）、快的時候高（不拖）。調法：beta 先 0，調 min cutoff 到靜止不抖，再把 beta 十倍十倍地加到快速移動不拖。 | 照這個流程，**在手掌單位上**調 |
| Midas touch | Jacob（CHI 1990）：看東西跟下指令分不開；他放棄眨眼、選了停住。 | 停住點擊要有「不點」與休息時段 |
| 手臂疲勞 | Consumed Endurance（Hincapié-Ramos 等，CHI 2014）：手臂彎著、在中間高度最省力；Gunslinger（UIST 2015）：手放下、大肌肉放鬆；Jang 等（CHI 2017）累積疲勞模型。 | 手肘放桌上的範圍、小動作模式 |
| 點擊時游標跑掉（Heisenberg 效應） | 確認選取的那一下（按鍵、捏）會擾動追蹤到的姿勢；Wolf 等（CHI 2020）的補償把錯誤降到 8.8%；Qiu 等（2026）估計手部直接選取 71.86% 的錯誤來自它；抖動是另一個問題（Batmaz 等）。 | **結構（穩定點）＋時間（凍結、倒帶）兩層都要** |

來源：[Vogel 2005](https://www.dgp.toronto.edu/~ravin/papers/uist2005_distantpointing.pdf)、
[Hennecke 等](https://www-alt.medien.ifi.lmu.de/pubdb/publications/pub/hennecke2011ODhs/hennecke2011ODhs.pdf)、
[Nancel 2015](https://hal.archives-ouvertes.fr/hal-01184544)、[Casiez & Roussel 2011](https://hal.archives-ouvertes.fr/inria-00635397)、
[1€ 官方頁](https://cristal.univ-lille.fr/~casiez/1euro)、[Jacob 1990](https://doi.org/10.1145/97243.97246)、
[Consumed Endurance](https://hci.cs.umanitoba.ca/publications/details/consumed-endurance-a-metric-to-quantify-arm-fatigue-of-mid-air-interactions)、
[Gunslinger](https://www.lri.fr/~anab/teaching/evaluation/papers/gunslinger.pdf)、
[Jang 2017](https://engineering.purdue.edu/cdesign/wp/wp-content/uploads/2017/05/CumulativeFatigue_CHI17_Jang-et-al..pdf)、
[Wolf 2020](https://www.uni-ulm.de/fileadmin/website_uni_ulm/iui.inst.100/institut/mitarbeiterbereiche/wolf/HeisenbergCHI20.pdf)、
[Qiu 2026](https://arxiv.org/abs/2602.01061)、[Batmaz 等](https://vvise.iat.sfu.ca/user/data/papers/nojitter.pdf)。

---

## 2. 跟 GestureToy 比

### 2.1 我們現在的控制器

以 `7f5e57f` 為底，加上平行中的 `work/airpause`、`work/snap`：

- **空中滑鼠**（`lab/air_mouse.py`）：食指尖（1€ 濾波，`min_cutoff=1.0`、`beta=2.0`，在 0～1 的畫面座標上）；畫面四周扣 15%；
  airpause 之後預設**相對**（手回來先穩 0.4 秒，從游標現在的位置接著走）、可選絕對；加速 off／low／high（螢幕寬／秒的 smoothstep）。
  捏一下＝左鍵（0.35 秒內、幾乎沒動），捏住＝拖，拇指碰中指＝右鍵，食指＋中指上下＝捲（預設關）。食指往拇指靠時游標定住。
  安全：剛進畫面 0.4 秒、畫面邊 4% 不點，點擊等 0.1 秒才送，兩次點擊至少隔 0.35 秒，手不見馬上放開；Esc／快捷鍵／雙手張開／停止鈕停；
  airpause 之後手不見＝暫停（不關），`idle_off` 分鐘可選擇關。指示在啟動器：一條紅黃的橫幅、收起時那條光變色。
- **用手選**（`gestures/navigator.py`）：捏住上下選、放開進入（snap 之後只有快速捏放才進入）、左右換頁、食指模式。
- **手勢庫**：70 個內建手勢＋自己錄的，可以綁任何快捷鍵（`type = "hotkey"`）；控制游標的那隻手不觸發手勢。

### 2.2 比較表

| 面向 | 我們 | 別人 | 判斷 |
|---|---|---|---|
| 指向點 | 食指尖（捏時用 `closing` 定住） | TouchFree 指根附近的穩定點；GPL 手勢滑鼠用中指根；Kazuhito00 用手掌中心 | **別人好**：點擊從結構上就不帶走游標 |
| 對應 | 相對（airpause）／絕對；回來不跳 | Gameface、eViacam、NonMouse 相對；Tracky 相對＋絕對混合（自動回中）；TouchFree 絕對 | 差不多；**缺軟回中** |
| 加速 | off／low／high，單位是螢幕寬／秒 | Gameface 的 S 形曲線；eViacam 加速＋動作門檻；Nancel 可調曲線 | **別人好**：要換成手的物理速度 |
| 平滑 | 1€（畫面座標） | TouchFree 1€＋死區＋外插；Gameface 加權視窗平均；NonMouse 移動平均 | 我們不差；**單位要改成手掌** |
| 開與關 | 設定裡打開、快捷鍵或按鈕開始；停法很多 | Tracky F9；Gameface 表情暫停；NonMouse 按住 Alt | **我們好**（停法） |
| 離開一下 | 手不見＝暫停（airpause） | Tracky：動實體滑鼠就讓位；NonMouse：放開 Alt、食指碰中指；Gameface：表情暫停 | **缺**：不用離開畫面的離合器、實體滑鼠讓位、打字不亂動 |
| 回饋 | 啟動器的橫幅與光條（離游標很遠） | TouchFree 游標圈；eViacam 倒數條；Tracky 游標旁 HUD；Leap 準星縮小 | **別人好**：要在游標旁邊 |
| 點擊 | 捏一下 | 捏（Vision Pro、Quest、MotionInput、HandControl、AirTouch）、食指彎（TouchFree AirClick）、拇指碰食指側（NonMouse、Quest 微手勢）、停住（Camera Mouse、eViacam、Tracky、Hover & Hold）、表情（Gameface、Head Pointer） | 方法 OK；**缺停住（無障礙）** |
| 點的時候游標 | 靠 `closing` 定住 | TouchFree：按下的死區＋慢慢縮；Wolf：時間倒帶 | **別人好** |
| 雙擊 | **不能**（`CLICK_GAP` 0.35 秒擋掉第二下） | NonMouse 0.5 秒內兩下；eViacam 點擊視窗；GPL 手勢滑鼠有手勢 | **我們缺**（bug 等級） |
| 右鍵 | 拇指碰中指 | NonMouse 按住不動 1.5 秒；eViacam 點擊視窗；表情 | 差不多 |
| 拖曳 | 捏住 0.35 秒或移動 0.3 個手掌 | Gameface 按住 500 ms；TouchFree 移 30 mm 才算 | 差不多；**缺死區防跳** |
| 捲動 | 食指＋中指上下（預設關、不穩） | Vision Pro 捏住拖＋甩、點一下停；handsfree pinchScroll；GPL 手勢滑鼠的速率控制 | **別人好**；缺慣性、水平捲 |
| 上一頁、切 App、快捷鍵 | 手勢庫綁 hotkey；控制游標的手不觸發 | Gameface 表情綁鍵；MotionInput 兩手分工；eViacam 方向手勢；Quest 微手勢當方向鍵 | 我們手勢最多；**缺「滑鼠模式下的指令手」預設** |
| 手離開畫面 | 暫停、放開鍵、回來穩 0.4 秒才接、帶著捏回來不算 | TouchFree 取消；eViacam 臉不見停；hobby 專案多半亂跳 | **我們好** |
| 校正 | 沒有（`margin_x`／`margin_y` 手改） | eViacam 精靈；Tracky 傾斜範圍；Gameface 動作大小；NonMouse 鏡頭擺法 | **我們缺** |
| 上手 | 練習場（滑動、捏）；沒有滑鼠教學 | Gameface Android 教學頁；Tracky 網頁 demo | **我們缺** |
| 無障礙 | 沒有 | Camera Mouse、eViacam、Tracky、Head Pointer、Eye Control | **我們缺** |
| 安全 | 很多停法、剛進來／邊上不點、頻率上限、延遲送出、手不見放開 | Gameface、GPL 手勢滑鼠關掉 FAILSAFE；Tracky 有休息時段 | **我們好**；可以借休息時段 |
| 系統管理員視窗 | 文件說會停，但沒有事先偵測 | 幾乎都不處理；要 uiAccess（簽章＋Program Files） | 都不好；**我們可以先偵測** |
| 多螢幕 | 只有主螢幕 | Gameface 換螢幕 | 別人好 |
| 隱私 | 影像不落地、網頁只拿 21 點 | 多數開 OpenCV 視窗顯示影像 | **我們好** |
| 測試 | 合成手＋`DryRunMouse` | Tracky「還沒有測試」；hobby 多半沒有 | **我們好** |

### 2.3 我們完全沒有的

1. 游標旁的回饋（狀態、捏的進度、拖曳中、暫停中）。
2. 校正（舒服的範圍、抖動、捏的距離、左右手、鏡頭擺法）與一段滑鼠教學。
3. 雙擊。
4. 停住點擊（無障礙）與「下一次點什麼」的選擇。
5. 碰到實體滑鼠或打字就讓位。
6. 捲動的慣性、水平捲動、滑鼠側鍵（上一頁／下一頁）。
7. 物理單位的增益曲線與「停住就精準」。
8. 啟動前就知道前景是系統管理員視窗。

### 2.4 我們比較好的

安全（停法、剛進畫面與邊上不點、頻率上限、延遲送出、手不見放開、拖曳中不見馬上放開）、手不見是暫停不是亂跳、
隱私、per-monitor DPI 正確的 `SendInput`（多數專案用 pyautogui）、70 個手勢＋自錄、兩隻手各自綁、練習場說得出「為什麼沒成」、
合成手測試、安裝程式、Apache-2.0。

---

## 3. 設計原則（從上面歸納）

1. **指向與點擊分開**：指向用不會被點擊帶走的點；點擊用手指。（TouchFree、Vision Pro、Quest 都是這樣，只是它們用眼睛或射線。）
2. **觸發看遲滯過的「開／關」，回饋看連續的強度**（Quest 的做法）：捏的距離畫成游標旁的圈，真正按下只看 `pinching`。
3. **不靠舉著手不動**：預設不用停住點擊，暫停不用維持任何姿勢，手肘可以放桌上。
4. **一切按著的東西，手不見就放開**；回來絕不點。
5. **用物理單位**（手的公分、秒），不用畫面比例：人離鏡頭遠近、鏡頭解析度不同，手感一樣。
6. **數字有預設、有校正、有量表**；安全的數字寫死。

---

## 4. 我們的控制器

### 4.1 一個模型：關／暫停／接手中

跟 `settings-redesign.md` 第 11 節同一個模型（那份管所有連續控制、畫面怎麼顯示）；這裡補空中滑鼠需要的兩個子狀態。

```mermaid
stateDiagram-v2
    [*] --> 關
    關 --> 暫停: 快捷鍵／停止鈕旁的開始／系統匣
    暫停 --> 對位: 主手在畫面裡、不是握拳、不在邊緣帶、不在鍵盤帶
    對位 --> 暫停: 0.4 秒內又不見／又握拳
    對位 --> 接手中: 穩 0.4 秒／記下相對的起點；還捏著的要先放開
    接手中 --> 寬限: 看不到手
    寬限 --> 接手中: 0.3 秒內回來（不重新對位）
    寬限 --> 暫停: 超過 0.3 秒／放開按鍵、取消待送的點
    接手中 --> 暫停: 握拳 0.3 秒／同上
    接手中 --> 讓位: 實體滑鼠移動（之後：打字）／同上
    讓位 --> 對位: 實體輸入停 1.0 秒
    暫停 --> 關: idle_off 分鐘（預設永不）
    接手中 --> 關: Esc／Ctrl+Alt+M／雙手張開／停止／手勢鎖／設定關掉／結束／錄手勢
    暫停 --> 關: 同上
    讓位 --> 關: 同上
```

- **讓位**（借 Tracky Mouse）：每一次我們送出游標位置都記下來（留 0.5 秒）；讀到的游標位置跟所有記下的都差 > 8 像素＝你自己動了滑鼠。
  不用裝鉤子（hook）。打字的讓位要分得出「真的鍵盤」與「我們送的鍵」，要低階鍵盤鉤子（`WH_KEYBOARD_LL` 的 injected 旗標），放 v0.5。
- **鍵盤帶**（新）：校正時「把手放在鍵盤上 2 秒」，記下手掌中心的高度；之後**手掌中心在那條線以下的手不接手**。
  鏡頭在螢幕上方時，打字的手常常在畫面最下面——這條線讓「手放回鍵盤」自然等於暫停（NonMouse 靠按住 Alt 解決同一件事）。
- **主手固定**：預設 `hand = "right"`（校正時選），不是 `any`：另一隻手是指令手，不能把滑鼠接走。
- `engage = "any"`（預設：不是握拳就接手）｜`"point"`（只有比食指時接手，給覺得「手在畫面裡就亂動」的人）。

**指示**（新：游標旁的光圈，`platform/overlay.py`）：一個置頂、不搶焦點、滑鼠穿得過去的分層小視窗
（`WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE`），跟著游標畫：

| 狀態 | 光圈 |
|---|---|
| 接手中 | 細的青色圈（半徑 14 px） |
| 捏的進度 | 圈隨著拇指—食指的距離縮小（只是回饋），真的按下時閃一下 |
| 拖曳中 | 實心點 |
| 捲動中 | 上下（或左右）箭頭 |
| 精準鎖 | 圈變小一半 |
| 對位 | 琥珀色圈順時針填滿（0.4 秒） |
| 暫停／讓位 | 琥珀色虛線圈，留在游標旁 |
| 快出畫面 | 圈的那一側一個箭頭 |
| 關 | 沒有 |

啟動器的橫幅與光條照舊（`settings-redesign.md` 的狀態球三色）。光圈可以關（`overlay = false`），關了就只剩啟動器上的。

### 4.2 指向點：食指根＋手掌中心

```
錨點 = 0.6 × 食指根（MediaPipe 第 5 點）＋ 0.4 × 手掌中心（第 0、5、9、13、17 點的平均）
```

- 點擊時動的是指尖（捏、微點）或拇指；**食指根幾乎不動**。TouchFree 的 `INDEX_STABLE` 是食指根與第一關節的中點，
  我們用食指根，因為微點會彎第一關節。混一點手掌中心是為了更穩（掌根那幾點是 MediaPipe 最準的）。
- 手腕轉動也會帶動食指根，所以細的移動（轉手腕）還在。
- `anchor = "knuckle"`（預設）｜`"palm"`（最穩、最鈍）｜`"tip"`（舊的行為：絕對對應時「指哪到哪」的感覺）。
- 跟 `settings-redesign.md` 10.9 的 `anchor = "auto"`（微點跟指根、捏跟指尖）不同：**捏也一樣會把指尖拖走**
  （這就是 Heisenberg 效應），所以兩種都跟指根。

### 4.3 對應：相對為預設，聰明地重新對位

**單位**：「手掌」＝手腕到中指根（現有的 `palm_size`），約 9 公分（`strokes.PALM_CM`）。手的位移換成公分：
`Δ公分 = Δ畫面 ÷ 手掌（畫面）× 9`。手掌的大小用慢的平均（時間常數 1 秒，**只在手慢的時候更新**）：手轉一下、快速移動時糊掉，尺不會跟著變。

**相對**（預設）：

```
v   = 錨點的速度（公分／秒，用 1€ 濾波器裡的導數估計）
g(v)= 增益（螢幕寬／公分），4.4 的 S 形曲線
Δ游標 = g(v) × Δ公分 × 回中係數 × (1, y_boost × 螢幕寬／螢幕高)
```

- 游標位置一律送**絕對座標**（現在的 `SendInput` 做法），我們自己算加速；**不要**送相對移動，不然 Windows 的「增強指標精確度」會再加速一次。
- 回來（暫停→對位→接手）：從**游標現在的位置**接著走（airpause 做好的）；碰過實體滑鼠也接得上。
- 游標頂到螢幕邊：多出來的移動直接丟掉——手往回一動游標馬上往回（等於偏移跟著縮），不會有死區。
- **到邊了**（airpause 的提示）：錨點走到舒服範圍的邊、游標還沒到螢幕邊 → 光圈那一側亮，提示「放下手、從中間再來」（像把滑鼠拿起來放回墊子中間）。
- **軟回中**（新，借 Tracky Mouse「傾斜影響」的想法）：`e = 絕對對應的位置 − 游標`（舒服範圍對到整個螢幕）；手的移動方向跟 `e` 同向時
  增益 ×(1＋k)、反向時 ×(1－k)，`k = recenter`（預設 0.25；0＝純相對）。手跟游標的關係會慢慢被拉回「手在舒服範圍的中間＝游標在螢幕中間」，
  到邊了的次數變少，但每一下的移動還是跟手、不會自己動。**手不動時絕不移動游標。**
- `y_boost`（預設 1.2）：手肘放桌上時上下能動的範圍比左右小（Tracky 的預設 Y 靈敏度是 X 的兩倍，eViacam、Gameface 都分軸）。

**絕對**（選項 `mapping = "absolute"`）：舒服範圍（校正來的，沒有就照 `margin_x`／`margin_y`）對到 **−2%～102%** 的螢幕再夾回來，
螢幕邊一定點得到（Fitts 定律：邊是無限大的目標）；不加速；回來時游標 0.25 秒滑過去、這段時間不點。

### 4.4 平滑與增益

**1€ 濾波**：濾**錨點**、在**手掌單位**上（距離鏡頭遠近都一樣），用每一格真正的時間差（掉格也對）。

| 參數 | 起始值 | 為什麼 |
|---|---|---|
| `min_cutoff` | 0.8 Hz | 靜止時的抖動：目標「精準增益下 ≤ 0.5 像素 RMS」；校正時量你的靜止抖動自動定（4.8） |
| `beta` | 1.5（每手掌／秒） | 手 5 手掌／秒（45 公分／秒）時截止頻率 ≈ 8.3 Hz（時間常數 19 ms）、2.2 手掌／秒（20 公分／秒）≈ 4.1 Hz（39 ms），慢慢移 0.2 手掌／秒時 ≈ 1.1 Hz |
| `d_cutoff` | 1.0 Hz | 論文的預設 |

（現在的 `beta = 2.0` 是在 0～1 的畫面座標上；手掌約 0.15～0.25 個畫面高，換成手掌單位只有 0.3～0.5——手掌 0.2 個畫面高時，
45 公分／秒的時間常數約 53 ms、20 公分／秒約 84 ms，比上表拖很多。）
調法照論文：`beta = 0`，把 `min_cutoff` 往下調到靜止不抖、慢移不黏；再把 `beta` 十倍十倍地加，直到快速移動不拖。
`cursorlab`（第 7 節）用合成的雜訊先找一組，真鏡頭再微調。

**增益曲線**（螢幕寬／公分；S 形，Gameface 與 Nancel 都是這個形狀）：

```
g(v) = g_min + (g_max − g_min) / (1 + exp(−(v − v_mid) / v_w))
```

| 預設 | `g_min` | `g_max` | `v_mid`（公分／秒） | `v_w` | 1 公分慢慢移（2 公分／秒） | 快速掃過全螢幕要 |
|---|---|---|---|---|---|---|
| 慢 | 0.010 | 0.05 | 12 | 4 | 約 25 像素（1920 寬） | 約 20 公分 |
| **中**（預設） | 0.012 | 0.08 | 10 | 3.5 | 約 35 像素 | 約 12.5 公分 |
| 快 | 0.016 | 0.12 | 8 | 3 | 約 55 像素 | 約 8.3 公分 |
| 小動作 | 0.02 | 0.20 | 6 | 2.5 | 約 95 像素（1 公釐＝10 像素：精準靠精準鎖） | 約 5 公分（只轉手腕） |

- 「快速掃過全螢幕要」＝全速時的 1／`g_max`（真的一筆有加速、減速段，會再長一點）。
- 最大與最小的比是 5～10 倍（跟電腦滑鼠的預設曲線同一個等級）。這些是**起始值**：沒有真鏡頭，量完再改（第 7 節的門檻）。
- 校正會把整條曲線乘一個倍數，讓「你的舒服範圍的寬度，以中等速度移過去 ≈ 1.2 個螢幕寬」。
- 舊設定的 `acceleration`：`off`＝固定增益（`g_min = g_max =` 中的 `v_mid` 那一點）、`low`＝中、`high`＝快。

**精準鎖**（`precision = true`，預設開）：手慢於 1.5 公分／秒持續 0.25 秒 → 增益再 ×0.6、光圈縮小；手快過 6 公分／秒才解開（遲滯）。
這是「粗＋細」兩段式（Nancel）的自動版：你減速靠近目標時，修正的那一下不會因為速度一跳就變成大增益。
鎖住時再加一個很小的輸出死區（0.004 手掌，約 0.4 mm）：靜止時游標完全不動。

**游標幫浦**（v0.5）：鏡頭 30 fps，游標就 33 ms 跳一次，看起來一格一格。一條 120 Hz 的小執行緒把游標用臨界阻尼（時間常數 8 ms）
往目標補過去；不增加可感覺的延遲。

### 4.5 點擊

#### 4.5.1 四種方法

| | 捏（拇指尖碰食指尖） | 食指微點（食指彎下去再回來） | 拇指點（拇指點食指側邊） | 停住（不動 N 秒＝點） |
|---|---|---|---|---|
| 誰在用 | Vision Pro、Quest、MotionInput、HandControl、AirTouch；我們現在 | TouchFree AirClick；Vogel 的 AirTap | NonMouse；Quest 微手勢；Vogel 的 ThumbTrigger | Camera Mouse、eViacam、Tracky、Hover & Hold、Vision Pro 停住控制 |
| 用 MediaPipe 偵測 | **最穩**：兩個指尖的距離÷手掌，有遲滯（已經調過） | 看食指彎曲（3D 點）；手指正對鏡頭時量不準；0.15 秒的動作在 30 fps 只有 4～5 格 | 拇指是最不準的一根；手放鬆時拇指本來就靠在食指邊，「碰」跟「靠著」難分 | 只看錨點有沒有停住，最簡單 |
| 觸感 | **有**（兩指相碰） | 沒有 | 有（碰到食指） | 沒有 |
| 帶走游標 | 會帶走指尖（錨點在指根就不會） | 會帶走指尖（同上） | 幾乎不動 | 不會 |
| 疲勞 | 低 | 低 | **最低**（手可以半握著放鬆） | 中（要停住） |
| 誤點 | 拿東西、拿筆 | 打字、手指放鬆 | 手放鬆時 | **高**（每次停下來看東西都會點） |
| 雙擊、拖 | 捏兩下；捏住＝拖 | 點兩下；拖要另外的方法 | 點兩下；拖要另外的方法 | 要先選「下一次做什麼」 |

#### 4.5.2 建議

- **v0.4 預設：捏**（快捷 0.35 秒內放開＝點、捏住或捏著移動＝拖）。理由：偵測最穩、有觸感、跟 XR 的習慣一樣；
  把錨點移到指根＋4.5.3 的防跳之後，捏原本最大的缺點（游標被拖走）就沒了。
- **食指微點**（`click = "tap"`，實驗）：偵測照 `settings-redesign.md` 10.2（彎曲為主、相對下沉為輔、下去又回來、手在動時不算、
  中指無名指小指沒一起彎、拇指沒靠近），**TouchFree AirClick 的數字當第二個參考**（食指相對手掌 ≥ 30°、≥ 180°／秒）。
  畫面低於 24 fps 自動退回捏。翻成預設的門檻（那份 10.7）：靜止 20 次點到 ≥ 17 次、移動游標 1 分鐘誤點 ≤ 1 次、點的位置偏移 ≤ 10 像素。
- **拇指點**（`click = "thumb"`，實驗，v0.5）：給「手半握放在桌上」或鏡頭從上面拍（NonMouse 的擺法）的人。
  偵測：拇指尖到食指根—第一關節那一段的距離÷手掌，**看動作不看狀態**——0.4 秒內「靠近到門檻以下再離開到門檻以上」才算一次，
  而且其他三指是彎的；靠著不動不算。研究量不出它比較好，偵測風險最高，所以排在微點之後。
- **停住**（`click = "dwell"`，無障礙）：`dwell_time` 0.8 秒（Camera Mouse 建議 1 秒、Tracky 預設 0.5 秒）、`dwell_radius` 螢幕寬 1.5%；
  光圈就是倒數；**點擊輪**（借 eViacam 點擊視窗的想法）：停住時光圈旁長出 5 個小格（左鍵、右鍵、雙擊、拖、不點），
  看哪一格就是下一次的動作，預設回到左鍵；「不點」是鎖定的，看文件時用。**休息時段**（借 Tracky）：點完 1.0 秒、開始後 1.5 秒、
  切換 App 後 1.0 秒不點。

#### 4.5.3 點的時候游標怎麼不動（三層）

1. **結構**：錨點在指根（4.2）。
2. **凍結＋倒帶**：偵測到點擊**開始**（捏：`closing` 且距離在縮；微點：彎曲速度過門檻；拇指點：拇指在靠近）→ 游標凍住，
   並退回**開始前 80 ms** 的位置（留 0.3 秒的歷史；導覽的食指模式已經有 `_rewind_point`）。放開時再凍 80 ms（放開也會擾動）。
   相對對應下「解凍」＝從那一刻的錨點重新算位移，凍住期間的移動丟掉——不會跳。
3. **按下的死區**（借 TouchFree）：按下之後游標不動，直到錨點離按下的位置 > 0.25 手掌（約 2.2 公分；TouchFree 是 30 mm）才開始拖；
   開始拖的那一刻不把那 2.2 公分一次補上，而是把它當偏移、在 150 ms 內慢慢還回去——游標不會在「點」變成「拖」的那一下跳。
   沒超過死區、0.35 秒內放開＝點在凍住的那一點。

#### 4.5.4 雙擊、右鍵、拖曳

- **雙擊**：「點擊群」——第一下之後，在系統的雙擊時間內（`GetDoubleClickTime`，預設 500 ms）、錨點移動沒超過系統的雙擊範圍
  （`SM_CXDOUBLECLK`）的第二下，**送在第一下的同一點**，兩下算一群。頻率上限（0.35 秒）改成**群與群之間**。三連點不做。
- **右鍵**：拇指碰中指點一下（現有，`right_click = "middle_pinch"`）；選項 `"long_press"`：捏住不動 0.8 秒放開＝右鍵
  （觸控螢幕的習慣；NonMouse 是 1.5 秒）——開了之後「捏住不動」不再變成拖曳，拖曳只看「捏著移動超過死區」。
- **拖曳**：捏住＋移動超過死區（4.5.3）。按住超過 30 秒不動＝自動放開（按住的鍵是最危險的狀態）。

### 4.6 捲動、上一頁、切 App、快捷鍵

#### 4.6.1 捲動：拇指碰中指捏住拖（`scroll = "middle_drag"`，預設）

一套文法像滑鼠：**食指捏＝左鍵**（點一下／按住拖）、**中指捏＝第二顆鍵**（點一下＝右鍵、捏住拖＝捲動）。

- 捏住中指 0.35 秒內、沒移動超過 0.15 手掌就放開＝右鍵；移動超過了＝開始捲，這一次就不會右鍵。
- 方向：預設「**內容跟著手走**」（`scroll_direction = "natural"`：手往上＝頁面往上＝看下面的內容，像觸控板與 Vision Pro）；
  可選 `"wheel"`（像滾輪）。第一個 1 公分決定軸：上下是左右的 1.5 倍＝直的，反過來＝橫的（`MOUSEEVENTF_HWHEEL`），之後鎖住這一軸。
- 量：`捲動像素 = Δ公分 × scroll_speed`（預設 60 像素／公分，也有慢快的加速）；換成滾輪的單位送（120＝一格，**可以送小於 120 的值**，
  支援平滑捲動的程式會照比例捲，其他程式累積到 120 才動）。
- **慣性**（`momentum = true`）：放開時速度 > 15 公分／秒 → 照放開時的速度繼續捲、指數衰減（時間常數 0.4 秒），
  慢於 50 像素／秒、再捏任何一下、手不見、暫停時馬上停（Vision Pro：「甩一下捲、點一下停」）。
- `scroll = "two_finger"`：舊的食指＋中指上下（留著當選項）；`"off"`。
- 一格畫面最多捲 3 格滾輪（現有的 `MAX_SCROLL`）照舊當上限。

#### 4.6.2 上一頁／下一頁、切 App、快捷鍵：交給「指令手」

主手忙著指，姿勢一變游標就會動；所以**指令交給另一隻手**（MotionInput 的兩手分工、Guiard 的雙手模型）。這不需要新機制：
控制游標的那隻手本來就不觸發手勢，另一隻手照常走手勢庫。要補的是**「空中滑鼠接手中」才有效的預設綁定**
（`settings-redesign.md` 第 4 節「什麼時候有效」）：

| 指令手 | 等於 | 為什麼這樣送 |
|---|---|---|
| 比 V 往左滑（`left.motion.v_swipe_left`） | 上一頁＝**滑鼠側鍵 XBUTTON1** | 側鍵送到游標底下那個視窗，瀏覽器、檔案總管、VS Code 都認；比 Alt+← 通用 |
| 比 V 往右滑 | 下一頁＝XBUTTON2 | 同上 |
| 比食指往左滑（`left.fingers.1000.swipe_left`） | Alt+Tab 一下（回到上一個 App） | 按一下就放，不按住 Alt |
| 比食指往上滑 | Win+Tab（工作檢視），然後主手點你要的視窗 | 「選很多個裡的一個」交給指的，不要按住 Alt 一直 Tab |
| 你綁的任何手勢 | 任何快捷鍵（Ctrl+C、Ctrl+V、Ctrl+Z、Enter、Esc…） | 現有的 `type = "hotkey"`＋`settings-redesign.md` 第 9 節的四步精靈 |

- 只有一隻手可以用的人（另一隻在鍵盤或拿杯子）：主手比 V 左右滑也算——**姿勢一離開「指」就先凍住游標**（跟 4.5.3 一樣），滑完再解凍；v0.5。
- 平台層補 `Mouse.xbutton(1|2)`（`MOUSEINPUT` 的 `XBUTTON1`／`XBUTTON2`）與 `Mouse.hscroll()`。
- **按住修飾鍵**（Ctrl＋點＝多選、Shift＋點＝範圍選）：指令手握拳＝按住 Ctrl，放開或手不見馬上放開、最多 10 秒、光圈上顯示「Ctrl」。
  有用但危險（按住的鍵），排在後面。
- **手勢輪盤**（以後）：指令手捏住→游標旁出現 4～8 格的輪盤（你的快捷鍵）→往一個方向移→放開＝送那個鍵。
  eViacam 的「停住再往一個方向動」、Quest 微手勢當方向鍵是同一個想法：方向比手型好記、好比。

### 4.7 手的文法（總表）

| 手 | 動作 | 等於 |
|---|---|---|
| 主手 | 手在畫面裡（不是握拳、在鍵盤帶以上）穩 0.4 秒 | 接手（光圈變青） |
| 主手 | 移動 | 移游標（慢＝準、快＝遠；停住自動精準） |
| 主手 | 拇指碰食指，很快放開 | 左鍵點一下 |
| 主手 | 0.5 秒內點兩下 | 雙擊 |
| 主手 | 拇指碰食指捏住、移動 | 拖曳（移超過 2.2 公分才開始） |
| 主手 | 拇指碰中指，很快放開 | 右鍵 |
| 主手 | 拇指碰中指捏住、上下（左右）移動 | 捲動；甩一下放開有慣性 |
| 主手 | 握拳 0.3 秒、手放下、移出畫面、放回鍵盤 | 暫停（游標留著、按鍵放開） |
| 指令手 | 比 V 往左／右滑 | 上一頁／下一頁 |
| 指令手 | 比食指往左滑／往上滑 | 上一個 App／工作檢視 |
| 指令手 | 你綁的手勢 | 任何快捷鍵 |
| 兩手 | 都張開停住 | **關掉空中滑鼠**（停一切） |
| 鍵盤 | Esc、Ctrl+Alt+M | 關掉空中滑鼠 |
| 實體滑鼠 | 動一下 | 讓位（停 1 秒、手穩了再接回） |

### 4.8 校正與上手

#### 4.8.1 校正（「設定 → 空中滑鼠 → 重新校正」，約 25 秒，可以只做其中一步）

| 步驟 | 你做什麼 | 量什麼、寫到哪 |
|---|---|---|
| 1. 哪隻手 | 點「右手」或「左手」 | `hand`；另一隻自動是指令手 |
| 2. 鏡頭在哪 | 螢幕上方（預設）／俯拍桌面 | `placement`；俯拍時舒服範圍的預設不同、上下對應反過來（v0.5） |
| 3. 舒服的範圍 | 手肘放桌上，像擦一扇小窗戶一樣隨便移 6 秒 | 錨點的 5%～95% 分位數，各邊放寬 15%，至少 0.25×0.2 個畫面、離畫面邊 ≥ 6% → `region`；增益倍數（4.4） |
| 4. 鍵盤帶 | 手放回鍵盤上 2 秒 | 手掌中心的高度（再往上 3%）→ `keyboard_line`；量不到（手不在畫面裡）就不設 |
| 5. 靜止 | 手舉著不動 2 秒 | 錨點的抖動 σ → 自動選 `min_cutoff`（讓精準增益下的殘餘抖動 ≤ 0.5 像素） |
| 6. 捏 | 張開、捏緊各 3 次 | 你的張開與捏緊的距離 → 個人的 `pinch_on`／`pinch_off`（現有的 0.35／0.55 是起點） |
| 7.（選微點時）點 10 下 | 照 `settings-redesign.md` 10.6 | `tap_depth` |

校正的結果是一般的設定值（寫進設定檔、可以手改、可以重來）。沒校正也能用：全部有預設。

#### 4.8.2 60 秒教學（在練習場裡；**只有游標在 GestureToy 自己的視窗上時才真的點**）

| 秒 | 畫面 | 過關條件 |
|---|---|---|
| 0–8 | 「把右手舉到鏡頭前」；光圈出現、對位填滿 | 接手 |
| 8–18 | 三個大圓點，依序移過去 | 三個都碰到 |
| 18–28 | 三個按鈕，捏一下點 | 點到 3 個（點錯不扣分，說「捏完馬上放開」） |
| 28–36 | 一張卡片拖進框裡 | 放進去 |
| 36–44 | 一長串清單，拇指碰中指捏住往上撥 | 捲到底 |
| 44–52 | 「握拳，或把手放下」→「回來」 | 暫停後再接手，游標沒跳 |
| 52–60 | 「按 Esc 或雙手張開：全部停」 | 變成關 |

每一步可以跳過；做完寫「教學做完了」，之後設定頁的「開始」旁邊不再提示。
**練習的限制**（新）：教學時送點擊前看游標底下的視窗（`WindowFromPoint`）是不是我們的，不是就不點（游標照樣動）。

### 4.9 減少疲勞

- **手肘放桌上**是預設姿勢：教學第一頁一張圖；舒服範圍的預設中心在畫面 62% 的高度（鏡頭在螢幕上方時，手肘放桌上的手在畫面下半）。
- **小動作模式**（速度「小動作」）：只轉手腕、手指就能掃過整個螢幕；精準靠慢速。
- **暫停不用維持任何姿勢**：手放下就好；回來從原地接著走（不用記剛剛手在哪）。
- **不要求舉著不動**：預設不用停住點擊；捲動有慣性（不用一直撥）。
- 指令交給另一隻手，兩隻手輪流休息。
- 以後：手在畫面上半部連續接手超過 3 分鐘 → 一次輕提示「手肘放下來、範圍往下移」（Consumed Endurance：手臂彎著、中間高度最省力）。

### 4.10 安全（不能壞的；數字寫死，照現在空中滑鼠的規矩）

1. **進來絕不點**：對位 0.4 秒內不動不點；帶著捏（或彎著的手指）回來的那一次不算，放開再來。
2. **邊上不點**：指尖或手掌中心離畫面邊 4% 以內不點；8% 以內提示「快出畫面了」。
3. **點擊延遲送出**：等 0.1 秒，這段時間手不見就取消。
4. **頻率上限**：點擊群之間至少 0.35 秒；另加**爆量上限**：3 秒內超過 6 次按下 → 自動暫停、光圈與橫幅說「點太快了，先停一下」
   （偵測在門檻上抖的時候，不會變成連點）。
5. **按著的東西**：手不見、暫停、讓位、關，同一格就放開全部按鍵；拖曳按住超過 30 秒自動放開；捲動的慣性在暫停時停。
6. **停一切**：Esc（開著時全域）、Ctrl+Alt+M、雙手張開、停止鈕、手勢鎖、設定關掉、錄手勢、結束——在任何狀態都是**關**，不是暫停。
7. **系統管理員視窗（UIPI）**：Windows 擋掉送到較高權限視窗的模擬輸入，而且 `SendInput` 的回傳值與錯誤碼**都不會說是被 UIPI 擋的**。
   所以**事先查**：每次按下前看游標底下的視窗（與前景視窗）的行程權限等級（`OpenProcess` → `OpenProcessToken` →
   `TokenIntegrityLevel`，跟自己比；打不開也當成較高），較高 → 不送、光圈與橫幅說「這個視窗是系統管理員權限，空中滑鼠點不到」。
   **不做 uiAccess**：它要程式簽章、裝在 Program Files（要管理員才能寫的地方）、manifest 寫 `uiAccess="true"`，
   跟我們「目前使用者安裝、不要管理員」的安裝程式衝突。
8. **安全桌面**（UAC 提示、鎖定畫面、Ctrl+Alt+Del）：送不進去 → 暫停並說原因。
9. **讓位**：碰到實體滑鼠就讓，絕不跟你搶游標。
10. HTTP 照舊：沒有任何端點收座標、按鍵、目標；設定只經過設定畫面的寫入（同一個驗證器）。隱私照舊：只用 21 個點。

### 4.11 效能

**延遲預算**（移動：手動了到游標在螢幕上動了）

| 段 | 現在（估計） | 目標 | 怎麼做 |
|---|---|---|---|
| 鏡頭曝光＋讀出 | 30 fps：平均 33～50 ms | 60 fps：17～25 ms | 鏡頭支援 640×480@60 就用（MJPG），空中滑鼠開著時才要 |
| 驅動／DirectShow 的緩衝 | 0～66 ms（推論慢於一格時會堆） | ≤ 10 ms | `CAP_PROP_BUFFERSIZE = 1`；量「讀到時間」與「處理時間」，落後就丟舊格 |
| 翻轉、轉色 | 1～2 ms | 同 | |
| MediaPipe 手部（VIDEO 模式） | 官方：Pixel 6 CPU 平均 17 ms（電腦要自己量） | ≤ 20 ms | 第一格以後追蹤沿用上一格的框，不必每格找手掌 |
| 手勢庫＋控制器（純 Python） | 0.04～0.1 ms（`docs/gestures.md` 實測） | < 1 ms | |
| 1€ 的等效落後 | 45 公分／秒時約 53 ms（現在的參數） | 45 公分／秒時 ≤ 20 ms | 4.4 的參數 |
| `SendInput` → 螢幕 | 約 1 ms＋螢幕一格（60 Hz：0～16 ms） | 同 | 游標幫浦讓移動連續（不減延遲） |
| **合計** | 約 90～170 ms | **30 fps：p50 ≤ 100 ms、p95 ≤ 140 ms；60 fps：p50 ≤ 80 ms** | |

**點擊**：捏到判定（遲滯）約 30～60 ms＋刻意的 100 ms 延遲送出 → 目標 ≤ 200 ms。

**CPU**：目標「鏡頭＋MediaPipe＋控制器 ≤ 一顆核心的 25%（30 fps）」，要在 Windows 量（`--bench-air`，第 7 節）。
**看不到手超過 5 秒降到 15 fps**（HandControl 的省電作法），看到手馬上回 30／60。畫面低於 24 fps：微點自動退回捏、橫幅說一聲。

### 4.12 設定：簡單與進階

**簡單**（設定 → 空中滑鼠，一頁五樣）：開關＋快捷鍵；用哪隻手；速度（慢／中／快／小動作）；點擊方式（捏／微點〔實驗〕／拇指點〔實驗〕／
停住〔無障礙〕）；捲動（開關＋方向）；一顆「重新校正」。

**進階**（摺起來；每一個旁邊有即時的量表）：對應、錨點、增益曲線四個數字、精準鎖、軟回中、`y_boost`、濾波三個數字（旁邊即時顯示抖動）、
舒服範圍、鍵盤帶、捲動速度與慣性、右鍵方式、停住的時間與範圍、讓位、光圈、fps、`idle_off`、接手的手型。

**寫死、不給調**：4.10 的所有數字。

```toml
[air_mouse]
enabled = false
hotkey = ["ctrl", "alt", "m"]
hand = "right"              # right | left | any（any：另一隻手不再是指令手）
speed = "normal"            # slow | normal | fast | small（小動作）
click = "pinch"             # pinch | tap（實驗）| thumb（實驗）| dwell（無障礙）| both（捏與微點都算點）
right_click = "middle_pinch" # middle_pinch | long_press | off   （舊的 true／false：true＝middle_pinch）
scroll = "middle_drag"      # middle_drag | two_finger | off    （舊的 true＝two_finger、false＝off）
scroll_direction = "natural" # natural（內容跟著手）| wheel
mapping = "relative"        # relative | absolute
idle_off = 0                # 暫停幾分鐘自動關；0＝永不

# ---- 進階（不寫＝預設；校正會寫其中幾個）----
# anchor = "knuckle"        # knuckle | palm | tip
# gain = [0.012, 0.08, 10.0, 3.5]   # g_min, g_max, v_mid（公分／秒）, v_w；寫了就蓋過 speed
# precision = true          # 停住自動精準
# recenter = 0.25           # 軟回中 0～0.5；0＝純相對
# y_boost = 1.2
# min_cutoff = 0.8          # 1€（手掌單位）；舊的設定檔寫在畫面單位，讀到舊值照比例換算並在設定畫面說一聲
# beta = 1.5
# d_cutoff = 1.0
# region = [0.18, 0.30, 0.82, 0.88] # 舒服範圍（畫面比例：左、上、右、下）；不寫＝照 margin_x／margin_y
# keyboard_line = 0.9       # 手掌中心低於這條線（畫面比例）不接手；不寫＝沒有
# scroll_speed = 60         # 像素／公分
# momentum = true
# dwell_time = 0.8          # 秒（click = "dwell"）
# dwell_radius = 0.015      # 螢幕寬的比例
# takeover = true           # 碰實體滑鼠就讓位
# overlay = true            # 游標旁的光圈
# engage = "any"            # any | point（只有比食指時接手）
# fps = 30                  # 30 | 60（鏡頭支援才有用）
# margin_x / margin_y / acceleration / lost_stop：舊的照樣讀（acceleration 換成 speed；lost_stop 已改成暫停）
```

跟 airpause 的名字一致（`mapping`、`idle_off`、`margin_x`、`min_cutoff`、`beta`、`right_click`、`scroll`、`hotkey`）；
跟 `settings-redesign.md` 10.9／11.11 一致（`click`、`anchor`、`engage`），只多了 `thumb`、`dwell` 兩個值與 `anchor` 的預設改成 `knuckle`。
驗證器照規矩只在 `config.py`；新舊對照照那份第 12 節（舊的設定檔一個字都不用改）。

---

## 5. 向誰借什麼

原則：**只借想法，不搬程式碼**。這些公式都很短，照論文與文件自己寫，程式註解寫「想法來自 X（連結）」。
GPL 的（eViacam、GPL 手勢滑鼠）**連看著改寫都不做**，只借描述得出來的互動設計。

| 來源 | 授權 | 借的想法 | 程式碼 |
|---|---|---|---|
| Ultraleap TouchFree | Apache-2.0 | 穩定的食指點；按下的死區、開始拖之後慢慢縮與偏移慢慢還；手不見＝取消；AirClick 的角度與角速度當微點的參考；Hover & Hold 的時間 | 不搬。真的要搬 `PositionStabiliser` 的話：保留原檔頭的版權與授權聲明、在檔頭寫「GestureToy 改過」、把 Apache-2.0 全文與來源放進 `packaging/third_party/`、`packaging/notices.py` 加一條（它沒有 NOTICE 檔，所以不用轉 NOTICE） |
| Google Project Gameface | Apache-2.0 | S 形加速；按住多久變拖曳；暫停、回中間、換螢幕可以綁；每個手勢自己的門檻；設定檔分 profile | 不搬（S 形曲線三行，照公式寫） |
| NonMouse | Apache-2.0 | 鏡頭擺法（正面／俯拍）；拇指碰食指側＝點；「打字時不動」的離合器（我們用鍵盤帶與讓位做到）；0.5 秒內兩下＝雙擊 | 不搬 |
| simple-virtual-mouse | Apache-2.0 | 手掌中心當指標 | 不搬 |
| Tracky Mouse | MIT | 實體滑鼠讓位（用送過的游標歷史分辨）；休息時段；相對＋絕對混合＝軟回中；游標旁的 HUD；F9 全域開關 | 不搬。要搬的話：保留版權聲明與 MIT 許可文字（放 `packaging/third_party/`） |
| Enable Viacam | GPL-3.0 | 點擊視窗（下一次點什麼、不點）；停住後往方向動＝動作；動作門檻；從動作範圍自動算速度的精靈；臉不見停 | **不碰** |
| Gesture-Controlled-Virtual-Mouse | GPL-3.0 | 游標跟手根部的點；位移死區；捏住的速率控制 | **不碰** |
| Camera Mouse、macOS Head Pointer、Windows 眼控 | 非開源 | 停住時間與範圍；「暫停／重新校正」可以綁；先粗後細的精確滑鼠 | — |
| Apple、Meta、Mudra 的公開說明 | — | 捏＝選取；觸發看遲滯的開關、回饋看強度；甩一下捲、點一下停；微手勢當方向鍵不當連續捲；手放腿上 | — |
| 論文 | — | 1€（我們已經有自己的實作）；Nancel／Casiez 的增益；Wolf 的倒帶補償；疲勞研究 | — |

---

## 6. 分期

工作量：S ≤ 1 天、M 2～4 天、L 1～2 週（含測試與文件）。風險：低／中／高（多半是「沒有真鏡頭、沒有 Windows 桌面」）。

### v0.4（一定要有）

| # | 項目 | 工作量 | 風險 | 備註 |
|---|---|---|---|---|
| 1 | 跟 airpause／ux 合流：一個 presence 狀態機（`gestures/presence.py`）、握拳離合器、實體滑鼠讓位、鍵盤帶 | M | 中 | 握拳與捏在真鏡頭下分不分得開要量 |
| 2 | 錨點（食指根＋手掌中心）＋點擊防跳三層（凍結、倒帶 80 ms、按下死區與慢慢還） | M | 低～中 | 純 Python，合成手測得到 |
| 3 | 物理單位：手掌尺的慢平均、S 形增益三＋一組預設、精準鎖、1€ 移到錨點的手掌單位 | M | 中 | 數字要真鏡頭調 |
| 4 | 雙擊（點擊群、系統雙擊時間與範圍）、頻率上限改成群之間、爆量上限 | S | 低 | 修掉「不能雙擊」 |
| 5 | 拇指碰中指：點＝右鍵、捏住拖＝捲（平滑、慣性、水平），`Mouse.hscroll` | M | 中 | |
| 6 | 游標旁的光圈（`platform/overlay.py`：分層、穿透、置頂、per-monitor DPI；dry-run 只記錄） | M～L | 中～高 | 只能在 Windows 上看 |
| 7 | 系統管理員視窗偵測（`platform/win32.py`）、安全桌面時暫停 | S | 低～中 | |
| 8 | 校正（左右手、舒服範圍、鍵盤帶、靜止抖動、捏的距離） | M | 中 | |
| 9 | 60 秒教學（練習場）＋練習的限制（只點自己的視窗） | M | 低 | |
| 10 | `cursorlab`＋測試＋每一段的時間戳、`--bench-air` | M | 低 | 第 7 節 |
| 11 | 鏡頭：`CAP_PROP_BUFFERSIZE = 1`、量真的 fps、看不到手降到 15 fps | S | 低～中 | |

完成的標準：第 7 節的合成門檻全過；在 Windows 真鏡頭照 7.4 試一輪、結果寫進 `docs/trial-week.md`。

### v0.5

- 食指微點（`click = "tap"`）與拇指點（`"thumb"`）：偵測、即時量表、10 下校正；照 4.5.2 的門檻決定要不要翻成預設。
- 軟回中（`recenter`）。
- 指令手的預設綁定（側鍵上一頁／下一頁、Alt+Tab、Win+Tab）＋「空中滑鼠接手中才有效」；主手換姿勢先凍住。
- 打字讓位（低階鍵盤鉤子分辨真的鍵盤）。
- 停住點擊（無障礙）：倒數光圈、點擊輪、休息時段。
- 60 fps 模式、游標幫浦（120 Hz）。
- 俯拍桌面的鏡頭擺法、多螢幕（虛擬桌面的換算已經在 `mouse.absolute`）。

### 以後

- 手勢輪盤（指令手捏住＋方向＝快捷鍵）。
- 按住修飾鍵（Ctrl／Shift＋點），有上限、看得到。
- 先粗後細的放大鏡（Windows 眼控「精確滑鼠」那種）。
- 頭部指標（Gameface 的做法）當無障礙的另一種指標——要另外下載 MediaPipe 的臉部模型（固定版本＋SHA-256，跟手部模型同一套規矩）。
- macOS（`MacMouse` 還是 stub）。

---

## 7. 測試

### 7.1 合成軌跡（擴充 `library/synth.py`／`realistic.py`，照 `swipelab` 的做法）

- **伸手指目標**：minimum-jerk 速度曲線、Fitts 的難度 2～6、隨機的人（手掌大小、左右手、手的角度）。
- **MediaPipe 的雜訊模型**：每一點高斯雜訊（起始 σ＝畫面的 0.3%，速度越快越大）、偶爾一格的離群點、連續幾格掉格、偶爾左右手對調。
- **點擊的擾動（Heisenberg）**：捏的時候指尖往拇指走 0.2～0.4 手掌、食指根動 0.02～0.05 手掌；微點的彎曲曲線；拇指點；放開時的回彈。
- **日常動作**（接手中）：打字的手在畫面下緣、抓頭、拿杯子、比手畫腳、手放下又舉起。

### 7.2 寫進測試的門檻（`tests/test_cursor_realism.py`，跟 `test_swipe_realism.py` 一樣守下限）

| # | 量什麼 | 門檻（起始） |
|---|---|---|
| 1 | 點的位置偏移：送出點擊的位置 vs. 點擊開始前 100 ms 的游標 | 95% ≤ 3 像素（1920 寬） |
| 2 | 對位 0.4 秒內、帶著捏回來、鍵盤帶以下 | 0 次按下 |
| 3 | 日常動作 10 分鐘（合成時間） | 按下 ≤ 1 次 |
| 4 | 相對接續：回來後第一個移動 | ≤ 手的位移×增益＋1 像素（不跳） |
| 5 | 靜止抖動（精準增益、濾波後） | ≤ 0.5 像素 RMS |
| 6 | 濾波的落後（用互相關量） | 45 公分／秒 ≤ 25 ms、20 公分／秒 ≤ 45 ms |
| 7 | 暫停、讓位、關之後 | `DryRunMouse.down` 一定是空的 |
| 8 | 兩下捏、間隔 250 ms | 兩個 `click`、同一點；間隔 600 ms＝兩個單擊 |
| 9 | 捲動的慣性 | 單調衰減、暫停時那一格就停 |
| 10 | 增益曲線 | 單調；四組預設照慢＜中＜快＜小動作排好 |
| 11 | 爆量：門檻上抖動的捏 | 3 秒內 > 6 次按下就自動暫停 |
| 12 | 按下的死區 | 移 < 0.25 手掌放開＝點；> 0.25＝拖，開始拖那一格游標位移 ≤ 2 像素 |

另外照現在的慣例：每一條新規則先寫一個「該觸發」與一個「不該觸發」的序列；`test_air_mouse.py`、`test_navigator.py` 的既有測試照跑。

### 7.3 `cursorlab`（`python -m gesture_toy.lab.cursorlab`）

跑 N 個合成的人、每人 30 個目標＋1 分鐘日常動作，印出每一種點擊方法（捏、微點、拇指點、停住）× 每一組速度的：
成功率、平均時間、點的偏移、誤點、到邊了的次數。拿它選預設與調參數；測試只釘下限。

### 7.4 延遲與真鏡頭（Windows，手動）

1. **管線內部**：每一格記四個時間戳（讀到畫面、MediaPipe 回來、控制器算完、`SendInput` 回來），存在記憶體的環形緩衝（不寫檔、不含影像）；
   `python -m gesture_toy --bench-air` 印 p50／p95 與真的 fps、CPU。
2. **動到亮**（motion-to-photon）：手機 240 fps 慢動作，同時拍手與螢幕：手開始動的那一格到游標開始動的那一格（每格 4.2 ms），做 20 次。
   點擊一樣：兩指碰到的那一格到光圈閃的那一格。
3. **任務**（照 `trial-week.md` 的格式記）：三種大小的目標各點 10 個、拖 5 個檔案、捲 3 頁、什麼都不做地指 1 分鐘（數誤點）、
   打字 1 分鐘（數游標有沒有動）；每一種點擊方法各一輪。
4. **網頁**：設定頁、校正、教學用 Playwright（dry-run、`--fake-camera`），主控台零錯誤（現有的 `tests/e2e`）。

---

## 8. 還沒驗證的、風險

- **全部只在合成的手上量過**：增益、濾波、死區、凍結的時間都是起始值；真的手、便宜鏡頭、背光、125%／150% 縮放要在 Windows 上試。
- **握拳離合器**：正面看握拳與捏在 MediaPipe 下分不分得開，要量；分不開就只留「手放下」與「讓位」。
- **光圈視窗**：分層視窗在 per-monitor DPI、全螢幕遊戲、WebView2 外殼底下的行為，只能在 Windows 上看。
- **CPU**：低階筆電上 MediaPipe 可能吃不下 30 fps，延遲預算會破；`--bench-air` 先量。
- **微點／拇指點**：研究說差別小、我們的偵測風險高；可能量完還是捏最好——那也是一個答案。
- 這份裡的外部資料有幾個站讀不到原文（見開頭），引用的是搜尋摘要；正式引用前要再對一次原文。

---

## 9. 來源

**讀了原始碼的 repo**（2026-12-23 唯讀 clone，括號是當時的最新 commit）：
[google/project-gameface](https://github.com/google/project-gameface)（daceab7，Apache-2.0）、
[cmauri/eviacam](https://github.com/cmauri/eviacam)（a4032ed，GPL-3.0；只讀文件與結構）、
[Viral-Doshi/Gesture-Controlled-Virtual-Mouse](https://github.com/Viral-Doshi/Gesture-Controlled-Virtual-Mouse)（da75197，GPL-3.0）、
[ultraleap/TouchFree](https://github.com/ultraleap/TouchFree)（7452704，Apache-2.0）、
[takeyamayuki/NonMouse](https://github.com/takeyamayuki/NonMouse)（61b8837，Apache-2.0）、
[Kazuhito00/simple-virtual-mouse-using-mediapipe](https://github.com/Kazuhito00/simple-virtual-mouse-using-mediapipe)（2023318，Apache-2.0）、
[1j01/tracky-mouse](https://github.com/1j01/tracky-mouse)（6e65d9b，MIT）。

**產品與說明**：
[Camera Mouse（BC）](https://bc.edu/bc-web/bcnews/science-tech-and-health/technology/camera-mouse-boston-college.html)、
[eViacam 官網](https://eviacam.sourceforge.net)、[eViacam 設定說明](https://svnlliurexnet.gva.es/focal/eviacam/trunk/fuentes/doc/help/en/options.htm)、
[Gameface（Google 部落格）](https://blog.google/technology/ai/google-project-gameface/)、
[Gameface Android](https://developers.googleblog.com/en/project-gameface-launches-on-android/)、
[macOS 頭部指標](https://support.apple.com/guide/mac-help/mchlb2d4782b)、
[Windows 眼控](https://support.microsoft.com/windows/eye-control-basics-in-windows-97d68837-b993-8462-1f9d-3c957117b1cf)、
[handsfree.js palmPointers](https://handsfreejs.netlify.app/ref/plugin/palmpointers)、
[HandControl](https://apps.microsoft.com/detail/9p7md73v1nx1)、[Touch On Air](https://apps.microsoft.com/detail/9nfjhcg67p1z)、
[Neural Lab AirTouch（Engadget）](https://www.engadget.com/computing/accessories/neural-labs-airtouch-brings-gesture-control-to-windows-and-android-devices-with-just-a-webcam-180031750.html)、
[UCL MotionInput](https://www.ucl.ac.uk/news/2022/jun/students-develop-software-revolutionise-computer-use-millions)、
[MotionInput FAQ](https://students.cs.ucl.ac.uk/software/MotionInput/v2/MotionInput3-FAQ-HelpGuide.txt)、
[MotionInput 授權](https://xip.cs.ucl.ac.uk/product/UCL-MotionInput-3-noncommercial-use)、
[windowsnoticias 整理](https://en.windowsnoticias.com/Control-your-PC-with-gestures-and-head-tracking-in-Windows-with-webcam/)、
[Leap Touchless（Hanselman）](https://www.hanselman.com/blog/leap-motion-amazing-revolutionary-useless)、
[Leap Touchless（Computerworld）](https://www.computerworld.com/article/2707661/leap-motion-controller-review--a-touchscreen-interface-without-the-touching.html)、
[Leap Touchless 商店頁](https://www.leapmotiontechnology.com/apps-sub/apps/touchless-for-windows)、
[HN：手舉 5 分鐘](https://news.ycombinator.com/item?id=24098874)。

**XR 與裝置**：
[Vision Pro 手勢](https://support.apple.com/en-asia/117741)、[Vision Pro 手放哪裡](https://support.apple.com/en-gb/118511)、
[Vision Pro 指標控制](https://support.apple.com/guide/apple-vision-pro/tan3869c8a85/)、
[WWDC24 10094](https://developer.apple.com/videos/play/wwdc2024/10094/)、
[Quest 手部追蹤（pointer pose、捏）](https://developers.meta.com/horizon/documentation/native/android/mobile-hand-tracking/)、
[Quest 微手勢設計](https://developers.meta.com/horizon/design/design-microgestures/)、
[Quest OpenXR 微手勢](https://developers.meta.com/horizon/documentation/native/android/mobile-openxr-hand-tracking-microgestures/)、
[facebookresearch/stmg](https://github.com/facebookresearch/stmg)、
[TouchFree 互動](https://docs.ultraleap.com/TouchFree/touchless-interfaces/interactions.html)、
[Mudra Link（UploadVR）](https://uploadvr.com/mudra-link-is-a-200-meta-neural-wristband-alternative-for-any-device)、
[Mudra Link 上手（Cybernews）](https://cybernews.com/gadgets/mudra-link-hands-on-ces-2025/)、
[GI 2026 微手勢論文](https://cs.uwaterloo.ca/~dvogel/gi2026/papers/1053a.pdf)。

**研究**：見 1.4 的表下面那一串連結。

**Windows 與 MediaPipe**：
[MediaPipe Hand Landmarker（延遲數字）](https://developers.google.com/edge/mediapipe/solutions/vision/hand_landmarker/index)、
[UI Automation 安全性（uiAccess 的條件）](https://learn.microsoft.com/windows/win32/winauto/uiauto-securityoverview)、
[只讓裝在安全位置的 UIAccess 程式提升](https://technet.microsoft.com/en-us/library/jj852244.aspx)、
[MOUSEINPUT（XBUTTON、HWHEEL）](https://learn.microsoft.com/en-us/windows/win32/api/winuser/ns-winuser-mouseinput)、
[WM_MOUSEHWHEEL](https://learn.microsoft.com/en-ie/Windows/Win32/inputdev/wm-mousehwheel)、
[GetDoubleClickTime](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-getdoubleclicktime)。
