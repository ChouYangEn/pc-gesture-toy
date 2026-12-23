"""一隻手的幾何特徵：跟旋轉、遠近無關的量（關節角度、以手掌大小為尺的距離）。

單位：x 乘上寬高比、y 不變、z 乘上寬高比（MediaPipe 的 z 跟 x 同尺度）→「畫面高度 = 1」，三個方向可以直接比。
手掌大小（``palm``）用 3D 長度的平均（手腕到三個指根、食指根到小指根），手往前後傾斜時比單一一段穩；
手正對鏡頭時約等於舊偵測器的「手腕到中指根部」。

每一格每隻手只算一次（:class:`HandGeometry`），所有偵測器共用。
"""

from __future__ import annotations

import math

from .frame import Hand

WRIST = 0
THUMB = (1, 2, 3, 4)            # CMC, MCP, IP, TIP
INDEX = (5, 6, 7, 8)            # MCP, PIP, DIP, TIP
MIDDLE = (9, 10, 11, 12)
RING = (13, 14, 15, 16)
PINKY = (17, 18, 19, 20)
FINGERS = (("index", INDEX), ("middle", MIDDLE), ("ring", RING), ("pinky", PINKY))
FINGER_NAMES = ("thumb", "index", "middle", "ring", "pinky")

# 手掌各段長度跟「手腕到中指根部」的典型比例（拿來把四段平均成一把尺）
_PALM_PARTS = ((WRIST, 5, 0.99), (WRIST, 9, 1.0), (WRIST, 17, 0.97), (5, 17, 0.78))


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def norm(a) -> float:
    return math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2])


def dist(a, b) -> float:
    dx, dy, dz = a[0] - b[0], a[1] - b[1], a[2] - b[2]
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def angle(u, v) -> float:
    """兩個向量的夾角（弧度，0～π）；有一個長度是 0 就當 0（沒有資訊＝不彎）。"""
    nu = u[0] * u[0] + u[1] * u[1] + u[2] * u[2]
    nv = v[0] * v[0] + v[1] * v[1] + v[2] * v[2]
    if nu < 1e-18 or nv < 1e-18:
        return 0.0
    c = (u[0] * v[0] + u[1] * v[1] + u[2] * v[2]) / math.sqrt(nu * nv)
    if c >= 1.0:
        return 0.0
    if c <= -1.0:
        return math.pi
    return math.acos(c)


def clamp01(x: float) -> float:
    return 0.0 if x < 0.0 else 1.0 if x > 1.0 else x


# 手指「伸直程度」的分數：關節彎曲總和（弧度）與「指尖離手腕／PIP 離手腕」的比例
FINGER_BEND_STRAIGHT, FINGER_BEND_CURLED = 0.9, 2.6
FINGER_REACH_LO, FINGER_REACH_HI = 0.95, 1.25
THUMB_BEND_STRAIGHT, THUMB_BEND_CURLED = 0.6, 1.7
THUMB_REACH_LO, THUMB_REACH_HI = 0.9, 1.2


