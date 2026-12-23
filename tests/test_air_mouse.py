"""實驗室：空中滑鼠（lab/air_mouse.py）與滑鼠的平台層（platform/mouse.py）。

游標一律是 DryRunMouse（只記錄）；Windows 的 SendInput 只驗結構、旗標、座標換算與呼叫順序（假的 user32）。
真的游標、真的點擊只能在 Windows 上試。
"""

from __future__ import annotations

import ctypes
import random
from types import SimpleNamespace

import pytest

from gesture_toy.gestures.navigator import HandSample
from gesture_toy.lab.air_mouse import (
    CLICK_GAP, COMMIT, SETTLE, AirMouse, AirMouseConfig, air_gain, region_map,
)
from gesture_toy.platform import mouse as mousemod
from gesture_toy.platform import win32
from gesture_toy.platform.dryrun import DryRunPlatform
from gesture_toy.platform.mouse import DryRunMouse

FPS = 30.0
PALM = 0.15


def s(x=0.5, y=0.5, *, pinch=False, closing=None, middle=False, two=False, cx=None, cy=None) -> HandSample:
    return HandSample(pinching=pinch, closing=pinch if closing is None else closing, point=(x * 4 / 3, y), palm=PALM,
                      tip=(x, y), middle_pinch=middle, two_up=two, tips2=(x, y),
                      center=(x if cx is None else cx, (y + 0.1) if cy is None else cy))


class Clock:
    def __init__(self, am: AirMouse, hand: str = "right") -> None:
        self.am, self.hand, self.t, self.out = am, hand, 0.0, []

    def run(self, seconds: float, make=None, **kw) -> "Clock":
        n = max(1, round(seconds * FPS))
        for i in range(n):
            sample = make(i, n) if make else (s(**kw) if kw.get("present", True) else None)
            self.out += self.am.update(self.t, {} if sample is None else {self.hand: sample})
            self.t += 1 / FPS
        return self

    def gone(self, seconds: float) -> "Clock":
        return self.run(seconds, make=lambda i, n: None)


def started(cfg: AirMouseConfig | None = None) -> tuple[AirMouse, DryRunMouse, Clock]:
    m = DryRunMouse()
    am = AirMouse(cfg or AirMouseConfig(enabled=True), m)
    am.start(0.0)
    return am, m, Clock(am)


def clicks(m: DryRunMouse) -> list[tuple]:
    return [c for c in m.calls if c[0] in ("down", "up")]


# ---------------------------------------------------------------- 對應與平滑

def test_inner_region_maps_to_the_whole_screen():
    assert region_map((0.15, 0.15), 0.15, 0.15) == (0.0, 0.0)
    assert region_map((0.85, 0.85), 0.15, 0.15) == pytest.approx((1.0, 1.0))
    assert region_map((0.5, 0.5), 0.15, 0.15) == pytest.approx((0.5, 0.5))
    assert region_map((0.02, 0.99), 0.15, 0.15) == (0.0, 1.0)  # 外面的夾在邊上
    assert region_map((0.3, 0.5), 0.25, 0.1) == pytest.approx((0.1, 0.5))


def test_cursor_follows_the_fingertip_and_is_smoothed():
    am, m, c = started()
    rng = random.Random(5)
    c.run(1.5, make=lambda i, n: s(0.5 + rng.uniform(-0.01, 0.01), 0.5 + rng.uniform(-0.01, 0.01)))
    xs = [call[1] for call in m.calls if call[0] == "move"][-20:]
    raw_spread = 0.02 / 0.7  # 原始抖動（換成螢幕比例）
    assert max(xs) - min(xs) < raw_spread * 0.6  # 1€ 把停著的抖動壓下來
    assert abs(sum(xs) / len(xs) - 0.5) < 0.02
    c.run(0.6, make=lambda i, n: s(0.5 + 0.3 * i / (n - 1), 0.5))
    c.run(0.5, x=0.8, y=0.5)
    assert m.pos[0] == pytest.approx(region_map((0.8, 0.5), 0.15, 0.15)[0], abs=0.01)


