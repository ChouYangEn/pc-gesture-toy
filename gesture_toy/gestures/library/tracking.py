"""每隻手的追蹤狀態（:class:`Slot`）、靜態姿勢的「停住」計時（:class:`PoseHold`）、1€ 濾波器。

偵測器之間的約定（引擎 ``engine.py`` 實作 ``ctx``）：

- ``ctx.cfg``：:class:`~.engine.EngineConfig`
- ``ctx.p(gid)``：這個手勢的參數（目錄預設＋覆寫）
- ``ctx.on(gid)``：這個手勢有沒有開
- ``ctx.emit(name, hand, conf, phase, data, t)``：送一個非 fire 的事件（start／hold／end）
- ``ctx.fire(t, name, hand, conf, data) -> bool``：要觸發；冷卻中、剛觸發過別的、沒開都會回 False。
  成功時引擎會呼叫那隻手（兩隻手）所有偵測器的 ``consumed(t)``：同一個動作不會被第二個手勢再用一次。
"""

from __future__ import annotations

import math

from .geometry import HandGeometry
from .poses import PoseClassifier


class OneEuro:
    """1€ 濾波器（Casiez et al., CHI 2012）：慢的時候多平滑（去抖動）、快的時候少平滑（不拖）。"""

    __slots__ = ("min_cutoff", "beta", "d_cutoff", "_x", "_dx", "_t")

    def __init__(self, min_cutoff: float = 1.0, beta: float = 1.0, d_cutoff: float = 1.0) -> None:
        self.min_cutoff, self.beta, self.d_cutoff = min_cutoff, beta, d_cutoff
        self.reset()

    def reset(self) -> None:
        self._x: tuple[float, float] | None = None
        self._dx = (0.0, 0.0)
        self._t = 0.0

    @staticmethod
    def _alpha(cutoff: float, dt: float) -> float:
        tau = 1.0 / (2 * math.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def __call__(self, t: float, x: tuple[float, float]) -> tuple[float, float]:
        if self._x is None or t <= self._t:
            self._x, self._t = x, t
            return x
        dt = t - self._t
        ad = self._alpha(self.d_cutoff, dt)
        dx = ((x[0] - self._x[0]) / dt, (x[1] - self._x[1]) / dt)
        self._dx = (ad * dx[0] + (1 - ad) * self._dx[0], ad * dx[1] + (1 - ad) * self._dx[1])
        speed = math.hypot(*self._dx)
        a = self._alpha(self.min_cutoff + self.beta * speed, dt)
        self._x = (a * x[0] + (1 - a) * self._x[0], a * x[1] + (1 - a) * self._x[1])
        self._t = t
        return self._x


class Slot:
    """一隻手（使用者的左手或右手）。引擎每格更新：幾何、姿勢、捏、跳動。"""

    def __init__(self, name: str) -> None:
        self.name = name
        self.classifier = PoseClassifier()
        self.reset()

    def reset(self) -> None:
        self.classifier.reset()
        self.geom: HandGeometry | None = None
        self.present = False
        self.last_seen: float | None = None
        self.gap_before = math.inf   # 這一格跟上一次看到這隻手隔了多久（引擎每格先算好）
        self.missing_since: float | None = None
        self.label: str | None = None
        self.rule_label: str | None = None
        self.conf = 0.0
        self.pinched = False
        self.teleport = False
        self.prev_raw: tuple[float, float, float] | None = None
        self.refractory_until = -math.inf
        self.last_center: tuple[float, float] | None = None
        self.score = 0.0

    def gap(self, t: float) -> float:
        return (t - self.last_seen) if self.last_seen is not None else math.inf


def dist2(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


class PoseHold:
    """一隻手的靜態姿勢：連續出現 ``confirm`` 秒＝start、停住 ``hold`` 秒＝fire、放掉＝end。

    - 短暫判不出來或判錯（< ``flicker_grace``）不算放掉；手短暫消失（< ``lost_grace``）也不算。
    - 手要大致停住（晃動 < ``pose_still`` 個手掌、大小變化 < 20%）；一直在動就從頭計時——邊走邊變的手不會誤觸。
    - 觸發過的姿勢要「放掉再做一次」才會再觸發（不會停著就一直觸發）。
    """

    names: tuple[str, ...] = ()

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.cur: str | None = None
        self.first = 0.0
        self.start = 0.0
        self.last_match = 0.0
        self.anchor: tuple[float, float] | None = None
        self.anchor_palm = 1.0
        self.started = False
        self.fired = False
        self.last_prog = -math.inf
        self.consumed: str | None = None
        self.consumed_last = 0.0
        self.conf = 0.0

    def _end(self, t: float, slot: Slot, ctx, reason: str) -> None:
        if self.cur is not None and self.started:
            ctx.emit(self.cur, slot.name, self.conf, "end", {"reason": reason, "fired": self.fired}, t)
        self.cur = None
        self.started = False
        self.fired = False

    def consumed_by_fire(self, t: float, slot: Slot, ctx, own: bool) -> None:
        cur = self.cur
        if cur is not None:
            self._end(t, slot, ctx, "fired" if own else "consumed")
        label = slot.label
        if label is not None:
            self.consumed, self.consumed_last = label, t

    def update(self, t: float, slot: Slot, ctx, suppressed: bool = False) -> None:
        cfg = ctx.cfg
        label = slot.label
        g = slot.geom
        if self.consumed is not None:
            if label == self.consumed:
                self.consumed_last = t
            elif t - self.consumed_last > cfg.flicker_grace:
                self.consumed = None
        if self.cur is not None and label != self.cur and t - self.last_match > cfg.flicker_grace:
            self._end(t, slot, ctx, "released")
        if self.cur is None:
            if label is None or label == self.consumed or not ctx.on(label):
                return
            self.cur, self.first, self.start, self.last_match = label, t, t, t
            self.anchor, self.anchor_palm = g.center, g.palm
            self.conf = slot.conf
            return
        if label != self.cur:
            return
        self.last_match = t
        self.conf = 0.8 * self.conf + 0.2 * slot.conf
        if dist2(g.center, self.anchor) > cfg.pose_still * g.palm or abs(g.palm / self.anchor_palm - 1) > 0.2 \
                or suppressed:
            # 在移動（含往鏡頭推、往後拉）：從這一格重新計時
            self.start, self.anchor, self.anchor_palm = t, g.center, g.palm
        if not self.started:
            if t - self.first < cfg.confirm:
                return
            self.started = True
            ctx.emit(self.cur, slot.name, self.conf, "start", {"progress": 0.0}, t)
        if self.fired:
            return
        hold = float(ctx.p(self.cur).get("hold", 0.6))
        el = t - self.start
        if el >= hold:
            if ctx.fire(t, self.cur, slot.name, self.conf, {"held": round(el, 3)}, owner=self):
                return  # consumed_by_fire 已經送了 end
            self.start = t  # 冷卻中／剛觸發過別的：從頭再停一次
            return
        if t - self.last_prog >= cfg.progress_interval:
            self.last_prog = t
            ctx.emit(self.cur, slot.name, self.conf, "hold", {"progress": round(el / hold, 3)}, t)

    def missing(self, t: float, slot: Slot, ctx) -> None:
        if slot.gap(t) > ctx.cfg.lost_grace:
            self.consumed = None  # 手離開畫面＝放掉了
            if self.cur is not None:
                self._end(t, slot, ctx, "lost")
