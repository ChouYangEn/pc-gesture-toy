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

**一次只有一個人拿著鏡頭**（2026-12 擁有者在 Windows 上撞到：改了設定、設定檔重新載入、鏡頭重開，
``cap.set(CAP_PROP_FRAME_HEIGHT)`` 丟「Unknown C++ exception from OpenCV code」，接著 ``cap.release()`` 也丟，把原本的錯蓋掉。
原因是舊的執行緒只被叫停、沒人等它放開，新的執行緒就用 DirectShow 打開同一支鏡頭、改解析度）：
- :data:`DEVICE_GATE`：打開 ``VideoCapture`` 之前先拿到這道門、放開裝置之後才還，還了之後至少隔 ``RELEASE_COOLDOWN`` 秒
  才給下一個。runtime 也會先停、等舊的執行緒結束才開新的（``runtime.camera_restart``）；這道門是最後一道保險。
- OpenCV 的呼叫都可能丟例外：``set`` 是盡力而為（不接受就用鏡頭自己的解析度，``cap.get`` 讀回來記在 log）；
  ``release`` 丟例外只記一行，不蓋掉原本的錯、也不讓執行緒默默死掉（:func:`release_quietly`）。
- Windows 先用 DirectShow，打不開或讀不到畫面就換 Media Foundation，再換 OpenCV 自己挑（:func:`backends`），log 寫用哪一個。
- 暫時性的失敗（被佔用、還沒放開、沒畫面）自動重試幾次（``RETRY_DELAYS``，狀態 ``starting`` 寫「幾秒後自動重試」），
  還是不行才停下來（狀態 ``error``），用一句中文說原因和怎麼辦；按鏡頭開關（或 C）就是重試。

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
FPS = 30

RETRY_DELAYS = (2.0, 4.0, 8.0)  # 暫時性的失敗：等這麼久再試；用完了就停下來說原因
RELEASE_COOLDOWN = 0.5          # 放開鏡頭之後，下一次打開前至少等多久（DirectShow 的驅動要一點時間真的放掉）
GATE_TIMEOUT = 10.0             # 等上一個放開鏡頭最多等多久（卡在驅動裡的 read）：等不到就當暫時性的失敗
PROBE_SECONDS = 3.0             # 打開之後在這麼久之內讀得到一格，才算這個後端能用（有些鏡頭剛打開前幾格是空的）
READ_FAILURES_MAX = 60          # 看著看著連續這麼多格沒畫面：放開、重開
STABLE_SECONDS = 30.0           # 好好看了這麼久才又出問題＝新的一次，重試次數重算

# [camera] 裡鏡頭執行緒真的會用到的欄位：改了這些才要重開（enabled 是開關、preview 只是畫面，都不用重開）
WORKER_FIELDS = ("device", "mirror", "width", "height", "model_path", "min_detection_confidence",
                 "min_tracking_confidence")
BACKEND_LABELS = {"CAP_DSHOW": "DirectShow", "CAP_MSMF": "Media Foundation", "CAP_ANY": "OpenCV 自動選"}
GIVE_UP_HINT = "關掉正在用鏡頭的程式（視訊會議、相機 App）之後，按鏡頭開關（或 C）重試；一直這樣就換 [camera] device 的號碼"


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


def needs_restart(old, new) -> bool:
    """``[camera]`` 改了要不要重開鏡頭（``runtime.apply_config``）：只看 :data:`WORKER_FIELDS`。"""
    return any(getattr(old, f) != getattr(new, f) for f in WORKER_FIELDS)


def backends(os_name: str = os.name) -> tuple[str, ...]:
    """依序試的 OpenCV 後端（cv2 的常數名）。Windows：DirectShow（開得快）→ Media Foundation → OpenCV 自己挑。"""
    return ("CAP_DSHOW", "CAP_MSMF", "CAP_ANY") if os_name == "nt" else ("CAP_ANY",)


class CameraTrouble(Exception):
    """暫時性的鏡頭問題（被佔用、還沒放開、沒畫面）：放開裝置、等一下再試。訊息是給人看的中文。"""


def _cv2_error(cv2) -> type[BaseException]:
    return getattr(cv2, "error", RuntimeError)


