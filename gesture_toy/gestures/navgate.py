"""哪一次捏可以拿去操作工具列（``gestures/navigator.py``）：只有「故意的捏」，不是滑動途中手指剛好靠在一起。

純 Python、不碰鏡頭；``runtime.py`` 每一格先過這裡，再把（可能改過的）每隻手的樣子交給 :class:`Navigator`。

為什麼要有這一層（擁有者：「練習場有上滑 ✓，但選單沒出來」）：真人往上滑的時候手指會放鬆、拇指會往食指靠，
鏡頭在動態模糊裡也常把指尖估在一起——拇指尖到食指尖的距離掉到「捏住」的門檻以下幾格。工具列導覽把那幾格當成一次捏，
那隻手就變成「正在導覽」：放開後 0.3 秒內的手勢不執行（剛滑完的上滑就這樣被吃掉），展開的時候還會「選」、「進入」，
順便把武裝作廢。練習場裡導覽是關的，所以那裡一直看得到 ✓。

規則（一隻手、一次捏；放開或手不見了才重來）：

- **開始捏的那一刻手正在動**（手掌中心 ``ONSET_SPEED`` 個手掌／秒以上）＝滑動途中，不是捏。
- **剛觸發過手勢、剛滑完一筆**（``after_fire`` 秒內）的手開始捏＝收手時手指放鬆，不是捏。
- **捏住的頭 ``START_HOLD`` 秒是試用期**：手掌中心要停在 ``START_STILL`` 個手掌以內、也不能快過 ``ONSET_SPEED``
  （試用期裡放開的那一刻也一樣）。動得比這多＝邊滑邊捏，不是捏。
  試用期裡導覽照常算，但事件先扣著（:meth:`PinchGate.pending`），過了才送給網頁、才把武裝作廢；
  試用期裡放開（停著的快速捏一下）＝故意的，扣著的事件馬上送出去，「捏一下就進入」不會變慢。
- 不算的捏：這次捏到放開為止，導覽都看不到它在捏（``pinching=False``），導覽那一次作廢、不算「剛操作過」。
- 手不見了：試用期裡不見超過 ``LOST_GRACE``＝不是故意的；**已經算數的捏**跟導覽一樣留 ``presence.DRAG_GRACE`` 秒
  （選到一半追蹤閃了，回來還捏著＝同一次捏，不用重新過試用期；數字只在 ``gestures/presence.py``）。

只管「捏」：食指模式（``pointer``）、空中滑鼠不經過這裡。
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field, replace
from typing import Mapping

from .presence import DRAG_GRACE, LOST_GRACE

START_HOLD = 0.15    # 捏住要先穩住多久才算導覽（秒）
START_STILL = 0.25   # 試用期裡手掌中心最多動幾個手掌
ONSET_SPEED = 1.5    # 開始捏的那一刻，手掌中心快過這個（手掌／秒）＝滑動途中
SPEED_SPAN = 0.1     # 速度用最近多長的一段算（秒）
AFTER_FIRE = 0.5     # 這隻手剛觸發過手勢：這麼久之內開始的捏不算


@dataclass
class _Hand:
    track: deque = field(default_factory=lambda: deque(maxlen=12))  # (t, x, y, 手掌)：最近的手掌中心
    onset: float | None = None      # 這次捏從什麼時候開始（None＝沒在捏）
    origin: tuple[float, float] = (0.0, 0.0)
    palm: float = 1.0
    settled: bool = False           # 試用期過了：是故意的捏
    spoiled: str = ""               # 不算的原因（moving｜after_fire｜moved｜lost｜gesture）；放開才清掉
    missing_since: float | None = None


class PinchGate:
    def __init__(self, hold: float = START_HOLD, still: float = START_STILL, onset_speed: float = ONSET_SPEED,
                 after_fire: float = AFTER_FIRE) -> None:
        self.hold = hold
        self.still = still
        self.onset_speed = onset_speed
        self.after_fire = after_fire
        self.hands: dict[str, _Hand] = {}
        self.fired_until: dict[str, float] = {}
        self.spoiled_now: dict[str, str] = {}   # 這一格剛被判「不算」的手 → 原因

    # ------------------------------------------------------------ 對外

    def reset(self) -> None:
        self.hands.clear()
        self.spoiled_now = {}

    def pending(self, hand: str | None) -> bool:
        """這隻手正在捏、還在試用期（導覽的事件要先扣著）。"""
        h = self.hands.get(hand or "")
        return h is not None and h.onset is not None and not h.settled and not h.spoiled

    def settled(self, hand: str | None) -> bool:
        h = self.hands.get(hand or "")
        return h is not None and h.onset is not None and h.settled and not h.spoiled

    def spoil(self, hand: str | None, reason: str) -> bool:
        """外面（runtime）判定這次捏不是故意的（例如這隻手剛滑成一個手勢）：到放開為止都不給導覽。"""
        h = self.hands.get(hand or "")
        if h is None or h.onset is None or h.spoiled or h.settled:
            return False
        h.spoiled = reason
        self.spoiled_now[hand] = reason
        return True

    def fired(self, hand: str | None, t: float) -> bool:
        """這隻手剛觸發了一個手勢（或剛滑完一筆沒滑成）：接下來 ``after_fire`` 秒內開始的捏不算（收手時手指放鬆），
        還在試用期的那一次也不算。回傳 True＝這一下把進行中的捏判成不算（runtime 要把導覽那一次作廢）。"""
        if not hand:
            return False
        self.fired_until[hand] = t + self.after_fire
        return self.spoil(hand, "after_fire")

    def update(self, t: float, samples: Mapping, palms: Mapping[str, tuple[tuple[float, float], float]]) -> dict:
        """一格：``samples``（navigator 的 HandSample）、``palms``（每隻手的手掌中心＋手掌大小，畫面高度單位）。
        回傳給導覽用的樣子：不算的捏改成 ``pinching=False``。這一格剛被判不算的手在 :attr:`spoiled_now`。"""
        self.spoiled_now = {}
        out = dict(samples)
        for name in set(self.hands) | set(samples):
            h = self.hands.setdefault(name, _Hand())
            smp = samples.get(name)
            if smp is None:
                self._missing(t, name, h)
                continue
            h.missing_since = None
            center, palm = palms.get(name, ((0.0, 0.0), 0.0))
            palm = max(palm, 1e-4)
            h.track.append((t, center[0], center[1], palm))
            if not smp.pinching:
                if self.pending(name) and self._speed(h, t) > self.onset_speed:
                    self._spoil(name, h, "moving")  # 試用期裡放開、手卻正在動：滑動途中的一下，不是「捏一下」
                self._release(h)
                continue
            if h.onset is None:
                self._begin(t, name, h, center, palm)
            elif not h.settled and not h.spoiled:
                moved = math.hypot(center[0] - h.origin[0], center[1] - h.origin[1]) / h.palm
                if moved > self.still:
                    self._spoil(name, h, "moved")
                elif self._speed(h, t) > self.onset_speed:
                    self._spoil(name, h, "moving")
                elif t - h.onset >= self.hold:
                    h.settled = True
            if h.spoiled:
                out[name] = replace(smp, pinching=False)
        return out

    # ------------------------------------------------------------ 內部

    def _begin(self, t: float, name: str, h: _Hand, center, palm: float) -> None:
        h.onset, h.origin, h.palm, h.settled, h.spoiled = t, center, palm, False, ""
        if t < self.fired_until.get(name, -math.inf):
            self._spoil(name, h, "after_fire")
        elif self._speed(h, t) > self.onset_speed:
            self._spoil(name, h, "moving")

    def _speed(self, h: _Hand, t: float) -> float:
        """最近 ``SPEED_SPAN`` 秒手掌中心走多快（手掌／秒）。"""
        _, x1, y1, palm = h.track[-1]
        ref = None
        for p in reversed(h.track):
            ref = p
            if t - p[0] >= SPEED_SPAN:
                break
        if ref is None or ref[0] >= t:
            return 0.0
        return math.hypot(x1 - ref[1], y1 - ref[2]) / (t - ref[0]) / max(palm, 1e-4)

    def _spoil(self, name: str, h: _Hand, reason: str) -> None:
        h.spoiled = reason
        self.spoiled_now[name] = reason

    def _release(self, h: _Hand) -> None:
        h.onset = None
        h.settled = False
        h.spoiled = ""

    def _missing(self, t: float, name: str, h: _Hand) -> None:
        if h.missing_since is None:
            h.missing_since = t
            h.track.clear()  # 回來的時候從新的位置算速度
        if t - h.missing_since <= (DRAG_GRACE if h.settled and not h.spoiled else LOST_GRACE):
            return  # 已經算數的捏：跟導覽一樣等它回來（拖曳寬限）
        if self.pending(name):
            self._spoil(name, h, "lost")  # 還在試用期就不見了：不是故意的捏（導覽那一次作廢）
        self._release(h)
