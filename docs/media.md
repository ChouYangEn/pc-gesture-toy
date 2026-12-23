# 媒體控制（v0.4.0）

控制正在播的 YouTube（Chrome／Edge）、Spotify、媒體播放器、VLC……：播放／暫停、上下一首、倒退／快轉、改速度、
看現在播什麼、換「控制哪一個」。視窗在背景也行，不必切過去。

![在播：媒體球右下角一個會跳的小等化器、外面一圈很淡的光](screenshots/media-playing.jpg)
![打開媒體球：最上面是「正在播放」卡片](screenshots/media-card.jpg)
![暫停：等化器變成暫停記號](screenshots/media-paused.jpg)

（截圖是 dry-run 的**示範**播放器，`node tools/screenshots.cjs <python> media-playing.jpg media-card.jpg media-paused.jpg` 重拍。）

**不做跳過或擋廣告。** YouTube 的服務條款不准干擾廣告的播放，所以這裡沒有任何點「略過廣告」、偵測或擋廣告的東西
（`tests/test_media_web.py::test_nothing_skips_or_blocks_ads` 守著）。要改這一條是擁有者的決定，不是哪一次改程式順手加的。

## 它怎麼做到的

Windows 10 以後有一個「系統媒體傳輸控制」（System Media Transport Controls，SMTC）：工作列音量旁邊那張「正在播放」小卡片、
鍵盤的媒體鍵都靠它。每個支援的播放器（Chrome、Edge、Spotify、媒體播放器…）註冊一個 session，說它現在播什麼、能做什麼。
WinRT 的 `Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager` 讓別的程式讀這些 session、對它們下指令。

| 能讀的 | 能做的（播放器說它可以才行） |
|---|---|
| `GetSessions()`（每個的 `SourceAppUserModelId`）、`GetCurrentSession()`（Windows 認為「現在的」那一個，媒體鍵會送給它） | `TryTogglePlayPauseAsync`／`TryPlayAsync`／`TryPauseAsync` |
| `TryGetMediaPropertiesAsync()`：標題、歌手、專輯、縮圖（`IRandomAccessStreamReference`） | `TrySkipNextAsync`／`TrySkipPreviousAsync` |
| `GetPlaybackInfo()`：狀態（播放／暫停／停止…）、速度、`Controls.Is…Enabled`（能不能播放、下一首、跳位置、改速度…） | `TryChangePlaybackPositionAsync`（100 奈秒為單位）、`TryChangePlaybackRateAsync` |
| `GetTimelineProperties()`：起點、終點、位置、上次更新的時間 | `TryFastForwardAsync`／`TryRewindAsync`（各家意思不一樣，**不用**） |
| 事件：`SessionsChanged`、`CurrentSessionChanged`、每個 session 的 `PlaybackInfoChanged`、`MediaPropertiesChanged`、`TimelinePropertiesChanged` | |

一個指令照順序試，第一個成功的就停（`media/controller.py`）：

1. **Windows 的媒體控制**：播放器說它能做的（`Is…Enabled`），直接下指令。
2. **退回快捷鍵**（`[media] fallback_keys`，**預設關**，可以只開某幾個動作）：短暫把那個程式的視窗叫到前景、按它自己的快捷鍵、
   再叫回原本的視窗。結果訊息寫明「用快捷鍵」，卡片上只能這樣做的按鈕右上角有一個黃點。
3. **系統的媒體鍵**（播放／暫停、上下一首）：只在「自動」時用——媒體鍵只會到 Windows 的「現在的」那一個。

**控制哪一個**：`auto`＝正在播的那一個（好幾個在播：Windows 的「現在的」優先，再來是最近在播的；都停了：最近在播過的）。
固定的話 `[media] target` 寫 app id（`"Spotify.exe"`）或 `media/apps.py` 的名字（`spotify`、`chrome`、`vlc`…）。
卡片上的「控制」、內建動作 `media.target_next`（自動 → Chrome → Spotify → …）只在這次啟動有效。

## 用哪個 Python 套件

| 套件 | 版本／日期 | Python 3.12 的 Windows wheel | 授權 | 結論 |
|---|---|---|---|---|
| `winsdk` | 1.0.0b10（2023-08，beta） | 有（cp38～cp312） | MIT | **不用**：README 寫明「deprecated in favor of per-namespace `winrt-Namespace` packages」，沒有 3.13 以後的 wheel |
| `winrt-Windows.Media.Control` ＋ `winrt-runtime`（PyWinRT 4.x） | `4!10.0.28000.3231`（2026-12-12）、runtime 4.2.1（2026-11-23） | 有（runtime：cp311～cp315、x86／x64／ARM64；projection 是純資料的 wheel） | MIT | **用這個** |

