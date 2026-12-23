# 媒體控制（v0.4.0）

控制正在播的 YouTube（Chrome／Edge）、Spotify、媒體播放器、VLC……：播放／暫停、上下一首、倒退／快轉、改速度、
看現在播什麼、換「控制哪一個」。視窗在背景也行，不必切過去。**聲音**也在這裡：系統音量、喇叭靜音、**麥克風靜音**
（Windows 的音訊控制，每個程式都有效；見下面「聲音」）。

![在播：媒體球右下角一個會跳的小等化器、外面一圈很淡的光](screenshots/media-playing.jpg)
![打開媒體球：最上面是「正在播放」卡片，最下面是音量與麥克風](screenshots/media-card.jpg)
![暫停：等化器變成暫停記號](screenshots/media-paused.jpg)
![設定 →「媒體與聲音」：控制誰、倒退快轉幾秒、自動按「略過」的說明、建議的手勢](screenshots/settings-media.jpg)

（截圖是 dry-run 的**示範**播放器與假的音量，
`node tools/screenshots.cjs <python> media-playing.jpg media-card.jpg media-paused.jpg settings-media.jpg` 重拍。）

**不擋廣告、不提早跳過。** 廣告照樣播；唯一跟廣告有關的是：**YouTube 自己出現「略過」按鈕之後**，替你按那一顆按鈕
（手勢／按鈕 `media.press_skip`，或預設關的 `auto_press_skip`；見下面「按 YouTube 自己的『略過』」）。沒有注入腳本、跳到結尾、
改速度、靜音、擋廣告、碰播放器的廣告元素（`tests/test_media_web.py::test_nothing_skips_or_blocks_ads` 守著這個界線）。
要改這一條是擁有者的決定，不是哪一次改程式順手加的。「聲音」那一組的靜音是**你自己按的系統開關**，跟廣告無關：
按「略過」與自動按那條路碰不到音量（`tests/test_media_sound.py::test_the_skip_path_never_touches_the_sound`）。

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

## 按 YouTube 自己的「略過」

擁有者要的是：廣告照樣在背景播，**等 YouTube 自己出現「略過／Skip」按鈕**，再用一個手勢或按鈕替你按它（或打開自動按）。
不是提早跳過廣告。

- **手動**：內建動作 `media.press_skip`（綁手勢、放進選單），卡片上的「略過」只在 YouTube 真的出現「略過」時才亮（琥珀色）。
  沒有可以按的：「目前沒有可以略過的廣告」。
- **自動**：`[media] auto_press_skip = false`（預設關）。打開的話：只在 Chrome／Edge 的 YouTube **在播**時，每秒看一次
  （沒有 YouTube 在播時每 2.5 秒只問 Windows 的媒體控制，不碰網頁）；同一個廣告（標題＋長度一樣）15 秒內只按一次；
  按過之後 3 秒內不再按。設定的說明照實寫：「只會按 YouTube 自己出現的『略過』按鈕；廣告一定先播到 YouTube 允許略過為止。
  自動按可能不符合 YouTube 的使用條款，預設關閉。」（`media.skip.AUTO_NOTICE`；`GET /api/media` 的 `skip.notice` 給設定畫面用。）

### 怎麼按（`media/skip.py`、`platform/uia.py`）

用 **Windows UI Automation**（螢幕報讀器用的無障礙 API）：

1. 找視窗：Windows 媒體控制裡的瀏覽器 session（`Chrome`、`MSEdge`…，`media/apps.py` 標了 `site = "YouTube"` 的），
   配上那個瀏覽器的視窗——標題有那支影片的標題（找不到就找有「YouTube」的）。YouTube 要是那個視窗**目前的分頁**
   （背景分頁的網頁不在無障礙樹裡）；視窗在別的視窗後面沒關係。
2. 在那個視窗的 UIA 樹裡先找影片播放器那一塊（名字是「YouTube Video Player」「YouTube 影片播放器」…），找到了只在裡面找；
   找一個 **Button**、名字**整個等於** `skip_names` 其中一個（不分大小寫；內建：略過、略過廣告、跳過、Skip、Skip ad、Skip ads、
   スキップ、건너뛰기…；`[media] skip_names` 可以整組換掉）、**按得下去、看得到**。「Skip navigation」不會被當成「Skip」。
