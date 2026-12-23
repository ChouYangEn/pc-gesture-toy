"""啟動器的外殼：GestureToy 的畫面住在哪一種視窗裡。

- ``webview``（Windows 預設）：原生的無邊框視窗（pywebview＋WebView2），永遠在最上層、可以縮成右邊的一條、
  有系統匣圖示。``webview.py``。
- ``browser``（其他情況、或 ``[app] shell = "browser"``）：以前的 Edge／Chrome ``--app`` 視窗，邏輯在 runtime.py。

什麼時候展開、收起的規則（滑鼠碰右邊、離開、釘住）在 ``edge.py``，純 Python、可以單元測試。
"""

from __future__ import annotations

import importlib.util
import logging
import os

log = logging.getLogger(__name__)


def webview_available() -> tuple[bool, str]:
    if os.name != "nt":
        return False, "只有 Windows 用原生視窗"
    if importlib.util.find_spec("webview") is None:
        return False, "沒有安裝 pywebview（pip install -r requirements.txt）"
    return True, ""


def choose(shell: str, supports_windows: bool) -> str:
    """``[app] shell`` → 這次真的用哪一種。auto＝Windows 上有 pywebview 就用原生視窗。"""
    if shell == "browser" or not supports_windows:
        return "browser"
    ok, why = webview_available()
    if ok:
        return "webview"
    if shell == "webview":
        log.warning("要用原生視窗但不行（%s），改用瀏覽器視窗", why)
    return "browser"
