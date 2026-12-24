"""鏡頭的生命週期：一次只有一個人拿著鏡頭、OpenCV 丟例外也撐得住、暫時性的失敗自動重試。

擁有者在 Windows（DirectShow）上撞到的（2026-12）：設定檔重新載入 → 鏡頭重開 →
``cap.set(CAP_PROP_FRAME_HEIGHT)`` 丟「Unknown C++ exception from OpenCV code」，接著 ``cap.release()`` 也丟、把原本的錯蓋掉。
原因：舊的鏡頭執行緒只被叫停、沒人等它放開，新的執行緒就打開同一支鏡頭來改解析度。

這裡沒有真的鏡頭：``FakeCV2`` 是假的 OpenCV，``Bench`` 記下每一次打開與放開，而且**跟真的 DirectShow 一樣**——
同一支鏡頭還有人開著時再開，打得開，但一改解析度就丟那個例外、放開時也丟。所以「從頭到尾最多一個打開的鏡頭」
（``bench.max_open == 1``、``bench.violations == []``）就是擁有者那個錯不會再發生的證明。

擁有者後來也說「偵測的範圍變小很多」：16:9 的鏡頭被要 640×480（4:3）時，常常從感光元件中間切一塊，左右少四分之一。
假鏡頭照這樣做（``Bench.modes``、``FakeCap.fov``），證明自動模式挑的是完整視野的 16:9，而且夠快。

2026-12-23 擁有者：「整個畫面現在只有八 FPS」（0.2.0 的 640×480 是 30 fps）。兩個原因，假鏡頭都照真的做：
- **DirectShow 的 MJPG 會被蓋掉**（OpenCV 的 cap_dshow.cpp）：設了高、或改了 fps，它用預設的格式清單重接一次鏡頭，
  沒壓縮的 YUY2 排在 MJPG 前面。所以 MJPG 要最後設（``FakeCap._renegotiate``）；以前先設，720p 一直是沒壓縮的 8 fps。
- 自動挑大小以前是「寬的優先」：8 fps 的 720p 贏過 30 fps 的 640×480。現在夠快的優先、小的 16:9 先試（MediaPipe 只吃 640 寬）。

v0.4.0（P13，計畫 4.5、4.10、驗收 A11）：**鏡頭執行緒丟任何例外**（打開、設定解析度、讀取、釋放、推論）——app 不掛、
狀態是「關」＋一句人話的原因、之後安靜地重試（``[camera] retry``）；視訊會議佔著鏡頭時說「被別的程式用著」，
放掉之後自己接上；按鏡頭開關＝現在就試。``[camera] num_hands = 1`` 只找一隻手。
"""

from __future__ import annotations

import re
import sys
import threading
import time
from dataclasses import fields
from pathlib import Path
from types import SimpleNamespace

import pytest

from gesture_toy import config as configmod
from gesture_toy.gestures import camera as cameramod
from gesture_toy.runtime import Runtime

from conftest import PORT, TOKEN, wait_for, write_config


CONTENDED = "Unknown C++ exception from OpenCV code"


class FakeCV2Error(Exception):
    pass


class Frame:
    """一格畫面：只有 shape（測試不需要像素）。"""

    def __init__(self, h: int, w: int) -> None:
        self.shape = (h, w, 3)

    def copy(self) -> "Frame":  # 推論執行緒拿它配重複使用的緩衝區（numpy 的 ndarray.copy）
        return Frame(self.shape[0], self.shape[1])


class Bench:
    """假的鏡頭裝置：記下打開、放開的順序與同時開著幾個，照設定故障。"""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.open_caps: list[FakeCap] = []
        self.max_open = 0
        self.opens = 0
        self.attempts = 0  # 叫了幾次 VideoCapture(...)（打不開的也算）
        self.events: list[tuple[str, int, str]] = []  # (open|release, 後端, 執行緒的 id)
        self.violations: list[str] = []
        self.closed_backends: set[int] = set()  # 這些後端打不開
        self.no_frames: set[int] = set()        # 這些後端打得開、讀不到
        self.set_raises: set[int] = set()       # 這些屬性一 set 就丟例外（有些驅動就是這樣）
        self.release_raises = False
        self.sets: list[tuple[int, float]] = []  # 每一次 set（屬性、值）
        self.read_hook = None                   # (cap, 第幾次 read) -> (ok, frame)；可以丟例外
        self.open_raises: BaseException | None = None  # 設了就在 VideoCapture(...) 丟這個（驅動在打開時就炸了）
        self.set_hook = None                    # (cap, 屬性, 值) -> None；可以丟例外（不是 cv2.error 的那種）
        self.pixels = None                      # 設了就讀到真的像素（numpy 陣列；亮度的提示用）
        self.read_gate: threading.Event | None = None  # 設了就卡在 read 裡（驅動卡住）
        # 鏡頭的模式（16:9 的感光元件）：打開時是 640×480（很多鏡頭的預設），4:3 的模式是從中間切的
        self.default_mode = (640, 480)
        self.modes = [(640, 480), (1280, 720), (960, 540), (848, 480), (640, 360)]
        self.modes_by_api: dict[int, list] = {}      # 某個後端只給得出某些模式
        self.fps: dict[tuple[int, int], tuple[float, float]] = {}  # 模式 → (沒壓縮的 fps, MJPG 的 fps)；沒寫＝很快
        self.mjpg_ok = True
        self.dim_fps: float | None = None  # 房間暗：自動曝光時最多這麼快（手動的快快門就不受限）

    def cv2(self) -> SimpleNamespace:
        bench = self
        return SimpleNamespace(
            error=FakeCV2Error, CAP_ANY=0, CAP_DSHOW=700, CAP_MSMF=1400,
            CAP_PROP_FRAME_WIDTH=3, CAP_PROP_FRAME_HEIGHT=4, CAP_PROP_FPS=5, CAP_PROP_FOURCC=6, COLOR_BGR2RGB=4,
            VideoCapture=lambda device, api=0: FakeCap(bench, device, api),
            flip=lambda frame, code, dst=None: frame, cvtColor=lambda frame, code, dst=None: frame,
            CAP_PROP_AUTO_EXPOSURE=21, CAP_PROP_EXPOSURE=15,
            INTER_AREA=3, resize=lambda frame, size, interpolation=None, dst=None: frame,
        )