def release_quietly(cap) -> None:
    """放開鏡頭；OpenCV 在這裡丟例外也只記一行：不能蓋掉原本的錯，也不能讓執行緒默默死掉。"""
    if cap is None:
        return
    try:
        cap.release()
    except Exception as exc:  # noqa: BLE001 — 放不掉也要繼續往下走（還門、回報原本的錯）
        log.warning("放開鏡頭時 OpenCV 出錯（不影響之後重開）：%s", exc)


def _close_quietly(thing) -> None:
    try:
        thing.close()
    except Exception as exc:  # noqa: BLE001
        log.warning("關掉手部模型時出錯：%s", exc)


class DeviceGate:
    """這個行程裡同一時間只有一個執行緒拿著鏡頭（一個打開的 ``VideoCapture``）。

    打開之前 :meth:`acquire`、放開之後 :meth:`release`；還了之後至少隔 ``cooldown`` 秒才給下一個。
    """

    def __init__(self, cooldown: float = RELEASE_COOLDOWN) -> None:
        self.cooldown = cooldown
        self._lock = threading.Lock()
        self._released_at = float("-inf")

    def busy(self) -> bool:
        return self._lock.locked()

    def acquire(self, stop: threading.Event, timeout: float = GATE_TIMEOUT, poll: float = 0.05) -> bool:
        """拿到了＝True；被叫停或等太久＝False（呼叫的人看 ``stop`` 分辨是哪一種）。"""
        deadline = time.monotonic() + timeout
        while not self._lock.acquire(timeout=poll):
            if stop.is_set() or time.monotonic() >= deadline:
                return False
        wait = self._released_at + self.cooldown - time.monotonic()
        if stop.is_set() or (wait > 0 and stop.wait(wait)):
            self._lock.release()
            return False
        return True

    def release(self) -> None:
        self._released_at = time.monotonic()
        self._lock.release()


DEVICE_GATE = DeviceGate()


class _MediaPipeHands:
    """MediaPipe Hand Landmarker（:func:`landmarker_options`：VIDEO 模式、兩隻手、整個畫面）。測試換成假的。"""

    def __init__(self, model: Path, s) -> None:
        import mediapipe as mp  # 選配套件：只在真的開鏡頭時才載入
        from mediapipe.tasks.python import BaseOptions, vision

        opts = landmarker_options(s)
        options = vision.HandLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(model)),
            running_mode=vision.RunningMode[opts.pop("running_mode")], **opts,
        )
        self._mp = mp
        self._landmarker = vision.HandLandmarker.create_from_options(options)

    def detect(self, rgb, ts_ms: int):
        mp = self._mp
        return self._landmarker.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ts_ms)

    def close(self) -> None:
        self._landmarker.close()