def test_acceleration_moves_further_when_fast_and_less_when_slow():
    assert air_gain(0.01, "low") < 1.0 < air_gain(5, "low") < air_gain(5, "high")
    assert air_gain(5, "off") == 1.0

    def travel(mode, seconds):
        am, m, c = started(AirMouseConfig(enabled=True, acceleration=mode, min_cutoff=5.0, beta=0.0))
        c.run(0.3, x=0.3, y=0.5)
        start = m.pos[0]
        c.run(seconds, make=lambda i, n: s(0.3 + 0.2 * i / (n - 1), 0.5))
        c.run(0.3, x=0.5, y=0.5)
        return m.pos[0] - start

    absolute = travel("off", 0.2)
    assert travel("high", 0.15) > absolute * 1.3   # 快：走更遠
    assert travel("high", 3.0) < absolute          # 慢：更準（走得比較少）


# ---------------------------------------------------------------- 點擊、拖曳

def pinch_tap(c: Clock, x=0.5, y=0.5, hold=0.15) -> None:
    c.run(0.08, x=x, y=y, pinch=False, closing=True)  # 食指往大拇指靠
    c.run(hold, x=x, y=y + 0.02, pinch=True)          # 捏住（指尖被拖下來一點）
    c.run(0.3, x=x, y=y, pinch=False)


def test_quick_pinch_is_a_left_click_at_the_frozen_position():
    am, m, c = started()
    c.run(0.8, x=0.5, y=0.5)
    before = m.pos
    pinch_tap(c)
    assert clicks(m) == [("down", "left"), ("up", "left")]
    assert {"op": "click", "button": "left"} in c.out
    assert abs(m.pos[1] - before[1]) < 0.01  # 捏的時候游標定住了：點在原本的位置


def test_no_click_right_after_the_hand_enters_the_frame():
    am, m, c = started()
    c.run(0.1, x=0.5, y=0.5)
    assert c.t < SETTLE
    pinch_tap(c)
    assert not clicks(m)


def test_no_click_at_the_edge_of_the_frame():
    am, m, c = started()
    c.run(0.8, x=0.98, y=0.5)  # 手在畫面邊上：正在進來或離開
    pinch_tap(c, x=0.98)
    assert not clicks(m)


def test_click_is_cancelled_when_the_hand_leaves_right_after():
    am, m, c = started()
    c.run(0.8, x=0.5, y=0.5)
    c.run(0.05, x=0.5, y=0.5, closing=True)
    c.run(0.15, x=0.5, y=0.5, pinch=True)
    c.run(1 / FPS, x=0.5, y=0.5)  # 放開的那一格
    c.gone(COMMIT + 0.1)
    assert not clicks(m)
    assert {"op": "click_cancelled", "reason": "lost"} in c.out


def test_clicks_are_rate_limited():
    am, m, c = started()
    c.run(0.8, x=0.5, y=0.5)
    for _ in range(3):  # 三次很快的捏（間隔比 CLICK_GAP 短）
        c.run(2 / FPS, x=0.5, y=0.5, pinch=True)
        c.run(2 / FPS, x=0.5, y=0.5)
    assert 1 <= len(clicks(m)) // 2 < 3
    t_clicks = [e for e in c.out if e["op"] == "click"]
    assert len(t_clicks) * CLICK_GAP <= c.t + CLICK_GAP


def test_pinch_and_hold_drags_and_release_lets_go():
    am, m, c = started()
    c.run(0.8, x=0.4, y=0.5)
    c.run(0.08, x=0.4, y=0.5, closing=True)
    c.run(0.5, x=0.4, y=0.52, pinch=True)  # 捏住超過 CLICK_MAX：按下
    assert clicks(m) == [("down", "left")]
    start = m.pos
    c.run(0.5, make=lambda i, n: s(0.4 + 0.2 * i / (n - 1), 0.52, pinch=True))  # 拖
    assert m.pos[0] > start[0] + 0.2
    c.run(0.2, x=0.6, y=0.5)
    assert clicks(m) == [("down", "left"), ("up", "left")]
    assert [e["op"] for e in c.out if e["op"] in ("down", "up")] == ["down", "up"]


def test_losing_the_hand_mid_drag_releases_the_button_immediately():
    am, m, c = started()
    c.run(0.8, x=0.4, y=0.5)
    c.run(0.6, x=0.4, y=0.5, pinch=True)
    assert m.down == {"left"}
    c.gone(2 / FPS)
    assert m.down == set() and clicks(m)[-1] == ("up", "left")


