# 路線圖：擁有者第二輪的八個要求做到哪裡

> 2026-12，擁有者在 Windows 上跑過第一版之後提的八件事。「做了」＝程式、測試、文件都有；「沒驗證」＝這個開發環境
> （Linux、沒有鏡頭、沒有 Windows 桌面）沒辦法實測，要在 Windows 上看。另外兩件事交給別的工作同時做（見最後）。

| # | 要求 | 狀態 | 在哪裡 |
|---|---|---|---|
| 1 | 預設用比較舊、穩的 Python（3.11／3.12） | **做了**：start.bat 先找 `py -3.12`，再 3.11、3.13～3.15，`py -3`／`python` 只收 3.11～3.15；都沒有就**問**要不要用 winget 裝 3.12（只裝給你、按 Y 才裝），裝完直接繼續。只有更新的 Python 時滑鼠鍵盤照跑、鏡頭關著並說原因。範圍的依據：2026-12 查 PyPI，鏡頭套件（numpy、matplotlib、pydantic-core）的 Windows wheel 只到 3.15 | `start.bat`、`doctor.PY_MIN／CAMERA_PY_MAX` |
| 2 | 按鏡頭時直接問要不要幫忙裝，裝完不用重開 | **做了**：對話框（約 130 MB＋8 MB）→ 進度（套件、模型、開鏡頭）→ 同一個行程直接開鏡頭；失敗列出 pip 的最後幾行與手動指令。toast 不再截斷字。在 Linux 用全新的 3.12 venv 真的跑過一次（pip 裝完、模型下載驗 SHA、同一個行程 `import cv2, mediapipe`） | `camera_install.py`、`app.js` |
| 3 | 打包成 exe | **交給另一個工作**（PyInstaller、GitHub Actions）。這邊做了它需要的：exe 裡不提供一鍵安裝、doctor 認得 exe、模型可以從包裡讀（`model.bundled_model`）、使用者資料在 `%APPDATA%` 與 `%LOCALAPPDATA%` | `paths.py`、`gestures/model.py` |
| 4 | 永遠浮在旁邊、縮在邊上或背景；滑鼠或鏡頭叫出來 | **做了，沒在 Windows 上驗證**：原生無邊框視窗（pywebview＋WebView2）永遠在最上層、不在工作列；收起縮成右邊一條光／藏到系統匣／縮到工作列；滑鼠碰主螢幕右邊停 0.25 秒展開、離開 0.8 秒收回（可調）；快捷鍵、上滑手勢、系統匣都能叫；系統匣有顯示／設定／鏡頭／結束。沒有 WebView2 會退回瀏覽器視窗 | `shell/`、`platform/win32.py` |
| 5 | 設定：裝好之後一切都是我的資料；開 CLI、網址、檔案，預設或自訂圖示，不同帳號、有痕無痕，隨時改網址 | **做了**：設定檔在 `%APPDATA%\GestureToy`（第一次從範例複製、搬舊的）；設定畫面可以管球與項目（新增、改、刪、排序、搬、子選單），各類型都有表單；圖示庫、emoji、上傳圖片；匯入匯出（先看差異）、自動備份與還原；選單裡的筆／右鍵直接改 | `settings.py`、`icons.py`、`web/settings.js` |
| 6 | 音樂：基本控制以外可以移除，也可以放自己的音樂或連結 | **做了**：「媒體」類型＝媒體鍵（可以刪）＋我的音樂（網址：瀏覽器、帳號、無痕都能選；檔案或播放清單） | `web/settings.js` |
| 7 | 手勢盒：項目照手部動作反應 | **做了，沒用真鏡頭驗證**：食指尖是指標（平滑、捏的時候定住），停在哪格亮哪格，捏一下執行；放哪一顆球可以選 | `gestures/hands.py`、`web/practice.js` |
| 8 | 練習區：顯示偵測到的手勢；雙手模式 | **做了，沒用真鏡頭驗證**：練習場畫兩隻手、每隻手的狀態、一步一步練（每個 3 次）、沒滑成的原因；兩隻手各自偵測、綁定分左右手、雙手張開停住＝手勢鎖；「任選一個手勢」練內建的（手指組合用選擇器挑）＋自己錄的，「手勢庫看到的」顯示姿勢、看到的手指組合、五根手指、停住的進度 | `gestures/hands.py`、`web/practice.js` |
| 9 | 很多預設手勢可以綁，也可以自己做一個 | **做了，沒用真鏡頭驗證**：手勢庫（70 個內建：靜態 13、動態 12、雙手 5、手指組合滑動 40）接上鏡頭（兩隻手、3D 點），**只有它會觸發**（一個動作不會觸發兩次）；正式名稱＝目錄的 id，舊名字 `swipe_up`、`both_palms` 照樣能用；只偵測有綁的；設定畫面「手勢」綁任何一個（分左右手、誤觸風險、門檻 `[gestures.params]`）；一步一步錄自己的手勢（姿勢或動作、5 次、太像內建的會說跟誰像），存在 `%APPDATA%\GestureToy\gestures\`（只有數字）；`--selftest` 用合成的手跑一次 | `gestures/library/`、`gestures/link.py`、`gestures/registry.py`、`web/settings.js`、docs/gestures.md |

## 沒做的、之後可以做的

- **在 Windows 上實測**：原生視窗的位置與縮放（125%、150%、多螢幕）、滑鼠碰邊、系統匣、WebView2 的選檔視窗與「匯出」下載、
  兩隻手的左右判斷與捏的門檻。照 [trial-week.md](trial-week.md) 試、把結果貼回來。
- 多螢幕：現在只看主螢幕的右邊；之後可以加「哪一台螢幕」的設定。
- OS 中立的內建動作（例如 `desktop.next`、`media.play_pause` 由每個平台對應自己的按鍵）：現在設定畫面的媒體鍵與桌面切換還是
  Windows 的按鍵組合。
- 手勢盒的指標可以改用手勢庫的 `motion.pinch_drag`（1€ 濾波過的位置、捏住拖曳）；現在還是舊的指標＋捏（`hands.py`），能用就先不動。
- 練習場「沒滑成的原因」還是照 `[gestures]` 的數字算；用 `[gestures.params]` 逐個調了滑動門檻時，提示可能跟真的門檻差一點。
- 自訂手勢的匯出／匯入（現在跟著 `%APPDATA%\GestureToy\gestures\` 資料夾走；設定的匯出不含它們）。
- **macOS 的空中滑鼠**：`platform/mouse.py` 的 `MacMouse` 還是 stub（TODO：Quartz `CGEventPost`，要「輔助使用」權限）；
  用手操作工具列是網頁的事，平台無關。
- 空中滑鼠只用主螢幕；之後可以讓它跨多螢幕（虛擬桌面的換算已經在 `mouse.absolute`）。

## 交給別的工作同時做的

- **exe 與 GitHub Actions**（第 3 項）：PyInstaller one-folder、Windows 上跑測試與 `start.bat check`（用 `GESTURE_TOY_NONINTERACTIVE=1`）、
  打包、冒煙測試、上傳 artifact。v0.3.0 起改成 KaraStrum／MuSheefacT 那樣的 Inno Setup 安裝程式（`GestureToy-Setup-<版本>.exe`，
  per-user、開始功能表、解除安裝、升級前 `--stop`），CI 真的裝／升級／解除安裝一輪才發 Release（docs/build.md）。
  repo 公開之後：CI 在 push 到 `main`、每一個 PR、手動按時跑整套；**只有 push 到 `main` 會發 prerelease**。
- **手勢庫**（做完、接上了，見第 9 項）：更多靜態手勢（握拳、比讚、V…）、動態手勢（畫圈、推拉…）、自己錄的手勢。
  名字由 `gestures/registry.py` 從目錄登記（`pose.*`、`motion.*`、`two.*`、`custom.*`），綁定走同一個 `Config.resolve_binding`。
