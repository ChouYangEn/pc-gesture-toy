"""側邊欄視窗：位置怎麼算、瀏覽器參數、Win32 的呼叫順序（用假的 user32 在 Linux 上跑）、runtime 什麼時候貼齊。

真的螢幕、真的 DPI 縮放、Edge／Chrome 的最小視窗寬度只能在 Windows 上看（README「已知限制」）。
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import replace
from types import SimpleNamespace

import pytest

from gesture_toy.config import ConfigError, parse
from gesture_toy.platform import DryRunPlatform
from gesture_toy.platform import browsers, win32
from gesture_toy.platform.browsers import Rect
from gesture_toy.runtime import WINDOW_TITLE, Runtime

from conftest import TOKEN

URL = "http://127.0.0.1:8765/?token=t"


# ---------------------------------------------------------------- 純計算

def test_sidebar_rect_hugs_the_right_edge_of_the_work_area():
    work = Rect(0, 0, 1920, 1040)  # 1080p，工作列 40px 在下面
    assert browsers.sidebar_rect(work, 440) == Rect(1480, 0, 1920, 1040)
    # 工作列在左邊或上面：工作區不從 0 開始
    assert browsers.sidebar_rect(Rect(60, 48, 1920, 1080), 440) == Rect(1480, 48, 1920, 1080)
    assert browsers.sidebar_rect(Rect(0, 0, 400, 700), 440).width == 400  # 不會比螢幕寬


@pytest.mark.parametrize("dpi,width_px,dips", [
    (96, 440, Rect(1480, 0, 1920, 1040)),        # 100%
    (120, 550, Rect(1096, 0, 1536, 824)),        # 125%：1920×1030 實體 → 1536×824 DIP
    (144, 660, Rect(1267, 0, 1707, 933)),        # 150%：2560×1400 實體
])
def test_dpi_scaling(dpi, width_px, dips):
    work = {96: Rect(0, 0, 1920, 1040), 120: Rect(0, 0, 1920, 1030), 144: Rect(0, 0, 2560, 1400)}[dpi]
    assert browsers.scale(440, dpi) == width_px
    got = browsers.to_dips(browsers.sidebar_rect(work, browsers.scale(440, dpi)), dpi)
    assert got == dips and got.width == 440


def test_invisible_frame_is_added_back():
    # Windows 10／11：左右下各 7px 看不見的縮放邊框，上面沒有
    outer, visible = Rect(93, 100, 607, 707), Rect(100, 100, 600, 700)
    target = Rect(1480, 0, 1920, 1040)
    assert browsers.with_invisible_frame(target, outer, visible) == Rect(1473, 0, 1927, 1047)
    assert browsers.with_invisible_frame(target, target, target) == target


def test_flush_right_keeps_a_wider_window_on_screen():
    work = Rect(0, 0, 1920, 1040)
    assert browsers.flush_right(Rect(1480, 0, 2000, 1040), work) == Rect(1400, 0, 1920, 1040)


@pytest.mark.parametrize("window,expected", [
    ("sidebar", ["--window-position=1480,0", "--window-size=440,1040"]),
    ("app", ["--window-size=1280,820"]),
    ("fullscreen", ["--window-size=1280,820", "--start-fullscreen"]),
])
def test_launcher_argv(window, expected):
    argv = browsers.launcher_argv("msedge.exe", URL, profile_dir="C:/work/p", window=window,
                                  sidebar=Rect(1480, 0, 1920, 1040))
    assert argv[:5] == ["msedge.exe", f"--app={URL}", "--user-data-dir=C:/work/p",
                        "--no-first-run", "--no-default-browser-check"]
    assert argv[5:] == expected


def test_sidebar_without_a_work_area_falls_back_to_the_app_size():
    argv = browsers.launcher_argv("msedge.exe", URL, profile_dir="p", window="sidebar", sidebar=None)
    assert argv[-1] == "--window-size=1280,820"


# ---------------------------------------------------------------- 設定

def test_sidebar_and_orbs_are_the_defaults():
    cfg = parse("")
    assert (cfg.app.window, cfg.app.layout, cfg.app.sidebar_width) == ("sidebar", "orbs", 440)
    assert cfg.public()["layout"] == "orbs" and cfg.public()["window"] == "sidebar"


def test_old_window_modes_and_grid_still_load():
    cfg = parse('[app]\nwindow = "app"\nlayout = "grid"\nsidebar_width = 520\n')
    assert (cfg.app.window, cfg.app.layout, cfg.app.sidebar_width) == ("app", "grid", 520)
    assert parse('[app]\nwindow = "fullscreen"\n').app.window == "fullscreen"


def test_window_layout_and_width_are_checked():
    with pytest.raises(ConfigError) as exc:
        parse('[app]\nwindow = "side"\nlayout = "orb"\nsidebar_width = 100\n')
    text = "\n".join(exc.value.problems)
    assert "sidebar | app | fullscreen" in text and "'sidebar'" in text
    assert "orbs | grid" in text and "'orbs'" in text
    assert "sidebar_width" in text and "320" in text


# ---------------------------------------------------------------- Win32（假的 user32）

class FakeWin:
    """一個「看得見的那塊」四周有隱形邊框的視窗；可以設最小寬度模擬瀏覽器不肯縮。"""

    INSET = (7, 0, 7, 7)  # 左、上、右、下

    def __init__(self, work=(0, 0, 2560, 1400), dpi=144, min_width=0, zoomed=False, aware=True):
        self.work, self.dpi, self.min_width, self.zoomed = work, dpi, min_width, zoomed
        self.outer = [93, 100, 1007, 907]
        self.calls: list[tuple] = []
        self.thread_ctx = 0x11
        user32 = SimpleNamespace(
            SystemParametersInfoW=self.spi, MonitorFromPoint=lambda pt, flag: 0x99,
            GetWindowRect=self.get_rect, SetWindowPos=self.set_pos, IsZoomed=lambda h: self.zoomed,
            ShowWindow=lambda h, cmd: self.calls.append(("show", cmd)),
        )
        self.api = SimpleNamespace(
            w=wintypes, user32=user32,
            set_thread_dpi_context=self.set_ctx if aware else None,
            get_dpi_for_monitor=self.get_dpi, dwm_get_window_attribute=self.dwm,
        )

    def set_ctx(self, ctx):
        old, self.thread_ctx = self.thread_ctx, ctx
        self.calls.append(("dpi_context", ctx))
        return old

    def spi(self, action, param, pv, ini):
        assert action == win32.SPI_GETWORKAREA
        r = pv._obj
        r.left, r.top, r.right, r.bottom = self.work
        return 1

    def get_dpi(self, hmon, kind, x, y):
        x._obj.value = y._obj.value = self.dpi
        return 0

    def get_rect(self, hwnd, pr):
        r = pr._obj
        r.left, r.top, r.right, r.bottom = self.outer
        return 1

    def dwm(self, hwnd, attr, pv, size):
        assert attr == win32.DWMWA_EXTENDED_FRAME_BOUNDS and size == ctypes.sizeof(wintypes.RECT)
        r = pv._obj
        l, t, rr, b = self.INSET
        r.left, r.top, r.right, r.bottom = (self.outer[0] + l, self.outer[1] + t,
                                            self.outer[2] - rr, self.outer[3] - b)
        return 0

    def set_pos(self, hwnd, after, x, y, w, h, flags):
        self.calls.append(("pos", x, y, w, h, flags))
        if flags & win32.SWP_NOSIZE:
            w, h = self.outer[2] - self.outer[0], self.outer[3] - self.outer[1]
        visible_w = w - self.INSET[0] - self.INSET[2]
        if visible_w < self.min_width:  # 瀏覽器：不准比這更窄，往右長
            w += self.min_width - visible_w
        self.outer = [x, y, x + w, y + h]
        return 1


def windows_platform(fake, monkeypatch):
    plat = object.__new__(win32.WindowsPlatform)
    plat.api = fake.api
    monkeypatch.setattr(plat, "find_window", lambda title: 0x1234 if title == WINDOW_TITLE else None)
    return plat


def test_dock_window_places_the_visible_frame_flush_right(monkeypatch):
    fake = FakeWin()
    plat = windows_platform(fake, monkeypatch)
    assert plat.dock_window(WINDOW_TITLE, 440) is True
    flags = win32.SWP_NOZORDER | win32.SWP_NOACTIVATE
    # 150%：440 DIP＝660 px；看得見的那塊 (1900,0)-(2560,1400)，再把隱形邊框加回去
    assert ("pos", 1893, 0, 674, 1407, flags) in fake.calls
    assert len([c for c in fake.calls if c[0] == "pos"]) == 1
    assert fake.thread_ctx == 0x11  # 執行緒的 DPI 設定有還原
    assert fake.calls[0] == ("dpi_context", win32.DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)


def test_dock_window_shifts_left_when_the_browser_refuses_to_be_narrow(monkeypatch):
    fake = FakeWin(dpi=96, work=(0, 0, 1920, 1040), min_width=500)
    plat = windows_platform(fake, monkeypatch)
    plat.dock_window(WINDOW_TITLE, 440)
    moves = [c for c in fake.calls if c[0] == "pos"]
    assert len(moves) == 2 and moves[1][5] & win32.SWP_NOSIZE
    assert fake.outer[2] - FakeWin.INSET[2] == 1920  # 右邊還是貼齊螢幕
    assert fake.outer[0] + FakeWin.INSET[0] == 1420  # 寬 500，往左挪


def test_dock_window_restores_a_maximized_window_first(monkeypatch):
    fake = FakeWin(zoomed=True)
    windows_platform(fake, monkeypatch).dock_window(WINDOW_TITLE, 440)
    kinds = [c[0] for c in fake.calls]
    assert kinds.index("show") < kinds.index("pos")


def test_dock_window_on_old_windows_uses_logical_pixels(monkeypatch):
    # 沒有 SetThreadDpiAwarenessContext：座標已經是 96 dpi 的假像素，不再乘 DPI、也不拿 DWM 的實體像素來扣
    fake = FakeWin(work=(0, 0, 1707, 933), dpi=144, aware=False)
    windows_platform(fake, monkeypatch).dock_window(WINDOW_TITLE, 440)
    pos = [c for c in fake.calls if c[0] == "pos"][0]
    assert pos[1:5] == (1267, 0, 440, 933)


def test_dock_window_without_the_window_does_nothing(monkeypatch):
    fake = FakeWin()
    plat = windows_platform(fake, monkeypatch)
    assert plat.dock_window("something else", 440) is False
    assert fake.calls == []


def test_launch_browser_passes_the_sidebar_geometry(monkeypatch, tmp_path):
    fake = FakeWin()
    plat = windows_platform(fake, monkeypatch)
    monkeypatch.setattr(browsers, "find_browser", lambda b, env=None: "C:/fake/msedge.exe")
    seen = {}
    monkeypatch.setattr(win32.subprocess, "Popen", lambda argv, **kw: seen.update(argv=argv, **kw))
    used = plat.launch_browser(URL, browser="auto", window="sidebar", profile_dir=str(tmp_path / "p"))
    assert used == "msedge.exe" and seen["shell"] is False
    assert "--window-position=1267,0" in seen["argv"] and "--window-size=440,933" in seen["argv"]


# ---------------------------------------------------------------- runtime：什麼時候貼齊

class WindowsLikePlatform(DryRunPlatform):
    """dry-run，但假裝可以控制視窗（像 Windows）。"""

    supports_windows = True

    def __init__(self, browser_used="msedge.exe", window_exists=True):
        super().__init__()
        self.browser_used, self.window_exists = browser_used, window_exists

    def launch_browser(self, url, **kw):
        super().launch_browser(url, **kw)
        return self.browser_used

    def focus_window(self, title):
        super().focus_window(title)
        return self.window_exists


def make_runtime(example_config, tmp_path, plat, **app):
    cfg = replace(example_config, app=replace(example_config.app, **app))
    return Runtime(cfg, plat, token=TOKEN, port=8765, home=tmp_path)


def test_opening_the_sidebar_docks_it(example_config, tmp_path):
    plat = WindowsLikePlatform()
    rt = make_runtime(example_config, tmp_path, plat, window="sidebar", sidebar_width=480)
    rt.open_window()
    assert rt._dock_when_ready(wait=1, step=0.01)
    assert ("dock", WINDOW_TITLE, 480) in plat.calls
    plat.calls.clear()
    rt.ui_show(source="hotkey")  # 叫出來的時候也重新貼齊
    assert ("dock", WINDOW_TITLE, 480) in plat.calls
    rt.shutdown()


def test_a_normal_browser_tab_is_never_moved(example_config, tmp_path):
    """沒有 Edge／Chrome、退回成預設瀏覽器的一般分頁：那是你平常的瀏覽器，絕對不搬。"""
    plat = WindowsLikePlatform(browser_used="default")
    rt = make_runtime(example_config, tmp_path, plat, window="sidebar")
    rt.open_window()
    rt.ui_show(source="hotkey")
    assert not any(c[0] == "dock" for c in plat.calls)
    rt.shutdown()


@pytest.mark.parametrize("window", ["app", "fullscreen"])
def test_other_window_modes_are_not_docked(example_config, tmp_path, window):
    plat = WindowsLikePlatform()
    rt = make_runtime(example_config, tmp_path, plat, window=window)
    rt.open_window()
    rt.ui_show(source="hotkey")
    assert not any(c[0] == "dock" for c in plat.calls)
    assert ("launch_browser", "auto", window, "browser-profile") in plat.calls
    rt.shutdown()


def test_dock_gives_up_quietly_when_the_window_never_appears(example_config, tmp_path):
    class NoWindow(WindowsLikePlatform):
        def dock_window(self, title, width):
            self._record("dock-try", title)
            return False

    plat = NoWindow()
    rt = make_runtime(example_config, tmp_path, plat)
    assert rt._dock_when_ready(wait=0.05, step=0.01) is False
    assert sum(1 for c in plat.calls if c[0] == "dock-try") >= 2
    rt.shutdown()


# ---------------------------------------------------------------- v0.4.0 P4：一個指示、那條光、暫停、收起是最後一格、open_at、idle_collapse
# 設計：docs/plans/v040-experience.md 3.7、6.3、6.4、§11 P4；settings-redesign.md §7、§11.2。
# 純函式（nav.js 的 window.GTIndicator）用 node 在一個假的 window 裡跑（沒有 node 就 skip）；真的點一遍、量延遲（A14、A15）
# 是 tests/e2e/e2e.cjs 的「P4」那一段。

import json  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
from pathlib import Path  # noqa: E402

from gesture_toy import indicator  # noqa: E402
from gesture_toy.gestures.detector import MISS_REASONS  # noqa: E402
from gesture_toy.platform import overlay  # noqa: E402

WEB = Path(__file__).resolve().parent.parent / "gesture_toy" / "web"
NAV_JS = WEB / "nav.js"

PRESENCE_CASES = [
    {"state": "off", "mode": "", "edge": ""},
    {"state": "engaged", "mode": "nav", "edge": ""},
    {"state": "engaged", "mode": "mouse", "edge": ""},
    {"state": "engaged", "mode": "scroll", "edge": ""},
    {"state": "engaged", "mode": "", "edge": ""},
    {"state": "engaged", "mode": "mouse", "edge": "left"},
    {"state": "engaged", "mode": "nav", "edge": "bottom"},
    {"state": "paused", "mode": "mouse", "edge": ""},
    {"state": "paused", "mode": "", "edge": "top"},
]

HARNESS = r"""
const vm = require('vm');
const fs = require('fs');
const ctx = { window: {}, console, setTimeout, clearTimeout };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), ctx);
const I = ctx.window.GTIndicator;
const cases = JSON.parse(process.argv[2]);
const out = { presence: [], locked: [], fallback: {}, pick: {}, strip: {}, parts: ctx.window.GTParts.map((p) => p.name),
  miss: I.MISS_SAY, why: I.WHY_TEXT, hand: I.HAND_SOURCES };