3. 按之前再確認：Windows 媒體控制裡那一段（標題、歌手、長度）跟剛剛一樣（換成別的影片就不按）；按鈕還在、名字還對、按得下去、
   看得到。然後 `InvokePattern.Invoke()`——跟人點一下一樣，由 YouTube 自己處理（不送鍵、不點座標、不切視窗）。

### Chromium 的無障礙樹：不用加旗標

Chrome／Edge 不是一開始就把網頁內容交給無障礙 API：**有 UIA 用戶端來問的時候才打開**。Chromium 的
`content/browser/renderer_host/legacy_render_widget_host_win.cc` 的 `OnGetObject`：收到 `WM_GETOBJECT`（`UiaRootObjectId`）
就記下「有 UIA 用戶端」並回傳網頁的 UIA provider（`ui/accessibility/platform/ax_platform.h`：`uia_provider_enabled_` 預設是 true）；
沒有 UIA provider 時 UIA 會退回 MSAA（`OBJID_CLIENT`），一樣找得到。所以**不需要** `--force-renderer-accessibility`，
GestureToy 也**絕不會**替你用任何旗標重開瀏覽器。代價：打開之後 Chrome 要維護無障礙樹（螢幕報讀器開著時一樣），會多用一點
CPU／記憶體——這是自動按預設關、而且只在 YouTube 在播時才每秒看一次的原因。第一次問的時候樹可能還沒建好（第一次找不到，下一次就有）。

### 用哪個套件

| 選項 | 結論 |
|---|---|
| **`comtypes`**（1.5.0，2026-11，MIT，純 Python） | **用這個**，只用它的核心（`IUnknown`、`COMMETHOD`、`VARIANT`、`CoCreateInstance`） |
| `comtypes.client.GetModule("UIAutomationCore.dll")` | **不用**：它把從型別庫產生的程式碼寫到 `comtypes/gen`（套件資料夾）或 `%TEMP%\comtypes_cache`，exe 不准寫東西 |
| `uiautomation`（Apache-2.0）、`pywinauto`（BSD，要 pywin32） | 都是建在 comtypes 上、包很多用不到的東西 |
| PyWinRT | WinRT 沒有 UIA 用戶端（`IUIAutomation` 是 COM） |

介面是手寫的：只宣告用到的方法（`ElementFromHandle`、`CreatePropertyConditionEx`、`CreateAndCondition`、`CreateOrCondition`、
`FindFirst`、`GetCurrentPattern`、`CurrentName`、`CurrentIsEnabled`、`CurrentIsOffscreen`、`Invoke`），其他位置放佔位；
順序照 `UIAutomationClient.idl`（Wine 的 `include/uiautomationclient.idl`，跟 Windows SDK 的 ABI 一樣）。全部的 COM 呼叫在自己的
一條執行緒（MTA；comtypes 一 import 就初始化 COM，所以在那條執行緒上、先設 `sys.coinit_flags = 0` 再 import），每次最多等 1.5 秒。
`requirements.txt`：`comtypes>=1.4,<2; sys_platform == "win32"`。打包：純 Python，spec 明寫 `comtypes`、`comtypes.automation`；
`--selftest` 在一條丟掉的執行緒裡 import 它（`selftest.check_uia`）。

## 聲音（音量、喇叭、麥克風）

「聲音」那一組（`kit.sound`，`config/kits/sound.toml`）＝內建動作 `sound.*`：

| 動作 | 做什麼 | 讀不到音量的電腦 |
|---|---|---|
| `sound.volume_up`／`sound.volume_down` | 系統音量跳到下一個 5% 的格子（45 → 50 → 55），順便取消靜音（跟鍵盤的音量鍵一樣） | 送鍵盤的音量鍵（Windows 自己顯示音量） |
| `sound.volume_mute` | 喇叭／耳機靜音（切換） | 送鍵盤的靜音鍵 |
| `sound.mic_mute` | **麥克風靜音**（切換）：預設的錄音裝置，「一般」與「通訊」兩個角色都設（會議軟體常用「通訊」那一個），每個程式都聽不到 | **沒送出**＋原因（不拿各家會議軟體不一樣的快捷鍵來猜，1.4） |
| `kit.sound.output`（預設收起） | 打開 Windows 的「音效」設定（`ms-settings:sound`）：換喇叭／耳機、麥克風 | |
| `kit.sound.mixer`（預設收起） | 打開 Windows 的「音量混合程式」（`ms-settings:apps-volume`）：個別調每個程式的音量 | |

