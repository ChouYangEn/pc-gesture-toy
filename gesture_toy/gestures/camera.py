"""鏡頭執行緒：OpenCV 讀畫面 → MediaPipe Hand Landmarker → 最多兩隻手、各 21 個 3D 點＋左右手 → 交給 sink
（偵測器與手勢庫在 sink 那邊：``runtime._on_frame``）。

**偵測範圍＝整個畫面、兩隻手，不管有沒有開練習場**（docs/gestures.md「鏡頭偵測範圍」）：
- 整張畫面（只有鏡像翻轉、換色彩順序）送進 MediaPipe，沒有裁切、沒有只看某一塊（ROI）、沒有縮小；
  MediaPipe 自己先在整張畫面找手掌，再追蹤每隻手（VIDEO 模式）。
- ``num_hands`` 永遠是 2（:func:`landmarker_options`）；「只評估有綁的手勢」只少算手勢，不少看手（``link.enabled_for``）。
- 手有一部分出了畫面時，MediaPipe 給的點可以在 0～1 外面：照原樣送（不夾回畫面裡），手勢庫才知道手正在滑出去。
- 狀態球裡那個放大的骨架只是**畫面**：鏡頭跟著手移動、放大給你看，偵測本身不受影響。

隱私規矩（tests/test_privacy.py 會掃這個資料夾）：
- 畫面只活在迴圈的這一圈記憶體裡：不寫檔、不編碼成圖片、不送到網路、也不送給網頁。
- 網頁的小預覽只拿到 21 個點的座標（畫骨架），拿不到影像。
- 關掉鏡頭＝釋放裝置（鏡頭的燈會熄）。

OpenCV／MediaPipe 是選配：沒裝的話 :func:`camera_support` 會說為什麼，其他功能照常。
"""

from __future__ import annotations

import importlib.util
import logging
import os
import threading
import time
from pathlib import Path
from typing import Protocol

from .landmarks import HandFrame, handedness_label
from .model import ensure_model
from .synthetic import demo_loop

log = logging.getLogger(__name__)


MAX_HANDS = 2


class FrameSink(Protocol):
    def on_frame(self, t: float, hands: list[HandFrame]) -> None: ...
    def on_status(self, state: str, message: str = "") -> None: ...


CAMERA_MODULES = ("cv2", "mediapipe")


def missing_camera_modules() -> list[str]:
    importlib.invalidate_caches()  # 剛在這個行程裡 pip install 完，也要找得到
    return [m for m in CAMERA_MODULES if importlib.util.find_spec(m) is None]


def camera_support() -> tuple[bool, str]:
    """鏡頭套件裝了沒（不真的 import，mediapipe 很重）。"""
    missing = missing_camera_modules()
    if missing:
        from ..doctor import camera_python_problem  # doctor 只用標準庫

        why = camera_python_problem()
        if why:
            return False, f"這個 Python 裝不了鏡頭套件。{why}"
        return False, (
            f"還沒安裝鏡頭套件（{', '.join('opencv' if m == 'cv2' else m for m in missing)}）。"
            "可以在鏡頭開關那裡一鍵安裝，或執行：pip install -r requirements-camera.txt"
        )
    return True, ""


def landmarker_options(s) -> dict:
    """HandLandmarker 的設定（純資料，測試看得到）：一律 VIDEO 模式、兩隻手、整個畫面。

    ``min_hand_presence_confidence`` 低於門檻時 MediaPipe 會回頭在整張畫面重新找手掌（不會卡在舊的位置）。
    """
    return {
        "running_mode": "VIDEO",
        "num_hands": MAX_HANDS,
        "min_hand_detection_confidence": s.min_detection_confidence,
        "min_hand_presence_confidence": s.min_detection_confidence,
        "min_tracking_confidence": s.min_tracking_confidence,
    }


