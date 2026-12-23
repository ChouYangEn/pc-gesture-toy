"""原生視窗的外殼：滑鼠碰右邊的狀態機（假的時鐘、假的游標）、展開／收起的順序（dry-run 平台、假的視窗）。"""

from __future__ import annotations

from dataclasses import replace

import pytest

from gesture_toy import shell as shellmod
from gesture_toy.platform.browsers import Rect
from gesture_toy.runtime import WINDOW_TITLE
from gesture_toy.shell import edge, webview
from gesture_toy.shell.edge import EdgeConfig, EdgeWatcher

from conftest import auth, wait_for

SCREEN = Rect(0, 0, 1920, 1080)
WIN = Rect(1480, 0, 1920, 1040)       # 展開的側邊欄
STRIP = Rect(1908, 436, 1920, 604)    # 收起來的那一條
EDGE = (1919, 500)
AWAY = (600, 500)


def run(w, seq, window=None, hold=False):
    """seq：[(時間, 游標)…] → 每一格的結果。"""
    return [w.tick(t, c, SCREEN, window, hold=hold) for t, c in seq]


# ---------------------------------------------------------------- 狀態機

def test_dwell_at_the_edge_expands():
    w = EdgeWatcher(EdgeConfig(dwell=0.25), expanded=False)
    out = run(w, [(0.0, EDGE), (0.1, EDGE), (0.2, EDGE), (0.26, EDGE)], STRIP)
    assert out == [None, None, None, "expand"] and w.state == "expanded"


def test_passing_by_the_edge_does_not_expand():
    w = EdgeWatcher(EdgeConfig(dwell=0.25), expanded=False)
    out = run(w, [(0.0, EDGE), (0.1, EDGE), (0.15, (1900, 500)), (0.2, EDGE), (0.4, EDGE)], STRIP)
    assert out == [None, None, None, None, None]  # 中間離開過：重新計時，0.2 秒還不夠
    assert w.tick(0.46, EDGE, SCREEN, STRIP) == "expand"


def test_edge_counts_top_to_bottom_but_only_on_the_primary_screen():
    w = EdgeWatcher(EdgeConfig(dwell=0.0), expanded=False)
    assert w.tick(0, (1919, 3), SCREEN, STRIP) == "expand"
    w.collapse()
    assert w.tick(0, (1919, 1079), SCREEN, STRIP) == "expand"
    w.collapse()
    assert w.tick(0, (2500, 500), SCREEN, STRIP) is None  # 右邊另一台螢幕上
    assert w.tick(0, (1917, 500), SCREEN, STRIP) is None  # 離邊 3 px


def test_leaving_collapses_after_the_delay_and_coming_back_cancels():
    w = EdgeWatcher(EdgeConfig(dwell=0.0, collapse_delay=0.8), expanded=False)
    assert w.tick(0, EDGE, SCREEN, STRIP) == "expand"
    out = run(w, [(0.1, (1600, 300)), (0.5, AWAY), (1.0, AWAY), (1.2, (1700, 900)), (2.5, (1700, 900)), (2.6, AWAY), (3.3, AWAY)], WIN)
    assert out == [None, None, None, None, None, None, None]  # 回來過：重新計時
    assert w.tick(3.41, AWAY, SCREEN, WIN) == "collapse" and w.state == "collapsed"


def test_summoned_window_waits_for_the_mouse_to_come_in_first():
    w = EdgeWatcher(EdgeConfig(collapse_delay=0.5), expanded=False)
    w.summon()  # 快捷鍵叫出來，滑鼠在左邊
    assert run(w, [(0, AWAY), (1, AWAY), (5, AWAY)], WIN) == [None, None, None]
    assert w.tick(6, (1600, 400), SCREEN, WIN) is None  # 進來了
    assert w.tick(6.2, AWAY, SCREEN, WIN) is None
    assert w.tick(6.75, AWAY, SCREEN, WIN) == "collapse"


