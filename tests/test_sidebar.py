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