class FakeCap:
    def __init__(self, bench: Bench, device: int, api: int) -> None:
        bench.attempts += 1
        if bench.open_raises is not None:
            raise bench.open_raises
        self.bench, self.device, self.api = bench, device, api
        self.opened = api not in bench.closed_backends
        self.released = False
        self.contended = False
        self.n = 0
        self.mode = bench.default_mode
        self.pending_w: int | None = None
        self.fourcc = 0
        self.manual_exposure = False
        self.exposure: float | None = None
        me = str(threading.get_ident())
        with bench.lock:
            if self.opened:
                if bench.open_caps:  # 真的 DirectShow：打得開，但一改設定就丟例外
                    self.contended = True
                    bench.violations.append(f"第二個打開：{api}（已經開著 {len(bench.open_caps)} 個）")
                bench.open_caps.append(self)
                bench.max_open = max(bench.max_open, len(bench.open_caps))
                bench.opens += 1
                bench.events.append(("open", api, me))

    def isOpened(self) -> bool:  # noqa: N802 — OpenCV 的名字
        return self.opened and not self.released

    def set(self, prop: int, value) -> bool:
        self.bench.sets.append((prop, float(value)))
        if self.bench.set_hook is not None:
            self.bench.set_hook(self, prop, value)
        if self.contended or prop in self.bench.set_raises:
            raise FakeCV2Error(CONTENDED)
        if prop == 3:  # 跟 DirectShow 一樣：寬先記著，設了高才真的換
            self.pending_w = int(value)
            return True
        if prop == 4:
            want = (self.pending_w or self.mode[0], int(value))
            modes = self.bench.modes_by_api.get(self.api, self.bench.modes)
            # 不支援的大小：跟 OpenCV 一樣接到最接近的那一個（寬度最近、再來高度；cap_dshow.cpp 的 findClosestSizeAndSubtype）
            self.mode = want if want in modes else min(modes, key=lambda m: (abs(m[0] - want[0]), abs(m[1] - want[1])))
            self._renegotiate()
            return True
        if prop == 5:
            if int(round(float(value))) != int(round(self.rate())):
                self._renegotiate()
            return True
        if prop == 21:
            self.manual_exposure = float(value) < 0.5
            return True
        if prop == 15:
            self.exposure = float(value)
            return True
        if prop == 6:
            if self.api == 1400:  # Media Foundation 不管 FOURCC（它自己挑格式，_renegotiate）
                return False
            if self.bench.mjpg_ok:
                self.fourcc = int(value)
            return self.bench.mjpg_ok
        return True

    def _renegotiate(self) -> None:
        """換了大小或 fps：鏡頭重接一次。DirectShow 用預設的格式清單（沒壓縮的 YUY2 在 MJPG 前面）——先前要的 MJPG 不見了；
        Media Foundation 挑 fps 最接近 30 的（有 MJPG 就是它）。"""
        raw, mjpg = self.bench.fps.get(self.mode, (250.0, 250.0))
        self.fourcc = cameramod.MJPG if self.api == 1400 and self.bench.mjpg_ok and mjpg > raw else 0

    def get(self, prop: int) -> float:
        return {3: float(self.mode[0]), 4: float(self.mode[1]), 5: self.rate(), 6: float(self.fourcc)}.get(prop, 0.0)

    def frame(self) -> Frame:
        return Frame(self.mode[1], self.mode[0])

    def rate(self) -> float:
        raw, mjpg = self.bench.fps.get(self.mode, (250.0, 250.0))
        rate = mjpg if self.fourcc == cameramod.MJPG else raw
        if self.bench.dim_fps is not None and not self.manual_exposure:
            rate = min(rate, self.bench.dim_fps)
        return rate

    @property
    def fov(self) -> float:
        """看得到感光元件寬度的幾成：16:9 的模式是全部，4:3 的是從中間切的 3/4。"""
        w, h = self.mode
        return 1.0 if w / h > 1.6 else 0.75

    def read(self):
        if self.bench.read_gate is not None:
            self.bench.read_gate.wait()
        time.sleep(1.0 / self.rate())
        self.n += 1
        if self.api in self.bench.no_frames:
            return False, None
        if self.bench.read_hook is not None:
            return self.bench.read_hook(self, self.n)
        if self.bench.pixels is not None:
            return True, self.bench.pixels
        return True, Frame(self.mode[1], self.mode[0])

    def release(self) -> None:
        with self.bench.lock:
            if self in self.bench.open_caps:
                self.bench.open_caps.remove(self)
                self.bench.events.append(("release", self.api, str(threading.get_ident())))
            self.released = True
        if self.contended or self.bench.release_raises:
            raise FakeCV2Error(CONTENDED)


class FakeHands:
    """假的 MediaPipe：看不到手，但記下時間戳（VIDEO 模式要嚴格遞增）。``FakeHands.fail``＝推論丟這個例外。"""

    fail: BaseException | None = None
    made: list["FakeHands"] = []

    def __init__(self, model=None, settings=None) -> None:
        self.ts: list[int] = []
        self.closed = False
        self.settings = settings
        FakeHands.made.append(self)

    def detect(self, rgb, ts: int):
        if FakeHands.fail is not None:
            raise FakeHands.fail
        self.ts.append(ts)
        return SimpleNamespace(hand_landmarks=[], handedness=[])

    def close(self) -> None:
        self.closed = True


class Sink:
    def __init__(self) -> None:
        self.states: list[tuple[str, str]] = []
        self.frames = 0

    def on_frame(self, t, hands) -> None:
        self.frames += 1

    def on_status(self, state: str, message: str = "") -> None:
        self.states.append((state, message))

    @property
    def last(self) -> tuple[str, str]:
        return self.states[-1] if self.states else ("", "")


@pytest.fixture
def bench(monkeypatch):
    """假的 OpenCV＋MediaPipe、自己的一道門、短的等待時間。runtime 開的鏡頭也走這一份（``import cv2`` 拿到假的）。"""
    b = Bench()
    FakeHands.fail = None
    FakeHands.made = []
    monkeypatch.setitem(sys.modules, "cv2", b.cv2())
    monkeypatch.setattr(cameramod, "_MediaPipeHands", FakeHands)
    monkeypatch.setattr(cameramod, "ensure_model", lambda d, p="": Path("hand_landmarker.task"))
    monkeypatch.setattr(cameramod, "DEVICE_GATE", cameramod.DeviceGate(cooldown=0.02))
    monkeypatch.setattr(cameramod, "RETRY_DELAYS", (0.02, 0.02))
    monkeypatch.setattr(cameramod, "QUIET_RETRY", 0.3)
    monkeypatch.setattr(cameramod, "RELEASE_COOLDOWN", 0.01)
    monkeypatch.setattr(cameramod, "PROBE_SECONDS", 0.2)
    monkeypatch.setattr(cameramod, "SAMPLE_SECONDS", 0.15)
    monkeypatch.setattr(cameramod, "SAMPLE_WARMUP", 0.05)
    monkeypatch.setattr("gesture_toy.runtime.camera_support", lambda: (True, ""))
    yield b
    assert not [t for t in threading.enumerate() if isinstance(t, cameramod.CameraWorker) and t.is_alive()], \
        "測完還有鏡頭執行緒活著"


