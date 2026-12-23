"""鏡頭的生命週期：一次只有一個人拿著鏡頭、OpenCV 丟例外也撐得住、暫時性的失敗自動重試。

擁有者在 Windows（DirectShow）上撞到的（2026-12）：設定檔重新載入 → 鏡頭重開 →
``cap.set(CAP_PROP_FRAME_HEIGHT)`` 丟「Unknown C++ exception from OpenCV code」，接著 ``cap.release()`` 也丟、把原本的錯蓋掉。
原因：舊的鏡頭執行緒只被叫停、沒人等它放開，新的執行緒就打開同一支鏡頭來改解析度。

這裡沒有真的鏡頭：``FakeCV2`` 是假的 OpenCV，``Bench`` 記下每一次打開與放開，而且**跟真的 DirectShow 一樣**——
同一支鏡頭還有人開著時再開，打得開，但一改解析度就丟那個例外、放開時也丟。所以「從頭到尾最多一個打開的鏡頭」
（``bench.max_open == 1``、``bench.violations == []``）就是擁有者那個錯不會再發生的證明。
"""

from __future__ import annotations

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


class Bench:
    """假的鏡頭裝置：記下打開、放開的順序與同時開著幾個，照設定故障。"""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.open_caps: list[FakeCap] = []
        self.max_open = 0
        self.opens = 0
        self.events: list[tuple[str, int, str]] = []  # (open|release, 後端, 執行緒的 id)
        self.violations: list[str] = []
        self.closed_backends: set[int] = set()  # 這些後端打不開
        self.no_frames: set[int] = set()        # 這些後端打得開、讀不到
        self.set_raises: set[int] = set()       # 這些屬性一 set 就丟例外（有些驅動就是這樣）
        self.release_raises = False
        self.sets: list[tuple[int, float]] = []  # 每一次 set（屬性、值）
        self.read_hook = None                   # (cap, 第幾次 read) -> (ok, frame)；可以丟例外
        self.read_gate: threading.Event | None = None  # 設了就卡在 read 裡（驅動卡住）

    def cv2(self) -> SimpleNamespace:
        bench = self
        return SimpleNamespace(
            error=FakeCV2Error, CAP_ANY=0, CAP_DSHOW=700, CAP_MSMF=1400,
            CAP_PROP_FRAME_WIDTH=3, CAP_PROP_FRAME_HEIGHT=4, CAP_PROP_FPS=5, COLOR_BGR2RGB=4,
            VideoCapture=lambda device, api=0: FakeCap(bench, device, api),
            flip=lambda frame, code: frame, cvtColor=lambda frame, code: frame,
        )


class FakeCap:
    def __init__(self, bench: Bench, device: int, api: int) -> None:
        self.bench, self.device, self.api = bench, device, api
        self.opened = api not in bench.closed_backends
        self.released = False
        self.contended = False
        self.n = 0
        self.props = {3: 640.0, 4: 480.0, 5: 30.0}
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
        if self.contended or prop in self.bench.set_raises:
            raise FakeCV2Error(CONTENDED)
        self.props[prop] = float(value)
        return True

    def get(self, prop: int) -> float:
        return self.props.get(prop, 0.0)

    def read(self):
        if self.bench.read_gate is not None:
            self.bench.read_gate.wait()
        time.sleep(0.004)
        self.n += 1
        if self.api in self.bench.no_frames:
            return False, None
        if self.bench.read_hook is not None:
            return self.bench.read_hook(self, self.n)
        return True, Frame(int(self.props[4]), int(self.props[3]))

    def release(self) -> None:
        with self.bench.lock:
            if self in self.bench.open_caps:
                self.bench.open_caps.remove(self)
                self.bench.events.append(("release", self.api, str(threading.get_ident())))
            self.released = True
        if self.contended or self.bench.release_raises:
            raise FakeCV2Error(CONTENDED)


class FakeHands:
    """假的 MediaPipe：看不到手，但記下時間戳（VIDEO 模式要嚴格遞增）。"""

    def __init__(self, model=None, settings=None) -> None:
        self.ts: list[int] = []
        self.closed = False

    def detect(self, rgb, ts: int):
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
    monkeypatch.setitem(sys.modules, "cv2", b.cv2())
    monkeypatch.setattr(cameramod, "_MediaPipeHands", FakeHands)
    monkeypatch.setattr(cameramod, "ensure_model", lambda d, p="": Path("hand_landmarker.task"))
    monkeypatch.setattr(cameramod, "DEVICE_GATE", cameramod.DeviceGate(cooldown=0.02))
    monkeypatch.setattr(cameramod, "RETRY_DELAYS", (0.02, 0.02))
    monkeypatch.setattr(cameramod, "RELEASE_COOLDOWN", 0.01)
    monkeypatch.setattr(cameramod, "PROBE_SECONDS", 0.2)
    monkeypatch.setattr("gesture_toy.runtime.camera_support", lambda: (True, ""))
    yield b
    assert not [t for t in threading.enumerate() if isinstance(t, cameramod.CameraWorker) and t.is_alive()], \
        "測完還有鏡頭執行緒活著"


