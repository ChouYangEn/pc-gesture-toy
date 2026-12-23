"""收在右邊的那一條：什麼時候展開、什麼時候收起。純 Python 的狀態機（假的時鐘、假的游標就能測）。

    collapsed ──滑鼠停在螢幕右邊 dwell 秒──▶ expanded ──滑鼠離開視窗 collapse_delay 秒──▶ collapsed
        ▲                                     │  （叫出來的：等滑鼠進過視窗一次，才開始算「離開」）
        └──────── collapse()／summon() ───────┘

- 「右邊」＝主螢幕（整個螢幕，不是工作區）最右邊 ``edge_px`` 個像素，從上到下都算。
- hold（開著設定、練習場）時不會自動收起。
- 叫出來（快捷鍵、手勢、系統匣）時滑鼠可能在別處：先「釘住」，等滑鼠進過視窗一次才開始算離開，
  不然一叫出來就馬上收回去。
- ``blocked``（全螢幕遊戲、手勢暫停中；``system.py``）：碰右邊**不**展開（遊戲裡游標常常停在邊上），已經展開的照常會收。
- 收起之後游標還停在右邊（S-A：空中滑鼠推到右邊叫出、手選完一個工具、啟動器讓開——游標還定在邊上）：**先離開右邊一次**
  才會再展開（``collapse(rearm=True)``；外殼收起都這樣叫）。不然一收起 0.25 秒後又自己展開。
"""

from __future__ import annotations

from dataclasses import dataclass

from ..platform.browsers import Rect


@dataclass(frozen=True)
class EdgeConfig:
    dwell: float = 0.25          # 滑鼠停在右邊多久才展開（秒）
    collapse_delay: float = 0.8  # 滑鼠離開視窗多久才收起（秒）
    edge_px: int = 2             # 右邊幾個像素算「碰到邊」
    reveal: bool = True          # 滑鼠碰右邊要不要展開
    auto_collapse: bool = True   # 滑鼠離開要不要自動收起


def contains(r: Rect | None, p: tuple[int, int], margin: int = 0) -> bool:
    if r is None:
        return False
    x, y = p
    return r.left - margin <= x < r.right + margin and r.top - margin <= y < r.bottom + margin


class EdgeWatcher:
    def __init__(self, cfg: EdgeConfig | None = None, expanded: bool = True) -> None:
        self.cfg = cfg or EdgeConfig()
        self.state = "expanded" if expanded else "collapsed"
        self._dwell_since: float | None = None
        self._leave_since: float | None = None
        self._entered = False  # 展開之後滑鼠進過視窗沒有（叫出來的要先進來一次）
        self._rearm = False    # 收起之後游標還沒離開過右邊：碰邊不展開（S-A）

    # ------------------------------------------------------------ 外面叫的

    def summon(self) -> None:
        """快捷鍵、手勢、系統匣、點那一條：展開並釘住，直到滑鼠進來過再離開。"""
        self.state = "expanded"
        self._entered = False
        self._leave_since = None
        self._dwell_since = None
        self._rearm = False

    def collapse(self, rearm: bool = False) -> None:
        """收起。``rearm``＝游標要先離開右邊一次，碰邊才會再展開（外殼收起時：游標可能還停在邊上）。"""
        self.state = "collapsed"
        self._dwell_since = None
        self._leave_since = None
        self._rearm = rearm

    # ------------------------------------------------------------ 每一圈

    def at_edge(self, cursor: tuple[int, int], screen: Rect) -> bool:
        x, y = cursor
        return screen.right - self.cfg.edge_px <= x < screen.right + 1 and screen.top <= y < screen.bottom

    def tick(self, now: float, cursor: tuple[int, int] | None, screen: Rect, window: Rect | None,
             hold: bool = False, blocked: bool = False) -> str | None:
        """回傳 ``"expand"``／``"collapse"``／None（不用動）。``blocked``＝這時候碰邊不展開。"""
        c = self.cfg
        if cursor is None:
            return None
        if self.state == "collapsed":
            if self._rearm:
                if not self.at_edge(cursor, screen):
                    self._rearm = False  # 離開過右邊了：下次碰邊照常展開
                self._dwell_since = None
                return None
            if blocked or not c.reveal or not self.at_edge(cursor, screen):
                self._dwell_since = None
                return None
            if self._dwell_since is None:
                self._dwell_since = now
            if now - self._dwell_since >= c.dwell:
                self.state = "expanded"
                self._entered = True  # 是滑鼠叫出來的：它本來就在視窗邊上
                self._rearm = False
                self._dwell_since = None
                self._leave_since = None
                return "expand"
            return None

        # expanded
        inside = contains(window, cursor, margin=2) or self.at_edge(cursor, screen)
        if inside:
            self._entered = True
            self._leave_since = None
            return None
        if hold or not c.auto_collapse or not self._entered:
            self._leave_since = None
            return None
        if self._leave_since is None:
            self._leave_since = now
        if now - self._leave_since >= c.collapse_delay:
            self.collapse()
            return "collapse"
        return None
