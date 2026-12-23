# 參與貢獻

謝謝你想讓 GestureToy 更好玩。這是一個小實驗（「一週後它還開著嗎？」），所以我們最在意的是**保持小、保持安全**：
新功能先問「沒有它會痛嗎？」，加架構之前先開 issue 聊。

- 找 bug、提點子：開 [issue](https://github.com/ChouYangEn/pc-gesture-toy/issues/new/choose)（兩種表單：回報問題、功能建議或新手勢）。
- **安全問題不要開公開 issue**：照 [SECURITY.md](SECURITY.md) 私下回報。
- 大家一起遵守 [行為準則](CODE_OF_CONDUCT.md)。

English summary: [at the end of this file](#english).

## 開發環境

需要 Python 3.11 以上（Windows 上建議 3.12，CI 與打包都用它）。鏡頭套件（MediaPipe、OpenCV）是選配，大部分的開發不需要。

```powershell
# Windows（PowerShell）
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python -m pytest                 # 全部測試，幾秒內跑完；不需要鏡頭、不送真的按鍵
.\.venv\Scripts\python -m gesture_toy --dry-run   # 起來，但什麼都不真的做、只記錄（試設定用）
.\.venv\Scripts\python -m gesture_toy --fake-camera   # 合成的手，整條手勢管線跑給你看（隱含 --dry-run）
```

```bash
# macOS／Linux：可以開發與跑測試；動作一律是 dry-run（真的送鍵、搬視窗只有 Windows 版）
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest
.venv/bin/python -m gesture_toy --fake-camera
```

- 要碰鏡頭：再裝 `requirements-camera.txt`（約 130 MB）。
- 測試一律用自己的 `GESTURE_TOY_HOME`（`tests/conftest.py`），**不會**動到你自己的設定；平台一律是 `DryRunPlatform`。
- **改到網頁**：跑端到端 `GESTURE_TOY_E2E=1 python -m pytest tests/test_e2e.py`（或 `node tests/e2e/e2e.cjs`；要 Node＋Playwright＋Chromium，
  一兩分鐘）。它真的起一份 dry-run 的 GestureToy、用 Chromium 點遍球、設定的每一條路、手勢、練習場、手勢盒、用手操作工具列，
  **主控台要零錯誤**。沒有 Chromium 時自動 skip；預設的 `pytest` 不跑它（要幾秒內跑完），CI 也不跑（CI 的重點是真的 Windows）。
- 重拍 `docs/screenshots/`：`node tools/screenshots.cjs`（要 Node＋Playwright，見檔頭）。截圖只拍 dry-run＋虛構的範例設定。
- 自己建 exe／安裝程式：見 [docs/build.md](docs/build.md)。

先讀這三份：[README.md](README.md)（是什麼、怎麼用）、[docs/security.md](docs/security.md)（最不能壞的地方）、
[CLAUDE.md](CLAUDE.md)（完整的規矩與「一個概念只在一個地方」的索引；寫給人也寫給 AI 助手）。

## 規矩（測試會守著，PR 一定要過）

| 規矩 | 為什麼 | 誰守著 |
|---|---|---|
| **範例一律虛構**：`C:/work/sandbox-app`、`C:/Users/me/…`、`/Users/me`、`example.com`、公開網站。不放任何人的名字、信箱、真的路徑、帳號、token；截圖只用 dry-run 與範例設定 | 這個 repo 是公開的，歷史也是 | `tests/test_rules.py`（`test_no_personal_data_in_repo`、`test_images_carry_no_metadata`） |
| 文字 I/O **一律明寫 UTF-8**：`read_text`／`write_text`／`open`／文字模式 `subprocess` 都帶 `encoding=`；讀設定檔用 `utf-8-sig` | 很多 Windows 的系統編碼不是 UTF-8（例如 cp950），靠預設一定出事 | `test_rules.py` |
| 檔案交給原生程式庫**給 bytes、不給路徑**：手部模型一律經過 `camera.base_options`（Python 讀、`model_asset_buffer`）；腳本讀捷徑的目標用 Unicode 的 API（`IShellLinkW`、`Shell.Application`），不用 `WScript.Shell` | MediaPipe 在 Windows 上用 ANSI 開檔：路徑有中文（中文的使用者名稱，安裝位置與本機資料都在它底下）就開不了；`WScript.Shell` 把中文讀成 `??` | `test_rules.py`、`test_packaging.py`；CI 的冒煙測試裝在中文資料夾 |
| 指令一律 **argv list、`shell=False`**；不准 `os.system`／`os.popen`、不准把指令 join 成字串 | 設定檔裡的字永遠不經過 shell | `test_rules.py` |
| **`.bat`、`.ps1` 只能 ASCII**；`.bat` 一定 CRLF、只用 `goto`（不要多行 `( )` 區塊） | cmd.exe 與 Windows PowerShell 5.1 用系統編碼讀檔 | `test_doctor.py`、`test_rules.py`、`.gitattributes` |
| HTTP API **只能用設定檔裡的 id 執行動作**；永遠不加「執行請求內容（指令、網址、路徑）」的端點。加端點要更新 `tests/test_server.py` 的白名單並在 `docs/security.md` 寫一行 | 你正在瀏覽的網頁不能叫你的電腦做事 | `test_server.py` |
| **擴充組只開程式、送按鍵**（`config/packs/`、docs/packs.md）：不准有操作別人網頁內容的程式（注入腳本、遠端除錯、碰網頁播放器的元素；唯一的例外是媒體控制用無障礙 API 按 YouTube 自己的「略過」）；「加入這組」只加沒有的 id、不蓋使用者改過的；內建的擴充組不寫私人產品 | 整合別的程式＝開它＋送使用者設定的快速鍵；那個程式做什麼是它的事。repo 是公開的 | `test_packs.py` |
| **v0.4.0 的每一包從自己的檔接進來**（`gesture_toy/hooks.py`、`web/app.js` 的 `window.GTParts`）：不直接改共用的 `runtime.py`、`server.py`、`app.js`、`settings.js`、`index.html`；新路由只在自己的 `/api/<前綴>/`、寫在 `ROUTES` 與 security.md；事件名只用 `events.EVENTS` | 十幾包同時開工、不改同一個檔（docs/plans/v040-contract.md） | `test_contract.py` |
| 鏡頭影像只在記憶體裡：套件裡不准出現 `imwrite`／`imencode`／`VideoWriter`／`imshow` | 影像不落地、不上網、不送給網頁（網頁只拿 21 個點） | `test_rules.py` |
| 鏡頭是選配：`import cv2`／`mediapipe` 只能在真的開鏡頭的那條路上 | 沒裝鏡頭套件其他功能照常 | `test_library_catalog.py`、`test_runtime.py` |
| 平台相關的東西只在 `gesture_toy/platform/`；使用者資料放哪只在 `gesture_toy/paths.py` | 之後才加得了 macOS；exe 不准寫東西在自己旁邊 | `test_settings.py::test_config_dir_per_system`、`test_packaging.py::test_frozen_app_keeps_user_data_out_of_its_folder`（平台層的界線靠 review） |
| 網頁裡設定檔來的字一律 `textContent`；沒有 SPA 框架、沒有 build step、不從網路載字型或腳本 | 沒有 XSS 入口；CSP `script-src 'self'` | `test_web.py` |
| 手勢的門檻、平滑**一律用秒，不用格數**（平滑用 `strokes.ema_weight`）；鏡頭的時間戳是拍到的時間 | 便宜的鏡頭在暗的地方掉到 15 fps、推論慢的時候會跳格：照格數算的規則會跟著變慢、變難 | `test_perf_budget.py` |

## 怎麼加一種動作（`type`）

動作的種類是 `hotkey`、`command`、`url`、`open`、`menu`（`gesture_toy/config.py` 的 `USER_TYPES`）。加一種：

1. **驗證**（`config.py`）：`USER_TYPES`、`TYPE_FIELDS` 加上它與它的欄位，在 `parse` 裡檢查每個欄位的型別、長度上限、
   不安全的值（讀檔與設定畫面的寫入共用這一個驗證器，錯誤要帶位置、能猜就猜「是不是打錯字」）。
2. **執行**（`actions.py` 的 `Dispatcher._run`）：只認 id；真的碰作業系統的部分加到 `platform/base.py` 的介面，
   在 `platform/win32.py` 與 `platform/dryrun.py` 各實作一份。
3. **設定畫面**（`gesture_toy/web/settings.js`）：一個表單；設定檔來的字一律 `textContent`。
4. **測試**：`test_config.py`（合法＋不合法各一）、`test_actions.py`（用 `DryRunPlatform` 看它做了什麼）、
   `test_settings.py`（存檔後讀回來一樣）。
5. **文件**：`config/actions.example.toml` 的註解、README「手改設定檔」；會執行東西的話 `docs/security.md` 寫一行。

## 怎麼加一個手勢

先想想：**不用寫程式的話**，設定畫面「手勢」→「錄一個自己的手勢」就能錄（比幾次就學會，存在你自己的資料夾）。
要加進內建手勢庫（`gesture_toy/gestures/library/`，純 Python，不 import MediaPipe）：

1. **目錄**（`library/catalog.py` 的 `SPECS`）：id（`pose.*`、`motion.*`、`two.*`）、中文名稱、怎麼做、分類、要幾隻手、
   預設參數與範圍、要不要先武裝、誤觸風險。目錄是單一真理：綁定選單、練習場、驗證器都讀它
   （`gestures/registry.py` 自動認得新的名字）。
2. **偵測**：靜態姿勢在 `library/poses.py`、動態在 `library/motions.py`、雙手在 `library/twohands.py`。
   只有綁了動作的手勢會被評估；一個動作只會觸發一次（`tests/test_gesture_link.py`）。
3. **測試先寫**：用 `library/synth.py` 的 3D 合成手寫一個「該觸發」和一個「**不該**觸發」的序列
   （抓頭、慢慢飄、抖動、掉格這類日常動作不能誤觸），放在 `tests/test_library_*.py`。
4. **文件**：`docs/gestures.md` 的目錄表；改了預設門檻要跑 `test_detector.py` 與 `test_library_*.py`。

想提一個新手勢但不寫程式：開「新手勢」issue，描述怎麼比、想綁什麼、日常生活裡會不會不小心比出來。

## 提 PR

- 從最新的預設分支開一條分支，一個 PR 做一件事。
- **`python -m pytest` 一定要全過**（PR 範本會問）。CI（`.github/workflows/windows.yml`）在**每一個 PR** 上自動跑：
  在真的 Windows 上跑測試、`start.bat check`、建 exe 與 `--selftest`、建安裝程式並實際裝／升級／解除安裝一次
  （PR 的 run 不發 Release；建好的安裝程式在 run 的 artifact 裡，可以下載來試）。結果看 PR 下面的 check。
  推到 `main` 才會發 prerelease；維護者也可以在 Actions 頁面按 **Run workflow** 手動跑。
  請在 PR 裡寫你自己在哪個系統上跑過（CI 只有 Windows）。
- 改到畫面：附截圖（dry-run＋範例設定，不要有你自己的資料）；改到手勢：寫你怎麼在真的鏡頭上試的（或還沒試）。
- **commit 訊息用英文**，標題寫「為什麼」不是「改了什麼」（例：`Keep cooldowns per hand so one hand's gesture never
  blocks the other hand`），內文補細節。有 AI 參與就照實加 `Co-Authored-By:` 署名。
- 文件、註解、UI 文字用**繁體中文**（英文補在自然的地方）；識別字用英文。
- 你的貢獻以 [Apache-2.0](LICENSE) 授權（Apache-2.0 第 5 條：送進來的貢獻照同一個授權，不需要另外簽 CLA）。

## English

GestureToy is a small Windows launcher (a column of glowing orbs on the right edge of the screen) with optional webcam
hand gestures. Docs, comments and UI text are in Traditional Chinese, identifiers and commit messages in English;
issues and PRs in English are welcome.

- **Setup**: Python 3.11+ (3.12 recommended on Windows). `python -m venv .venv`, then
  `pip install -r requirements-dev.txt`, then `python -m pytest` (seconds, no camera, no real key presses).
  `python -m gesture_toy --fake-camera` runs the whole gesture pipeline on a synthetic hand. On macOS/Linux every action
  is a dry run. The camera extras are in `requirements-camera.txt`. Touching the web page? Also run the end-to-end check
  `GESTURE_TOY_E2E=1 python -m pytest tests/test_e2e.py` (Node + Playwright + Chromium; it clicks through the real page
  in dry run and fails on any console error).
- **Rules the tests enforce**: fictional examples only (`C:/Users/me`, `example.com`; no real names, emails, paths,
  tokens; screenshots from dry runs); explicit UTF-8 for every text read/write; files go to native libraries as bytes, never as paths (MediaPipe cannot open non-ASCII paths on Windows); argv lists with `shell=False`, never
  `os.system`; ASCII-only `.bat`/`.ps1`, CRLF `.bat`; the HTTP API runs actions **by config id only**; camera frames never
  leave memory; `cv2`/`mediapipe` imported only on the camera path; OS code only in `gesture_toy/platform/`;
  packs (`config/packs/`, `docs/packs.md`) only launch a program and send the user's hotkeys, never script web pages,
  and built-in packs never name private products;
  `textContent` for anything from the config, no SPA framework, no build step.
- **New action type**: validator in `config.py` (shared by reading and the settings UI), dispatch in `actions.py`, OS work
  behind `platform/base.py` (+ `win32.py`, `dryrun.py`), a form in `web/settings.js`, tests in `test_config.py`,
  `test_actions.py`, `test_settings.py`.
- **New gesture**: a `GestureSpec` in `gestures/library/catalog.py`, a detector in `poses.py`/`motions.py`/`twohands.py`,
  and a "should fire" plus a "should not fire" synthetic sequence (`library/synth.py`) in `tests/test_library_*.py`.
  Or record your own in the settings screen, no code needed.
- **PRs**: one change per PR, `pytest` must stay green, English commit titles that say *why*, AI assistance credited.
  Every PR runs the Windows CI (tests, `start.bat check`, the exe and its `--selftest`, the installer with a real
  install/upgrade/uninstall); PR runs never publish a release, only pushes to `main` do.
  Contributions are licensed under Apache-2.0. Security issues: see [SECURITY.md](SECURITY.md), not public issues.