def worker(bench: Bench, sink: Sink, os_name: str = "posix", quiet_retry: float = 0.3, **settings) -> cameramod.CameraWorker:
    s = configmod.CameraSettings(**settings)
    return cameramod.CameraWorker(s, Path("models"), sink, cv2=bench.cv2(), hands=FakeHands, os_name=os_name,
                                  gate=cameramod.DeviceGate(cooldown=0.01), retry_delays=(0.02, 0.02),
                                  quiet_retry=quiet_retry)


def stop(w: cameramod.CameraWorker) -> None:
    w.stop()
    w.join(3)
    assert not w.is_alive()


def camera_threads() -> list[threading.Thread]:
    return [t for t in threading.enumerate() if isinstance(t, cameramod.CameraWorker) and t.is_alive()]


# ---------------------------------------------------------------- 假的 OpenCV 真的長得像擁有者撞到的

def test_the_fake_reproduces_the_directshow_crash_when_two_open_the_same_camera():
    b = Bench()
    cv2 = b.cv2()
    first, second = cv2.VideoCapture(0, cv2.CAP_DSHOW), cv2.VideoCapture(0, cv2.CAP_DSHOW)
    assert second.isOpened()  # 打得開……
    with pytest.raises(FakeCV2Error, match="Unknown C\\+\\+ exception"):
        second.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)  # ……一改解析度就丟（擁有者的 camera.py:144）
    with pytest.raises(FakeCV2Error):
        second.release()  # 放開也丟（camera.py:175，把原本的錯蓋掉）
    first.release()
    assert b.max_open == 2 and b.violations


# ---------------------------------------------------------------- OpenCV 丟例外也撐得住

def test_a_set_that_raises_is_best_effort_and_the_note_names_the_resolution(bench, caplog):
    bench.set_raises = {4}  # 這支鏡頭不接受改高度（擁有者那一行）
    sink = Sink()
    w = worker(bench, sink, width=1280, height=720)
    with caplog.at_level("WARNING", logger="gesture_toy.gestures.camera"):
        w.start()
        try:
            assert wait_for(lambda: sink.frames > 5)
            state, msg = sink.last
            assert state == "watching"
            assert msg.startswith("整個畫面 640×480（4:3）")  # 鏡頭真的給的大小一定在最前面（小地圖用 /(\d+×\d+)/ 抓第一個）
            assert "這支鏡頭不支援 1280×720，已改用它預設的解析度" in msg
        finally:
            stop(w)
    assert sink.last == ("off", "") and bench.open_caps == [] and bench.opens == 1
    assert caplog.text.count("不接受") == 1  # 記一行就好，不是每一格


def test_a_camera_that_already_gives_the_size_is_not_reconfigured(bench):
    """DirectShow 每改一次解析度都要重建一次（擁有者的例外就丟在這裡）：已經是要的大小就一個 set 都不送。"""
    for default, size in (((640, 360), {}), ((1280, 720), {"width": 1280, "height": 720})):  # 自動、指定
        bench.default_mode = default
        bench.sets.clear()
        sink = Sink()
        w = worker(bench, sink, **size)
        w.start()
        try:
            assert wait_for(lambda: sink.frames > 3)
        finally:
            stop(w)
        assert bench.sets == [], size

    bench.default_mode = (640, 480)
    bench.sets.clear()
    w = worker(bench, Sink(), width=1280, height=720)
    w.start()
    assert wait_for(lambda: len(bench.sets) >= 4)
    stop(w)
    # 寬高一起改（DirectShow 要兩個都設了才真的換）、要 30 fps，大畫面**最後**要 MJPG（先要會被重接蓋掉）
    assert bench.sets[:4] == [(3, 1280.0), (4, 720.0), (5, 30.0), (6, float(cameramod.MJPG))]


def test_a_release_that_raises_does_not_kill_the_thread_or_hide_the_reason(bench):
    bench.release_raises = True
    sink = Sink()
    w = worker(bench, sink)
    w.start()
    assert wait_for(lambda: sink.frames > 3)
    stop(w)
    assert sink.last == ("off", "")  # 正常停下來：release 丟的例外只記一行

    bench.closed_backends = {0}  # 打不開 → 重試用完；每次放開都丟例外，原因照樣是「被用著」
    sink = Sink()
    w = worker(bench, sink, retry=False)  # 0.3.0 的樣子：停下來說原因
    w.start()
    w.join(5)
    state, msg = sink.last
    assert state == "error"
    assert "被別的程式用著（可能是視訊會議），或剛剛還沒放開" in msg and "按鏡頭開關（或 C）重試" in msg
    assert CONTENDED not in msg

    sink = Sink()
    w = worker(bench, sink)  # 預設 retry = true：關＋原因，之後安靜地再試（執行緒還在）
    w.start()
    try:
        assert wait_for(lambda: sink.last[0] == "off")
        state, msg = sink.last
        assert "被別的程式用著（可能是視訊會議）" in msg and "每 0.3 秒也會自己再試一次" in msg
        assert CONTENDED not in msg and w.is_alive()
    finally:
        stop(w)


@pytest.mark.parametrize("trouble", ["open", "read", "raise"])
def test_directshow_trouble_falls_back_to_media_foundation(bench, trouble, caplog):
    cv2 = bench.cv2()
    if trouble == "open":
        bench.closed_backends = {cv2.CAP_DSHOW}
    elif trouble == "read":
        bench.no_frames = {cv2.CAP_DSHOW}
    else:
        def boom(cap, n):
            if cap.api == cv2.CAP_DSHOW:
                raise FakeCV2Error(CONTENDED)
            return True, cap.frame()
        bench.read_hook = boom
    sink = Sink()
    w = worker(bench, sink, os_name="nt")
    with caplog.at_level("INFO", logger="gesture_toy.gestures.camera"):
        w.start()
        try:
            assert wait_for(lambda: sink.frames > 3)
            assert w.backend == "Media Foundation"
            assert sink.last[0] == "watching"
        finally:
            stop(w)
    assert "改用 Media Foundation" in caplog.text
    assert bench.max_open == 1 and not bench.violations   # 先放開 DirectShow 才開 Media Foundation
    assert [e[:2] for e in bench.events if e[1] == cv2.CAP_DSHOW] in ([], [("open", 700), ("release", 700)])


def test_windows_tries_directshow_then_media_foundation_then_any():
    assert cameramod.backends("nt") == ("CAP_DSHOW", "CAP_MSMF", "CAP_ANY")
    assert cameramod.backends("posix") == ("CAP_ANY",)


# ---------------------------------------------------------------- 視野：自動用最寬的 16:9，不要被切成 4:3