def test_hold_and_settings_switches():
    w = EdgeWatcher(EdgeConfig(dwell=0, collapse_delay=0.1), expanded=False)
    w.tick(0, EDGE, SCREEN, STRIP)
    assert run(w, [(1, AWAY), (5, AWAY)], WIN, hold=True) == [None, None]  # 開著設定：不收
    no_reveal = EdgeWatcher(EdgeConfig(reveal=False, dwell=0), expanded=False)
    assert no_reveal.tick(0, EDGE, SCREEN, STRIP) is None and no_reveal.tick(5, EDGE, SCREEN, STRIP) is None
    sticky = EdgeWatcher(EdgeConfig(dwell=0, collapse_delay=0.1, auto_collapse=False), expanded=False)
    sticky.tick(0, EDGE, SCREEN, STRIP)
    assert run(sticky, [(1, AWAY), (9, AWAY)], WIN) == [None, None]
    assert w.tick(9, None, SCREEN, WIN) is None  # 讀不到游標（鎖定畫面）：什麼都不做


# ---------------------------------------------------------------- 外殼（dry-run 平台）

class FakeWindow:
    def __init__(self):
        self.calls = []

    def show(self):
        self.calls.append("show")

    def hide(self):
        self.calls.append("hide")


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


@pytest.fixture
def shell(runtime, platform, monkeypatch):
    monkeypatch.setattr(webview, "SINK", 0.0)
    clock = Clock()
    sh = webview.WebviewShell(runtime, runtime.url, clock=clock)
    sh.window = FakeWindow()
    sh.clock_ = clock
    runtime.shell = sh
    return sh


def places(platform):
    return [c[2] for c in platform.calls if c[0] == "place"]


def test_hide_sinks_the_page_then_shrinks_to_a_strip(shell, runtime, platform):
    got = []
    real = runtime.hub.publish
    runtime.hub.publish = lambda ev: (got.append(ev), real(ev))
    runtime.ui_hide("ui")
    assert wait_for(lambda: shell.mode == "strip")
    ops = [e.get("op") for e in got if e.get("type") == "ui"]
    assert ops == ["hide", "strip"]  # 網頁先沉下去，視窗再縮
    left, top, right, bottom = places(platform)[-1]
    assert right == 1920 and right - left == webview.STRIP_W and bottom - top == webview.STRIP_H
    assert ("minimize", WINDOW_TITLE) not in platform.calls


def test_mouse_at_the_edge_expands_without_stealing_focus(shell, runtime, platform):
    runtime.ui_hide("ui")
    assert wait_for(lambda: shell.mode == "strip")
    platform.cursor = EDGE
    n_focus = sum(1 for c in platform.calls if c[0] == "focus")
    shell.clock_.t = 10.0
    assert shell.tick() is None
    shell.clock_.t = 10.3
    assert shell.tick() == "expand"
    assert shell.mode == "expanded" and places(platform)[-1] == (1480, 0, 1920, 1040)
    assert sum(1 for c in platform.calls if c[0] == "focus") == n_focus  # 滑鼠叫的：不搶焦點
    platform.cursor = AWAY  # 離開 → 收起
    shell.clock_.t = 11.0
    shell.tick()
    shell.clock_.t = 12.0
    assert shell.tick() == "collapse"
    assert wait_for(lambda: shell.mode == "strip")


def test_hotkey_toggles_and_takes_focus(shell, runtime, platform):
    runtime.ui_toggle("hotkey")
    assert wait_for(lambda: shell.mode == "strip")
    runtime.ui_toggle("hotkey")
    assert shell.mode == "expanded" and platform.calls[-1] == ("focus", WINDOW_TITLE)


