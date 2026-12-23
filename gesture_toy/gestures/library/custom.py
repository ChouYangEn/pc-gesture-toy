"""使用者自己錄的手勢：靜態姿勢（最近鄰＋拒絕門檻）與動態動作（DTW＋學出來的門檻），存成 JSON。

**資料只留在本機，定義檔裡只有從 21 個點算出來的數字，從來沒有影像。**

靜態姿勢
    每一次錄製（約 1 秒）的每一格算一個特徵向量（:meth:`HandGeometry.canonical`：轉到手掌座標、
    除以手掌大小、加上關節角度），平均成這一次的樣本。辨識＝跟樣本的距離（最近兩個的平均），
    門檻從樣本自己的分散程度算（留一法的最近鄰距離、每一次錄製裡各格的抖動），再夾在上下限之間。
    存檔前檢查：跟內建姿勢、其他自訂姿勢太像就拒絕，並說是跟哪一個。

動態動作
    從「停住 → 開始動 → 再停住」切出一段（:class:`Segmenter`，執行時與錄製時是同一段程式），
    手掌中心的軌跡相對起點、除以手掌大小，再加上五根手指的伸直程度（權重減半），
    依弧長重新取樣成 :data:`TRAJ_LEN` 點，用 DTW 比。門檻同樣從示範之間的距離學。
    另外比時間長短、走的路長：慢慢飄、太短的晃動都不會進到 DTW。
"""

from __future__ import annotations

import json
import math
import os
import re
import secrets
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Sequence

from .catalog import CUSTOM_MOTION_PARAMS, CUSTOM_POSE_PARAMS, GestureSpec
from .geometry import FEATURE_DIM, FINGER_NAMES, HandGeometry

SCHEMA_VERSION = 1      # 檔案格式
FEATURE_VERSION = 1     # 特徵向量的定義（canonical()、軌跡）；改了就要重錄
TRAJ_LEN = 32
TRAJ_DIM = 2 + 2 + 5    # x, y（手掌單位）＋切線方向＋五根手指伸直程度
POS_W = 0.5
TANGENT_W = 1.0
MOTION_THR_K, MOTION_THR_B = 1.5, 0.12
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")

POSE_THR_MIN, POSE_THR_MAX = 0.10, 0.32
MOTION_THR_MIN, MOTION_THR_MAX = 0.30, 1.10


class CustomError(ValueError):
    pass


def new_id() -> str:
    return "c" + secrets.token_hex(4)


def check_id(gid: str) -> str:
    if not isinstance(gid, str) or not ID_RE.match(gid):
        raise CustomError(f"自訂手勢的 id 只能用小寫英數字、- 和 _（1～32 個字）：{gid!r}")
    return gid


# ---------------------------------------------------------------- 定義

