"""合成的手：給測試與 ``--fake-camera`` 示範用。

用「手掌大小 = 1」畫一隻手（手腕在原點、手指朝上），再平移、縮放到畫面上。
"""

from __future__ import annotations

import math
import random
from typing import Iterator

from .landmarks import HandFrame

# 手掌單位的座標，y 往下為正，所以手指朝上是負的 y
_OPEN = [
    (0.0, 0.0),                                               # 0 wrist
    (-0.35, -0.25), (-0.6, -0.45), (-0.8, -0.65), (-0.95, -0.85),  # thumb
    (-0.3, -0.95), (-0.35, -1.4), (-0.38, -1.7), (-0.4, -1.95),    # index
    (0.0, -1.0), (0.0, -1.5), (0.0, -1.8), (0.0, -2.05),           # middle
    (0.25, -0.95), (0.28, -1.4), (0.3, -1.65), (0.32, -1.9),       # ring
    (0.48, -0.85), (0.55, -1.2), (0.6, -1.4), (0.63, -1.6),        # pinky
]

_FIST = [
    (0.0, 0.0),
    (-0.35, -0.25), (-0.45, -0.5), (-0.2, -0.65), (0.1, -0.7),     # 大拇指收進來
    (-0.3, -0.95), (-0.33, -1.25), (-0.3, -1.05), (-0.28, -0.8),
    (0.0, -1.0), (0.0, -1.3), (0.02, -1.08), (0.03, -0.82),
    (0.25, -0.95), (0.27, -1.22), (0.27, -1.02), (0.26, -0.8),
    (0.48, -0.85), (0.52, -1.08), (0.5, -0.92), (0.48, -0.75),
]

# 捏：拇指尖碰食指尖（其他手指張開）
_PINCH = list(_OPEN)
_PINCH[1:5] = [(-0.35, -0.25), (-0.55, -0.6), (-0.6, -0.9), (-0.58, -1.12)]
_PINCH[5:9] = [(-0.3, -0.95), (-0.42, -1.3), (-0.55, -1.35), (-0.6, -1.18)]

POSES = {"open": _OPEN, "fist": _FIST, "pinch": _PINCH}

ASPECT = 4 / 3


def _centroid(pts: list[tuple[float, float]]) -> tuple[float, float]:
    idx = (0, 5, 9, 13, 17)
    return (sum(pts[i][0] for i in idx) / 5, sum(pts[i][1] for i in idx) / 5)


def hand(cx: float, cy: float, size: float = 0.15, *, pose: str = "open",
         angle: float = 0.0, aspect: float = ASPECT, jitter: float = 0.0,
         rng: random.Random | None = None, handedness: str = "") -> HandFrame:
    """在畫面上 (cx, cy)（正規化座標，手掌中心）放一隻手。``size`` 是手掌大小（畫面高度的倍數）。

    ``handedness="left"`` 畫的是左手（左右翻過來：大拇指在另一邊）。
    """
    base = POSES[pose]
    if handedness == "left":
        base = [(-x, y) for x, y in base]
    ox, oy = _centroid(base)
    ca, sa = math.cos(angle), math.sin(angle)
    rng = rng or random
    pts = []
    for x, y in base:
        x, y = x - ox, y - oy
        x, y = x * ca - y * sa, x * sa + y * ca
        px = cx * aspect + x * size
        py = cy + y * size
        if jitter:
            px += rng.gauss(0, jitter)
            py += rng.gauss(0, jitter)
        pts.append((px / aspect, py))
    return HandFrame(tuple(pts), aspect=aspect, handedness=handedness)


def frames(segments: list[tuple], fps: float = 30.0, t0: float = 0.0,
           size: float = 0.15, jitter: float = 0.0, seed: int = 7) -> list[tuple[float, HandFrame | None]]:
    """把一段段的腳本變成 (t, hand) 序列。

    每段是 ``(秒數, 起點, 終點, 姿勢)``：起點／終點是 (cx, cy) 或 None（沒有手），姿勢 open／fist。
    """
    rng = random.Random(seed)
    out: list[tuple[float, HandFrame | None]] = []
    t = t0
    dt = 1.0 / fps
    for dur, start, end, pose in segments:
        n = max(1, round(dur * fps))
        for i in range(n):
            if start is None:
                out.append((t, None))
            else:
                k = i / max(1, n - 1) if n > 1 else 1.0
                end_ = end if end is not None else start
                cx = start[0] + (end_[0] - start[0]) * k
                cy = start[1] + (end_[1] - start[1]) * k
                out.append((t, hand(cx, cy, size, pose=pose, jitter=jitter, rng=rng)))
            t += dt
    return out


def frames2(segments: list[tuple], fps: float = 30.0, t0: float = 0.0, size: float = 0.15,
            jitter: float = 0.0, seed: int = 7, label: bool = True) -> list[tuple[float, list[HandFrame]]]:
    """兩隻手的腳本。每段是 ``(秒數, {"left": (起點, 終點, 姿勢) 或 None, "right": …})``。

    ``label=False``：不給 handedness（測「照位置分左右手」）。
    """
    rng = random.Random(seed)
    out: list[tuple[float, list[HandFrame]]] = []
    t = t0
    dt = 1.0 / fps
    for dur, spec in segments:
        n = max(1, round(dur * fps))
        for i in range(n):
            k = i / max(1, n - 1) if n > 1 else 1.0
            hs = []
            for name in ("left", "right"):
                seg = spec.get(name)
                if seg is None:
                    continue
                start, end, pose = seg
                end = end if end is not None else start
                cx = start[0] + (end[0] - start[0]) * k
                cy = start[1] + (end[1] - start[1]) * k
                h = hand(cx, cy, size, pose=pose, jitter=jitter, rng=rng, handedness=name)
                hs.append(h if label else HandFrame(h.points, h.aspect))
            out.append((t, hs))
            t += dt
    return out


