"""手勢庫：吃每一格的手部關鍵點（0～2 隻手、各 21 個 3D 點），吐出手勢事件。純 Python，不 import MediaPipe。

給整合的人看的入口（細節：docs/gestures.md）::

    from gesture_toy.gestures.library import EngineConfig, Frame, GestureEngine, Hand, catalog

    engine = GestureEngine(EngineConfig(mirrored=True), custom_dir=appdata / "gestures",
                           enabled=bound_gesture_ids)          # None＝全部（練習模式）
    events = engine.update(Frame.from_mediapipe(t, result, aspect=w / h))
    engine.snapshot()                                          # 手勢盒／練習模式畫面
    catalog()                                                  # 設定畫面的綁定選單（JSON 可序列化）
    rec = engine.start_recording("pose", "我的手勢")            # 錄自訂手勢；engine.finish_recording()

模組：frame（輸入輸出型別）、geometry（特徵）、poses（靜態姿勢規則）、tracking（每隻手的狀態、停住計時）、
motions（單手動態）、finger_swipes（手指組合往上／左／右滑）、twohands（雙手）、custom（自訂手勢：模型、衝突、存檔）、recorder（錄製）、
catalog（目錄＝單一真理）、engine（每格入口）、synth（合成的手，測試與 demo 用）。
"""

from .catalog import BUILTIN_IDS, BY_ID, CATEGORIES, DROPPED, SPECS, GestureSpec, catalog, validate_overrides
from .custom import (FEATURE_VERSION, SCHEMA_VERSION, Conflict, CustomError, CustomGesture, CustomStore)
from .engine import EngineConfig, GestureEngine
from .frame import Frame, GestureEvent, Hand
from .recorder import Recorder, RecordingError

__all__ = [
    "BUILTIN_IDS", "BY_ID", "CATEGORIES", "DROPPED", "SPECS", "GestureSpec", "catalog", "validate_overrides",
    "FEATURE_VERSION", "SCHEMA_VERSION", "Conflict", "CustomError", "CustomGesture", "CustomStore",
    "EngineConfig", "GestureEngine", "Frame", "GestureEvent", "Hand", "Recorder", "RecordingError",
]