@dataclass
class CustomGesture:
    id: str
    name: str
    kind: str                       # "pose" | "motion"
    samples: list                   # pose：特徵向量；motion：攤平的軌跡（TRAJ_LEN × TRAJ_DIM）
    threshold: float
    params: dict = field(default_factory=dict)
    created: str = ""
    meta: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        check_id(self.id)
        if self.kind not in ("pose", "motion"):
            raise CustomError(f"不認得的種類 {self.kind!r}（只有 pose、motion）")
        dim = FEATURE_DIM if self.kind == "pose" else TRAJ_LEN * TRAJ_DIM
        if not self.samples or any(len(s) != dim for s in self.samples):
            raise CustomError(f"樣本的長度不對（{self.kind} 要 {dim} 個數字）")
        if not self.created:
            self.created = datetime.now(timezone.utc).isoformat(timespec="seconds")

    @property
    def gesture_id(self) -> str:
        return f"custom.{self.id}"

    def spec(self) -> GestureSpec:
        n = len(self.samples)
        if self.kind == "pose":
            how = f"你錄的姿勢（{n} 次）：做出同樣的手型，停住 {self.params.get('hold', 0.6)} 秒"
            gate = ""
        else:
            start = "張開手掌停住（武裝）" if self.params.get("start") == "clutch" else "手先停住一下"
            how = f"你錄的動作（{n} 次）：{start}，然後做一樣的動作"
            gate = "pose.open_palm" if self.params.get("start") == "clutch" else ""
        return GestureSpec(self.gesture_id, self.name, how, "custom", params=dict(self.params),
                           clutch=self.params.get("start") == "clutch", gate=gate, risk="medium",
                           risk_note="準不準看錄的品質：多換幾個角度、距離錄", uses="自訂")

    def to_json(self) -> dict:
        return {
            "schema": SCHEMA_VERSION, "feature_version": FEATURE_VERSION, "kind": self.kind, "id": self.id,
            "name": self.name, "created": self.created, "threshold": round(self.threshold, 5),
            "params": self.params, "meta": self.meta,
            "samples": [[round(v, 5) for v in s] for s in self.samples],
        }

    @classmethod
    def from_json(cls, data: dict) -> "CustomGesture":
        if not isinstance(data, dict):
            raise CustomError("定義檔的內容要是一個 JSON 物件")
        schema = data.get("schema")
        if not isinstance(schema, int) or isinstance(schema, bool):
            raise CustomError("定義檔少了 schema 版本號")
        if schema > SCHEMA_VERSION:
            raise CustomError(f"這個定義檔是比較新的版本存的（schema {schema}，這一版只認得到 {SCHEMA_VERSION}）")
        if schema < 1:
            raise CustomError(f"不支援的 schema 版本 {schema}")
        if data.get("feature_version") != FEATURE_VERSION:
            raise CustomError("特徵的算法改過了，這個手勢要重錄一次")
        try:
            return cls(id=data["id"], name=str(data["name"]), kind=data["kind"],
                       samples=[[float(v) for v in s] for s in data["samples"]],
                       threshold=float(data["threshold"]), params=dict(data.get("params") or {}),
                       created=str(data.get("created") or ""), meta=dict(data.get("meta") or {}))
        except (KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, CustomError):
                raise
            raise CustomError(f"定義檔的欄位不對：{exc}") from exc


# ---------------------------------------------------------------- 距離

def vec_distance(a: Sequence[float], b: Sequence[float]) -> float:
    """特徵向量的距離（RMS，約略是手掌單位）。"""
    s = 0.0
    for x, y in zip(a, b):
        d = x - y
        s += d * d
    return math.sqrt(s / len(a))


def mean_vec(vs: Sequence[Sequence[float]]) -> list[float]:
    n = len(vs)
    return [sum(col) / n for col in zip(*vs)]


def _nearest2(d: list[float]) -> float:
    d = sorted(d)
    return (d[0] + d[1]) / 2 if len(d) >= 2 else d[0]


class PoseModel:
    def __init__(self, g: CustomGesture) -> None:
        self.g = g
        self.samples = [list(s) for s in g.samples]
        self.threshold = g.threshold

    def distance(self, v: Sequence[float]) -> float:
        return _nearest2([vec_distance(v, s) for s in self.samples])

    def accepts(self, v: Sequence[float]) -> bool:
        return self.distance(v) <= self.threshold


def pose_threshold(sample_frames: Sequence[Sequence[Sequence[float]]]) -> tuple[list[list[float]], float, dict]:
    """從每一次錄製的各格特徵算出 (樣本, 門檻, 統計)。"""
    means = [mean_vec(fr) for fr in sample_frames]
    within = sorted(vec_distance(f, m) for fr, m in zip(sample_frames, means) for f in fr)
    w90 = within[int(0.9 * (len(within) - 1))] if within else 0.0
    loo = []
    for i, m in enumerate(means):
        others = [vec_distance(m, o) for j, o in enumerate(means) if j != i]
        if others:
            loo.append(_nearest2(others))
    spread = max(loo) if loo else 0.0
    thr = 1.6 * spread + 1.5 * w90 + 0.03
    thr = min(POSE_THR_MAX, max(POSE_THR_MIN, thr))
    return means, thr, {"within_p90": round(w90, 4), "loo_max": round(spread, 4)}