def hands_from_result(result, width: int, height: int, mirror: bool) -> list[HandFrame]:
    """MediaPipe 的結果（只看 ``hand_landmarks``、``handedness``，duck typing）→ 最多兩隻 :class:`HandFrame`。

    左右手照 ``mirror`` 換成**你的**手（``handedness_label``）；點的座標照原樣（出了畫面就是 < 0 或 > 1）。
    """
    hands = []
    lms_all = getattr(result, "hand_landmarks", None) or []
    cats_all = getattr(result, "handedness", None) or []
    for i, lms in enumerate(lms_all[:MAX_HANDS]):
        pts = tuple((float(p.x), float(p.y)) for p in lms)
        zs = tuple(float(getattr(p, "z", 0.0) or 0.0) for p in lms)  # 深度：手勢庫算手指彎曲要用
        cats = cats_all[i] if i < len(cats_all) else []
        side = handedness_label(cats[0].category_name if cats else "", mirror)
        score = float(getattr(cats[0], "score", 1.0) or 1.0) if cats else 1.0
        hands.append(HandFrame(pts, aspect=width / height if height else 4 / 3, handedness=side, z=zs, score=score))
    return hands


class CameraWorker(threading.Thread):
    def __init__(self, settings, model_dir: Path, sink: FrameSink) -> None:
        super().__init__(name="camera", daemon=True)
        self.settings = settings
        self.model_dir = model_dir
        self.sink = sink
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        try:
            self._run()
        except Exception as exc:  # noqa: BLE001 — 任何錯誤都要回報到 UI，不能默默死掉
            log.exception("鏡頭執行緒失敗")
            self.sink.on_status("error", str(exc))
            return
        self.sink.on_status("off")

    def _run(self) -> None:
        s = self.settings
        self.sink.on_status("starting", "載入手部模型…")
        model = ensure_model(self.model_dir, s.model_path)
        if self._stop_event.is_set():
            return

        import cv2  # 選配套件：只在真的開鏡頭時才載入
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions, vision

        opts = landmarker_options(s)
        options = vision.HandLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(model)),
            running_mode=vision.RunningMode[opts.pop("running_mode")], **opts,
        )
        self.sink.on_status("starting", f"打開鏡頭 #{s.device}…")
        backend = cv2.CAP_DSHOW if os.name == "nt" else cv2.CAP_ANY  # DirectShow 在 Windows 上開得比較快
        cap = cv2.VideoCapture(s.device, backend)
        landmarker = None
        try:
            if not cap.isOpened():
                raise RuntimeError(f"打不開鏡頭 #{s.device}（被別的程式佔用？或 [camera].device 要換一個號碼）")
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, s.width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, s.height)
            cap.set(cv2.CAP_PROP_FPS, 30)
            landmarker = vision.HandLandmarker.create_from_options(options)
            self.sink.on_status("watching")
            t0 = time.monotonic()
            last_ts = -1
            failures = 0
            size = None
            while not self._stop_event.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    failures += 1
                    if failures > 60:
                        raise RuntimeError("鏡頭一直沒有畫面")
                    time.sleep(0.03)
                    continue
                failures = 0
                if s.mirror:
                    frame = cv2.flip(frame, 1)  # 自拍視角：你往右，畫面上也往右
                h, w = frame.shape[:2]
                if size != (w, h):  # 鏡頭真的給的大小（要 640×480 不一定拿到）：狀態裡看得到
                    size = (w, h)
                    self.sink.on_status("watching", f"整個畫面 {w}×{h}")
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)  # 整張畫面送進去：不裁切、不縮小
                now = time.monotonic()
                ts = max(int((now - t0) * 1000), last_ts + 1)  # VIDEO 模式的時間戳要嚴格遞增
                last_ts = ts
                result = landmarker.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ts)
                del frame, rgb  # 影像到此為止，只留下關鍵點
                self.sink.on_frame(now, hands_from_result(result, w, h, s.mirror))
        finally:
            cap.release()
            if landmarker is not None:
                landmarker.close()


class FakeCameraWorker(threading.Thread):
    """``--fake-camera``：沒有鏡頭也能看整條管線（合成的手，照真實時間播放）。"""

    def __init__(self, sink: FrameSink, fps: float = 30.0) -> None:
        super().__init__(name="fake-camera", daemon=True)
        self.sink = sink
        self.fps = fps
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        self.sink.on_status("watching", "模擬鏡頭（合成的手）")
        start = time.monotonic()
        for t, hand in demo_loop(self.fps):
            if self._stop_event.is_set():
                break
            delay = start + t - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            self.sink.on_frame(start + t, hand)  # 一格：一串手（0～2 隻）
        self.sink.on_status("off")
