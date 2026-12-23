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
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, replace
from typing import Iterable, Sequence

from .frame import Frame, Hand
from .synth import ASPECT, Script, Track, blend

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
    sc.add(lead_in, Track(pose=lambda k: blend("relaxed", "open_palm", min(1.0, 1.4 * k)),
                          pos=lambda k: (rest[0] + (sx - rest[0]) * min_jerk(k), rest[1] + (sy - rest[1]) * min_jerk(k)),
                          **kw))
    # 停住：手會有一點慢慢的飄（不是完全不動）
    rng = random.Random(seed * 7 + 1)
    drift = (rng.uniform(-0.04, 0.04) * s.size / ASPECT, rng.uniform(-0.04, 0.04) * s.size)
    sc.add(s.hold, Track(pose="open_palm", pos=lambda k: (sx + drift[0] * k, sy + drift[1] * k), **kw))
    start = (sx + drift[0], sy + drift[1])
    s2 = replace(s, start=start)
    if s.dip > 0:
        ux, uy = DIRS[s.direction]
        dd = s.dip * s.size
        low = (start[0] - ux * dd / ASPECT, start[1] - uy * dd)
        dur = _dip_time(s)
        sc.add(dur, Track(pose="open_palm", pos=lambda k: (start[0] + (low[0] - start[0]) * min_jerk(k),
                                                          start[1] + (low[1] - start[1]) * min_jerk(k)), **kw))
        s2 = replace(s, start=low, distance=s.distance + s.dip)
    pos = _stroke(s2)
    curl = s.curl
    sc.add(s.duration, Track(pose=lambda k: blend("open_palm", "relaxed", curl * min(1.0, k * 1.3)), pos=pos, **kw))
    end = pos(1.0)
    last = blend("open_palm", "relaxed", curl)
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


def iter_names(events: Iterable) -> list[str]:
    return [e.name for e in events if e.phase == "fire"]