def run_until_watching(bench: Bench, sink: Sink, **kw) -> tuple[cameramod.CameraWorker, FakeCap]:
    w = worker(bench, sink, **kw)
    w.start()
    assert wait_for(lambda: sink.last[0] == "watching" and "整個畫面" in sink.last[1])
    assert len(bench.open_caps) == 1
    return w, bench.open_caps[0]


@pytest.mark.parametrize("size", [{}, {"width": 0, "height": 0}, {"width": 640, "height": 480}])
def test_auto_uses_the_full_16_9_view_not_a_cropped_4_3(bench, size):
    """擁有者：「偵測的範圍變小很多」。鏡頭打開時是 640×480（從 16:9 中間切的），自動要換成完整的 16:9；
    設定檔裡寫著舊版預設的 640×480 也一樣當自動。"""
    sink = Sink()
    w, cap = run_until_watching(bench, sink, **size)
    try:
        assert cap.mode == (640, 360) and cap.fov == 1.0  # 最小的 16:9：完整視野，MediaPipe 本來就只吃 640 寬
        assert sink.last[1].startswith("整個畫面 640×360（16:9，寬視野）")
        assert "切" not in sink.last[1]  # 寬畫面：沒有警告
    finally:
        stop(w)


def test_720p_gets_mjpg_on_directshow_because_mjpg_is_asked_for_last(bench):
    """擁有者的「1280×720 · 8 fps」：鏡頭沒有小的 16:9，只剩 720p。沒壓縮的 720p 只有 8 fps（USB 2.0），MJPG 有 30 fps。
    DirectShow 一設高、改 fps 就重接成沒壓縮的：MJPG 要最後設才留得住（以前先設，一直是 8 fps）。"""
    bench.modes = [(640, 480), (1280, 720)]
    bench.fps = {(1280, 720): (8.0, 30.0)}
    cv2 = bench.cv2()
    sink = Sink()
    w, cap = run_until_watching(bench, sink, os_name="nt")
    try:
        assert cap.api == cv2.CAP_DSHOW and cap.mode == (1280, 720) and cap.fourcc == cameramod.MJPG
        assert cap.rate() == 30.0 and sink.last[1].startswith("整個畫面 1280×720（16:9，寬視野） · ")
        # 量到的 fps 跟著機器的計時走（Windows CI 量到 32）：只看夠快，不看剛好幾格
        assert int(re.search(r"· (\d+) fps", sink.last[1]).group(1)) >= cameramod.MIN_FPS, sink.last[1]
    finally:
        stop(w)


def test_a_fast_4_3_beats_an_8_fps_16_9(bench):
    """0.2.0 是 640×480、30 fps；0.3.0～0.4.0「寬的優先」，挑了 8 fps 的 720p——滑動、空中滑鼠都沒辦法用。
    16:9 都不夠快時，夠快的贏，狀態說為什麼。"""
    bench.modes = [(640, 480), (1280, 720)]
    bench.fps = {(1280, 720): (8.0, 8.0)}
    sink = Sink()
    w, cap = run_until_watching(bench, sink)
    try:
        assert cap.mode == (640, 480)
        msg = sink.last[1]
        assert msg.startswith("整個畫面 640×480（4:3）") and re.search(r"16:9 只有 \d+ fps，改用比較快的 640×480", msg), msg
    finally:
        stop(w)


def test_auto_prefers_the_small_16_9_even_when_the_camera_opens_at_720p(bench):
    """一打開就是 720p（沒壓縮、慢）：不用在 720p 上硬撐 MJPG，直接換成 640×360（一樣完整視野、不用解壓縮、不用縮小）。"""
    bench.default_mode = (1280, 720)
    bench.fps = {(1280, 720): (8.0, 30.0)}
    sink = Sink()
    w, cap = run_until_watching(bench, sink)
    try:
        assert cap.mode == (640, 360) and cap.fov == 1.0
    finally:
        stop(w)


def test_a_dim_room_gets_a_fast_shutter_instead_of_8_fps(bench):
    """2026-12-23 擁有者：「1280×720 · 8 fps」。每個大小都只有 8 fps（房間暗、自動曝光拉長快門）：改用固定快門。"""
    bench.dim_fps = 8.0
    sink = Sink()
    w, cap = run_until_watching(bench, sink)
    try:
        assert cap.manual_exposure and cap.exposure == cameramod.FAST_EXPOSURE
        assert "fps" in sink.last[1] and "只有" not in sink.last[1]
    finally:
        stop(w)


def test_a_fast_shutter_that_does_not_help_goes_back_to_auto(bench):
    bench.fps = {m: (8.0, 8.0) for m in bench.modes}  # 真的就是慢的鏡頭（跟亮度無關）
    sink = Sink()
    w, cap = run_until_watching(bench, sink)
    try:
        assert not cap.manual_exposure  # 沒幫助：還原成自動曝光
        assert "只有 8 fps" in sink.last[1]
    finally:
        stop(w)


def test_a_backend_that_only_gives_4_3_is_dropped_for_one_that_gives_16_9(bench):
    cv2 = bench.cv2()
    bench.modes_by_api = {cv2.CAP_DSHOW: [(640, 480)]}  # 這支鏡頭用 DirectShow 只給得出切過的 4:3
    sink = Sink()
    w, cap = run_until_watching(bench, sink, os_name="nt")
    try:
        assert cap.api == cv2.CAP_MSMF and cap.mode == (640, 360) and w.backend == "Media Foundation"
    finally:
        stop(w)
    assert [k for k, _, _ in bench.events] == ["open", "release", "open", "release"]  # 先放開 DirectShow 才開下一個
    assert bench.max_open == 1 and not bench.violations


def test_a_4_3_only_camera_goes_back_to_the_first_backend_and_says_why(bench):
    bench.modes = [(640, 480)]  # 老的 4:3 鏡頭：哪個後端都只有 4:3
    cv2 = bench.cv2()
    sink = Sink()
    w, cap = run_until_watching(bench, sink, os_name="nt")
    try:
        assert cap.api == cv2.CAP_DSHOW and cap.mode == (640, 480)  # 一樣好：用第一個（DirectShow）
        msg = sink.last[1]
        assert msg.startswith("整個畫面 640×480（4:3）") and "這支鏡頭沒有給 16:9" in msg
    finally:
        stop(w)
    assert [(k, a) for k, a, _ in bench.events][:3] == [("open", 700), ("release", 700), ("open", 1400)]
    assert bench.opens == 3 and bench.max_open == 1


def test_an_explicit_size_is_kept_and_a_4_3_one_is_flagged(bench):
    bench.modes.append((800, 600))
    sink = Sink()
    w, cap = run_until_watching(bench, sink, width=800, height=600)
    try:
        assert cap.mode == (800, 600)
        assert "800×600 是設定裡指定的：16:9 的鏡頭給 4:3 常常是從中間切的" in sink.last[1]
    finally:
        stop(w)
    sink = Sink()
    w, cap = run_until_watching(bench, sink, width=640, height=360)  # 小畫面、一樣完整視野
    try:
        assert cap.mode == (640, 360) and "切" not in sink.last[1]
    finally:
        stop(w)