for (const p of cases) {
  out.presence.push(I.of({ presence: p }, false));
  out.locked.push(I.of({ presence: p, locked: true }, false));
}
out.fallback = {
  airMoving: I.of({ presence: { state: 'off' }, air: { active: true, paused: false } }, false),
  airPaused: I.of({ presence: { state: 'off' }, air: { active: true, paused: true } }, false),
  navPinch: I.of({ presence: { state: 'off' } }, true),
  nothing: I.of({}, false),
  presenceWins: I.of({ presence: { state: 'paused', mode: 'nav' }, air: { active: true } }, true),
};
const ids = ['desktop', 'media', 'tools', 'web', 'snip'];
const P = (mode, extra) => I.pickOpenAt(mode, Object.assign({ ids, last: 'web', playing: false, media: ['media'], hand: true }, extra || {}));
out.pick = {
  smartPlayingHand: P('smart', { playing: true }),
  smartPlayingMouse: P('smart', { playing: true, hand: false }),
  smartPlayingNoMediaOrb: P('smart', { playing: true, media: [] }),
  smartIdle: P('smart'),
  smartNoLast: P('smart', { last: '' }),
  smartGoneLast: P('smart', { last: 'deleted' }),
  last: P('last', { playing: true }),
  top: P('top', { playing: true }),
  status: P('status'),
  empty: I.pickOpenAt('smart', { ids: [] }),
};
out.strip = {
  off: I.stripOf({ vs: 'off', progress: 0, hand: false }),
  watching: I.stripOf({ vs: 'watching', progress: 0, hand: true }),
  arming: I.stripOf({ vs: 'arming', progress: 0.43, hand: true }),
  armed: I.stripOf({ vs: 'armed', progress: 0.8, hand: true }),
  over: I.stripOf({ vs: 'arming', progress: 7, hand: true }),
  fired: I.stripOf({ vs: 'fired', progress: 1, hand: false }),
};
const cfg = (n, keys) => ({ camera: { num_hands: n }, gestures: { both_hold: 1.2 }, hotkeys: keys ? { 'ui.lock': keys } : {} });
out.pauseHow = {
  twoResume: I.pauseHow(cfg(2), true), twoPause: I.pauseHow(cfg(2), false), oneResume: I.pauseHow(cfg(1), true),
  oneKeys: I.pauseHow(cfg(1, ['Ctrl', 'Alt', 'P']), true), twoKeys: I.pauseHow(cfg(2, ['Ctrl', 'Alt', 'P']), false), none: I.pauseHow(null, true),
};
out.system = {
  fromEvent: ['session', 'secure', 'game', ''].map((code) => I.systemPause({ session: 'active', fullscreen: 'none', paused: !!code, code })),
  fromState: [I.systemPause({ session: 'locked', fullscreen: 'none' }), I.systemPause({ session: 'active', fullscreen: 'game' }), I.systemPause(null)],
  ind: ['session', 'secure', 'game'].map((code) => I.of({ system: { paused: true, code }, locked: true, presence: { state: 'engaged', mode: 'mouse', edge: 'left' } }, false)),
  say: I.SYSTEM_SAY,
};
out.waiting = [I.camWaiting({ state: 'off', message: '鏡頭被別的程式用著' }), I.camWaiting({ state: 'off', message: '' }),
  I.camWaiting({ state: 'watching', message: 'x' }), I.camWaiting({ state: 'error', message: 'x' }), I.camWaiting(null)];
