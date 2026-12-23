"""比較像真人的滑動與「不該觸發」的日常動作，加上一個簡單的鏡頭模型：拿來量「滑不滑得成、會不會誤觸」。

``synth.py`` 的滑動是教科書式的（等速、0.2 秒、直直的、手一直在畫面正中間）。真人不是這樣
（擁有者第一次試用：「往上拉超級困難……一直失敗」）。這裡把真人常見的樣子做進合成的手：

- **慢的**（0.5～0.9 秒）、**短的**（1.0～1.4 個手掌）、**有點斜**（偏 0～25°，手臂繞手肘轉所以軌跡帶一點弧）；
- **速度曲線是鐘形**（minimum-jerk：起步慢、中間快、收尾慢），不是等速；
- **先往下沉一點再往上**（抬手前的預備動作）；
- **手指邊滑邊放鬆**（張開手掌只在武裝那一刻是完整的）；
- **手很大、很靠近鏡頭**、從畫面底下一半的地方開始、往上滑**滑出畫面**；
- **拇指往食指靠**（:func:`thumb_drift`、:func:`drift_swipe_set`）：手指放鬆時拇指會碰到食指側邊，動態模糊時
  鏡頭也常把指尖估在一起——拇指尖到食指尖的距離掉到「捏住」的門檻以下幾格（擁有者的上滑被工具列導覽吃掉就是這樣）。

鏡頭模型（:func:`camera_view`）：MediaPipe 看不到「大半隻手在畫面外」的手，快速移動時動態模糊也會掉格。
兩個都照這裡的規則把那一隻手拿掉（整格看不到）。

純 Python、決定性（給 seed）；``tests/test_swipe_realism.py`` 用它量成功率與誤觸，
``python -m gesture_toy.gestures.swipelab`` 印出同一份數字（三種靈敏度）。

v0.4.0 的驗收（檔案後半，``tests/test_everyday.py``、``tools/acceptance_report.py``、docs/acceptance.md）另外有：
:data:`EVERYDAY`（13 種日常動作：抓頭、推眼鏡、撥頭髮、喝水、拿手機、打字、講話比手畫腳、伸懶腰、兩人入鏡、調整坐姿、托腮、
用滑鼠、累了）、:data:`CONDITIONS`（暗、動態模糊、掉格、左撇子）、:func:`condition_swipe_set`（同樣的條件下的滑動，含累了的小動作）、
:func:`finger_swipe_set`（比 V 往上滑）、:func:`pinch_set`（快捏快放、捏住調位置、捏住不動）與 :func:`index_pinch_stream`
（空中滑鼠的食指捏）。
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, replace
from typing import Iterable, Sequence

from .frame import Frame, Hand
from .synth import ASPECT, Pose, Script, Track, blend, concat, dim, drop as _drop, drop_bursts, drop_every, mirror

DIRS = {"up": (0.0, -1.0), "down": (0.0, 1.0), "left": (-1.0, 0.0), "right": (1.0, 0.0)}


def min_jerk(k: float) -> float:
    """人手點到點移動的位置曲線（Flash & Hogan 1985）：起步、收尾慢，中間最快（峰值是平均速度的 1.9 倍）。"""
    k = 0.0 if k < 0 else 1.0 if k > 1 else k
    return k * k * k * (10 - 15 * k + 6 * k * k)


# ---------------------------------------------------------------- 鏡頭模型

def visible_fraction(h: Hand) -> float:
    """21 個點有幾成在畫面裡。"""
    inside = sum(1 for x, y, _ in h.landmarks if 0.0 <= x <= 1.0 and 0.0 <= y <= 1.0)
    return inside / 21


def camera_view(frames: Sequence[Frame], min_visible: float = 0.6, blur_from: float = 5.0, blur_span: float = 10.0,
                blur_max: float = 0.45, seed: int = 0) -> list[Frame]:
    """把「鏡頭其實看不到」的手拿掉：

    - 不到 ``min_visible`` 的點在畫面裡（大半隻手出去了）＝偵測不到；
    - 手掌中心的速度超過 ``blur_from`` 個手掌／秒開始，有機會因動態模糊掉格（越快越容易，最多 ``blur_max``）。
    """
    rng = random.Random(seed)
    prev: dict[str, tuple[float, float, float]] = {}
    out = []
    for f in frames:
        keep = []
        for h in f.hands:
            pts = h.landmarks
            cx = sum(pts[i][0] for i in (0, 5, 9, 13, 17)) / 5 * f.aspect
            cy = sum(pts[i][1] for i in (0, 5, 9, 13, 17)) / 5
            palm = math.hypot((pts[9][0] - pts[0][0]) * f.aspect, pts[9][1] - pts[0][1]) or 1e-6
            side = h.handedness
            speed = 0.0
            if side in prev:
                pt, px, py = prev[side]
                if f.t > pt:
                    speed = math.hypot(cx - px, cy - py) / (f.t - pt) / palm
            prev[side] = (f.t, cx, cy)
            if visible_fraction(h) < min_visible:
                continue
            p_drop = min(blur_max, max(0.0, (speed - blur_from) / blur_span))
            if p_drop and rng.random() < p_drop:
                continue
            keep.append(h)
        out.append(replace(f, hands=tuple(keep)))
    return out


# ---------------------------------------------------------------- 一次比較像真人的滑動

@dataclass(frozen=True)
class Swipe:
    """一次滑動的樣子（單位：手掌大小、秒、度）。"""

    direction: str = "up"
    size: float = 0.15            # 手掌大小（畫面高度的倍數）：0.22 以上＝很靠近鏡頭
    start: tuple = (0.5, 0.6)     # 武裝時手掌中心（正規化座標）
    distance: float = 1.8         # 滑多遠（手掌）
    duration: float = 0.35        # 滑多久
    angle: float = 0.0            # 偏離主方向幾度（正負）
    bow: float = 0.0              # 弧度：軌跡中間往旁邊鼓出去幾個手掌
    dip: float = 0.0              # 滑之前先往反方向沉多少（手掌）
    curl: float = 0.0             # 滑到最後手指放鬆多少（0＝一直張開、1＝放鬆的手）
    hold: float = 0.8             # 張開手掌停住多久（武裝要 0.5 秒）
    hand: str = "Right"
    roll: float = 0.0             # 弧度
    yaw: float = 0.0
    after: str = "stop"           # 滑完：stop＝停住放鬆｜drop＝手放下離開｜gone＝已經在畫面外，消失
    pose: str = "open_palm"       # 武裝、滑的時候的手型（手指組合的滑動用別的，例如 v_sign）

    def tags(self) -> list[str]:
        """這一次屬於哪幾種「難」的情況（報告用）。"""
        t = []
        if self.duration >= 0.5:
            t.append("slow")
        if self.distance < 1.4:
            t.append("short")
        if abs(self.angle) >= 15:
            t.append("diagonal")
        if self.dip > 0:
            t.append("dip")
        if self.curl >= 0.4:
            t.append("curl")
        if self.size >= 0.2:
            t.append("big_hand")
        if self.leaves_frame():
            t.append("exits_frame")
        return t or ["clean"]

    def end(self) -> tuple[float, float]:
        ux, uy = DIRS[self.direction]
        a = math.radians(self.angle)
        # 主方向轉 angle 度（畫面高度單位，x 再除以寬高比）
        vx, vy = ux * math.cos(a) - uy * math.sin(a), ux * math.sin(a) + uy * math.cos(a)
        d = self.distance * self.size
        return (self.start[0] + vx * d / ASPECT, self.start[1] + vy * d)

    def leaves_frame(self) -> bool:
        """滑到最後，手（含手指）有一大半出了畫面。"""
        x, y = self.end()
        reach = 1.3 * self.size  # 手掌中心到中指指尖大約 1.3 個手掌
        if self.direction == "up":
            return y - reach < -0.1 * self.size or y < 0.5 * self.size
        if self.direction == "down":
            return y + 0.8 * self.size > 1.0
        half = 0.7 * self.size / ASPECT
        return x - half < 0.0 if self.direction == "left" else x + half > 1.0


def _stroke(s: Swipe):
    ux, uy = DIRS[s.direction]
    a = math.radians(s.angle)
    vx, vy = ux * math.cos(a) - uy * math.sin(a), ux * math.sin(a) + uy * math.cos(a)
    px, py = -vy, vx  # 垂直方向（弧）
    d = s.distance * s.size
    b = s.bow * s.size

    def pos(k: float):
        e = min_jerk(k)
        side = b * math.sin(math.pi * k)
        return (s.start[0] + (vx * d * e + px * side) / ASPECT, s.start[1] + vy * d * e + py * side)
    return pos


def _dip_time(s: Swipe) -> float:
    return 0.12 + 0.1 * s.dip if s.dip > 0 else 0.0


def stroke_span(s: Swipe, t0: float = 0.0, lead_in: float = 0.4) -> tuple[float, float]:
    """:func:`swipe_frames` 裡真的在滑的那一段（秒）：手舉起來、停住武裝、先沉一下之後。"""
    start = t0 + 0.3 + lead_in + s.hold + _dip_time(s)
    return start, start + s.duration


def swipe_frames(s: Swipe, seed: int = 0, noise: float = 0.02, fps: float = 30.0, t0: float = 0.0,
                 lead_in: float = 0.4) -> list[Frame]:
    """一次滑動的完整過程：手從下面舉起來（放鬆→張開）→ 停住武裝 → （先沉一下）→ 滑 → 收尾。"""
    sc = Script(fps=fps, seed=seed, noise=noise, t0=t0)
    kw = dict(size=s.size, hand=s.hand, roll=s.roll, yaw=s.yaw)
    sx, sy = s.start
    rest = (sx, min(1.0 + 0.6 * s.size, sy + 2.0 * s.size))
    sc.gone(0.3)
    sc.add(lead_in, Track(pose=lambda k: blend("relaxed", s.pose, min(1.0, 1.4 * k)),
                          pos=lambda k: (rest[0] + (sx - rest[0]) * min_jerk(k), rest[1] + (sy - rest[1]) * min_jerk(k)),
                          **kw))
    # 停住：手會有一點慢慢的飄（不是完全不動）
    rng = random.Random(seed * 7 + 1)
    drift = (rng.uniform(-0.04, 0.04) * s.size / ASPECT, rng.uniform(-0.04, 0.04) * s.size)
    sc.add(s.hold, Track(pose=s.pose, pos=lambda k: (sx + drift[0] * k, sy + drift[1] * k), **kw))
    start = (sx + drift[0], sy + drift[1])
    s2 = replace(s, start=start)
    if s.dip > 0:
        ux, uy = DIRS[s.direction]
        dd = s.dip * s.size
        low = (start[0] - ux * dd / ASPECT, start[1] - uy * dd)
        dur = _dip_time(s)
        sc.add(dur, Track(pose=s.pose, pos=lambda k: (start[0] + (low[0] - start[0]) * min_jerk(k),
                                                          start[1] + (low[1] - start[1]) * min_jerk(k)), **kw))
        s2 = replace(s, start=low, distance=s.distance + s.dip)
    pos = _stroke(s2)
    curl = s.curl
    sc.add(s.duration, Track(pose=lambda k: blend(s.pose, "relaxed", curl * min(1.0, k * 1.3)), pos=pos, **kw))
    end = pos(1.0)
    last = blend(s.pose, "relaxed", curl)
    if s.after == "drop":
        sc.add(0.5, Track(pose=lambda k: blend(last, "relaxed", k),
                          pos=lambda k: (end[0], end[1] + 0.9 * min_jerk(k)), **kw))
        sc.gone(0.5)
    elif s.after == "gone":
        sc.gone(0.8)
    else:
        sc.add(0.6, Track(pose=lambda k: blend(last, "relaxed", k), pos=end, **kw))
        sc.gone(0.3)
    return sc.build()


def random_swipe(direction: str, rng: random.Random) -> Swipe:
    """一個「隨便找一個人來滑」的樣子：速度、距離、角度、手的大小與位置都照常見的範圍亂數。"""
    size = rng.uniform(0.11, 0.25)
    r = rng.random()
    distance = rng.uniform(1.0, 1.4) if r < 0.3 else rng.uniform(1.4, 2.2) if r < 0.85 else rng.uniform(2.2, 3.0)
    if direction in ("up", "down"):
        # 上下是前臂繞手肘轉：手同時往鏡頭靠，畫面上看起來走得比左右短
        distance *= 0.85
    r = rng.random()
    duration = rng.uniform(0.2, 0.45) if r < 0.4 else rng.uniform(0.45, 0.7) if r < 0.8 else rng.uniform(0.7, 0.9)
    angle = max(-28.0, min(28.0, rng.gauss(0.0, 12.0)))
    bow = rng.uniform(-0.25, 0.25)
    dip = rng.uniform(0.1, 0.3) if rng.random() < 0.4 else 0.0
    curl = rng.uniform(0.3, 0.8) if rng.random() < 0.5 else 0.0
    hold = rng.uniform(0.6, 1.2)
    hand = rng.choice(["Left", "Right"])
    roll = rng.uniform(-0.35, 0.35)
    yaw = rng.uniform(-0.3, 0.3)
    if direction == "up":
        start = (rng.uniform(0.35, 0.65), rng.uniform(0.45, min(0.85, 1.0 - 0.6 * size)))
    elif direction == "down":
        start = (rng.uniform(0.35, 0.65), rng.uniform(0.25, 0.5))
    else:
        side = 1 if direction == "right" else -1
        start = (0.5 - side * rng.uniform(0.0, 0.25), rng.uniform(0.35, 0.65))
    s = Swipe(direction, size, start, distance, duration, angle, bow, dip, curl, hold, hand, roll, yaw)
    if s.leaves_frame():
        return replace(s, after="gone")
    return replace(s, after=rng.choice(["stop", "stop", "drop"]))


def swipe_set(direction: str, n: int = 60, seed: int = 0) -> list[tuple[Swipe, list[Frame]]]:
    """``n`` 次隨機的人的滑動（含鏡頭模型）。"""
    out = []
    for i in range(n):
        rng = random.Random(f"{direction}:{seed}:{i}")
        s = random_swipe(direction, rng)
        out.append((s, camera_view(swipe_frames(s, seed=i), seed=i)))
    return out


def thumb_drift(frames: Sequence[Frame], t0: float, t1: float, closest: float = 0.2) -> list[Frame]:
    """``t0``～``t1`` 之間拇指尖往食指尖靠（中間最近：只剩 ``closest`` 個手掌，前後慢慢回去）。
    手掌、其他手指不動：滑動照樣是那一筆，只有「捏」的判斷會在中間那幾格以為捏住了。"""
    out = []
    for f in frames:
        if not (t0 <= f.t <= t1) or not f.hands:
            out.append(f)
            continue
        bump = math.sin(math.pi * (f.t - t0) / max(1e-6, t1 - t0)) ** 2
        hands = []
        for h in f.hands:
            lm = list(h.landmarks)
            palm = math.hypot((lm[9][0] - lm[0][0]) * f.aspect, lm[9][1] - lm[0][1]) or 1e-6
            ratio = math.hypot((lm[4][0] - lm[8][0]) * f.aspect, lm[4][1] - lm[8][1]) / palm
            k = max(0.0, 1.0 - closest / ratio) * bump if ratio > 0 else 0.0
            lm[4] = tuple(a + (b - a) * k for a, b in zip(lm[4], lm[8]))
            lm[3] = tuple(a + (b - a) * k * 0.5 for a, b in zip(lm[3], lm[7]))
            hands.append(Hand(tuple(lm), h.handedness, h.score))
        out.append(replace(f, hands=tuple(hands)))
    return out


def drift_swipe_set(direction: str, n: int = 60, seed: int = 0) -> list[tuple[Swipe, list[Frame]]]:
    """``n`` 次隨機的人的滑動，每一次都有一段拇指往食指靠（:func:`thumb_drift`）：在這一筆的哪裡、多長、多近都亂數
    （從起步前到收尾後；最近 0.1～0.32 個手掌＝一定低於「捏住」的 0.35）。鏡頭模型照舊。"""
    out = []
    for i in range(n):
        s = random_swipe(direction, random.Random(f"{direction}:{seed}:{i}"))
        frames = swipe_frames(s, seed=i)
        a, _ = stroke_span(s)
        rng = random.Random(f"drift:{direction}:{seed}:{i}")
        center, width = rng.uniform(0.2, 1.0), rng.uniform(0.25, 0.7)
        t0, t1 = a + (center - width / 2) * s.duration, a + (center + width / 2) * s.duration
        out.append((s, camera_view(thumb_drift(frames, t0, t1, rng.uniform(0.1, 0.32)), seed=i)))
    return out


# ---------------------------------------------------------------- 不該觸發的日常動作

def _move(pose, a, b, ease=True, **kw) -> Track:
    def pos(k):
        e = min_jerk(k) if ease else k
        return (a[0] + (b[0] - a[0]) * e, a[1] + (b[1] - a[1]) * e)
    return Track(pose=pose, pos=pos, **kw)


def _scratch_head(rng: random.Random, sc: Script, kw: dict) -> None:
    """抓頭：手從下面（放鬆、半握）舉到頭頂（畫面上緣），抓幾下，放下來。"""
    x = rng.uniform(0.3, 0.7)
    top = (x, rng.uniform(0.02, 0.15))
    sc.gone(0.3)
    sc.add(rng.uniform(0.4, 0.7), _move(lambda k: blend("relaxed", "claw", k), (x, 1.1), top, **kw))
    sc.add(rng.uniform(0.6, 1.0), Track(pose="claw", pos=lambda k: (top[0] + 0.02 * math.sin(k * 25), top[1]), **kw))
    sc.add(0.5, _move(lambda k: blend("claw", "relaxed", k), top, (x, 1.15), **kw))
    sc.gone(0.4)


def _reach_cup(rng: random.Random, sc: Script, kw: dict) -> None:
    """拿杯子：手從桌面附近（放鬆）伸到旁邊，張開準備抓、停一下、握住，收回來。"""
    side = rng.choice([-1, 1])
    a = (0.5 + rng.uniform(-0.1, 0.1), rng.uniform(0.6, 0.8))
    b = (0.5 + side * rng.uniform(0.3, 0.45), a[1] + rng.uniform(0.05, 0.2))
    sc.gone(0.3)
    sc.add(rng.uniform(0.3, 0.5), Track(pose="relaxed", pos=a, **kw))
    sc.add(rng.uniform(0.5, 0.9), _move(lambda k: blend("relaxed", "open_palm", min(1.0, 1.5 * k)), a, b, **kw))
    sc.add(rng.uniform(0.05, 0.25), Track(pose="open_palm", pos=b, **kw))
    sc.add(0.2, Track(pose=lambda k: blend("open_palm", "fist", k), pos=b, **kw))
    sc.add(rng.uniform(0.5, 0.8), _move("fist", b, a, **kw))
    sc.gone(0.3)


def _wave_hello(rng: random.Random, sc: Script, kw: dict) -> None:
    """揮手打招呼：舉起手（可能先停一下，比武裝短），左右揮 2～3 下，放下。"""
    at = (rng.uniform(0.35, 0.65), rng.uniform(0.3, 0.5))
    size = kw["size"]
    sc.gone(0.3)
    sc.add(0.4, _move(lambda k: blend("relaxed", "open_palm", k), (at[0], 1.1), at, **kw))
    pause = rng.uniform(0.0, 0.35)
    if pause:
        sc.add(pause, Track(pose="open_palm", pos=at, **kw))
    amp = rng.uniform(0.6, 1.3) * size / ASPECT
    cycles = rng.uniform(2.0, 3.0)
    dur = cycles / rng.uniform(2.0, 3.2)
    sc.add(dur, Track(pose="open_palm", pos=lambda k: (at[0] + amp * math.sin(2 * math.pi * cycles * k), at[1]), **kw))
    sc.add(0.5, _move(lambda k: blend("open_palm", "relaxed", k), at, (at[0], 1.15), **kw))
    sc.gone(0.4)


def _lower_hand(rng: random.Random, sc: Script, kw: dict) -> None:
    """舉著張開的手（例如「等一下」、或是武裝了又不想滑）然後放下：**會武裝**，接著往下離開畫面。"""
    at = (rng.uniform(0.35, 0.65), rng.uniform(0.35, 0.6))
    sc.gone(0.3)
    sc.add(0.4, _move(lambda k: blend("relaxed", "open_palm", k), (at[0], 1.1), at, **kw))
    sc.add(rng.uniform(0.7, 1.4), Track(pose="open_palm", pos=at, **kw))
    end = (at[0] + rng.uniform(-0.1, 0.1), 1.25)
    sc.add(rng.uniform(0.4, 0.9), _move(lambda k: blend("open_palm", "relaxed", k), at, end, **kw))
    sc.gone(0.5)


def _armed_adjust(rng: random.Random, sc: Script, kw: dict) -> None:
    """武裝了、沒有要滑：手慢慢挪一下位置、手指放鬆、再放下（坐姿調整、講話時比手畫腳）。"""
    at = (rng.uniform(0.35, 0.65), rng.uniform(0.4, 0.65))
    size = kw["size"]
    sc.gone(0.3)
    sc.add(0.4, _move(lambda k: blend("relaxed", "open_palm", k), (at[0], 1.1), at, **kw))
    sc.add(rng.uniform(0.6, 1.0), Track(pose="open_palm", pos=at, **kw))
    ang = rng.uniform(0, 2 * math.pi)
    d = rng.uniform(0.5, 1.2) * size
    b = (at[0] + math.cos(ang) * d / ASPECT, at[1] + math.sin(ang) * d)
    sc.add(rng.uniform(0.5, 0.9), _move(lambda k: blend("open_palm", "relaxed", k), at, b, **kw))
    sc.add(0.5, Track(pose="relaxed", pos=b, **kw))
    sc.add(0.5, _move("relaxed", b, (b[0], 1.15), **kw))
    sc.gone(0.4)


def _fidget(rng: random.Random, sc: Script, kw: dict) -> None:
    """講話時比手畫腳：手（大多是放鬆的）在畫面中間隨意晃 2～3 秒。"""
    pts = [(rng.uniform(0.3, 0.7), rng.uniform(0.35, 0.75)) for _ in range(5)]
    sc.gone(0.2)
    for a, b in zip(pts, pts[1:]):
        pose = rng.choice(["relaxed", "relaxed", "open_palm", "point"])
        sc.add(rng.uniform(0.25, 0.6), _move(pose, a, b, **kw))
    sc.gone(0.3)


NEGATIVES = {
    "scratch_head": _scratch_head, "reach_cup": _reach_cup, "wave_hello": _wave_hello,
    "lower_hand": _lower_hand, "armed_adjust": _armed_adjust, "fidget": _fidget,
}


def negative_set(n_each: int = 30, seed: int = 0) -> list[tuple[str, list[Frame]]]:
    out = []
    for name, fn in NEGATIVES.items():
        for i in range(n_each):
            rng = random.Random(f"{name}:{seed}:{i}")
            kw = dict(size=rng.uniform(0.11, 0.24), hand=rng.choice(["Left", "Right"]),
                      roll=rng.uniform(-0.3, 0.3), yaw=rng.uniform(-0.3, 0.3))
            sc = Script(seed=i, noise=0.02)
            fn(rng, sc, kw)
            out.append((name, camera_view(sc.build(), seed=i)))
    return out




# ================================================================ v0.4.0 驗收（P14）：日常動作、難的條件、比較像真人的捏
#
# docs/plans/v040-experience.md 第 4 節（現實世界的問題）與 5.5（A1～A18）。上面的 NEGATIVES 不動（test_swipe_realism 的數字靠它）；
# 這裡是另一套比較完整的「一般人在鏡頭前做的事」，每一種一個函式 ``fn(rng, sc, kw)``，往 :class:`Script` 加幾段。
# ``kw``＝這一次的手（``size``、``hand``、``roll``、``yaw``），跟 NEGATIVES 一樣。全部決定性：同一個 seed 一定是同一段。
#
# 用法：:func:`everyday_stream`（一種動作連著做 N 秒）、:func:`everyday_session`（全部接起來）、:data:`CONDITIONS`（暗、模糊、
# 掉格、左撇子）、:func:`condition_swipe_set`（同樣的條件下的滑動）、:func:`pinch_set`（快捏快放／捏住調位置）。
# ``tests/test_everyday.py`` 拿它量 A1～A7、A16、A17；``tools/acceptance_report.py`` 印成一張表。

FACE_ZONE = (0.30, 0.00, 0.70, 0.45)  # 4.1 預設的「頭的區域」（presence 的 face_zone 沒校正時）：x0, y0, x1, y1

# 不在目錄裡的手型（日常動作用）：角度的意思見 synth.Pose
_BENT = (40.0, 55.0, 30.0)
CUP_GRIP = Pose({"index": (25.0, 50.0, 30.0), "middle": (28.0, 52.0, 30.0), "ring": (30.0, 55.0, 32.0),
                 "pinky": (32.0, 55.0, 32.0)}, (60.0, 30.0, 10.0, 10.0, 45.0))          # 握杯子：四指彎成 C、拇指對著
PHONE_GRIP = Pose({"index": (55.0, 60.0, 30.0), "middle": (58.0, 65.0, 30.0), "ring": (62.0, 70.0, 35.0),
                   "pinky": (65.0, 70.0, 35.0)}, (35.0, 50.0, 10.0, 8.0, 45.0))         # 拿手機：四指包著、拇指在螢幕上
PHONE_SCROLL = Pose(PHONE_GRIP.fingers, (22.0, 62.0, 35.0, 30.0, 40.0))                # 拇指往下滑螢幕
TYPING = Pose({"index": _BENT, "middle": (45.0, 60.0, 30.0), "ring": (45.0, 60.0, 30.0),
               "pinky": (50.0, 60.0, 30.0)}, (30.0, 30.0, 20.0, 15.0, 40.0))            # 打字：手指半彎
KEY_PRESS = Pose({"index": (60.0, 75.0, 40.0), "middle": (60.0, 75.0, 40.0), "ring": (55.0, 70.0, 35.0),
                  "pinky": (55.0, 65.0, 35.0)}, (25.0, 45.0, 35.0, 25.0, 40.0))         # 按下去（拇指按空白鍵時靠近食指）


def _face_size(rng: random.Random, kw: dict) -> float:
    """手碰到臉、頭的時候跟臉一樣遠：比在胸前操作時小（4.1：< 這個人的 0.75 倍）。"""
    return kw["size"] * rng.uniform(0.55, 0.75)


def _osc(amp: float, freq: float, dur: float, phase: float = 0.0):
    return lambda k: amp * math.sin(2 * math.pi * freq * dur * k + phase)


def _out_bottom(rng: random.Random, sc: Script, last, at, kw: dict, dur=(0.4, 0.7)) -> None:
    """手放下、從畫面下緣出去。"""
    end = (at[0] + rng.uniform(-0.08, 0.08), 1.2)
    sc.add(rng.uniform(*dur), _move(lambda k: blend(last, "relaxed", k), at, end, **kw))
    sc.gone(rng.uniform(0.3, 0.8))


def _ev_scratch_head(rng: random.Random, sc: Script, kw: dict) -> None:
    """抓頭（4.1）：手從下面舉到頭的區域（跟臉一樣遠＝比較小），手指彎成爪子抓 1～2.5 秒、手腕來回晃，放下。
    一半的時候抓的是頭側（太陽穴、耳後），手會歪一點。"""
    k = dict(kw, size=_face_size(rng, kw))
    side = rng.random() < 0.5
    x = rng.uniform(0.38, 0.62) if not side else rng.choice([rng.uniform(0.3, 0.38), rng.uniform(0.62, 0.7)])
    top = (x, rng.uniform(0.04, 0.2) if not side else rng.uniform(0.15, 0.3))
    if side:
        k["roll"] = kw["roll"] + rng.choice([-1, 1]) * rng.uniform(0.3, 0.8)
    sc.gone(rng.uniform(0.2, 0.6))
    sc.add(rng.uniform(0.4, 0.7), _move(lambda q: blend("relaxed", "claw", q), (x, 1.1), top, **k))
    dur, freq = rng.uniform(1.0, 2.5), rng.uniform(3.0, 5.0)
    amp = rng.uniform(0.15, 0.4) * k["size"]
    wob = _osc(amp, freq, dur)
    curl = _osc(0.3, freq, dur, 1.0)
    sc.add(dur, Track(pose=lambda q: blend("claw", "relaxed", 0.3 + curl(q)), pos=lambda q: (top[0] + wob(q) / ASPECT, top[1]),
                      **k))
    _out_bottom(rng, sc, "claw", top, k)


def _ev_adjust_glasses(rng: random.Random, sc: Script, kw: dict) -> None:
    """推眼鏡（4.1）：一半是食指推鼻樑（往上推一點點），一半是拇指＋食指捏著鏡框調一下——都在臉的區域、手比較小、
    第二種就是「捏」的手型（工具列導覽與空中滑鼠最怕的那一種）。"""
    k = dict(kw, size=_face_size(rng, kw))
    s = k["size"]
    bx, by = rng.uniform(0.44, 0.56), rng.uniform(0.2, 0.32)
    sc.gone(rng.uniform(0.2, 0.6))
    if rng.random() < 0.5:
        below = (bx, by + 0.3 * s)
        up = (bx, below[1] - rng.uniform(0.2, 0.45) * s)
        sc.add(rng.uniform(0.35, 0.6), _move(lambda q: blend("relaxed", "point", q), (bx, 1.1), below, **k))
        sc.add(rng.uniform(0.15, 0.3), _move("point", below, up, **k))
        sc.add(rng.uniform(0.1, 0.4), Track(pose="point", pos=up, **k))
        last, end = "point", up
    else:
        at = (bx + rng.choice([-1, 1]) * rng.uniform(0.06, 0.12), by + rng.uniform(-0.03, 0.03))
        lift = rng.uniform(0.1, 0.3) * s
        sc.add(rng.uniform(0.35, 0.6), _move(lambda q: blend("relaxed", "pinch", min(1.0, 1.3 * q)), (at[0], 1.1), at, **k))
        sc.add(rng.uniform(0.3, 0.9), Track(pose="pinch", pos=lambda q: (at[0], at[1] - lift * min_jerk(q)), **k))
        end = (at[0], at[1] - lift)
        sc.add(rng.uniform(0.1, 0.2), Track(pose=lambda q: blend("pinch", "relaxed", q), pos=end, **k))
        last = "relaxed"
    _out_bottom(rng, sc, last, end, k)


def _ev_brush_hair(rng: random.Random, sc: Script, kw: dict) -> None:
    """撥頭髮（4.1）：張開的手舉到額頭、往旁邊往後撥過頭頂（常常撥出畫面上緣），手指邊撥邊彎。
    大多數人舉起來就撥；少數會在額頭停一下（想事情）——那一下跟「準備」很像。"""
    k = dict(kw, size=_face_size(rng, kw))
    s = k["size"]
    a = (rng.uniform(0.42, 0.58), rng.uniform(0.12, 0.25))
    side = rng.choice([-1, 1])
    b = (a[0] + side * rng.uniform(1.0, 2.2) * s / ASPECT, a[1] - rng.uniform(0.3, 1.0) * s)
    sc.gone(rng.uniform(0.2, 0.6))
    sc.add(rng.uniform(0.35, 0.6), _move(lambda q: blend("relaxed", "open_palm", min(1.0, 1.4 * q)), (a[0], 1.1), a, **k))
    pause = rng.uniform(0.35, 0.7) if rng.random() < 0.15 else rng.uniform(0.0, 0.3)
    if pause > 0.04:
        sc.add(pause, Track(pose="open_palm", pos=a, **k))
    sc.add(rng.uniform(0.3, 0.6), _move(lambda q: blend("open_palm", "claw", q), a, b, **k))
    if rng.random() < 0.5:
        sc.gone(rng.uniform(0.4, 0.8))   # 撥到頭後面：手在畫面外放下
    else:
        _out_bottom(rng, sc, "claw", b, k)


def _ev_drink(rng: random.Random, sc: Script, kw: dict) -> None:
    """拿杯子喝水（4.4）：手從桌上伸到旁邊（張開準備抓）、握住（C 形）、舉到嘴邊喝 1～3 秒（握著、被杯子擋住所以模型沒把握）、
    放回去、放開（張開一下）、收手。伸手很快（> 4 個手掌／秒），收手是張開的手橫著走。"""
    side = rng.choice([-1, 1])
    rest = (0.5 + rng.uniform(-0.1, 0.1), rng.uniform(0.65, 0.85))
    cup = (0.5 + side * rng.uniform(0.25, 0.42), min(0.92, rest[1] + rng.uniform(0.0, 0.12)))
    mouth = (rng.uniform(0.45, 0.55), rng.uniform(0.33, 0.43))
    held = dict(kw, score=rng.uniform(0.6, 0.85))
    near = dict(held, size=_face_size(rng, kw))
    sc.gone(rng.uniform(0.2, 0.5))
    sc.add(rng.uniform(0.3, 0.8), Track(pose="relaxed", pos=rest, **kw))
    sc.add(rng.uniform(0.3, 0.6), _move(lambda q: blend("relaxed", "open_palm", min(1.0, 1.5 * q)), rest, cup, **kw))
    sc.add(rng.uniform(0.05, 0.25), Track(pose="open_palm", pos=cup, **kw))
    sc.add(0.2, Track(pose=lambda q: blend("open_palm", CUP_GRIP, q), pos=cup, **kw))
    s0, s1 = kw["size"], near["size"]
    sc.add(rng.uniform(0.5, 0.9), _move(CUP_GRIP, cup, mouth, **dict(held, size=lambda q: s0 + (s1 - s0) * min_jerk(q))))
    sip = rng.uniform(1.0, 3.0)
    tilt = _osc(0.15, 0.5, sip)
    sc.add(sip, Track(pose=CUP_GRIP, pos=mouth, **dict(near, roll=lambda q: kw["roll"] + tilt(q))))
    sc.add(rng.uniform(0.5, 0.9), _move(CUP_GRIP, mouth, cup, **dict(held, size=lambda q: s1 + (s0 - s1) * min_jerk(q))))
    sc.add(0.2, Track(pose=lambda q: blend(CUP_GRIP, "open_palm", q), pos=cup, **kw))
    sc.add(rng.uniform(0.05, 0.3), Track(pose="open_palm", pos=cup, **kw))
    sc.add(rng.uniform(0.35, 0.7), _move(lambda q: blend("open_palm", "relaxed", min(1.0, 1.5 * q)), cup, rest, **kw))
    _out_bottom(rng, sc, "relaxed", rest, kw)


def _ev_phone(rng: random.Random, sc: Script, kw: dict) -> None:
    """拿手機（4.4）：手往下伸出畫面拿手機，拿上來在胸前看 4～10 秒（四指包著、拇指一直滑螢幕；拿著東西所以模型沒把握），
    三成的時候是舉到耳邊講電話。最後放下。"""
    held = dict(kw, score=rng.uniform(0.5, 0.8), pitch=rng.uniform(0.2, 0.6))
    sc.gone(rng.uniform(0.3, 0.8))
    if rng.random() < 0.7:
        at = (rng.uniform(0.4, 0.6), rng.uniform(0.62, 0.82))
        sc.add(rng.uniform(0.4, 0.7), _move(PHONE_GRIP, (at[0], 1.15), at, **held))
        look = rng.uniform(4.0, 10.0)
        flick = rng.uniform(0.4, 0.9)
        n = look / flick
        sway = _osc(0.04 * kw["size"], 0.3, look)

        def thumb(q: float, n=n) -> Pose:
            ph = (q * n) % 1.0
            return blend(PHONE_GRIP, PHONE_SCROLL, math.sin(math.pi * min(1.0, ph / 0.4)) if ph < 0.4 else 0.0)

        sc.add(look, Track(pose=thumb, pos=lambda q: (at[0], at[1] + sway(q)), **held))
        last, end = PHONE_GRIP, at
    else:
        ear = (rng.choice([rng.uniform(0.28, 0.36), rng.uniform(0.64, 0.72)]), rng.uniform(0.22, 0.34))
        call = dict(held, size=_face_size(rng, kw), roll=kw["roll"] + rng.choice([-1, 1]) * rng.uniform(0.3, 0.7))
        sc.add(rng.uniform(0.6, 1.0), _move(PHONE_GRIP, (ear[0], 1.15), ear, **call))
        sc.add(rng.uniform(3.0, 6.0), Track(pose=PHONE_GRIP, pos=ear, **call))
        last, end = PHONE_GRIP, ear
        held = call
    _out_bottom(rng, sc, last, end, held)


def _ev_typing(rng: random.Random, sc: Script, kw: dict) -> None:
    """打字（4.4）：兩隻手在畫面最下面（常常只看得到一半）、手背朝上（手指朝鏡頭，看起來很短）、手指一直動、手左右挪；
    偶爾一隻手抬起來按上面一排或伸去拿滑鼠，拇指按空白鍵時會靠近食指。4～10 秒。"""
    s = kw["size"] * rng.uniform(0.9, 1.15)
    base = {"Left": (rng.uniform(0.28, 0.4), rng.uniform(0.86, 0.97)),
            "Right": (rng.uniform(0.6, 0.72), rng.uniform(0.86, 0.97))}
    pitch = rng.uniform(0.9, 1.3)
    total = rng.uniform(4.0, 10.0)
    sc.gone(rng.uniform(0.2, 0.5))
    t = 0.0
    pos = dict(base)
    while t < total:
        dur = rng.uniform(0.3, 0.8)
        tracks = []
        for name in ("Left", "Right"):
            a = pos[name]
            lift = rng.random() < 0.12
            b = (base[name][0] + rng.uniform(-0.05, 0.05), base[name][1] - (rng.uniform(0.3, 0.8) * s if lift else 0.0)
                 + rng.uniform(-0.02, 0.02))
            pos[name] = b if not lift else base[name]
            f1, ph = rng.uniform(4.0, 8.0), rng.uniform(0, 6.28)
            space = rng.random() < 0.15

            def pose(q, f1=f1, ph=ph, dur=dur, space=space):
                press = 0.5 + 0.5 * math.sin(2 * math.pi * f1 * dur * q + ph)
                return blend(TYPING, KEY_PRESS, press if not space else max(press, 0.8))

            def at(q, a=a, b=b, lift=lift):
                if lift:  # 抬起來按上面一排又放回去
                    e = math.sin(math.pi * q)
                    return (a[0] + (b[0] - a[0]) * e, a[1] + (b[1] - a[1]) * e)
                e = min_jerk(q)
                return (a[0] + (b[0] - a[0]) * e, a[1] + (b[1] - a[1]) * e)
            tracks.append(Track(pose=pose, pos=at, size=s, hand=name, pitch=pitch, roll=kw["roll"] * 0.5))
        sc.add(dur, *tracks)
        t += dur
    sc.gone(rng.uniform(0.3, 0.8))


def _ev_mouse(rng: random.Random, sc: Script, kw: dict) -> None:
    """同時用真的滑鼠（4.4）：右手（左撇子是左手）在畫面右下角握著滑鼠，手背朝上、小範圍移動，食指按下去又放開（點擊）。"""
    right = not kw["hand"].lower().startswith("l")
    home = (rng.uniform(0.72, 0.88) if right else rng.uniform(0.12, 0.28), rng.uniform(0.82, 0.95))
    k = dict(kw, pitch=rng.uniform(0.9, 1.3), size=kw["size"] * rng.uniform(0.9, 1.1))
    sc.gone(rng.uniform(0.2, 0.5))
    a = home
    for _ in range(rng.randint(4, 10)):
        b = (home[0] + rng.uniform(-0.08, 0.08), home[1] + rng.uniform(-0.04, 0.04))
        sc.add(rng.uniform(0.2, 0.7), _move(TYPING, a, b, **k))
        if rng.random() < 0.6:
            sc.add(rng.uniform(0.12, 0.25), Track(pose=lambda q: blend(TYPING, KEY_PRESS, math.sin(math.pi * q)), pos=b, **k))
        a = b
    sc.gone(rng.uniform(0.3, 0.8))


_TALK_POSES = (("relaxed", 0.35), ("open_palm", 0.25), ("point", 0.15), ("pinch", 0.1), ("present", 0.15))


def _talk_pose(rng: random.Random) -> str:
    r = rng.random()
    for name, p in _TALK_POSES:
        if r < p:
            return name
        r -= p
    return "relaxed"


def _ev_talk(rng: random.Random, sc: Script, kw: dict) -> None:
    """視訊會議裡講話比手畫腳（4.5）：一隻（七成）或兩隻手在胸前一拍一拍地比——放鬆的、張開的、指的、捏著強調的、攤開手掌的，
    每一拍動 0.2～1.2 個手掌（2～10 公分）、停不到 0.45 秒而且停的時候也在飄（講話的手不會停住 0.5 秒）；4～10 秒。
    換手型都在手動的時候。"""
    two = rng.random() < 0.3
    s = kw["size"]
    total = rng.uniform(4.0, 10.0)
    hands = ("Left", "Right") if two else (kw["hand"],)
    home = {"Left": (rng.uniform(0.3, 0.45), rng.uniform(0.5, 0.75)), "Right": (rng.uniform(0.55, 0.7), rng.uniform(0.5, 0.75))}
    if not two:
        home[kw["hand"]] = (rng.uniform(0.4, 0.6), rng.uniform(0.5, 0.75))
    pos = dict(home)
    pose = {h: "relaxed" for h in hands}
    sc.gone(rng.uniform(0.2, 0.5))
    sc.add(rng.uniform(0.4, 0.6), *[_move("relaxed", (home[h][0], 1.1), home[h], size=s, hand=h, roll=kw["roll"])
                                    for h in hands])
    t = 0.0
    while t < total:
        dur = rng.uniform(0.15, 0.5)
        nxt = _talk_pose(rng)
        tracks = []
        for h in hands:
            a = pos[h]
            ang = rng.uniform(0, 2 * math.pi)
            d = rng.uniform(0.2, 1.2) * s
            b = (min(0.85, max(0.15, a[0] + math.cos(ang) * d / ASPECT)),
                 min(0.85, max(0.35, a[1] + math.sin(ang) * d)))
            a_pose, b_pose = pose[h], nxt
            yaw = 0.9 if b_pose == "present" else kw["yaw"]
            pa = "open_palm" if a_pose == "present" else a_pose
            pb = "open_palm" if b_pose == "present" else b_pose
            tracks.append(_move(lambda q, pa=pa, pb=pb: blend(pa, pb, min(1.0, 2.0 * q)), a, b, size=s, hand=h,
                                roll=kw["roll"], yaw=yaw))
            pos[h], pose[h] = b, nxt
        sc.add(dur, *tracks)
        pause = rng.uniform(0.05, 0.45)
        tracks = []
        for h in hands:
            a, ang = pos[h], rng.uniform(0, 2 * math.pi)
            b = (a[0] + math.cos(ang) * rng.uniform(0.05, 0.15) * s / ASPECT, a[1] + math.sin(ang) * rng.uniform(0.05, 0.15) * s)
            tracks.append(_move("open_palm" if pose[h] == "present" else pose[h], a, b, size=s, hand=h, roll=kw["roll"],
                                yaw=0.9 if pose[h] == "present" else kw["yaw"]))
            pos[h] = b
        sc.add(pause, *tracks)
        t += dur + pause
    sc.add(rng.uniform(0.4, 0.7), *[_move(lambda q, p=("open_palm" if pose[h] == "present" else pose[h]): blend(p, "relaxed", q),
                                          pos[h], (pos[h][0], 1.2), size=s, hand=h, roll=kw["roll"]) for h in hands])
    sc.gone(rng.uniform(0.3, 0.8))


def _ev_stretch(rng: random.Random, sc: Script, kw: dict) -> None:
    """伸懶腰：兩隻手一起很快舉過頭（張開、手出了畫面上緣）停 1～2.5 秒再放下來（四成）；
    兩手抱在頭後面、手肘張開 2～4 秒（四成：手在畫面上緣、只看得到一部分）；十指交扣往上推（兩成：兩個拳頭疊在一起）。"""
    s = kw["size"]
    sc.gone(rng.uniform(0.2, 0.5))
    v = rng.random()
    xs = {"Left": rng.uniform(0.28, 0.42), "Right": rng.uniform(0.58, 0.72)}
    if v < 0.4:
        up = rng.uniform(0.5, 0.8)
        sc.add(up, *[_move(lambda q: blend("relaxed", "open_palm", min(1.0, 1.6 * q)), (x, 1.15), (x, -0.35), size=s, hand=h,
                           roll=kw["roll"]) for h, x in xs.items()])
        sc.gone(rng.uniform(1.0, 2.5))
        sc.add(rng.uniform(0.4, 0.7), *[_move(lambda q: blend("open_palm", "relaxed", q), (x, -0.35), (x + 0.05, 1.2), size=s,
                                              hand=h, roll=kw["roll"]) for h, x in xs.items()])
    elif v < 0.8:
        k = _face_size(rng, kw)
        at = {"Left": (rng.uniform(0.3, 0.4), rng.uniform(0.03, 0.15)), "Right": (rng.uniform(0.6, 0.7), rng.uniform(0.03, 0.15))}
        rolls = {"Left": 1.2, "Right": -1.2}
        sc.add(rng.uniform(0.6, 1.0), *[_move(lambda q: blend("relaxed", "claw", q), (at[h][0], 1.15), at[h], size=k, hand=h,
                                              roll=rolls[h]) for h in at])
        hold = rng.uniform(2.0, 4.0)
        sc.add(hold, *[Track(pose="claw", pos=at[h], size=k, hand=h, roll=rolls[h], score=0.75) for h in at])
        sc.add(rng.uniform(0.5, 0.8), *[_move(lambda q: blend("claw", "relaxed", q), at[h], (at[h][0], 1.2), size=k, hand=h,
                                              roll=rolls[h]) for h in at])
    else:
        top = (rng.uniform(0.45, 0.55), rng.uniform(0.02, 0.12))
        sc.add(rng.uniform(0.6, 0.9), *[_move("fist", (top[0] + d, 1.15), (top[0] + d, top[1]), size=s, hand=h, score=0.7)
                                        for h, d in (("Left", -0.04), ("Right", 0.04))])
        sc.add(rng.uniform(1.0, 2.0), *[Track(pose="fist", pos=(top[0] + d, top[1]), size=s, hand=h, score=0.7)
                                        for h, d in (("Left", -0.04), ("Right", 0.04))])
        sc.add(rng.uniform(0.5, 0.8), *[_move("fist", (top[0] + d, top[1]), (top[0] + d, 1.2), size=s, hand=h)
                                        for h, d in (("Left", -0.04), ("Right", 0.04))])
    sc.gone(rng.uniform(0.3, 0.8))


def _ev_second_person(rng: random.Random, sc: Script, kw: dict) -> None:
    """兩人入鏡（4.6）：後面的人（手只有你的 0.35～0.55 倍大）揮手、指螢幕、走過去，或舉手張開停一下再揮（跟別人打招呼）；
    你自己的手沒在比手勢（一半放在下面休息、一半根本不在畫面裡）。"""
    owner = kw["hand"]
    other = "Left" if owner.lower().startswith("r") else "Right"
    far = dict(size=kw["size"] * rng.uniform(0.35, 0.55), hand=other, roll=rng.uniform(-0.3, 0.3), yaw=rng.uniform(-0.3, 0.3))
    fs = far["size"]
    rest = dict(kw)
    rest_at = (rng.uniform(0.4, 0.6), rng.uniform(0.82, 0.92))
    with_owner = rng.random() < 0.5
    sc.gone(rng.uniform(0.2, 0.5))
    v = rng.random()
    x0 = rng.uniform(0.15, 0.85)
    y0 = rng.uniform(0.2, 0.55)

    def both(dur, far_track):
        if with_owner:
            sc.add(dur, far_track, Track(pose="relaxed", pos=rest_at, **rest))
        else:
            sc.add(dur, far_track)

    if v < 0.25:      # 揮手
        both(0.4, _move(lambda q: blend("relaxed", "open_palm", q), (x0, y0 + 4 * fs), (x0, y0), **far))
        cyc, dur = rng.uniform(2.0, 4.0), rng.uniform(1.0, 2.0)
        both(dur, Track(pose="open_palm", pos=lambda q: (x0 + 1.2 * fs / ASPECT * math.sin(2 * math.pi * cyc * q), y0), **far))
    elif v < 0.5:     # 指螢幕
        both(0.5, _move(lambda q: blend("relaxed", "point", q), (x0, y0 + 4 * fs), (x0, y0), **far))
        wob = _osc(0.3 * fs, 0.7, 2.0)
        both(rng.uniform(1.0, 2.5), Track(pose="point", pos=lambda q: (x0 + wob(q) / ASPECT, y0), **far))
    elif v < 0.75:    # 走過去
        xa, xb = (0.05, 0.95) if rng.random() < 0.5 else (0.95, 0.05)
        both(rng.uniform(1.0, 2.0), _move("relaxed", (xa, y0 + 0.2), (xb, y0 + 0.2), ease=False, **far))
    else:             # 舉手張開停一下，再往旁邊揮過去（跟別人打招呼）
        both(0.4, _move(lambda q: blend("relaxed", "open_palm", q), (x0, y0 + 4 * fs), (x0, y0), **far))
        both(rng.uniform(0.6, 1.0), Track(pose="open_palm", pos=(x0, y0), **far))
        dx = rng.choice([-1, 1]) * rng.uniform(1.5, 3.0) * fs / ASPECT
        both(rng.uniform(0.25, 0.45), _move("open_palm", (x0, y0), (x0 + dx, y0 - rng.uniform(0.0, 0.5) * fs), **far))
        both(0.4, Track(pose="open_palm", pos=(x0 + dx, y0), **far))
    sc.gone(rng.uniform(0.3, 0.8))


def _ev_reposition(rng: random.Random, sc: Script, kw: dict) -> None:
    """調整坐姿、動到鏡頭（4.2）：(a) 手放在胸前沒在比（四成是張開的），人往前傾再靠回去——手變大 1.3～1.6 倍、位置跟著移；
    (b) 兩手抓著筆電螢幕上緣調角度——兩隻很大的手在畫面左右上角、只看得到一部分，整個畫面一起上下移 0.1～0.3。"""
    s = kw["size"]
    sc.gone(rng.uniform(0.2, 0.5))
    if rng.random() < 0.6:
        pose = "open_palm" if rng.random() < 0.4 else "relaxed"
        a = (rng.uniform(0.4, 0.6), rng.uniform(0.62, 0.78))
        grow = rng.uniform(1.3, 1.6)
        b = (a[0] + rng.uniform(-0.05, 0.05), a[1] + rng.uniform(0.05, 0.15))
        sc.add(rng.uniform(0.4, 0.6), _move(lambda q: blend("relaxed", pose, q), (a[0], 1.15), a, **kw))
        sc.add(rng.uniform(0.3, 1.0), Track(pose=pose, pos=a, **kw))
        lean = rng.uniform(1.0, 2.0)
        sc.add(lean, _move(pose, a, b, **dict(kw, size=lambda q: s * (1 + (grow - 1) * min_jerk(q)))))
        sc.add(rng.uniform(1.0, 2.0), Track(pose=pose, pos=b, **dict(kw, size=s * grow)))
        sc.add(rng.uniform(1.0, 2.0), _move(pose, b, a, **dict(kw, size=lambda q: s * (grow - (grow - 1) * min_jerk(q)))))
        _out_bottom(rng, sc, pose, a, kw)
    else:
        big = rng.uniform(0.25, 0.35)
        y = rng.uniform(0.12, 0.3)
        dy = rng.choice([-1, 1]) * rng.uniform(0.1, 0.3)
        at = {"Left": rng.uniform(0.0, 0.08), "Right": rng.uniform(0.92, 1.0)}
        rolls = {"Left": -0.6, "Right": 0.6}
        sc.add(rng.uniform(0.3, 0.5), *[_move("claw", (x, 1.2), (x, y), size=big, hand=h, roll=rolls[h]) for h, x in at.items()])
        sc.add(rng.uniform(0.5, 1.0), *[_move("claw", (x, y), (x, y + dy), size=big, hand=h, roll=rolls[h]) for h, x in at.items()])
        sc.add(rng.uniform(0.2, 0.5), *[Track(pose="claw", pos=(x, y + dy), size=big, hand=h, roll=rolls[h]) for h, x in at.items()])
        sc.add(rng.uniform(0.3, 0.5), *[_move("relaxed", (x, y + dy), (x, 1.25), size=big, hand=h, roll=rolls[h])
                                        for h, x in at.items()])
        sc.gone(rng.uniform(0.3, 0.8))


def _ev_rest_chin(rng: random.Random, sc: Script, kw: dict) -> None:
    """托腮（4.1、4.8）：手撐著下巴或臉頰 3～8 秒（握拳、放鬆、或食指沿著臉頰往上），講話時下巴動、手跟著一點一點動。"""
    k = dict(kw, size=_face_size(rng, kw))
    pose = rng.choice(["fist", "relaxed", "point", "l_shape"])
    at = (rng.uniform(0.42, 0.6), rng.uniform(0.36, 0.48))
    sc.gone(rng.uniform(0.2, 0.5))
    sc.add(rng.uniform(0.5, 0.8), _move(lambda q: blend("relaxed", pose, q), (at[0], 1.15), at, **k))
    dur = rng.uniform(3.0, 8.0)
    jaw = _osc(0.08 * k["size"], rng.uniform(1.0, 2.0), dur)
    sc.add(dur, Track(pose=pose, pos=lambda q: (at[0], at[1] + jaw(q)), **k))
    _out_bottom(rng, sc, pose, at, k)


def _ev_tired(rng: random.Random, sc: Script, kw: dict) -> None:
    """累了（4.8）：手肘放在桌上、手撐著或垂著（張開的手慢慢往下沉），偶爾甩甩手放鬆手腕（很快、幅度小）。"""
    at = (rng.uniform(0.35, 0.65), rng.uniform(0.6, 0.75))
    pose = "open_palm" if rng.random() < 0.5 else "relaxed"
    sink = rng.uniform(0.4, 1.0) * kw["size"]
    sc.gone(rng.uniform(0.2, 0.5))
    sc.add(rng.uniform(0.5, 0.8), _move(lambda q: blend("relaxed", pose, q), (at[0], 1.15), at, **kw))
    sc.add(rng.uniform(2.0, 5.0), _move(pose, at, (at[0], at[1] + sink), **kw))
    end = (at[0], at[1] + sink)
    if rng.random() < 0.5:
        dur, f = rng.uniform(0.5, 1.0), rng.uniform(4.0, 6.0)
        shake = _osc(rng.uniform(0.2, 0.4) * kw["size"], f, dur)
        sc.add(dur, Track(pose="relaxed", pos=lambda q: (end[0] + shake(q) / ASPECT, end[1]), **kw))
    _out_bottom(rng, sc, "relaxed", end, kw)


EVERYDAY = {
    "scratch_head": _ev_scratch_head, "adjust_glasses": _ev_adjust_glasses, "brush_hair": _ev_brush_hair,
    "drink": _ev_drink, "phone": _ev_phone, "typing": _ev_typing, "talk": _ev_talk, "stretch": _ev_stretch,
    "second_person": _ev_second_person, "reposition": _ev_reposition, "rest_chin": _ev_rest_chin, "mouse": _ev_mouse,
    "tired": _ev_tired,
}
"""日常動作（名字 → 產生器）。A3 的清單（抓頭、推眼鏡、撥頭髮、拿杯子、拿手機、打字、講話比手畫腳、伸懶腰、兩人入鏡）
加上調整坐姿、托腮、用真的滑鼠、累了。"""


# ---------------------------------------------------------------- 難的條件（4.7、4.9）

def _cond_none(frames: list[Frame], seed: int) -> list[Frame]:
    return camera_view(frames, seed=seed)


def _cond_low_light(frames: list[Frame], seed: int) -> list[Frame]:
    """暗：雜訊多一倍、模型沒把握（分數 ×0.75）、一成的格子沒看到手（產生的時候就是 15 fps，見 :data:`CONDITION_FPS`）。"""
    return camera_view(_drop(dim(frames, noise=0.025, score=0.75, seed=seed), 0.1, seed=seed + 1), seed=seed)


def _cond_blur(frames: list[Frame], seed: int) -> list[Frame]:
    """動態模糊：手掌 3 個／秒就開始掉格，最多掉六成（便宜鏡頭、背光）。"""
    return camera_view(frames, blur_from=3.0, blur_span=6.0, blur_max=0.6, seed=seed)


def _cond_dropouts(frames: list[Frame], seed: int) -> list[Frame]:
    """掉格：每 3 格掉 1 格，再加上一陣一陣的（平均每 3 秒一次、每次 3～10 格）。"""
    return camera_view(drop_bursts(drop_every(frames, 3), per_second=0.33, seed=seed), seed=seed)


def _cond_left_handed(frames: list[Frame], seed: int) -> list[Frame]:
    """左撇子：同一段右手的動作，左右鏡像、換成左手。"""
    return camera_view(mirror(frames), seed=seed)


def flip_labels(frames: Sequence[Frame], seed: int = 0, still: float = 0.03, moving: float = 0.4,
                fast_from: float = 3.0) -> list[Frame]:
    """MediaPipe 的左右手是每一格各自猜的：手一動（動態模糊、側面）就常常說反（2026-12-23 擁有者：「同一隻手上下拉，
    它一直換來換去」）。手掌每秒 ``fast_from`` 個手掌以上的格子 ``moving`` 的機會說反，其他的 ``still``。
    位置照實際的手算（說反的格子也一樣）。"""
    rng = random.Random(f"flip:{seed}")
    prev: dict[str, tuple[float, float, float]] = {}
    out = []
    for f in frames:
        hands = []
        for h in f.hands:
            pts = h.landmarks
            cx = sum(pts[i][0] for i in (0, 5, 9, 13, 17)) / 5 * f.aspect
            cy = sum(pts[i][1] for i in (0, 5, 9, 13, 17)) / 5
            palm = math.hypot((pts[9][0] - pts[0][0]) * f.aspect, pts[9][1] - pts[0][1]) or 1e-6
            speed = 0.0
            if h.handedness in prev and f.t > prev[h.handedness][0]:
                pt, px, py = prev[h.handedness]
                speed = math.hypot(cx - px, cy - py) / (f.t - pt) / palm
            prev[h.handedness] = (f.t, cx, cy)
            if rng.random() < (moving if speed >= fast_from else still):
                h = replace(h, handedness="Left" if h.handedness == "Right" else "Right")
            hands.append(h)
        out.append(replace(f, hands=tuple(hands)))
    return out


def _cond_label_flips(frames: list[Frame], seed: int) -> list[Frame]:
    """左右手說反：動的時候四成的格子、停著的時候 3%（見 :func:`flip_labels`）。"""
    return camera_view(flip_labels(frames, seed), seed=seed)


CONDITIONS = {"": _cond_none, "low_light": _cond_low_light, "blur": _cond_blur, "dropouts": _cond_dropouts,
              "left_handed": _cond_left_handed, "label_flips": _cond_label_flips}
CONDITION_FPS = {"low_light": 15.0}   # 暗的時候鏡頭自動把曝光拉長，fps 掉一半（research.md「效能」）


def everyday_clip(kind: str, seed: int = 0, i: int = 0, fps: float = 30.0, noise: float = 0.02,
                  hand: str | None = None) -> list[Frame]:
    """一段日常動作（還沒經過鏡頭模型）。``hand`` 指定是哪隻手（左撇子的條件先產生右手再鏡像）。"""
    rng = random.Random(f"everyday:{kind}:{seed}:{i}")
    kw = dict(size=rng.uniform(0.11, 0.24), hand=rng.choice(["Left", "Right"]), roll=rng.uniform(-0.3, 0.3),
              yaw=rng.uniform(-0.3, 0.3))
    if hand:
        kw["hand"] = hand
    sc = Script(fps=fps, seed=rng.randrange(1 << 30), noise=noise)
    EVERYDAY[kind](rng, sc, kw)
    return sc.build()


def everyday_stream(kind: str, seconds: float = 60.0, seed: int = 0, condition: str = "") -> list[Frame]:
    """同一種日常動作一段接一段（每段是不同的「人」與做法）做滿 ``seconds`` 秒，經過 ``condition`` 與鏡頭模型。"""
    fps = CONDITION_FPS.get(condition, 30.0)
    hand = "Right" if condition == "left_handed" else None
    clips, total, i = [], 0.0, 0
    while total < seconds:
        clip = everyday_clip(kind, seed, i, fps=fps, hand=hand)
        clips.append(clip)
        total += clip[-1].t - clip[0].t + 1 / fps
        i += 1
    return CONDITIONS[condition](concat(clips), seed)


def everyday_session(kinds: Iterable[str] | None = None, seconds_each: float = 60.0, seed: int = 0,
                     condition: str = "") -> list[tuple[str, list[Frame]]]:
    """每一種日常動作各 ``seconds_each`` 秒：[(名字, 畫面)]（A3：預設 13 種 × 60 秒）。"""
    return [(k, everyday_stream(k, seconds_each, seed, condition)) for k in (kinds or EVERYDAY)]


def minutes(frames: Sequence[Frame]) -> float:
    return (frames[-1].t - frames[0].t) / 60.0 if len(frames) > 1 else 0.0


# ---------------------------------------------------------------- 同樣的條件下的滑動（A1、A2、4.7、4.8、4.9）

def back_and_forth(n: int = 6, pause: float = 1.0, fps: float = 30.0, seed: int = 0, size: float = 0.16,
                   hand: str = "Right", stroke: float = 0.3) -> tuple[list[str], list[Frame]]:
    """同一隻手不離開畫面，上下來回滑 ``n`` 下：張開手掌停住 → 往上滑 → 停 ``pause`` 秒 → 往下滑 → …
    （2026-12-23 擁有者：「同一隻手往上下拉動……要等好幾秒才能夠執行下一個動作」）。回 (該觸發的方向, 畫面)。"""
    sc = Script(fps=fps, seed=seed, noise=0.015)
    kw = dict(size=size, hand=hand)
    top, low = (0.55, 0.38), (0.55, 0.72)
    sc.add(0.6, Track(pose="open_palm", pos=low, **kw))
    at, want = low, []
    for _ in range(n):
        a, b = at, (top if at == low else low)
        sc.add(pause, Track(pose="open_palm", pos=a, **kw))
        sc.add(stroke, Track(pose="open_palm", pos=lambda k, a=a, b=b: (a[0] + (b[0] - a[0]) * min_jerk(k),
                                                                        a[1] + (b[1] - a[1]) * min_jerk(k)), **kw))
        want.append("up" if b == top else "down")
        at = b
    sc.add(1.0, Track(pose="open_palm", pos=at, **kw))
    sc.gone(0.3)
    return want, sc.build()


def small_swipe(direction: str, rng: random.Random) -> Swipe:
    """累了、手肘放在桌上（4.8）：只動手腕和前臂——手比較低、滑得短（0.9～1.4 個手掌）、慢、手指放鬆。"""
    s = random_swipe(direction, rng)
    start = (s.start[0], min(0.88, s.start[1] + rng.uniform(0.05, 0.2))) if direction == "up" else s.start
    small = replace(s, start=start, distance=rng.uniform(0.9, 1.4), duration=rng.uniform(0.4, 0.8),
                    curl=max(s.curl, rng.uniform(0.3, 0.6)))
    return replace(small, after="gone" if small.leaves_frame() else "stop")


def condition_swipe_set(direction: str, n: int = 60, seed: int = 0, condition: str = "",
                        small: bool = False) -> list[tuple[Swipe, list[Frame]]]:
    """``n`` 次隨機的人的滑動，經過 ``condition``（:data:`CONDITIONS`；``dropouts`` 只做「每 3 格掉 1 格」＝A2）。
    ``small``＝累了、手肘放在桌上（:func:`small_swipe`）。左撇子：同一個人的右手滑動鏡像過去（方向也跟著鏡像回來）。"""
    fps = CONDITION_FPS.get(condition, 30.0)
    mirror_dir = {"left": "right", "right": "left"}
    out = []
    for i in range(n):
        rng = random.Random(f"{direction}:{seed}:{i}")
        d = mirror_dir.get(direction, direction) if condition == "left_handed" else direction
        s = small_swipe(d, rng) if small else random_swipe(d, rng)
        if condition == "left_handed":
            s = replace(s, hand="Right")
        frames = swipe_frames(s, seed=i, fps=fps)
        if condition == "dropouts":
            view = camera_view(drop_every(frames, 3, offset=i % 3), seed=i)
        else:
            view = CONDITIONS[condition](frames, i)
        if condition == "left_handed":
            s = replace(s, direction=direction, hand="Left", start=(1.0 - s.start[0], s.start[1]))
        out.append((s, view))
    return out


def finger_swipe(direction: str, rng: random.Random, pose: str = "v_sign") -> Swipe:
    """手指組合的滑動（預設綁的第二個叫出：比 V 往上滑）：不用先張開手掌，比好停 0.3～0.8 秒（要 0.2 秒）、0.2～0.5 秒滑完，
    手指維持那個手型（放鬆了就不是 V 了）。其他照 :func:`random_swipe` 的人。"""
    s = random_swipe(direction, rng)
    s = replace(s, pose=pose, curl=0.0, hold=rng.uniform(0.3, 0.8), duration=rng.uniform(0.2, 0.5))
    return replace(s, after="gone" if s.leaves_frame() else s.after)


def finger_swipe_set(direction: str, n: int = 60, seed: int = 0, pose: str = "v_sign") -> list[tuple[Swipe, list[Frame]]]:
    out = []
    for i in range(n):
        s = finger_swipe(direction, random.Random(f"finger:{pose}:{direction}:{seed}:{i}"), pose)
        out.append((s, camera_view(swipe_frames(s, seed=i), seed=i)))
    return out


def prompt_swipe(direction: str, rng: random.Random) -> Swipe:
    """看到圈圈跑滿就滑的人（A16：手勢規定的時間＋延遲）：準備要 0.5 秒，人看到再反應 0.15～0.35 秒＝停 0.65～0.85 秒，
    0.2～0.45 秒滑完、至少 1.4 個手掌、不先往下沉。"""
    s = random_swipe(direction, rng)
    s = replace(s, hold=rng.uniform(0.65, 0.85), duration=rng.uniform(0.2, 0.45), dip=0.0,
                distance=max(s.distance, rng.uniform(1.4, 2.0)))
    return replace(s, after="gone" if s.leaves_frame() else s.after)


# ---------------------------------------------------------------- 比較像真人的捏（A7、A17）

@dataclass(frozen=True)
class Pinch:
    """一次捏（單位：秒、手掌）。``kind``：snap＝快捏快放（進入）｜lazy＝快捏快放、但放開後手指只鬆到「放鬆」
    （拇指尖到食指尖 0.5～0.6 個手掌：落在捏住／放開兩個門檻的中間）｜adjust＝捏住、上下調位置、放開｜hold＝捏住不動一陣子再放開。"""

    kind: str = "snap"
    size: float = 0.15
    at: tuple = (0.5, 0.55)
    settle: float = 0.6     # 捏之前手停在那裡多久
    close: float = 0.08     # 手指合起來花多久
    held: float = 0.15      # 捏著多久（從碰到到開始放開）
    drift: float = 0.05     # 捏著的時候手掌中心漂多少（點擊的擾動）
    steps: float = 0.0      # adjust：上下移動幾個手掌（正＝往下）
    move: float = 0.0       # adjust：移動花多久
    open: float = 0.1       # 手指放開花多久
    hand: str = "Right"
    roll: float = 0.0
    yaw: float = 0.0


def random_pinch(kind: str, rng: random.Random) -> Pinch:
    """一個「隨便找一個人來捏」的樣子：快捏快放的人捏 0.05～0.25 秒、手會漂一點；調位置的人捏住 0.15～0.4 秒、上下移 1～3 格
    （一格 0.35 個手掌）、停一下才放開；捏住不動的人 0.6～1.5 秒。"""
    size = rng.uniform(0.11, 0.24)
    at = (rng.uniform(0.35, 0.65), rng.uniform(0.4, 0.72))
    common = dict(size=size, at=at, settle=rng.uniform(0.4, 0.9), close=rng.uniform(0.06, 0.12),
                  drift=rng.uniform(0.0, 0.1), open=rng.uniform(0.06, 0.15), hand=rng.choice(["Left", "Right"]),
                  roll=rng.uniform(-0.35, 0.35), yaw=rng.uniform(-0.3, 0.3))
    if kind in ("snap", "lazy"):
        return Pinch(kind, held=rng.uniform(0.05, 0.25), **common)
    if kind == "hold":
        return Pinch("hold", held=rng.uniform(0.6, 1.5), **common)
    steps = rng.choice([-1, 1]) * rng.uniform(1.0, 3.0) * 0.35
    return Pinch("adjust", held=rng.uniform(0.15, 0.4) + rng.uniform(0.2, 0.6), steps=steps, move=rng.uniform(0.4, 1.0),
                 **common)


READY = blend("relaxed", "open_palm", 0.4)  # 要捏之前的手：半張開、拇指和食指分開（拇指尖到食指尖約 0.85 個手掌）


def pinch_frames(p: Pinch, seed: int = 0, noise: float = 0.02, fps: float = 30.0) -> list[Frame]:
    """一次捏的完整過程：手舉起來（半張開）→ 停住 ``settle`` 秒 → 合起來 → 捏著（漂一點；adjust 是上下移）→ 放開回到半張開
    → 停一下 → 放下。"""
    sc = Script(fps=fps, seed=seed, noise=noise)
    kw = dict(size=p.size, hand=p.hand, roll=p.roll, yaw=p.yaw)
    x, y = p.at
    sc.gone(0.3)
    sc.add(0.45, _move(lambda k: blend("relaxed", READY, k), (x, 1.15), p.at, **kw))
    sc.add(p.settle, Track(pose=READY, pos=p.at, **kw))
    sc.add(p.close, Track(pose=lambda k: blend(READY, "pinch", k), pos=p.at, **kw))
    rng = random.Random(seed * 13 + 5)
    ang = rng.uniform(0, 2 * math.pi)
    dx, dy = math.cos(ang) * p.drift * p.size / ASPECT, math.sin(ang) * p.drift * p.size
    if p.kind == "adjust":
        first = rng.uniform(0.15, 0.4)
        sc.add(first, Track(pose="pinch", pos=p.at, **kw))
        b = (x, y + p.steps * p.size)
        sc.add(p.move, _move("pinch", p.at, b, **kw))
        sc.add(max(0.05, p.held - first), Track(pose="pinch", pos=b, **kw))
        end = b
    else:
        sc.add(p.held, Track(pose="pinch", pos=lambda k: (x + dx * min_jerk(k), y + dy * min_jerk(k)), **kw))
        end = (x + dx, y + dy)
    after = "relaxed" if p.kind == "lazy" else READY
    sc.add(p.open, Track(pose=lambda k: blend("pinch", after, k), pos=end, **kw))
    sc.add(0.5, Track(pose=after, pos=end, **kw))
    sc.add(0.45, _move(lambda k: blend(after, "relaxed", k), end, (end[0], 1.2), **kw))
    sc.gone(0.4)
    return sc.build()


def pinch_set(kind: str, n: int = 60, seed: int = 0) -> list[tuple[Pinch, list[Frame]]]:
    """``n`` 次隨機的人的捏（含鏡頭模型）。"""
    out = []
    for i in range(n):
        p = random_pinch(kind, random.Random(f"pinch:{kind}:{seed}:{i}"))
        out.append((p, camera_view(pinch_frames(p, seed=i), seed=i)))
    return out


def index_pinch_stream(n: int = 1000, seed: int = 0, per_person: int = 50) -> list[Frame]:
    """空中滑鼠的食指捏（A17：「食指捏 1000 次送出右鍵或中鍵 0 次」）：每 ``per_person`` 次換一個人（手的大小、角度、
    骨頭長短都不一樣），手一直在畫面裡，指一指、停一下、拇指碰食指快快放開，有時候中指也跟著彎一點（真的手指會連動）。"""
    clips = []
    for p0 in range(0, n, per_person):
        rng = random.Random(f"index:{seed}:{p0}")
        kw = dict(size=rng.uniform(0.12, 0.22), hand=rng.choice(["Left", "Right"]), roll=rng.uniform(-0.35, 0.35),
                  yaw=rng.uniform(-0.35, 0.35))
        sc = Script(seed=rng.randrange(1 << 30), noise=0.02)
        home = (rng.uniform(0.4, 0.6), rng.uniform(0.45, 0.65))
        sc.gone(0.3)
        sc.add(0.5, _move(lambda q: blend("relaxed", READY, q), (home[0], 1.15), home, **kw))
        sc.add(0.6, Track(pose=READY, pos=home, **kw))
        at = home
        for _ in range(min(per_person, n - p0)):
            b = (min(0.7, max(0.3, at[0] + rng.uniform(-0.06, 0.06))), min(0.75, max(0.35, at[1] + rng.uniform(-0.05, 0.05))))
            sc.add(rng.uniform(0.15, 0.35), _move(READY, at, b, **kw))
            sc.add(rng.uniform(0.15, 0.3), Track(pose=READY, pos=b, **kw))
            sc.add(rng.uniform(0.05, 0.1), Track(pose=lambda q: blend(READY, "pinch", q), pos=b, **kw))
            sc.add(rng.uniform(0.04, 0.2), Track(pose="pinch", pos=b, **kw))
            sc.add(rng.uniform(0.06, 0.12), Track(pose=lambda q: blend("pinch", READY, q), pos=b, **kw))
            at = b
        sc.add(0.4, _move(lambda q: blend(READY, "relaxed", q), at, (at[0], 1.2), **kw))
        sc.gone(0.5)
        clips.append(sc.build())
    return camera_view(concat(clips), seed=seed)
