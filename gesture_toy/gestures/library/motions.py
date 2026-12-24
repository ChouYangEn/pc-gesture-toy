"""單手的動態手勢：武裝後的滑動／推／拉、比食指畫圈、揮手、V 手勢左右滑、捏住拖曳。

距離一律用手掌大小當尺；軌跡只看一小段時間窗，所以慢慢飄移累積不了距離。
便宜 webcam 的動態模糊與掉格（→ docs/research.md）：

- 丟幾格（< ``lost_grace``）不算手離開，回來時接著算；
- 高速移動中消失、已經走了 ``blur_ratio`` 的距離、而且最後一段速度夠快，就算數（滑動類）；
- 一格之內跳太遠（> ``teleport_speed``）＝追蹤跳到別的東西上，軌跡作廢。

每個偵測器都有 ``update``／``missing``／``consumed_by_fire``／``reset``（約定見 ``tracking.py``）。
"""

from __future__ import annotations

import math
import statistics
from collections import deque

from ..strokes import SwipeJudge, SwipeParams, Verdict, ema_weight, margins_of
from .tracking import OneEuro, Slot, dist2

SWIPES = ("motion.swipe_up", "motion.swipe_down", "motion.swipe_left", "motion.swipe_right")
_DIR = {"motion.swipe_right": (1, 0), "motion.swipe_left": (-1, 0), "motion.swipe_down": (0, 1),
        "motion.swipe_up": (0, -1)}


def _find_swipe(track, t: float, x: float, y: float, rules: list, scale: float) -> tuple[str, float] | None:
    """在軌跡裡找「``time`` 秒內走了 ``thr`` 那麼遠、而且夠直」的一段。

    ``rules``＝[(gid, 門檻距離, 時間, 主軸比例, 只要水平)]；回傳 (gid, 距離)。``scale`` 給模糊判斷打折用。
    """
    best: tuple[str, float] | None = None
    for ti, xi, yi in track:
        dt = t - ti
        dx, dy = x - xi, y - yi
        ax, ay = abs(dx), abs(dy)
        for gid, thr, tmax, axis in rules:
            if dt > tmax:
                continue
            sx, sy = _DIR[gid]
            if sx:
                if dx * sx < thr * scale or ax < axis * ay:
                    continue
                mag = ax
            else:
                if dy * sy < thr * scale or ay < axis * ax:
                    continue
                mag = ay
            if best is None or mag > best[1]:
                best = (gid, mag)
    return best


def _blur_ok(track, gid: str, thr: float, tmax: float) -> bool:
    """手在高速移動中消失：最後 ~0.1 秒的速度要跟一次完整滑動的平均速度差不多、方向一致。"""
    t1, x1, y1 = track[-1]
    ref = next((s for s in reversed(track) if t1 - s[0] >= 0.08), track[0])
    dt = t1 - ref[0]
    if dt <= 0:
        return False
    vx, vy = (x1 - ref[1]) / dt, (y1 - ref[2]) / dt
    sx, sy = _DIR[gid]
    return vx * sx + vy * sy >= thr / tmax


# ---------------------------------------------------------------- 武裝（離合器）＋滑動／推／拉

def swipe_params(ctx) -> dict[str, SwipeParams]:
    """四個滑動方向的門檻（``up``／``down``／``left``／``right`` → :class:`SwipeParams`）。"""
    return {gid[len("motion.swipe_"):]: SwipeParams.from_mapping(ctx.p(gid)) for gid in SWIPES}


def judge_for(ctx, gids: dict[str, str], palm: float, t: float, x: float, y: float) -> SwipeJudge:
    """給其他「先擺一個姿勢再滑」的偵測器用（V 手勢、手指組合…）：同一個裁判、同一套比較寬鬆的規則。

    ``gids``＝方向 → 用哪個手勢的參數（例如 ``{"left": "motion.swipe_left", …}``）。之後每一格
    ``judge.update(t, x, y, hand_margins(g))``、看不到手的第一格 ``judge.missing(t, first=True)``；
    回來的 :class:`Verdict` 的 ``direction`` 是 up／down／left／right。``_find_swipe``／``_blur_ok`` 照舊可以用（只有快的一下與模糊）。
    """
    return SwipeJudge({d: SwipeParams.from_mapping(ctx.p(gid)) for d, gid in gids.items()}, palm, t, x, y)


