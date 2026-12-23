"""上滑叫出選單（擁有者：「練習場有上滑 ✓，但選單沒出來」「關掉練習場之後上滑還是叫不出來」）。

- 工具列導覽（捏）不能吃掉滑動：比較像真人、拇指會往食指靠的上滑（``realistic.drift_swipe_set``），導覽開著跟關著一樣常叫出選單；
  只有故意的捏（停著捏住）才導覽（``gestures/navgate.py``），而 1d8b786 的「導覽完把手移開不算滑動」照舊。
- 觸發了卻沒執行的手勢說原因（記一行 INFO、紀錄看得到、收成一條時那一條閃黃光）：練習場、設定開著、手勢鎖、
  這隻手正在導覽、還在冷卻。
- 設定畫面開著時手勢只顯示、不執行（設定自己的「試試」照舊）；收起來、關掉就恢復。
- 已經開著再叫一次：網頁收到 ``already``（球閃一下、紀錄說「選單已經開著」）。
- 舊版（v0.2）留下來的設定檔照樣把上滑綁到叫出選單。
- Windows：擺視窗時把縮到工作列的放回來、放到最上層那一層的最上面（不搶焦點）。

全部用合成的手、DryRunPlatform：不碰真的鏡頭、不動真的視窗。
"""

from __future__ import annotations

import logging
from dataclasses import replace

import pytest

from gesture_toy import config as configmod
from gesture_toy.gestures.library import realistic
from gesture_toy.gestures.navgate import PinchGate
from gesture_toy.gestures.navigator import HandSample
from gesture_toy.gestures.synthetic import frames2, library_frames
from gesture_toy.runtime import SKIP_WHY, Runtime

from conftest import PORT, TOKEN, wait_for

R = "right"


def make(tmp_path, platform, cfg=None, nav: bool = True) -> Runtime:
    cfg = cfg or configmod.load(configmod.CONFIG_DIR / "actions.example.toml")
    if not nav:
        cfg = replace(cfg, navigation=replace(cfg.navigation, enabled=False))
    return Runtime(cfg, platform, token=TOKEN, port=PORT, home=tmp_path, gestures_dir=tmp_path / "gestures")


def capture(r: Runtime) -> list[dict]:
    got: list[dict] = []
    real = r.hub.publish
    r.hub.publish = lambda ev: (got.append(ev), real(ev))[1]
    return got


def ran(r: Runtime) -> list[str]:
    """攔下真的要執行的動作（不真的跑）；背景工作改成當場做（不用等執行緒）。"""
    out: list[str] = []
    r.run_action = lambda aid, source="ui", fire_id=None: out.append(aid)
    r.executor.submit = lambda fn, *a, **k: fn(*a, **k)
    return out


def feed(r: Runtime, seq, t0: float = 0.0) -> float:
    for t, hs in seq:
        r._on_frame(t + t0, hs)
    last = seq[-1][0] + t0
    for i in range(30):  # 收尾：手不見 1 秒
        r._on_frame(last + (i + 1) / 30, [])
    return last + 2.0


def play_swipes(r: Runtime, swipes, visible: bool) -> tuple[int, list[dict]]:
    """一次一次滑，每一次之前把啟動器擺回「收起來／開著」。回 (幾次真的執行了 ui.show, 送給網頁的導覽事件)。"""
    actions = ran(r)
    got = capture(r)
    shown, t0 = 0, 0.0
    for _s, frames in swipes:
        r.ui_visible = visible
        before = len(actions)
        t0 = feed(r, library_frames(frames), t0)
        shown += "ui.show" in actions[before:]
    return shown, [e for e in got if e["type"] == "nav"]


# ---------------------------------------------------------------- 導覽不能吃掉上滑

N = 60


@pytest.fixture(scope="module")
def drift_swipes():
    return realistic.drift_swipe_set("up", N, seed=5)


