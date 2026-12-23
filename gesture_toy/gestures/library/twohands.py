"""雙手手勢：兩手同一個姿勢停住（雙手張開＝停止一切、雙手握拳），兩手捏住拉開／靠近（縮放）。

``hand`` 一律是 ``both``。觸發時兩隻手都算「用掉了」：單手的姿勢不會跟著再觸發一次。
兩手都比著同一個姿勢、而且對應的雙手手勢有開時，單手那個姿勢暫停計時（引擎的 ``suppressed``）。
"""

from __future__ import annotations

import math

from .tracking import Slot, dist2

TWO_HOLDS = {"two.both_open": "pose.open_palm", "two.both_fists": "pose.fist"}
ZOOM = ("two.zoom", "two.spread", "two.together")


class TwoHold:
    """兩手都是 ``pose``、都大致停住 ``hold`` 秒＝fire。中間任一手判錯／消失超過寬限就重來。"""

    def __init__(self, gid: str) -> None:
        self.gid = gid
        self.pose = TWO_HOLDS[gid]
        self.names = (gid,)
        self.reset()

    def reset(self) -> None:
        self.active = False
        self.first = 0.0
        self.start = 0.0
        self.last_match = 0.0
        self.anchors: tuple | None = None
        self.started = False
        self.fired = False
        self.last_prog = -math.inf
        self.consumed = False

    def _end(self, t: float, ctx, reason: str) -> None:
        if self.active and self.started:
            ctx.emit(self.gid, "both", 0.9, "end", {"reason": reason, "fired": self.fired}, t)
        self.active = self.started = self.fired = False

    def consumed_by_fire(self, t: float, ctx, own: bool) -> None:
        if self.active:
            self._end(t, ctx, "fired" if own else "consumed")
        self.consumed = True

    def update(self, t: float, left: Slot, right: Slot, ctx) -> None:
        cfg = ctx.cfg
        both = left.present and right.present
        match = both and left.label == self.pose and right.label == self.pose
        if self.consumed:
            if not match and t - self.last_match > cfg.flicker_grace:
                self.consumed = False
            else:
                if match:
                    self.last_match = t
                return
        if not match:
            if self.active and t - self.last_match > max(cfg.flicker_grace, cfg.lost_grace if not both else 0):
                self._end(t, ctx, "released")
            return
        centers = (left.geom.center, right.geom.center)
        if not self.active:
            self.active = True
            self.first = self.start = self.last_match = t
            self.anchors = centers
            return
        self.last_match = t
        tol = cfg.pose_still
        if dist2(centers[0], self.anchors[0]) > tol * left.geom.palm or \
                dist2(centers[1], self.anchors[1]) > tol * right.geom.palm:
            self.start, self.anchors = t, centers
        if not self.started:
            if t - self.first < cfg.confirm:
                return
            self.started = True
            ctx.emit(self.gid, "both", 0.9, "start", {"progress": 0.0}, t)
        if self.fired:
            return
        hold = ctx.p(self.gid)["hold"]
        el = t - self.start
        if el >= hold:
            if ctx.fire(t, self.gid, "both", 0.9, {"held": round(el, 3)}, owner=self, hands=("left", "right")):
                return
            self.start = t
            return
        if t - self.last_prog >= cfg.progress_interval:
            self.last_prog = t
            ctx.emit(self.gid, "both", 0.9, "hold", {"progress": round(el / hold, 3)}, t)


class Zoom:
    """兩手都捏住 ``confirm`` 秒＝two.zoom start；之後每格 hold（``ratio``＝現在兩手距離 ÷ 開始時）；
    比例超過 ``two.spread.ratio``（而且多了 ``min_change`` 個手掌）觸發一次 two.spread，
    低於 ``two.together.ratio`` 觸發一次 two.together；任一手放開 ``release`` 秒或消失＝end。"""

    names = ZOOM

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.state = "idle"
        self.since = 0.0
        self.d0 = 1.0
        self.palm = 1.0
        self.last_both = 0.0
        self.fired = False
        self.ratio = 1.0

    @property
    def active(self) -> bool:
        return self.state == "active"

    def consumed_by_fire(self, t: float, ctx, own: bool) -> None:
        pass  # 連續的：只有自己 fire 過（fired）不會再 fire，追蹤照常

    def _end(self, t: float, ctx, reason: str) -> None:
        if self.state == "active" and ctx.on("two.zoom"):
            ctx.emit("two.zoom", "both", 0.9, "end", {"ratio": round(self.ratio, 3), "reason": reason}, t)
        self.reset()

    def update(self, t: float, left: Slot, right: Slot, ctx) -> None:
        both = left.present and right.present
        ok = both and left.pinched and right.pinched
        if self.state == "idle":
            if ok and left.label == "pose.pinch" and right.label == "pose.pinch":
                self.state, self.since = "pending", t
            return
        if self.state == "pending":
            if not ok:
                self.reset()
            elif t - self.since >= ctx.p("two.zoom")["confirm"]:
                self.state = "active"
                self.d0 = max(dist2(left.geom.pinch_point, right.geom.pinch_point), 1e-6)
                self.palm = (left.geom.palm + right.geom.palm) / 2
                self.last_both = t
                self.ratio = 1.0
                if ctx.on("two.zoom"):
                    ctx.emit("two.zoom", "both", 0.9, "start", {"ratio": 1.0}, t)
            return
        if not ok:
            gone = not both and (left.gap(t) > ctx.cfg.lost_grace or right.gap(t) > ctx.cfg.lost_grace)
            if gone or t - self.last_both > ctx.p("two.zoom")["release"]:
                self._end(t, ctx, "lost" if gone else "released")
            return
        self.last_both = t
        d = dist2(left.geom.pinch_point, right.geom.pinch_point)
        self.ratio = d / self.d0
        change = (d - self.d0) / self.palm
        if ctx.on("two.zoom"):
            ctx.emit("two.zoom", "both", 0.9, "hold", {"ratio": round(self.ratio, 3), "change": round(change, 3)}, t)
        if self.fired:
            return
        ps, pt = ctx.p("two.spread"), ctx.p("two.together")
        gid = None
        if self.ratio >= ps["ratio"] and change >= ps["min_change"]:
            gid = "two.spread"
        elif self.ratio <= pt["ratio"] and -change >= pt["min_change"]:
            gid = "two.together"
        if gid and ctx.on(gid):
            if ctx.fire(t, gid, "both", 0.85, {"ratio": round(self.ratio, 3)}, owner=self, hands=("left", "right")):
                self.fired = True