def test_camera_size_in_the_config_zero_means_auto_and_both_must_be_given():
    base = '[[actions]]\nid = "a"\ntype = "url"\nlabel = "a"\nurl = "https://example.com/"\n'
    auto = configmod.parse(base).camera
    assert (auto.width, auto.height) == (0, 0) and cameramod.wanted_size(auto) is None
    assert cameramod.wanted_size(configmod.parse(base + "[camera]\nwidth = 640\nheight = 480\n").camera) is None
    assert cameramod.wanted_size(configmod.parse(base + "[camera]\nwidth = 1280\nheight = 720\n").camera) == (1280, 720)
    with pytest.raises(configmod.ConfigError, match="width 和 height 要一起寫"):
        configmod.parse(base + "[camera]\nwidth = 1280\n")
    with pytest.raises(configmod.ConfigError, match="0＝自動"):
        configmod.parse(base + "[camera]\nwidth = 100\nheight = 100\n")


def test_the_status_line_starts_with_the_size_and_names_the_ratio():
    assert cameramod.status_text(1280, 720, 30.4) == "整個畫面 1280×720（16:9，寬視野） · 30 fps"
    assert cameramod.status_text(640, 480).startswith("整個畫面 640×480（4:3）")
    assert cameramod.Shot(640, 480, 30).rank() > cameramod.Shot(1280, 720, 10).rank()  # 夠快的優先（8～10 fps 滑不成）
    assert cameramod.Shot(960, 540, 30).rank() > cameramod.Shot(640, 480, 30).rank()   # 都夠快：寬的優先
    assert cameramod.Shot(640, 360, 30).rank() > cameramod.Shot(1280, 720, 30).rank()  # 都夠快又寬：小的（MediaPipe 只吃 640 寬）
    assert cameramod.Shot(640, 360, 30).good and not cameramod.Shot(1280, 720, 10).good
    assert cameramod.AUTO_MODES[0] == (640, 360)


def test_intermittent_read_failures_keep_watching_without_reopening(bench):
    def flaky(cap, n):
        if n % 5 == 0:
            raise FakeCV2Error("讀不到這一格")
        if n % 3 == 0:
            return False, None
        return True, cap.frame()
    bench.read_hook = flaky
    sink = Sink()
    w = worker(bench, sink)
    hands = []
    w._make_hands = lambda m, s: hands.append(FakeHands()) or hands[-1]
    w.start()
    try:
        assert wait_for(lambda: sink.frames > 20)
        assert bench.opens == 1 and sink.last[0] == "watching"
    finally:
        stop(w)
    ts = hands[0].ts
    assert ts == sorted(set(ts)) and hands[0].closed  # 時間戳嚴格遞增；模型關掉了


def test_lost_frames_reopen_retry_with_a_message_then_stop_with_a_hint(bench, monkeypatch):
    monkeypatch.setattr(cameramod, "READ_FAILURES_MAX", 5)
    bench.read_hook = lambda cap, n: (True, cap.frame()) if n <= 3 else (False, None)  # 每次重開都只撐 3 格
    sink = Sink()
    w = worker(bench, sink, retry=False)
    w.start()
    w.join(5)
    assert not w.is_alive()
    retries = [m for s, m in sink.states if s == "starting" and "自動重試" in m]
    assert len(retries) == 2 and "（1/2）" in retries[0] and "（2/2）" in retries[1]
    assert "沒有畫面了" in retries[0] and "秒後自動重試" in retries[0]
    state, msg = sink.last
    assert state == "error" and "按鏡頭開關（或 C）重試" in msg
    assert bench.opens == 3 and bench.max_open == 1 and bench.open_caps == []  # 第一次＋重試兩次，每次都放開了


def test_stopping_during_the_retry_wait_ends_quietly(bench):
    bench.closed_backends = {0}
    sink = Sink()
    w = worker(bench, sink)
    w.retry_delays = (30.0,)
    w.start()
    assert wait_for(lambda: "自動重試" in sink.last[1])
    t = time.monotonic()
    stop(w)
    assert time.monotonic() - t < 1.0 and sink.last == ("off", "")


# ---------------------------------------------------------------- 一道門：一次只有一個拿著鏡頭

def test_the_device_gate_waits_for_release_plus_cooldown_and_can_be_cancelled():
    gate = cameramod.DeviceGate(cooldown=0.15)
    stop = threading.Event()
    assert gate.acquire(stop)
    got = []
    t = threading.Thread(target=lambda: got.append((gate.acquire(stop), time.monotonic())))
    t.start()
    time.sleep(0.1)
    assert not got and gate.busy()  # 還在等
    released = time.monotonic()
    gate.release()
    t.join(2)
    assert got[0][0] and got[0][1] - released >= 0.14  # 放開之後還要再等 cooldown
    gate.release()

    assert gate.acquire(stop)
    other = threading.Event()
    threading.Timer(0.05, other.set).start()
    assert gate.acquire(other) is False  # 被叫停：不拿
    assert gate.acquire(threading.Event(), timeout=0.1) is False  # 等太久：不拿
    gate.release()


# ---------------------------------------------------------------- runtime：重開、熱重載、切換

CONFIG = """
[[actions]]
id = "one"
type = "url"
label = "一"
url = "https://example.com/1"

[camera]
enabled = true
width = {width}
height = {height}
preview = {preview}
retry = {retry}

[gestures]
sensitivity = "{sensitivity}"
"""


def make_runtime(tmp_path, platform, **kw) -> tuple[Runtime, Path]:
    vals = {"width": 0, "height": 0, "preview": "true", "sensitivity": "easy", "retry": "true", **kw}
    path = write_config(tmp_path / "actions.toml", CONFIG.format(**vals))
    rt = Runtime(configmod.load(path), platform, token=TOKEN, port=PORT, home=tmp_path)
    return rt, path


def rewrite(path: Path, bump: float, **kw) -> None:
    """改設定檔（跟人用編輯器存檔一樣），mtime 往後推，熱重載才看得到。"""
    import os

    vals = {"width": 0, "height": 0, "preview": "true", "sensitivity": "easy", "retry": "true", **kw}
    path.write_text(CONFIG.format(**vals), encoding="utf-8")
    os.utime(path, (time.time() + bump, time.time() + bump))


def watching(rt: Runtime) -> bool:
    return rt.camera_state["state"] == "watching" and "整個畫面" in rt.camera_state["message"]


