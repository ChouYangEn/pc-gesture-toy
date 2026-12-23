"""一個指示、一套顏色（v0.4.0 **P4**）：給游標旁的光圈（**P3**，原生視窗）用的那一半。

全 app 對「手現在在做什麼」只有一個答案（docs/plans/settings-redesign.md §11.2、v040-experience.md 3.7）：
關（灰、暗）／接手中（青；小字說是「選」「滑鼠」「捲」）／暫停（琥珀；暫停全部手勢多一個 ⏸）。
同一個狀態、同一個顏色出現在四個地方：

- 網頁（P4）：狀態球、收起時那條光、空中滑鼠的橫幅——``web/nav.js`` 的 ``GTIndicator.of()`` 算、part ``indicator`` 寫
  ``data-presence``，顏色是 ``web/app.css`` 的 ``--ind-*``。
- 原生（P3）：游標旁的光圈（``platform/overlay.py``）。它在 Python 裡畫，所以 Python 這邊也要有同一套顏色；
  ``tests/test_sidebar.py`` 比對這裡的 :data:`COLORS` 跟 ``app.css`` 的 ``--ind-*`` 一模一樣、光圈的 ``STYLE`` 用的也是它們、
  :func:`halo_state` 跟網頁的 ``GTIndicator.of()`` 對同一個 ``presence`` 事件說同一件事。

P3 的光圈（``platform/overlay.py`` 的 ``STYLE``）畫的顏色一定是 ``rgb(state)``：``tests/test_sidebar.py`` 比對。
光圈之外要用同一套說法的（例如之後 S-A 把 presence 接到光圈上）：``halo_state(presence_event)``（None＝不畫）、``word()``。
這支只有資料與純函式：不碰平台、不 import 別的模組。
"""

from __future__ import annotations

from typing import Any, Mapping

# 一個指示的顏色（＝web/app.css 的 --ind-<名字>）
COLORS: dict[str, str] = {
    "off": "#5b6088",      # 關：灰、暗
    "engaged": "#22d3ee",  # 接手中：青
    "paused": "#fbbf24",   # 暫停：琥珀
    "warn": "#fbbf24",     # 快出畫面了：琥珀（11.6「那條光閃琥珀色」）
    "ready": "#a3e635",    # 準備好了（可以滑了）：綠
    "blocked": "#fb7185",  # 擋住了（系統管理員的視窗、沒認出是哪根手指）：紅
}

# 光圈的狀態（platform/overlay.py 的 STATES）→ 用哪一個顏色：按著、拖曳中、「更多」環都是「接手中」的青色
HALO_COLOR: dict[str, str] = {
    "engaged": "engaged",
    "paused": "paused",
    "warn": "warn",
    "pressed": "engaged",
    "dragging": "engaged",
    "ring": "engaged",
    "blocked": "blocked",   # 系統管理員的視窗、「沒認出是哪根手指」
}

# 接手中的小字（＝web/nav.js 的 IND_WORD）
WORDS: dict[str, str] = {"nav": "選", "mouse": "滑鼠", "scroll": "捲"}
EDGES = ("left", "right", "top", "bottom")


def halo_state(presence: Mapping[str, Any] | None, locked: bool = False) -> str | None:
    """``presence`` 事件（P1：``state``、``mode``、``edge``…）→ 光圈畫哪一種；None＝不畫（關）。

    跟網頁的 ``GTIndicator.of()`` 同一套：暫停全部手勢（``locked``）＝暫停；接手中而且快出畫面了＝``warn``。
    """
    if locked:
        return "paused"
    p = presence or {}
    state = p.get("state")
    if state == "paused":
        return "paused"
    if state == "engaged":
        return "warn" if p.get("edge") in EDGES else "engaged"
    return None


def word(presence: Mapping[str, Any] | None, locked: bool = False) -> str:
    """光圈旁邊的小字：「暫停中」、「選」「滑鼠」「捲」（接手中但不知道是哪一種＝「接手中」）；關＝空字串。"""
    if locked:
        return "暫停中"
    p = presence or {}
    if p.get("state") == "paused":
        return "暫停中"
    if p.get("state") == "engaged":
        return WORDS.get(str(p.get("mode") or ""), "接手中")
    return ""


def rgb(state: str) -> tuple[int, int, int]:
    """一個指示的狀態（:data:`COLORS` 的 key）或光圈的狀態（:data:`HALO_COLOR` 的 key）→ ``(r, g, b)``。"""
    h = COLORS[HALO_COLOR.get(state, state)].lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