# ---------------------------------------------------------------- 動作：切段、軌跡、DTW

@dataclass
class Segment:
    points: list            # (t, x, y, ext5 tuple)
    palm: float
    rest_label: str | None  # 開始動之前停住時比的姿勢
    rest_dur: float         # 開始動之前停了多久
    reason: str = "still"   # still | lost | too_long
    rest_label_dur: float = 0.0  # 那個姿勢比了多久（「先武裝」要張開手掌停滿 arm_hold）

    @property
    def duration(self) -> float:
        return self.points[-1][0] - self.points[0][0] if self.points else 0.0

    @property
    def path(self) -> float:
        """走過的路長（手掌單位）。"""
        s = 0.0
        for a, b in zip(self.points, self.points[1:]):
            s += math.hypot(b[1] - a[1], b[2] - a[2])
        return s / self.palm


class Segmenter:
    """「停住 → 動 → 再停住」切出一段動作（自訂動作的辨識與錄製共用）。

    - 停住：手掌中心在 ``rest_tol`` 個手掌內待滿 ``rest_time`` 秒 → ready
    - 離開停住的位置超過 ``start_tol`` 個手掌 → 開始錄這一段（含停住的那一點）
    - 再停住 ``end_still`` 秒、手消失超過 ``lost_grace``、或超過 ``max_dur`` 秒 → 結束
    """

    def __init__(self, rest_time: float = 0.4, rest_tol: float = 0.25, start_tol: float = 0.4,
                 end_still: float = 0.25, max_dur: float = 4.0, lost_grace: float = 0.25) -> None:
        self.rest_time, self.rest_tol, self.start_tol = rest_time, rest_tol, start_tol
        self.end_still, self.max_dur, self.lost_grace = end_still, max_dur, lost_grace
        self.reset()

    def reset(self) -> None:
        self.state = "idle"        # idle | ready | moving
        self.anchor: tuple | None = None
        self.rest_start = 0.0
        self.rest_label: str | None = None
        self.label_since = 0.0
        self.rest_label_dur = 0.0
        self.rest_point: tuple | None = None
        self.rest_dur = 0.0
        self.points: list = []
        self.end_anchor: tuple | None = None
        self.end_since = 0.0
        self.palm = 1.0
        self.last_seen: float | None = None

    def _finish(self, reason: str) -> Segment | None:
        pts = self.points
        seg = Segment(pts, self.palm, self.rest_label, self.rest_dur, reason, self.rest_label_dur) \
            if len(pts) >= 2 else None
        last = pts[-1] if pts else None
        palm = self.palm
        self.reset()
        if last is not None and reason != "lost":
            # 停下來的地方就是下一段的起點：再停滿 rest_time 就可以做下一次
            self.anchor, self.rest_start, self.rest_point = (last[1], last[2]), last[0], last
            self.last_seen = last[0]
            self.palm = palm
        return seg

    def update(self, t: float, center: tuple[float, float], palm: float, ext: tuple,
               label: str | None) -> Segment | None:
        """餵一格；一段動作結束時回傳 :class:`Segment`（``reason`` 是 still／too_long）。"""
        self.last_seen = t
        if self.state == "moving":
            self.points.append((t, center[0], center[1], ext))
            if math.hypot(center[0] - self.end_anchor[0], center[1] - self.end_anchor[1]) > self.rest_tol * self.palm:
                self.end_anchor, self.end_since = center, t
            elif t - self.end_since >= self.end_still:
                # 最後停住的那幾格去掉（只留到開始停的那一格）
                while len(self.points) > 2 and self.points[-1][0] > self.end_since:
                    self.points.pop()
                return self._finish("still")
            if t - self.points[0][0] > self.max_dur:
                return self._finish("too_long")
            return None
        d = math.inf if self.anchor is None else math.hypot(center[0] - self.anchor[0], center[1] - self.anchor[1])
        if self.state == "ready" and d > self.start_tol * self.palm:
            self.state = "moving"
            self.rest_dur = t - self.rest_start
            self.rest_label_dur = t - self.label_since
            self.points = [self.rest_point, (t, center[0], center[1], ext)]
            self.end_anchor, self.end_since = center, t
            return None
        if self.state == "idle" and d > self.rest_tol * (self.palm if self.anchor is not None else palm):
            self.anchor, self.rest_start, self.palm = center, t, palm
            self.rest_label, self.label_since = label, t
            self.rest_point = (t, center[0], center[1], ext)
            return None
        self.palm = 0.8 * self.palm + 0.2 * palm
        if label is not None and label != self.rest_label:
            self.rest_label, self.label_since = label, t
        self.rest_point = (t, center[0], center[1], ext)
        if self.state == "idle" and t - self.rest_start >= self.rest_time:
            self.state = "ready"
        return None

    def missing(self, t: float) -> Segment | None:
        if self.last_seen is None or t - self.last_seen <= self.lost_grace:
            return None
        if self.state == "moving":
            return self._finish("lost")
        self.reset()
        return None