@pytest.mark.parametrize("visible", [False, True], ids=["collapsed", "expanded"])
def test_swipe_up_with_thumb_drift_summons_as_often_with_navigation_on(tmp_path, platform, drift_swipes, visible):
    """拇指往食指靠的上滑：導覽開著跟關著一樣常叫出選單，而且導覽一個「真的操作」都沒送（不會選、不會進入）。
    修之前同一份資料：導覽關著 55/60，開著只剩 51/60（收起來、開著都是），開著時還送了 7 個選／進入——
    那幾格捏被當成一次導覽：放開後 0.3 秒內「剛操作過」把上滑吃掉，或者「進入」把武裝作廢。"""
    off, _ = play_swipes(make(tmp_path / "off", platform, nav=False), drift_swipes, visible)
    on, navs = play_swipes(make(tmp_path / "on", platform), drift_swipes, visible)
    assert off >= int(0.85 * N)
    assert on >= off
    assert not [e for e in navs if e["op"] in ("move", "page", "activate", "summon")]


def test_plain_realistic_swipes_still_summon(tmp_path, platform):
    shown, navs = play_swipes(make(tmp_path, platform), realistic.swipe_set("up", 30, seed=1), visible=False)
    assert shown >= 26 and not navs


def _blip_swipe():
    """一次慢一點的上滑（0.7 秒、1.6 個手掌），起步時拇指碰到食指（約 0.3 秒）又分開。
    修之前：收起來時那幾格變成一次導覽，放開後「剛操作過」把上滑吃掉（start、end，沒叫出來）；
    開著時那幾格變成「點一下＝進入」（start、activate、end）還把武裝作廢。"""
    s = realistic.Swipe("up", size=0.16, start=(0.5, 0.66), distance=1.6, duration=0.7, hold=0.8, after="stop")
    a, _b = realistic.stroke_span(s)
    return realistic.thumb_drift(realistic.swipe_frames(s, seed=3), a + 0.07, a + 0.42, closest=0.12)


@pytest.mark.parametrize("visible", [False, True], ids=["collapsed", "expanded"])
def test_a_pinch_blip_as_the_swipe_starts_neither_navigates_nor_eats_the_swipe(tmp_path, platform, visible):
    r = make(tmp_path, platform)
    shown, navs = play_swipes(r, [(None, _blip_swipe())], visible)
    assert shown == 1 and not navs
    assert not r.navigator.busy(R, r.engine.t)


# ---------------------------------------------------------------- 故意的捏照樣導覽

MINI = """
[[actions]]
id = "play"
type = "hotkey"
label = "播放"
keys = ["playpause"]

[gestures.bindings]
"motion.swipe_up" = "ui.show"
"motion.swipe_left" = "play"
"motion.swipe_right" = "play"
"""


def mini(tmp_path, platform) -> Runtime:
    return make(tmp_path, platform, configmod.parse(MINI))


def nav_ops(got, hand=R):
    return [e["op"] for e in got if e["type"] == "nav" and e["hand"] == hand]


def test_a_quick_still_snap_still_enters(tmp_path, platform):
    """停著捏一下就放開（比試用期還短）：扣著的事件放開時一起送出去，照樣「進入」，不會變慢、不會不見。"""
    r = mini(tmp_path, platform)
    got = capture(r)
    feed(r, frames2([(0.6, {R: ((0.6, 0.5), None, "open")}), (0.2, {R: ((0.6, 0.5), None, "pinch")}),
                     (0.3, {R: ((0.6, 0.5), None, "open")})]))
    ops = nav_ops(got)
    assert ops[0] == "start" and "activate" in ops and ops[-1] == "end"
    assert [e["how"] for e in got if e["type"] == "nav" and e["op"] == "activate"] == ["snap"]  # navigator.is_snap


def test_a_still_pinch_then_drag_navigates_and_the_drag_is_not_a_swipe(tmp_path, platform):
    r = mini(tmp_path, platform)
    actions = ran(r)
    got = capture(r)
    feed(r, frames2([(0.7, {R: ((0.6, 0.6), None, "open")}), (0.3, {R: ((0.6, 0.6), None, "pinch")}),
                     (0.25, {R: ((0.6, 0.6), (0.6, 0.35), "pinch")}), (0.3, {R: ((0.6, 0.35), None, "pinch")}),
                     (0.3, {R: ((0.6, 0.35), None, "open")})]))
    ops = nav_ops(got)
    assert "move" in ops and "activate" not in ops  # 捏著選過再放開：只是結束（只有快速捏一下會進入）
    assert not actions  # 捏著往上拉是在選，不是上滑


