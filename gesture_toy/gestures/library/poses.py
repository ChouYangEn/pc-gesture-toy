"""靜態姿勢的規則分類：每根手指先判「伸直／彎起／不確定」（有遲滯），再照表得出姿勢。

只用跟旋轉、遠近無關的特徵（關節角度、手掌單位的距離）；只有「讚／倒讚」看大拇指在畫面上朝上或朝下
（那本來就是它們的意思）。判不出來就回 None，**寧可漏掉也不要認錯**：姿勢之間有「不確定」的緩衝區，
加上遲滯，在兩個姿勢之間換手時不會來回跳。
"""

from __future__ import annotations

import math

from .geometry import FINGER_NAMES, HandGeometry

# 手指三態的遲滯：進入「伸直」要 ≥ EXT_ON，掉到 < EXT_OFF 才離開；彎起同理
EXT_ON, EXT_OFF = 0.6, 0.45
CURL_ON, CURL_OFF = 0.4, 0.55
# 捏（大拇指與食指指尖相碰）：手掌單位
PINCH_ON, PINCH_OFF = 0.28, 0.42
PINCH_REACH_ON, PINCH_REACH_OFF = 1.0, 0.9   # 食指指尖要離手腕夠遠（握拳時大拇指壓在食指上不算捏）
THUMB_VERTICAL_COS = math.cos(math.radians(55))  # 讚：大拇指跟正上方夾角 < 55°
L_SHAPE_MIN_ANGLE = math.radians(55)            # L：大拇指與食指夾角 > 55°
FIST_MAX_REACH = 1.3   # 握拳／讚：四個指尖都要收回手掌附近（爪子狀的手不算拳頭）

POSES = (
    "pose.open_palm", "pose.fist", "pose.point", "pose.v_sign", "pose.three", "pose.four",
    "pose.thumbs_up", "pose.thumbs_down", "pose.ok", "pose.pinch", "pose.rock", "pose.call_me",
    "pose.l_shape",
)

_ALL4 = frozenset(("index", "middle", "ring", "pinky"))
_I = frozenset(("index",))
_IM = frozenset(("index", "middle"))
_IMR = frozenset(("index", "middle", "ring"))
_IP = frozenset(("index", "pinky"))
_P = frozenset(("pinky",))


def _tri(prev: str | None, score: float) -> str:
    if prev == "ext" and score >= EXT_OFF:
        return "ext"
    if prev == "curl" and score <= CURL_OFF:
        return "curl"
    if score >= EXT_ON:
        return "ext"
    if score <= CURL_ON:
        return "curl"
    return "?"


class PoseClassifier:
    """一隻手的姿勢分類器（有記憶：遲滯）。手離開畫面時呼叫 :meth:`reset`。"""

    __slots__ = ("states", "pinched")

    def __init__(self) -> None:
        self.states: dict[str, str | None] = {f: None for f in FINGER_NAMES}
        self.pinched = False

    def reset(self) -> None:
        for f in FINGER_NAMES:
            self.states[f] = None
        self.pinched = False

    def update_contact(self, g: HandGeometry) -> bool:
        """只更新「捏」的狀態（捏住拖曳、雙手縮放在快速移動時也要用）。"""
        if self.pinched:
            self.pinched = g.pinch < PINCH_OFF and g.index_reach >= PINCH_REACH_OFF
        else:
            self.pinched = g.pinch < PINCH_ON and g.index_reach >= PINCH_REACH_ON
        return self.pinched

    def classify(self, g: HandGeometry) -> tuple[str | None, float]:
        """回 (姿勢 id 或 None, 信心 0～1)。"""
        st = self.states
        ext = g.ext
        for f in FINGER_NAMES:
            st[f] = _tri(st[f], ext[f])
        pinched = self.update_contact(g)

        label = self._rule(g, st, pinched)
        if label is None:
            return None, 0.0
        # 信心：每根手指的分數離 0.5 多遠（越確定越接近 1）
        margin = sum(abs(ext[f] - 0.5) for f in FINGER_NAMES) / 5 * 2
        return label, 0.5 + 0.5 * margin

    @staticmethod
    def _rule(g: HandGeometry, st: dict, pinched: bool) -> str | None:
        if pinched:
            if st["middle"] == "ext" and st["ring"] == "ext" and st["pinky"] == "ext":
                return "pose.ok"
            return "pose.pinch"
        if any(st[f] == "?" for f in _ALL4):
            return None
        e = frozenset(f for f in _ALL4 if st[f] == "ext")
        thumb = st["thumb"]
        if e == _ALL4:
            return "pose.open_palm" if thumb == "ext" else "pose.four" if thumb == "curl" else None
        if not e:
            if max(g.reach.values()) > FIST_MAX_REACH:
                return None
            if thumb != "ext":
                return "pose.fist"
            c = g.thumb_up_cos()
            if c >= THUMB_VERTICAL_COS:
                return "pose.thumbs_up"
            if c <= -THUMB_VERTICAL_COS:
                return "pose.thumbs_down"
            return None
        if e == _I:
            if thumb != "ext":
                return "pose.point"
            return "pose.l_shape" if g.thumb_index_angle() >= L_SHAPE_MIN_ANGLE else None
        if e == _IM:
            return "pose.v_sign" if thumb != "ext" else None
        if e == _IMR:
            return "pose.three" if thumb != "ext" else None
        if e == _IP:
            return "pose.rock"
        if e == _P:
            return "pose.call_me" if thumb == "ext" else None
        return None


def classify_once(g: HandGeometry) -> str | None:
    """沒有記憶的單格分類（錄自訂姿勢時檢查衝突用）。"""
    return PoseClassifier().classify(g)[0]