- 只要裝 `winrt-Windows.Media.Control`：它會帶 `winrt-runtime`、`winrt-Windows.Foundation`、`…Foundation.Collections`、
  `…Storage.Streams`（縮圖要用）。`requirements.txt` 寫 `winrt-Windows.Media.Control>=4!10.0.28000.2705,<5!0; sys_platform == "win32"`：
  Linux、macOS 不裝；`4!` 是 PyWinRT 的世代（3.x 的套件不能跟 4.x 的 runtime 混用）。
- 沒用到 `winrt-Windows.Media`：`PlaybackType`、`AutoRepeatMode` 這兩個屬性的型別在那裡，程式不讀它們（讀了會 `ModuleNotFoundError`）。
- 4.x 的 projection 是一個資料檔 `_table.pywinrt`（runtime 讀它建出型別）；4.x 也改了一些 3.x 的名字——這裡用到的
  （`request_async`、`get_sessions`、`source_app_user_model_id`、`try_toggle_play_pause_async`…）兩邊一樣，照 4.x 的 `.pyi` 寫。

### 打包（PyInstaller）

`winrt-runtime` 4.x 自己帶 PyInstaller hook（`pyinstaller40` entry point → `winrt/__pyinstaller/hook-winrt.py`）：
收每個裝了的 projection 的 `_table.pywinrt` 並當成 hidden import，**不用另外設定**。`packaging/gesture_toy.spec` 還是明寫一次
我們用到的四個（`winrt.windows.media.control`、`…foundation`、`…foundation.collections`、`…storage.streams` 加上
`winrt.runtime`、`winrt.system`，表格用 `collect_data_files(…, includes=["_table.pywinrt"])`），hook 換版本沒跟上也不會少。
表格一定要是真的檔（runtime 用 mmap 開），所以不能壓進 zip——one-folder 的 exe 本來就是。`packaging/prune.py` 沒有規則會碰到它們。
**證明**：exe 的 `--selftest` 會 `import winrt.windows.media.control`（`selftest.check_media`），表格沒帶到就 `[XX]`。
授權：四個 dist 都是 MIT、`dist-info/licenses/LICENSE`，`packaging/notices.py` 照 metadata 收進 THIRD-PARTY-LICENSES.txt。

### 執行緒

WinRT 的非同步呼叫全部在自己的一條執行緒＋asyncio loop 上（`media/runner.py`），呼叫的人最多等 2.5 秒（標題 1.5 秒），
逾時就取消、回一句「沒有回應」，下一次照常。原生視窗的主執行緒是 STA（WinRT 的阻塞式 `get()` 在那裡會丟錯）、鏡頭執行緒每格都不能等、
動作在 runtime 的 executor 或 server 的 threadpool 裡呼叫——所以都不直接碰 WinRT。WinRT 的事件從它自己的執行緒池進來，
只做「交回 loop、記下哪個變了、通知 controller」；controller 合併 0.25 秒內的變化，**有網頁連著才**推一次 `{"type": "media"}`。
這條 loop 第一次用到才起（網頁一打開就會問一次狀態）。

## 每個播放器做得到什麼

「文件」＝原始碼或官方文件寫的；「實測」＝在 Windows 上真的按過。**這一版都還沒在 Windows 上實測**（見最後一節）。
程式不靠這張表：每次都讀播放器自己說的 `Is…Enabled`，做不到的按鈕是灰的。