def hand_margins(g) -> dict[str, float]:
    """這隻手離畫面四個邊多遠（``HandGeometry`` 的 x 乘過寬高比，換回正規化座標再算）。"""
    a = g.aspect or 1.0
    return margins_of(((p[0] / a, p[1]) for p in g.pts), a)


class ClutchMotions:
    """跟舊偵測器（gestures/detector.py）同一套規則的武裝：張開手掌、停住 ``arm_hold`` 秒＝武裝，
    之後 ``arm_window`` 秒內的滑動、推、拉才算；觸發一次就解除武裝、冷卻。

    滑動算不算由 :class:`~gesture_toy.gestures.strokes.SwipeJudge` 判（偵測器也用它，練習場說的原因跟這裡一致）：
    快的一下、完整的一筆（慢一點、短一點也行）、滑出畫面、動態模糊。武裝之後手指可以放鬆（只有武裝那一刻要張開）；
    武裝時間到的那一刻還在滑的那一筆，可以滑完。有在試卻沒滑成的一筆也會用掉這次武裝（收手不會變成反方向）。

    武裝狀態也送事件（名稱 ``clutch``，不在目錄裡、不能綁）：start＝開始停住、
    hold（``data.state == "armed"``）＝武裝好了、end（``data.reason``）＝解除
    （``missed``＝滑了但沒成，``data.miss`` 是原因：too_slow／too_short／diagonal／exited_early）。"""

    names = (*SWIPES, "motion.push", "motion.pull")

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.state = "idle"
        self.hold: list[tuple[float, float, float]] = []
        self.sizes: list[float] = []
        self.palm_ref = 0.0
        self.armed_until = 0.0
        self.judge: SwipeJudge | None = None
        self.sizes_track: deque = deque()  # (t, x, y, palm)：推／拉
        self.smooth: tuple[float, float] | None = None
        self.blocked_until = -math.inf
        self.prehold = False               # 冷卻中可以先算停住（自己剛觸發過；被別的事打斷的不行，_prehold）
        self.not_open_since: float | None = None
        self.first_missing = True
        self.restart_judge = False

    def _to_idle(self, t: float, slot: Slot, ctx, reason: str, notify: bool = True, **extra) -> None:
        was = self.state
        self.state = "idle"
        self.hold.clear()
        self.sizes.clear()
        self.judge = None
        self.sizes_track.clear()
        if notify and was != "idle":
            ctx.emit("clutch", slot.name, 1.0, "end", {"reason": reason, "was": was, **extra}, t)

    def consumed_by_fire(self, t: float, slot: Slot, ctx, own: bool) -> None:
        self._to_idle(t, slot, ctx, "fired" if own else "consumed")
        self.blocked_until = t + ctx.cfg.clutch_cooldown
        self.prehold = own

    def snapshot(self, t: float, ctx) -> dict:
        snap: dict = {"state": self.state}
        if self.state == "arming" and self.hold:
            snap["progress"] = round(min(1.0, (t - self.hold[0][0]) / ctx.cfg.arm_hold), 3)
        if self.state == "armed":
            snap["remaining"] = round(max(0.0, self.armed_until - t), 3)
            if self.judge is not None:
                snap["stroke"] = self.judge.meter(t)
        return snap

    def _is_open(self, slot: Slot, ctx) -> bool:
        st = slot.classifier.states
        if not all(st[f] == "ext" for f in ("index", "middle", "ring", "pinky")):
            return False
        return st["thumb"] == "ext" if ctx.cfg.require_thumb else True

    def _finishing(self, t: float) -> bool:
        """武裝時間到了，但這一筆已經開始在滑：給它滑完（最多 stroke_time 秒）。"""
        j = self.judge
        if j is None or not j.mid_stroke:
            return False
        return t - j.anchor[0] <= max(p.stroke_time for p in j.params.values())

    def _timeout(self, t: float, slot: Slot, ctx) -> None:
        miss = self.judge.timeout_miss() if self.judge is not None else None
        extra = {"miss": miss.reason, "direction": miss.direction, **miss.data} if miss else {}
        self._to_idle(t, slot, ctx, "timeout", **extra)

    def update(self, t: float, slot: Slot, ctx) -> None:
        cfg = ctx.cfg
        g = slot.geom
        self.first_missing = True
        if self.state == "armed" and t > self.armed_until and not self._finishing(t):
            self._timeout(t, slot, ctx)
        raw = g.center
        if self.smooth is None or slot.gap_before > cfg.lost_grace or slot.teleport:
            self.smooth = raw
        else:
            a = ema_weight(cfg.smoothing, slot.gap_before)  # 照時間（不是照格數）：鏡頭掉到 15 fps 也一樣
            self.smooth = (a * raw[0] + (1 - a) * self.smooth[0], a * raw[1] + (1 - a) * self.smooth[1])
        if t < self.blocked_until:
            if self.prehold:
                self._prehold(t, slot, ctx)
            return
        if slot.teleport:
            self.sizes_track.clear()
            if self.state == "arming":
                self._start_hold(t, g)
            if self.state == "armed" and self.judge is not None:
                self.judge.restart(t, raw[0], raw[1])
            return
        if self.state in ("idle", "arming"):
            self._arming(t, slot, ctx, raw)
            return
        # armed
        if self.restart_judge and self.judge is not None:
            self.judge.restart(t, raw[0], raw[1])  # 手離開又回來：從回來的地方重新算
            self.restart_judge = False
        self.sizes_track.append((t, raw[0], raw[1], g.palm))
        horizon = ctx.p("motion.push")["time"] + 0.5
        while self.sizes_track and t - self.sizes_track[0][0] > horizon:
            self.sizes_track.popleft()
        if self.judge is not None and any(ctx.on(s) for s in SWIPES):
            v = self.judge.update(t, raw[0], raw[1], hand_margins(g))
            if v is not None:
                self._verdict(t, slot, ctx, v)
                return
        if ctx.on("motion.push") or ctx.on("motion.pull"):
            self._push_pull(t, slot, ctx, raw, g.palm)

    def _verdict(self, t: float, slot: Slot, ctx, v: Verdict) -> None:
        if v.kind == "fire":
            self._fire(t, slot, ctx, "motion.swipe_" + v.direction, {"blur": v.rule == "blur", "rule": v.rule, **v.data})
        else:
            # 有在試、沒滑成：這次武裝用掉了（手收回來的那一下不會被算成反方向）
            self._to_idle(t, slot, ctx, "missed", miss=v.reason, direction=v.direction, **v.data)

    def _fire(self, t: float, slot: Slot, ctx, gid: str, data: dict) -> None:
        if not ctx.on(gid) or not ctx.fire(t, gid, slot.name, 0.9, data, owner=self):
            # 沒開或冷卻中：這一下還是用掉了武裝（跟舊偵測器一樣，收手的反方向不會被算成另一個手勢）。
            # cooling＝有開、只是冷卻中（runtime 記一行「被略過：還在冷卻」）
            self._to_idle(t, slot, ctx, "spent", gesture=gid, cooling=ctx.on(gid))
            self.blocked_until = t + ctx.cfg.clutch_cooldown
            self.prehold = False

    def _push_pull(self, t: float, slot: Slot, ctx, raw, palm: float) -> None:
        for gid, grow in (("motion.push", True), ("motion.pull", False)):
            if not ctx.on(gid):
                continue
            p = ctx.p(gid)
            ref = None
            for s in self.sizes_track:
                if t - s[0] > p["time"]:
                    continue
                if ref is None or (s[3] < ref[3] if grow else s[3] > ref[3]):
                    ref = s
            if ref is None:
                continue
            r = palm / ref[3]
            ok = r >= p["ratio"] if grow else r <= 1.0 / p["ratio"]
            if ok and dist2((raw[0], raw[1]), (ref[1], ref[2])) <= p["max_shift"] * self.palm_ref:
                self._fire(t, slot, ctx, gid, {"ratio": round(r, 3)})
                return

    def _start_hold(self, t: float, g) -> None:
        self.hold = [(t, self.smooth[0], self.smooth[1])]
        self.sizes = [g.palm]

    def _prehold(self, t: float, slot: Slot, ctx) -> None:
        """冷卻中：不會武裝、不會觸發，但張開手掌停住的時間**先算著**（2026-12-23 擁有者：「要等好幾秒才能執行下一個動作」）。
        以前停住要等冷卻結束才開始算：同一隻手連續兩下至少 ``cooldown + arm_hold``（1.3 秒）；現在冷卻一結束、停夠了就武裝
        （約 0.8 秒）。冷卻本身不變：0.8 秒內一樣不會再觸發，收手的那一下也一樣不算（沒武裝）。
        只在**自己剛觸發過**時（``prehold``）：被別的事打斷的（捏住操作工具列，``engine.interrupt``）照舊等冷卻結束才算——
        放開之後停著看工具列的那一段不是武裝（``tests/test_nav_runtime.py``）。"""
        g = slot.geom
        if not self._is_open(slot, ctx) or slot.gap_before > ctx.cfg.lost_grace or slot.teleport:
            self.hold.clear()
            self.sizes.clear()
            return
        x, y = self.smooth
        if not self.hold:
            self._start_hold(t, g)
            return
        mx = sum(h[1] for h in self.hold) / len(self.hold)
        my = sum(h[2] for h in self.hold) / len(self.hold)
        if math.hypot(x - mx, y - my) > ctx.cfg.clutch_still * statistics.median(self.sizes):
            self._start_hold(t, g)
            return
        self.hold.append((t, x, y))
        self.sizes.append(g.palm)

    def _arming(self, t: float, slot: Slot, ctx, raw) -> None:
        cfg = ctx.cfg
        g = slot.geom
        if not self._is_open(slot, ctx):
            if self.not_open_since is None:
                self.not_open_since = t
            if self.state == "arming" and t - self.not_open_since > cfg.flicker_grace:
                self._to_idle(t, slot, ctx, "not_open")
            elif self.state == "idle" and self.hold:  # 冷卻中停住的那一段（_prehold）：手合起來就不算了
                self.hold.clear()
                self.sizes.clear()
            return
        self.not_open_since = None
        x, y = self.smooth
        if self.state == "idle":
            self.state = "arming"
            ctx.emit("clutch", slot.name, 1.0, "start", {"state": "arming"}, t)
            if not self.hold or t - self.hold[-1][0] > cfg.lost_grace:  # 冷卻中停住的那一段照算（_prehold）
                self._start_hold(t, g)
                return
        mx = sum(h[1] for h in self.hold) / len(self.hold)
        my = sum(h[2] for h in self.hold) / len(self.hold)
        if math.hypot(x - mx, y - my) > cfg.clutch_still * statistics.median(self.sizes):
            self._start_hold(t, g)  # 還在動：從這一格重新計時
            return
        self.hold.append((t, x, y))
        self.sizes.append(g.palm)
        if t - self.hold[0][0] >= cfg.arm_hold:
            self.palm_ref = statistics.median(self.sizes)
            self.state = "armed"
            self.armed_until = t + cfg.arm_window
            self.hold.clear()
            self.judge = SwipeJudge(swipe_params(ctx), self.palm_ref, t, raw[0], raw[1])
            self.restart_judge = False
            self.sizes_track = deque([(t, raw[0], raw[1], g.palm)])
            ctx.emit("clutch", slot.name, 1.0, "hold",
                     {"state": "armed", "palm": round(self.palm_ref, 4), "window": cfg.arm_window}, t)

    def missing(self, t: float, slot: Slot, ctx) -> None:
        cfg = ctx.cfg
        if self.state == "armed" and t > self.armed_until and not self._finishing(t):
            self._timeout(t, slot, ctx)
        first = self.first_missing
        self.first_missing = False
        gap = slot.gap(t)
        if self.state == "armed" and self.judge is not None and first and t >= self.blocked_until \
                and any(ctx.on(s) for s in SWIPES):
            v = self.judge.missing(t, first=True)
            if v is not None:
                self._verdict(t, slot, ctx, v)
                return
        if gap > cfg.lost_grace:
            self.smooth = None
            if self.state == "arming":
                self._to_idle(t, slot, ctx, "lost")
            elif self.state == "idle" and self.hold:  # 冷卻中停住的那一段（_prehold）：手走了就不算
                self.hold.clear()
                self.sizes.clear()
            elif self.state == "armed" and not self.restart_judge:
                # 手離開畫面：軌跡作廢，免得從旁邊再進來被當成滑動（武裝本身留到時間到）
                self.sizes_track.clear()
                v = self.judge.lost() if self.judge is not None else None
                self.restart_judge = True
                if v is not None:
                    self._verdict(t, slot, ctx, v)


