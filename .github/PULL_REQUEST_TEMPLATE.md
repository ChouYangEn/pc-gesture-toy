## 為什麼 / Why

<!-- 這個改動解決什麼情境？有 issue 就連過去。 / What situation does this fix? Link the issue. -->

## 改了什麼 / What changed

<!-- 幾行就好；畫面有變就附截圖（dry-run＋範例設定，不要有你自己的資料）。 -->

## 檢查 / Checklist

- [ ] `python -m pytest` 全過（我在 ____ 上跑的：Windows／macOS／Linux） / all tests pass
- [ ] 沒有個人資料：範例只用虛構的（`C:/Users/me`、`example.com`），截圖、log 裡沒有真的名字、信箱、路徑、帳號 / fictional examples only
- [ ] 文字 I/O 明寫 `encoding=`；指令是 argv list、沒有 `shell=True`；`.bat`／`.ps1` 只有 ASCII / UTF-8, argv, ASCII scripts
- [ ] 沒有加「執行請求內容」的端點；加了端點就更新了 `tests/test_server.py` 的白名單與 `docs/security.md` / no endpoint that runs request content
- [ ] 改到手勢：有「該觸發」與「不該觸發」的測試；寫了有沒有在真的鏡頭上試 / gestures: should-fire and should-not-fire tests
- [ ] commit 標題用英文、寫「為什麼」；有 AI 參與就照實署名 / English commit titles that say why; AI assistance credited
