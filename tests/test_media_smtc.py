"""Windows 的媒體控制（platform/media_smtc.py）在 Linux 上能驗的部分：用一組假的 ``winrt`` 模組（跟 PyWinRT 4.x 一樣的
snake_case 名字、可以 await 的非同步呼叫、add_/remove_ 事件）跑過 WinRTBackend 的每一條路。

真的 WinRT（Windows 的 SMTC 服務、Chrome／Spotify 真的接不接受）只能在 Windows 上驗：docs/media.md「要在 Windows 上驗的」。
"""

from __future__ import annotations

import asyncio
import sys
import time
import types
from datetime import datetime, timedelta, timezone

import pytest

from gesture_toy.media import MediaError, MediaTimeout
from gesture_toy.platform import appwindows
from gesture_toy.platform import media_smtc
from gesture_toy.platform.media_smtc import TICKS, WinRTBackend, timeline

NOW = datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)


class Op:
    """假的 IAsyncOperation：可以 await；``delay`` 秒後才好（測逾時）。"""

    def __init__(self, value, delay: float = 0.0) -> None:
        self.value, self.delay = value, delay

    def __await__(self):
        if self.delay:
            yield from asyncio.sleep(self.delay).__await__()
        return self.value


class Event:
    def __init__(self) -> None:
        self.handlers: dict[int, object] = {}
        self.n = 0

    def add(self, fn):
        self.n += 1
        self.handlers[self.n] = fn
        return self.n

    def remove(self, token):
        self.handlers.pop(token, None)

    def fire(self, sender=None):
        for fn in list(self.handlers.values()):
            fn(sender, object())


def ns(**kw):
    return types.SimpleNamespace(**kw)


class FakeStream:
    def __init__(self, data: bytes, kind: str) -> None:
        self.data, self.content_type, self.size, self.closed = data, kind, len(data), False

    def read_async(self, buf, count, options):
        buf.fill(self.data[:count])
        return Op(buf)

    def close(self):
        self.closed = True


class FakeBuffer(bytearray):
    """假的 ``Buffer``：跟 PyWinRT 的一樣支援 buffer protocol，``length`` 是讀到的長度。"""

    def __init__(self, capacity: int) -> None:
        super().__init__(capacity)
        self.length = 0

    def fill(self, data: bytes) -> None:
        self[: len(data)] = data
        self.length = len(data)


class Session:
    def __init__(self, app_id: str, status: int = 4, *, title="歌", artist="歌手", position=10.0, start=0.0,
                 end=200.0, rate=1.0, seek=True, thumb: bytes | None = b"\x89PNG\r\n\x1a\nxx", delay=0.0) -> None:
        self.source_app_user_model_id = app_id
        self.status, self.title, self.artist = status, title, artist
        self.position, self.start, self.end, self.rate, self.seek = position, start, end, rate, seek
        self.thumb, self.delay = thumb, delay
        self.calls: list[tuple] = []
        self.events = {k: Event() for k in ("playback", "timeline", "props")}
        self.streams: list[FakeStream] = []

    # 讀
    def get_playback_info(self):
        c = ns(is_play_enabled=True, is_pause_enabled=True, is_play_pause_toggle_enabled=True, is_next_enabled=True,
               is_previous_enabled=False, is_playback_position_enabled=self.seek, is_playback_rate_enabled=False,
               is_stop_enabled=True)
        return ns(controls=c, playback_status=self.status, playback_rate=self.rate)

    def get_timeline_properties(self):
        return ns(start_time=timedelta(seconds=self.start), end_time=timedelta(seconds=self.end),
                  position=timedelta(seconds=self.position), last_updated_time=NOW - timedelta(seconds=2))

    def try_get_media_properties_async(self):
        ref = None
        if self.thumb is not None:
            def open_read_async():
                s = FakeStream(self.thumb, "image/png")
                self.streams.append(s)
                return Op(s)
            ref = ns(open_read_async=open_read_async)
        return Op(ns(title=self.title, artist=self.artist, album_title="專輯", thumbnail=ref))

    # 指令
    def _cmd(self, name, *args):
        self.calls.append((name, *args))
        return Op(True, self.delay)

    def try_toggle_play_pause_async(self): return self._cmd("toggle")
    def try_play_async(self): return self._cmd("play")
    def try_pause_async(self): return self._cmd("pause")
    def try_skip_next_async(self): return self._cmd("next")
    def try_skip_previous_async(self): return self._cmd("prev")
    def try_change_playback_position_async(self, ticks): return self._cmd("position", ticks)
    def try_change_playback_rate_async(self, rate): return self._cmd("rate", rate)

    # 事件
    def add_playback_info_changed(self, fn): return self.events["playback"].add(fn)
    def remove_playback_info_changed(self, t): self.events["playback"].remove(t)
    def add_timeline_properties_changed(self, fn): return self.events["timeline"].add(fn)
    def remove_timeline_properties_changed(self, t): self.events["timeline"].remove(t)
    def add_media_properties_changed(self, fn): return self.events["props"].add(fn)
    def remove_media_properties_changed(self, t): self.events["props"].remove(t)