def test_right_click_with_thumb_and_middle_finger_and_it_can_be_turned_off():
    am, m, c = started()
    c.run(0.8, x=0.5, y=0.5)
    c.run(0.15, x=0.5, y=0.5, middle=True)
    c.run(0.3, x=0.5, y=0.5)
    assert clicks(m) == [("down", "right"), ("up", "right")]
    am, m, c = started(AirMouseConfig(enabled=True, right_click=False))
    c.run(0.8, x=0.5, y=0.5)
    c.run(0.15, x=0.5, y=0.5, middle=True)
    c.run(0.3, x=0.5, y=0.5)
    assert not clicks(m)


def test_two_finger_scroll_only_when_turned_on():
    am, m, c = started(AirMouseConfig(enabled=True, scroll=True))
    c.run(0.8, x=0.5, y=0.6)
    c.run(0.5, make=lambda i, n: s(0.5, 0.6 - 0.15 * i / (n - 1), two=True))  # 手往上一個手掌
    up = sum(call[1] for call in m.calls if call[0] == "scroll")
    assert up == 4  # 1 個手掌 ÷ 0.25
    c.run(0.5, make=lambda i, n: s(0.5, 0.45 + 0.075 * i / (n - 1), two=True))
    assert sum(call[1] for call in m.calls if call[0] == "scroll") == 2  # 往下半個手掌：滾回兩格
    am, m, c = started()
    c.run(0.8, x=0.5, y=0.6)
    c.run(0.5, make=lambda i, n: s(0.5, 0.6 - 0.15 * i / (n - 1), two=True))
    assert not [call for call in m.calls if call[0] == "scroll"]  # 預設關


# ---------------------------------------------------------------- 停下來

def test_auto_stops_when_the_hand_is_gone_and_releases_buttons():
    am, m, c = started(AirMouseConfig(enabled=True, lost_stop=1.0))
    c.run(0.8, x=0.5, y=0.5)
    c.run(0.6, x=0.5, y=0.5, pinch=True)  # 拖曳中
    c.gone(1.2)
    assert not am.active and am.reason == "lost"
    assert m.down == set()
    assert {"op": "stop", "reason": "lost"} in c.out
    before = len(m.calls)
    c.run(0.5, x=0.5, y=0.5)  # 停了之後：手回來也不動游標
    assert len(m.calls) == before


def test_never_seen_hand_also_stops():
    am, m, c = started(AirMouseConfig(enabled=True, lost_stop=1.0))
    c.gone(1.2)
    assert not am.active


def test_stop_releases_a_held_button_and_start_resets():
    am, m, c = started()
    c.run(0.8, x=0.5, y=0.5)
    c.run(0.6, x=0.5, y=0.5, pinch=True)
    assert am.dragging
    assert am.stop(c.t, "esc") == {"op": "stop", "reason": "esc"}
    assert m.down == set() and not am.dragging
    assert am.stop(c.t, "esc") is None  # 已經停了
    assert am.start(c.t) and not am.start(c.t)


def test_hand_setting_picks_which_hand_drives():
    am, m, c = started(AirMouseConfig(enabled=True, hand="left"))
    c.run(0.5, x=0.3, y=0.3)  # 右手：不理它
    assert not m.calls
    c.hand = "left"
    c.run(0.5, x=0.3, y=0.3)
    assert m.calls


def test_a_mouse_error_stops_the_air_mouse():
    class Broken(DryRunMouse):
        def move(self, u, v):
            raise NotImplementedError("macOS 還沒做")

    am = AirMouse(AirMouseConfig(enabled=True), Broken())
    am.start(0.0)
    out = am.update(0.0, {"right": s()})
    assert not am.active and out and out[0]["op"] == "stop" and "macOS" in out[0]["reason"]


# ---------------------------------------------------------------- 平台層：滑鼠

def test_dry_run_mouse_records_and_rejects_unknown_buttons():
    m = DryRunMouse(keep=3)
    m.move(2.0, -1.0)
    assert m.pos == (1.0, 0.0)
    m.click("right")
    m.scroll(-2)
    assert m.calls == [("down", "right"), ("up", "right"), ("scroll", -2)]  # 只留最近 3 筆
    with pytest.raises(mousemod.PlatformError):
        m.button("middle", True)