def ext5(g: HandGeometry) -> tuple:
    return tuple(g.ext[f] for f in FINGER_NAMES)


def trajectory(seg: Segment, n: int = TRAJ_LEN) -> list[float]:
    """依弧長重新取樣成 n 點，攤平成一維。每點：

    - (x, y) × :data:`POS_W`：相對起點、手掌單位
    - 切線方向 (cos, sin) × :data:`TANGENT_W`：同樣的路長、不同的筆順（Z 跟 L）差很多，同一個筆順的大小差異影響小
    - 五根手指的伸直程度 × 0.5：同一條路線，比食指跟張開手掌不一樣
    """
    pts = seg.points
    x0, y0 = pts[0][1], pts[0][2]
    s = seg.palm
    raw = [((p[1] - x0) / s, (p[2] - y0) / s, p[3]) for p in pts]
    cum = [0.0]
    for a, b in zip(raw, raw[1:]):
        cum.append(cum[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
    total = cum[-1]
    xy: list[tuple[float, float, tuple]] = []
    j = 0
    for i in range(n):
        target = total * i / (n - 1) if n > 1 else 0.0
        while j < len(cum) - 2 and cum[j + 1] < target:
            j += 1
        span = cum[j + 1] - cum[j] if j + 1 < len(cum) else 0.0
        k = (target - cum[j]) / span if span > 1e-12 else 0.0
        a, b = raw[j], raw[min(j + 1, len(raw) - 1)]
        xy.append((a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k,
                   tuple(e0 + (e1 - e0) * k for e0, e1 in zip(a[2], b[2]))))
    out: list[float] = []
    for i, (x, y, e) in enumerate(xy):
        pa, pb = xy[max(0, i - 1)], xy[min(n - 1, i + 1)]
        dx, dy = pb[0] - pa[0], pb[1] - pa[1]
        d = math.hypot(dx, dy)
        cx, cy = (dx / d, dy / d) if d > 1e-9 else (0.0, 0.0)
        out.extend((x * POS_W, y * POS_W, cx * TANGENT_W, cy * TANGENT_W))
        out.extend(v * 0.5 for v in e)
    return out


def dtw(a: Sequence[float], b: Sequence[float], dim: int = TRAJ_DIM, band: float = 0.25,
        stop: float = math.inf) -> float:
    """兩條（攤平的）軌跡的 DTW 距離：沿最佳對齊路徑的平均點距。``stop``＝超過就提早放棄（回 inf）。"""
    n, m = len(a) // dim, len(b) // dim
    w = max(1, int(band * max(n, m)), abs(n - m))
    inf = math.inf
    prev = [inf] * (m + 1)
    prev_len = [0] * (m + 1)
    prev[0] = 0.0
    for i in range(1, n + 1):
        cur = [inf] * (m + 1)
        cur_len = [0] * (m + 1)
        ai = (i - 1) * dim
        lo, hi = max(1, i - w), min(m, i + w)
        row_min = inf
        for j in range(lo, hi + 1):
            bj = (j - 1) * dim
            s = 0.0
            for k in range(dim):
                d = a[ai + k] - b[bj + k]
                s += d * d
            c = math.sqrt(s)
            best, bl = prev[j - 1], prev_len[j - 1]
            if prev[j] < best:
                best, bl = prev[j], prev_len[j]
            if cur[j - 1] < best:
                best, bl = cur[j - 1], cur_len[j - 1]
            cur[j] = best + c
            cur_len[j] = bl + 1
            if cur[j] < row_min:
                row_min = cur[j]
        if row_min > stop * (n + m):  # 路徑最長 n+m 步：平均已經不可能低於 stop
            return inf
        prev, prev_len = cur, cur_len
    return prev[m] / max(prev_len[m], 1)


class MotionModel:
    def __init__(self, g: CustomGesture) -> None:
        self.g = g
        self.samples = [list(s) for s in g.samples]
        self.threshold = g.threshold
        p = g.params
        dmin, dmax = p.get("duration", [0.2, 3.0])
        lmin, lmax = p.get("path", [1.0, 20.0])
        self.dur = (0.5 * dmin, 1.8 * dmax)
        self.path = (0.6 * lmin, 1.6 * lmax)
        self.start = p.get("start", "still")

    def plausible(self, seg: Segment, arm_hold: float = 0.5) -> bool:
        if not self.dur[0] <= seg.duration <= self.dur[1]:
            return False
        if not self.path[0] <= seg.path <= self.path[1]:
            return False
        if len(seg.points) < 3:
            return False
        if self.start == "clutch" and not (seg.rest_label == "pose.open_palm" and seg.rest_label_dur >= arm_hold):
            return False
        return True

    def distance(self, traj: Sequence[float]) -> float:
        ds = [dtw(traj, s, stop=self.threshold * 3) for s in self.samples]
        return _nearest2(ds)


def motion_threshold(trajs: Sequence[Sequence[float]]) -> tuple[float, dict]:
    loo = []
    for i, a in enumerate(trajs):
        others = [dtw(a, b) for j, b in enumerate(trajs) if j != i]
        if others:
            loo.append(_nearest2(others))
    spread = max(loo) if loo else 0.0
    thr = min(MOTION_THR_MAX, max(MOTION_THR_MIN, MOTION_THR_K * spread + MOTION_THR_B))
    return thr, {"loo_max": round(spread, 4)}


# ---------------------------------------------------------------- 建立定義

def build_pose(name: str, sample_frames: Sequence[Sequence[Sequence[float]]], *, gid: str | None = None,
               hold: float | None = None) -> CustomGesture:
    if len(sample_frames) < 3:
        raise CustomError("至少要錄 3 次")
    means, thr, stats = pose_threshold(sample_frames)
    params = dict(CUSTOM_POSE_PARAMS)
    if hold is not None:
        params["hold"] = float(hold)
    stats["frames"] = sum(len(f) for f in sample_frames)
    return CustomGesture(gid or new_id(), name, "pose", means, thr, params, meta=stats)


def build_motion(name: str, segments: Sequence[Segment], *, gid: str | None = None,
                 start: str = "still") -> CustomGesture:
    if len(segments) < 3:
        raise CustomError("至少要錄 3 次")
    trajs = [trajectory(s) for s in segments]
    thr, stats = motion_threshold(trajs)
    durs = [s.duration for s in segments]
    paths = [s.path for s in segments]
    params = dict(CUSTOM_MOTION_PARAMS)
    params.update({"start": start, "duration": [round(min(durs), 3), round(max(durs), 3)],
                   "path": [round(min(paths), 3), round(max(paths), 3)]})
    return CustomGesture(gid or new_id(), name, "motion", trajs, thr, params, meta=stats)


# ---------------------------------------------------------------- 衝突檢查

@dataclass
class Conflict:
    id: str
    name: str
    reason: str

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "reason": self.reason}


def _builtin_pose_exemplars() -> dict[str, list[list[float]]]:
    """每個內建姿勢幾個標準樣子的特徵向量（合成的手；幾個角度、兩隻手）。"""
    from .poses import POSES
    from .synth import make_hand

    out: dict[str, list[list[float]]] = {}
    for gid in POSES:
        vs = []
        for roll, yaw, hand in ((0.0, 0.0, "Right"), (0.3, 0.2, "Right"), (-0.3, -0.2, "Left")):
            h = make_hand(gid, roll=roll, yaw=yaw, hand=hand)
            vs.append(HandGeometry(h).canonical(left=hand == "Left"))
        out[gid] = vs
    return out


_EXEMPLARS: dict | None = None


def pose_conflicts(candidate: CustomGesture, rule_labels: Sequence[str | None],
                   existing: Iterable[CustomGesture] = ()) -> list[Conflict]:
    """新的自訂姿勢跟誰太像。``rule_labels``＝錄製時每一格被內建規則認成什麼。"""
    from .catalog import BY_ID

    global _EXEMPLARS
    out: list[Conflict] = []
    model = PoseModel(candidate)
    if rule_labels:
        counts: dict[str, int] = {}
        for lab in rule_labels:
            if lab is not None:
                counts[lab] = counts.get(lab, 0) + 1
        for lab, c in sorted(counts.items(), key=lambda kv: -kv[1]):
            if c >= 0.4 * len(rule_labels):
                out.append(Conflict(lab, BY_ID[lab].name, f"錄的時候有 {c * 100 // len(rule_labels)}% 的畫面被認成「{BY_ID[lab].name}」"))
    if _EXEMPLARS is None:
        _EXEMPLARS = _builtin_pose_exemplars()
    seen = {c.id for c in out}
    for gid, vs in _EXEMPLARS.items():
        if gid in seen:
            continue
        d = min(model.distance(v) for v in vs)
        if d <= candidate.threshold:
            out.append(Conflict(gid, BY_ID[gid].name, f"跟內建的「{BY_ID[gid].name}」太像（距離 {d:.2f} ≤ 門檻 {candidate.threshold:.2f}）"))
    for other in existing:
        if other.kind != "pose" or other.id == candidate.id:
            continue
        om = PoseModel(other)
        a = sum(om.accepts(s) for s in candidate.samples)
        b = sum(model.accepts(s) for s in other.samples)
        if a * 2 >= len(candidate.samples) or b * 2 >= len(other.samples):
            out.append(Conflict(other.gesture_id, other.name, f"跟你之前錄的「{other.name}」太像"))
    return out


def _builtin_motion_exemplars() -> dict[str, list[list[float]]]:
    from .synth import Script, circle, move, still, wave

    def seg_of(frames) -> Segment | None:
        sg = Segmenter()
        segs = []
        for f in frames:
            if f.hands:
                g = HandGeometry(f.hands[0], f.aspect)
                s = sg.update(f.t, g.center, g.palm, ext5(g), None)
            else:
                s = sg.missing(f.t)
            if s is not None and s.reason == "still" and len(s.points) >= 3:
                segs.append(s)
        return segs[0] if segs else None

    sc = 0.15 / (4 / 3)
    specs = {
        "motion.swipe_right": [still("open_palm", (0.3, 0.5)), move("open_palm", (0.3, 0.5), (0.3 + 2.2 * sc, 0.5))],
        "motion.swipe_left": [still("open_palm", (0.7, 0.5)), move("open_palm", (0.7, 0.5), (0.7 - 2.2 * sc, 0.5))],
        "motion.swipe_up": [still("open_palm", (0.5, 0.75)), move("open_palm", (0.5, 0.75), (0.5, 0.75 - 2.2 * 0.15))],
        "motion.swipe_down": [still("open_palm", (0.5, 0.25)), move("open_palm", (0.5, 0.25), (0.5, 0.25 + 2.2 * 0.15))],
        "motion.circle_cw": [still("point", (0.5 + 1.2 * sc, 0.5)), circle("point", (0.5, 0.5), 1.2, cw=True)],
        "motion.circle_ccw": [still("point", (0.5 + 1.2 * sc, 0.5)), circle("point", (0.5, 0.5), 1.2, cw=False)],
        "motion.wave": [still("open_palm", (0.5, 0.5)), wave("open_palm", (0.5, 0.5), 1.0, 2.0)],
    }
    durs = {"motion.circle_cw": 0.9, "motion.circle_ccw": 0.9, "motion.wave": 1.2}
    out: dict[str, list[list[float]]] = {}
    for gid, (rest, mv) in specs.items():
        end_track = still(mv.pose, mv.at(1.0)["center"])
        frames = Script(noise=0.0, variation=0.0).add(0.6, rest).add(durs.get(gid, 0.25), mv).add(0.5, end_track).build()
        seg = seg_of(frames)
        if seg is not None:
            out[gid] = [trajectory(seg)]
    return out


_MOTION_EXEMPLARS: dict | None = None


def motion_conflicts(candidate: CustomGesture, existing: Iterable[CustomGesture] = ()) -> list[Conflict]:
    from .catalog import BY_ID

    global _MOTION_EXEMPLARS
    if _MOTION_EXEMPLARS is None:
        _MOTION_EXEMPLARS = _builtin_motion_exemplars()
    model = MotionModel(candidate)
    out: list[Conflict] = []
    for gid, trajs in _MOTION_EXEMPLARS.items():
        d = min(model.distance(t) for t in trajs)
        if d <= candidate.threshold:
            out.append(Conflict(gid, BY_ID[gid].name, f"跟內建的「{BY_ID[gid].name}」太像（DTW {d:.2f} ≤ 門檻 {candidate.threshold:.2f}）"))
    for other in existing:
        if other.kind != "motion" or other.id == candidate.id:
            continue
        om = MotionModel(other)
        a = sum(om.distance(s) <= om.threshold for s in candidate.samples)
        b = sum(model.distance(s) <= model.threshold for s in other.samples)
        if a * 2 >= len(candidate.samples) or b * 2 >= len(other.samples):
            out.append(Conflict(other.gesture_id, other.name, f"跟你之前錄的「{other.name}」太像"))
    return out


# ---------------------------------------------------------------- 存檔

class CustomStore:
    """一個資料夾、一個手勢一個 ``<id>.json``（UTF-8、原子寫入）。整合時傳 ``%APPDATA%\\GestureToy\\gestures\\``。"""

    def __init__(self, directory: str | os.PathLike) -> None:
        self.dir = Path(directory)

    def path(self, gid: str) -> Path:
        return self.dir / f"{check_id(gid)}.json"

    def save(self, g: CustomGesture) -> Path:
        self.dir.mkdir(parents=True, exist_ok=True)
        target = self.path(g.id)
        text = json.dumps(g.to_json(), ensure_ascii=False, indent=1)
        fd, tmp = tempfile.mkstemp(prefix=f".{g.id}.", suffix=".tmp", dir=self.dir)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            os.replace(tmp, target)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        return target

    def load(self, gid: str) -> CustomGesture:
        return self._read(self.path(gid))

    def _read(self, p: Path) -> CustomGesture:
        try:
            data = json.loads(p.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CustomError(f"讀不了 {p.name}：{exc}") from exc
        g = CustomGesture.from_json(data)
        if g.id != p.stem:
            raise CustomError(f"{p.name} 裡的 id 是 {g.id!r}，跟檔名對不上")
        return g

    def load_all(self) -> tuple[list[CustomGesture], list[str]]:
        """回 (讀得到的定義, 錯誤訊息)；壞掉的檔案跳過、不讓整個程式起不來。"""
        out: list[CustomGesture] = []
        errors: list[str] = []
        if not self.dir.is_dir():
            return out, errors
        for p in sorted(self.dir.glob("*.json")):
            try:
                out.append(self._read(p))
            except CustomError as exc:
                errors.append(f"{p.name}：{exc}")
        return out, errors

    def delete(self, gid: str) -> bool:
        p = self.path(gid)
        if p.exists():
            p.unlink()
            return True
        return False