- **卡片最下面兩列**：媒體那一顆（裡面有 `kit.sound` 或 `sound.*` 的選單，含下一層）打開時，「正在播放」卡片最下面是
  音量（喇叭靜音的鍵、滑桿、幾 %）與麥克風（一整列的開關：開著＝綠、靜音中＝紅、圖示劃一條）。讀不到的那一列不出現。
  `kit.sound` 自己一顆球時（設定把它放到首頁），那一疊最上面是只有這兩列的小卡片。只有聲音的選單**不是**媒體球（沒有「正在播放」的記號）。
- 滑桿與兩顆開關走 `POST /api/media/command`：`{"op": "volume", "value": 0～1}`、`{"op": "volume_mute"｜"mic_mute", "value": 1＝靜音｜0＝打開}`
  ——**設成那個樣子**，不是切換（連點兩下不會弄反）。手勢、選單、全域快捷鍵用的是動作 id（切換）。
- 狀態跟著卡片一起：`GET /api/media` 的 `sound`（`volume`、`muted`、`mic`；`null`＝讀不到），改了推一次 `media` 事件。
  **在別的地方改的音量**（鍵盤、工作列）：打開卡片時、卡片開著時每 15 秒會更新（沒有訂 Core Audio 的變化通知：要 COM 回呼物件，
  為了這個不值得多一條路）。
- 「沒送出」：讀不到麥克風、讀不到喇叭時「設成靜音」——黃色、說為什麼（契約 4.3）。Windows 的音訊服務沒回應（逾時）＝錯誤。
- **每個程式各自的音量**（session，`IAudioSessionManager2`）**沒有做**：SMTC 的播放器（app id）對不到音訊的 session
  （Chrome 的聲音從另一個 utility 行程出來、一個程式好幾個 session），對錯了就是調到別的程式。要的人用 `kit.sound.mixer`
  打開 Windows 自己的音量混合程式。

### 怎麼做到的（`platform/audio.py`）

Windows 的 **Core Audio**：`IMMDeviceEnumerator::GetDefaultAudioEndpoint`（輸出：`eRender`／`eConsole`＝工作列音量那一格控制的那一個；
錄音：`eCapture` 的 `eConsole` 與 `eCommunications`）→ `IMMDevice::Activate` → `IAudioEndpointVolume` 的
`Get／SetMasterVolumeLevelScalar`（0～1，跟 Windows 音量的數字一樣）、`Get／SetMute`。每次重新拿預設裝置（插拔耳機會換）。
麥克風「是不是靜音」＝兩個角色都靜音才算。

| 選項 | 結論 |
|---|---|
| **`comtypes` 的核心**（1.5.0，MIT，純 Python；「略過」的 UI Automation 已經在用） | **用這個**：不多一個套件；介面手寫（只宣告用到的六個方法，其他是佔位；順序照 Windows SDK 的 `mmdeviceapi.h`／`endpointvolume.h`，`tests/test_media_sound.py` 釘住） |
| `pycaw`（MIT，有在維護） | 不用：它也是建在 comtypes 上、宣告的介面一樣，但多帶 `psutil`，用得到的只有幾十行 |
| `comtypes.client.GetModule` | 不用：把產生的程式碼寫到硬碟，exe 不准寫東西 |

- COM 呼叫全部在自己的一條執行緒（`audio-com`，MTA；跟 `platform/uia.py` 同一個 `init_mta`），每次最多等 1 秒；
  逾時、沒有那個裝置（`E_NOTFOUND`）都當成「讀不到」（`None`），畫面那一列不出現、動作退回音量鍵或說為什麼。
  逾時的那一個還沒回來之前，之後的呼叫不排在它後面等（直接「讀不到」），所以音訊服務卡住時卡片、狀態不會每次都慢 1 秒。
- 測試用假的 COM（列舉器、裝置、`IAudioEndpointVolume`）跑真的 `WindowsAudio`：執行緒、逾時、兩個錄音角色、沒有裝置、沒有 comtypes。
- dry-run：`DryRunAudio`（音量 50%、麥克風開著；`calls` 記下每一次）；macOS：`MacAudio`（還沒做的 stub：讀不到，說為什麼）。
- 打包：純 Python、只用 comtypes 的核心（跟 UI Automation 同一個 hidden import），不用另外設定。