def test_a_pinch_that_starts_while_the_hand_is_moving_is_not_navigation(tmp_path, platform):
    r = mini(tmp_path, platform)
    got = capture(r)
    feed(r, frames2([(0.6, {R: ((0.6, 0.7), None, "open")}), (0.3, {R: ((0.6, 0.7), (0.6, 0.45), "open")}),
                     (0.3, {R: ((0.6, 0.45), (0.6, 0.2), "pinch")}), (0.3, {R: ((0.6, 0.2), None, "open")})]))
    assert not nav_ops(got)


def test_a_pinch_that_did_nothing_does_not_eat_the_next_swipe(tmp_path, platform):
    """收起來時停著捏一下又放開（沒展開、沒選）：放開後馬上上滑照樣叫出選單（以前「剛操作過」0.3 秒內一律不執行）。"""
    r = mini(tmp_path, platform)
    r.ui_visible = False
    actions = ran(r)
    got = capture(r)
    x = 0.6
    feed(r, frames2([(0.8, {R: ((x, 0.7), None, "open")}), (0.3, {R: ((x, 0.7), None, "pinch")}),
                     (0.1, {R: ((x, 0.7), None, "open")}), (0.2, {R: ((x, 0.7), (x, 0.3), "open")}),
                     (0.4, {R: ((x, 0.3), None, "open")})]))
    assert nav_ops(got)[0] == "start"  # 那一下捏是故意的（停著）
    assert actions == ["ui.show"]


@pytest.mark.parametrize("pause", [0.1, 0.5])
def test_navigating_then_moving_away_still_is_not_a_swipe(tmp_path, platform, pause):
    """1d8b786 的意思不變：捏住調一下、放開（快速捏一下才進入，所以這裡不進入）、把手移開（往上）＝什麼都沒執行。"""
    r = mini(tmp_path, platform)
    actions = ran(r)
    got = capture(r)
    feed(r, frames2([(0.7, {R: ((0.6, 0.6), None, "open")}), (0.25, {R: ((0.6, 0.6), None, "pinch")}),
                     (0.3, {R: ((0.6, 0.6), (0.6, 0.66), "pinch")}), (0.1, {R: ((0.6, 0.66), None, "pinch")}),
                     (pause, {R: ((0.6, 0.66), None, "open")}), (0.2, {R: ((0.6, 0.66), (0.6, 0.2), "open")}),
                     (0.5, {R: ((0.6, 0.2), None, "open")})]))
    ops = nav_ops(got)
    assert ops[0] == "start" and ops[-1] == "end" and "activate" not in ops
    assert not actions  # 捏住調過的那一次結束（end：held／drag）也把武裝作廢，移開不是上滑


def test_gate_rules_one_by_one():
    g = PinchGate()

    def smp(pinch):
        return HandSample(pinching=pinch, closing=pinch, point=(0.5, 0.5), palm=0.15, tip=(0.5, 0.4))

    def step(t, pinch, y=0.5):
        return g.update(t, {R: smp(pinch)}, {R: ((0.6, y), 0.15)})[R].pinching

    for i in range(5):
        step(i / 30, False)
    assert step(5 / 30, True) and g.pending(R)          # 停著開始捏：試用期
    assert step(6 / 30, True) and step(0.33, True) and g.settled(R)  # 過了 0.15 秒：故意的
    step(0.4, False)
    # 手在動的時候開始捏：到放開為止都不給導覽
    ys = [0.5 + 0.03 * i for i in range(6)]
    for i, y in enumerate(ys[:-1]):
        step(1.0 + i / 30, False, y)
    assert not step(1.0 + 5 / 30, True, ys[-1]) and g.spoiled_now == {R: "moving"}
    assert not step(1.3, True, ys[-1]) and not g.pending(R)
    step(1.4, False, ys[-1])
    # 剛觸發過手勢：0.5 秒內開始的捏不算
    g.fired(R, 2.0)
    for i in range(4):
        step(2.0 + i / 30, False)
    assert not step(2.2, True) and g.spoiled_now == {R: "after_fire"}


# ---------------------------------------------------------------- 沒執行的要說為什麼

