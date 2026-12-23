"""合成的 3D 手：手勢庫的測試與 ``--demo`` 用（舊的 ``gestures/synthetic.py`` 不動）。

一個簡單的運動學模型：每根手指三節，關節角度決定彎多少；大拇指另外用「往外張開的角度、往掌心轉的角度、
兩個關節」描述。姿勢＝一組角度（:data:`POSES`），之後再轉（roll／yaw／pitch）、縮放、平移到畫面上，
加上雜訊、掉格、亂跳的點。每一段腳本有一個「這個人」的手（骨頭長短、角度習慣稍微不一樣，:func:`persona`）。

模型座標（右手、掌心朝鏡頭、手指朝上，跟自拍鏡像的畫面一樣）：x 往右、y 往下、z 往鏡頭是負的，
手腕在原點，手腕到中指根部 = 1。左手＝把 x 鏡像。
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field, replace
from typing import Callable, Iterable, Sequence

from .frame import Frame, Hand

ASPECT = 4 / 3

_MCP = {"index": (-0.30, -0.95, 0.0), "middle": (0.0, -1.0, 0.0), "ring": (0.25, -0.95, 0.0),
        "pinky": (0.48, -0.85, 0.0)}
_BONES = {"index": (0.46, 0.27, 0.22), "middle": (0.50, 0.30, 0.24), "ring": (0.46, 0.28, 0.22),
          "pinky": (0.36, 0.21, 0.19)}
_SPREAD = {"index": -0.12, "middle": 0.0, "ring": 0.10, "pinky": 0.22}
_THUMB_CMC = (-0.30, -0.22, -0.04)
_THUMB_BONES = (0.38, 0.30, 0.26)
_FINGER_ORDER = ("index", "middle", "ring", "pinky")

EXT = (8.0, 6.0, 4.0)
CURL = (80.0, 100.0, 60.0)
LOOSE = (60.0, 85.0, 45.0)


@dataclass(frozen=True)
class Pose:
    """一個姿勢＝關節角度（度）。``thumb``＝(張開角 α, 往掌心角 β, MCP 彎, IP 彎, 彎的方向 γ)。"""

    fingers: dict
    thumb: tuple[float, float, float, float, float]
    spread: dict = field(default_factory=dict)
    contact: bool = False   # 大拇指指尖貼到食指指尖（OK、捏）
    orient: str = ""        # "thumb_up"／"thumb_down"：自動轉到大拇指朝上／朝下


T_OPEN = (50.0, 15.0, 10.0, 5.0, 45.0)
T_FIST = (30.0, 30.0, 40.0, 30.0, 35.0)
T_TUCK = (10.0, 20.0, 50.0, 45.0, 30.0)
T_UP = (75.0, 10.0, 5.0, 5.0, 45.0)
T_L = (88.0, 5.0, 5.0, 3.0, 45.0)
T_PINCH = (40.0, 35.0, 15.0, 10.0, 45.0)


def _f(**kw) -> dict:
    out = {f: CURL for f in _FINGER_ORDER}
    out.update(kw)
    return out


POSES: dict[str, Pose] = {
    "open_palm": Pose(_f(index=EXT, middle=EXT, ring=EXT, pinky=EXT), T_OPEN,
                      spread={"index": -0.05, "ring": 0.03, "pinky": 0.06}),
    "fist": Pose(_f(), T_FIST),
    "point": Pose(_f(index=EXT), T_FIST),
    "v_sign": Pose(_f(index=EXT, middle=EXT), T_FIST, spread={"index": -0.15, "middle": 0.14}),
    "three": Pose(_f(index=EXT, middle=EXT, ring=EXT), T_TUCK, spread={"index": -0.06, "ring": 0.06}),
    "four": Pose(_f(index=EXT, middle=EXT, ring=EXT, pinky=EXT), T_TUCK),
    "thumbs_up": Pose(_f(), T_UP, orient="thumb_up"),
    "thumbs_down": Pose(_f(), T_UP, orient="thumb_down"),
    "ok": Pose(_f(index=(45.0, 60.0, 40.0), middle=EXT, ring=EXT, pinky=EXT), T_PINCH, contact=True,
               spread={"ring": 0.05, "pinky": 0.1}),
    "pinch": Pose(_f(index=(35.0, 45.0, 25.0), middle=LOOSE, ring=LOOSE, pinky=LOOSE), T_PINCH, contact=True),
    "rock": Pose(_f(index=EXT, pinky=EXT), T_FIST, spread={"index": -0.05, "pinky": 0.1}),
    "call_me": Pose(_f(pinky=EXT), (70.0, 10.0, 5.0, 5.0, 45.0), spread={"pinky": 0.25}),
    "l_shape": Pose(_f(index=EXT), T_L),
    # 不在目錄裡、拿來當「不該觸發」的姿勢
    "relaxed": Pose(_f(index=(30.0, 40.0, 20.0), middle=(35.0, 45.0, 25.0), ring=(40.0, 50.0, 25.0),
                       pinky=(45.0, 50.0, 30.0)), (40.0, 20.0, 25.0, 20.0, 45.0)),
    "claw": Pose(_f(index=(10.0, 70.0, 50.0), middle=(10.0, 70.0, 50.0), ring=(10.0, 70.0, 50.0),
                    pinky=(10.0, 70.0, 50.0)), T_OPEN),
    "middle_only": Pose(_f(middle=EXT), T_FIST),
    "pinky_only": Pose(_f(pinky=EXT), T_FIST),
    "spock": Pose(_f(index=EXT, middle=EXT, ring=EXT, pinky=EXT), T_OPEN,
                  spread={"index": -0.1, "middle": -0.12, "ring": 0.12, "pinky": 0.14}),
    "gun_side": Pose(_f(index=EXT, middle=EXT), T_L),
}


def finger_pose(mask: str, thumb: tuple = T_FIST) -> Pose:
    """手指組合的手型：``mask`` 是四個 0／1（食指、中指、無名指、小指，1＝伸直），例如 ``"1100"``；大拇指預設收著。"""
    return Pose({f: (EXT if c == "1" else CURL) for f, c in zip(_FINGER_ORDER, mask)}, thumb)


def get_pose(p: "str | Pose") -> Pose:
    if isinstance(p, Pose):
        return p
    key = p[5:] if p.startswith("pose.") else p
    return POSES[key]


def blend(a: "str | Pose", b: "str | Pose", k: float) -> Pose:
    """兩個姿勢之間的過渡（角度線性內插）。"""
    pa, pb = get_pose(a), get_pose(b)
    fingers = {f: tuple(x + (y - x) * k for x, y in zip(pa.fingers[f], pb.fingers[f])) for f in _FINGER_ORDER}
    thumb = tuple(x + (y - x) * k for x, y in zip(pa.thumb, pb.thumb))
    spread = {f: pa.spread.get(f, 0.0) + (pb.spread.get(f, 0.0) - pa.spread.get(f, 0.0)) * k for f in _FINGER_ORDER}
    near = pb if k >= 0.5 else pa
    return Pose(fingers, thumb, spread, contact=near.contact, orient=near.orient)


# ---------------------------------------------------------------- 一個人的手

@dataclass(frozen=True)
class Persona:
    bone_scale: dict
    mcp_shift: dict
    angle_bias: dict
    thumb_bias: tuple


def persona(rng: random.Random | None = None, amount: float = 1.0) -> Persona:
    """這個人的手：骨頭長短 ±6%、指根位置 ±0.03、關節角度習慣 ±6°、大拇指 ±6°。``amount=0`` 是標準手。"""
    rng = rng or random.Random(0)
    g = (lambda s: rng.gauss(0.0, s * amount)) if amount else (lambda s: 0.0)
    return Persona(
        bone_scale={f: 1.0 + g(0.04) for f in (*_FINGER_ORDER, "thumb")},
        mcp_shift={f: (g(0.02), g(0.02)) for f in _FINGER_ORDER},
        angle_bias={f: (g(4.0), g(4.0), g(3.0)) for f in _FINGER_ORDER},
        thumb_bias=(g(4.0), g(4.0), g(4.0), g(4.0), 0.0),
    )


STANDARD = persona(amount=0.0)


def _norm3(v):
    n = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]) or 1e-9
    return (v[0] / n, v[1] / n, v[2] / n)


def _add(a, b, s=1.0):
    return (a[0] + b[0] * s, a[1] + b[1] * s, a[2] + b[2] * s)


def _model(pose: Pose, who: Persona, jitter: Callable[[float], float] | None = None) -> list[tuple]:
    """模型座標的 21 個點（右手、掌心朝鏡頭）。``jitter`` 給每一格的角度小抖動（度）。"""
    j = jitter or (lambda s: 0.0)
    pts: list[tuple] = [(0.0, 0.0, 0.0)] * 21
    n = (0.0, 0.0, -1.0)
    for fi, f in enumerate(_FINGER_ORDER):
        base = 5 + fi * 4
        mx, my, mz = _MCP[f]
        sx, sy = who.mcp_shift[f]
        mcp = (mx + sx, my + sy, mz)
        phi = _SPREAD[f] + pose.spread.get(f, 0.0)
        d0 = (math.sin(phi), -math.cos(phi), 0.0)
        scale = who.bone_scale[f]
        theta = 0.0
        pts[base] = mcp
        cur = mcp
        for k in range(3):
            theta += math.radians(pose.fingers[f][k] + who.angle_bias[f][k] + j(2.0))
            d = (d0[0] * math.cos(theta) + n[0] * math.sin(theta), d0[1] * math.cos(theta) + n[1] * math.sin(theta),
                 d0[2] * math.cos(theta) + n[2] * math.sin(theta))
            cur = _add(cur, d, _BONES[f][k] * scale)
            pts[base + 1 + k] = cur
    a, b, m, i, gmm = (x + y for x, y in zip(pose.thumb, who.thumb_bias))
    a, b, m, i, gmm = (math.radians(v + j(2.0)) for v in (a, b, m, i, gmm))
    inplane = (-math.sin(a), -math.cos(a), 0.0)
    d0 = _norm3((inplane[0] * math.cos(b), inplane[1] * math.cos(b), -math.sin(b)))
    u = (math.cos(gmm), 0.0, -math.sin(gmm))
    k = u[0] * d0[0] + u[1] * d0[1] + u[2] * d0[2]
    u = _norm3((u[0] - k * d0[0], u[1] - k * d0[1], u[2] - k * d0[2]))
    ts = who.bone_scale["thumb"]
    cmc = _THUMB_CMC
    pts[1] = cmc
    mcp = _add(cmc, d0, _THUMB_BONES[0] * ts)
    pts[2] = mcp
    theta = 0.0
    cur = mcp
    for idx, (flex, length) in enumerate(((m, _THUMB_BONES[1]), (i, _THUMB_BONES[2]))):
        theta += flex
        d = (d0[0] * math.cos(theta) + u[0] * math.sin(theta), d0[1] * math.cos(theta) + u[1] * math.sin(theta),
             d0[2] * math.cos(theta) + u[2] * math.sin(theta))
        cur = _add(cur, d, length * ts)
        pts[3 + idx] = cur
    if pose.contact:
        it = pts[8]
        tip = (it[0] - 0.05, it[1] + 0.03, it[2] + 0.02)
        mid = (mcp[0] + (tip[0] - mcp[0]) * 0.55 - 0.08, mcp[1] + (tip[1] - mcp[1]) * 0.55,
               mcp[2] + (tip[2] - mcp[2]) * 0.55)
        pts[3] = mid
        pts[4] = tip
    return pts


def _rot(p, roll, yaw, pitch):
    x, y, z = p
    if yaw:
        c, s = math.cos(yaw), math.sin(yaw)
        x, z = x * c + z * s, -x * s + z * c
    if pitch:
        c, s = math.cos(pitch), math.sin(pitch)
        y, z = y * c - z * s, y * s + z * c
    if roll:
        c, s = math.cos(roll), math.sin(roll)
        x, y = x * c - y * s, x * s + y * c
    return (x, y, z)


def _auto_roll(pts, orient: str) -> float:
    if not orient:
        return 0.0
    vx, vy = pts[4][0] - pts[2][0], pts[4][1] - pts[2][1]
    cur = math.atan2(vy, vx)
    target = -math.pi / 2 if orient == "thumb_up" else math.pi / 2
    return target - cur


def make_hand(pose: "str | Pose" = "open_palm", *, center: tuple[float, float] = (0.5, 0.5), size: float = 0.15,
              roll: float = 0.0, yaw: float = 0.0, pitch: float = 0.0, hand: str = "Right",
              aspect: float = ASPECT, noise: float = 0.0, rng: random.Random | None = None,
              who: Persona | None = None, score: float = 0.97, z: bool = True) -> Hand:
    """一隻合成的手。``center``＝手掌中心（正規化座標）、``size``＝手掌大小（畫面高度的倍數）、
    角度是弧度、``noise``＝每個點的雜訊（手掌單位的標準差，z 是兩倍）。``z=False`` 模擬只有 2D 的來源。"""
    p = get_pose(pose)
    rng = rng or random.Random(0)
    who = who or STANDARD
    jit = (lambda s: rng.gauss(0.0, s)) if noise else None
    pts = _model(p, who, jit)
    ar = _auto_roll(pts, p.orient)
    if p.orient:
        yaw = yaw + (1.1 if p.orient == "thumb_up" else -1.1)   # 讚：手掌側對鏡頭
    left = hand.lower().startswith("l")
    cx0 = sum(pts[i][0] for i in (0, 5, 9, 13, 17)) / 5
    cy0 = sum(pts[i][1] for i in (0, 5, 9, 13, 17)) / 5
    out = []
    for q in pts:
        q = (q[0] - cx0, q[1] - cy0, q[2])
        if ar:
            q = _rot(q, ar, 0.0, 0.0)
        if left:
            q = (-q[0], q[1], q[2])
        out.append(_rot(q, roll, yaw if not left else -yaw, pitch))
    # 自轉後手掌中心會偏一點：重新對準
    cx1 = sum(out[i][0] for i in (0, 5, 9, 13, 17)) / 5
    cy1 = sum(out[i][1] for i in (0, 5, 9, 13, 17)) / 5
    wz = out[0][2]
    lm = []
    for q in out:
        X = center[0] * aspect + (q[0] - cx1) * size
        Y = center[1] + (q[1] - cy1) * size
        Z = (q[2] - wz) * size
        if noise:
            X += rng.gauss(0.0, noise * size)
            Y += rng.gauss(0.0, noise * size)
            Z += rng.gauss(0.0, 2 * noise * size)
        lm.append((X / aspect, Y, (Z / aspect) if z else 0.0))
    label = "Left" if left else "Right"
    return Hand(tuple(lm), label, score)


# ---------------------------------------------------------------- 腳本：一段一段的動作

def _val(v, k: float):
    return v(k) if callable(v) else v


@dataclass
class Track:
    """一段時間裡一隻手怎麼動：每個欄位可以是常數或 ``k(0→1) → 值`` 的函式。"""

    pose: object = "open_palm"
    pos: object = (0.5, 0.5)
    size: object = 0.15
    hand: str = "Right"
    roll: object = 0.0
    yaw: object = 0.0
    pitch: object = 0.0
    score: object = None   # 模型的信心分數（暗、被擋住、拿著東西時低）；None＝make_hand 的預設

    def at(self, k: float) -> dict:
        pose = self.pose(k) if callable(self.pose) and not isinstance(self.pose, Pose) else self.pose
        pos = self.pos(k) if callable(self.pos) else self.pos
        spec = {"pose": pose, "center": pos, "size": _val(self.size, k), "hand": self.hand,
                "roll": _val(self.roll, k), "yaw": _val(self.yaw, k), "pitch": _val(self.pitch, k)}
        if self.score is not None:
            spec["score"] = _val(self.score, k)
        return spec


def still(pose="open_palm", at=(0.5, 0.5), **kw) -> Track:
    return Track(pose=pose, pos=at, **kw)


def smoothstep(k: float) -> float:
    return k * k * (3 - 2 * k)


def move(pose="open_palm", a=(0.5, 0.5), b=(0.5, 0.5), ease: bool = False, **kw) -> Track:
    def pos(k):
        e = smoothstep(k) if ease else k
        return (a[0] + (b[0] - a[0]) * e, a[1] + (b[1] - a[1]) * e)
    return Track(pose=pose, pos=pos, **kw)


def circle(pose="point", center=(0.5, 0.5), radius: float = 1.2, cw: bool = True, turns: float = 1.0,
           start: float = 0.0, size: float = 0.15, aspect: float = ASPECT, **kw) -> Track:
    """畫圈：``radius`` 是手掌單位；``cw``＝畫面上順時針（y 往下，所以角度遞增）。"""
    sign = 1.0 if cw else -1.0

    def pos(k):
        a = start + sign * 2 * math.pi * turns * k
        return (center[0] + radius * size * math.cos(a) / aspect, center[1] + radius * size * math.sin(a))
    return Track(pose=pose, pos=pos, size=size, **kw)


def wave(pose="open_palm", at=(0.5, 0.5), amp: float = 1.0, cycles: float = 2.0, size: float = 0.15,
         aspect: float = ASPECT, **kw) -> Track:
    """左右揮：``amp`` 是手掌單位（單邊）。"""
    def pos(k):
        return (at[0] + amp * size * math.sin(2 * math.pi * cycles * k) / aspect, at[1])
    return Track(pose=pose, pos=pos, size=size, **kw)


def zoom(pose="open_palm", at=(0.5, 0.5), s0: float = 0.15, s1: float = 0.21, **kw) -> Track:
    return Track(pose=pose, pos=at, size=lambda k: s0 + (s1 - s0) * k, **kw)


def morph(a="open_palm", b="fist", at=(0.5, 0.5), **kw) -> Track:
    return Track(pose=lambda k: blend(a, b, k), pos=at, **kw)


class Script:
    """把一段段的 Track 接成 :class:`Frame` 序列（每一段可以有 0～2 隻手）。"""

    def __init__(self, fps: float = 30.0, aspect: float = ASPECT, seed: int = 0, noise: float = 0.015,
                 variation: float = 1.0, t0: float = 0.0, z: bool = True) -> None:
        self.fps = fps
        self.aspect = aspect
        self.rng = random.Random(seed)
        self.noise = noise
        self.who = {"Right": persona(self.rng, variation), "Left": persona(self.rng, variation)}
        self.t = t0
        self.z = z
        self.frames: list[Frame] = []

    def add(self, dur: float, *tracks: Track) -> "Script":
        n = max(1, round(dur * self.fps))
        for i in range(n):
            k = i / (n - 1) if n > 1 else 1.0
            hands = []
            for tr in tracks:
                spec = tr.at(k)
                hands.append(make_hand(spec.pop("pose"), aspect=self.aspect, noise=self.noise, rng=self.rng,
                                       who=self.who["Left" if spec["hand"].lower().startswith("l") else "Right"],
                                       z=self.z, **spec))
            self.frames.append(Frame(self.t, tuple(hands), self.aspect))
            self.t += 1.0 / self.fps
        return self

    def gone(self, dur: float) -> "Script":
        n = max(1, round(dur * self.fps))
        for _ in range(n):
            self.frames.append(Frame(self.t, (), self.aspect))
            self.t += 1.0 / self.fps
        return self

    def build(self) -> list[Frame]:
        return list(self.frames)


# ---------------------------------------------------------------- 弄髒資料

def drop(frames: Sequence[Frame], prob: float, seed: int = 1) -> list[Frame]:
    """隨機掉格（整格看不到手）。"""
    rng = random.Random(seed)
    return [replace(f, hands=()) if f.hands and rng.random() < prob else f for f in frames]


def drop_between(frames: Sequence[Frame], t0: float, t1: float, every: int = 2) -> list[Frame]:
    """t0～t1 之間每隔 ``every`` 格丟一格（動態模糊）。"""
    out = []
    n = 0
    for f in frames:
        if t0 <= f.t < t1:
            n += 1
            if n % every == 0:
                out.append(replace(f, hands=()))
                continue
        out.append(f)
    return out


def glitch(frames: Sequence[Frame], prob: float, amount: float = 0.6, seed: int = 2) -> list[Frame]:
    """偶爾有一個點亂跳（追蹤短暫抓錯）：``amount`` 是手掌單位。"""
    rng = random.Random(seed)
    out = []
    for f in frames:
        hands = []
        for h in f.hands:
            if rng.random() < prob:
                lm = list(h.landmarks)
                i = rng.randrange(21)
                s = amount * 0.15
                x, y, z = lm[i]
                lm[i] = (x + rng.uniform(-s, s), y + rng.uniform(-s, s), z)
                h = Hand(tuple(lm), h.handedness, h.score)
            hands.append(h)
        out.append(replace(f, hands=tuple(hands)))
    return out


def shift_time(frames: Iterable[Frame], dt: float) -> list[Frame]:
    return [replace(f, t=f.t + dt) for f in frames]


def drop_every(frames: Sequence[Frame], every: int = 3, offset: int = 0) -> list[Frame]:
    """有手的格子每 ``every`` 格掉一格（便宜鏡頭在暗的地方、電腦很忙的時候；v0.4.0 驗收 A2「每 3 格掉 1 格」）。"""
    out = []
    n = offset
    for f in frames:
        if f.hands:
            n += 1
            if n % every == 0:
                out.append(replace(f, hands=()))
                continue
        out.append(f)
    return out


def drop_bursts(frames: Sequence[Frame], per_second: float = 0.5, length: tuple[int, int] = (3, 10),
                seed: int = 3) -> list[Frame]:
    """追蹤一陣一陣地掉（被擋住、轉手、太暗）：有手的時候平均每秒 ``per_second`` 次、每次連續 ``length`` 格看不到手。"""
    rng = random.Random(seed)
    out = []
    left = 0
    prev_t = frames[0].t if frames else 0.0
    for f in frames:
        dt, prev_t = f.t - prev_t, f.t
        if left == 0 and f.hands and rng.random() < per_second * dt:
            left = rng.randint(*length)
        if left > 0:
            left -= 1
            out.append(replace(f, hands=()))
            continue
        out.append(f)
    return out


def pan(frames: Sequence[Frame], t0: float, t1: float, dx: float, dy: float) -> list[Frame]:
    """鏡頭（或筆電螢幕）在動：``t0``～``t1`` 之間所有的點一起平移到 (``dx``, ``dy``)（正規化座標；之後保持）。"""
    def k_at(t: float) -> float:
        if t <= t0:
            return 0.0
        if t >= t1:
            return 1.0
        return smoothstep((t - t0) / (t1 - t0))

    out = []
    for f in frames:
        k = k_at(f.t)
        if not k or not f.hands:
            out.append(f)
            continue
        hands = tuple(Hand(tuple((x + dx * k, y + dy * k, z) for x, y, z in h.landmarks), h.handedness, h.score)
                      for h in f.hands)
        out.append(replace(f, hands=hands))
    return out


def mirror(frames: Iterable[Frame]) -> list[Frame]:
    """左右鏡像、換手：右撇子的一段動作 → 左撇子做同一件事（滑動的方向 left／right 也跟著對調）。"""
    swap = {"Left": "Right", "Right": "Left"}
    return [replace(f, hands=tuple(Hand(tuple((1.0 - x, y, z) for x, y, z in h.landmarks),
                                        swap.get(h.handedness, h.handedness), h.score) for h in f.hands))
            for f in frames]


def dim(frames: Sequence[Frame], noise: float = 0.025, score: float = 0.8, seed: int = 4) -> list[Frame]:
    """暗、背光、反光：每個點再加 ``noise`` 個手掌的雜訊（z 兩倍），信心分數乘上 ``score``（模型比較沒把握）。"""
    rng = random.Random(seed)
    out = []
    for f in frames:
        hands = []
        for h in f.hands:
            lm = h.landmarks
            palm = math.hypot((lm[9][0] - lm[0][0]) * f.aspect, lm[9][1] - lm[0][1]) or 1e-6
            s = noise * palm
            hands.append(Hand(tuple((x + rng.gauss(0.0, s) / f.aspect, y + rng.gauss(0.0, s), z + rng.gauss(0.0, 2 * s))
                                    for x, y, z in lm), h.handedness, h.score * score))
        out.append(replace(f, hands=tuple(hands)))
    return out


def concat(clips: Iterable[Sequence[Frame]], gap: float = 0.0, t0: float = 0.0) -> list[Frame]:
    """幾段 Frame 接成一段：每一段從上一段的最後一格之後 ``gap`` 秒開始（時間一定遞增），各段的 fps 照舊。"""
    out: list[Frame] = []
    t = t0
    for clip in clips:
        if not clip:
            continue
        dt = (clip[1].t - clip[0].t) if len(clip) > 1 else 1 / 30
        shift = t - clip[0].t
        out.extend(replace(f, t=f.t + shift) for f in clip)
        t = out[-1].t + dt + gap
    return out


# ---------------------------------------------------------------- 播放（測試與 demo 用）

def play(frames: Iterable[Frame], engine=None, **engine_kw):
    """把畫面一格一格餵給引擎，回 (engine, 全部事件)。"""
    if engine is None:
        from .engine import GestureEngine

        engine = GestureEngine(**engine_kw)
    events = []
    for f in frames:
        events.extend(engine.update(f))
    return engine, events


def fired(events, with_hand: bool = False) -> list:
    """只留 fire 事件的名稱（或 (名稱, 手)）。"""
    return [(e.name, e.hand) if with_hand else e.name for e in events if e.phase == "fire"]
