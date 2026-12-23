# 擴充組（pack）：一顆現成的球

擴充組是一個 `.toml` 檔：裡面是一顆球（`menu`）跟它的項目，跟你的 `actions.toml` 同一個寫法，再加一小段 `[pack]` 說明。
用途有兩種：

- **一組常用按鍵**：例如內建的寫法範例「擴充組範例：簡報遙控」（`config/packs/slides.toml`）。要用簡報的鍵請開內建的
  「簡報」**工具組**（[kits.md](kits.md)：設定 →「我的球」；只送給簡報軟體與瀏覽器、跟著版本更新）——這一組只是給你照著寫自己的。
- **接另一個程式**：開它（`open`／`command`），再把它自己註冊的全域快速鍵做成 `hotkey` 項目，可以點、可以綁手勢。
  選配：讀它的按鍵檔（`KEY=VALUE`）把按鍵對上、偵測它開著沒。

> 擴充組只會**開程式、送你設定的按鍵**。GestureToy 不操作任何網頁的內容（不注入腳本、不遠端除錯、不碰網頁播放器的元素）；
> 那個程式收到按鍵之後做什麼，是你跟那個程式的事。（唯一的例外在媒體控制、不在擴充組：YouTube 自己出現「略過」之後，
> 用 Windows 的無障礙 API 按那一顆，像人按一樣——[media.md](media.md)。）

## 用

設定（齒輪）→「**擴充組**」：

1. 內建的：按「**加入這組**」。
2. 別人給你的、自己寫的：按「**匯入擴充組（.toml）…**」選檔 → 先看**預覽**（會新增哪些、保留你的哪些、跟 GestureToy 自己的快捷鍵有沒有撞到）
   → 按「加入這組」。匯入的那一組會存在你的設定旁邊的 `packs\`（`%APPDATA%\GestureToy\packs\<id>.toml`），之後「讀按鍵檔」、偵測都靠它；
   不要了按「從清單拿掉」（已經加進設定的球與項目不動）。

加進來的規則：**只加你還沒有的 id，你改過的不蓋**；再按一次只補回少的。手勢一個都不綁：「建議的手勢」一個一個按「綁上」
（那個手勢已經綁了別的就不給按）。這一組有「開它」的項目時，同一頁可以「選它的程式…」。

## 寫一組

```toml
# 一個虛構的例子：ExamplePlayer（不存在的程式）。檔名＝id：example-player.toml
[pack]
id = "example-player"            # 小寫英數字與 - _，最多 32 字；每一項的 id 都要是它或「它.」開頭，之後不要改
name = "ExamplePlayer"           # 設定畫面上的名字（最多 40 字）
summary = "開 ExamplePlayer、播放／暫停、下一首"
docs = "https://example.com/example-player"   # 選配：說明在哪裡（給人看的字）
menu = "example-player"          # 這組的球（下面 type = "menu" 的那一項，也要在 [launcher] 裡）
launch = "example-player.open"   # 選配：開程式的那一項（type = "open" 或 "command"）；偵測到沒在跑時它會亮一點
keys_file = "settings.ini"       # 選配：給人看的，快速鍵寫在那個程式的哪個檔

[pack.env_map]                   # 選配：那個檔（KEY=VALUE）的哪個 key → 這一組的哪一項（只會讀這裡寫的 key）
PLAY_KEY = "example-player.play"
NEXT_KEY = "example-player.next"

[pack.detect]                    # 選配：有沒有標題「完全是」其中一個的視窗（只看標題）
window_titles = ["ExamplePlayer"]
running = "ExamplePlayer 執行中"
stopped = "沒看到 ExamplePlayer 的視窗"

[pack.suggested_bindings]        # 選配：建議的手勢（預設不綁；設定畫面按「綁上」才寫進你的設定）
"pose.thumbs_up" = "example-player.play"

[launcher]
items = ["example-player"]

[[actions]]
id = "example-player"
type = "menu"
label = "ExamplePlayer"
icon = "music"
color = "#f472b6"
items = ["example-player.open", "example-player.play", "example-player.next"]

[[actions]]
id = "example-player.open"
type = "open"
label = "開 ExamplePlayer"
hint = "找不到？設定 → 擴充組 →「選它的程式…」"
path = "C:/Tools/ExamplePlayer/ExamplePlayer.exe"

[[actions]]
id = "example-player.play"
type = "hotkey"
label = "播放／暫停"
hint = "要跟 settings.ini 的 PLAY_KEY 一樣"
keys = ["ctrl", "alt", "p"]

[[actions]]
id = "example-player.next"
type = "hotkey"
label = "下一首"
keys = ["ctrl", "alt", "right"]
```

- 一組**只能**帶 `[pack]`、`[launcher]`、`[[actions]]`：不能改你的 `[app]`、鏡頭、手勢綁定。`[launcher]`／`[[actions]]` 跟你的設定檔
  過**同一個驗證器**（`python -m gesture_toy --check` 認得的寫法都可以），檔案最大 64 KB。
- **按鍵檔**：`KEY=VALUE` 一行一個，`#` 開頭是註解，值外面的引號會拿掉，同一個 key 寫兩次算後面那個。值寫成 `Ctrl+Alt+P` 這種
  （用 `+` 連接、大小寫不拘；修飾鍵 `Ctrl`／`Alt`／`Shift`／`Win`，主鍵是 GestureToy 認得的任何鍵）。**只讀 `[pack.env_map]` 裡的 key**：
  網頁只把那幾行送給 GestureToy，其他行不會送出去；存下來的只有按鍵。空的值＝那一項不動（那個程式通常就不註冊它）。
- **快捷鍵撞到**：跟 GestureToy 自己的全域快捷鍵（叫出選單 `[app] summon_hotkey`、空中滑鼠 `[air_mouse] hotkey`）一樣的，
  設定畫面會警告：全域快捷鍵誰先註冊誰拿到，而且送出去可能按到 GestureToy 自己。改掉其中一邊。
- **偵測**：大約每 2 秒看一次有沒有那個標題的視窗（`gesture_toy/platform/win32.py` 的 `has_window`），只影響畫面；
  那個程式改了標題的話會一直說「沒看到」，按鍵照樣送得出去。
- **送不到？** 前景是系統管理員權限的視窗時，Windows 會擋下 GestureToy 送的按鍵（UIPI，[security.md](security.md)「其他」）。
  全域快捷鍵被別的程式先佔走的話，那個程式自己就註冊不到。

## 給開發者

- 讀、存、按鍵檔、偵測、給畫面的說明：`gesture_toy/packs.py`；合進你的設定只在 `gesture_toy/settings.py` 的 `Store.add_pack`
  （預覽是 `Store.preview_pack`）；設定畫面那一頁：`gesture_toy/web/packs.js`；端點與安全：[security.md](security.md)「擴充組」。
- **repo 是公開的**：`config/packs/` 只放通用的、或明顯虛構的例子，**不放私人產品**（名字、執行檔、視窗標題、設定的 key）；
  那種留在自己手上、用匯入的（`tests/test_packs.py::test_no_private_product_names_in_the_repo` 守著）。
- 以後要讓你的設定記住每一組的狀態，表名預留 `[packs.<id>]`（現在沒有：加過沒有，看那顆球在不在就知道）。
- **內建工具組**（v0.4.0，`config/kits/`）用同一種檔案、同一個讀法（`packs.parse(kit=True)`），差別是**不複製**進你的設定、跟著新版本更新：[kits.md](kits.md)。