def test_suppressed_gestures_say_why_in_the_log_and_the_feed(tmp_path, platform, caplog):
    r = mini(tmp_path, platform)
    actions = ran(r)
    got = capture(r)
    caplog.set_level(logging.INFO, logger="gesture_toy.runtime")
    r.locked = True
    r.handle_gesture("motion.swipe_left", "gesture", hand="right")
    assert not actions
    ev = [e for e in got if e["type"] == "gesture"][-1]
    assert ev["suppressed"] == "lock" and ev["why"] == SKIP_WHY["lock"] and ev["locked"]
    assert "右手向左滑被略過：暫停手勢中" in caplog.text
    r.locked = False
    r.handle_gesture("motion.swipe_left", "gesture", hand="right", skip="nav")
    assert "右手向左滑被略過：這隻手正在操作工具列" in caplog.text
    assert [e for e in got if e["type"] == "gesture"][-1]["why"] == SKIP_WHY["nav"]
    r.handle_gesture("motion.swipe_left", "gesture", hand="right")
    assert wait_for(lambda: actions == ["play"])
    assert [e for e in got if e["type"] == "gesture"][-1]["suppressed"] is None


def test_a_hand_that_is_navigating_logs_why_its_gesture_did_not_run(tmp_path, platform, caplog):
    """捏住往下選（導覽真的拿走了這隻手），這時候這隻手觸發的手勢不執行，而且說為什麼；另一隻手照常。"""
    from gesture_toy.gestures.library.frame import GestureEvent

    r = mini(tmp_path, platform)
    actions = ran(r)
    got = capture(r)
    caplog.set_level(logging.INFO, logger="gesture_toy.runtime")
    feed_frames = frames2([(0.7, {R: ((0.7, 0.4), None, "open")}), (0.25, {R: ((0.7, 0.4), None, "pinch")}),
                           (0.3, {R: ((0.7, 0.4), (0.7, 0.5), "pinch")})])
    for t, hs in feed_frames:
        r._on_frame(t, hs)
    assert "move" in nav_ops(got)
    real = r.engine.update
    t = feed_frames[-1][0] + 1 / 30
    for hand in (R, "left"):
        r.engine.update = lambda frame, h=hand: [*real(frame), GestureEvent("motion.swipe_left", h, 0.9, "fire", {}, frame.t)]
        r._on_frame(t, feed_frames[-1][1])
        t += 1 / 30
    r.engine.update = real
    g = [e for e in got if e["type"] == "gesture"]
    assert [(e["hand"], e["suppressed"]) for e in g] == [(R, "nav"), ("left", None)]
    assert "右手向左滑被略過：這隻手正在操作工具列" in caplog.text
    assert actions == ["play"]  # 只有另一隻手的


# ---------------------------------------------------------------- 練習場、設定：開著（看得到）時只顯示

@pytest.mark.parametrize("panel", ["practice", "settings"])
def test_panels_hold_gestures_only_while_they_are_on_screen(tmp_path, platform, caplog, panel):
    r = mini(tmp_path, platform)
    actions = ran(r)
    got = capture(r)
    caplog.set_level(logging.INFO, logger="gesture_toy.runtime")
    r.set_panel(panel)
    r.handle_gesture("motion.swipe_left", "gesture", hand="right")
    assert not actions and [e for e in got if e["type"] == "gesture"][-1]["suppressed"] == panel
    assert SKIP_WHY[panel] in caplog.text
    # 快捷鍵把啟動器收起來了（畫面還開著）：收起來的畫面不擋手勢，上滑叫得回來
    r.ui_hide("hotkey")
    r.handle_gesture("motion.swipe_up", "gesture", hand="right")
    assert wait_for(lambda: actions == ["ui.show"])
    r.ui_show(source="gesture")
    r.handle_gesture("motion.swipe_left", "gesture", hand="right")
    assert actions == ["ui.show"]  # 叫回來又看得到那個畫面：又只顯示
    r.set_panel("none")  # ✕、Esc、返回到底：網頁一律送 panel = none
    r.handle_gesture("motion.swipe_left", "gesture", hand="right")
    assert wait_for(lambda: actions == ["ui.show", "play"])


