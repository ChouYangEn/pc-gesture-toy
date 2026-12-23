"""武裝之後「這一下算不算滑動」：一個純 Python 的裁判，手勢庫與畫面用的偵測器共用。

會觸發動作的是手勢庫（``library/motions.py`` 的 ``ClutchMotions``），狀態球的動畫與練習場的「沒滑成的原因」
是 ``detector.py``；兩邊都用這一個 :class:`SwipeJudge`，所以練習場說「太慢了」的那一下，手勢庫也一定沒觸發。

四條規則（距離一律用武裝那一刻的手掌大小當尺）：

1. **快的一下**（原本的規則）：任何 ``time`` 秒內走了 ``distance`` 個手掌、夠直 → 立刻觸發（滑到一半就算）。
2. **完整的一筆**：手從停著開始動、到慢下來為止算「一筆」。整筆走了 ``stroke_distance`` 個手掌以上、
   花不到 ``stroke_time`` 秒、平均每秒 ``stroke_speed`` 個手掌以上 → 在這一筆收尾時觸發。
   慢一點、短一點的真人滑動靠這條；整筆超過 ``stroke_time`` 的（慢慢飄過去）永遠不算。
3. **滑出畫面**：一筆還在動、手（的任何一點）碰到畫面邊緣（或照最後的速度 ``EXIT_AHEAD`` 秒內就會碰到）、
   而且是往那個方向走的時候不見了（大半隻手出去了，MediaPipe 就看不到）→ 走了 ``exit_ratio`` 的
   ``stroke_distance`` 就算。往上滑最常這樣：手舉在胸前、往上滑不到兩個手掌，手指就出了畫面上緣。
4. **動態模糊**（原本的規則）：高速移動中在畫面中間消失、走了 ``blur_ratio`` 的 ``distance``、最後一段夠快。

沒滑成的原因（給練習場）：``too_slow``、``too_short``、``diagonal``、``exited_early``（手太早跑出畫面）。
武裝那一段的原因在偵測器：``too_early``（還沒解鎖就滑了）、``closed``（手掌合起來了，解鎖被取消）。

距離：手掌中心，單位是「畫面高度」（x 已經乘上寬高比）。手勢的參數名稱與 ``[gestures]`` 的欄位對照見 ``link.py``。
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field, replace
from typing import Iterable, Mapping

DIRS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}

V_REST = 0.8        # 手掌／秒：比這個慢＝停著（一筆從最後一個停著的地方算起）
END_FRAC = 0.3      # 速度掉到這一筆最快時的 3 成以下（而且慢過 V_REST 的兩倍）＝這一筆收尾
SPEED_SPAN = 0.09   # 速度用最近多長的一段算（秒）：一格一格算太抖
EDGE = 0.02         # 點離畫面邊緣多近（畫面高度）算「碰到邊」
EXIT_AHEAD = 0.12   # 照最後的速度，再幾秒就會碰到邊：也算滑出去（快速滑動時手常在碰邊前一兩格就糊掉了）
TRIED = 0.6         # 走了門檻的幾成才算「有在試」：才報沒滑成的原因，而且這次武裝用掉了（收手不會變成反方向）
PALM_CM = 9.0       # 一個「手掌」（手腕到中指根部）大約幾公分：練習場的提示說「再往上 3 公分」用
REF_FPS = 30.0      # 平滑係數（「新值佔幾成」）是照每秒 30 格訂的


def ema_weight(a: float, dt: float) -> float:
    """指數平滑的權重照時間算：「30 fps 時新值佔 ``a``」換成這一格跟上一格真的隔了 ``dt`` 秒時的權重。

    時間常數固定（不是每一格固定），所以便宜的鏡頭在暗的地方掉到 15 fps、或推論慢了跳過幾格時，
    平滑不會變得更黏（一格一格算的話，15 fps 的延遲是 30 fps 的兩倍）。30 fps 時就是原本的 ``a``。
    """
    if dt <= 0:
        return a
    return 1.0 - (1.0 - a) ** (dt * REF_FPS)


@dataclass(frozen=True)
class SwipeParams:
    """一個方向的門檻（手勢庫的參數名稱；``[gestures]`` 的名字見 ``link.SWIPE_FROM_DETECTOR``）。"""

    distance: float = 1.6          # 快的一下：time 秒內走幾個手掌
    min_distance: float = 0.12     # 距離的下限（畫面高度；手很遠很小時用）
    time: float = 0.45
    axis_ratio: float = 1.6        # 主方向要比另一個方向大幾倍
    blur_ratio: float = 0.6        # 中間消失（動態模糊）：走了 distance 的幾成就算
    stroke_distance: float = 1.6   # 完整的一筆：至少幾個手掌
    stroke_time: float = 0.45      # 而且整筆不超過幾秒
    stroke_speed: float = 3.5      # 而且平均每秒幾個手掌
    exit_ratio: float = 1.0        # 滑出畫面：走了 stroke_distance 的幾成就算

    @classmethod
    def from_mapping(cls, p: Mapping[str, float]) -> "SwipeParams":
        names = cls.__dataclass_fields__
        return cls(**{k: float(v) for k, v in p.items() if k in names})


@dataclass(frozen=True)
class Verdict:
    kind: str                # fire | miss
    direction: str = ""      # up | down | left | right
    rule: str = ""           # fire：fast | stroke | exit | blur
    reason: str = ""         # miss：too_slow | too_short | diagonal | exited_early
    data: dict = field(default_factory=dict)


def margins_of(points: Iterable[tuple[float, float]], aspect: float = 4 / 3) -> dict[str, float]:
    """一隻手（正規化座標的點）離畫面四個邊還有多遠（畫面高度；最外面那一點算，出去了是負的）。"""
    pts = list(points)
    if not pts:
        return {}
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return {"up": min(ys), "down": 1.0 - max(ys), "left": min(xs) * aspect, "right": (1.0 - max(xs)) * aspect}


def _main_axis(dx: float, dy: float) -> tuple[str, float, float]:
    """位移的主方向、主方向的距離、另一個方向的距離。"""
    if abs(dx) >= abs(dy):
        return ("right" if dx > 0 else "left"), abs(dx), abs(dy)
    return ("down" if dy > 0 else "up"), abs(dy), abs(dx)


class SwipeJudge:
    """一次武裝的滑動裁判。武裝的那一刻建立（給手掌大小與位置），之後每一格 :meth:`update`、看不到手時 :meth:`missing`。

    ``params``：方向（up／down／left／right）→ :class:`SwipeParams`。沒開的方向也要給：
    往沒開的方向滑一樣會用掉這次武裝（收手的反方向不會被算成另一個手勢）。
    """

    def __init__(self, params: Mapping[str, SwipeParams], palm: float, t: float, x: float, y: float) -> None:
        self.params = dict(params)
        self.palm = max(palm, 1e-6)
        self.horizon = max(max(p.time, p.stroke_time) for p in self.params.values()) + 0.5
        self.restart(t, x, y)

    # ------------------------------------------------------------ 狀態

    def restart(self, t: float, x: float, y: float) -> None:
        """從這一點重新開始（剛武裝、手離開又回來、追蹤跳動）。"""
        self.track: deque = deque([(t, x, y)])
        self.anchor = (t, x, y)      # 這一筆的起點：最後一個停著的地方
        self.rest_since = t          # 這一段停著從什麼時候開始（上一筆收尾或重新開始）
        self.moving = False
        self.peak = 0.0
        self.last = (t, x, y)
        self.margins: dict[str, float] = {}
        self.far = (0.0, 0.0, 0.0)  # 這一筆離起點最遠的那一下：(dx, dy, 花了幾秒)，給量表與原因

    @property
    def mid_stroke(self) -> bool:
        return self.moving

    def meter(self, t: float) -> dict:
        """練習場的即時量表：這一筆往哪、走了多遠（手掌）、要多遠、花了幾秒、現在多快。"""
        t0, x0, y0 = self.anchor
        _, x1, y1 = self.last
        d, main, _ = _main_axis(x1 - x0, y1 - y0)
        p = self.params.get(d) or next(iter(self.params.values()))
        return {"dir": d, "distance": round(main / self.palm, 2), "need": round(self._need(p), 2),
                "seconds": round(max(0.0, self.last[0] - t0) if self.moving else 0.0, 2),
                "limit": p.stroke_time, "moving": self.moving}

    # ------------------------------------------------------------ 每一格

    def update(self, t: float, x: float, y: float, margins: Mapping[str, float] | None = None) -> Verdict | None:
        """一格：手掌中心 (x, y)（畫面高度單位）、``margins``＝手離四個邊多遠（:func:`margins_of`）。"""
        self.track.append((t, x, y))
        while self.track and t - self.track[0][0] > self.horizon:
            self.track.popleft()
        self.last = (t, x, y)
        self.margins = dict(margins or {})
        hit = self._fast(t, x, y)
        if hit:
            return hit
        v, ref = self._speed(t, x, y)
        if not self.moving:
            if v >= V_REST:
                self.moving = True
                self.peak = v
                self.far = (0.0, 0.0, 0.0)
                if ref[0] >= self.rest_since:
                    # 起步那一兩格慢（還沒到 V_REST），起點會被拖著走：拿算速度的那一點當起點，起步那一段也算進去
                    self.anchor = ref
            else:
                self.anchor = (t, x, y)
                return None
        self.peak = max(self.peak, v)
        t0, x0, y0 = self.anchor
        dx, dy = x - x0, y - y0
        if math.hypot(dx, dy) > math.hypot(self.far[0], self.far[1]):
            self.far = (dx, dy, t - t0)
        if v < max(V_REST, min(END_FRAC * self.peak, 2 * V_REST)):
            verdict = self._stroke(t, dx, dy, t - t0)
            self.moving = False
            self.anchor = (t, x, y)
            self.rest_since = t
            return verdict
        return None

    def missing(self, t: float, first: bool) -> Verdict | None:
        """看不到手。``first``＝剛消失的第一格（模糊、滑出畫面在這一格判）。"""
        if not first or len(self.track) < 2:
            return None
        t1, x1, y1 = self.track[-1]
        # 滑出畫面：碰到邊（或馬上就會碰到）、而且往那個方向走
        if self.moving:
            t0, x0, y0 = self.anchor
            d, main, _ = _main_axis(x1 - x0, y1 - y0)
            if self._exiting(d):
                v = self._stroke(t1, x1 - x0, y1 - y0, t1 - t0, exit_=True)
                if v is not None and v.kind == "fire":
                    return v
        # 動態模糊（原本的規則）
        best = None
        for d, p in self.params.items():
            thr = self._thr(p)
            hit = _find_one(self.track, t1, x1, y1, d, thr * p.blur_ratio, p.time, p.axis_ratio)
            if hit is not None and _blur_ok(self.track, d, thr, p.time) and (best is None or hit > best[1]):
                best = (d, hit)
        if best:
            return Verdict("fire", best[0], "blur", data={"distance": round(best[1] / self.palm, 2)})
        return None

    def lost(self) -> Verdict | None:
        """手離開太久（> lost_grace）：這一筆作廢；有在試的話說為什麼沒成
        （往邊緣出去、而且是距離不夠＝``exited_early``：手太早跑出畫面）。"""
        verdict = None
        if self.moving and len(self.track) >= 2:
            t1, x1, y1 = self.track[-1]
            t0, x0, y0 = self.anchor
            d, _, _ = _main_axis(x1 - x0, y1 - y0)
            exiting = self._exiting(d)
            verdict = self._stroke(t1, x1 - x0, y1 - y0, t1 - t0, exit_=exiting, report_only=True)
            if verdict is not None and exiting and verdict.reason == "too_short":
                verdict = replace(verdict, reason="exited_early")
        self.moving = False
        self.track.clear()
        return verdict

    def timeout_miss(self) -> Verdict | None:
        """武裝時間到了、這一筆還沒收尾：有在試的話，說為什麼沒成。"""
        dx, dy, dt = self.far
        if not self.moving or dx == dy == 0.0:
            return None
        return self._stroke(self.last[0], dx, dy, dt, report_only=True)

    # ------------------------------------------------------------ 規則

    def _exiting(self, d: str) -> bool:
        """最後看到的那一格，手正往 d 那個邊出去：已經碰到，或照最後的速度 EXIT_AHEAD 秒內會碰到。"""
        m = self.margins.get(d)
        if m is None:
            return False
        if m <= EDGE:
            return True
        t1, x1, y1 = self.track[-1]
        ref = next((s for s in reversed(self.track) if t1 - s[0] >= SPEED_SPAN), self.track[0])
        dt = t1 - ref[0]
        if dt <= 0:
            return False
        sx, sy = DIRS[d]
        v = ((x1 - ref[1]) * sx + (y1 - ref[2]) * sy) / dt
        return v > 0 and m <= v * EXIT_AHEAD

    def _thr(self, p: SwipeParams) -> float:
        return max(p.distance * self.palm, p.min_distance)

    def _need(self, p: SwipeParams) -> float:
        """完整的一筆要走幾個手掌（含畫面高度的下限）。"""
        floor = p.min_distance * p.stroke_distance / p.distance if p.distance else 0.0
        return max(p.stroke_distance, floor / self.palm)

    def _fast(self, t: float, x: float, y: float) -> Verdict | None:
        best = None
        for d, p in self.params.items():
            hit = _find_one(self.track, t, x, y, d, self._thr(p), p.time, p.axis_ratio)
            if hit is not None and (best is None or hit > best[1]):
                best = (d, hit)
        if best:
            return Verdict("fire", best[0], "fast", data={"distance": round(best[1] / self.palm, 2)})
        return None

    def _speed(self, t: float, x: float, y: float) -> tuple[float, tuple[float, float, float]]:
        """現在的速度（手掌／秒，用最近 SPEED_SPAN 秒算）與算速度用的那一點。"""
        ref = None
        for s in reversed(self.track):
            if t - s[0] >= SPEED_SPAN:
                ref = s
                break
        if ref is None:
            ref = self.track[0]
        dt = t - ref[0]
        if dt <= 0:
            return 0.0, ref
        return math.hypot(x - ref[1], y - ref[2]) / dt / self.palm, ref

    def _data(self, d: str, main: float, dt: float) -> dict:
        p = self.params[d]
        dist = main / self.palm
        need = self._need(p)
        return {"distance": round(dist / need, 2), "palms": round(dist, 2), "need": round(need, 2),
                "seconds": round(dt, 2), "limit": round(min(p.stroke_time, dist / p.stroke_speed), 2),
                "max_time": p.stroke_time,
                "short_cm": round(max(0.0, need - dist) * PALM_CM, 1)}

    def _stroke(self, t: float, dx: float, dy: float, dt: float, exit_: bool = False,
                report_only: bool = False) -> Verdict | None:
        """一筆收尾（或滑出畫面）：照完整一筆的規則判；沒成的話（有在試）回原因。"""
        d, main, other = _main_axis(dx, dy)
        p = self.params.get(d)
        if p is None:
            return None
        need = self._need(p) * self.palm
        dist = main / self.palm
        if main < TRIED * need * (p.exit_ratio if exit_ else 1.0):
            return None
        straight = main >= p.axis_ratio * other
        long_enough = main >= need * (p.exit_ratio if exit_ else 1.0)
        fast_enough = dt <= p.stroke_time and (dt <= 0 or dist / dt >= p.stroke_speed)
        if straight and long_enough and fast_enough and not report_only:
            return Verdict("fire", d, "exit" if exit_ else "stroke",
                           data={"distance": round(dist, 2), "seconds": round(dt, 2)})
        if exit_ and not report_only:
            return None  # 滑出畫面但不夠：等 lost() 說原因（手也可能馬上回來）
        if not straight:
            reason = "diagonal"
        elif not long_enough:
            reason = "too_short"
        elif not fast_enough:
            reason = "too_slow"
        else:
            return None
        return Verdict("miss", d, reason=reason, data=self._data(d, main, dt))


def _find_one(track, t: float, x: float, y: float, d: str, thr: float, tmax: float, axis: float) -> float | None:
    """軌跡裡有沒有一段「tmax 秒內往 d 走了 thr、夠直」；回傳最遠的那段距離。"""
    sx, sy = DIRS[d]
    best = None
    for ti, xi, yi in track:
        if t - ti > tmax:
            continue
        dx, dy = x - xi, y - yi
        if sx:
            if dx * sx < thr or abs(dx) < axis * abs(dy):
                continue
            mag = abs(dx)
        else:
            if dy * sy < thr or abs(dy) < axis * abs(dx):
                continue
            mag = abs(dy)
        if best is None or mag > best:
            best = mag
    return best


def _blur_ok(track, d: str, thr: float, tmax: float) -> bool:
    """手在高速移動中消失：最後 ~0.1 秒的速度要跟一次完整滑動的平均速度差不多、方向一致。"""
    t1, x1, y1 = track[-1]
    ref = next((s for s in reversed(track) if t1 - s[0] >= 0.08), track[0])
    dt = t1 - ref[0]
    if dt <= 0:
        return False
    vx, vy = (x1 - ref[1]) / dt, (y1 - ref[2]) / dt
    sx, sy = DIRS[d]
    return vx * sx + vy * sy >= thr / tmax
