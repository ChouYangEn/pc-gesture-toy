"""偵測範圍與效能不准退步（2026-12-23 擁有者用真的鏡頭試 v0.4.0：「螢幕偵測的範圍越改越小，然後效能越改越差」）。

量法是 ``tools/area_perf_compare.py``（同一份合成的手，走這一份的整條 ``Runtime._on_frame``）；這裡用它的小份
（:data:`GUARD_GRID`：5 × 3 個位置 × 遠／一般的手 × 左右手，鏡像開；三種動作＋20 次比較像真人的往上滑）釘住：

- **有效範圍**：預設設定、沒有校正時，往上滑叫出啟動器、快速捏一下（工具列的「進入」）、空中滑鼠動游標，
  做得出來的格子數不准少於 :data:`AREA_FLOOR`（每一個都 ≥ v0.3.0 = 97ecd47 在同一份輸入上的數字）。
- **每一格的 Python**：``Runtime._on_frame`` 的平均不准超過預算（用同一台機器上一段固定的 Python 換算，CI 慢也一樣比）。
- **MediaPipe 拿到的畫面**最寬 :data:`camera.INFER_WIDTH`（整個視野縮小、不裁切）。
- **不該每一格都做的事**：空中滑鼠關著時，每一格不准問平台（游標位置、游標底下的視窗、全螢幕、安全桌面、前景視窗）；
  網頁沒連上時不叫醒 server 的 loop；閒置時畫面一動就馬上處理（不等閒置的間隔）。

失敗了：跑 ``python tools/area_perf_compare.py --repo <舊的> --repo .`` 看是哪一條規則擋的（「擋住的原因」那張表）。
真的要改（例如新的安全規則必須擋掉某一塊）：先跟擁有者說，再改這裡的數字、在 docs/research.md 寫為什麼。
"""

from __future__ import annotations

import importlib.util
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from gesture_toy.events import EventHub
from gesture_toy.gestures import camera
from gesture_toy.gestures.capture import FrameSlot, Pace, Pacer, Processor

from conftest import wait_for

ROOT = Path(__file__).resolve().parents[1]

# 守門的數字（tools/area_perf_compare.py --guard 印的）。v0.3.0（97ecd47）在同一份輸入上：
#   swipe 60/60  snap 52/60  mouse 46/60  realistic 17/20
# 9660f62（v0.4.0 合併完、擁有者試的那一版）：swipe 60/60  snap 1/60  mouse 46/60  realistic 17/20
# 空中滑鼠沒做到的 10 格都是最上面一列的一般大小的手：食指尖在畫面外，空中滑鼠暫停（0.3.0 一樣）
AREA_FLOOR = {"swipe": 60, "snap": 60, "mouse": 50}
REALISTIC_FLOOR = 17
CELLS = 60                      # 每一種動作幾格（5 × 3 × 2 個大小 × 2 隻手）
PIPELINE_BUDGET_UNITS = 0.35    # 每一格的 Python 平均最多幾個「單位」（_unit()：開發機上一個單位約 1 ms；
                                # 現在約 0.15 單位／格，v0.3.0 約 0.10：給 2 倍多的空間，變成 3 倍以上就是有東西掛到每一格上了）