class CameraWorker(threading.Thread):
    """一支鏡頭的執行緒：載入模型 → 拿到 :data:`DEVICE_GATE` → 打開（換後端）→ 一直看到被叫停；
    暫時性的失敗放開裝置、等一下重試。

    ``cv2``、``hands``（``(model, settings) -> 有 detect／close 的物件``）、``gate`` 給測試換成假的。
    """

    def __init__(self, settings, model_dir: Path, sink: FrameSink, *, cv2=None, hands=None,
                 gate: DeviceGate | None = None, retry_delays: tuple[float, ...] | None = None,
                 os_name: str | None = None) -> None:
        super().__init__(name="camera", daemon=True)
        self.settings = settings
        self.model_dir = model_dir
        self.sink = sink
        self.gate = gate or DEVICE_GATE
        self.retry_delays = tuple(RETRY_DELAYS if retry_delays is None else retry_delays)
        self.os_name = os_name or os.name
        self.backend = ""  # 現在用哪個後端（給人看的名字）
        self._cv2 = cv2
        self._make_hands = hands or _MediaPipeHands
        self._preferred = ""  # 上一次打得開的後端：重開時先試它
        self._good_since: float | None = None
        self._t0 = time.monotonic()
        self._last_ts = -1
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()

    @property
    def stopping(self) -> bool:
        return self._stop_event.is_set()

    def run(self) -> None:
        try:
            self._run()
        except CameraTrouble as exc:  # 重試用完了：說原因和怎麼辦（按鏡頭開關就是重試）
            log.error("鏡頭開不起來：%s", exc)
            self.sink.on_status("error", f"{exc}。{GIVE_UP_HINT}")
            return
        except Exception as exc:  # noqa: BLE001 — 任何錯誤都要回報到 UI，不能默默死掉
            log.exception("鏡頭執行緒失敗")
            self.sink.on_status("error", str(exc))
            return
        self.sink.on_status("off")

    def _run(self) -> None:
        s = self.settings
        self.sink.on_status("starting", "載入手部模型…")
        model = ensure_model(self.model_dir, s.model_path)
        if self.stopping:
            return
        if self._cv2 is None:
            import cv2  # 選配套件：只在真的開鏡頭時才載入

            self._cv2 = cv2
        hands = self._make_hands(model, s)
        try:
            tries = 0
            while not self.stopping:
                try:
                    self._session(hands)
                    return  # 被叫停了（關鏡頭、換設定）
                except CameraTrouble as exc:
                    if self._good_since is not None and time.monotonic() - self._good_since >= STABLE_SECONDS:
                        tries = 0  # 好好看了一陣子才出問題：重新算
                    if tries >= len(self.retry_delays):
                        raise
                    delay = self.retry_delays[tries]
                    tries += 1
                    log.warning("%s；%g 秒後重試（%d/%d）", exc, delay, tries, len(self.retry_delays))
                    self.sink.on_status("starting", f"{exc}，{delay:g} 秒後自動重試（{tries}/{len(self.retry_delays)}）")
                    if self._stop_event.wait(delay):
                        return
        finally:
            _close_quietly(hands)

    def _session(self, hands) -> None:
        """拿到門 → 打開 → 一直看到停下來。不管怎麼結束都先放開裝置、再還門。"""
        s = self.settings
        if self.gate.busy():
            self.sink.on_status("starting", "等剛才的鏡頭放開…")
        if not self.gate.acquire(self._stop_event):
            if self.stopping:
                return
            raise CameraTrouble("剛才的鏡頭還沒放開（驅動卡住了？拔掉再插上鏡頭，或重開 GestureToy）")
        cap = None
        self._good_since = None
        try:
            self.sink.on_status("starting", f"打開鏡頭 #{s.device}…")
            cap, note = self._open()
            if cap is not None:
                self._watch(cap, hands, note)
        except CameraTrouble:
            raise
        except _cv2_error(self._cv2) as exc:
            raise CameraTrouble(f"鏡頭 #{s.device} 出錯了（OpenCV：{exc}）") from exc
        finally:
            release_quietly(cap)
            self.gate.release()

    def _open(self):
        """照 :func:`backends` 的順序試：打得開、讀得到畫面才算數。回傳 ``(cap, 給人看的一句話)``；被叫停回傳 ``(None, "")``。"""
        cv2, s = self._cv2, self.settings
        err = _cv2_error(cv2)
        order = [b for b in backends(self.os_name) if hasattr(cv2, b)]
        if self._preferred in order:
            order.remove(self._preferred)
            order.insert(0, self._preferred)
        problems: list[str] = []
        no_frames = False
        for i, name in enumerate(order):
            if self.stopping or (i and self._stop_event.wait(RELEASE_COOLDOWN)):  # 換後端之前也讓驅動放乾淨
                return None, ""
            label = BACKEND_LABELS.get(name, name)
            cap = None
            try:
                cap = cv2.VideoCapture(s.device, getattr(cv2, name))
                if not cap.isOpened():
                    problems.append(f"{label} 打不開")
                    release_quietly(cap)
                    continue
                note = self._configure(cap, label)
                if not self._probe(cap):
                    release_quietly(cap)
                    if self.stopping:
                        return None, ""
                    problems.append(f"{label} 讀不到畫面")
                    no_frames = True
                    continue
            except err as exc:
                problems.append(f"{label}：{exc}")
                release_quietly(cap)
                continue
            except BaseException:  # 意料之外的錯：照樣往上丟，但先放開這一個
                release_quietly(cap)
                raise
            if problems:
                log.info("鏡頭 #%s 改用 %s（%s）", s.device, label, "；".join(problems))
            self._preferred, self.backend = name, label
            return cap, note
        log.warning("鏡頭 #%s 打不開：%s", s.device, "；".join(problems) or "OpenCV 沒有可以用的後端")
        if no_frames:
            raise CameraTrouble(f"鏡頭 #{s.device} 打開了但讀不到畫面：被別的程式佔用，或鏡頭的隱私開關／蓋子關著")
        raise CameraTrouble(f"鏡頭 #{s.device} 被別的程式佔用，或剛剛還沒放開")

    def _configure(self, cap, label: str) -> str:
        """解析度、fps 是盡力而為：鏡頭不接受（有些 DirectShow 驅動直接丟例外）就用它自己的。回傳給人看的一句話。

        已經是要的大小就不改：DirectShow 每改一次解析度都要停下來重建一次（擁有者撞到的例外就是在這一步）。
        寬高一起改（DirectShow 要兩個都設了才真的換）。
        """
        cv2, s = self._cv2, self.settings
        err = _cv2_error(cv2)

        def get(prop) -> int:
            try:
                return int(round(float(cap.get(prop) or 0)))
            except (err, TypeError, ValueError):
                return 0

        want = ((cv2.CAP_PROP_FRAME_WIDTH, s.width, "寬"), (cv2.CAP_PROP_FRAME_HEIGHT, s.height, "高"))
        todo = [w for w in want if get(w[0]) != w[1]]
        if todo:
            todo = list(want)
        if abs(get(cv2.CAP_PROP_FPS) - FPS) >= 1:
            todo.append((cv2.CAP_PROP_FPS, FPS, "fps"))
        refused = []
        for prop, value, what in todo:
            try:
                cap.set(prop, value)
            except err as exc:
                refused.append((what, value, exc))
        w, h = get(cv2.CAP_PROP_FRAME_WIDTH), get(cv2.CAP_PROP_FRAME_HEIGHT)
        size = f"{w}×{h}" if w and h else "不知道"
        if refused:
            log.warning("鏡頭 #%s（%s）不接受 %s；照它的來（它說 %s）", s.device, label,
                        "、".join(f"{what}={v}（{e}）" for what, v, e in refused), size)
        else:
            log.info("鏡頭 #%s 用 %s 打開：要 %d×%d，它說 %s", s.device, label, s.width, s.height, size)
        if any(what in ("寬", "高") for what, _, _ in refused):
            return f"這支鏡頭不支援 {s.width}×{s.height}，已改用它預設的解析度"
        return ""

    def _probe(self, cap) -> bool:
        """打開了不代表有畫面（被別的程式佔著時常常「打得開、讀不到」）：``PROBE_SECONDS`` 內讀到一格才算。"""
        err = _cv2_error(self._cv2)
        deadline = time.monotonic() + PROBE_SECONDS
        while not self.stopping:
            try:
                ok, frame = cap.read()
            except err as exc:
                log.debug("試讀畫面失敗：%s", exc)
                ok, frame = False, None
            if ok and frame is not None:
                return True
            if time.monotonic() >= deadline or self._stop_event.wait(0.05):
                return False
        return False

    def _watch(self, cap, hands, note: str) -> None:
        """一直讀、整張畫面送進 MediaPipe（只有鏡像翻轉、換色彩順序），直到被叫停。"""
        cv2, s = self._cv2, self.settings
        err = _cv2_error(cv2)
        self.sink.on_status("watching")
        self._good_since = time.monotonic()
        failures = 0
        size = None
        while not self.stopping:
            try:
                ok, frame = cap.read()
            except err as exc:  # 偶爾讀不到：跟沒畫面一樣算
                log.debug("讀畫面失敗：%s", exc)
                ok, frame = False, None
            if not ok or frame is None:
                failures += 1
                if failures > READ_FAILURES_MAX:
                    raise CameraTrouble(f"鏡頭 #{s.device} 沒有畫面了（拔掉了？被別的程式搶走？）")
                self._stop_event.wait(0.03)
                continue
            failures = 0
            if s.mirror:
                frame = cv2.flip(frame, 1)  # 自拍視角：你往右，畫面上也往右
            h, w = frame.shape[:2]
            if size != (w, h):  # 鏡頭真的給的大小（要 640×480 不一定拿到）：狀態裡看得到（大小一定寫在最前面）
                size = (w, h)
                self.sink.on_status("watching", f"整個畫面 {w}×{h}" + (f" · {note}" if note else ""))
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)  # 整張畫面送進去：不裁切、不縮小
            now = time.monotonic()
            ts = max(int((now - self._t0) * 1000), self._last_ts + 1)  # VIDEO 模式的時間戳要嚴格遞增（重開也一樣）
            self._last_ts = ts
            result = hands.detect(rgb, ts)
            del frame, rgb  # 影像到此為止，只留下關鍵點
            self.sink.on_frame(now, hands_from_result(result, w, h, s.mirror))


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
