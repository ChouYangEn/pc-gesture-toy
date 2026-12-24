"""效能：Python 管線的預算、門檻照秒數算（15／30 fps、時間戳抖動）、只處理最新的一格、沒手時省一點、
給網頁的快照節流、效能報告與 ``--perf``、叫出來時先擺視窗再搶焦點。
v0.4.0（P13）：閒置降速之後第一隻手出現，武裝照樣 0.5 秒；``[camera] num_hands`` 接到 MediaPipe；太暗、太慢的提示。

不碰真的鏡頭：鏡頭執行緒用假的 cv2／mediapipe（只有這幾個函式），推論的時間用 sleep 模擬。
預算故意給得很寬（CI 的 Windows 機器慢、又跟別的工作搶 CPU）：守的是「沒有變成十倍慢」，真的數字看
``python tools/perf_report.py``、擁有者電腦上的 ``python -m gesture_toy --perf 20``。
"""

from __future__ import annotations

import getpass
import itertools
import math
import platform as pyplatform
import sys
import threading
import time
import types
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from gesture_toy import config as configmod
from gesture_toy import perf as perfmod
from gesture_toy.gestures import swipelab
from gesture_toy.gestures import capture
from gesture_toy.gestures import link
from gesture_toy.gestures.capture import FrameSlot, Hints, LightRules, Pace, Pacer, Processor
from gesture_toy.gestures.detector import DetectorConfig
from gesture_toy.gestures.hands import HandTracker
from gesture_toy.gestures.library import GestureEngine
from gesture_toy.gestures.strokes import ema_weight
from gesture_toy.gestures.synthetic import demo_loop, frames2, hand as synth_hand
from gesture_toy.perf import PerfMonitor, summarize
from gesture_toy.runtime import Runtime

from conftest import PORT, TOKEN, V030, auth, wait_for


def make_rt(tmp_path, platform, cfg=None) -> Runtime:
    cfg = cfg or configmod.load(V030)  # 0.3.0 的種子：左右滑也綁著（v0.4.0 的種子只綁三個手勢）
    return Runtime(cfg, platform, token=TOKEN, port=PORT, home=tmp_path, gestures_dir=tmp_path / "g")


# ---------------------------------------------------------------- Python 管線的預算

@pytest.mark.parametrize("panel", ["none", "practice"])
def test_python_pipeline_fits_in_a_frame(tmp_path, platform, panel):
    """一格 runtime._on_frame（偵測器、手勢庫、工具列、推給網頁）：這台開發機約 0.1 ms，預算 4 ms 平均、15 ms p95。
    30 fps 一格只有 33 ms，推論要拿走大部分；Python 這一段不准吃掉它。"""
    rt = make_rt(tmp_path, platform)
    rt.set_panel(panel)  # 練習場：70 個手勢全部評估
    try:
        ms = []
        for t, hands in itertools.islice(demo_loop(30.0), 600):
            a = time.perf_counter()
            rt._on_frame(t, hands)
            ms.append((time.perf_counter() - a) * 1000)
        s = summarize(ms)
        assert s["avg"] < 4.0 and s["p95"] < 15.0, s
        p = rt.perf.snapshot()["ms"]["pipeline"]
        assert p and p["n"] == perfmod.WINDOW  # 每一格都量了（留最近 WINDOW 筆）
    finally:
        rt.shutdown()


@pytest.mark.parametrize("fps", [30, 15])
def test_a_30_fps_camera_gets_the_full_skeleton_rate(tmp_path, platform, fps):
    """30 fps 的兩格是 0.0666…（比 1/15 少一點點）：以前要等第三格，骨架只有 10 次／秒、快照 7.5 次／秒，畫面看起來一頓一頓的。"""
    rt = make_rt(tmp_path, platform)
    got: list[dict] = []
    rt.hub.publish = got.append
    try:
        for t, hands in frames2([(4.0, {"right": ((0.4, 0.5), (0.6, 0.55), "fist")})], fps=fps):
            rt._on_frame(t, hands)
        marks = len([e for e in got if e["type"] == "landmarks"])
        det = len([e for e in got if e["type"] == "detector"])
        assert marks >= 4 * min(15, fps) - 2, marks
        assert det >= 4 * fps / math.ceil(fps / 10 - 1e-6) - 2, det  # 30 fps：每 3 格（10 次／秒）；15 fps：每 2 格
    finally:
        rt.shutdown()