def worker(bench: Bench, sink: Sink, os_name: str = "posix", **settings) -> cameramod.CameraWorker:
    s = configmod.CameraSettings(**settings)
    return cameramod.CameraWorker(s, Path("models"), sink, cv2=bench.cv2(), hands=FakeHands, os_name=os_name,
                                  gate=cameramod.DeviceGate(cooldown=0.01), retry_delays=(0.02, 0.02))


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
            assert msg.startswith("整個畫面 1280×480")  # 鏡頭真的給的大小一定在最前面（小地圖用 /(\d+×\d+)/ 抓第一個）
            assert "這支鏡頭不支援 1280×720，已改用它預設的解析度" in msg
        finally:
            stop(w)
    assert sink.last == ("off", "") and bench.open_caps == [] and bench.opens == 1
    assert caplog.text.count("不接受") == 1  # 記一行就好，不是每一格


def test_a_camera_that_already_gives_the_size_is_not_reconfigured(bench):
    """DirectShow 每改一次解析度都要重建一次（擁有者的例外就丟在這裡）：已經是 640×480、30 fps 就一個 set 都不送。"""
    sink = Sink()
    w = worker(bench, sink)
    w.start()
    try:
        assert wait_for(lambda: sink.frames > 3)
    finally:
        stop(w)
    assert bench.sets == []

    bench.sets.clear()
    w = worker(bench, Sink(), width=1280, height=720)
    w.start()
    assert wait_for(lambda: len(bench.sets) >= 2)
    stop(w)
    assert bench.sets == [(3, 1280.0), (4, 720.0)]  # 寬高一起改（DirectShow 要兩個都設了才真的換）


def test_a_release_that_raises_does_not_kill_the_thread_or_hide_the_reason(bench):
    bench.release_raises = True
    sink = Sink()
    w = worker(bench, sink)
    w.start()
    assert wait_for(lambda: sink.frames > 3)
    stop(w)
    assert sink.last == ("off", "")  # 正常停下來：release 丟的例外只記一行

    bench.closed_backends = {0}  # 打不開 → 重試用完；每次放開都丟例外，原因照樣是「被佔用」
    sink = Sink()
    w = worker(bench, sink)
    w.start()
    w.join(5)
    state, msg = sink.last
    assert state == "error"
    assert "被別的程式佔用，或剛剛還沒放開" in msg and "按鏡頭開關（或 C）重試" in msg
    assert CONTENDED not in msg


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
            return True, Frame(480, 640)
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


def test_intermittent_read_failures_keep_watching_without_reopening(bench):
    def flaky(cap, n):
        if n % 5 == 0:
            raise FakeCV2Error("讀不到這一格")
        if n % 3 == 0:
            return False, None
        return True, Frame(480, 640)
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
    bench.read_hook = lambda cap, n: (True, Frame(480, 640)) if n <= 3 else (False, None)  # 每次重開都只撐 3 格
    sink = Sink()
    w = worker(bench, sink)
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
height = 480
preview = {preview}

[gestures]
sensitivity = "{sensitivity}"
"""


def make_runtime(tmp_path, platform, **kw) -> tuple[Runtime, Path]:
    vals = {"width": 640, "preview": "true", "sensitivity": "easy", **kw}
    path = write_config(tmp_path / "actions.toml", CONFIG.format(**vals))
    rt = Runtime(configmod.load(path), platform, token=TOKEN, port=PORT, home=tmp_path)
    return rt, path


def rewrite(path: Path, bump: float, **kw) -> None:
    """改設定檔（跟人用編輯器存檔一樣），mtime 往後推，熱重載才看得到。"""
    import os

    vals = {"width": 640, "preview": "true", "sensitivity": "easy", **kw}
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
        rewrite(path, 5, width=1280)
        assert rt.reload_if_changed() is True  # 擁有者 log 裡那一行「設定檔已重新載入」
        assert not old.is_alive()  # 回來的時候舊的已經結束（放開了）
        new = rt._camera
        assert new is not old and new.settings.width == 1280
        assert wait_for(lambda: watching(rt) and "1280×480" in rt.camera_state["message"])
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
        rewrite(path, 5, width=1280)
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


def test_after_giving_up_the_camera_switch_retries(bench, tmp_path, platform):
    bench.closed_backends = {0}
    rt, _ = make_runtime(tmp_path, platform)
    try:
        rt.camera_on()
        assert wait_for(lambda: rt.camera_state["state"] == "error")
        assert "按鏡頭開關（或 C）重試" in rt.camera_state["message"]
        bench.closed_backends = set()  # 別的程式放掉鏡頭了
        rt.camera_on()  # 網頁的鏡頭開關、C、系統匣：狀態是 error＝「關著」，按下去就是開
        assert wait_for(lambda: watching(rt))
    finally:
        rt.shutdown()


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