def test_mouse_for_each_platform(monkeypatch):
    assert isinstance(mousemod.for_platform(DryRunPlatform()), DryRunMouse)
    fake_win = SimpleNamespace(name="windows", dry_run=False)
    assert isinstance(mousemod.for_platform(fake_win), mousemod.WindowsMouse)
    monkeypatch.setattr(mousemod.sys, "platform", "darwin")
    mac = mousemod.for_platform(SimpleNamespace(name="macos", dry_run=False))
    assert isinstance(mac, mousemod.MacMouse)
    with pytest.raises(NotImplementedError):
        mac.move(0.5, 0.5)


def test_mouse_input_struct_and_flags():
    expected = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
    assert ctypes.sizeof(win32.INPUT) == expected
    assert ctypes.sizeof(win32.MOUSEINPUT) == (32 if expected == 40 else 24)
    arr = mousemod.mouse_inputs([mousemod.button_event("left", True), mousemod.wheel_event(-1)])
    assert [i.type for i in arr] == [mousemod.INPUT_MOUSE] * 2
    assert arr[0].mi.dwFlags == mousemod.MOUSEEVENTF_LEFTDOWN
    assert arr[1].mi.dwFlags == mousemod.MOUSEEVENTF_WHEEL and arr[1].mi.mouseData == (-120) & 0xFFFFFFFF
    dx, dy, data, flags = mousemod.move_event(1.0, 1.0, (1920, 1080), (0, 0, 1920, 1080))
    assert (dx, dy) == (65535, 65535)
    assert flags == mousemod.MOUSEEVENTF_MOVE | mousemod.MOUSEEVENTF_ABSOLUTE | mousemod.MOUSEEVENTF_VIRTUALDESK


def test_absolute_coordinates_cover_the_virtual_desktop():
    # 主螢幕 2560×1440（150% 縮放下的實體像素），左邊還有一台 1920 寬的螢幕
    virtual = (-1920, 0, 4480, 1440)
    x0, _ = mousemod.absolute(0, 0, virtual)  # 主螢幕的左上角在虛擬桌面的中間偏右
    assert x0 == round(1920 * 65535 / 4479)
    assert mousemod.absolute(-1920, 0, virtual) == (0, 0)
    assert mousemod.absolute(2559, 1439, virtual) == (65535, 65535)
    assert mousemod.primary_pixel(0.5, 0.5, (2560, 1440)) == (1280, 720)
    assert mousemod.primary_pixel(-1, 9, (2560, 1440)) == (0, 1439)


def test_windows_mouse_reads_metrics_per_monitor_and_sends_inputs():
    calls = []
    metrics = {0: 2560, 1: 1440, 76: -1920, 77: 0, 78: 4480, 79: 1440}

    def send(n, arr, size):
        calls.append([(arr[i].mi.dx, arr[i].mi.dy, arr[i].mi.dwFlags) for i in range(n)])
        assert size == ctypes.sizeof(win32.INPUT)
        return n

    plat = object.__new__(win32.WindowsPlatform)
    ctx = []
    plat.api = SimpleNamespace(user32=SimpleNamespace(GetSystemMetrics=lambda i: metrics[i], SendInput=send),
                               set_thread_dpi_context=lambda c: (ctx.append(c), 0x11)[1])
    m = mousemod.WindowsMouse(plat)
    m.move(0.0, 0.0)
    m.click("left")
    m.scroll(0)  # 0 格：不送
    assert ctx and ctx[0] == win32.DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2  # 用實體像素讀螢幕大小
    assert calls[0][0][:2] == mousemod.absolute(0, 0, (-1920, 0, 4480, 1440))
    assert [c[0][2] for c in calls[1:]] == [mousemod.MOUSEEVENTF_LEFTDOWN, mousemod.MOUSEEVENTF_LEFTUP]


def test_windows_mouse_reports_blocked_input():
    plat = object.__new__(win32.WindowsPlatform)
    plat.api = SimpleNamespace(user32=SimpleNamespace(SendInput=lambda n, arr, size: 0), set_thread_dpi_context=None)
    with pytest.raises(mousemod.PlatformError):
        mousemod.WindowsMouse(plat).button("left", True)
