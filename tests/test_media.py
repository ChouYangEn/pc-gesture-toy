"""媒體控制（gesture_toy/media）：控制哪一個、每個動作、做不到時怎麼退（快捷鍵的焦點與按鍵順序）、不卡住、API。

全部用假的後端（``media/fake.py``）與假的視窗（``platform/appwindows.DryRunAppWindows``）：不碰真的 WinRT、不送真的鍵。
真的 Windows 媒體控制只能在 Windows 上手動驗（docs/media.md「要在 Windows 上驗的」）。
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest

from conftest import TOKEN, auth, wait_for
from gesture_toy import config as configmod
from gesture_toy.media import (AUTO, MediaConfig, MediaController, MediaError, MediaTimeout, OPS, UnavailableBackend,
                               indicator, media_orbs)
from gesture_toy.media import apps
from gesture_toy.media.common import SessionInfo
from gesture_toy.media.fake import FULL, FakeBackend, FakeSession, solid_png
from gesture_toy.media.runner import AsyncRunner
from gesture_toy.platform.appwindows import AppWindow, DryRunAppWindows

ROOT = Path(__file__).resolve().parent.parent
YT_TITLE = "Lo-fi - YouTube - Google Chrome"


def yt(**kw) -> FakeSession:
    d = dict(title="影片", artist="頻道", status="playing", position=100.0, duration=600.0, rate=1.0,
             caps=replace(FULL, rate=False))
    d.update(kw)
    return FakeSession("Chrome", **d)


def spotify(**kw) -> FakeSession:
    d = dict(title="歌", artist="歌手", status="paused", position=30.0, duration=200.0, rate=1.0,
             caps=replace(FULL, rate=False))
    d.update(kw)
    return FakeSession("Spotify.exe", **d)


class Clock:
    def __init__(self) -> None:
        self.t = 100.0

    def __call__(self) -> float:
        return self.t


def make(sessions=(), current="", windows=(), fg=None, cfg: MediaConfig | None = None, backend=None, **kw):
    backend = backend or FakeBackend(list(sessions), current=current)
    win = DryRunAppWindows(windows, foreground=fg)
    sent: list[tuple] = []
    ctl = MediaController(backend, win, cfg or MediaConfig(), send_media_key=lambda k: sent.append(tuple(k)),
                          sleep=lambda s: None, **kw)
    return ctl, backend, win, sent


# ---------------------------------------------------------------- 控制哪一個

def test_auto_picks_the_playing_one():
    ctl, *_ = make([spotify(), yt()], current="Spotify.exe")
    assert ctl.snapshot()["current"]["id"] == "Chrome"


def test_auto_prefers_the_windows_current_one_when_several_play():
    ctl, *_ = make([yt(), spotify(status="playing")], current="Spotify.exe")
    assert ctl.snapshot()["current"]["id"] == "Spotify.exe"


def test_auto_falls_back_to_the_most_recently_playing():
    clock = Clock()
    ctl, backend, *_ = make([yt(status="paused"), spotify(status="playing")], current="Chrome", clock=clock)
    assert ctl.snapshot()["current"]["id"] == "Spotify.exe"
    clock.t += 5
    backend.update("Spotify.exe", status="paused")
    # 都停了：最近在播的是 Spotify（不是 Windows 說的「現在的」Chrome）
    assert ctl.snapshot()["current"]["id"] == "Spotify.exe"


def test_auto_with_nothing_at_all():
    ctl, *_ = make([])
    snap = ctl.snapshot()
    assert snap["current"] is None and snap["indicator"]["state"] == "none"
    assert [c["id"] for c in snap["choices"]] == [AUTO]


@pytest.mark.parametrize("target", ["Spotify.exe", "spotify.exe", "spotify"])
def test_pinned_by_app_id_or_by_name(target):
    ctl, *_ = make([yt(), spotify()], cfg=MediaConfig(target=target))
    cur = ctl.snapshot()["current"]
    assert cur["id"] == "Spotify.exe" and cur["name"] == "Spotify"


def test_pinned_player_that_is_not_there_is_named_and_refuses():
    ctl, backend, _, sent = make([yt()], current="Chrome", cfg=MediaConfig(target="spotify"))
    snap = ctl.snapshot()
    assert snap["current"]["source"] == "missing" and snap["current"]["name"] == "Spotify"
    assert any(c["id"] == "spotify" and c["source"] == "missing" for c in snap["choices"])
    r = ctl.run("play_pause")
    assert not r.ok and "Spotify" in r.message and "沒有在播放" in r.message
    assert sent == []  # 固定 Spotify 時不送媒體鍵（會停到 Chrome）
    assert not any(c[0] == "command" for c in backend.calls)


def test_cycling_the_target():
    ctl, *_ = make([yt(), spotify()], current="Chrome")
    seen = []
    for _ in range(3):
        r = ctl.run("target_next")
        assert r.ok
        seen.append(ctl.target_setting)
    assert seen == ["Chrome", "Spotify.exe", AUTO]
    assert ctl.snapshot()["current"]["id"] == "Chrome"


def test_cycling_with_one_player_says_so():
    ctl, *_ = make([yt()])
    r = ctl.run("target_next")
    assert not r.ok and "沒有別的播放器" in r.message


def test_a_session_disappearing():
    ctl, backend, *_ = make([yt(), spotify()], current="Chrome")
    ctl.set_target("Spotify.exe")
    backend.remove("Spotify.exe")
    snap = ctl.snapshot()
    assert snap["current"]["source"] == "missing"
    assert not ctl.run("next").ok
    ctl.set_target(AUTO)
    backend.remove("Chrome")
    assert ctl.snapshot()["current"] is None
    assert not ctl.run("seek_forward").ok


def test_set_target_only_takes_what_is_on_the_list():
    ctl, *_ = make([yt()])
    with pytest.raises(MediaError):
        ctl.set_target("C:/evil.exe")
    with pytest.raises(MediaError):
        ctl.set_target("")
    assert ctl.set_target("vlc")["target"]["setting"] == "vlc"  # apps.py 認得的名字可以（還沒開也可以）
    assert ctl.set_target("chrome")["target"]["setting"] == "Chrome"  # 清單上有：用 Windows 給的那個 id


def test_switching_lasts_until_the_config_changes_the_target():
    ctl, *_ = make([yt(), spotify()])
    ctl.set_target("Spotify.exe")
    ctl.set_config(MediaConfig(seek_seconds=5))  # target 沒變：還是 Spotify
    assert ctl.target_setting == "Spotify.exe"
    ctl.set_config(MediaConfig(target="chrome"))
    assert ctl.target_setting == "chrome"


# ---------------------------------------------------------------- 每個動作（Windows 的媒體控制）

def test_play_pause_toggles():
    ctl, backend, *_ = make([yt()], current="Chrome")
    r = ctl.run("play_pause")
    assert r.ok and r.via == "smtc" and "暫停" in r.message
    assert backend.session("Chrome").status == "paused"
    r = ctl.run("play_pause")
    assert r.ok and "播放" in r.message and backend.session("Chrome").status == "playing"


def test_play_pause_without_a_toggle_uses_play_or_pause():
    ctl, backend, *_ = make([yt(caps=replace(FULL, toggle=False))], current="Chrome")
    assert ctl.run("play_pause").ok
    assert ("command", "Chrome", "pause", None) in backend.calls
    assert ctl.run("play_pause").ok
    assert ("command", "Chrome", "play", None) in backend.calls


@pytest.mark.parametrize("op", ["next", "prev"])
def test_next_and_previous(op):
    ctl, backend, *_ = make([yt()], current="Chrome")
    r = ctl.run(op)
    assert r.ok and ("command", "Chrome", op, None) in backend.calls


def test_seek_moves_by_the_configured_seconds_and_stays_inside_the_track():
    ctl, backend, *_ = make([yt(position=100.0, duration=600.0)], current="Chrome", cfg=MediaConfig(seek_seconds=15))
    r = ctl.run("seek_forward")
    assert r.ok and backend.calls[-1] == ("command", "Chrome", "seek_to", 115.0) and "15 秒" in r.message
    backend.update("Chrome", position=5.0)
    ctl.run("seek_back")
    assert backend.calls[-1] == ("command", "Chrome", "seek_to", 0.0)
    backend.update("Chrome", position=595.0)
    ctl.run("seek_forward")
    assert backend.calls[-1] == ("command", "Chrome", "seek_to", 599.5)


def test_seek_without_a_position_is_not_possible_natively():
    ctl, backend, *_ = make([yt(position=None)], current="Chrome")
    r = ctl.run("seek_forward")
    assert not r.ok and not any(c[0] == "command" for c in backend.calls)


def test_speed_steps_clamps_and_resets():
    ctl, backend, *_ = make([yt(caps=FULL)], current="Chrome", cfg=MediaConfig(speed_step=0.5))
    assert ctl.run("faster").ok and backend.calls[-1] == ("command", "Chrome", "rate", 1.5)
    backend.update("Chrome", rate=3.8)
    assert ctl.run("faster").ok and backend.calls[-1] == ("command", "Chrome", "rate", 4.0)
    backend.update("Chrome", rate=0.5)
    assert ctl.run("slower").ok and backend.calls[-1] == ("command", "Chrome", "rate", 0.25)
    assert ctl.run("speed_reset").ok and backend.calls[-1] == ("command", "Chrome", "rate", 1.0)


def test_value_ops_are_range_checked():
    ctl, backend, *_ = make([yt(caps=FULL)], current="Chrome")
    assert ctl.run("seek_to", 42.0).ok and backend.calls[-1] == ("command", "Chrome", "seek_to", 42.0)
    assert ctl.run("rate", 2.0).ok and backend.calls[-1] == ("command", "Chrome", "rate", 2.0)
    for op, v in (("rate", 9.0), ("rate", None), ("seek_to", -1.0)):
        assert not ctl.run(op, v).ok
    assert not ctl.run("rm -rf").ok


def test_a_missing_capability_says_how_to_get_it_and_sends_nothing():
    ctl, backend, win, sent = make([yt()], current="Chrome", windows=[AppWindow(10, "chrome.exe", YT_TITLE)])
    r = ctl.run("faster")
    assert not r.ok and "不接受加速" in r.message and "fallback_keys" in r.message
    assert win.calls == [] and sent == [] and not any(c[0] == "command" for c in backend.calls)


def test_a_player_that_refuses_falls_back_to_the_media_key_only_when_it_is_the_current_one():
    ctl, backend, _, sent = make([yt(accept=False)], current="Chrome")
    r = ctl.run("play_pause")
    assert r.ok and r.via == "media_key" and sent == [("playpause",)]
    ctl2, backend2, _, sent2 = make([yt(accept=False), spotify()], current="Spotify.exe")
    r = ctl2.run("next")  # 媒體鍵會到 Spotify（Windows 的「現在的」），不是我們挑的 Chrome
    assert not r.ok and "沒有接受" in r.message and sent2 == []


def test_without_a_backend_the_media_keys_still_work():
    ctl, _, _, sent = make(backend=UnavailableBackend("少了套件"))
    snap = ctl.snapshot()
    assert snap["available"] is False and snap["reason"] == "少了套件"
    assert snap["ops"]["play_pause"]["media_key"] and not snap["ops"]["seek_forward"]["media_key"]
    for op, key in (("play_pause", "playpause"), ("next", "nexttrack"), ("prev", "prevtrack")):
        r = ctl.run(op)
        assert r.ok and r.via == "media_key" and sent[-1] == (key,)
    r = ctl.run("seek_forward")
    assert not r.ok and "少了套件" in r.message


def test_backend_errors_become_messages():
    ctl, backend, *_ = make([yt()], current="Chrome")
    ctl.snapshot()
    backend.fail_with = MediaTimeout("Windows 的媒體控制超過 2.5 秒沒有回應")
    snap = ctl.snapshot()  # 先用上一次看到的
    assert snap["current"]["id"] == "Chrome" and "沒有回應" in snap["reason"]
    r = ctl.run("seek_forward")
    assert not r.ok and "沒有回應" in r.message
    r = ctl.run("next")  # 播放器是 Windows 的「現在的」那一個：媒體鍵照樣是最後一招
    assert r.ok and r.via == "media_key"


# ---------------------------------------------------------------- 退回快捷鍵：焦點與按鍵順序

def yt_keys(cfg=None, **kw):
    return make([yt(**kw)], current="Chrome", windows=[AppWindow(10, "chrome.exe", YT_TITLE)], fg=5,
                cfg=cfg or MediaConfig(fallback_keys=("faster", "slower", "speed_reset", "seek_forward", "seek_back")))


def test_youtube_speed_switches_to_the_tab_presses_shift_period_and_comes_back():
    ctl, backend, win, sent = yt_keys()
    r = ctl.run("faster")
    assert r.ok and r.via == "keys" and "用快捷鍵 Shift + ." in r.message
    assert win.calls == [("focus", 10), ("keys", 10, ("shift", "period")), ("focus", 5)]
    assert win.fg == 5 and sent == []


def test_youtube_speed_step_becomes_several_presses():
    ctl, _, win, _ = yt_keys(MediaConfig(speed_step=0.5, fallback_keys=("slower",)))
    assert ctl.run("slower").ok
    assert [c for c in win.calls if c[0] == "keys"] == [("keys", 10, ("shift", "comma"))] * 2


def test_youtube_back_to_normal_speed_counts_from_the_reported_rate():
    ctl, _, win, _ = yt_keys(rate=1.5)
    r = ctl.run("speed_reset")
    assert r.ok and [c[2] for c in win.calls if c[0] == "keys"] == [("shift", "comma")] * 2
    ctl2, _, win2, _ = yt_keys(rate=1.0)
    r = ctl2.run("speed_reset")
    assert r.ok and "已經是正常速度" in r.message and win2.calls == []


@pytest.mark.parametrize("seconds, keys", [(10, [("l",)]), (5, [("right",)]), (30, [("l",)] * 3)])
def test_youtube_seek_picks_the_closest_shortcut(seconds, keys):
    ctl, _, win, _ = yt_keys(MediaConfig(seek_seconds=seconds, fallback_keys=("seek_forward",)),
                             caps=replace(FULL, seek=False, rate=False))
    assert ctl.run("seek_forward").ok
    assert [c[2] for c in win.calls if c[0] == "keys"] == keys


def test_native_wins_over_keys():
    ctl, backend, win, _ = yt_keys()  # Chrome 接受跳到某個位置：不必切視窗
    r = ctl.run("seek_forward")
    assert r.ok and r.via == "smtc" and win.calls == []


def test_keys_only_when_the_youtube_tab_is_in_front():
    ctl, _, win, _ = make([yt()], current="Chrome", fg=5, cfg=MediaConfig(fallback_keys=("faster",)),
                          windows=[AppWindow(10, "chrome.exe", "信箱 - Google Chrome")])
    r = ctl.run("faster")
    assert not r.ok and "YouTube 要是那個視窗目前的分頁" in r.message and win.calls == []


def test_keys_are_not_sent_when_windows_refuses_the_focus():
    ctl, _, win, _ = yt_keys()
    win.refuse.add(10)
    r = ctl.run("faster")
    assert not r.ok and "叫不到前景" in r.message
    assert win.calls == [("focus", 10)] and win.fg == 5


def test_a_minimized_window_is_minimized_again():
    ctl, _, win, _ = make([yt()], current="Chrome", fg=5, cfg=MediaConfig(fallback_keys=("faster",)),
                          windows=[AppWindow(10, "chrome.exe", YT_TITLE, minimized=True)])
    assert ctl.run("faster").ok
    assert win.calls == [("focus", 10), ("keys", 10, ("shift", "period")), ("minimize", 10), ("focus", 5)]


def test_no_switching_when_the_window_is_already_in_front():
    ctl, _, win, _ = make([yt()], current="Chrome", fg=10, cfg=MediaConfig(fallback_keys=("faster",)),
                          windows=[AppWindow(10, "chrome.exe", YT_TITLE)])
    assert ctl.run("faster").ok
    assert win.calls == [("keys", 10, ("shift", "period"))]


def test_focus_stolen_in_the_middle_stops_typing():
    ctl, _, win, _ = yt_keys(MediaConfig(speed_step=0.75, fallback_keys=("faster",)))
    real = win.send_keys

    def steal(keys):
        real(keys)
        win.fg = 99  # 別的程式搶走了

    win.send_keys = steal
    r = ctl.run("faster")
    assert not r.ok and "只按了 1 下" in r.message
    assert [c for c in win.calls if c[0] == "keys"] == [("keys", 10, ("shift", "period"))]
    assert win.calls[-1] == ("focus", 5)


def test_a_failing_key_press_still_returns_the_focus():
    ctl, _, win, _ = yt_keys()

    def boom(keys):
        raise RuntimeError("UIPI")

    win.send_keys = boom
    r = ctl.run("faster")
    assert not r.ok and "送不出去" in r.message and win.calls[-1] == ("focus", 5)


def test_only_one_key_sequence_at_a_time():
    ctl, _, win, _ = yt_keys()
    assert ctl._keys_lock.acquire(blocking=False)
    try:
        r = ctl.run("faster")
    finally:
        ctl._keys_lock.release()
    assert not r.ok and "還在送" in r.message and win.calls == []


def test_vlc_without_media_control_is_driven_by_its_own_shortcuts():
    vlc = AppWindow(20, "vlc.exe", "movie.mkv - VLC media player")
    ctl, _, win, _ = make([yt()], current="Chrome", windows=[vlc], fg=5,
                          cfg=MediaConfig(target="vlc", fallback_keys=tuple(OPS)))
    snap = ctl.snapshot()
    assert snap["current"]["source"] == "window" and snap["current"]["name"] == "VLC"
    assert any(c["id"] == "vlc" and c["source"] == "window" for c in snap["choices"])
    assert snap["ops"]["seek_forward"] == {"native": False, "keys": True, "media_key": False}
    for op, keys in (("play_pause", [("space",)]), ("seek_forward", [("alt", "right")]),
                     ("faster", [("rbracket",)] * 2), ("speed_reset", [("equal",)])):
        win.calls.clear()
        r = ctl.run(op)
        assert r.ok and r.via == "keys", (op, r.message)
        assert win.calls == [("focus", 20)] + [("keys", 20, k) for k in keys] + [("focus", 5)], op


def test_vlc_pinned_without_the_fallback_explains_why():
    ctl, _, win, _ = make([], windows=[AppWindow(20, "vlc.exe", "VLC media player")], cfg=MediaConfig(target="vlc"))
    r = ctl.run("play_pause")
    assert not r.ok and "fallback_keys" in r.message and win.calls == []


def test_spotify_has_no_shortcuts_on_purpose():
    assert apps.BY_KEY["spotify"].keys == {}


def test_every_shortcut_is_a_known_key():
    from gesture_toy.platform import keys as keymod

    for spec in apps.APPS:
        for op, plan in spec.keys.items():
            assert op in OPS, (spec.key, op)
            for _, combo in plan.options:
                assert all(keymod.lookup(k) for k in combo), (spec.key, op, combo)


@pytest.mark.parametrize("app_id, name", [
    ("Chrome", "Chrome"), ("MSEdge", "Edge"), ("Spotify.exe", "Spotify"), ("308046B0AF4A39CB", "Firefox"),
    ("Microsoft.ZuneMusic_8wekyb3d8bbwe!Microsoft.ZuneMusic", "媒體播放器"),
    ("Contoso.Player_abc123!App", "App"), ("C:\\Apps\\Some Player\\player.exe", "player"),
])
def test_friendly_names(app_id, name):
    assert apps.friendly(app_id) == name


def test_youtube_in_the_name_when_the_tab_is_in_front():
    ctl, *_ = make([yt()], windows=[AppWindow(10, "chrome.exe", YT_TITLE)])
    assert ctl.snapshot()["current"]["name"] == "Chrome（YouTube）"


# ---------------------------------------------------------------- 執行緒、逾時：不卡住

def test_the_runner_times_out_and_keeps_serving():
    import asyncio

    runner = AsyncRunner("test")
    try:
        async def slow():
            await asyncio.sleep(5)

        async def quick(x):
            return x * 2

        t0 = time.monotonic()
        with pytest.raises(MediaTimeout):
            runner.call(slow, timeout=0.2)
        assert time.monotonic() - t0 < 1.0
        assert runner.call(quick, 21, timeout=1.0) == 42
        assert runner._thread is not threading.current_thread()
    finally:
        runner.close()
    with pytest.raises(MediaError):
        runner.call(quick, 1, timeout=1.0)


def test_the_runner_refuses_to_wait_on_itself():
    runner = AsyncRunner("test")
    try:
        async def inner():
            return runner.call(inner, timeout=0.5)

        with pytest.raises(RuntimeError):
            runner.call(inner, timeout=1.0)
    finally:
        runner.close()


def test_a_slow_player_does_not_block_the_gesture_path(runtime):
    runtime.media.backend.delay = 0.6
    runtime.config = configmod.parse(
        '[gestures.bindings]\n"pose.thumbs_up" = "media.play_pause"\n')
    t0 = time.monotonic()
    assert runtime.handle_gesture("pose.thumbs_up") == "media.play_pause"
    assert time.monotonic() - t0 < 0.3  # 動作在 executor 裡跑，鏡頭執行緒不等它
    assert wait_for(lambda: any(c[0] == "command" for c in runtime.media.backend.calls), 3.0)


def test_changes_are_pushed_once_and_only_when_someone_listens():
    got: list[dict] = []
    listening = [False]
    ctl, backend, *_ = make([yt()], publish=got.append, listening=lambda: listening[0], debounce=0.05)
    backend.update("Chrome", status="paused")
    time.sleep(0.15)
    assert got == []
    listening[0] = True
    for _ in range(5):
        backend.update("Chrome", title="換歌")
    assert wait_for(lambda: got, 1.0)
    time.sleep(0.15)
    assert len(got) == 1 and got[0]["type"] == "media" and got[0]["current"]["title"] == "換歌"
    ctl.close()


# ---------------------------------------------------------------- 球上的「正在播放」

def test_indicator_states():
    s = lambda status: SessionInfo("x", status=status)  # noqa: E731
    assert indicator([]) == "none"
    assert indicator([s("stopped"), s("closed")]) == "none"
    assert indicator([s("paused")]) == "paused"
    assert indicator([s("paused"), s("playing")]) == "playing"


def test_media_orbs_are_found_by_what_they_hold_not_by_id(example_config):
    assert media_orbs(example_config) == ["media"]  # 預設的「媒體」：裡面是媒體鍵
    cfg = configmod.parse("""