# ---------------------------------------------------------------- 比食指畫圈

class Circle:
    """比食指（``pose.point``）畫一整圈：指尖軌跡的切線方向累積轉了 ``min_turn`` 度，
    而且那一段夠圓（半徑變異 < ``roundness``）、夠大（平均半徑 > ``min_radius`` 個手掌）。

    來回直線的軌跡在折返處會一次轉 180°：超過 120° 的急轉就不算圈（揮手不會變成畫圈）。
    """

    names = ("motion.circle_cw", "motion.circle_ccw")
    GRACE_OTHER = 0.3   # 認成別的姿勢多久就放棄
    GRACE_NONE = 0.5    # 判不出姿勢（快速移動時常見）多久就放棄

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.buf: deque = deque()
        self.gate_last: float | None = None
        self.palm = 0.0
        self._params: dict = {}

    def consumed_by_fire(self, t: float, slot: Slot, ctx, own: bool) -> None:
        self.reset()

    def missing(self, t: float, slot: Slot, ctx) -> None:
        if slot.gap(t) > ctx.cfg.lost_grace:
            self.reset()

    def update(self, t: float, slot: Slot, ctx) -> None:
        label = slot.label
        if label == "pose.point":
            self.gate_last = t
        elif self.gate_last is None or t - self.gate_last > (self.GRACE_NONE if label is None else self.GRACE_OTHER):
            if self.buf:
                self.reset()
            return
        if slot.teleport:
            self.buf.clear()
            return
        g = slot.geom
        self.palm = g.palm if not self.buf else 0.9 * self.palm + 0.1 * g.palm
        self._params = {gid: ctx.p(gid) for gid in self.names}
        max_time = max(p["max_time"] for p in self._params.values())
        self.buf.append((t, g.index_tip[0], g.index_tip[1]))
        while self.buf and t - self.buf[0][0] > max_time:
            self.buf.popleft()
        if len(self.buf) < 6:
            return
        hit = self._detect(t)
        if hit is None:
            return
        gid, turn, radius = hit
        data = {"turn": round(math.degrees(turn)), "radius": round(radius, 2)}
        if ctx.on(gid) and ctx.fire(t, gid, slot.name, 0.85, data, owner=self):
            return
        self.buf.clear()  # 沒開的方向：這一圈用掉了，不留著累積

    def _detect(self, t: float):
        palm = self.palm
        step = 0.15 * palm
        pts = list(self.buf)
        dec = [pts[-1]]
        for q in reversed(pts[:-1]):
            last = dec[-1]
            if math.hypot(q[1] - last[1], q[2] - last[2]) >= step:
                dec.append(q)
        if len(dec) < 6:
            return None
        turn = 0.0
        prev = None
        for i in range(1, len(dec)):
            newer, older = dec[i - 1], dec[i]
            h = math.atan2(newer[2] - older[2], newer[1] - older[1])
            if prev is not None:
                d = prev - h
                d = (d + math.pi) % (2 * math.pi) - math.pi
                if abs(d) > math.radians(120):
                    return None
                turn += d
                res = self._check(t, turn, older[0])
                if res:
                    return res
            prev = h
        return None

    def _check(self, t: float, turn: float, t_start: float):
        gid = "motion.circle_cw" if turn > 0 else "motion.circle_ccw"
        p = self._params.get(gid)
        if p is None or abs(turn) < math.radians(p["min_turn"]):
            return None
        dur = t - t_start
        if dur < p["min_time"] or dur > p["max_time"]:
            return None
        seg = [q for q in self.buf if q[0] >= t_start]
        cx = sum(q[1] for q in seg) / len(seg)
        cy = sum(q[2] for q in seg) / len(seg)
        rs = [math.hypot(q[1] - cx, q[2] - cy) for q in seg]
        mr = sum(rs) / len(rs)
        if mr < p["min_radius"] * self.palm:
            return None
        sd = math.sqrt(sum((r - mr) ** 2 for r in rs) / len(rs))
        if sd / mr > p["roundness"]:
            return None
        return gid, turn, mr / self.palm