class Manager:
    instance: "Manager | None" = None
    delay = 0.0

    def __init__(self) -> None:
        self.sessions: list[Session] = []
        self.current: Session | None = None
        self.changed = Event()
        self.current_changed = Event()

    @classmethod
    def request_async(cls):
        cls.instance = cls.instance or cls()
        return Op(cls.instance, cls.delay)

    def get_sessions(self): return list(self.sessions)
    def get_current_session(self): return self.current
    def add_sessions_changed(self, fn): return self.changed.add(fn)
    def remove_sessions_changed(self, t): self.changed.remove(t)
    def add_current_session_changed(self, fn): return self.current_changed.add(fn)
    def remove_current_session_changed(self, t): self.current_changed.remove(t)


@pytest.fixture
def winrt(monkeypatch):
    """假的 winrt 套件（PyWinRT 4.x 的模組名稱）放進 sys.modules。"""
    Manager.instance = None
    Manager.delay = 0.0
    mods = {name: types.ModuleType(name) for name in (
        "winrt", "winrt.windows", "winrt.windows.media", "winrt.windows.media.control",
        "winrt.windows.storage", "winrt.windows.storage.streams")}
    mods["winrt.windows.media.control"].GlobalSystemMediaTransportControlsSessionManager = Manager
    mods["winrt.windows.storage.streams"].Buffer = FakeBuffer
    mods["winrt.windows.storage.streams"].InputStreamOptions = ns(READ_AHEAD=2)
    for name, mod in mods.items():
        monkeypatch.setitem(sys.modules, name, mod)
    mgr = Manager()
    Manager.instance = mgr
    return mgr


@pytest.fixture
def backend(winrt):
    b = WinRTBackend(timeout=0.5)
    yield b
    b.close()


def test_sessions_with_capabilities_status_and_timeline(winrt, backend):
    yt = Session("Chrome", 4, title="影片", position=60.0, rate=2.0)
    sp = Session("Spotify.exe", 5, position=30.0, seek=False, thumb=None)
    dup = Session("Chrome", 5)
    winrt.sessions, winrt.current = [yt, sp, dup], sp
    got = {s.app_id: s for s in backend.sessions()}
    assert list(got) == ["Chrome", "Spotify.exe"]  # 同一個 app id 只留第一個
    c = got["Chrome"]
    assert c.status == "playing" and c.title == "影片" and c.artist == "歌手" and c.album == "專輯"
    assert c.caps.toggle and c.caps.seek and not c.caps.prev and not c.caps.rate
    assert c.duration == 200.0 and c.position > 60.0 and c.has_thumbnail and not c.current
    s = got["Spotify.exe"]
    assert s.status == "paused" and s.current and not s.caps.seek and not s.has_thumbnail