process.stdout.write(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def ind():
    node = shutil.which("node")
    if node is None:
        pytest.skip("沒有 node")
    r = subprocess.run([node, "-e", HARNESS, str(NAV_JS), json.dumps(PRESENCE_CASES)], capture_output=True, text=True,
                       encoding="utf-8", shell=False, check=False, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_one_palette_for_the_web_and_the_cursor_halo():
    """狀態球、那條光、橫幅（app.css 的 --ind-*）跟游標旁的光圈（P3，indicator.COLORS）是同一套顏色。"""
    css = (WEB / "app.css").read_text(encoding="utf-8")
    root = css[css.index(":root {"):css.index("}", css.index(":root {"))]
    web = dict(re.findall(r"--ind-(\w+):\s*(#[0-9a-fA-F]{6})", root))
    assert web == indicator.COLORS
    assert indicator.COLORS["engaged"] == "#22d3ee" and indicator.COLORS["paused"] == "#fbbf24"  # 青＝接手、琥珀＝暫停
    for state in ("off", "engaged", "paused"):
        assert f'[data-presence="{state}"] {{ --ind: var(--ind-{state}); }}' in css


def test_the_halo_hook_covers_every_overlay_state():
    assert set(indicator.HALO_COLOR) == set(overlay.STATES)
    assert indicator.rgb("engaged") == (0x22, 0xD3, 0xEE)
    assert indicator.rgb("dragging") == indicator.rgb("engaged") and indicator.rgb("warn") == indicator.rgb("paused")
    assert indicator.halo_state(None) is None and indicator.halo_state({"state": "off"}) is None
    assert indicator.halo_state({"state": "engaged", "edge": "nowhere"}) == "engaged"  # 不認得的邊＝沒有預警
    for case in PRESENCE_CASES:
        got = indicator.halo_state(case)
        assert got is None or got in overlay.STATES


def test_the_web_and_the_halo_say_the_same_thing_for_a_presence_event(ind):
    """一個 presence 事件（P1）：網頁的 GTIndicator.of() 跟光圈的 indicator.halo_state()／word() 說同一件事。"""
    for case, web, web_locked in zip(PRESENCE_CASES, ind["presence"], ind["locked"]):
        assert web["state"] == case["state"]
        assert web["mode"] == ("" if case["state"] == "off" else case["mode"])
        expect = None if web["state"] == "off" else "warn" if web["edge"] and web["state"] == "engaged" else web["state"]
        assert indicator.halo_state(case) == expect, case
        assert indicator.word(case) == web["word"], case
        # 暫停全部手勢：不管手在做什麼，都是暫停（手回來也不會自己繼續）
        assert web_locked["state"] == "paused" and web_locked["locked"] and web_locked["edge"] == ""
        assert indicator.halo_state(case, locked=True) == "paused" and indicator.word(case, locked=True) == web_locked["word"]
    words = {(c["state"], c["mode"]): w["word"] for c, w in zip(PRESENCE_CASES, ind["presence"])}
    assert words[("engaged", "nav")] == "選" and words[("engaged", "mouse")] == "滑鼠" and words[("engaged", "scroll")] == "捲"
    assert words[("paused", "mouse")] == "暫停中" and words[("off", "")] == ""


def test_before_p1_the_indicator_falls_back_to_the_air_mouse_and_the_pinch(ind):
    fb = ind["fallback"]
    assert (fb["airMoving"]["state"], fb["airMoving"]["mode"], fb["airMoving"]["word"]) == ("engaged", "mouse", "滑鼠")
    assert (fb["airPaused"]["state"], fb["airPaused"]["word"]) == ("paused", "暫停中")
    assert (fb["navPinch"]["state"], fb["navPinch"]["mode"]) == ("engaged", "nav")
    assert fb["nothing"]["state"] == "off"
    assert (fb["presenceWins"]["state"], fb["presenceWins"]["mode"], fb["presenceWins"]["from"]) == ("paused", "nav", "presence")


def test_open_at_preselects_and_says_why(ind):
    """6.3 C：smart＝正在播 → 媒體（用手叫出才打開那一疊），否則上次用的；last、top、status；叫出本身什麼都不執行。"""
    p = ind["pick"]
    assert p["smartPlayingHand"] == {"index": 1, "open": True, "why": "playing"}
    assert p["smartPlayingMouse"] == {"index": 1, "open": False, "why": "playing"}  # 滑鼠點出來：只放焦點（點下去才不會反而關掉）
    assert p["smartPlayingNoMediaOrb"] == {"index": 3, "open": False, "why": "last"}
    assert p["smartIdle"] == {"index": 3, "open": False, "why": "last"}
    assert p["smartNoLast"] == p["smartGoneLast"] == {"index": 0, "open": False, "why": ""}
    assert p["last"] == {"index": 3, "open": False, "why": "last"}  # last 不看在不在播
    assert p["top"] == {"index": 0, "open": False, "why": ""}
    assert p["status"] == {"index": -1, "open": True, "why": ""}
    assert p["empty"]["index"] == 0
    assert ind["why"] == {"playing": "因為正在播放", "last": "上次用的"}
    assert set(ind["hand"]) == {"gesture", "simulate"}


def test_the_collapsed_strip_shows_how_far_you_got(ind):
    s = ind["strip"]
    assert s["off"] == {"arm": "", "fill": 0, "hand": False}
    assert s["watching"] == {"arm": "", "fill": 0, "hand": True}           # 看到手：亮一點
    assert s["arming"]["arm"] == "arming" and 0.4 <= s["arming"]["fill"] <= 0.45  # 從下往上填
    assert s["armed"] == {"arm": "armed", "fill": 0.8, "hand": True}         # 準備好：綠，剩下的時間
    assert s["over"]["fill"] == 1 and s["fired"]["arm"] == ""


def test_miss_lines_only_for_real_swipes_not_everyday_motion(ind):
    """那條光說「差一點：再滑遠一點」只給準備好了卻沒滑成的；沒準備就滑（拿杯子、打字）不說，不然一直在閃。"""
    miss = ind["miss"]
    assert set(miss) <= set(MISS_REASONS)
    assert "too_early" not in miss and "closed" not in miss
    assert miss["too_short"] == "差一點：再滑遠一點"


def test_the_indicator_part_writes_all_three_places_from_one_value(ind):
    nav = NAV_JS.read_text(encoding="utf-8")
    assert ind["parts"] == ["indicator"]  # 從 window.GTParts 接進來（不改 app.js）
    paint = nav[nav.index("function paint(force)"):nav.index("function paintStrip()")]
    assert "[strip(), $('#air-banner'), $('#nav-hint'), body]" in paint and "L.indicator(ind)" in paint
    assert "setData(n, 'presence', ind.state)" in paint
    orbs = (WEB / "orbs.js").read_text(encoding="utf-8")
    hook = orbs[orbs.index("indicator(next) {"):orbs.index("preselect(source) {")]
    assert "setData(s, 'presence', ind.state)" in hook and "$('#o-status')" in hook
    grid = (WEB / "grid.js").read_text(encoding="utf-8")
    assert "indicator(next) {" in grid and "$('#orb')" in grid[grid.index("indicator(next) {"):]


def test_clicking_the_status_orb_pauses_and_the_stack_is_still_reachable():
    """settings-redesign §7 第 1 條：狀態球點一下＝暫停／繼續；那一疊改成長按、右鍵、旁邊的箭頭（鍵盤 Enter 照舊）。"""
    orbs = (WEB / "orbs.js").read_text(encoding="utf-8")
    click = orbs[orbs.index("function onStatusClick()"):orbs.index("function onStatusDown(e)")]
    assert "canPause()" in click and "core.run('ui.lock')" in click and "openStatus('mouse')" in click
    assert "const canPause = () => core.camOn() || !!S.locked;" in orbs  # 鏡頭關著又沒暫停：點了照舊打開那一疊
    mount = orbs[orbs.index("      mount() {"):orbs.index("      unmount() {")]
    for wire in ("'contextmenu', onStatusMenu", "'pointerdown', onStatusDown", "insertBefore(statusMore"):
        assert wire in mount, wire
    assert "b.id = 'o-status-more'" in orbs and "HOLD_MS" in orbs
    keys = orbs[orbs.index("      onKey(e) {"):]
    assert "if (focusOrb === -1) { openStatus('key'); break; }" in keys
    page = orbs[orbs.index("function renderStatusPage"):orbs.index("function coverageBox")]
    assert "'暫停手勢'" in page and "'手勢鎖'" not in page


def test_the_grid_has_the_hide_stop_too():
    """0.3.0 的方塊格沒有「收起」那一格：現在首頁最後一格就是它（沒有數字、不能編輯、捏著選也走得到）。"""
    grid = (WEB / "grid.js").read_text(encoding="utf-8")
    render = grid[grid.index("function renderTiles"):grid.index("function hideTile")]
    assert "if (!stack.length) wrap.append(hideTile(items.length));" in render
    tile = grid[grid.index("function hideTile"):grid.index("function renderCrumbs")]
    assert "tile-num" not in tile and "core.hide()" in tile and "contextmenu" not in tile
    keys = grid[grid.index("      onKey(e) {"):grid.index("      status(st) {")]
    assert "case 'End'" in keys and "!isHideTile(t)" in keys  # End 到它；數字鍵不會按到它
    assert "(focus + 1) % n" not in keys  # 不繞回去
    assert "navInfo()" in grid and "kind: isHideTile(t) ? 'hide'" in grid


def test_end_lands_on_the_hide_orb_and_the_ends_bounce():
    orbs = (WEB / "orbs.js").read_text(encoding="utf-8")
    assert "case 'End': e.preventDefault(); if (open) close(); setOrbFocus(orbs.length); break;" in orbs
    assert "if (next === focusOrb) { bump(" in orbs
    reveal = orbs[orbs.index("function reveal(box, node)"):orbs.index("function edges(box)")]
    assert "Math.min(h + 8," in reveal  # 上下各留一格
    nav = NAV_JS.read_text(encoding="utf-8")
    assert "bump(info, ev.delta)" in nav and "function placeCount" in nav and "'第 ' +" in nav
    css = (WEB / "nav.css").read_text(encoding="utf-8")
    assert ".nav-end {" in css and ".nav-count {" in css


def test_new_motion_respects_prefers_reduced_motion():
    nav_css = (WEB / "nav.css").read_text(encoding="utf-8")
    reduced = nav_css[nav_css.index("@media (prefers-reduced-motion: reduce)"):]
    assert ".nav-end" in reduced
    orbs_css = (WEB / "orbs.css").read_text(encoding="utf-8")
    tail = orbs_css[orbs_css.rindex("prefers-reduced-motion"):]
    assert 'o-status[data-presence="paused"] .o-status-orb' in tail and '[data-state="waiting"] .o-status-orb' in tail and "animation: none" in tail
    app_css = (WEB / "app.css").read_text(encoding="utf-8")
    assert ".edge-strip.is-fired span" in app_css[app_css.index("@media (prefers-reduced-motion: reduce)"):]


def test_the_background_does_not_repaint_every_frame():
    """A14／A15：以前背景三團光 filter: blur(80px)、地上的格子動 background-position，沒有 GPU 時一格 60～100 ms，
    叫出來的那一下要等它。現在漸層本來就柔、格子只動 transform。"""
    css = (WEB / "app.css").read_text(encoding="utf-8")
    orb_bg = re.search(r"\.orb-bg \{[^}]*\}", css).group(0)
    assert "filter" not in orb_bg
    floor = css[css.index("@keyframes floor"):css.index("\n", css.index("@keyframes floor"))]
    assert "transform" in floor and "background-position" not in floor


def test_open_at_and_idle_collapse_reach_the_page():
    for v in ("smart", "last", "top", "status"):
        assert parse(f'[launcher]\nopen_at = "{v}"\n').public()["launcher_opts"]["open_at"] == v
    assert parse("").public()["launcher_opts"] == {"open_at": "smart", "idle_collapse": 5.0, "after_run": "auto", "frequent": True}
    assert parse("[launcher]\nidle_collapse = 0\n").launcher_opts.idle_collapse == 0  # 0＝不收
    with pytest.raises(ConfigError) as exc:
        parse('[launcher]\nopen_at = "middle"\nidle_collapse = 600\n')
    text = "\n".join(exc.value.problems)
    assert "open_at" in text and "idle_collapse" in text
    nav = NAV_JS.read_text(encoding="utf-8")
    idle = nav[nav.index("function armIdle()"):nav.index("const interacted")]
    assert "launcher_opts" in idle and "idle_collapse" in idle and "core.hide()" in idle
    ui = nav[nav.index("function onUi(ev, fresh)"):nav.index("function checkUsable()")]
    assert "if (ev.source === 'gesture') armIdle(); else cancelIdle();" in ui  # 只有手勢叫出來的會自己收回去
    assert "L.preselect(ev.source || 'ui')" in ui and "if (!fresh || ev.already) return;" in ui


def test_pause_and_resume_are_explained_for_one_hand_too(ind):
    """[camera] num_hands = 1（P13）：鏡頭只看一隻手，「雙手張開停住」比不出來——那就說狀態球（有綁的話再說快捷鍵）。"""
    h = ind["pauseHow"]
    assert h["twoResume"] == "點狀態球或雙手張開停住 1.2 秒就繼續"
    assert h["twoPause"] == "點狀態球或雙手張開停住 1.2 秒就暫停"
    assert h["oneResume"] == "點狀態球就繼續" and "雙手" not in h["oneKeys"]
    assert h["oneKeys"] == "點狀態球或按 Ctrl+Alt+P就繼續"
    assert h["twoKeys"] == "點狀態球、按 Ctrl+Alt+P或雙手張開停住 1.2 秒就暫停"
    assert h["none"].startswith("點狀態球")
    orbs = (WEB / "orbs.js").read_text(encoding="utf-8")
    page = orbs[orbs.index("function renderStatusPage"):orbs.index("function coverageBox")]
    assert "pauseHow(S.config, true)" in page and "pauseHow(S.config, false)" in page
    assert "'開著：雙手張開停住 '" not in page and "雙手張開停住也能解開" not in page  # 寫死的「雙手」說法都換掉了
    cover = orbs[orbs.index("function updateCoverage()"):orbs.index("function openStatus(")]
    assert "oneHand() ? '一隻手" in cover and "'偵測整個畫面、兩隻手'" not in cover
    app = (WEB / "app.js").read_text(encoding="utf-8")
    assert "（雙手張開停住解開）" not in app and "unlockHow()" in app[app.index("case 'lock':"):]
    status = app[app.index("function status()"):app.index("function renderStatus()")]
    assert "vs === 'locked') sub = unlockHow()" in status


def test_a_camera_waiting_to_retry_is_not_drawn_as_off(ind):
    """P13：鏡頭「關＋原因」＝開不到、在等每 30 秒一次的安靜重試（它還想開著）：狀態球、那條光、方塊格的大圓球都畫成「等鏡頭」。"""
    assert ind["waiting"] == [True, False, False, False, False]
    orbs = (WEB / "orbs.js").read_text(encoding="utf-8")
    assert "waiting: '等鏡頭'" in orbs and "setData(s, 'state', vs);" in orbs
    grid = (WEB / "grid.js").read_text(encoding="utf-8")
    assert "orb.dataset.state = vs;" in grid and "'等鏡頭'" in grid
    nav = NAV_JS.read_text(encoding="utf-8")
    assert "setData(body, 'camwait'" in nav
    app_css = (WEB / "app.css").read_text(encoding="utf-8")
    assert 'body[data-camwait="true"] .edge-strip span' in app_css
    assert app_css.index('body[data-cam="off"] .edge-strip span') < app_css.index('body[data-camwait="true"] .edge-strip span')
    assert '[data-state="waiting"]' in (WEB / "orbs.css").read_text(encoding="utf-8")


def test_the_cursor_halo_draws_with_the_same_palette():
    """P3 的光圈（overlay.STYLE）跟網頁的狀態球、那條光是同一套顏色：每一種光圈的顏色＝indicator.rgb(那一種)。"""
    for state, (_how, color, _r, _w) in overlay.STYLE.items():
        assert color == indicator.rgb(state), state


def test_system_pauses_are_shown_on_the_indicator(ind):
    """P3：鎖定、UAC（安全畫面）、全螢幕遊戲讓手勢全部暫停——狀態球、那條光說是哪一種，好了自己繼續。"""
    sysd = ind["system"]
    assert sysd["fromEvent"] == ["session", "secure", "game", ""]
    assert sysd["fromState"] == ["session", "", ""]  # /api/state 只有 {session, fullscreen}：遊戲要等事件
    assert [i["state"] for i in sysd["ind"]] == ["paused"] * 3
    assert [i["word"] for i in sysd["ind"]] == ["鎖定中", "UAC", "遊戲中"]
    assert all(i["edge"] == "" and i["locked"] and i["from"] == "system" for i in sysd["ind"])
    assert sysd["say"] == {"session": "電腦鎖定中", "secure": "系統對話框（UAC）開著", "game": "全螢幕遊戲中：手勢暫停"}
    orbs = (WEB / "orbs.js").read_text(encoding="utf-8")
    assert "if (ind.system) return { label: '暫停中', sub: ind.say" in orbs
    nav = NAV_JS.read_text(encoding="utf-8")
    stop = nav[nav.index("const STOP_WORD = {"):nav.index("};", nav.index("const STOP_WORD = {"))]
    assert "session:" in stop  # 空中滑鼠因為電腦鎖定停了（P3 的 air_mouse_stop("session")）


def test_the_thin_strip_drops_what_does_not_fit():
    """全螢幕影片時那一條只有 4 DIP（P3）：直排的那一行字放不下就不畫（原因在 title），其他跟著變細。"""
    css = (WEB / "app.css").read_text(encoding="utf-8")
    thin = css[css.index("@media (max-width: 8px)"):css.index("@media (prefers-reduced-motion: reduce)")]
    assert ".edge-say { display: none; }" in thin and ".edge-fill" in thin
