"""按 YouTube 自己的「略過」（media/skip.py ＋ platform/uia.py）：只在 YouTube 已經讓你略過的時候、只按那一顆、絕不按到別的。

全部用假的：假的 Windows 媒體控制（media/fake.py）、假的視窗（DryRunAppWindows）、假的 UI Automation（DryRunSkipFinder）。
真的 Chrome／Edge 的無障礙樹、YouTube 按鈕的名字、Invoke 之後 YouTube 怎麼反應只能在 Windows 上驗（docs/media.md）。
"""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from conftest import auth, wait_for
from gesture_toy import config as configmod
from gesture_toy.media import MediaConfig, MediaController
from gesture_toy.media import skip as skipmod
from gesture_toy.media.fake import FULL, FakeBackend, FakeSession
from gesture_toy.media.skip import NOTHING, SKIP_NAMES, SkipPresser
from gesture_toy.platform.appwindows import AppWindow, DryRunAppWindows
from gesture_toy.platform.uia import DryRunSkipFinder, FakeButton, NoSkipFinder, SkipButton, for_platform, name_ok

YT_WIN = AppWindow(101, "chrome.exe", "Lo-fi - YouTube - Google Chrome")
OTHER_WIN = AppWindow(202, "chrome.exe", "信箱 - Google Chrome")


class Clock:
    def __init__(self) -> None:
        self.t = 100.0

    def __call__(self) -> float:
        return self.t


def yt(**kw) -> FakeSession:
    d = dict(title="Lo-fi", artist="頻道", status="playing", position=3.0, duration=15.0, caps=replace(FULL, rate=False))
    d.update(kw)
    return FakeSession("Chrome", **d)


def make(buttons=None, sessions=None, windows=(YT_WIN, OTHER_WIN), cfg: MediaConfig | None = None):
    backend = FakeBackend(sessions if sessions is not None else [yt()], current="Chrome")
    win = DryRunAppWindows(list(windows), foreground=5)
    sent: list = []
    ctl = MediaController(backend, win, cfg or MediaConfig(), send_media_key=sent.append, sleep=lambda s: None)
    finder = DryRunSkipFinder(buttons if buttons is not None else {})
    clock = Clock()
    published: list[dict] = []
    ctl.skip = SkipPresser(ctl, finder, publish=published.append, clock=clock)
    return ctl, backend, win, finder, clock, published, sent


def invoked(finder) -> list:
    return [c for c in finder.calls if c[0] == "invoke"]


# ---------------------------------------------------------------- 手動（media.press_skip）

def test_no_button_presses_nothing():
    ctl, *_, finder, _, _, _ = make({})
    r = ctl.run("press_skip")
    assert not r.ok and r.message == NOTHING and invoked(finder) == []


def test_a_disabled_or_hidden_button_is_not_pressed():
    ctl, *_, finder, _, _, _ = make({101: [FakeButton("略過", enabled=False), FakeButton("Skip", offscreen=True)]})
    assert not ctl.run("press_skip").ok and invoked(finder) == []


def test_the_button_appears_and_is_pressed_once():
    ctl, backend, win, finder, _, _, sent = make({101: []})
    assert not ctl.run("press_skip").ok
    finder.buttons[101].append(FakeButton("略過"))
    r = ctl.run("press_skip")
    assert r.ok and r.via == "uia" and "略過" in r.message
    assert invoked(finder) == [("invoke", 101, "略過")]
    assert not ctl.run("press_skip").ok and len(invoked(finder)) == 1  # 按了就不見（YouTube 跳到影片）


def test_pressing_skip_touches_nothing_else():
    """唯一做的事是按那顆按鈕：不下 Windows 媒體控制的指令（跳位置、改速度）、不切視窗、不送鍵、不送媒體鍵。"""
    ctl, backend, win, finder, _, _, sent = make({101: [FakeButton("Skip")]})
    assert ctl.run("press_skip").ok
    assert not any(c[0] == "command" for c in backend.calls)
    assert win.calls == [] and sent == []


def test_a_different_video_replacing_the_ad_before_the_press_is_not_touched():
    ctl, backend, _, finder, _, _, _ = make({101: [FakeButton("略過")]})
    finder.on_find = lambda b: backend.update("Chrome", title="下一部影片", duration=600.0)
    r = ctl.run("press_skip")
    assert not r.ok and "換了" in r.message and invoked(finder) == []