[launcher]
items = ["tunes", "sub", "plain"]
[[actions]]
id = "tunes"
type = "menu"
label = "我的音樂"
items = ["media.play_pause", "media.seek_forward"]
[[actions]]
id = "sub"
type = "menu"
label = "東西"
items = ["inner"]
[[actions]]
id = "inner"
type = "menu"
label = "裡面"
items = ["media.next"]
[[actions]]
id = "plain"
type = "menu"
label = "網路"
items = ["w"]
[[actions]]
id = "w"
type = "url"
label = "w"
url = "https://example.com/"
""")
    assert media_orbs(cfg) == ["tunes", "sub"]


def test_snapshot_carries_the_indicator_for_the_orbs():
    ctl, backend, *_ = make([yt()], media_menus=lambda: ["media"])
    ind = ctl.snapshot()["indicator"]
    assert ind == {"state": "playing", "orbs": ["media"], "app": "chrome", "name": "Chrome"}
    backend.update("Chrome", status="paused")
    assert ctl.snapshot()["indicator"]["state"] == "paused"


# ---------------------------------------------------------------- 設定

def test_media_section_defaults_and_values():
    assert configmod.parse("").media == MediaConfig()
    cfg = configmod.parse('[media]\ntarget = "Spotify.exe"\nseek_seconds = 5\nspeed_step = 0.1\n'
                          'fallback_keys = ["slower", "faster"]\n').media
    assert cfg == MediaConfig(target="Spotify.exe", seek_seconds=5.0, speed_step=0.1, fallback_keys=("faster", "slower"))
    assert configmod.parse("[media]\nfallback_keys = true\n").media.fallback_keys == OPS


@pytest.mark.parametrize("text, problem", [
    ('[media]\nfallback_keys = ["fastr"]', "是不是 'faster'"),
    ('[media]\nfallback_keys = "yes"', "true／false"),
    ("[media]\nseek_seconds = 0", "seek_seconds"),
    ("[media]\nspeed_step = 2", "speed_step"),
    ("[media]\ntarget = 3", "target"),
    ("[media]\nvolume = 3", "不認得的欄位 'volume'"),
    ('[[actions]]\nid = "media.mine"\ntype = "menu"\nlabel = "x"', "保留給內建動作"),
])
def test_media_section_problems(text, problem):
    with pytest.raises(configmod.ConfigError) as e:
        configmod.parse(text)
    assert any(problem in p for p in e.value.problems), e.value.problems


def test_builtin_media_actions_go_into_menus_and_bindings():
    cfg = configmod.parse('[gestures.bindings]\n"pose.thumbs_up" = "media.play_pause"\n'
                          '[[actions]]\nid = "m"\ntype = "menu"\nlabel = "媒體"\nitems = ["media.next", "media.faster"]\n')
    assert cfg.bindings["pose.thumbs_up"] == "media.play_pause"
    assert all(cfg.actions[f"media.{op}"].type == "media" for op in OPS)
    assert cfg.actions["media.target_next"].builtin
    assert cfg.public()["actions"]["media.next"]["label"] == "下一首"


def test_the_seed_uses_the_media_kit_and_old_configs_keep_their_own(example_config):
    """v0.4.0（P5）：0.3.0 種子裡的「提案」採用了——新的種子用內建工具組「媒體」（kit.media，裡面就是 media.*）；
    0.3.0 的設定檔（example_config）自己的「媒體」選單照舊。"""
    seed = configmod.load(ROOT / "config" / "actions.example.toml")
    assert seed.launcher[0] == "kit.media" and media_orbs(seed) == ["kit.media"]
    assert seed.actions["kit.media"].items[:3] == ("media.play_pause", "media.prev", "media.next")
    assert example_config.actions["media"].items == ("play-pause", "next-track", "vol-up", "vol-down", "mute")


# ---------------------------------------------------------------- 動作、API

def test_the_builtin_action_runs_through_the_dispatcher(runtime):
    r = runtime.run_action("media.play_pause", "gesture")
    assert r.ok and "Chrome" in r.message and r.action_type == "media"
    assert runtime.media.backend.session("Chrome").status == "paused"


def test_media_api_needs_the_token(client):
    for method, path in (("GET", "/api/media"), ("POST", "/api/media/command"), ("POST", "/api/media/target"),
                         ("GET", "/api/media/thumbnail")):
        r = client.request(method, path, headers={"Content-Type": "application/json"}, content=b"{}")
        assert r.status_code == 403, path


def test_media_state(client):
    snap = client.get("/api/media", headers=auth()).json()
    assert snap["backend"] == "fake" and snap["demo"] is True
    assert snap["current"]["name"] == "Chrome（YouTube）" and snap["indicator"]["orbs"] == ["media"]


@pytest.mark.parametrize("body", [
    {}, {"op": "rm -rf"}, {"op": "play_pause", "keys": ["alt", "f4"]}, {"op": "play_pause", "value": 3},
    {"op": "seek_to"}, {"op": "seek_to", "value": "10"}, {"op": "seek_to", "value": True},
    {"op": "seek_to", "value": -5}, {"op": "rate", "value": 99}, {"op": "target_next"}, {"op": ["play_pause"]},
])
def test_media_command_validates(client, runtime, body):
    r = client.post("/api/media/command", headers=auth(), content=json.dumps(body))
    assert r.status_code == 422, body
    assert not any(c[0] == "command" for c in runtime.media.backend.calls)


def test_media_command_rejects_nan(client):
    r = client.post("/api/media/command", headers=auth(), content=b'{"op": "seek_to", "value": NaN}')
    assert r.status_code == 422


def test_media_command_runs(client, runtime):
    r = client.post("/api/media/command", headers=auth(), content=json.dumps({"op": "seek_to", "value": 30}))
    assert r.status_code == 200 and r.json()["ok"] is True and r.json()["via"] == "smtc"
    assert r.json()["media"]["current"]["position"] == 30.0
    r = client.post("/api/media/command", headers=auth(), content=json.dumps({"op": "faster"}))
    assert r.status_code == 200 and r.json()["ok"] is False  # 示範的 Chrome 不接受改速度


def test_media_target(client):
    for body in ({}, {"target": 3}, {"target": "C:/x.exe"}, {"target": "auto", "x": 1}, {"target": ""}):
        assert client.post("/api/media/target", headers=auth(), content=json.dumps(body)).status_code == 422, body
    r = client.post("/api/media/target", headers=auth(), content=json.dumps({"target": "Spotify.exe"}))
    assert r.status_code == 200 and r.json()["current"]["name"] == "Spotify"


def _files(*roots: Path) -> set[Path]:
    return {p for root in roots if root.exists() for p in root.rglob("*") if p.is_file()}


def test_thumbnail_comes_from_memory_and_never_touches_the_disk(client, runtime, tmp_path, isolated_home):
    before = _files(tmp_path, isolated_home)
    r = client.get("/api/media/thumbnail", headers=auth())
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert r.content.startswith(b"\x89PNG") and "sandbox" in r.headers["content-security-policy"]
    assert _files(tmp_path, isolated_home) == before


def test_thumbnail_that_is_not_an_image_is_refused():
    ctl, backend, *_ = make([yt(thumbnail=(b"<script>alert(1)</script>", "image/png"))])
    assert ctl.thumbnail() is None
    backend.update("Chrome", thumbnail=(solid_png(1, 2, 3), "text/html"))
    assert ctl.thumbnail()[1] == "image/png"  # 種類看檔頭，不信播放器說的


def test_media_code_never_writes_files():
    """縮圖、狀態只在記憶體：媒體控制的程式裡沒有任何寫檔的呼叫。"""
    import re

    files = sorted((ROOT / "gesture_toy" / "media").glob("*.py")) + [
        ROOT / "gesture_toy" / "platform" / "media_smtc.py", ROOT / "gesture_toy" / "platform" / "appwindows.py"]
    forbidden = re.compile(r"\b(open\(|write_bytes|write_text|tempfile|NamedTemporaryFile|shutil\.copy)")
    hits = [f.name for f in files if forbidden.search(f.read_text(encoding="utf-8"))]
    assert not hits, hits


def test_dry_run_runtime_uses_the_labelled_demo(runtime):
    snap = runtime.media.snapshot()
    assert snap["demo"] and [s["name"] for s in snap["sessions"]] == ["Chrome（YouTube）", "Spotify"]
    assert TOKEN not in json.dumps(snap)