def test_settings_try_button_still_runs_while_practice_simulate_does_not(tmp_path, platform):
    r = mini(tmp_path, platform)
    actions = ran(r)
    r.set_panel("settings")
    r.handle_gesture("motion.swipe_left", "simulate")  # 設定的「試試（不用開鏡頭）」：照舊會執行
    assert wait_for(lambda: actions == ["play"])
    r.set_panel("practice")
    r.handle_gesture("motion.swipe_left", "simulate")
    assert actions == ["play"]


def test_a_collapsed_practice_panel_evaluates_only_bound_gestures(tmp_path, platform):
    r = mini(tmp_path, platform)
    r.set_panel("practice")
    assert "pose.fist" in r.engine.enabled
    r.ui_hide("hotkey")
    assert "pose.fist" not in r.engine.enabled and "motion.swipe_up" in r.engine.enabled
    r.ui_show(source="hotkey")
    assert "pose.fist" in r.engine.enabled


def test_the_page_tells_the_server_which_panel_is_really_open():
    """練習場、設定只透過 core.syncPanel 告訴 server（一個接一個送、送的是送出那一刻真的開著的那個）；
    重新連上（頁面重新載入）時 server 記的跟頁面不一樣就更正——不然 server 以為練習場還開著，手勢一直不執行。"""
    from pathlib import Path

    web = Path(__file__).resolve().parent.parent / "gesture_toy" / "web"
    app = (web / "app.js").read_text(encoding="utf-8")
    assert "function syncPanel" in app and "syncPanel" in app.split("function applyState")[1].split("function handle")[0]
    for name in ("practice.js", "settings.js"):
        js = (web / name).read_text(encoding="utf-8")
        assert "'/api/ui/panel'" not in js and "core.syncPanel()" in js, name
    assert app.count("'/api/ui/panel'") == 1


# ---------------------------------------------------------------- 已經開著

class FakeShell:
    name = "webview"

    def __init__(self, mode="expanded"):
        self.mode = mode
        self.calls: list = []

    def is_visible(self):
        return self.mode == "expanded"

    def expand(self, source="ui", focus=True):
        self.calls.append(("expand", source))
        self.mode = "expanded"

    def focus(self, source="ui"):  # 擺好、網頁開始升起來之後才拿前景（shell/webview.py）
        self.calls.append(("focus", source))

    def collapse(self, source="ui"):
        self.calls.append(("collapse", source))
        self.mode = "strip"

    def public(self):
        return {"name": self.name, "mode": self.mode, "dock": "edge"}


def test_summoning_an_open_launcher_says_so(tmp_path, platform, caplog):
    r = mini(tmp_path, platform)
    r.shell = FakeShell("strip")
    got = capture(r)
    caplog.set_level(logging.INFO, logger="gesture_toy.runtime")
    r.ui_show(source="gesture")
    first = [e for e in got if e["type"] == "ui"][-1]
    assert first["op"] == "show" and "already" not in first
    assert r.shell.calls == [("expand", "gesture"), ("focus", "gesture")]
    r.ui_show(source="gesture")
    again = [e for e in got if e["type"] == "ui"][-1]
    assert again["already"] is True and "選單已經開著" in caplog.text
    assert r.shell.calls[-2:] == [("expand", "gesture"), ("focus", "gesture")]  # 還是再擺一次、拿前景（可能被別的最上層視窗蓋住）
    r.ui_show(menu="play", source="gesture")  # 打開一顆球：本來就看得到變化
    assert "already" not in [e for e in got if e["type"] == "ui"][-1]


def test_the_page_answers_an_already_open_summon():
    from pathlib import Path

    web = Path(__file__).resolve().parent.parent / "gesture_toy" / "web"
    app = (web / "app.js").read_text(encoding="utf-8")
    assert "ev.already" in app and "選單已經開著" in app
    assert "nudge()" in (web / "orbs.js").read_text(encoding="utf-8")
    # 收成一條時看不到紀錄：沒執行的手勢讓那一條閃黃光（滑鼠停上去看得到原因）
    assert "function flashStrip" in app and ".edge-strip.is-refused" in (web / "app.css").read_text(encoding="utf-8")


# ---------------------------------------------------------------- 舊版的設定檔

