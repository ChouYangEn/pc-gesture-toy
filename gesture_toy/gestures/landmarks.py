"""一隻手的 21 個關鍵點（MediaPipe Hand Landmarker 的定義）與幾何小工具。

座標：MediaPipe 給的是 0～1 的正規化座標（x 對寬、y 對高，y 往下）。
這裡一律換成「以畫面高度為 1」的單位（x 乘上寬高比），水平與垂直的距離才可以直接比。

這支檔案不 import mediapipe，所以測試與 Linux 都能用。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import cached_property

WRIST = 0
THUMB_CMC, THUMB_MCP, THUMB_IP, THUMB_TIP = 1, 2, 3, 4
INDEX_MCP, INDEX_PIP, INDEX_DIP, INDEX_TIP = 5, 6, 7, 8
MIDDLE_MCP, MIDDLE_PIP, MIDDLE_DIP, MIDDLE_TIP = 9, 10, 11, 12
RING_MCP, RING_PIP, RING_DIP, RING_TIP = 13, 14, 15, 16
PINKY_MCP, PINKY_PIP, PINKY_DIP, PINKY_TIP = 17, 18, 19, 20

FINGERS = {
    "index": (INDEX_MCP, INDEX_PIP, INDEX_DIP, INDEX_TIP),
    "middle": (MIDDLE_MCP, MIDDLE_PIP, MIDDLE_DIP, MIDDLE_TIP),
    "ring": (RING_MCP, RING_PIP, RING_DIP, RING_TIP),
    "pinky": (PINKY_MCP, PINKY_PIP, PINKY_DIP, PINKY_TIP),
}

# 畫骨架用（跟 MediaPipe 的 HAND_CONNECTIONS 同樣的連法）
CONNECTIONS = (
    (0, 1), (1, 2), (2, 3), (3, 4),
    (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12),
    (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (0, 17), (17, 18), (18, 19), (19, 20),
)

FINGER_RATIO = 1.15  # 指尖離手腕要比 PIP 遠這麼多倍才算伸直
THUMB_RATIO = 1.1


def _dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def handedness_label(category: str, mirror: bool, swap: bool = False) -> str:
    """MediaPipe 的 handedness（"Left"／"Right"）→ 你的哪一隻手（"left"／"right"）。

    HandLandmarker（Tasks API）說的是**送進去的那張畫面裡**看起來是哪一隻手：我們 mirror = true 時先翻過再送，
    翻過的畫面裡你的右手看起來是左手，所以要換過來；mirror = false（沒翻）時它說的就是你的。
    2026-12-23 擁有者實機截圖：手掌朝鏡頭，畫面左邊那隻（大拇指朝中間＝你的左手）被標成「右手」——舊的對應剛好反了。
    ``swap``＝``[camera] swap_hands``：有些鏡頭的驅動自己先鏡像過，左右就又反一次，讓使用者手動對調。看不懂的回 ""。
    """
    c = (category or "").strip().lower()
    if c not in ("left", "right"):
        return ""
    if mirror != swap:
        return "right" if c == "left" else "left"
    return c


@dataclass(frozen=True)
class HandFrame:
    """一格畫面裡的一隻手。``points`` 是 21 個 MediaPipe 正規化座標 (x, y)。

    ``z`` 是 MediaPipe 給的深度（相對手腕，跟 x 差不多的尺度；沒有就是空的）：這一層（武裝、滑動、捏）只看 2D，
    手勢庫（``gestures/library``）用 3D 算手指彎曲，OK 這種「食指往鏡頭彎」的姿勢要有 z 才認得。
    """

    points: tuple[tuple[float, float], ...]
    aspect: float = 4 / 3  # 畫面寬 ÷ 高
    handedness: str = ""   # "left"／"right"（已經照 mirror 換算成你的手）；"" ＝不知道
    z: tuple[float, ...] = ()
    score: float = 1.0     # MediaPipe 對左右手判斷的信心

    def __post_init__(self) -> None:
        if len(self.points) != 21:
            raise ValueError(f"一隻手要 21 個點，拿到 {len(self.points)} 個")
        if self.z and len(self.z) != 21:
            raise ValueError(f"深度要 21 個（或不給），拿到 {len(self.z)} 個")

    def points3d(self) -> tuple[tuple[float, float, float], ...]:
        """(x, y, z)；沒有深度的來源 z 一律是 0。"""
        zs = self.z or (0.0,) * 21
        return tuple((x, y, z) for (x, y), z in zip(self.points, zs))

    def p(self, i: int) -> tuple[float, float]:
        """第 i 點，換成「畫面高度 = 1」的單位。"""
        x, y = self.points[i]
        return (x * self.aspect, y)

    # 這三個一格裡會被問好幾次（偵測器、手勢庫、presence、導覽各問各的）：算一次記著（frozen，點不會變）
    @cached_property
    def palm_center(self) -> tuple[float, float]:
        idx = (WRIST, INDEX_MCP, MIDDLE_MCP, RING_MCP, PINKY_MCP)
        xs = [self.p(i)[0] for i in idx]
        ys = [self.p(i)[1] for i in idx]
        return (sum(xs) / len(xs), sum(ys) / len(ys))

    @cached_property
    def palm_size(self) -> float:
        """手腕到中指根部的距離：拿來當尺，人離鏡頭遠近都一樣用。"""
        return _dist(self.p(WRIST), self.p(MIDDLE_MCP))

    @property
    def index_tip(self) -> tuple[float, float]:
        """食指指尖（正規化座標，給手勢盒的指標）。"""
        return self.points[INDEX_TIP]

    @cached_property
    def pinch_ratio(self) -> float:
        """拇指尖到食指尖的距離（手掌大小的倍數）：小＝捏住。"""
        size = self.palm_size
        return _dist(self.p(THUMB_TIP), self.p(INDEX_TIP)) / size if size > 1e-4 else 9.0

    def finger_extended(self, name: str) -> bool:
        _mcp, pip, _dip, tip = FINGERS[name]
        w = self.p(WRIST)
        return _dist(w, self.p(tip)) > _dist(w, self.p(pip)) * FINGER_RATIO

    def thumb_extended(self) -> bool:
        ref = self.p(PINKY_MCP)
        return _dist(self.p(THUMB_TIP), ref) > _dist(self.p(THUMB_MCP), ref) * THUMB_RATIO

    def is_open_palm(self, require_thumb: bool = True) -> bool:
        if self.palm_size < 1e-4:
            return False
        if not all(self.finger_extended(f) for f in FINGERS):
            return False
        return self.thumb_extended() if require_thumb else True
