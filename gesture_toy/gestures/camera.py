"""鏡頭執行緒：OpenCV 讀畫面 → MediaPipe Hand Landmarker → 最多兩隻手、各 21 個 3D 點＋左右手 → 交給 sink
（偵測器與手勢庫在 sink 那邊：``runtime._on_frame``）。

**偵測範圍＝整個畫面、兩隻手，不管有沒有開練習場**（docs/gestures.md「鏡頭偵測範圍」）：
- 整張畫面（只有鏡像翻轉、換色彩順序）送進 MediaPipe，沒有裁切、沒有只看某一塊（ROI）、沒有縮小；
  MediaPipe 自己先在整張畫面找手掌，再追蹤每隻手（VIDEO 模式）。
- ``num_hands`` 永遠是 2（:func:`landmarker_options`）；「只評估有綁的手勢」只少算手勢，不少看手（``link.enabled_for``）。
- 手有一部分出了畫面時，MediaPipe 給的點可以在 0～1 外面：照原樣送（不夾回畫面裡），手勢庫才知道手正在滑出去。
- 狀態球裡那個放大的骨架只是**畫面**：鏡頭跟著手移動、放大給你看，偵測本身不受影響。

效能（``capture.py``、docs/research.md「效能」）：鏡頭執行緒只負責讀（拍到的時間跟著每一格走），
推論在另一條執行緒、永遠拿最新的一格（舊的丟掉，不排隊）；MediaPipe 用 :func:`inference_threads` 條執行緒；
鏡像＋換色寫進重複使用的緩衝區。每一段花多久記在 ``perf``（``gesture_toy/perf.py``）。

隱私規矩（tests/test_privacy.py 會掃這個資料夾）：
- 畫面只活在記憶體裡（讀到的那一格、等推論的那一格、重複使用的換色緩衝區）：不寫檔、不編碼成圖片、不送到網路、也不送給網頁。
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

from .capture import FrameSlot, Pacer, Processor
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


def inference_threads(cores: int | None = None) -> int:
    """MediaPipe 用幾條 CPU 執行緒（``BaseOptions.cpu_num_threads``；預設是 1 條）。

    量過（4 核心、一隻手、num_hands=2）：1 條 24 ms、2 條 17 ms、4 條 16 ms——2 條拿到大部分的好處，
    剩下的核心留給網頁（WebView2）與其他程式。只有 2 核心的電腦維持 1 條。
    """
    n = cores if cores is not None else (os.cpu_count() or 2)
    return 2 if n >= 4 else 1


def base_options(model: Path, BaseOptions) -> object:
    """``BaseOptions``：模型＋執行緒數（舊版 mediapipe 沒有 ``cpu_num_threads`` 就不給）。"""
    kw = {"model_asset_path": str(model)}
    if "cpu_num_threads" in getattr(BaseOptions, "__dataclass_fields__", {}):
        kw["cpu_num_threads"] = inference_threads()
    return BaseOptions(**kw)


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
    def __init__(self, settings, model_dir: Path, sink: FrameSink, perf=None,
                 pacer: Pacer | None = None) -> None:
        super().__init__(name="camera", daemon=True)
        self.settings = settings
        self.model_dir = model_dir
        self.sink = sink
        self.perf = perf      # gesture_toy/perf.py 的 PerfMonitor（None＝不量）
        self.pacer = pacer    # 沒看到手時省一點（capture.Pacer）；None＝每一格都做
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
            base_options=base_options(model, BaseOptions),
            running_mode=vision.RunningMode[opts.pop("running_mode")], **opts,
        )
        self.sink.on_status("starting", f"打開鏡頭 #{s.device}…")
        backend = cv2.CAP_DSHOW if os.name == "nt" else cv2.CAP_ANY  # DirectShow 在 Windows 上開得比較快
        cap = cv2.VideoCapture(s.device, backend)
        landmarker = None
        proc = None
        try:
            if not cap.isOpened():
                raise RuntimeError(f"打不開鏡頭 #{s.device}（被別的程式佔用？或 [camera].device 要換一個號碼）")
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, s.width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, s.height)
            cap.set(cv2.CAP_PROP_FPS, 30)
            small_buffer = cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)  # 驅動程式肯的話只排一格（不肯也沒關係：反正只拿最新的）
            landmarker = vision.HandLandmarker.create_from_options(options)
            if self.perf is not None:
                self.perf.camera_opened(backend=_backend_name(cap), requested=(s.width, s.height, 30),
                                        driver_fps=round(float(cap.get(cv2.CAP_PROP_FPS) or 0), 1),
                                        buffer=1 if small_buffer else "驅動預設", threads=inference_threads())
            slot = FrameSlot()
            proc = Processor(slot, self._processor(landmarker, mp, cv2), pacer=self.pacer, perf=self.perf)
            proc.start()
            self.sink.on_status("watching")
            failures = 0
            size = None
            while not self._stop_event.is_set():
                if proc.error is not None:
                    raise proc.error
                t_read = time.monotonic()
                ok, frame = cap.read()
                t = time.monotonic()  # 拍到（讀到）的時間：跟著這一格走，推論晚一點做也不會把時間拉長
                if not ok or frame is None:
                    failures += 1
                    if failures > 60:
                        raise RuntimeError("鏡頭一直沒有畫面")
                    time.sleep(0.03)
                    continue
                failures = 0
                h, w = frame.shape[:2]
                if size != (w, h):  # 鏡頭真的給的大小（要 640×480 不一定拿到）：狀態裡看得到
                    size = (w, h)
                    self.sink.on_status("watching", f"整個畫面 {w}×{h}")
                    if self.perf is not None:
                        self.perf.camera_opened(size=size)
                if self.perf is not None:
                    self.perf.captured(t, (t - t_read) * 1000)
                if slot.put(frame, t) and self.perf is not None and proc.mode == "active":
                    self.perf.dropped()  # 推論還在做上一格：沒處理到的那一格丟掉，只留最新的（idle 時本來就隔幾格才做，不算）
                del frame
        finally:
            if proc is not None:
                proc.stop()
                proc.join(timeout=2.0)
            cap.release()
            if landmarker is not None:
                landmarker.close()
            if self.perf is not None:
                self.perf.camera_closed()

    def _processor(self, landmarker, mp, cv2):
        """推論執行緒每一格做的事：鏡像＋換色（寫進重複使用的緩衝區）→ MediaPipe → 交給 sink。整張畫面送進去。"""
        s = self.settings
        perf = self.perf
        clock = time.monotonic
        bufs: dict[str, object] = {}
        stamp = {"t0": None, "last": -1}

        def process(frame, t: float) -> int:
            t_start = clock()
            h, w = frame.shape[:2]
            if bufs.get("shape") != frame.shape:  # 第一格、或鏡頭換了大小：重新配緩衝區（之後每一格重複用，省掉配記憶體）
                bufs.update(shape=frame.shape, rgb=frame.copy(), out=frame.copy())
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB, dst=bufs["rgb"])
            if s.mirror:
                rgb = cv2.flip(rgb, 1, dst=bufs["out"])  # 自拍視角：你往右，畫面上也往右
            t_prep = clock()
            if stamp["t0"] is None:
                stamp["t0"] = t
            ts = max(int((t - stamp["t0"]) * 1000), stamp["last"] + 1)  # VIDEO 模式的時間戳要嚴格遞增（用拍到的時間）
            stamp["last"] = ts
            result = landmarker.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ts)
            t_infer = clock()
            del rgb  # 影像到此為止，只留下關鍵點
            hands = hands_from_result(result, w, h, s.mirror)
            self.sink.on_frame(t, hands)
            if perf is not None:
                perf.processed(t, t_start, (t_prep - t_start) * 1000, (t_infer - t_prep) * 1000, clock(), len(hands))
            return len(hands)

        return process


def _backend_name(cap) -> str:
    try:
        return str(cap.getBackendName())
    except Exception:  # noqa: BLE001 — 舊版 OpenCV 沒有
        return ""


class FakeCameraWorker(threading.Thread):
    """``--fake-camera``：沒有鏡頭也能看整條管線（合成的手，照真實時間播放）。"""

    def __init__(self, sink: FrameSink, fps: float = 30.0, perf=None) -> None:
        super().__init__(name="fake-camera", daemon=True)
        self.sink = sink
        self.fps = fps
        self.perf = perf
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        self.sink.on_status("watching", "模擬鏡頭（合成的手）")
        perf = self.perf
        if perf is not None:
            perf.camera_opened(backend="fake", requested=(640, 480, int(self.fps)), size=(640, 480),
                               driver_fps=self.fps, buffer="—", threads=0)
            perf.set_mode("active")
        start = time.monotonic()
        for t, hand in demo_loop(self.fps):
            if self._stop_event.is_set():
                break
            delay = start + t - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            t0 = time.monotonic()
            self.sink.on_frame(start + t, hand)  # 一格：一串手（0～2 隻）
            if perf is not None:
                perf.captured(start + t, 0.0)
                perf.processed(start + t, t0, 0.0, 0.0, time.monotonic(), len(hand))
        if perf is not None:
            perf.camera_closed()
        self.sink.on_status("off")