## 做不到的：沒送出，不是錯誤

媒體與聲音的動作做不到時回 `ActionResult.skipped`（黃色、說為什麼，啟動器不收、空中滑鼠不接手；契約 4.3）：

- 播放器不支援（YouTube 改速度、Spotify 沒有速度）、播放器自己說不要（廣告時不能下一首）、現在沒有在播的、固定的那一個不在了；
- 只有一個播放器可以換、沒有可以按的「略過」、剛按過、播的東西剛好換了；
- 退回快捷鍵時找不到那個視窗、搶不到前景（什麼都沒按）、上一組還在送；讀不到麥克風。

**錯誤**只剩真的出錯的：Windows 的媒體控制或音訊服務沒回應（逾時）、送鍵送到一半焦點被搶走、媒體鍵送不出去。
例：dry-run 的 `media.faster`（示範的 Chrome 不收速度）以前回錯誤，現在是「沒送出：「YouTube（Chrome）」不接受加速；可以在…打開」。

## 設定

```toml
[media]
target = "auto"             # auto | app id（"Spotify.exe"）| chrome | msedge | spotify | vlc | wmp …
seek_seconds = 10           # 倒退／快轉一次幾秒（1～300）
speed_step = 0.25           # 加速／減速一次多少倍（0.05～1）
fallback_keys = false       # true | false | ["faster", "slower", "speed_reset", "seek_back", "seek_forward", …]
auto_press_skip = false     # YouTube 自己出現「略過」時自動按（預設關）
# skip_names = ["略過", "Skip"]   # 「略過」按鈕上的字（不寫＝內建的那一組）
```

**設定畫面**：設定 →「媒體與聲音」（`web/media.js` 的設定頁；卡片右下角的齒輪也到這裡）——每一個都存回 `[media]`
（`set_section`，跟讀檔同一個驗證器）：開機時控制哪一個、倒退／快轉一次幾秒、加速一次多少、做不到時改按快捷鍵
（不要／只有改速度／全部）、**自動按「略過」**（打開之前先跳出那一句說明：`media.skip.AUTO_NOTICE` 原文，開關下面也一直寫著）、
「略過」按鈕上的字（一行一個；空白＝內建的那一組）。最下面是**建議的手勢**（媒體＋聲音兩組）：「套用建議的手勢」先列出
「＋ 比讚 → 播放／暫停…」與「不動：…已經綁了別的」，按了才綁（只綁還沒綁的）。

內建動作（放進選單、綁手勢都可以；`media.`、`sound.` 開頭保留給內建）：`media.play_pause`、`media.next`、`media.prev`、
`media.seek_back`、`media.seek_forward`、`media.faster`、`media.slower`、`media.speed_reset`、`media.target_next`、
`media.press_skip`（按 YouTube 自己的「略過」）；聲音：`sound.volume_up`、`sound.volume_down`、`sound.volume_mute`、`sound.mic_mute`。

### 媒體球的「正在播放」

右邊那一排裡的**媒體球**＝選項裡（含下一層）有媒體動作（`media.*`）或送媒體鍵的快捷鍵的選單（`media.controller.media_orbs`）——
看裡面放什麼，不認 id，所以自己做的媒體球、改了名字的、內建工具組的 `kit.media` 都算（聲音的 `sound.*` 不算）。有任何一個播放器在播：球的右下角一個會跳的小等化器、外面一圈很淡的光；
都暫停：靜止的暫停記號；什麼都沒有：原本的樣子。收成右邊一條時，在播的話下面一個粉紅的小點（上面的紅點是鏡頭）。
`prefers-reduced-motion`：一樣的記號，但都不動（`media.js` 加 `m-static`，CSS 也有自己的 media query）。
狀態跟著 WinRT 的事件推（不輪詢）；卡片開著時每 15 秒補拿一次，時間軸在網頁上自己往前算。

### 內建工具組：媒體（`kit.media`）與聲音（`kit.sound`）