def _tool():
    spec = importlib.util.spec_from_file_location("area_perf_compare", ROOT / "tools" / "area_perf_compare.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def guard():
    tool = _tool()
    data = tool.build_inputs(guard=True)
    before = os.environ.get("GESTURE_TOY_HOME")
    try:
        res = tool.measure(ROOT, data, parts=("area", "realistic"))
    finally:
        if before is not None:
            os.environ["GESTURE_TOY_HOME"] = before
    return tool, data, res


# ---------------------------------------------------------------- 有效範圍

@pytest.mark.parametrize("kind", ["swipe", "snap", "mouse"])
def test_effective_area_at_default_settings_never_shrinks(guard, kind):
    _tool_mod, _data, res = guard
    cells = [c for c in res["area"]["cells"] if c["kind"] == kind]
    assert len(cells) == CELLS
    bad = [(c["x"], c["y"], c["size"], c["hand"], c["why"]) for c in cells if not c["ok"]]
    ok = CELLS - len(bad)
    assert ok >= AREA_FLOOR[kind], (
        f"{kind}：做得出來的格子 {ok}/{CELLS}，比釘住的 {AREA_FLOOR[kind]} 少。擋住的（位置、大小、手、原因）：{bad[:12]}"
        "——跑 python tools/area_perf_compare.py --repo <舊的> --repo . 比較")


def test_the_floors_are_at_least_v030():
    v030 = {"swipe": 60, "snap": 52, "mouse": 46}
    assert all(AREA_FLOOR[k] >= v030[k] for k in v030) and REALISTIC_FLOOR >= 17


def test_realistic_swipe_up_first_try_through_the_whole_runtime(guard):
    _tool_mod, _data, res = guard
    r = res["realistic"]
    assert r["n"] == 20 and r["ok"] >= REALISTIC_FLOOR, r


# ---------------------------------------------------------------- 每一格的 Python、不該每一格都做的事

def _unit(repeat: int = 5) -> float:
    """這台機器跑一段固定的 Python 要幾 ms（取最快的一次）：預算用它換算，慢的 CI 也公平。"""
    best = float("inf")
    for _ in range(repeat):
        a = time.perf_counter()
        x = 0
        for i in range(20000):
            x = (x + i * i) % 1000003
        best = min(best, (time.perf_counter() - a) * 1000)
    return best


@pytest.fixture(scope="module")
def cost(guard):
    tool, data, _res = guard
    import tempfile

    with tempfile.TemporaryDirectory() as home:
        return tool.run_cost(ROOT, data, Path(home))


def test_python_per_frame_cost_stays_in_budget(cost):
    unit = _unit()
    avg = min(cost[m]["total"]["avg"] for m in ("default",))
    budget = PIPELINE_BUDGET_UNITS * unit
    assert avg <= budget, f"每一格的 Python 平均 {avg:.3f} ms，預算 {budget:.3f} ms（{PIPELINE_BUDGET_UNITS} × {unit:.3f}）"
    stages = cost["default"]["stages"]
    assert all(v["calls_per_frame"] <= 1.0 for k, v in stages.items() if k.endswith((".on_frame", ".filter_samples"))), \
        stages  # 每一包的掛鉤一格最多叫一次


def test_nothing_asks_the_platform_every_frame_when_the_air_mouse_is_off(cost):
    """空中滑鼠關著（預設）：游標位置、游標底下的視窗（系統管理員）、全螢幕、安全桌面、前景視窗——每一格都不准問
    （全螢幕、安全桌面是 server 的監看迴圈每秒問一次，不在鏡頭的每一格）。"""
    for mode in ("default", "launcher_open"):
        calls = cost[mode]["calls_per_second"]
        assert not {k: v for k, v in calls.items() if v}, (mode, calls)
    on = cost["air_mouse"]["calls_per_second"]
    assert on.get("elevated_at", 0) <= 4.5 and on.get("fullscreen_state", 0) == 0 and on.get("secure_desktop", 0) == 0, on


def test_the_hub_does_not_wake_the_server_loop_when_no_page_is_connected():
    """骨架、偵測器的快照每秒二十幾次：網頁沒連上時不 call_soon_threadsafe（不叫醒 server 的 loop）；連上了照送。"""
    calls = []
    loop = SimpleNamespace(is_closed=lambda: False, call_soon_threadsafe=lambda fn, item: calls.append(item))
    hub = EventHub()
    hub.bind(loop)
    hub.publish({"type": "landmarks", "points": None})
    assert calls == [] and "landmarks" not in hub.latest  # 不是 sticky 的：也不用留
    hub.publish({"type": "detector", "x": 1})
    assert calls == [] and hub.latest["detector"]["x"] == 1  # sticky 的照樣記住（網頁一連上就拿得到）
    hub._subs.add(object())
    hub.publish({"type": "landmarks", "points": None})
    assert len(calls) == 1
    hub._subs.clear()
    hub.close()  # 關機一定送得到
    assert len(calls) == 2


# ---------------------------------------------------------------- MediaPipe 拿到的畫面

def test_mediapipe_gets_at_most_infer_width_of_the_whole_view():
    """1280×720（自動 16:9）與 1920×1080 的鏡頭：MediaPipe 拿到的最寬 640、寬高比不變（整個視野縮小，不裁切）。
    以前「不准縮小」的測試（test_camera_coverage）改成這條：手部模型本來就把畫面縮到 192／224 找手，
    1280 寬只是多花 2～3 倍在換色、鏡像、送進去；畫出來的手在 640 寬找得到的格子不比 1280 少（下面那條、docs/research.md）。"""
    np = pytest.importorskip("numpy")
    assert camera.INFER_WIDTH <= 640
    got = []

    class Hands:
        def detect(self, rgb, ts):
            got.append(rgb.shape)
            return SimpleNamespace(hand_landmarks=[], handedness=[])

    def resize(src, size, interpolation=None, dst=None):
        out = np.zeros((size[1], size[0], 3), np.uint8)
        if dst is not None:
            dst[...] = out
            return dst
        return out

    def copy_into(src, code, dst=None):
        if dst is None:
            return src.copy()
        dst[...] = src
        return dst

    cv2 = SimpleNamespace(COLOR_BGR2RGB=4, INTER_AREA=3, resize=resize, cvtColor=copy_into,
                          flip=lambda src, code, dst=None: copy_into(src, code, dst))
    for w, h in ((1280, 720), (1920, 1080), (640, 480)):
        sink = SimpleNamespace(on_frame=lambda t, hands: None, on_status=lambda *a: None)
        worker = camera.CameraWorker(SimpleNamespace(mirror=True, num_hands=2), Path("."), sink, cv2=cv2)
        process = worker._processor(Hands())
        process(np.zeros((h, w, 3), np.uint8), 1.0)
        process(np.zeros((h, w, 3), np.uint8), 1.04)
        gh, gw = got[-1][:2]
        assert gw <= camera.INFER_WIDTH and abs(gw / gh - w / h) < 0.01, (w, h, got[-1])


def _model() -> Path | None:
    for p in (os.environ.get("GESTURE_TOY_TEST_MODEL"), ROOT / "var" / "models" / "hand_landmarker.task"):
        if p and Path(p).is_file():
            return Path(p)
    return None


@pytest.mark.skipif(_model() is None, reason="沒有手部模型（GESTURE_TOY_TEST_MODEL 或 var/models/）")
def test_small_and_far_hands_are_found_at_the_inference_width_too():
    """真的 MediaPipe、程式畫的手（tools/area_perf_compare.render_hand）：遠的、小的手（手掌是畫面高度的 0.075～0.15），
    在畫面的各個位置，縮到 INFER_WIDTH 寬找得到的格子不比原本 1280 寬少。"""
    cv2 = pytest.importorskip("cv2")
    mp = pytest.importorskip("mediapipe")
    from mediapipe.tasks.python import BaseOptions, vision

    tool = _tool()
    model = _model()
    opts = vision.HandLandmarkerOptions(
        base_options=BaseOptions(model_asset_buffer=model.read_bytes()), running_mode=vision.RunningMode.IMAGE,
        num_hands=2, min_hand_detection_confidence=0.6, min_hand_presence_confidence=0.6, min_tracking_confidence=0.5)
    lm = vision.HandLandmarker.create_from_options(opts)
    try:
        def found(img, width):
            h, w = img.shape[:2]
            if width != w:
                img = cv2.resize(img, camera.infer_size(w, h), interpolation=cv2.INTER_AREA)
            res = lm.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(img, cv2.COLOR_BGR2RGB)))
            return bool(res.hand_landmarks)

        for size in (0.075, 0.09, 0.15):
            full = small = 0
            for y in (0.2, 0.5, 0.8):
                for x in (0.1, 0.3, 0.5, 0.7, 0.9):
                    img = tool.render_hand((x, y), size)
                    full += found(img, 1280)
                    small += found(img, camera.INFER_WIDTH)
            assert small >= full and small >= 10, (size, small, full)
    finally:
        lm.close()