def test_the_name_is_checked_again_right_before_pressing():
    ctl, _, _, finder, _, _, _ = make({101: [FakeButton("Skip")]})

    def renamed(button: SkipButton) -> None:
        button.token.name = "Skip navigation"  # 找到之後、按之前變成別的按鈕

    finder.on_find = renamed
    assert not ctl.run("press_skip").ok
    assert invoked(finder) == [] and ("refused", 101, "Skip navigation") in finder.calls


def test_only_whole_names_count():
    assert name_ok("Skip", SKIP_NAMES) and name_ok(" skip ads ", SKIP_NAMES) and name_ok("略過", SKIP_NAMES)
    for other in ("Skip navigation", "略過介紹", "Skip intro", "", "Skipping"):
        assert not name_ok(other, SKIP_NAMES), other
    ctl, *_, finder, _, _, _ = make({101: [FakeButton("Skip navigation")]})
    assert not ctl.run("press_skip").ok and invoked(finder) == []


def test_a_button_in_another_window_is_ignored():
    ctl, *_, finder, _, _, _ = make({202: [FakeButton("略過")]})  # 202 不是 YouTube 的那個視窗
    assert not ctl.run("press_skip").ok
    assert invoked(finder) == [] and ("find", 202) not in finder.calls


def test_no_youtube_tab_in_front_means_no_search():
    ctl, *_, finder, _, _, _ = make({202: [FakeButton("略過")]}, windows=(OTHER_WIN,))
    assert not ctl.run("press_skip").ok and finder.calls == []


def test_spotify_is_never_searched():
    ctl, *_, finder, _, _, _ = make({}, sessions=[FakeSession("Spotify.exe", status="playing")],
                                    windows=(AppWindow(9, "spotify.exe", "Spotify"),))
    assert not ctl.run("press_skip").ok and finder.calls == []
    assert ctl.snapshot()["skip"]["supported"] is False


def test_the_window_of_that_video_is_preferred():
    win_a = AppWindow(101, "chrome.exe", "別的 - YouTube - Google Chrome")
    win_b = AppWindow(103, "chrome.exe", "Lo-fi - YouTube - Google Chrome")
    ctl, *_, finder, _, _, _ = make({103: [FakeButton("略過")], 101: [FakeButton("略過")]}, windows=(win_a, win_b))
    assert ctl.run("press_skip").ok and invoked(finder) == [("invoke", 103, "略過")]


def test_configured_names_replace_the_builtin_ones():
    ctl, *_, finder, _, _, _ = make({101: [FakeButton("Passer la pub")]})
    assert not ctl.run("press_skip").ok
    ctl.set_config(MediaConfig(skip_names=("Passer la pub",)))
    assert ctl.run("press_skip").ok


def test_without_ui_automation_it_says_why():
    ctl, *_ = make({})
    ctl.skip.finder = NoSkipFinder("這個系統還不能按網頁裡的按鈕")
    r = ctl.run("press_skip")
    assert not r.ok and "還不能" in r.message
    assert ctl.snapshot()["skip"]["supported"] is False


def test_probe_only_looks():
    ctl, *_, finder, _, _, _ = make({101: [FakeButton("略過")]})
    assert ctl.skip.probe() == {"available": True, "name": "Chrome（YouTube）", "reason": ""}
    assert invoked(finder) == []
    finder.buttons[101].clear()
    assert ctl.skip.probe()["available"] is False


# ---------------------------------------------------------------- 自動按（[media] auto_press_skip）

def test_auto_off_never_presses():
    ctl, *_, finder, _, published, _ = make({101: [FakeButton("略過")]})
    assert ctl.skip.tick() is None
    assert finder.calls == [] and published == []


def test_auto_presses_once_per_ad_with_a_cooldown():
    ctl, backend, _, finder, clock, published, _ = make({101: []})
    ctl.skip.auto = True  # 不起執行緒：一次一次手動 tick
    assert not ctl.skip.tick().ok  # 廣告還不能略過：沒有按鈕
    finder.buttons[101].append(FakeButton("略過"))
    assert ctl.skip.tick().ok and len(invoked(finder)) == 1
    assert published[-1]["action_id"] == "media.press_skip" and published[-1]["source"] == "auto"
    finder.buttons[101].append(FakeButton("略過"))  # 同一個廣告又出現（YouTube 還沒切走）
    clock.t += 1
    assert not ctl.skip.tick().ok  # 冷卻中
    clock.t += 5
    assert not ctl.skip.tick().ok and len(invoked(finder)) == 1  # 同一段（標題＋長度一樣）只按一次
    backend.update("Chrome", duration=30.0)  # 下一個廣告
    assert ctl.skip.tick().ok and len(invoked(finder)) == 2