def from_library(h) -> HandFrame:
    """手勢庫的合成 3D 手（``library.synth.make_hand``）→ 鏡頭送出來的樣子（x, y＋深度 z＋你的哪一隻手）。

    合成的手是鏡像過的自拍畫面，MediaPipe 的 "Left" 就是你的左手（跟 camera.py 在 mirror = true 時一樣）。
    """
    side = "left" if h.handedness.lower().startswith("l") else "right"
    return HandFrame(tuple((x, y) for x, y, _ in h.landmarks), aspect=ASPECT, handedness=side,
                     z=tuple(z for _, _, z in h.landmarks), score=h.score)


def library_frames(frames) -> list[tuple[float, list[HandFrame]]]:
    """手勢庫的 ``Frame`` 序列（``library.synth.Script``）→ (t, [HandFrame…])，可以直接餵給 ``runtime._on_frame``。"""
    return [(f.t, [from_library(h) for h in f.hands]) for f in frames]


def _library_poses(t0: float, fps: float) -> list[tuple[float, list[HandFrame]]]:
    """示範用：右手比讚、比 V、OK 各停一下（手勢庫的靜態姿勢；有 z，OK 才認得）。"""
    from .library.synth import Script, still

    s = Script(fps=fps, seed=int(t0) + 5, noise=0.01, variation=0.0, t0=t0)
    s.gone(0.5)
    for pose in ("thumbs_up", "v_sign", "ok"):
        s.add(1.4, still(pose, (0.6, 0.5), size=0.16)).gone(0.4)
    return library_frames(s.build())


def demo_loop(fps: float = 30.0) -> Iterator[tuple[float, list[HandFrame]]]:
    """``--fake-camera`` 用的無限迴圈：停住→上滑、停住→太短的上滑（沒滑成，練習場說原因）、停住→右滑、停住→左滑、
    隨手晃（不該觸發），
    右手比讚、比 V、OK（手勢庫的姿勢：練習場看得到名字），
    再來是兩隻手：右手捏兩下、雙手張開停住（手勢鎖）、放下、再一次（解開）。每一格是一串手（0～2 隻）。"""
    script = [
        (1.2, None, None, "open"),
        (0.4, (0.5, 0.95), (0.5, 0.62), "fist"),     # 手從下面舉起來（沒武裝，不算）
        (0.3, (0.5, 0.62), None, "open"),
        (1.2, (0.5, 0.62), None, "open"),            # 停住 → 武裝（停滿 1.5 秒就變成「張開手掌」那個手勢了）
        (0.22, (0.5, 0.62), (0.5, 0.22), "open"),    # 上滑
        (0.5, (0.5, 0.22), None, "open"),
        (0.6, None, None, "open"),
        (1.1, (0.5, 0.62), None, "open"),            # 停住 → 武裝
        (0.35, (0.5, 0.62), (0.5, 0.51), "open"),    # 太短的上滑（不到一個手掌）：練習場會說差幾公分
        (0.6, (0.5, 0.51), None, "open"),
        (0.6, None, None, "open"),
        (1.1, (0.38, 0.5), None, "open"),            # 停住 → 武裝
        (0.2, (0.38, 0.5), (0.8, 0.52), "open"),     # 右滑
        (0.6, None, None, "open"),
        (1.1, (0.62, 0.5), None, "open"),
        (0.2, (0.62, 0.5), (0.2, 0.48), "open"),     # 左滑
        (0.6, None, None, "open"),
        (2.5, (0.3, 0.55), (0.6, 0.45), "fist"),     # 握拳慢慢晃：不該觸發
        (0.8, None, None, "open"),
    ]
    both = {"left": ((0.3, 0.55), None, "open"), "right": ((0.7, 0.55), None, "open")}
    two = [
        (0.8, {"left": ((0.32, 0.6), None, "fist"), "right": ((0.66, 0.55), None, "open")}),
        (0.5, {"left": ((0.32, 0.6), None, "fist"), "right": ((0.66, 0.55), (0.6, 0.5), "open")}),
        (0.5, {"left": ((0.32, 0.6), None, "fist"), "right": ((0.6, 0.5), None, "pinch")}),   # 捏
        (0.5, {"left": ((0.32, 0.6), None, "fist"), "right": ((0.6, 0.5), (0.68, 0.45), "open")}),
        (0.5, {"left": ((0.32, 0.6), None, "fist"), "right": ((0.68, 0.45), None, "pinch")}),  # 再捏
        (0.4, {"left": ((0.32, 0.6), None, "fist"), "right": ((0.68, 0.45), None, "open")}),
        (1.6, both),                                                                        # 雙手張開停住 → 鎖
        (0.8, {}),
        (1.6, both),                                                                        # 再一次 → 解開
        (0.8, {}),
    ]
    t = 0.0
    while True:
        seq = frames(script, fps=fps, t0=t, jitter=0.002, seed=int(t) + 1)
        for tt, h in seq:
            yield tt, ([h] if h is not None else [])
        t = seq[-1][0] + 1.0 / fps
        lib = _library_poses(t, fps)
        yield from lib
        t = lib[-1][0] + 1.0 / fps
        seq2 = frames2(two, fps=fps, t0=t, jitter=0.002, seed=int(t) + 3)
        yield from seq2
        t = seq2[-1][0] + 1.0 / fps