# ---------------------------------------------------------------- 閒置之後的第一隻手

def test_when_idle_a_changed_frame_is_processed_at_once():
    """閒置（降到 2 fps）的時候畫面動了（``wake.changed``）：那一格馬上處理，不等 0.5 秒的間隔。"""

    class Frame:
        def __init__(self, hand):
            self.hand = hand

    class Wake:
        def changed(self, frame):
            return frame.hand

        def remember(self, frame):
            pass

    slot = FrameSlot()
    done: list[tuple[bool, float]] = []
    hand = {"on": False, "at": 0.0}

    def process(frame, t):
        done.append((frame.hand, time.monotonic()))
        return int(frame.hand)

    proc = Processor(slot, process, pacer=Pacer(Pace(idle_after=0.05, idle_fps=2.0)), wake=Wake())
    proc.start()
    stop = threading.Event()

    def cam():
        while not stop.is_set():
            slot.put(Frame(hand["on"]), time.monotonic())
            time.sleep(1 / 30)

    th = threading.Thread(target=cam, daemon=True)
    th.start()
    try:
        assert wait_for(lambda: proc.mode == "idle", 2.0)
        time.sleep(0.6)  # 在 2 fps 跑了一陣子（剛處理完一格：下一次照間隔要等 0.5 秒）
        hand["at"], hand["on"] = time.monotonic(), True
        assert wait_for(lambda: any(h for h, _ in done), 1.0)
        first = next(t for h, t in done if h)
        assert first - hand["at"] < 0.2, first - hand["at"]   # 以前：最多晚 0.5 秒
        assert wait_for(lambda: proc.mode == "active", 1.0) and proc.woken >= 1
    finally:
        stop.set()
        th.join(1)
        proc.stop()
        proc.join(1)


