"""手勢庫的輸入與輸出：一格畫面（0～2 隻手、每隻 21 個 3D 點）與手勢事件。

座標沿用 MediaPipe 的正規化座標：x 對畫面寬、y 對畫面高（往下為正）、z 是相對手腕的深度
（跟 x 差不多的尺度，越小越靠近鏡頭）。這裡不 import mediapipe：
:meth:`Frame.from_mediapipe` 只看結果物件長什麼樣（duck typing），測試與 Linux 都能用。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

Landmark = tuple[float, float, float]

HAND_NAMES = ("left", "right", "both")
PHASES = ("start", "hold", "end", "fire")


@dataclass(frozen=True)
class Hand:
    """一隻手：21 個 (x, y, z)、MediaPipe 給的左右手標籤（"Left"／"Right"）與信心分數。"""

    landmarks: tuple[Landmark, ...]
    handedness: str = "Right"
    score: float = 1.0

    def __post_init__(self) -> None:
        if len(self.landmarks) != 21:
            raise ValueError(f"一隻手要 21 個點，拿到 {len(self.landmarks)} 個")

    @classmethod
    def from_points(cls, points: Iterable[Sequence[float]], handedness: str = "Right",
                    score: float = 1.0) -> "Hand":
        """接受 (x, y) 或 (x, y, z)；沒有 z 就當 0（只有 2D 的來源，例如舊的 ``HandFrame``）。"""
        lm = tuple((float(p[0]), float(p[1]), float(p[2]) if len(p) > 2 else 0.0) for p in points)
        return cls(lm, handedness, float(score))

    @classmethod
    def from_hand_frame(cls, hf: Any, handedness: str = "Right") -> "Hand":
        """從 ``gestures.landmarks.HandFrame``（2D）轉過來。"""
        return cls.from_points(hf.points, handedness)


@dataclass(frozen=True)
class Frame:
    """一格畫面：時間（秒，單調遞增）、0～2 隻手、畫面寬高比。"""

    t: float
    hands: tuple[Hand, ...] = ()
    aspect: float = 4 / 3

    @classmethod
    def from_mediapipe(cls, t: float, result: Any, aspect: float = 4 / 3, max_hands: int = 2) -> "Frame":
        """把 HandLandmarker 的結果轉成 Frame（只讀 ``hand_landmarks`` 與 ``handedness``）。"""
        hands: list[Hand] = []
        lms = getattr(result, "hand_landmarks", None) or []
        cats = getattr(result, "handedness", None) or []
        for i, pts in enumerate(lms[:max_hands]):
            label, score = "Right", 1.0
            if i < len(cats) and cats[i]:
                c = cats[i][0]
                label = str(getattr(c, "category_name", "") or getattr(c, "display_name", "") or "Right")
                score = float(getattr(c, "score", 1.0))
            hands.append(Hand(tuple((float(p.x), float(p.y), float(getattr(p, "z", 0.0) or 0.0)) for p in pts),
                              label, score))
        return cls(float(t), tuple(hands), float(aspect))

    @classmethod
    def from_hand_frame(cls, t: float, hf: Any, handedness: str = "Right") -> "Frame":
        """舊的單手 2D 來源（``HandFrame`` 或 None）。"""
        if hf is None:
            return cls(float(t), (), 4 / 3)
        return cls(float(t), (Hand.from_hand_frame(hf, handedness),), float(getattr(hf, "aspect", 4 / 3)))


@dataclass(frozen=True)
class GestureEvent:
    """手勢事件。

    - ``name``：目錄裡的 id，例如 ``pose.thumbs_up``、``motion.circle_cw``、``two.spread``、``custom.<id>``；
      另外有一個不能綁定的 ``clutch``（武裝狀態，給 UI 動畫用）。
    - ``hand``：``left``／``right``／``both``（使用者自己的左右手；見 ``EngineConfig.mirrored``）。
    - ``phase``：``start``（開始成形）、``hold``（進行中，``data["progress"]`` 或連續值）、
      ``end``（放掉）、``fire``（觸發一次，綁定的動作只看這個）。
    - ``data``：連續值，例如指標位置、縮放比例、停住的進度。
    """

    name: str
    hand: str
    confidence: float
    phase: str
    data: dict = field(default_factory=dict)
    t: float = 0.0

    def to_dict(self) -> dict:
        return {"name": self.name, "hand": self.hand, "confidence": round(self.confidence, 3),
                "phase": self.phase, "data": dict(self.data), "t": round(self.t, 4)}