def test_snapshots_are_built_only_when_they_are_sent(tmp_path, platform):
    """給網頁的偵測器快照最多 10 次／秒、骨架最多 15 次／秒，跟鏡頭的 fps 無關；不送的那一格不算快照。"""
    rt = make_rt(tmp_path, platform)
    got: list[dict] = []
    rt.hub.publish = got.append
    calls = {"det": 0, "lib": 0}
    real_det, real_lib = rt.detector.snapshot, rt.engine.snapshot

    def det_snap(t):
        calls["det"] += 1
        return real_det(t)

    def lib_snap():
        calls["lib"] += 1
        return real_lib()

    rt.detector.snapshot = det_snap
    rt.engine.snapshot = lib_snap
    try:
        # 4 秒、60 fps、手一直在畫面裡慢慢晃（不觸發任何東西）
        seq = frames2([(4.0, {"right": ((0.4, 0.5), (0.6, 0.55), "fist")})], fps=60)
        for t, hands in seq:
            rt._on_frame(t, hands)
        det = [e for e in got if e["type"] == "detector"]
        marks = [e for e in got if e["type"] == "landmarks"]
        assert 30 <= len(det) <= 4 * 10 + 5
        assert 45 <= len(marks) <= 4 * 15 + 5
        assert calls["lib"] == len(det)                       # 手勢庫的快照只在推的時候算
        assert calls["det"] <= len(det) + len(marks)          # 偵測器的快照：推快照或骨架的時候才算
        assert calls["det"] < len(seq) / 2
    finally:
        rt.shutdown()


# ---------------------------------------------------------------- 門檻照秒數：15／30 fps、抖動

def test_detector_events_are_only_sent_when_something_changed(tmp_path, platform):
    """鏡頭開著、沒有手（最常見的狀態）：偵測器的快照不變就不推給網頁——以前照樣每秒 10 筆，網頁就每秒醒來重畫 10 次。
    手一出現、開始倒數，馬上照舊最多 10 次／秒。"""
    rt = make_rt(tmp_path, platform)
    got: list[dict] = []
    rt.hub.publish = got.append
    try:
        for i in range(150):  # 5 秒沒有手
            rt._on_frame(50.0 + i / 30, [])
        assert len([e for e in got if e["type"] == "detector"]) <= 1, [e["type"] for e in got]
        got.clear()
        for t, hands in itertools.islice(demo_loop(30.0), 90):  # 3 秒合成的手：舉起來、準備、滑
            rt._on_frame(60.0 + t, hands)
        n = len([e for e in got if e["type"] == "detector"])
        assert 10 <= n <= 45, n
        got.clear()
        for i in range(150):  # 手走了：最後的樣子送完就安靜
            if i == 60:
                settled = len(got)
            rt._on_frame(70.0 + i / 30, [])
        tail = [e for e in got if e["type"] == "detector"]
        assert tail and len(tail) <= 8, len(tail)
        assert not [e for e in got[settled:] if e["type"] == "detector"]  # 後面 3 秒一筆都沒有
        assert tail[-1]["hand"] is False  # 網頁最後拿到的是「沒有手」
    finally:
        rt.shutdown()


def test_smoothing_is_time_based():
    """「30 fps 時新值佔 a」：15 fps 的一步＝30 fps 的兩步（時間常數一樣），30 fps 就是原本的 a。"""
    for a in (0.45, 0.5, 0.6):
        assert ema_weight(a, 1 / 30) == pytest.approx(a)
        one = 1 - ema_weight(a, 2 / 30)
        two = (1 - ema_weight(a, 1 / 30)) ** 2
        assert one == pytest.approx(two)
        assert ema_weight(a, 10.0) == pytest.approx(1.0)
    assert ema_weight(0.6, 0.0) == 0.6 and ema_weight(1.0, 0.07) == 1.0


def test_realistic_swipes_work_the_same_at_15_and_30_fps_with_jitter():
    """便宜的鏡頭在暗的地方掉到 15 fps、USB 送來的間隔不整齊：滑動的成功率與「多快觸發」不能跟 30 fps 差很多。"""
    det = DetectorConfig.preset("easy")
    a = swipelab.timed(det, fps=30, jitter=0.008, n=20)
    b = swipelab.timed(det, fps=15, jitter=0.012, n=20)
    assert a.rate >= 0.8 and b.rate >= 0.8, (a.rate, b.rate)
    assert abs(a.rate - b.rate) <= 0.1
    # 開始滑 → 觸發：15 fps 最多晚一兩格（不是兩倍）
    assert swipelab.Timing.pct(b.onset_to_fire, 0.5) <= swipelab.Timing.pct(a.onset_to_fire, 0.5) + 0.1
    # 張開停住 → 武裝：照秒數（arm_hold 0.5 秒），不照格數
    for r in (a, b):
        assert 0.3 <= swipelab.Timing.pct(r.hold_to_armed, 0.5) <= 0.6