def test_a_reload_that_changes_the_camera_joins_the_old_thread_before_opening_again(bench, tmp_path, platform):
    rt, path = make_runtime(tmp_path, platform)
    try:
        rt.camera_on()
        assert wait_for(lambda: watching(rt))
        old = rt._camera
        rewrite(path, 5, width=960, height=540)
        assert rt.reload_if_changed() is True  # 擁有者 log 裡那一行「設定檔已重新載入」
        assert not old.is_alive()  # 回來的時候舊的已經結束（放開了）
        new = rt._camera
        assert new is not old and new.settings.width == 960
        assert wait_for(lambda: watching(rt) and "960×540" in rt.camera_state["message"])
        kinds = [k for k, _, _ in bench.events]
        assert kinds == ["open", "release", "open"]  # 先放開、才打開
        assert bench.max_open == 1 and bench.violations == []
        assert rt.camera_state["state"] != "error"
    finally:
        rt.shutdown()
    assert bench.open_caps == []  # 結束時放開了（鏡頭燈會熄）


@pytest.mark.parametrize("change", [{"preview": "false"}, {"sensitivity": "strict"}, {}])
def test_settings_that_do_not_touch_the_camera_do_not_restart_it(bench, tmp_path, platform, change):
    rt, path = make_runtime(tmp_path, platform)
    try:
        rt.camera_on()
        assert wait_for(lambda: watching(rt))
        cam, det = rt._camera, rt.detector
        rewrite(path, 5, **change)
        assert rt.reload_if_changed() is True
        assert rt._camera is cam and cam.is_alive() and bench.opens == 1
        if "sensitivity" in change:  # 偵測器的數字改了：換一個新的偵測器，鏡頭照樣開著
            assert rt.detector is not det and rt.detector.cfg.sensitivity == "strict"
        assert rt.camera_state["state"] == "watching"
    finally:
        rt.shutdown()