def test_tray_dock_hides_the_window_and_shows_it_again(shell, runtime, example_config):
    runtime.config = replace(example_config, app=replace(example_config.app, dock="tray"))
    runtime.ui_hide("ui")
    assert wait_for(lambda: shell.mode == "hidden") and shell.window.calls == ["hide"]
    runtime.ui_show(source="tray")
    assert shell.window.calls == ["hide", "show"] and shell.mode == "expanded"


def test_practice_widens_and_holds(shell, runtime, platform):
    runtime.set_panel("practice")
    left, _t, right, _b = places(platform)[-1]
    assert right - left == webview.PRACTICE_W
    platform.cursor = AWAY
    shell.watcher._entered = True
    for t in (1.0, 5.0):
        shell.clock_.t = t
        assert shell.tick() is None  # 練習場開著：不自動收起
    runtime.set_panel("none")
    assert places(platform)[-1] == (1480, 0, 1920, 1040)


def test_state_reports_the_shell(shell, client):
    assert client.get("/api/state", headers=auth()).json()["shell"] == {"name": "webview", "mode": "expanded", "dock": "edge"}
    r = client.post("/api/ui/hide", headers=auth(), content=b"{}")
    assert r.status_code == 200 and wait_for(lambda: shell.mode == "strip")
    r = client.post("/api/ui/show", headers=auth(), content=b"{}")
    assert r.status_code == 200 and shell.mode == "expanded"


def test_choose_uses_the_browser_off_windows_or_when_asked(monkeypatch):
    assert shellmod.choose("auto", supports_windows=False) == "browser"
    assert shellmod.choose("browser", supports_windows=True) == "browser"
    monkeypatch.setattr(shellmod, "webview_available", lambda: (True, ""))
    assert shellmod.choose("auto", supports_windows=True) == "webview"
    monkeypatch.setattr(shellmod, "webview_available", lambda: (False, "沒有 pywebview"))
    assert shellmod.choose("webview", supports_windows=True) == "browser"


def test_app_settings_for_the_shell_are_validated():
    from gesture_toy.config import ConfigError, parse

    cfg = parse('[app]\nshell = "webview"\ndock = "tray"\nedge_dwell = 0.4\ncollapse_delay = 2\nedge_reveal = false\n')
    assert (cfg.app.shell_mode, cfg.app.dock, cfg.app.edge_dwell, cfg.app.collapse_delay, cfg.app.edge_reveal) == \
        ("webview", "tray", 0.4, 2.0, False)
    for bad in ('shell = "electron"', 'dock = "left"', "edge_dwell = 9", "collapse_delay = 0"):
        with pytest.raises(ConfigError):
            parse("[app]\n" + bad + "\n")
    assert edge.contains(Rect(0, 0, 10, 10), (5, 5)) and not edge.contains(None, (5, 5))


def test_tray_image_is_drawn():
    pytest.importorskip("PIL")
    from gesture_toy.shell.art import tray_image

    img = tray_image(32)
    assert img.size == (32, 32) and img.getpixel((16, 16))[3] > 200


# ---------------------------------------------------------------- v0.4.0（P3）：顯示但不拿焦點、全螢幕

def focuses(platform):
    return sum(1 for c in platform.calls if c[0] == "focus")


def collapse(runtime, shell):
    runtime.ui_hide("ui")
    assert wait_for(lambda: shell.mode != "expanded")


def test_gestures_edge_and_the_air_mouse_show_the_launcher_without_taking_focus(shell, runtime, platform):
    """3.3：手在選球不需要鍵盤焦點——你原本的視窗還是前景（快捷鍵、打字都照常送到它）。"""
    collapse(runtime, shell)
    for source in ("gesture", "edge", "air_mouse"):
        runtime.ui_show(source=source)
        assert shell.mode == "expanded"
        collapse(runtime, shell)
    assert focuses(platform) == 0
    runtime.ui_show(source="hotkey")  # 快捷鍵＝要用方向鍵：照樣搶焦點
    assert focuses(platform) == 1
    assert webview.WebviewShell.takes_focus("tray") and webview.WebviewShell.takes_focus("ui")
    assert not webview.WebviewShell.takes_focus("gesture")