@pytest.mark.parametrize("fps", [15.0, 30.0])
def test_pinch_is_recognized_after_the_same_time_at_any_fps(fps):
    """捏的距離有平滑：照時間算，30 fps 與 15 fps 都是捏下去之後約 1/15 秒認出來
    （以前一格一格平滑：15 fps 要 0.13 秒、10 fps 0.2 秒）。"""
    seq = frames2([(0.6, {"right": ((0.5, 0.5), None, "open")}), (0.6, {"right": ((0.5, 0.5), None, "pinch")})], fps=fps)
    tr = HandTracker()
    t_pinch = seq[round(0.6 * fps)][0]
    got = None
    for t, hands in seq:
        if any(e.kind == "pinch_start" for e in tr.update(t, hands)):
            got = t
            break
    assert got is not None and got - t_pinch <= 0.075


# ---------------------------------------------------------------- 只處理最新的一格（grab-latest）

class FakeFrame:
    """假的影像：只有 shape／copy（測試不需要 numpy）。``i``＝第幾格，``t``＝拍到的時間。"""

    def __init__(self, i: int, t: float, hand: bool = True, shape=(480, 640, 3)) -> None:
        self.i, self.t, self.hand, self.shape = i, t, hand, shape

    def copy(self):
        return FakeFrame(self.i, self.t, self.hand, self.shape)


def test_frame_slot_keeps_only_the_newest():
    slot = FrameSlot()
    assert slot.put("a", 1.0) is False
    assert slot.put("b", 2.0) is True  # 「a」還沒被拿走就換掉了
    assert slot.take(0.01) == ("b", 2.0)
    assert slot.take(0.01) is None
    slot.put("c", 3.0)
    slot.close()
    assert slot.take(0.01) is None and slot.put("d", 4.0) is False  # 關了：清空、不再收


