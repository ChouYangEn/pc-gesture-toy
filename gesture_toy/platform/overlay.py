"""游標旁的光圈：空中滑鼠的狀態、「更多」環（**P3** 負責 Windows 的實作；P0 只放了介面）。

設計：docs/plans/v040-experience.md 第 10 節第 2 條（分層、穿透、置頂、DPI；不擋點擊的小視窗）、9.3（「更多」環畫在它上面）。
約定：docs/plans/v040-contract.md「P3」。

座標是**實體像素**（跟 ``platform.cursor_pos()`` 一樣）。這一層只畫，不決定任何事：狀態從空中滑鼠（P2）、手的狀態（P1）來。

- Windows：P3 在這支加一個分層、滑鼠穿透、置頂、不拿焦點的小視窗（``for_platform`` 回傳它）。
- 其他系統、測試、``--dry-run``：:class:`RecordingOverlay` 只記下狀態的順序（``calls``），什麼都不畫。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Sequence

STATES = ("engaged", "paused", "warn", "pressed", "dragging", "ring", "blocked")
RING_SLOTS = ("up", "right", "down", "left", "up_left", "up_right", "down_left", "down_right")


class Overlay(ABC):
    name = "abstract"

    @abstractmethod
    def show(self, x: int, y: int, state: str, label: str = "") -> None:
        """在 (x, y) 畫光圈；``state`` 是 :data:`STATES` 之一，``label`` 是旁邊的小字（「Ctrl」「沒認出是哪根手指」）。"""

    @abstractmethod
    def ring(self, slots: dict[str, str] | None, selected: str | None = None) -> None:
        """「更多」環：``{格子: 字}``（格子是 :data:`RING_SLOTS`）；None＝收起環。"""

    @abstractmethod
    def hide(self) -> None: ...

    def close(self) -> None:
        self.hide()


class NullOverlay(Overlay):
    """還沒有實作的平台：什麼都不做。"""

    name = "none"

    def show(self, x: int, y: int, state: str, label: str = "") -> None:
        pass

    def ring(self, slots: dict[str, str] | None, selected: str | None = None) -> None:
        pass

    def hide(self) -> None:
        pass


class RecordingOverlay(Overlay):
    """dry-run：只記下來（測試斷言狀態的順序）。``calls`` 最多留最近 ``keep`` 筆。"""

    name = "dry-run"

    def __init__(self, keep: int = 500) -> None:
        self.calls: list[tuple] = []
        self.keep = keep

    def _log(self, *call) -> None:
        self.calls.append(call)
        if len(self.calls) > self.keep:
            del self.calls[: len(self.calls) - self.keep]

    def show(self, x: int, y: int, state: str, label: str = "") -> None:
        if state not in STATES:
            raise ValueError(f"不認得的光圈狀態：{state}")
        self._log("show", int(x), int(y), state, label)

    def ring(self, slots: dict[str, str] | None, selected: str | None = None) -> None:
        if slots is not None and set(slots) - set(RING_SLOTS):
            raise ValueError(f"不認得的格子：{sorted(set(slots) - set(RING_SLOTS))}")
        self._log("ring", dict(slots) if slots is not None else None, selected)

    def hide(self) -> None:
        self._log("hide")

    def states(self) -> Sequence[str]:
        return [c[3] for c in self.calls if c[0] == "show"]


def for_platform(platform) -> Overlay:
    """這個平台的光圈：dry-run 只記錄；其他（含 Windows，直到 P3 做好）什麼都不畫。"""
    if getattr(platform, "dry_run", True):
        return RecordingOverlay()
    return NullOverlay()