def test_stir_sees_a_hand_coming_in_but_not_camera_noise():
    np = pytest.importorskip("numpy")
    rng = np.random.default_rng(0)
    base = np.full((720, 1280, 3), 60, np.uint8)
    noisy = np.clip(base.astype(int) + rng.integers(-6, 7, base.shape), 0, 255).astype(np.uint8)
    hand = noisy.copy()
    hand[560:720, 560:700] = (115, 145, 200)  # 手從下面伸進來（畫面的一小塊）
    st = camera.Stir()
    assert not st.changed(base)  # 還沒有比較的對象：不提早
    st.remember(base)
    assert not st.changed(noisy) and st.changed(hand)


# ---------------------------------------------------------------- 只看到一隻手時不必每一格都找第二隻

def test_hand_search_uses_the_one_hand_model_between_second_hand_searches():
    s = camera.HandSearch(every=6)
    assert s.mode() == "two"                # 還沒看到手：用兩隻手的（找手）
    pattern = []
    for _ in range(13):
        m = s.mode()
        pattern.append(m[0])
        s.ran(1, searched=m != "one")        # 一直只有一隻手
    assert "".join(pattern) == "tooooobooooob"  # 每 6 格找一次第二隻手（b＝兩個都用）
    s.ran(2, searched=True)
    assert s.mode() == "two"                # 兩隻手：每一格都用兩隻手的
    s.ran(1, edge=True, searched=True)
    assert s.mode() == "two"                # 一隻手、但在畫面邊上：每一格都用兩隻手的（只追一隻的那個在邊上比較早跟丟）
    s.ran(1, edge=False, searched=True)
    assert s.mode() == "one"


def test_at_edge_reads_the_palm_centre_of_the_first_hand():
    def res(x, y):
        return SimpleNamespace(hand_landmarks=[[SimpleNamespace(x=x, y=y)] * 21])
    assert camera._at_edge(res(0.05, 0.5)) and camera._at_edge(res(0.5, 0.95))
    assert not camera._at_edge(res(0.5, 0.5)) and not camera._at_edge(SimpleNamespace(hand_landmarks=[]))


def _count_hands(result) -> int:
    return len(result.hand_landmarks)


