"""鏡頭的手接到手勢庫（``gestures/library``）：一格怎麼換、引擎的參數怎麼從設定檔算、哪些手勢要評估。

純 Python、不碰鏡頭；``runtime.py`` 每一格呼叫 :func:`to_frame`，設定改了呼叫 :func:`engine_config` 與 :func:`enabled_for`。

**誰觸發手勢**：只有手勢庫（``GestureEngine`` 的 ``fire`` 事件）。舊的 ``detector.py``／``hands.py`` 照樣每格跑，
但只給畫面用（狀態球的武裝動畫、練習場「沒滑成的原因」、捏、指標、骨架），它們看到的滑動、雙手張開**不會**再送一次——
一個動作只會有一個手勢事件（``tests/test_gesture_link.py::test_one_swipe_fires_once``）。

舊設定的數字照樣有效：``[gestures]`` 的 ``arm_hold``、``swipe_distance``…（``DetectorConfig``）是武裝與四個滑動的預設，
``sensitivity``（easy｜normal｜strict）決定這些數字的起點（``detector.PRESETS``），往上滑的距離打 ``up_scale`` 折；
``both_hold`` 是雙手張開停住（``two.both_open``）的時間；``[gestures.params]`` 裡逐個手勢寫的值再蓋過它們。
"""

from __future__ import annotations

from typing import Mapping

from . import registry
from .detector import DetectorConfig
from .landmarks import HandFrame
from .library import EngineConfig, Frame, Hand
from .library.motions import SWIPES

# 手勢庫的滑動參數 ← 舊偵測器的欄位（[gestures] 裡的名字）
SWIPE_FROM_DETECTOR = {
    "distance": "swipe_distance", "min_distance": "min_swipe_distance", "time": "swipe_time",
    "axis_ratio": "axis_ratio", "blur_ratio": "blur_ratio", "cooldown": "cooldown",
    "stroke_distance": "stroke_distance", "stroke_time": "stroke_time", "stroke_speed": "stroke_speed",
    "exit_ratio": "exit_ratio",
}


def swipe_overrides(det: DetectorConfig, gid: str) -> dict[str, float]:
    """一個滑動方向的參數（手勢庫的名字）：``[gestures]`` 的數字，往上的距離打 ``up_scale`` 折。"""
    sp = det.swipe_params(gid.rsplit("_", 1)[-1])
    return {k: float(getattr(sp, k)) if k != "cooldown" else float(det.cooldown) for k in SWIPE_FROM_DETECTOR}


def to_frame(t: float, assigned: Mapping[str, HandFrame], aspect: float = 4 / 3) -> Frame:
    """``HandTracker`` 分好的左右手 → 手勢庫的一格。

    左右手用 ``HandTracker`` 已經分好的（照 MediaPipe、[camera] mirror、畫面位置），所以練習場畫的「左手」
    跟手勢庫說的 ``left`` 一定是同一隻；引擎用 ``mirrored=True``（標籤已經是你的手）。
    """
    hands = []
    for side in registry.HANDS:
        hf = assigned.get(side)
        if hf is None:
            continue
        hands.append(Hand(hf.points3d(), "Left" if side == "left" else "Right", hf.score))
        aspect = hf.aspect
    return Frame(float(t), tuple(hands), float(aspect))


def overrides(det: DetectorConfig, params: Mapping[str, Mapping[str, float]]) -> dict[str, dict[str, float]]:
    """手勢庫的逐個手勢參數：舊的 [gestures] 數字（滑動、雙手張開）＋ [gestures.params]（優先）。"""
    out: dict[str, dict[str, float]] = {}
    for gid in SWIPES:
        out[gid] = swipe_overrides(det, gid)
    out["two.both_open"] = {"hold": float(det.both_hold)}
    for gid, table in params.items():
        out.setdefault(registry.canonical(gid), {}).update({k: float(v) for k, v in table.items()})
    return out


def engine_config(det: DetectorConfig, params: Mapping[str, Mapping[str, float]] | None = None) -> EngineConfig:
    """設定檔 → 引擎設定。武裝的規則跟舊偵測器同一組數字，狀態球的動畫才會跟真的觸發對得上。"""
    return EngineConfig(
        mirrored=True, lost_grace=det.lost_grace, arm_hold=det.arm_hold, arm_window=det.arm_window,
        clutch_still=det.still_tolerance, clutch_cooldown=det.cooldown, smoothing=det.smoothing,
        require_thumb=det.require_thumb, overrides=overrides(det, params or {}),
    )


def enabled_for(bindings: Mapping[str, str], panel: str = "none") -> set[str] | None:
    """要評估哪些手勢：有綁動作的那些（比較不會誤觸、也比較省）；練習場開著時全部（None）。

    錄自訂手勢時引擎自己會停掉所有手勢（``engine.start_recording``），不用在這裡管。
    """
    if panel == "practice":
        return None
    return registry.gestures_of(bindings)
