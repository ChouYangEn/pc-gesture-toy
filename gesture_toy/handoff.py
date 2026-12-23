"""執行完讓開、手繼續控制：**現在這隻手在選球還是在當游標**（**S-A**）。

設計：docs/plans/v040-experience.md 第 3 節（3.4 選球 ↔ 游標、3.5 叫回來、3.7 會不會搞混）；給人看的說明在
docs/presence.md「選球 ↔ 游標（S-A）」。規則只有一條：

    **啟動器展開＝手在選球；啟動器收起＝手在控制電腦（手控電腦開著時）。**

沒有「切換模式」這個動作：這裡每一格看「啟動器展開了沒、手控電腦（空中滑鼠）開著沒、這時候能不能用手選」，
算出唯一的答案 :attr:`Handoff.role`（:data:`ROLES`）。runtime 的 ``_hands_ui``（空中滑鼠拿不拿得到手、用手選開不開）
與 presence 的 ``_context``（指示說「選」還是「滑鼠」）都只讀它，不各自再判一次。

| role | 什麼時候 | 游標 | 手 |
|---|---|---|---|
| ``""`` | 手控電腦關著、也不能用手選 | — | 只剩手勢 |
| ``nav`` | 手控電腦關著而且能用手選；或開著而且啟動器展開、能用手選 | **定住**（按著的鍵放開、待送的點取消） | 選球 |
| ``guard`` | 剛從 ``nav`` 換回游標的 :data:`GUARD` 秒（收起的那一下） | 不動 | 這段時間開始的捏、點都不算 |
| ``mouse`` | 手控電腦開著、啟動器收起（或展開但不能用手選：設定、練習場開著，``[navigation] enabled = false``） | 從**原地相對接續** | 游標 |

- 「能用手選」＝``[navigation] enabled``、沒暫停手勢、沒在錄手勢、沒有大畫面（設定、練習場、手勢盒）、不是 ``--fake-camera``
  （跟 0.3.0 的 ``nav_on`` 同一個條件，只是不再看空中滑鼠開著沒）。
- 換到 ``mouse`` 的那一刻空中滑鼠自己會從**現在的游標**接著走、帶著捏回來的那一下要先放開（``lab/air_mouse.py`` 的「接著移」；
  P2 的 ``need_open``）；這裡只管「什麼時候給它手」。
- **執行完收起**（``after_run``，:meth:`Handoff.ran`）之後 :data:`SUMMON_QUIET` 秒內，叫出啟動器的手勢（``ui.show``、``ui.toggle``、
  綁到一顆球的）不執行（``SKIP_WHY["just_hid"]``）：選球的最後一下、收手的動作不會又把它叫回來（不會連發）。
- 光圈的小字（3.7）：展開的那一刻寫「游標先停在這裡」、收起時寫「游標回來了」，各 :data:`NOTE_TIMES` 次之後不再寫（:meth:`Handoff.halo`）。

純 Python：不碰平台、不碰 runtime（runtime 每一格叫 :meth:`Handoff.step`；測試直接造）。時間都是鏡頭的時間（拍到的那一刻）。
"""

from __future__ import annotations

import math
import threading
import time
from typing import Any, Callable

ROLES = ("", "nav", "guard", "mouse")
GUARD = 0.4           # 剛收起：這麼久之內手還不是游標（開始的捏、點都不算），之後游標從原地相對接續（3.2、3.4）
SUMMON_QUIET = 1.0    # 執行完收起之後：叫出的手勢這麼久之內不執行（不會一收就又叫出來）
NOTE_SHOW = 1.2       # 光圈上「游標先停在這裡」「游標回來了」留多久（秒）
NOTE_TIMES = 2        # 各寫幾次（這個行程裡），之後就不再寫（3.7：第三次之後不再寫）
RAN_KEEP = 2.0        # ran() 之後這麼久（真實時間）之內收起才算「執行完讓開」（沒收起來的那一次不留到很久以後）
NOTES = {"yield": "游標先停在這裡", "back": "游標回來了"}
WORDS = {"nav": "選", "guard": "滑鼠", "mouse": "滑鼠"}   # = indicator.WORDS 的那幾個字（光圈跟著指示）
SUMMON_UI_OPS = ("show", "toggle")