# ---------------------------------------------------------------- 揮手

class Wave:
    """張開手掌左右來回：x 方向折返（每次至少 ``amplitude`` 個手掌）在 ``window`` 秒內達到 ``reversals`` 次，
    而且上下的範圍比左右小。"""

    names = ("motion.wave",)

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.dir = 0
        self.ext_x: float | None = None
        self.lo: float | None = None
        self.hi: float | None = None
        self.revs: deque = deque()
        self.pts: deque = deque()
        self.gate_last: float | None = None

    def consumed_by_fire(self, t: float, slot: Slot, ctx, own: bool) -> None:
        self.reset()

    def missing(self, t: float, slot: Slot, ctx) -> None:
        if slot.gap(t) > ctx.cfg.lost_grace:
            self.reset()

    @staticmethod
    def _flat(slot: Slot) -> bool:
        st = slot.classifier.states
        return all(st[f] == "ext" for f in ("index", "middle", "ring", "pinky"))

    def update(self, t: float, slot: Slot, ctx) -> None:
        if self._flat(slot):
            self.gate_last = t
        elif self.gate_last is None or t - self.gate_last > 0.3:
            if self.pts:
                self.reset()
            return
        if slot.teleport:
            self.reset()
            return
        p = ctx.p("motion.wave")
        g = slot.geom
        x, y = g.center
        amp = p["amplitude"] * g.palm
        self.pts.append((t, x, y))
        while self.pts and t - self.pts[0][0] > p["window"]:
            self.pts.popleft()
        while self.revs and t - self.revs[0][0] > p["window"]:
            self.revs.popleft()
        if self.dir == 0:
            self.lo = x if self.lo is None else min(self.lo, x)
            self.hi = x if self.hi is None else max(self.hi, x)
            if self.hi - x >= amp:
                self.dir, self.ext_x = -1, x
            elif x - self.lo >= amp:
                self.dir, self.ext_x = 1, x
            return
        if (x - self.ext_x) * self.dir > 0:
            self.ext_x = x  # 同方向繼續走：更新極值
            return
        if abs(x - self.ext_x) >= amp:
            self.revs.append((t, self.ext_x))
            self.dir, self.ext_x = -self.dir, x
            if len(self.revs) >= p["reversals"]:
                xs = [q[1] for q in self.pts]
                ys = [q[2] for q in self.pts]
                if max(ys) - min(ys) <= 0.8 * (max(xs) - min(xs)):
                    if ctx.fire(t, "motion.wave", slot.name, 0.8, {"reversals": len(self.revs)}, owner=self):
                        return
                    self.reset()