def test_saving_in_the_settings_screen_and_the_file_watcher_restart_the_camera_once(bench, tmp_path, platform):
    rt, path = make_runtime(tmp_path, platform)
    try:
        rt.camera_on()
        assert wait_for(lambda: watching(rt))
        rewrite(path, 5, width=960, height=540)
        new = configmod.load(path)
        threads = [threading.Thread(target=rt.settings_applied, args=(new,)),
                   threading.Thread(target=rt.reload_if_changed)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(5)
        assert wait_for(lambda: watching(rt))
        assert bench.opens == 2 and bench.max_open == 1 and not bench.violations  # 只重開一次
    finally:
        rt.shutdown()


def test_rapid_toggling_never_opens_two_cameras(bench, tmp_path, platform):
    rt, _ = make_runtime(tmp_path, platform)
    try:
        def flip(n):
            for i in range(n):
                (rt.camera_on if i % 2 == 0 else rt.camera_off)()
        threads = [threading.Thread(target=flip, args=(9,)) for _ in range(3)]  # 網頁、系統匣、快捷鍵一起按
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
        rt.camera_on()
        assert wait_for(lambda: watching(rt))
        assert len(camera_threads()) == 1
        rt.camera_off()
        assert camera_threads() == [] and bench.open_caps == [] and rt.camera_state["state"] == "off"
        rt.camera_on()
        rt.camera_off()
        rt.camera_on()
        assert wait_for(lambda: watching(rt))
        assert bench.max_open == 1 and bench.violations == []
    finally:
        rt.shutdown()
    assert bench.open_caps == []


def test_a_stuck_old_thread_still_blocks_the_new_open_until_it_lets_go(bench, tmp_path, platform, monkeypatch):
    monkeypatch.setattr("gesture_toy.runtime.CAMERA_JOIN_TIMEOUT", 0.1)
    rt, _ = make_runtime(tmp_path, platform)
    try:
        rt.camera_on()
        assert wait_for(lambda: watching(rt))
        bench.read_gate = threading.Event()  # 驅動卡在 read 裡
        time.sleep(0.05)
        old = rt._camera
        rt.camera_off()  # 等 0.1 秒等不到：照樣回來（網頁不會卡住）
        assert old.is_alive()
        rt.camera_on()
        assert wait_for(lambda: rt.camera_state["message"] == "等剛才的鏡頭放開…")
        assert bench.opens == 1  # 新的還沒碰鏡頭
        bench.read_gate.set()   # 舊的終於放開
        bench.read_gate = None
        assert wait_for(lambda: watching(rt))
        assert not old.is_alive() and bench.opens == 2 and bench.max_open == 1 and not bench.violations
    finally:
        if bench.read_gate is not None:
            bench.read_gate.set()
        rt.shutdown()


@pytest.mark.parametrize("os_name", ["nt", "posix"])
@pytest.mark.parametrize("retry", ["true", "false"])
def test_after_giving_up_the_camera_switch_retries(bench, tmp_path, platform, monkeypatch, os_name, retry):
    """runtime 開的鏡頭照**這台機器**的作業系統挑後端（``camera.backends``）。v0.3.0 在 Windows CI 上這一項一直失敗：
    只關了 CAP_ANY，Windows 先試的 DirectShow 照樣打得開，所以永遠等不到 error（不是太慢）。
    每個後端都關掉，兩種作業系統的順序都跑一次（在 Linux 上也走得到 Windows 那條路）。

    ``retry = true``（預設）：狀態是「關」＋原因、執行緒還在等下一次安靜的重試——按鏡頭開關＝**現在就試**，
    不用等 30 秒、也不開第二個（``CameraWorker.retry_now``）。``retry = false``：0.3.0 的 error，按下去開一個新的。"""
    monkeypatch.setattr(cameramod, "QUIET_RETRY", 30.0)  # 自己不會在測試裡重試：接上的一定是按的那一下
    real = cameramod.backends
    monkeypatch.setattr(cameramod, "backends", lambda _os=None: real(os_name))
    bench.closed_backends = {0, 700, 1400}  # CAP_ANY、CAP_DSHOW、CAP_MSMF：哪一個都打不開
    rt, _ = make_runtime(tmp_path, platform, retry=retry)
    try:
        rt.camera_on()
        if retry == "true":
            assert wait_for(lambda: rt.camera_state["state"] == "off" and rt.camera_state["message"])
            msg = rt.camera_state["message"]
            assert "被別的程式用著（可能是視訊會議）" in msg and "按鏡頭開關（或 C）馬上再試" in msg
            assert wait_for(lambda: rt._camera.resting)
            assert bench.open_caps == []  # 等的時候裝置是放開的：視訊會議用得到
        else:
            assert wait_for(lambda: rt.camera_state["state"] == "error")
            assert "按鏡頭開關（或 C）重試" in rt.camera_state["message"]
        first = rt._camera
        bench.closed_backends = set()  # 別的程式放掉鏡頭了
        t = time.monotonic()
        state = rt.camera_on()  # 網頁的鏡頭開關、C、系統匣：狀態是 off／error＝「關著」，按下去就是開
        if retry == "true":  # 同一個執行緒現在就試，沒有開第二個（回來的時候它可能已經打開了）
            assert state["state"] in ("starting", "watching") and rt._camera is first
        assert wait_for(lambda: watching(rt))
        assert time.monotonic() - t < 5.0
        assert len(camera_threads()) == 1 and bench.max_open == 1 and not bench.violations
    finally:
        rt.shutdown()
    assert camera_threads() == [] and bench.open_caps == []


# ---------------------------------------------------------------- A11：鏡頭執行緒丟任何例外 → 關＋人話＋重試

BOOM = "boom from the driver (0x80070005)"  # 例外的英文：只能進 log，不能上畫面


def _fault(bench: Bench, where: str, kind: type[BaseException]):
    """讓假鏡頭在某一步一直丟例外；回傳把它修好的函式。"""
    exc = kind(BOOM)
    if where == "open":
        bench.open_raises = exc
    elif where == "set":
        def set_hook(cap, prop, value):
            raise exc
        bench.set_hook = set_hook
    elif where == "read":  # 看了一陣子才開始丟（看著看著鏡頭壞了），之後重開也讀不到
        def read_hook(cap, n):
            if bench.opens == 1 and n <= 12:
                return True, cap.frame()
            raise exc
        bench.read_hook = read_hook
    elif where == "infer":
        FakeHands.fail = exc

    def fix():
        bench.open_raises = bench.set_hook = bench.read_hook = None
        FakeHands.fail = None
    return fix


@pytest.mark.parametrize("kind", [RuntimeError, FakeCV2Error])
@pytest.mark.parametrize("where", ["open", "set", "read", "infer"])
def test_any_exception_turns_the_camera_off_with_a_reason_and_it_comes_back(bench, monkeypatch, caplog, where, kind):
    """驗收 A11（計畫 4.10）：在打開、設定解析度、讀取、推論各丟例外（OpenCV 的與意料之外的；**放開也一直丟**）——
    執行緒不死、狀態是「關」＋人話（英文只進 log）、裝置放開了；之後每隔一陣子安靜地再試（中間不閃 starting），
    好了就自己接上。OpenCV 在設定解析度丟的是盡力而為（0.3.0 擁有者撞到的那一個）：照樣看。"""
    monkeypatch.setattr(cameramod, "READ_FAILURES_MAX", 5)
    bench.release_raises = True
    fix = _fault(bench, where, kind)
    sink = Sink()
    w = worker(bench, sink, quiet_retry=0.2)
    with caplog.at_level("WARNING", logger="gesture_toy.gestures.camera"):
        w.start()
        try:
            if where == "set" and kind is FakeCV2Error:
                assert wait_for(lambda: sink.frames > 5 and sink.last[0] == "watching")
                return
            assert wait_for(lambda: sink.last[0] == "off" and sink.last[1], 5.0)
            state, msg = sink.last
            reason = {"open": "被別的程式用著" if kind is FakeCV2Error else "出了意料之外的錯",
                      "set": "出了意料之外的錯", "read": "讀不到畫面" if kind is FakeCV2Error else "出了意料之外的錯",
                      "infer": "手部偵測出了意料之外的錯"}[where]
            assert reason in msg and "每 0.2 秒也會自己再試一次" in msg, msg
            assert BOOM not in msg and "Error" not in msg and CONTENDED not in msg  # 人話：例外的英文不上畫面
            assert w.is_alive() and bench.open_caps == []
            n = len(sink.states)
            attempts = bench.attempts
            time.sleep(0.7)  # 安靜地重試了好幾輪：狀態一句都沒多（同一句不重送、不閃 starting、打得開但推論壞的不閃「偵測中」）
            assert sink.states[n:] == [] and bench.attempts > attempts
            fix()
            assert wait_for(lambda: sink.last[0] == "watching" and "整個畫面" in sink.last[1], 3.0)
            after = [st for st, _ in sink.states[n:]]
            assert after[0] == "watching" and "starting" not in after  # 關＋原因 → 偵測中（網頁說「鏡頭開好了」）
        finally:
            stop(w)
    assert sink.last == ("off", "") and bench.open_caps == [] and bench.max_open == 1 and not bench.violations
    if where == "infer":
        assert len(FakeHands.made) >= 2 and all(h.closed for h in FakeHands.made)  # 推論壞過：重新建一個，舊的關掉
    assert BOOM in caplog.text  # 細節在 log
    assert caplog.text.count("Traceback") <= 2  # 同一個例外的 traceback 只寫一次（30 秒一次的重試不灌爆 log）


def test_a_quiet_retry_that_is_still_busy_says_nothing_new(bench):
    bench.closed_backends = {0}
    sink = Sink()
    w = worker(bench, sink, quiet_retry=0.05)
    w.start()
    try:
        assert wait_for(lambda: sink.last[0] == "off")
        n, attempts = len(sink.states), bench.attempts
        assert wait_for(lambda: bench.attempts >= attempts + 3)
        assert sink.states[n:] == []
        bench.no_frames, bench.closed_backends = {0}, set()  # 換了一個原因（打得開、讀不到）：說新的那一句
        assert wait_for(lambda: "讀不到畫面" in sink.last[1])
        assert sink.last[0] == "off" and [s for s, _ in sink.states[n:]] == ["off"]
    finally:
        stop(w)


def test_the_camera_switch_retries_now_instead_of_waiting(bench):
    bench.closed_backends = {0}
    sink = Sink()
    w = worker(bench, sink, quiet_retry=30.0)
    assert w.retry_now() is False  # 還沒開始：沒在等
    w.start()
    try:
        assert wait_for(lambda: w.resting)
        bench.closed_backends = set()
        n = len(sink.states)
        t = time.monotonic()
        assert w.retry_now() is True
        assert sink.states[n] == ("starting", "再試一次…")  # 按下去馬上看得到在試（在執行緒醒來說別的之前）
        assert wait_for(lambda: sink.last[0] == "watching")
        assert time.monotonic() - t < 2.0 and w.retry_now() is False
    finally:
        stop(w)


def test_stopping_while_resting_ends_right_away(bench):
    bench.closed_backends = {0}
    sink = Sink()
    w = worker(bench, sink, quiet_retry=30.0)
    w.start()
    assert wait_for(lambda: w.resting)
    t = time.monotonic()
    stop(w)
    assert time.monotonic() - t < 1.0 and sink.last == ("off", "")


def test_a_hand_model_that_cannot_be_built_is_an_error_not_a_retry_loop(bench):
    """MediaPipe 建不起來（裝壞了）不是鏡頭的暫時問題：一直重試也沒用，停下來說人話（細節在 log），兩種 retry 都一樣。"""
    for retry in (True, False):
        sink = Sink()
        w = worker(bench, sink, retry=retry)
        w._make_hands = lambda m, s: (_ for _ in ()).throw(RuntimeError(BOOM))
        w.start()
        w.join(3)
        assert not w.is_alive()
        state, msg = sink.last
        assert state == "error" and "手部模型建不起來" in msg and cameramod.MODEL_HINT in msg and BOOM not in msg
        assert bench.opens == 0


def test_an_unexpected_error_while_getting_ready_is_off_with_a_reason_then_retries(bench, monkeypatch, caplog):
    """A11 的另一條路：還沒打開鏡頭、在準備（載入模型檔、OpenCV）的時候丟的意料之外的例外——以前直接把英文原文放上畫面、
    狀態「出錯了」、不重試。現在跟打開之後丟的一樣：「關」＋人話（英文只進 log），安靜地再試，好了就接上。"""
    from gesture_toy.gestures import model as modelmod

    calls = {"n": 0}

    def flaky(d, p=""):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise RuntimeError("cv2.error: OpenCV(4.10.0) :-1: error: (-5:Bad argument) in function " + BOOM)
        return Path("hand_landmarker.task")
    monkeypatch.setattr(cameramod, "ensure_model", flaky)
    sink = Sink()
    w = worker(bench, sink, quiet_retry=0.2)
    with caplog.at_level("WARNING", logger="gesture_toy.gestures.camera"):
        w.start()
        try:
            assert wait_for(lambda: sink.last[0] == "watching", 5.0), sink.states
        finally:
            stop(w)
    off = [m for st, m in sink.states if st == "off" and m]
    assert off and all("準備鏡頭時出了意料之外的錯" in m and cameramod.QUIET_HINT.format(s=0.2) in m for m in off)
    assert not [m for _, m in sink.states if "cv2" in m or BOOM in m or "error" in m.lower()]
    assert "error" not in [st for st, _ in sink.states] and BOOM in caplog.text  # 細節在 log

    # 模型拿不到（下載失敗、對不上、指的檔不在）是要人處理的：中文原因、狀態 error、不重試（不為它一直連網）
    for retry in (True, False):
        tried = {"n": 0}

        def missing(d, p=""):
            tried["n"] += 1
            raise modelmod.ModelError("手部模型下載失敗：連不上")
        monkeypatch.setattr(cameramod, "ensure_model", missing)
        sink = Sink()
        w = worker(bench, sink, retry=retry, quiet_retry=0.05)
        w.start()
        w.join(3)
        assert not w.is_alive() and sink.last == ("error", "手部模型下載失敗：連不上") and tried["n"] == 1


def test_one_app_feature_keeps_working_while_the_camera_is_down(bench, tmp_path, platform):
    """A11 的「其他功能照常」：鏡頭一直出錯、在等重試的時候，執行動作、模擬手勢、設定照樣能用。"""
    bench.open_raises = RuntimeError(BOOM)
    rt, _ = make_runtime(tmp_path, platform)
    try:
        rt.camera_on()
        assert wait_for(lambda: rt.camera_state["state"] == "off" and rt.camera_state["message"], 5.0)
        assert BOOM not in rt.camera_state["message"]
        assert rt.run_action("one", source="test").ok
        assert rt.camera_state["state"] == "off" and camera_threads() == [rt._camera]
    finally:
        rt.shutdown()
    assert camera_threads() == []


# ---------------------------------------------------------------- [camera] num_hands、光線的提示

def test_num_hands_reaches_the_landmarker_and_says_so(bench):
    assert cameramod.landmarker_options(configmod.CameraSettings())["num_hands"] == 2
    assert cameramod.landmarker_options(configmod.CameraSettings(num_hands=1))["num_hands"] == 1
    assert cameramod.hands_wanted(SimpleNamespace(num_hands=7)) == 2 and cameramod.hands_wanted(SimpleNamespace()) == 2
    sink = Sink()
    w = worker(bench, sink, num_hands=1)
    w.start()
    try:
        assert wait_for(lambda: "整個畫面" in sink.last[1])
        assert sink.last[1].startswith("整個畫面 640×360") and cameramod.ONE_HAND_NOTE in sink.last[1]
        assert FakeHands.made[-1].settings.num_hands == 1
    finally:
        stop(w)
    sink = Sink()
    w = worker(bench, sink)
    w.start()
    try:
        assert wait_for(lambda: "整個畫面" in sink.last[1])
        assert "只看一隻手" not in sink.last[1]
    finally:
        stop(w)


def test_a_dark_room_adds_a_hint_to_the_status_and_takes_it_away(bench, monkeypatch):
    """計畫 4.7「說出來，不要默默變差」：太暗了，狀態那一句的最後多一段「太暗了：…開個燈」；亮回來就拿掉。
    亮度每秒算一次、只留一個數字（capture.brightness）。"""
    np = pytest.importorskip("numpy")
    from gesture_toy.gestures import capture

    quick = capture.LightRules(hold=0.15, clear=0.15)
    monkeypatch.setattr(cameramod, "Hints", lambda slow=True: capture.Hints(quick, slow=slow))
    monkeypatch.setattr(cameramod, "LIGHT_EVERY", 0.02)
    bench.default_mode = (640, 360)
    bench.modes = [(640, 360)]
    bench.pixels = np.full((360, 640, 3), 20, dtype=np.uint8)  # 很暗
    sink = Sink()
    w = worker(bench, sink)
    w.start()
    try:
        assert wait_for(lambda: capture.DARK_TEXT in sink.last[1])
        assert sink.last[0] == "watching" and sink.last[1].startswith("整個畫面 640×360")
        bench.pixels = np.full((360, 640, 3), 140, dtype=np.uint8)
        assert wait_for(lambda: sink.last[0] == "watching" and capture.DARK_TEXT not in sink.last[1])
    finally:
        stop(w)


def test_every_camera_setting_is_classified_as_restart_or_not():
    """新增 [camera] 的欄位時一定要決定：改了要不要重開鏡頭（WORKER_FIELDS），不然熱重載會漏掉或亂重開。"""
    names = {f.name for f in fields(configmod.CameraSettings)}
    assert set(cameramod.WORKER_FIELDS) | {"enabled", "preview"} == names
    a = configmod.CameraSettings()
    assert not cameramod.needs_restart(a, configmod.CameraSettings(preview=False, enabled=False))
    for f in cameramod.WORKER_FIELDS:
        value = getattr(a, f)
        other = (not value) if isinstance(value, bool) else value + 1 if isinstance(value, (int, float)) else "x.task"
        assert cameramod.needs_restart(a, configmod.CameraSettings(**{f: other})), f