def is_summon(action: Any) -> bool:
    """這個動作會把啟動器叫出來嗎：``ui.show``、``ui.toggle``、一顆球（``type = "menu"``：叫出並打開它）。
    手控電腦開著時，游標那隻手只有這幾種手勢會執行（3.5：比 V 向上滑、準備後向上滑）。"""
    kind = getattr(action, "type", "")
    return kind == "menu" or (kind == "ui" and getattr(action, "op", "") in SUMMON_UI_OPS)


class Handoff:
    """一個 runtime 一個。``step`` 在鏡頭執行緒（每一格一次）；``ran`` 在動作執行緒；``public``／``halo`` 任何執行緒。"""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self._lock = threading.Lock()
        self.role = ""
        self.air = False
        self.expanded = False
        self.guard_until = -math.inf
        self.quiet_until = -math.inf
        self.t = 0.0
        self.switched: tuple[str, str] | None = None   # 這一格剛換的 (之前, 之後)；沒換＝None
        self._ran: float | None = None                  # 執行完收起了（真實時間）：下一格開始算 SUMMON_QUIET
        self._note: tuple[str, float] | None = None     # 光圈上的那一句：(NOTES 的 key, 到什麼時候)
        self._notes_left = {k: NOTE_TIMES for k in NOTES}

    # ------------------------------------------------------------ 外面叫的

    def ran(self) -> None:
        """從啟動器執行成功、啟動器讓開了（``after_run`` 是收起或藏起來；``kits.KitsExt.after_action``，任何執行緒）。
        下一個看到啟動器收著的那一格開始 :data:`SUMMON_QUIET` 秒不叫出。"""
        self._ran = self.clock()

    def step(self, t: float, *, air: bool, expanded: bool, nav: bool) -> str:
        """一格：``air``＝手控電腦（空中滑鼠）開著、``expanded``＝啟動器展開、``nav``＝這時候能用手選。回傳 :attr:`role`。"""
        with self._lock:
            self.t = t
            self.air = air
            self.expanded = expanded
            if self._ran is not None:
                if self.clock() - self._ran > RAN_KEEP:
                    self._ran = None  # 沒有真的收起來（大畫面開著、收不起來）：不留到之後
                elif not expanded:
                    self._ran = None
                    self.quiet_until = t + SUMMON_QUIET
            before = self.role
            if not air:
                role = "nav" if nav else ""
                self.guard_until = -math.inf
            elif expanded and nav:
                role = "nav"
                self.guard_until = -math.inf
            else:
                if before == "nav":
                    self.guard_until = t + GUARD  # 剛收起（或大畫面打開了）：先等一下才當游標
                role = "guard" if t < self.guard_until else "mouse"
            self.role = role
            self.switched = (before, role) if role != before else None
            if air and self.switched:
                if role == "nav":
                    self._say("yield", t)
                elif before == "nav":
                    self._say("back", t)
            return role

    def summon_quiet(self, t: float) -> bool:
        """執行完收起之後的 :data:`SUMMON_QUIET` 秒內：叫出啟動器的手勢不執行。"""
        return t < self.quiet_until

    @property
    def yielded(self) -> bool:
        """空中滑鼠現在讓位中（開著、但手在選球或剛收起）：橫幅說「游標先停在這裡」，不是「暫停中」。"""
        return self.air and self.role in ("nav", "guard")

    def public(self) -> dict[str, Any]:
        return {"role": self.role, "yielded": self.yielded}

    # ------------------------------------------------------------ 光圈（system.halo_want 問）

    def _say(self, key: str, t: float) -> None:
        if self._notes_left[key] > 0:
            self._notes_left[key] -= 1
            self._note = (key, t + NOTE_SHOW)

    def halo(self, t: float | None = None) -> tuple[str, str] | None:
        """手控電腦開著、手在選球或剛收起時，光圈要畫什麼（跟一個指示同一個說法：接手中＝青、小字＝選／滑鼠；
        「游標先停在這裡」「游標回來了」各寫 :data:`NOTE_TIMES` 次）。None＝照空中滑鼠自己的樣子畫。"""
        with self._lock:
            t = self.t if t is None else t
            note = self._note if self._note is not None and t < self._note[1] else None
            if self.role in ("nav", "guard"):
                return ("engaged", NOTES[note[0]] if note else WORDS[self.role])
            if note is not None and note[0] == "back" and self.role == "mouse":
                return ("engaged", NOTES["back"])
            return None
