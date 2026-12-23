"""我的東西：連結與檔案（**P9** 負責；P0 只放了契約）。

設計：docs/plans/v040-experience.md 第 7 節。約定：docs/plans/v040-contract.md「P9」。
（不叫 library：``gestures/library/`` 是手勢庫，``tests/test_library_*.py`` 是它的測試，名字撞了會看錯。）

P0 放的：

- 放在哪：``paths.files_dir()``（%APPDATA%\\GestureToy\\files\\<動作 id>\\<檔名>；安裝程式的刪除清單已經有，使用者資料預設保留）。
- 設定檔裡的寫法：``type = "open"`` 的 ``path = "@files/<動作 id>/<檔名>"``（:data:`FILES_PREFIX`）、``source``＝從哪裡複製來的
  （config.py 已經讀這個欄位；``@files/`` 的解析、「一定在 files_dir 裡」的檢查是 P9 的）。
- 事件 ``myfiles``：``{"type": "myfiles", "op": "progress"|"done"|"error", "id", ...}``。
- 路由前綴 ``/api/myfiles/``：**沒有任何端點收路徑**——選檔視窗回傳一次性的票、用票複製（7.6）。
- :func:`make`：接進 runtime 的空殼。
"""

from __future__ import annotations

from typing import Any

from .hooks import Extension

FILES_PREFIX = "@files/"


class MyFilesExt(Extension):
    """P0 的空殼：什麼都不做。"""


def make(rt: Any) -> Extension:
    return MyFilesExt(rt)