| | 播放／暫停 | 上／下一首 | 倒退／快轉 | 改速度 | 標題、縮圖 | 退回快捷鍵 |
|---|---|---|---|---|---|---|
| **Chrome／Edge（YouTube）** | SMTC（文件：Chromium `system_media_controls_win.cc` 的 Play／Pause） | SMTC，網站有登記才有（文件：同上；YouTube 播放清單有下一部） | SMTC 的跳到某個位置（文件：同上的 `PlaybackPositionChangeRequested`／`SetIsSeekToEnabled`，網站要登記 `seekto`） | **SMTC 不行**（文件：Chromium 只回報速度、沒有處理 `PlaybackRateChangeRequested`）→ 快捷鍵 | SMTC | YouTube 的 K、J／L（±10 秒）、←／→（±5 秒）、Shift + > ／ <（±0.25 倍）、Shift + N／P（文件：YouTube 說明「鍵盤快速鍵」7631406，這裡連不上、沒有逐字核對） |
| **Spotify（桌面版）** | SMTC | SMTC | SMTC 的時間軸有回報（文件：Mozilla bug 1689538 提到 Spotify 會給時間軸）；跳位置要實測 | 音樂沒有速度 | SMTC | **不做**：SMTC 已經會播放／上下一首；快轉一次幾秒沒有文件、焦點在搜尋框時 Space 會打字 |
| **VLC 3.0** | **沒有註冊 SMTC**（文件：VLC 的 issue 25259、合併請求 3010；有第三方外掛 vlc-win10smtc） | — | — | — | — | Space、N／P、Shift／Alt／Ctrl + ←／→（3／10／60 秒）、] ／ [（±0.1 倍）、=（正常速度）（文件：VLC 3.0.x 原始碼 `src/libvlc-module.c`、`modules/control/hotkeys.c`；使用者自己改過快捷鍵就不對） |
| **媒體播放器（新，Microsoft.ZuneMusic）** | SMTC（它是 UWP 的 MediaPlayer，預設接 SMTC；要實測） | SMTC | 看 `IsPlaybackPositionEnabled` | 看 `IsPlaybackRateEnabled` | SMTC | 沒有 |
| **Windows Media Player（舊，wmplayer.exe）** | 不確定有沒有註冊 SMTC | — | — | — | — | Ctrl + P、Ctrl + F／B（文件：微軟的 WMP 快捷鍵說明，沒有逐字核對） |
| 其他（Firefox、Brave、Apple Music、foobar2000、MusicBee、PotPlayer…） | 有註冊 SMTC 就一樣能用；名字在 `media/apps.py`，Firefox、Brave 也套 YouTube 的快捷鍵 | | | | | |

app id（`SourceAppUserModelId`）：Chrome 通常是 `Chrome`、Edge 是 `MSEdge`、Spotify 是 `Spotify.exe`、Firefox 預設安裝是
`308046B0AF4A39CB`、媒體播放器是 `Microsoft.ZuneMusic_8wekyb3d8bbwe!Microsoft.ZuneMusic`——都是大家回報的樣子，
`media/apps.py` 用「包含這些字」比對，不認得的就從 app id 裡挑一段當名字。

### 退回快捷鍵：怎麼切過去、怎麼回來

1. 找視窗：看視窗所屬行程的**執行檔名**（`chrome.exe`、`vlc.exe`…），瀏覽器另外要求**標題有「YouTube」**（＝那個視窗目前的分頁是
   YouTube；Chrome 的視窗標題是「目前分頁的標題 - Google Chrome」）。找不到就不按、回「找不到…（YouTube 要是那個視窗目前的分頁）」。
2. 記下現在的前景視窗；把它叫到前景（縮小的先還原）。跟啟動器視窗同一套：`SetForegroundWindow`，搶不到按一下 Alt 解鎖，
   再不行 `AttachThreadInput`。**真的在前景才按**，搶不到就回「Windows 不讓」。
3. 一下一下按（中間 40 毫秒）；每一下之前確認前景還是它，被搶走就停。
4. 原本是縮小的就縮回去；叫回原本的視窗。
5. 限制：YouTube 的焦點要在影片頁上（點過影片就是）。焦點在網址列或留言框的話，K 會打進那裡——所以這是**選配、預設關、
   一個動作一個動作打開**（`fallback_keys = ["faster", "slower", "speed_reset"]` 這樣最安全：只有改速度用快捷鍵）。

## 設定

```toml
[media]
target = "auto"             # auto | app id（"Spotify.exe"）| chrome | msedge | spotify | vlc | wmp …
seek_seconds = 10           # 倒退／快轉一次幾秒（1～300）
speed_step = 0.25           # 加速／減速一次多少倍（0.05～1）
fallback_keys = false       # true | false | ["faster", "slower", "speed_reset", "seek_back", "seek_forward", …]
```

內建動作（放進選單、綁手勢都可以；`media.` 開頭保留給內建）：`media.play_pause`、`media.next`、`media.prev`、
`media.seek_back`、`media.seek_forward`、`media.faster`、`media.slower`、`media.speed_reset`、`media.target_next`。

### 媒體球的「正在播放」

右邊那一排裡的**媒體球**＝選項裡（含下一層）有媒體動作（`media.*`）或送媒體鍵的快捷鍵的選單（`media.controller.media_orbs`）——
看裡面放什麼，不認 id，所以自己做的媒體球、改了名字的也算。有任何一個播放器在播：球的右下角一個會跳的小等化器、外面一圈很淡的光；
都暫停：靜止的暫停記號；什麼都沒有：原本的樣子。收成右邊一條時，在播的話下面一個粉紅的小點（上面的紅點是鏡頭）。
`prefers-reduced-motion`：一樣的記號，但都不動（`media.js` 加 `m-static`，CSS 也有自己的 media query）。
狀態跟著 WinRT 的事件推（不輪詢）；卡片開著時每 15 秒補拿一次，時間軸在網頁上自己往前算。

### 提案：新的預設「媒體」球（v0.4.0 再決定）

現在的「媒體」球是五個媒體鍵（播放／暫停、下一首、音量）。提案換成：

```toml
[[actions]]
id = "media"
type = "menu"
label = "媒體"
icon = "music"
color = "#f472b6"
category = "媒體"
items = ["media.play_pause", "media.next", "media.prev", "media.seek_back", "media.seek_forward",
         "media.faster", "media.slower", "media.target_next", "vol-up", "vol-down", "mute"]
```

- 前八個走 Windows 的媒體控制（Chrome 在背景也能控制、可以倒退快轉、改速度、換播放器）；音量照舊用媒體鍵。
- 舊的 `play-pause`、`next-track`（媒體鍵）留在設定檔裡當備用：Windows 的媒體控制用不了（沒裝套件、服務沒回應）時，
  `media.play_pause` 自己也會退到媒體鍵。
- 手勢建議：右手食指往右滑＝快轉、往左滑＝倒退（`right.fingers.1000.swipe_right`／`_left`）、比讚停住＝播放／暫停。
- `config/actions.example.toml` 裡有註解掉的同一段；**預設還沒換**。

## 要在 Windows 上驗的

- [ ] `pip install -r requirements.txt` 在 Python 3.12（x64）裝得起來；`python -m gesture_toy --selftest` 有「Media control: … loads its projection tables」。
- [ ] 建好的 exe：`GestureToy.exe --selftest` 同一行是 `[OK]`（表格有打包進去）。
- [ ] Chrome 播 YouTube、視窗在背景：卡片看得到標題、縮圖、時間；播放／暫停、下一首（播放清單）、倒退／快轉（跳位置）真的動。
- [ ] Chrome 的速度：`fallback_keys = ["faster", "slower", "speed_reset"]` 時，按「加速」會閃一下 Chrome、速度變 1.25×、焦點回到原本的程式；
      YouTube 分頁不在最前面時說「找不到…」、什麼都不按。
- [ ] Edge 同上；Spotify：播放／暫停、上下一首、時間軸、跳位置。
- [ ] 媒體播放器（新）：哪些 `Is…Enabled` 是真的（更新上面的表，把「文件」改成「實測」）。
- [ ] VLC 3：`target = "vlc"`、`fallback_keys = true`：Space、Alt + →、]、= 真的有效。
- [ ] 兩個在播（YouTube＋Spotify）：「自動」挑對的那一個；`media.target_next` 換得過去；關掉 Spotify 時卡片說「沒有在播放」。
- [ ] 媒體球的等化器跟著播放／暫停變（不用打開選單）；收成右邊一條時的小點。
- [ ] 系統的 SMTC 服務很慢或卡住時：按鈕 2.5 秒內回「沒有回應」，畫面、鏡頭不卡。
- [ ] 原生視窗（webview）開著時退回快捷鍵切回來之後，啟動器有沒有被收起（外殼看焦點）——如果會，要再看。