def test_auto_only_while_youtube_plays():
    ctl, backend, _, finder, _, _, _ = make({101: [FakeButton("略過")]}, sessions=[yt(status="paused")])
    ctl.skip.auto = True
    assert ctl.skip.tick() is None and finder.calls == []  # 沒有在播：連網頁都不碰
    backend.update("Chrome", status="playing")
    assert ctl.skip.tick().ok


def test_auto_follows_the_config_and_stops(monkeypatch):
    monkeypatch.setattr(skipmod, "INTERVAL", 0.02)
    monkeypatch.setattr(skipmod, "IDLE", 0.02)
    ctl, _, _, finder, _, _, _ = make({101: [FakeButton("略過")]})
    ctl.set_config(MediaConfig(auto_press_skip=True))
    assert wait_for(lambda: len(invoked(finder)) == 1, 2.0)
    ctl.set_config(MediaConfig(auto_press_skip=False))
    assert wait_for(lambda: not ctl.skip._thread.is_alive(), 2.0)
    ctl.close()


def test_the_auto_notice_says_it_plainly():
    assert skipmod.AUTO_NOTICE == ("只會按 YouTube 自己出現的『略過』按鈕；廣告一定先播到 YouTube 允許略過為止。"
                                   "自動按可能不符合 YouTube 的使用條款，預設關閉。")
    ctl, *_ = make({})
    snap = ctl.snapshot()["skip"]
    assert snap["notice"] == skipmod.AUTO_NOTICE and snap["auto"] is False and snap["supported"] is True


# ---------------------------------------------------------------- 設定、平台、API

def test_config():
    assert configmod.parse("").media.auto_press_skip is False
    cfg = configmod.parse('[media]\nauto_press_skip = true\nskip_names = ["略過", "Skip"]\n').media
    assert cfg.auto_press_skip and cfg.skip_names == ("略過", "Skip")
    for bad in ('[media]\nskip_names = ["' + "x" * 41 + '"]', '[media]\nskip_names = [""]', '[media]\nauto_press_skip = 1'):
        with pytest.raises(configmod.ConfigError):
            configmod.parse(bad)
    assert configmod.parse("").actions["media.press_skip"].op == "press_skip"


def test_finder_per_platform():
    from types import SimpleNamespace

    from gesture_toy.platform import DryRunPlatform
    from gesture_toy.platform.uia import WindowsSkipFinder

    assert isinstance(for_platform(DryRunPlatform()), DryRunSkipFinder)
    assert isinstance(for_platform(SimpleNamespace(dry_run=False, name="windows")), WindowsSkipFinder)
    assert isinstance(for_platform(SimpleNamespace(dry_run=False, name="macos")), NoSkipFinder)
    w = WindowsSkipFinder()
    assert w.find(0, ["Skip"]) is None and w.find(101, []) is None  # 沒有視窗、沒有名字：連 COM 都不碰


def test_the_uia_module_imports_without_comtypes():
    import importlib

    mod = importlib.import_module("gesture_toy.platform.uia")
    assert "comtypes" not in mod.__dict__


def test_skip_api(client, runtime):
    r = client.get("/api/media/skip", headers=auth())
    assert r.status_code == 200 and r.json()["available"] is True  # dry-run 的示範 YouTube 有一顆「略過」
    assert client.get("/api/media", headers=auth()).json()["skip"]["supported"] is True
    r = client.post("/api/media/command", headers=auth(), content=json.dumps({"op": "press_skip"}))
    assert r.status_code == 200 and r.json()["ok"] is True and r.json()["via"] == "uia"
    r = client.post("/api/media/command", headers=auth(), content=json.dumps({"op": "press_skip"}))
    assert r.json()["ok"] is False and r.json()["message"] == NOTHING
    assert client.post("/api/media/command", headers=auth(),
                       content=json.dumps({"op": "press_skip", "value": 1})).status_code == 422
    assert client.get("/api/media/skip").status_code == 403


def test_the_builtin_action_says_when_there_is_nothing(runtime):
    assert runtime.run_action("media.press_skip").ok
    r = runtime.run_action("media.press_skip")
    assert not r.ok and r.message == NOTHING  # 網頁的 toast：「按「略過」 · 目前沒有可以略過的廣告」