新的設定（v0.4.0 的種子）首頁第一顆就是 `kit.media`（`config/kits/media.toml`；docs/kits.md）：播放／暫停、上一首、下一首、
倒退、快轉、按「略過」、換控制的播放器，最後一項是「聲音」那一組（`kit.sound`：大聲、小聲、靜音、麥克風靜音）。
改速度的三項預設收起（多數播放器不支援）。打開它＝「正在播放」卡片＋最下面的音量與麥克風。

- 建議的手勢（預設不綁；設定 →「媒體與聲音」或「內建工具組 → 媒體」綁上）：比讚＝播放／暫停、食指向右／左滑＝下一首／上一首、
  順時針／逆時針畫圈＝快轉／倒退；握拳停住＝麥克風靜音。
- 這一組自己的選項：`[kits.media] thumbnail = false`＝卡片不顯示縮圖（server 連讀都不讀，`GET /api/media/thumbnail` 回 404）。
- 0.3.0 的設定檔（自己的「媒體」選單）照舊：卡片一樣會出現；音量那兩列只在選單裡有聲音（`sound.*`、`kit.sound`）時出現。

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
- [ ] 「略過」：`--selftest` 有「UI Automation: comtypes … imports」；Chrome（中文介面、英文介面各一次）與 Edge 播 YouTube 有廣告時：
      「略過」出現前卡片的「略過」是暗的、`media.press_skip` 說「目前沒有可以略過的廣告」；出現後亮起來、按一下廣告就結束；
      YouTube 分頁不在最前面時找不到；按鈕真正的無障礙名字是什麼（更新 `SKIP_NAMES`）、播放器那一塊叫什麼（`PLAYER_NAMES`）。
- [ ] 「略過」的 Invoke 被 YouTube 當成真的點擊（有沒有被忽略）；第一次問時 Chrome 的樹還沒好，第二次有沒有找到。
- [ ] `auto_press_skip = true`：每個可以略過的廣告只按一次；CPU 多用多少（工作管理員看 Chrome）；YouTube 沒在播時不碰網頁。
- [ ] **聲音**：卡片的音量跟工作列的音量一樣（拉滑桿、按大聲小聲，工作列那一格跟著動）；靜音、取消靜音；插上耳機後換成耳機的音量。
- [ ] 麥克風靜音：Teams／Zoom／Meet（瀏覽器）開會時按 `sound.mic_mute`，對方聽不到；會議軟體自己的靜音圖示會不會跟著變（不一定）；
      「預設裝置」與「預設通訊裝置」是兩支不同的麥克風時兩支都靜音。沒有麥克風的電腦：那一列不出現、動作說「找不到麥克風」。
- [ ] Core Audio 的 vtable：`tests/test_media_sound.py::test_windows_core_audio_interfaces_build_and_read_without_writing` 在 Windows CI 上建得出介面、讀得到（不寫）。
- [ ] 音訊服務很慢或停掉（`net stop audiosrv`）：卡片 1 秒內出來、音量那一列不出現，大聲／小聲改送鍵盤的音量鍵。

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
- UI Automation：Wine 的 `include/uiautomationclient.idl`（方法的順序、IID、CLSID、`UIA_*` 常數）；微軟的 UI Automation 文件。
- Chromium 的無障礙樹：`content/browser/renderer_host/legacy_render_widget_host_win.cc`（`OnGetObject`）、
  `ui/accessibility/platform/ax_platform.cc`／`.h`（`uia_provider_enabled_`、`SetUiaRequested`）。
- comtypes：PyPI 1.5.0 的 `comtypes/client/_code_cache.py`、`_generate.py`（為什麼不用 `GetModule`）、`comtypes/__init__.py`（`sys.coinit_flags`）。
- 「略過」這一段是這個 repo 自己寫的，沒有參考任何私人工具。
- Core Audio：Wine 的 `include/mmdeviceapi.idl`、`include/endpointvolume.idl`（方法的順序、IID、CLSID、`EDataFlow`、`ERole`）；
  微軟的 `IAudioEndpointVolume`、`IMMDeviceEnumerator::GetDefaultAudioEndpoint`（`E_NOTFOUND`）、`ERole`（eConsole／eCommunications）文件；
  pycaw（github.com/AndreMiras/pycaw，MIT）的介面宣告拿來對照順序，沒有用它的程式。
- Windows 的設定頁網址：`ms-settings:sound`、`ms-settings:apps-volume`（微軟的「啟動 Windows 設定」URI 清單）。