def test_timeline_extrapolates_only_while_playing():
    tl = ns(start_time=timedelta(0), end_time=timedelta(seconds=100), position=timedelta(seconds=10),
            last_updated_time=NOW - timedelta(seconds=5))
    assert timeline(tl, "playing", 2.0, now=NOW) == (20.0, 100.0, 0.0)
    assert timeline(tl, "paused", 2.0, now=NOW) == (10.0, 100.0, 0.0)
    naive = ns(start_time=timedelta(0), end_time=timedelta(seconds=100), position=timedelta(seconds=99),
               last_updated_time=(NOW - timedelta(seconds=30)).replace(tzinfo=None))
    assert timeline(naive, "playing", 1.0, now=NOW)[0] == 100.0  # 不超過總長；沒有時區的當成 UTC
    empty = ns(start_time=timedelta(0), end_time=timedelta(0), position=timedelta(0), last_updated_time=NOW)
    assert timeline(empty, "playing", 1.0, now=NOW)[:2] == (None, None)  # 沒有時間軸的播放器
    assert timeline(object(), "playing", 1.0)[:2] == (None, None)


@pytest.mark.parametrize("op, value, call", [
    ("toggle", None, ("toggle",)), ("play", None, ("play",)), ("pause", None, ("pause",)),
    ("next", None, ("next",)), ("prev", None, ("prev",)), ("rate", 1.25, ("rate", 1.25)),
    ("seek_to", 12.5, ("position", int(12.5 * TICKS))),
])
def test_commands_map_to_the_try_async_calls(winrt, backend, op, value, call):
    s = Session("Chrome")
    winrt.sessions = [s]
    assert backend.command("Chrome", op, value) is True
    assert s.calls == [call]


def test_seek_adds_the_timeline_start_back(winrt, backend):
    s = Session("Chrome", start=5.0, position=15.0, end=205.0)
    winrt.sessions = [s]
    assert backend.sessions()[0].position >= 10.0
    backend.command("Chrome", "seek_to", 20.0)
    assert s.calls == [("position", 25 * TICKS)]


def test_unknown_session_or_op(winrt, backend):
    winrt.sessions = [Session("Chrome")]
    with pytest.raises(MediaError):
        backend.command("Spotify.exe", "toggle")
    with pytest.raises(MediaError):
        backend.command("Chrome", "explode")


def test_thumbnail_is_read_into_memory_once_per_track(winrt, backend):
    s = Session("Chrome", thumb=b"\x89PNG\r\n\x1a\n" + b"x" * 50)
    winrt.sessions = [s]
    data, kind = backend.thumbnail("Chrome")
    assert data == s.thumb and kind == "image/png"
    assert backend.thumbnail("Chrome")[0] == s.thumb
    assert len(s.streams) == 1 and s.streams[0].closed  # 同一首：不重讀；讀完關掉


def test_a_stuck_call_times_out_and_the_next_one_works(winrt, backend):
    s = Session("Chrome", delay=5.0)
    winrt.sessions = [s]
    t0 = time.monotonic()
    with pytest.raises(MediaTimeout):
        backend.command("Chrome", "toggle")
    assert time.monotonic() - t0 < 1.5
    s.delay = 0.0
    assert backend.command("Chrome", "next") is True


def test_winrt_events_reach_the_listener_and_new_sessions_are_picked_up(winrt, backend):
    hits = []
    backend.set_listener(lambda: hits.append(1))
    s = Session("Chrome")
    winrt.sessions = [s]
    backend.sessions()
    s.events["playback"].fire()
    deadline = time.monotonic() + 2
    while not hits and time.monotonic() < deadline:
        time.sleep(0.01)
    assert hits
    s.title = "換歌"
    s.events["props"].fire()
    time.sleep(0.1)
    assert backend.sessions()[0].title == "換歌"  # 標題變了才重讀
    winrt.sessions = [s, Session("Spotify.exe")]
    winrt.changed.fire()
    time.sleep(0.1)
    assert [x.app_id for x in backend.sessions()] == ["Chrome", "Spotify.exe"]
    assert len(s.events["playback"].handlers) == 1  # 重掛事件時舊的先拿掉