def test_mediapipe_hands_falls_back_to_the_two_hand_model_in_the_same_frame(monkeypatch):
    """只追一隻手的那個跟丟了（0 隻）：同一格馬上用兩隻手的再找一次；第二隻手出現（兩隻手的那個找到）：之後每一格都用它。
    時間戳：每一個模型自己的嚴格遞增（MediaPipe 的 VIDEO 模式要求）。"""
    import sys
    import types

    calls: list[tuple[int, int]] = []   # (哪一個模型的 num_hands, 時間戳)
    script = {"hands": 1}

    class Landmarker:
        def __init__(self, n):
            self.n, self.last = n, -1

        def detect_for_video(self, image, ts):
            assert ts > self.last
            self.last = ts
            calls.append((self.n, ts))
            k = min(self.n, script["hands"])
            pts = [SimpleNamespace(x=0.5, y=0.5, z=0.0)] * 21
            return SimpleNamespace(hand_landmarks=[pts] * k,
                                   handedness=[[SimpleNamespace(category_name="Right", score=0.9)]] * k)

        def close(self):
            pass

    @__import__("dataclasses").dataclass
    class BaseOptions:
        model_asset_path: str | None = None
        model_asset_buffer: bytes | None = None
        cpu_num_threads: int | None = None

    vision = SimpleNamespace(HandLandmarkerOptions=lambda **kw: kw, RunningMode={"VIDEO": "VIDEO"},
                             HandLandmarker=SimpleNamespace(create_from_options=lambda o: Landmarker(o["num_hands"])))
    mp = types.ModuleType("mediapipe")
    mp.Image = lambda image_format, data: data
    mp.ImageFormat = SimpleNamespace(SRGB=1)
    tpy = types.ModuleType("mediapipe.tasks.python")
    tpy.BaseOptions, tpy.vision = BaseOptions, vision
    for name, mod in {"mediapipe": mp, "mediapipe.tasks": types.ModuleType("mediapipe.tasks"),
                      "mediapipe.tasks.python": tpy}.items():
        monkeypatch.setitem(sys.modules, name, mod)
    model = Path(__file__)  # 只會被讀成 bytes
    from gesture_toy import config as configmod

    hands = camera._MediaPipeHands(model, configmod.CameraSettings())
    ts = 0
    for _ in range(7):
        ts += 33
        hands.detect(None, ts)
    assert [n for n, _ in calls] == [2, 1, 1, 1, 1, 1, 1, 2]  # 第 7 格：先追那一隻、再用兩隻手的找第二隻
    calls.clear()
    script["hands"] = 0                     # 跟丟了：只追一隻的那個 0 隻 → 同一格兩隻手的也找一次
    ts += 33
    hands.detect(None, ts)
    hands.detect(None, ts + 33)            # 上一格 0 隻：直接用兩隻手的
    assert calls == [(1, ts), (2, ts), (2, ts + 33)]
    calls.clear()
    script["hands"] = 1
    ts += 66
    for _ in range(3):
        ts += 33
        hands.detect(None, ts)
    script["hands"] = 2                     # 第二隻手伸進來：只追一隻的那個看不到它，等兩隻手的那一格
    got = []
    for _ in range(8):
        ts += 33
        got.append(_count_hands(hands.detect(None, ts)))
    seq = [n for n, _ in calls]
    assert seq[:4] == [2, 1, 1, 1] and seq[-4:] == [2, 2, 2, 2] and seq.count(1) <= camera.SECOND_HAND_EVERY + 1
    assert got[-3:] == [2, 2, 2] and all(g >= 1 for g in got)  # 從來沒有少看到手
    calls.clear()
    script["hands"] = 1
    stale = {"miss": True}                  # 兩隻手的那個隔了幾格、手動了：它這一格 0 隻 → 照只追一隻的結果

    def flaky(self, image, ts, _orig=Landmarker.detect_for_video):
        if self.n == 2 and stale["miss"] and hands.search.mode() != "two":
            calls.append((self.n, ts))
            return SimpleNamespace(hand_landmarks=[], handedness=[])
        return _orig(self, image, ts)
    ts += 33
    hands.detect(None, ts)                  # 兩隻 → 一隻（用兩隻手的）
    monkeypatch.setattr(Landmarker, "detect_for_video", flaky)
    seen = []
    for _ in range(12):
        ts += 33
        seen.append(_count_hands(hands.detect(None, ts)))
    assert seen == [1] * 12                 # 兩隻手的那個偶爾跟丟，也不會讓這一格少一隻手
    one_hand = camera._MediaPipeHands(model, SimpleNamespace(**{**configmod.CameraSettings().__dict__, "num_hands": 1}))
    assert one_hand._one is None            # [camera] num_hands = 1：本來就只有一個