V02 = """
# GestureToy v0.2 時代的設定（舊名字、[gestures] 裡逐個寫的數字、沒有 sensitivity、沒有 [navigation]）
[app]
port = 8765
browser = "auto"
window = "sidebar"
summon_hotkey = ["ctrl", "alt", "space"]

[camera]
enabled = true
device = 0
mirror = true

[gestures]
arm_hold = 0.5
arm_window = 2.0
cooldown = 0.8
swipe_distance = 1.6
swipe_time = 0.45

[gestures.bindings]
swipe_up = "ui.show"
swipe_left = "desktop-prev"
swipe_right = "desktop-next"
both_palms = "ui.lock"

[[actions]]
id = "desktop-prev"
type = "hotkey"
label = "左邊的桌面"
keys = ["ctrl", "win", "left"]

[[actions]]
id = "desktop-next"
type = "hotkey"
label = "右邊的桌面"
keys = ["ctrl", "win", "right"]
"""


def test_a_v02_config_still_binds_swipe_up_to_the_menu(tmp_path, platform):
    cfg = configmod.parse(V02)
    assert cfg.bindings["motion.swipe_up"] == "ui.show" and cfg.bindings["two.both_open"] == "ui.lock"
    assert cfg.detector.sensitivity == "easy" and cfg.navigation.enabled  # 沒寫的＝現在的預設
    # 舊的逐個數字蓋過 easy 的「快的一下」，但「完整的一筆」照 easy：比較像真人的上滑一樣滑得成
    assert (cfg.detector.swipe_distance, cfg.detector.arm_window, cfg.detector.stroke_distance) == (1.6, 2.0, 1.15)
    r = make(tmp_path, platform, cfg)
    assert "motion.swipe_up" in r.engine.enabled
    shown, _ = play_swipes(r, realistic.swipe_set("up", 20, seed=2), visible=False)
    assert shown >= 17


# ---------------------------------------------------------------- Windows：縮小的、被蓋住的視窗

def test_placing_the_window_restores_a_minimized_one_and_raises_it_without_focus():
    from types import SimpleNamespace

    from gesture_toy.platform import win32
    from gesture_toy.platform.browsers import Rect

    calls: list = []

    class User32:
        def __init__(self, iconic):
            self.iconic = iconic

        def IsIconic(self, hwnd):
            return self.iconic

        def ShowWindow(self, hwnd, cmd):
            calls.append(("show", cmd))

        def SetWindowPos(self, hwnd, after, x, y, w, h, flags):
            calls.append(("pos", after, (x, y, w, h), flags))

    p = object.__new__(win32.WindowsPlatform)
    p.find_window = lambda title: 42
    for iconic in (True, False):
        calls.clear()
        p.api = SimpleNamespace(user32=User32(iconic), set_thread_dpi_context=None)
        assert p.place_window("t", Rect(10, 20, 110, 220))
        pos = calls[-1]
        assert pos[1] == win32.HWND_TOPMOST and pos[2] == (10, 20, 100, 200)
        assert pos[3] & win32.SWP_NOACTIVATE and not pos[3] & win32.SWP_NOZORDER
        assert (("show", win32.SW_SHOWNOACTIVATE) in calls) is iconic  # 縮小的放回來、不搶焦點


def test_a_swipe_that_lands_in_its_cooldown_says_so(tmp_path, platform, caplog):
    r = make(tmp_path, platform, configmod.parse(MINI + '\n[gestures.params]\n"motion.swipe_up" = { cooldown = 4.0 }\n'))
    actions = ran(r)
    got = capture(r)
    caplog.set_level(logging.INFO, logger="gesture_toy.runtime")
    up = [(0.9, {R: ((0.6, 0.7), None, "open")}), (0.2, {R: ((0.6, 0.7), (0.6, 0.35), "open")}),
          (0.3, {R: ((0.6, 0.35), None, "open")}), (0.4, {})]
    feed(r, frames2(up + up))
    assert actions == ["ui.show"]
    g = [e for e in got if e["type"] == "gesture"]
    assert [e["suppressed"] for e in g] == [None, "cooldown"]
    assert "向上滑被略過：剛觸發過，還在冷卻" in caplog.text