## 出處

- PyWinRT：README、`docs/threads.md`、`docs/freezing.md`、`docs/release-notes/4.0.md`（github.com/pywinrt/pywinrt）；
  PyPI 上 `winrt-runtime`、`winrt-Windows.Media.Control` 的檔案清單與 `.pyi`；`winrt-runtime` 的 `winrt/__pyinstaller/hook-winrt.py`。
- `winsdk`：github.com/pywinrt/python-winsdk 的 README（deprecation notice）、PyPI。
- 微軟：`Windows.Media.Control` 命名空間與 `GlobalSystemMediaTransportControlsSession…` 各類別的文件（learn.microsoft.com/uwp/api/windows.media.control）。
- Chromium：`components/system_media_controls/win/system_media_controls_win.cc`（Play／Pause／Next／Previous／Stop、
  `SetIsSeekToEnabled`、`PlaybackPositionChangeRequested`、`put_PlaybackRate`；FastForward／Rewind／ChannelUp／Down 不處理）。
- VLC：`src/libvlc-module.c`（3.0.x：`KEY_PLAY_PAUSE` 等、`extrashort/short/medium-jump-size` = 3／10／60）、
  `modules/control/hotkeys.c`（`AdjustRateFine`：每下 0.1 倍）；code.videolan.org 的 issue 25259、merge request 3010；github.com/spmn/vlc-win10smtc。
- Spotify 的時間軸：bugzilla.mozilla.org bug 1689538、community.spotify.com 的回報。
- YouTube 鍵盤快速鍵：support.google.com/youtube/answer/7631406（這個環境連不上，按鍵照公開的說明整理，要在 Windows 上實測）。