# ---------------------------------------------------------------- V 手勢左右滑

class VSwipe:
    """比 V、停住 ``hold`` 秒（不必武裝：V 本身就是開關），接著快速往左／右滑。
    滑完要再停住一次才會再算，所以把手收回來不會變成反方向。"""

    names = ("motion.v_swipe_left", "motion.v_swipe_right")
    _GID = {"motion.v_swipe_left": "motion.swipe_left", "motion.v_swipe_right": "motion.swipe_right"}

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.ready = False
        self.anchor: tuple[float, float] | None = None
        self.since = 0.0
        self.last_v = -math.inf
        self.track: deque = deque()
        self.palm_ref = 0.0
        self.first_missing = True

    def consumed_by_fire(self, t: float, slot: Slot, ctx, own: bool) -> None:
        self.reset()

    def _rules(self, ctx) -> list:
        out = []
        for gid in self.names:
            p = ctx.p(gid)
            out.append((self._GID[gid], max(p["distance"] * self.palm_ref, p["min_distance"]), p["time"],
                        p["axis_ratio"]))
        return out

    def _fire(self, t: float, slot: Slot, ctx, swipe_gid: str, data: dict) -> None:
        gid = "motion.v_swipe_left" if swipe_gid == "motion.swipe_left" else "motion.v_swipe_right"
        if ctx.on(gid) and ctx.fire(t, gid, slot.name, 0.85, data, owner=self):
            return
        self.reset()

    def update(self, t: float, slot: Slot, ctx) -> None:
        g = slot.geom
        label = slot.label
        self.first_missing = True
        if label == "pose.v_sign":
            self.last_v = t
        if slot.teleport:
            self.reset()
            return
        if not self.ready:
            if label != "pose.v_sign":
                if t - self.last_v > ctx.cfg.flicker_grace:  # 判錯一兩格不算放掉
                    self.anchor = None
                return
            hold = max(ctx.p(gid)["hold"] for gid in self.names)
            if self.anchor is None or dist2(g.center, self.anchor) > 0.3 * g.palm:
                self.anchor, self.since = g.center, t
                return
            if t - self.since >= hold:
                self.ready = True
                self.palm_ref = g.palm
                self.track = deque([(t, g.center[0], g.center[1])])
            return
        if label != "pose.v_sign" and t - self.last_v > (0.5 if label is None else 0.3):
            self.reset()
            return
        x, y = g.center
        self.track.append((t, x, y))
        horizon = max(ctx.p(gid)["time"] for gid in self.names) + 0.3
        while self.track and t - self.track[0][0] > horizon:
            self.track.popleft()
        hit = _find_swipe(self.track, t, x, y, self._rules(ctx), 1.0)
        if hit:
            self._fire(t, slot, ctx, hit[0], {"blur": False, "distance": round(hit[1] / self.palm_ref, 2)})

    def missing(self, t: float, slot: Slot, ctx) -> None:
        first = self.first_missing
        self.first_missing = False
        if self.ready and first and len(self.track) >= 2:
            t1, x1, y1 = self.track[-1]
            for gid, thr, tmax, axis in self._rules(ctx):
                ratio = ctx.p("motion.v_swipe_left" if gid == "motion.swipe_left" else "motion.v_swipe_right")[
                    "blur_ratio"]
                h = _find_swipe(self.track, t1, x1, y1, [(gid, thr, tmax, axis)], ratio)
                if h and _blur_ok(self.track, gid, thr, tmax):
                    self._fire(t, slot, ctx, gid, {"blur": True, "distance": round(h[1] / self.palm_ref, 2)})
                    return
        if slot.gap(t) > ctx.cfg.lost_grace:
            self.reset()