def test_a_hidden_launcher_comes_back_for_a_gesture_without_activating(shell, runtime, platform, example_config,
                                                                        monkeypatch):
    runtime.config = replace(example_config, app=replace(example_config.app, dock="tray"))
    collapse(runtime, shell)
    runtime.ui_show(source="gesture")
    assert shell.mode == "expanded" and shell.window.calls == ["hide"]  # pywebview 的 show() 一定 Activate()：不用它
    assert ("show_without_focus", WINDOW_TITLE) in platform.calls and focuses(platform) == 0
    collapse(runtime, shell)
    monkeypatch.setattr(platform, "show_without_focus", lambda title: False)  # 做不到：退回會拿焦點的那一個
    runtime.ui_show(source="gesture")
    assert shell.window.calls == ["hide", "hide", "show"]


def test_a_fullscreen_game_hides_the_strip_and_the_edge_does_not_reveal_it(shell, runtime, platform):
    got = []
    real = runtime.hub.publish
    runtime.hub.publish = lambda ev: (got.append(ev), real(ev))
    collapse(runtime, shell)
    shell.set_fullscreen("game")
    assert shell.mode == "hidden" and shell.window.calls == ["hide"]
    assert got[-1] == {"type": "ui", "op": "hidden"}
    platform.cursor = EDGE
    for t in (10.0, 10.5, 11.0):
        shell.clock_.t = t
        assert shell.tick() is None  # 遊戲裡游標常停在邊上：不展開
    shell.set_fullscreen("none")     # 離開遊戲：放回那一條、不搶焦點
    assert shell.mode == "strip" and ("show_without_focus", WINDOW_TITLE) in platform.calls
    left, _t, right, _b = places(platform)[-1]
    assert right - left == webview.STRIP_W and focuses(platform) == 0
    assert got[-1] == {"type": "ui", "op": "strip"}


def test_collapsing_during_a_game_leaves_no_strip(shell, runtime, platform):
    shell.set_fullscreen("game")  # 展開著：先記著
    assert shell.mode == "expanded"
    collapse(runtime, shell)
    assert wait_for(lambda: shell.mode == "hidden") and shell.window.calls == ["hide"]
    runtime.ui_show(source="hotkey")  # 快捷鍵照樣叫得出來
    assert shell.mode == "expanded" and shell.window.calls == ["hide", "show"]


def test_fullscreen_video_makes_the_strip_thin(shell, runtime, platform):
    collapse(runtime, shell)
    shell.set_fullscreen("video")
    left, _t, right, _b = places(platform)[-1]
    assert right - left == webview.STRIP_W_VIDEO and shell.mode == "strip"
    shell.set_fullscreen("none")
    left, _t, right, _b = places(platform)[-1]
    assert right - left == webview.STRIP_W


def test_the_system_package_drives_the_shell(shell, runtime, platform):
    collapse(runtime, shell)
    platform.fullscreen = "game"
    runtime.poll_extensions(100.0)
    assert shell.fullscreen == "game" and shell.mode == "hidden"
    platform.fullscreen = "video"
    runtime.poll_extensions(101.0)
    assert shell.fullscreen == "video" and shell.mode == "strip"
    left, _t, right, _b = places(platform)[-1]
    assert right - left == webview.STRIP_W_VIDEO


def test_the_edge_watcher_can_be_blocked_but_still_collapses():
    w = EdgeWatcher(EdgeConfig(dwell=0, collapse_delay=0.1), expanded=False)
    assert w.tick(0, EDGE, SCREEN, STRIP, blocked=True) is None
    assert w.tick(1, EDGE, SCREEN, STRIP) == "expand"
    w.tick(2, AWAY, SCREEN, WIN, blocked=True)
    assert w.tick(3, AWAY, SCREEN, WIN, blocked=True) == "collapse"