def test_processor_takes_the_newest_frame_and_keeps_capture_times():
    """鏡頭 100 fps、推論一格 30 ms：處理到的永遠是最新的那一格（不排隊），時間戳是拍到的時間。"""
    slot = FrameSlot()
    seen: list[tuple[int, float, float, float]] = []  # (第幾格, 那一格拍到的時間, 交給處理的時間戳, 開始處理)

    def process(frame, t):
        seen.append((frame.i, frame.t, t, time.monotonic()))
        time.sleep(0.03)
        return 1

    proc = Processor(slot, process)
    proc.start()
    stop = threading.Event()
    newest = {"i": -1}

    def camera():
        i = 0
        while not stop.is_set():
            t = time.monotonic()
            newest["i"] = i
            slot.put(FakeFrame(i, t), t)
            i += 1
            time.sleep(0.01)

    cam = threading.Thread(target=camera, daemon=True)
    cam.start()
    time.sleep(0.6)
    stop.set()
    cam.join(1)
    proc.stop()
    proc.join(1)
    assert not proc.is_alive() and proc.error is None
    assert len(seen) >= 8 and slot.replaced >= len(seen)  # 處理不到的那幾格丟掉了
    idx = [i for i, _, _, _ in seen]
    assert idx == sorted(set(idx))
    ages = [start - t for _, _, t, start in seen]
    assert sorted(ages)[len(ages) // 2] < 0.03  # 拿到的那一格最多是一格之前拍的（不是排了好幾格）
    assert all(shot == t for _, shot, t, _ in seen)  # 時間戳＝拍到的時間，不是開始處理的時間


def test_pacer_modes():
    p = Pacer(Pace(idle_after=2.0, idle_fps=10.0, rest_fps=4.0))
    assert p.mode(10.0, last_hand=9.0) == "active" and p.interval("active") == 0.0
    assert p.mode(12.0, last_hand=9.0) == "idle" and p.interval("idle") == pytest.approx(0.1)
    needed = {"on": False}
    q = Pacer(needed=lambda: needed["on"])
    assert q.mode(0.0, 0.0) == "rest" and q.interval("rest") == pytest.approx(1 / Pace().rest_fps)
    needed["on"] = True
    assert q.mode(0.0, 0.0) == "active"


def test_idle_without_hands_then_back_to_every_frame_when_a_hand_appears():
    """沒看到手一陣子：降到 idle_fps；手一出現：每一格都做（手伸進來最多晚一格）。"""
    slot = FrameSlot()
    hand = {"on": False}
    done: list[float] = []
    perf = PerfMonitor()

    def process(frame, t):
        done.append(time.monotonic())
        return 1 if hand["on"] else 0

    proc = Processor(slot, process, pacer=Pacer(Pace(idle_after=0.1, idle_fps=10.0)), perf=perf)
    proc.start()
    stop = threading.Event()

    def camera():
        i = 0
        while not stop.is_set():
            t = time.monotonic()
            slot.put(FakeFrame(i, t), t)
            i += 1
            time.sleep(0.005)  # 200 fps

    cam = threading.Thread(target=camera, daemon=True)
    cam.start()
    try:
        assert wait_for(lambda: proc.mode == "idle", 2.0)
        n0, t0 = len(done), time.monotonic()
        time.sleep(0.5)
        idle_rate = (len(done) - n0) / (time.monotonic() - t0)
        assert idle_rate <= 14, idle_rate  # 每秒 10 格（給一點餘裕）
        assert perf.snapshot()["mode"] == "idle"
        hand["on"] = True
        assert wait_for(lambda: proc.mode == "active", 1.0)
        n1, t1 = len(done), time.monotonic()
        time.sleep(0.3)
        assert (len(done) - n1) / (time.monotonic() - t1) > 2 * idle_rate  # 看到手：每一格都做
    finally:
        stop.set()
        cam.join(1)
        proc.stop()
        proc.join(1)


def test_idle_pacing_does_not_slow_down_the_first_arming():
    """計畫 6.4／P13：沒看到手時降到 15 fps 省電，但**不能讓叫出來的第一下變慢**——手伸進來到武裝好，
    照樣是停住 0.5 秒（＋最多一格 idle 的間隔）。真的推論執行緒、真的手勢庫，鏡頭 30 fps。"""
    det = DetectorConfig.preset("easy")
    arm = det.arm_hold
    slot = FrameSlot()
    tracker = HandTracker(det)
    engine = GestureEngine(link.engine_config(det), enabled={"motion.swipe_up"})
    pace = Pace(idle_after=0.2, idle_fps=15.0)
    hand_from: dict = {}
    armed: list[float] = []

    def process(frame, t):
        hands = [synth_hand(0.5, 0.5, 0.2, pose="open", handedness="right")] if "t" in hand_from and t >= hand_from["t"] else []
        tracker.update(t, hands)
        for e in engine.update(link.to_frame(t, tracker.last)):
            if e.name == "clutch" and e.phase == "hold" and not armed:
                armed.append(t)
        return len(hands)

    proc = Processor(slot, process, pacer=Pacer(pace))
    proc.start()
    stop = threading.Event()

    def camera():
        i = 0
        while not stop.is_set():
            t = time.monotonic()
            slot.put(FakeFrame(i, t), t)
            i += 1
            time.sleep(1 / 30)

    cam = threading.Thread(target=camera, daemon=True)
    cam.start()
    try:
        assert wait_for(lambda: proc.mode == "idle", 2.0)
        time.sleep(0.3)  # 確定已經在 15 fps 跑了一陣子
        hand_from["t"] = time.monotonic()  # 手伸進來（之後拍到的每一格都有手）
        assert wait_for(lambda: bool(armed), 3.0)
    finally:
        stop.set()
        cam.join(1)
        proc.stop()
        proc.join(1)
    took = armed[0] - hand_from["t"]
    # 停住 arm_hold 秒才武裝（規則本來就要等的）；降速最多多一格 idle 的間隔（1/15 秒）＋一格 30 fps＋排程的餘裕
    # （開發機量到 0.50～0.56 秒；Windows 的計時器一格 15.6 ms）。一直停在每秒 3 格的話量到 0.67～1.0 秒
    assert arm - 0.05 <= took <= arm + 1 / pace.idle_fps + 1 / 30 + 0.07, took


# ---------------------------------------------------------------- 光線與速度的提示（capture.Hints，計畫 4.7）

def test_brightness_samples_a_few_pixels_and_keeps_only_a_number():
    np = pytest.importorskip("numpy")
    frame = np.zeros((720, 1280, 3), dtype=np.uint8)
    frame[:, 640:] = 200
    assert capture.brightness(frame) == pytest.approx(100, abs=3)
    assert capture.brightness(FakeFrame(0, 0.0)) is None  # 假畫面（沒有像素）：不說
    assert capture.brightness(None) is None


def test_hints_say_too_dark_after_a_while_once_per_ten_minutes_and_dark_wins_over_slow():
    r = LightRules(hold=3.0, clear=3.0, repeat=600.0)
    h = Hints(r)
    for t in range(0, 3):
        h.level(float(t), 20.0)
    assert h.text() == ""  # 才 2 秒：開關燈的那一下不算
    h.level(3.0, 20.0)
    assert h.text() == capture.DARK_TEXT
    h.level(4.0, 50.0)  # 在遲滯的中間：照舊
    assert h.text() == capture.DARK_TEXT
    for t in (5.0, 7.0, 8.0):
        h.level(t, 120.0)
    assert h.text() == ""  # 亮了 3 秒：收起來
    for t in (10.0, 20.0, 30.0):
        h.level(t, 20.0)
    assert h.text() == ""  # 10 分鐘內同一句不再說
    for t in (603.0, 606.0):
        h.level(t, 20.0)
    assert h.text() == capture.DARK_TEXT

    s = Hints(r)
    t = 0.0
    for _ in range(5 * 12):  # 12 fps、5 秒
        s.frame(t)
        t += 1 / 12
    assert s.text() == capture.slow_text(12) and "12 格／秒" in s.text()
    s.level(t, 10.0)
    s.level(t + 3.0, 10.0)
    assert s.text() == capture.DARK_TEXT  # 暗通常就是慢的原因：說暗
    quiet = Hints(r, slow=False)  # 打開的時候已經說過這支鏡頭慢：不再說一次
    t = 0.0
    for _ in range(5 * 12):
        quiet.frame(t)
        t += 1 / 12
    assert quiet.text() == "" and quiet.fps == pytest.approx(12, abs=0.5)


# ---------------------------------------------------------------- 鏡頭執行緒（假的 cv2／mediapipe）

class _FakeCap:
    """假的 cv2.VideoCapture：100 fps、每一格記下拍到的時間。"""

    instances: list["_FakeCap"] = []

    def __init__(self, device, backend):
        self.props: dict = {}
        self.released_at: float | None = None
        self.n = 0
        self.log: list[tuple[int, float]] = []
        _FakeCap.instances.append(self)

    def isOpened(self):
        return True

    def set(self, k, v):
        self.props[k] = v
        return True

    def get(self, k):
        return 30.0

    def getBackendName(self):
        return "FAKE"

    def read(self):
        time.sleep(0.01)
        t = time.monotonic()
        self.n += 1
        self.log.append((self.n, t))
        return True, FakeFrame(self.n, t, hand=(self.n // 20) % 2 == 0)

    def release(self):
        self.released_at = time.monotonic()


def _fake_camera_modules(detect_ms: float = 25.0, fail_after: int | None = None):
    calls: list[tuple[int, int, float]] = []  # (第幾格, 時間戳 ms, 什麼時候)

    cv2 = types.SimpleNamespace(
        CAP_DSHOW=700, CAP_ANY=0, CAP_PROP_FRAME_WIDTH=3, CAP_PROP_FRAME_HEIGHT=4, CAP_PROP_FPS=5,
        CAP_PROP_BUFFERSIZE=38, COLOR_BGR2RGB=4, VideoCapture=_FakeCap,
        cvtColor=lambda src, code, dst=None: src.copy() if dst is None else _into(dst, src),
        flip=lambda src, code, dst=None: src.copy() if dst is None else _into(dst, src),
        INTER_AREA=3, resize=lambda src, size, interpolation=None, dst=None: src.copy() if dst is None else _into(dst, src),
    )

    @dataclass
    class BaseOptions:
        model_asset_path: str | None = None
        model_asset_buffer: bytes | None = None
        cpu_num_threads: int | None = None

    class Landmarker:
        def detect_for_video(self, image, ts):
            frame = image.data
            calls.append((frame.i, ts, time.monotonic()))
            if fail_after is not None and len(calls) > fail_after:
                raise RuntimeError("推論壞掉了（測試）")
            time.sleep(detect_ms / 1000)
            pt = [types.SimpleNamespace(x=0.5, y=0.5, z=0.0)] * 21
            cat = [types.SimpleNamespace(category_name="Right", score=0.9)]
            return types.SimpleNamespace(hand_landmarks=[pt] if frame.hand else [], handedness=[cat] if frame.hand else [])

        def close(self):
            calls.append((-1, -1, time.monotonic()))

    created: dict = {"n": 0}

    def create(options):
        created["options"] = options
        created["n"] += 1
        return Landmarker()

    vision = types.SimpleNamespace(
        HandLandmarkerOptions=lambda **kw: kw, RunningMode={"VIDEO": "VIDEO"},
        HandLandmarker=types.SimpleNamespace(create_from_options=create))
    mp = types.ModuleType("mediapipe")
    mp.Image = lambda image_format, data: types.SimpleNamespace(data=data)
    mp.ImageFormat = types.SimpleNamespace(SRGB=1)
    tasks = types.ModuleType("mediapipe.tasks")
    tpy = types.ModuleType("mediapipe.tasks.python")
    tpy.BaseOptions = BaseOptions
    tpy.vision = vision
    mods = {"cv2": cv2, "mediapipe": mp, "mediapipe.tasks": tasks, "mediapipe.tasks.python": tpy}
    return mods, calls, created


def _into(dst: FakeFrame, src: FakeFrame) -> FakeFrame:
    dst.i, dst.t, dst.hand, dst.shape = src.i, src.t, src.hand, src.shape
    return dst


class _Sink:
    def __init__(self):
        self.frames: list[tuple[float, int]] = []
        self.status: list[tuple[str, str]] = []

    def on_frame(self, t, hands):
        self.frames.append((t, len(hands)))

    def on_status(self, state, message=""):
        self.status.append((state, message))


@pytest.fixture
def fake_camera(monkeypatch, tmp_path):
    _FakeCap.instances.clear()
    model = tmp_path / "測試 使用者" / "hand_landmarker.task"  # 台灣常見的中文使用者名稱＋空格（v0.3.0 的 CI 撞到的）
    model.parent.mkdir()
    model.write_bytes(b"fake")

    def start(settings: dict | None = None, worker: dict | None = None, **kw):
        mods, calls, created = _fake_camera_modules(**kw)
        for name, mod in mods.items():
            monkeypatch.setitem(sys.modules, name, mod)
        from gesture_toy.gestures import camera

        cam = replace(configmod.CameraSettings(), model_path=str(model), **(settings or {}))
        sink = _Sink()
        perf = PerfMonitor()
        w = camera.CameraWorker(cam, tmp_path, sink, perf=perf, **(worker or {}))
        w.start()
        return w, sink, perf, calls, created

    return start


def s_cam(perf: PerfMonitor) -> dict:
    return perf.snapshot()["camera"]


def test_camera_worker_reads_and_infers_on_separate_threads(fake_camera):
    w, sink, perf, calls, created = fake_camera(detect_ms=25.0)
    try:
        assert wait_for(lambda: len(sink.frames) >= 15, 5.0)
    finally:
        w.stop()
        w.join(3)
    cap = _FakeCap.instances[-1]
    assert not w.is_alive()
    assert cap.props.get(38) == 1                                     # 緩衝只要一格
    assert created["options"]["base_options"].cpu_num_threads in (1, 2)  # MediaPipe 的執行緒數
    # 模型讀成 bytes 給 MediaPipe、不給路徑：原生程式在 Windows 上開不了有中文的路徑（camera.base_options）
    assert created["options"]["base_options"].model_asset_buffer == b"fake"
    assert created["options"]["base_options"].model_asset_path is None
    assert created["options"]["num_hands"] == 2                       # 預設兩隻手（[camera] num_hands）
    assert s_cam(perf)["hands"] == 2
    frames = []
    for c in calls:  # 一格可能用兩個模型（只追一隻手的＋找第二隻手的，camera.HandSearch）：每一格只算第一次
        if c[0] >= 0 and (not frames or frames[-1][0] != c[0]):
            frames.append(c)
    stamps = [ts for _, ts, _ in frames]
    assert stamps == sorted(set(stamps))                              # VIDEO 模式的時間戳嚴格遞增
    # 讀得比推論快：中間的格子丟掉了，處理到的是最新的那一格（年紀 < 兩格的間隔）
    assert cap.n > len(frames) * 1.5
    s = perf.snapshot()
    assert s["frames"]["dropped"] > 0 and s["ms"]["age"]["p50"] < 20
    assert s["fps"]["captured"] > s["fps"]["processed"] > 0
    assert s["camera"]["backend"] == "FAKE" and s["camera"]["size"] == (640, 480)
    # 時間戳＝拍到（讀到）的時間（鏡頭執行緒記的），不是開始推論的時間：VIDEO 模式的時間戳也從它算
    captured = dict(cap.log)
    t_sink = [t for t, _ in sink.frames]
    for (i, ts, at), t in zip(frames, t_sink):
        assert captured[i] <= t <= captured[i] + 0.005 and t <= at
        assert ts == pytest.approx(round((t - t_sink[0]) * 1000), abs=1)
    # 關鏡頭：推論執行緒先停（最後一次推論在 release 之前），再放掉鏡頭、關掉 MediaPipe
    closed = [at for i, _, at in calls if i == -1]
    assert closed and cap.released_at is not None
    assert max(at for _, _, at in frames) <= cap.released_at <= closed[0]
    assert ("off", "") in sink.status


def test_inference_errors_reach_the_ui_in_plain_words(fake_camera, caplog):
    """推論（MediaPipe）丟例外：畫面上是一句人話（例外本身只進 log）。``retry = false``：停下來（0.3.0 的樣子）。"""
    with caplog.at_level("WARNING", logger="gesture_toy.gestures.camera"):
        w, sink, perf, calls, created = fake_camera(detect_ms=1.0, fail_after=3, settings={"retry": False},
                                                    worker={"retry_delays": ()})
        assert wait_for(lambda: any(s == "error" for s, _ in sink.status), 5.0)
        w.join(3)
    assert not w.is_alive()
    msg = [m for s, m in sink.status if s == "error"][-1]
    assert "手部偵測出了意料之外的錯" in msg and "推論壞掉了" not in msg
    assert "推論壞掉了" in caplog.text
    assert _FakeCap.instances[-1].released_at is not None


def test_inference_errors_with_retry_turn_off_and_rebuild_mediapipe(fake_camera):
    """``retry = true``（預設）：關＋原因、之後安靜地再試；壞過的 MediaPipe 不再用，下一次重新建一個。"""
    w, sink, perf, calls, created = fake_camera(detect_ms=1.0, fail_after=3, worker={"retry_delays": (0.01,),
                                                                                       "quiet_retry": 0.05})
    try:
        assert wait_for(lambda: sink.status and sink.status[-1][0] == "off" and sink.status[-1][1], 5.0)
        assert "手部偵測出了意料之外的錯" in sink.status[-1][1]
        assert wait_for(lambda: created["n"] >= 3, 5.0)  # 一開始一個、很快重試一個、安靜重試又一個
        assert w.is_alive()
    finally:
        w.stop()
        w.join(3)
    assert not w.is_alive() and sink.status[-1] == ("off", "")


def test_num_hands_one_goes_to_mediapipe(fake_camera):
    """``[camera] num_hands = 1``：MediaPipe 只找一隻手（比較省），報告看得到。"""
    w, sink, perf, calls, created = fake_camera(detect_ms=1.0, settings={"num_hands": 1})
    try:
        assert wait_for(lambda: len(sink.frames) >= 3, 5.0)
    finally:
        w.stop()
        w.join(3)
    assert created["options"]["num_hands"] == 1 and s_cam(perf)["hands"] == 1
    assert "最多 1 隻手" in perfmod.report_text(perf.snapshot())


# ---------------------------------------------------------------- 報告、端點、--perf

def test_report_counts_the_arming_funnel_and_fires(tmp_path, platform):
    """「要試好幾次」：報告看得到武裝開始幾次、武裝好幾次、滑成幾次；最近的觸發有拍到→判完→動作做完的時間。"""
    rt = make_rt(tmp_path, platform)
    try:
        for t, hands in itertools.islice(demo_loop(30.0), 30 * 10):
            rt._on_frame(t, hands)
        assert wait_for(lambda: any(r["act_ms"] is not None for r in rt.perf.snapshot()["fires"]))
        s = rt.perf.snapshot()
        f = s["funnel"]
        assert f["arming"] >= f["armed"] >= 3 and f["swiped"] >= 2
        assert s["arm_s"]["p50"] == pytest.approx(0.5, abs=0.07)
        fire = next(r for r in s["fires"] if r["gesture"] == "motion.swipe_up")
        assert fire["action"] == "ui.show" and fire["hand"] == "right" and fire["rule"]
        text = rt.perf.text(s)
        assert "武裝：開始" in text and "motion.swipe_up 右手 → ui.show" in text
    finally:
        rt.shutdown()


def test_report_has_no_personal_data(tmp_path, platform, monkeypatch):
    rt = make_rt(tmp_path, platform)
    try:
        for t, hands in itertools.islice(demo_loop(30.0), 200):
            rt._on_frame(t, hands)
        text = rt.perf.text()
    finally:
        rt.shutdown()
    for secret in {getpass.getuser(), pyplatform.node(), str(Path.home()), str(tmp_path)} - {""}:
        assert secret not in text
    assert "\\" not in text and "/home" not in text and "Users" not in text


def test_perf_endpoint_needs_the_token(client):
    assert client.get("/api/perf").status_code == 403
    r = client.get("/api/perf", headers=auth())
    assert r.status_code == 200 and "text" in r.json() and r.json()["perf"]["frames"]["processed"] == 0
    assert client.post("/api/perf/reset", headers=auth(), json={}).status_code == 200


def test_perf_command_with_the_fake_camera(capsys):
    from gesture_toy.__main__ import main

    assert main(["--perf", "1", "--fake-camera"]) == 0
    out = capsys.readouterr().out
    assert "效能報告" in out and "處理" in out and "dry-run" in out


def test_perf_command_says_why_the_camera_did_not_open(tmp_path, platform, monkeypatch):
    rt = make_rt(tmp_path, platform)
    said: list[str] = []
    monkeypatch.setattr("gesture_toy.runtime.camera_support", lambda: (False, "還沒安裝鏡頭套件（測試）"))
    try:
        assert perfmod.measure(rt, 1.0, said.append) == 2
    finally:
        rt.shutdown()
    assert any("還沒安裝鏡頭套件" in s for s in said)


# ---------------------------------------------------------------- 叫出來：先擺視窗、網頁馬上播，最後才搶焦點

def test_show_places_the_window_then_tells_the_page_then_takes_focus(tmp_path, platform):
    from gesture_toy.shell import webview

    rt = make_rt(tmp_path, platform)
    order: list[str] = []
    real_place, real_focus = platform.place_window, platform.focus_window
    platform.place_window = lambda title, rect: (order.append("place"), real_place(title, rect))[1]
    platform.focus_window = lambda title: (order.append("focus"), real_focus(title))[1]
    rt.hub.publish = lambda ev: order.append("page:" + ev.get("op", "")) if ev.get("type") == "ui" else None
    rt.shell = webview.WebviewShell(rt, rt.url)
    try:
        rt.ui_show(source="hotkey")  # 要鍵盤的叫法才搶焦點（v0.4.0 P3：手勢叫出不搶，test_shell.py）
        assert order == ["place", "page:show", "focus"]
        order.clear()
        rt.shell.mode = "strip"
        rt.ui_show(source="edge")  # 滑鼠碰邊叫出來的：不搶焦點
        assert order == ["place", "page:show"]
    finally:
        rt.shutdown()


def test_report_explains_a_dim_room_and_a_busy_cpu():
    """鏡頭在暗的地方掉到一半 fps、推論跟不上：報告最後直接說是什麼、怎麼辦。"""
    s = {"fps": {"requested": 30, "captured": 14.8, "processed": 9.0}, "frames": {"captured": 300}, "mode": "active",
         "reasons": {"miss:too_slow": 2}}
    text = perfmod.report_text(s)
    assert "只送來 15 fps（要 30）" in text and "光線暗" in text
    assert "推論跟不上鏡頭" in text and "num_hands = 1" in text  # 比較慢的電腦：只找一隻手
    assert "滑太慢（miss:too_slow）×2" in text
    ok = perfmod.report_text({"fps": {"requested": 30, "captured": 29.9, "processed": 29.5}, "frames": {"captured": 300},
                              "mode": "active"})
    assert "提示" not in ok
    one = perfmod.report_text({**s, "camera": {"hands": 1}})
    assert "推論跟不上鏡頭" in one and "num_hands = 1" not in one  # 已經只找一隻手了：不再建議


def test_mediapipe_threads_and_older_mediapipe_without_the_option(tmp_path):
    from gesture_toy.gestures import camera

    assert camera.inference_threads(2) == 1 and camera.inference_threads(4) == 2 and camera.inference_threads(16) == 2

    @dataclass
    class OldBaseOptions:  # mediapipe 0.10：沒有 cpu_num_threads
        model_asset_path: str | None = None
        model_asset_buffer: bytes | None = None

    @dataclass
    class NewBaseOptions:
        model_asset_path: str | None = None
        model_asset_buffer: bytes | None = None
        cpu_num_threads: int | None = None

    model = tmp_path / "m.task"
    model.write_bytes(b"model")
    assert camera.base_options(model, OldBaseOptions) == OldBaseOptions(model_asset_buffer=b"model")
    assert camera.base_options(model, NewBaseOptions).cpu_num_threads == camera.inference_threads()


def test_the_real_mediapipe_gets_the_model_as_bytes_not_a_chinese_path(tmp_path):
    """裝好的 exe 在「測試 使用者\\GestureToy 程式」裡開不了模型（v0.3.0 的 CI：MediaPipe 的原生程式在 Windows 上用 ANSI 開檔）。
    用**這台機器上真的 mediapipe** 的 ``BaseOptions`` 確認：給的是 bytes、沒有路徑，原生程式拿到的也一樣（1.x 的 ``to_ctypes``、
    0.10 的 ``to_pb2``）。Linux 開得了 UTF-8 的路徑，所以看給了什麼，不等它壞。"""
    tasks = pytest.importorskip("mediapipe.tasks.python")
    from gesture_toy.gestures import camera

    folder = tmp_path / "測試 使用者" / "GestureToy 程式"
    folder.mkdir(parents=True)
    model = folder / "hand_landmarker.task"
    data = b"\x00not a real model\xff" * 3
    model.write_bytes(data)
    opts = camera.base_options(model, tasks.BaseOptions)
    assert opts.model_asset_path is None and opts.model_asset_buffer == data
    if hasattr(opts, "to_ctypes"):  # mediapipe 1.x：交給原生程式的 C 結構
        c = opts.to_ctypes()
        assert c.model_asset_path is None and c.model_asset_buffer_count == len(data)
    else:  # mediapipe 0.10：protobuf
        pb = opts.to_pb2()
        assert not pb.model_asset.file_name and pb.model_asset.file_content == data
