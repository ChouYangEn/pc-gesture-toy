# packaging/third_party：套件 metadata 裡沒有、但 exe 一定要帶的授權全文

`packaging/notices.py` 從 pip 裝的套件自己的 metadata 抓授權全文；下面這些不在任何 Python 套件的 metadata 裡，
所以原文放在這裡（**一字不改**），建 exe 時 `notices.write()` 照實際打包進去的檔案決定要不要附上。

| 檔案 | 是什麼 | 從哪裡來 |
|---|---|---|
| `webview2-LICENSE.txt` | Microsoft Edge WebView2 SDK 的授權（BSD 式）。pywebview 把 SDK 的 `Microsoft.Web.WebView2.Core.dll`、`Microsoft.Web.WebView2.WinForms.dll`、`WebView2Loader.dll` 放在自己的 `webview/lib/` 裡，exe 帶了它們就要附這份 | NuGet 套件 `Microsoft.Web.WebView2` 1.0.3856.49（pywebview 6.2.1 帶的版本）裡的 `LICENSE.txt`：`https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/1.0.3856.49/microsoft.web.webview2.1.0.3856.49.nupkg`（下載時的 SHA-256：`bc0f76eb911b569838dc4aa8f8d325269b966bedb592863d26211aef3a099f1a`） |
| `webview2-NOTICE.txt` | 同一個 NuGet 套件的 `NOTICE.txt`（SDK 用到的第三方元件） | 同上 |

手部模型（`hand_landmarker.task`）的授權是 Apache-2.0（Google 的官方 model card），跟 GestureToy 同一份授權，
全文就是安裝資料夾裡的 `LICENSE.txt`；來源網址與 SHA-256 由 `notices.py` 從 `gestures/model.py` 寫進去，不另外放檔。

pywebview 升級、帶的 WebView2 SDK 換版本時：從 NuGet 拿那個版本的 `LICENSE.txt`／`NOTICE.txt` 換掉這兩個檔，更新上表。