def test_close_removes_every_handler(winrt, backend):
    s = Session("Chrome")
    winrt.sessions = [s]
    backend.sessions()
    backend.close()
    assert not winrt.changed.handlers and not winrt.current_changed.handlers
    assert not any(e.handlers for e in s.events.values())


def test_missing_package_is_explained(monkeypatch):
    monkeypatch.setitem(sys.modules, "winrt", None)  # import winrt → ModuleNotFoundError
    b = WinRTBackend()
    ok, why = b.available()
    assert not ok and media_smtc.PACKAGE in why
    with pytest.raises(MediaError):
        b.sessions()
    b.close()


def test_the_module_imports_without_winrt():
    """Linux、macOS、selftest 都會 import 它：winrt 只在函式裡 import。"""
    import importlib

    assert "winrt" not in (importlib.import_module("gesture_toy.platform.media_smtc").__dict__)


def test_selftest_reports_media_control(monkeypatch, winrt):
    from gesture_toy import selftest
    from gesture_toy.doctor import FAIL, INFO, OK, Report

    monkeypatch.setattr(selftest, "check_uia", lambda r: None)  # 另外測（test_selftest_reports_ui_automation）
    lines: list[str] = []
    r = Report(lines.append)
    selftest.check_media(r, system="posix")
    assert r.counts[INFO] == 1
    selftest.check_media(r, system="nt")
    assert r.counts[OK] == 1  # 假的 winrt 載得起來
    monkeypatch.setitem(sys.modules, "winrt.windows.media.control", None)
    monkeypatch.setattr(selftest.paths, "frozen", lambda: True)
    selftest.check_media(r, system="nt")
    assert r.counts[FAIL] == 1 and "does not load in the app" in "\n".join(lines)


# ---------------------------------------------------------------- 找視窗、切焦點（platform/appwindows.py）

def test_app_windows_per_platform():
    from gesture_toy.platform import DryRunPlatform

    assert isinstance(appwindows.for_platform(DryRunPlatform()), appwindows.DryRunAppWindows)
    fake_win = types.SimpleNamespace(dry_run=False, name="windows", api=object())
    assert isinstance(appwindows.for_platform(fake_win), appwindows.WindowsAppWindows)
    mac = appwindows.MacAppWindows()
    assert mac.find(["vlc.exe"]) is None and mac.foreground() is None
    with pytest.raises(NotImplementedError):
        mac.send_keys(["space"])


def test_dry_run_windows_match_by_exe_and_title():
    w = appwindows.DryRunAppWindows([appwindows.AppWindow(1, "chrome.exe", "信箱 - Google Chrome"),
                                     appwindows.AppWindow(2, "Chrome.exe", "歌 - YouTube - Google Chrome")])
    assert w.find(["chrome.exe"]).handle == 1
    assert w.find(["chrome.exe"], ["youtube"]).handle == 2
    assert w.find(["vlc.exe"]) is None
    with pytest.raises(ValueError):
        w.send_keys(["nope"])


def test_selftest_reports_ui_automation(monkeypatch):
    from gesture_toy import selftest
    from gesture_toy.doctor import FAIL, OK, WARN, Report

    lines: list[str] = []
    r = Report(lines.append)
    monkeypatch.setitem(sys.modules, "comtypes", types.SimpleNamespace(__version__="1.5.0"))
    selftest.check_uia(r)
    assert r.counts[OK] == 1 and "comtypes 1.5.0" in lines[-1]
    monkeypatch.setitem(sys.modules, "comtypes", None)  # 沒裝
    selftest.check_uia(r)
    assert r.counts[WARN] == 1
    monkeypatch.setattr(selftest.paths, "frozen", lambda: True)
    selftest.check_uia(r)
    assert r.counts[FAIL] == 1  # exe 裡少了它＝打包壞了
