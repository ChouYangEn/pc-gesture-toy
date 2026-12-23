# 安全政策（Security Policy）

GestureToy 是一個**會在你電腦上執行指令、送快捷鍵、開程式**的本機程式。完整的威脅模型與每一道防線在
[docs/security.md](docs/security.md)；這份是摘要與「發現問題怎麼回報」。

## 支援的版本

只修最新的版本（[Releases](https://github.com/ChouYangEn/pc-gesture-toy/releases) 最上面那一個，以及預設分支）。
這是一個實驗性的玩具專案，沒有長期支援的舊版。

## 跟安全有關的地方（摘要）

| 它做什麼 | 怎麼擋 |
|---|---|
| 起一個本機 web server 給自己的畫面用 | **只綁 `127.0.0.1`**；每個請求檢查 `Host`（擋 DNS rebinding）；有 `Origin` 就必須是自己；每個 `/api/*` 都要**這次啟動才產生的隨機 token**；POST 一律 `application/json`；不送 CORS header；CSP `script-src 'self'`、不載入任何外部腳本或字型 |
| 執行動作（CLI、網址、檔案、快捷鍵） | 只執行**你自己的設定檔**裡寫的東西；HTTP API **只能用設定檔裡的 id** 觸發，沒有任何「執行請求內容」的端點；指令一律 argv list、`shell=False` |
| 設定畫面可以改設定檔 | 寫入一律過讀檔同一個驗證器（argv 必須是 list、擋 `javascript:`／`data:`／`file:` 網址、擋瀏覽器參數注入、長度上限）、帶版本、先備份、原子寫入；它只寫檔、不執行 |
| 鏡頭（選配，預設關） | 影像**只在記憶體裡**：不存檔、不編碼成圖片、不上網、不送給網頁（網頁只拿到每隻手 21 個點）；UI 隨時看得到開關狀態 |
| 對外連線 | 從原始碼跑時，唯一的對外連線是第一次開鏡頭時下載手部模型（固定版本＋SHA-256 驗證）；一鍵安裝鏡頭套件用 pip 從 PyPI 下載。打包好的 GestureToy 執行時**完全不連網** |
| 你的資料 | 設定、備份、圖示、自己錄的手勢都在你自己的使用者資料夾（Windows：`%APPDATA%\GestureToy`）；log 不寫 token |

**不在範圍內**（設計上就是這樣）：已經能在你電腦上執行程式、或能改你設定檔的人——設定檔就是「你允許 GestureToy 做什麼」的清單；
你自己把這次啟動的 token 貼給別人；設定檔裡你自己寫的指令會做的事。

## 回報漏洞

**請不要開公開的 issue、discussion 或 PR 來描述漏洞。**

1. 到這個 repo 的 **Security** 分頁 → **Report a vulnerability**（GitHub 的私下漏洞回報），
   只有維護者看得到：<https://github.com/ChouYangEn/pc-gesture-toy/security/advisories/new>
2. 如果那個按鈕不在（私下回報還沒開），開一個**標題就好、不寫細節**的 issue（例如「想私下回報一個安全問題」），
   維護者會在 GitHub 上跟你約一個私下的管道。**不要在 issue 裡放重現步驟或攻擊程式。**

請盡量附上：GestureToy 的版本（或 commit）、Windows 版本、怎麼重現、影響是什麼（例如「任何網頁都能觸發動作」）。
這是個人維護的業餘專案，沒有承諾的回應時間；會盡量在幾天內回覆、修好後在 Release 說明裡致謝（你不想具名也可以）。

特別想知道的：不帶 token 就能觸發動作或讀到設定、讓網頁或其他網站拿到 token、透過設定畫面以外的路徑寫檔、
鏡頭影像離開記憶體、把設定檔的字變成 shell 指令或瀏覽器旗標。

## English

GestureToy runs commands, sends hotkeys and opens programs **from your own config file**. It serves its UI from a local
server bound to `127.0.0.1` only, with a Host check, an Origin check, a random per-launch token on every `/api/*` request,
JSON-only POSTs and no CORS. The HTTP API can only run actions **by config id**; there is no endpoint that executes
request content. Camera frames never leave memory: they are not saved, encoded, uploaded or sent to the page (the page
only gets 21 landmark points per hand). The only outbound connection at run time is the pinned, SHA-256-checked hand
model download (the packaged app ships the model and never goes online). Details: [docs/security.md](docs/security.md).

**Please report vulnerabilities privately** through GitHub's private vulnerability reporting
(Security tab → *Report a vulnerability*,
<https://github.com/ChouYangEn/pc-gesture-toy/security/advisories/new>). If that button is not available, open an issue
with a title only (no details) asking for a private channel. Please do not post exploit details publicly. Only the latest
release is supported; this is a hobby project with no guaranteed response time.