class HandGeometry:
    """一格裡一隻手的所有特徵（建構時一次算完；``canonical()`` 要用到才算）。"""

    __slots__ = ("pts", "aspect", "palm", "center", "angles", "ext", "reach", "pinch", "index_reach",
                 "thumb_vec", "index_vec", "pinch_point", "index_tip", "_canon")

    def __init__(self, hand: Hand, aspect: float = 4 / 3) -> None:
        a = aspect
        pts = [(x * a, y, z * a) for (x, y, z) in hand.landmarks]
        self.pts = pts
        self.aspect = a
        w = pts[WRIST]

        palm = 0.0
        for i, j, k in _PALM_PARTS:
            palm += dist(pts[i], pts[j]) / k
        palm /= len(_PALM_PARTS)
        self.palm = palm if palm > 1e-6 else 1e-6
        p5, p9, p13, p17 = pts[5], pts[9], pts[13], pts[17]
        self.center = ((w[0] + p5[0] + p9[0] + p13[0] + p17[0]) / 5, (w[1] + p5[1] + p9[1] + p13[1] + p17[1]) / 5)

        angles: dict[str, tuple[float, float, float]] = {}
        ext: dict[str, float] = {}
        tips: dict[str, float] = {}
        for name, (m, pi, d, tip) in FINGERS:
            b0, b1, b2, b3 = sub(pts[m], w), sub(pts[pi], pts[m]), sub(pts[d], pts[pi]), sub(pts[tip], pts[d])
            am, ap, ad = angle(b0, b1), angle(b1, b2), angle(b2, b3)
            angles[name] = (am, ap, ad)
            s_ang = clamp01((FINGER_BEND_CURLED - (am + ap + ad)) / (FINGER_BEND_CURLED - FINGER_BEND_STRAIGHT))
            reach = dist(pts[tip], w) / max(dist(pts[pi], w), 1e-9)
            s_reach = clamp01((reach - FINGER_REACH_LO) / (FINGER_REACH_HI - FINGER_REACH_LO))
            ext[name] = 0.6 * s_ang + 0.4 * s_reach
            tips[name] = dist(pts[tip], w) / self.palm

        c, mcp, ip, tip = (pts[i] for i in THUMB)
        t0, t1, t2, t3 = sub(c, w), sub(mcp, c), sub(ip, mcp), sub(tip, ip)
        ac, am, ai = angle(t0, t1), angle(t1, t2), angle(t2, t3)
        angles["thumb"] = (ac, am, ai)
        s_ang = clamp01((THUMB_BEND_CURLED - (am + ai)) / (THUMB_BEND_CURLED - THUMB_BEND_STRAIGHT))
        reach = dist(tip, p17) / max(dist(mcp, p17), 1e-9)
        s_reach = clamp01((reach - THUMB_REACH_LO) / (THUMB_REACH_HI - THUMB_REACH_LO))
        ext["thumb"] = 0.35 * s_ang + 0.65 * s_reach
        self.angles = angles
        self.ext = ext
        self.reach = tips  # 四根手指的指尖離手腕多遠（手掌單位）；握拳約 0.8

        itip = pts[8]
        self.pinch = dist(tip, itip) / self.palm
        self.index_reach = dist(itip, w) / self.palm
        self.thumb_vec = sub(tip, mcp)
        self.index_vec = sub(itip, pts[5])
        self.pinch_point = ((tip[0] + itip[0]) / 2, (tip[1] + itip[1]) / 2)
        self.index_tip = (itip[0], itip[1])
        self._canon: list[float] | None = None

    # ------------------------------------------------------------ 給 UI／自訂手勢

    @property
    def center_norm(self) -> tuple[float, float]:
        """手掌中心，換回 0～1 的正規化座標（給 UI 畫）。"""
        return (self.center[0] / self.aspect, self.center[1])

    def thumb_up_cos(self) -> float:
        """大拇指（MCP→指尖）在畫面上跟「正上方」的夾角餘弦；長度太短（指著鏡頭）回 0。"""
        vx, vy = self.thumb_vec[0], self.thumb_vec[1]
        n = math.hypot(vx, vy)
        if n < 0.25 * self.palm:
            return 0.0
        return -vy / n

    def thumb_index_angle(self) -> float:
        """大拇指與食指方向的夾角（弧度），L 形用。"""
        return angle(self.thumb_vec, self.index_vec)

    def canonical(self, left: bool = False) -> list[float]:
        """自訂姿勢的特徵向量（:data:`FEATURE_DIM` 維）。

        1. 20 個點相對手腕、除以手掌大小、轉到「手掌座標」：y＝手腕→中指根、x＝往食指那側、z＝手掌法向
           （z 的權重減半；左手把 z 反過來，左右手做同一個姿勢會得到同樣的向量）。
        2. 15 個關節角度（÷π，乘 1.5 的權重）。
        3. 大拇指指尖到另外四個指尖的距離（手掌單位）。
        """
        if self._canon is not None:
            return self._canon
        p = self.pts
        w = p[WRIST]
        yv = sub(p[9], w)
        ny = norm(yv) or 1e-9
        y = (yv[0] / ny, yv[1] / ny, yv[2] / ny)
        across = sub(p[5], p[17])
        k = across[0] * y[0] + across[1] * y[1] + across[2] * y[2]
        xv = (across[0] - k * y[0], across[1] - k * y[1], across[2] - k * y[2])
        nx = norm(xv)
        if nx < 1e-9:
            x = (1.0, 0.0, 0.0)
        else:
            x = (xv[0] / nx, xv[1] / nx, xv[2] / nx)
        z = (x[1] * y[2] - x[2] * y[1], x[2] * y[0] - x[0] * y[2], x[0] * y[1] - x[1] * y[0])
        zs = (-0.5 if left else 0.5) / self.palm
        s = 1.0 / self.palm
        out: list[float] = []
        for i in range(1, 21):
            d = sub(p[i], w)
            out.append((d[0] * x[0] + d[1] * x[1] + d[2] * x[2]) * s)
            out.append((d[0] * y[0] + d[1] * y[1] + d[2] * y[2]) * s)
            out.append((d[0] * z[0] + d[1] * z[1] + d[2] * z[2]) * zs)
        for f in FINGER_NAMES:
            for a in self.angles[f]:
                out.append(a / math.pi * 1.5)
        tip = p[4]
        for j in (8, 12, 16, 20):
            out.append(dist(tip, p[j]) * s)
        self._canon = out
        return out


FEATURE_DIM = 20 * 3 + 15 + 4