# ---------------------------------------------------------------- 捏住拖曳（連續）

class PinchDrag:
    """捏住 ``confirm`` 秒＝start；之後每一格 hold（指標位置與位移）；放開 ``release`` 秒或手不見＝end。

    ``data``：``x``／``y``＝捏的那一點（0～1 正規化座標，1€ 濾波過），``dx``／``dy``＝從開始到現在的位移
    （手掌單位，往右、往下為正），``distance``＝大拇指與食指指尖的距離（手掌單位）。
    """

    names = ("motion.pinch_drag",)

    def __init__(self) -> None:
        self.filter = OneEuro()
        self.reset()

    def reset(self) -> None:
        self.state = "idle"
        self.since = 0.0
        self.last_contact = 0.0
        self.origin = (0.0, 0.0)
        self.palm = 1.0
        self.pos = (0.0, 0.0)
        self.filter.reset()

    def consumed_by_fire(self, t: float, slot: Slot, ctx, own: bool) -> None:
        pass  # 連續的手勢不被別的觸發打斷

    def end(self, t: float, slot: Slot, ctx, reason: str) -> None:
        if self.state == "active":
            ctx.emit("motion.pinch_drag", slot.name, 0.9, "end", self.data(reason=reason), t)
        self.reset()

    def data(self, **extra) -> dict:
        x, y = self.pos
        d = {"x": round(x, 4), "y": round(y, 4),
             "dx": round((x - self.origin[0]) * self.aspect / self.palm, 3),
             "dy": round((y - self.origin[1]) / self.palm, 3)}
        d.update(extra)
        return d

    aspect = 4 / 3

    def update(self, t: float, slot: Slot, ctx, blocked: bool = False) -> None:
        g = slot.geom
        p = ctx.p("motion.pinch_drag")
        if blocked:
            self.end(t, slot, ctx, "two_hand")
            return
        contact = slot.pinched
        if self.state == "idle":
            if contact and slot.label == "pose.pinch":
                self.state, self.since = "pending", t
            return
        if self.state == "pending":
            if not contact:
                self.reset()
            elif t - self.since >= p["confirm"]:
                self.state = "active"
                self.aspect = g.aspect
                self.filter.min_cutoff, self.filter.beta = p["min_cutoff"], p["beta"]
                self.filter.reset()
                raw = (g.pinch_point[0] / g.aspect, g.pinch_point[1])
                self.pos = self.origin = self.filter(t, raw)
                self.palm = g.palm
                self.last_contact = t
                ctx.emit("motion.pinch_drag", slot.name, 0.9, "start", self.data(distance=round(g.pinch, 3)), t)
            return
        if contact:
            self.last_contact = t
            self.pos = self.filter(t, (g.pinch_point[0] / g.aspect, g.pinch_point[1]))
            ctx.emit("motion.pinch_drag", slot.name, 0.9, "hold", self.data(distance=round(g.pinch, 3)), t)
        elif t - self.last_contact > p["release"]:
            self.end(t, slot, ctx, "released")

    def missing(self, t: float, slot: Slot, ctx) -> None:
        if self.state != "idle" and slot.gap(t) > ctx.cfg.lost_grace:
            self.end(t, slot, ctx, "lost")
