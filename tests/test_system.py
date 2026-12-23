"""P3（gesture_toy/system.py、platform/overlay.py）：鎖定、睡眠、安全桌面、全螢幕遊戲、系統管理員的視窗、前景視窗、游標旁的光圈。

全部用 DryRunPlatform（``emit_session`` 模擬 Windows 的通知；``foreground``／``elevated``／``fullscreen``／``secure`` 可以改）
與假的 overlay backend：不碰真的視窗、真的鏡頭。真的 Win32（WTS 通知、權限等級、分層視窗）在 tests/test_win32.py 用假的 DLL 驗，
真的畫面只能在 Windows 上看（docs/plans/v040-experience.md §11.5）。
"""

from __future__ import annotations

import ctypes
import logging
from dataclasses import replace
from types import SimpleNamespace

import pytest

from gesture_toy import config as configmod
from gesture_toy import system as sysmod
from gesture_toy.platform import overlay as ov
from gesture_toy.platform.base import Foreground
from gesture_toy.platform.dryrun import DryRunPlatform
from gesture_toy.runtime import WINDOW_TITLE, Runtime

from conftest import PORT, TOKEN, wait_for

MINI = """
[[actions]]
id = "copy"
type = "hotkey"
label = "複製"
keys = ["ctrl", "c"]

[[actions]]
id = "play"
type = "hotkey"
label = "播放"
keys = ["playpause"]

[[actions]]
id = "site"
type = "url"
label = "網站"
url = "https://example.com"

[gestures.bindings]
"pose.thumbs_up" = "copy"
"pose.v_sign" = "site"

[air_mouse]
enabled = true
"""


def make(tmp_path, platform, text: str = MINI, **kw) -> Runtime:
    return Runtime(configmod.parse(text), platform, token=TOKEN, port=PORT, home=tmp_path, **kw)


def capture(r: Runtime) -> list[dict]:
    got: list[dict] = []
    real = r.hub.publish
    r.hub.publish = lambda ev: (got.append(ev), real(ev))[1]
    return got


def system_events(got):
    return [e for e in got if e["type"] == "system"]


def hotkeys(platform):
    return [c for c in platform.calls if c[0] == "hotkey"]


@pytest.fixture
def rt(tmp_path, platform):
    r = make(tmp_path, platform)
    yield r
    r.shutdown()


@pytest.fixture
def cam(tmp_path, platform):
    """鏡頭真的開著（--fake-camera 的合成手），空中滑鼠也開著。"""
    r = make(tmp_path, platform, fake_camera=True)
    r.start()
    assert wait_for(lambda: r.camera_state["state"] == "watching")
    yield r
    r.shutdown()


# ================================================================ 鎖定、睡眠

def test_lock_turns_the_camera_and_the_air_mouse_off_and_lets_go_of_every_button(cam, platform):
    ext = cam.ext["system"]
    assert platform.session_listeners == 1  # start() 開始聽
    cam.air_mouse_set(True)
    cam.air.dragging = True
    cam.air.mouse.button("left", True)  # 拖曳到一半
    got = capture(cam)
    platform.emit_session("lock")
    assert cam.camera_state["state"] == "off"
    assert not cam.air.active and cam.air.mouse.down == set()  # 沒有按著的鍵
    assert any(e["type"] == "air_mouse" and e["op"] == "stop" and e["reason"] == "session" for e in got)
    (ev,) = system_events(got)
    assert ev["session"] == "locked" and ev["paused"] and ev["code"] == "session" and ev["reason"] == "電腦鎖定中"
    assert cam.public_state()["system"] == {"session": "locked", "fullscreen": "none"}
    assert ext.paused_code() == "session"

    platform.emit_session("unlock")  # 鏡頭回到鎖定前的樣子；空中滑鼠不自己重開
    assert wait_for(lambda: cam.camera_state["state"] == "watching")
    assert not cam.air.active
    ev = system_events(got)[-1]
    assert ev["session"] == "active" and not ev["paused"] and ev["reason"] == sysmod.WELCOME_AIR


def test_a_camera_that_was_off_stays_off_after_unlock(rt, platform):
    rt.start()
    got = capture(rt)
    platform.emit_session("lock")
    platform.emit_session("unlock")
    assert rt.camera_state["state"] == "off"
    assert [e["session"] for e in system_events(got)] == ["locked", "active"]
    assert system_events(got)[-1]["reason"] == ""  # 沒有要還原的：不說「歡迎回來」


class RestingCamera:
    """P13 的安靜重試：開不到，狀態是「關」＋原因，執行緒還活著、每 30 秒再試一次（gestures/camera.py）。"""

    def __init__(self) -> None:
        self.stopped = False

    def is_alive(self) -> bool:
        return not self.stopped

    def stop(self) -> None:
        self.stopped = True

    def join(self, timeout=None) -> None:
        pass

    def retry_now(self) -> bool:
        return not self.stopped


def test_a_camera_waiting_to_retry_counts_as_on_around_lock_and_sleep(tmp_path, platform):
    """「關＋原因」＝還想開著（P13）：鎖定時停掉重試（不能在鎖定畫面前面自己打開），解鎖時開回來。"""
    r = make(tmp_path, platform, fake_camera=True)
    try:
        r.start()
        resting = RestingCamera()
        r._camera = resting
        r.camera_state = {"state": "off", "message": "鏡頭被別的程式用著（可能是視訊會議）。每 30 秒安靜地再試一次"}
        assert sysmod.camera_wanted(r.camera_state) and not sysmod.camera_wanted({"state": "off", "message": ""})
        got = capture(r)
        for back in ("unlock", "resume"):
            platform.emit_session("lock" if back == "unlock" else "sleep")
            assert resting.stopped and r._camera is None  # 重試停了
            assert r.camera_state == {"state": "off", "message": ""}
            platform.emit_session(back)
            assert wait_for(lambda: r.camera_state["state"] == "watching")  # 開回來（不是當成人自己關的）
            assert system_events(got)[-1]["reason"] == sysmod.WELCOME
            r.camera_off()  # 下一輪從同一個「重試中」開始
            resting = RestingCamera()
            r._camera = resting
            r.camera_state = {"state": "off", "message": "開不到鏡頭。每 30 秒安靜地再試一次"}
    finally:
        r.shutdown()


def test_sleep_while_locked_waits_for_both_to_come_back(cam, platform):
    got = capture(cam)
    platform.emit_session("sleep")
    platform.emit_session("lock")      # 睡著時又鎖定（醒來先看到鎖定畫面）
    platform.emit_session("resume")
    assert cam.camera_state["state"] == "off" and cam.ext["system"].session == "locked"
    platform.emit_session("unlock")
    assert wait_for(lambda: cam.camera_state["state"] == "watching")
    assert [e["session"] for e in system_events(got)] == ["asleep", "locked", "active"]
    assert system_events(got)[-1]["reason"] == sysmod.WELCOME


def test_stray_and_repeated_session_events_are_harmless(cam, platform, caplog):
    got = capture(cam)
    platform.emit_session("resume")   # 沒睡就醒（兩種喚醒都來了）
    platform.emit_session("unlock")   # 沒鎖就解鎖
    cam.ext["system"].on_session("reboot")
    assert cam.camera_state["state"] == "watching" and not system_events(got)
    platform.emit_session("lock")
    platform.emit_session("lock")
    platform.emit_session("unlock")
    assert wait_for(lambda: cam.camera_state["state"] == "watching")


def test_gestures_do_nothing_while_locked(rt, platform):
    rt.start()
    got = capture(rt)
    platform.emit_session("lock")
    rt.handle_gesture("pose.thumbs_up")  # 執行是丟到背景的；略過的根本不會丟
    (ev,) = [e for e in got if e["type"] == "gesture"]
    assert ev["suppressed"] == "session" and ev["why"] == "電腦鎖定中"
    assert not hotkeys(platform)


def test_shutdown_stops_listening(tmp_path, platform):
    r = make(tmp_path, platform)
    r.start()
    assert platform.session_listeners == 1
    r.shutdown()
    assert platform.session_listeners == 0


def test_platforms_without_session_notifications_still_start(tmp_path, platform, monkeypatch):
    monkeypatch.setattr(platform, "listen_session", lambda cb: None)
    r = make(tmp_path, platform)
    try:
        r.start()
        assert r.ext["system"].session == "active"
    finally:
        r.shutdown()


# ================================================================ 全螢幕、安全桌面

def test_a_fullscreen_game_pauses_gestures_and_says_why(rt, platform):
    ext = rt.ext["system"]
    got = capture(rt)
    platform.fullscreen = "game"
    rt.poll_extensions(100.0)
    (ev,) = system_events(got)
    assert ev["fullscreen"] == "game" and ev["paused"] and ev["code"] == "game" and "遊戲" in ev["reason"]
    assert rt.public_state()["system"] == {"session": "active", "fullscreen": "game"}
    rt.handle_gesture("pose.thumbs_up")
    gesture = [e for e in got if e["type"] == "gesture"][-1]
    assert gesture["suppressed"] == "game" and gesture["why"] == "全螢幕遊戲中：手勢先暫停"
    assert not hotkeys(platform)
    assert ext.filter_samples(0.0, {"right": object()}) == {}  # 用手選、空中滑鼠拿不到手
    # 設定畫面的「試試」：人在電腦前按的，照樣執行
    rt.handle_gesture("pose.thumbs_up", "simulate")
    assert wait_for(lambda: hotkeys(platform))
    platform.fullscreen = "none"  # 離開遊戲：自己恢復
    rt.poll_extensions(101.0)
    assert system_events(got)[-1]["paused"] is False
    platform.calls.clear()
    rt.handle_gesture("pose.thumbs_up")
    assert wait_for(lambda: hotkeys(platform))


def test_fullscreen_video_keeps_gestures_working(rt, platform):
    got = capture(rt)
    platform.fullscreen = "video"
    rt.poll_extensions(100.0)
    assert system_events(got)[-1]["fullscreen"] == "video" and not system_events(got)[-1]["paused"]
    rt.handle_gesture("pose.thumbs_up")
    assert wait_for(lambda: hotkeys(platform))  # 躺著控制影片正是用途


def test_pause_in_games_can_be_turned_off(tmp_path, platform):
    r = make(tmp_path, platform, MINI + "\n[presence]\npause_in_games = false\n")
    try:
        got = capture(r)
        platform.fullscreen = "game"
        r.poll_extensions(100.0)
        assert system_events(got)[-1]["fullscreen"] == "game" and not system_events(got)[-1]["paused"]
        r.handle_gesture("pose.thumbs_up")
        assert wait_for(lambda: hotkeys(platform))
        # 改回預設：馬上暫停（不用等全螢幕變）
        r.apply_config(configmod.parse(MINI))
        assert system_events(got)[-1]["paused"] and system_events(got)[-1]["code"] == "game"
    finally:
        r.shutdown()


def test_secure_desktop_pauses_everything(rt, platform):
    got = capture(rt)
    platform.secure = True
    rt.poll_extensions(100.0)
    ev = system_events(got)[-1]
    assert ev["secure"] and ev["paused"] and ev["code"] == "secure" and "UAC" in ev["reason"]
    rt.handle_gesture("pose.thumbs_up")
    assert [e for e in got if e["type"] == "gesture"][-1]["suppressed"] == "secure"
    assert not hotkeys(platform)


def test_not_knowing_means_carry_on(rt, platform):
    got = capture(rt)
    platform.fullscreen = None
    platform.secure = None
    rt.poll_extensions(100.0)
    assert not system_events(got)  # 讀不到＝照常（不能因為讀不到就把手勢停掉）
    rt.handle_gesture("pose.thumbs_up")
    assert wait_for(lambda: hotkeys(platform))


def test_poll_asks_the_platform_at_most_once_a_second_and_not_while_locked(rt, platform, monkeypatch):
    asked = []
    real = platform.fullscreen_state
    monkeypatch.setattr(platform, "fullscreen_state", lambda: (asked.append(1), real())[1])
    for now in (100.0, 100.3, 100.9, 101.0, 101.5):
        rt.poll_extensions(now)
    assert len(asked) == 2
    rt.ext["system"].on_session("lock")
    rt.poll_extensions(200.0)
    assert len(asked) == 2
    rt.ext["system"].on_session("unlock")
    rt.poll_extensions(200.1)  # 解鎖之後馬上再看一次
    assert len(asked) == 3


def test_the_server_loop_reaches_the_system_poll(rt, platform):
    """poll 是 server 的監看迴圈叫的（hooks）：從 runtime 的入口叫得到。"""
    platform.fullscreen = "game"
    rt.poll_extensions()
    assert rt.ext["system"].fullscreen == "game"


# ================================================================ 系統管理員的視窗

ADMIN = Foreground("taskmgr.exe", "工作管理員", "C:/Windows/Taskmgr.exe", True, 42)


def test_a_hotkey_to_an_elevated_window_is_not_sent(rt, platform, caplog):
    platform.foreground = ADMIN
    got = capture(rt)
    with caplog.at_level(logging.DEBUG):
        r = rt.run_action("copy", "ui")
    assert r.skipped and not r.ok and r.message == sysmod.NOT_SENT_ELEVATED
    assert not hotkeys(platform)
    (ev,) = [e for e in got if e["type"] == "action"]
    assert ev["skipped"] is True
    # 視窗標題、路徑是隱私：結果與 log 都不寫
    assert "工作管理員" not in r.message and "Taskmgr" not in r.message
    assert "工作管理員" not in caplog.text and "Taskmgr" not in caplog.text


def test_a_gesture_bound_to_a_hotkey_reports_not_sent(rt, platform):
    platform.foreground = ADMIN
    got = capture(rt)
    rt.handle_gesture("pose.thumbs_up")
    assert wait_for(lambda: [e for e in got if e["type"] == "action"])
    (ev,) = [e for e in got if e["type"] == "action"]
    assert ev["skipped"] and ev["action_id"] == "copy" and not hotkeys(platform)


def test_only_window_bound_keys_are_checked(rt, platform):
    platform.foreground = ADMIN
    assert rt.run_action("site").ok                 # 開網址：不是送鍵給它
    assert rt.run_action("play").ok                 # 媒體鍵：系統處理，不是送給最前面的視窗
    assert rt.run_action("copy", "simulate").ok     # 設定畫面的「試試」：鍵送到我們自己的視窗
    platform.foreground = replace(ADMIN, elevated=None)
    assert rt.run_action("copy").ok                 # 不知道＝照送（0.3.0 的行為）
    platform.foreground = None
    assert rt.run_action("copy").ok


def test_the_target_is_the_window_before_the_launcher_when_we_are_in_front(rt, platform):
    platform.foreground = ADMIN
    rt.ui_show(source="hotkey")                      # 記下叫出之前的（系統管理員的視窗）
    platform.foreground = Foreground("", WINDOW_TITLE)  # 現在最前面的是我們自己（瀏覽器外殼的標題）
    r = rt.run_action("copy", "ui")
    assert r.skipped
    platform.foreground = None                       # 讀不到前景：用記下的那一個
    assert rt.run_action("copy", "ui").skipped


# ================================================================ 前景視窗（S-A、P5／P6 用）

def test_showing_the_launcher_remembers_the_window_before_it(rt, platform, caplog):
    ext = rt.ext["system"]
    assert ext.foreground() is None
    with caplog.at_level(logging.DEBUG):
        rt.ui_show(source="gesture")
    assert ext.foreground().exe == "notepad.exe"
    platform.foreground = Foreground("", WINDOW_TITLE)  # 我們自己不算
    rt.ui_show(source="hotkey")
    assert ext.foreground().exe == "notepad.exe"
    assert ext.give_back_focus() and ("restore_foreground", "notepad.exe") in platform.calls
    assert "記事本" not in caplog.text  # 標題不進 log
    assert "記事本" not in str(rt.public_state())  # 也不放進 /api/state


def test_give_back_focus_without_a_remembered_window_says_no(rt, platform):
    assert rt.ext["system"].give_back_focus() is False
    assert not [c for c in platform.calls if c[0] == "restore_foreground"]


# ================================================================ 光圈（system.Halo＋dry-run 的 RecordingOverlay）

@pytest.fixture
def air(tmp_path, platform):
    r = make(tmp_path, platform)
    r.camera_state = {"state": "watching", "message": ""}  # 假裝鏡頭開著
    platform.cursor = (400, 300)
    yield r
    r.shutdown()


def shows(overlay):
    return [c for c in overlay.calls if c[0] == "show"]


def test_the_halo_follows_the_air_mouse_and_only_redraws_when_something_changes(air, platform):
    ext = air.ext["system"]
    overlay = ext.overlay
    assert isinstance(overlay, ov.RecordingOverlay)
    ext.on_frame(0.0, {}, True)
    assert not overlay.calls  # 空中滑鼠沒開：不畫
    air.air_mouse_set(True)
    ext.on_frame(0.0, {}, True)
    assert shows(overlay) == [("show", 400, 300, "paused", "")]  # 開了、等手：琥珀色
    for _ in range(5):
        ext.on_frame(0.0, {}, True)
    assert len(overlay.calls) == 1  # 一樣：不叫
    air.air.paused = False
    ext.on_frame(0.0, {}, True)
    platform.cursor = (410, 305)
    ext.on_frame(0.0, {}, True)
    air.air.dragging = True
    ext.on_frame(0.0, {}, True)
    air.air.dragging, air.air.hint = False, "frame"
    ext.on_frame(0.0, {}, True)
    assert shows(overlay)[1:] == [("show", 400, 300, "engaged", ""), ("show", 410, 305, "engaged", ""),
                                  ("show", 410, 305, "dragging", ""), ("show", 410, 305, "warn", "快出畫面了")]
    air.air_mouse_set(False)
    ext.poll(0.0)  # 停了、鏡頭沒有新的一格：監看迴圈也會收
    assert overlay.calls[-1] == ("hide",)
    ext.poll(0.5)
    assert overlay.calls[-1] == ("hide",) and overlay.calls.count(("hide",)) == 1


def test_the_halo_turns_red_over_an_elevated_window_and_asks_sparingly(air, platform, monkeypatch):
    ext = air.ext["system"]
    asked = []
    monkeypatch.setattr(platform, "elevated_at", lambda x, y: (asked.append((x, y)), True)[1])
    air.air_mouse_set(True)
    air.air.paused = False
    for _ in range(10):
        ext.on_frame(0.0, {}, True)
    assert shows(ext.overlay)[-1] == ("show", 400, 300, "blocked", sysmod.HALO_ELEVATED)
    assert len(asked) == 1  # 鏡頭每秒 30 格，最多每 0.25 秒問一次


def test_the_air_mouse_can_say_what_the_halo_shows(air):
    """P2 接手的地方：空中滑鼠有 halo_state() 就照它的。"""
    ext = air.ext["system"]
    air.air_mouse_set(True)
    air.air.halo_state = lambda: ("pressed", "Ctrl")
    ext.on_frame(0.0, {}, True)
    assert shows(ext.overlay)[-1] == ("show", 400, 300, "pressed", "Ctrl")
    air.air.halo_state = lambda: None
    ext.on_frame(0.0, {}, True)
    assert ext.overlay.calls[-1] == ("hide",)


def test_the_halo_can_be_switched_off(air):
    ext = air.ext["system"]
    air.air_mouse_set(True)
    air.config = replace(air.config, air_mouse=replace(air.config.air_mouse, overlay=False))  # [air_mouse] overlay（P2）
    ext.on_frame(0.0, {}, True)
    assert not ext.overlay.calls


def test_the_halo_hides_when_locked_in_games_and_without_a_cursor(air, platform):
    ext = air.ext["system"]
    air.air_mouse_set(True)
    ext.on_frame(0.0, {}, True)
    platform.fullscreen = "game"
    air.poll_extensions(100.0)
    assert ext.overlay.calls[-1] == ("hide",)
    platform.fullscreen = "none"
    air.poll_extensions(101.0)
    assert shows(ext.overlay)[-1][3] == "paused"
    platform.cursor = None  # 讀不到游標
    ext.on_frame(0.0, {}, True)
    assert ext.overlay.calls[-1] == ("hide",)


def test_shutdown_closes_the_overlay(tmp_path, platform):
    r = make(tmp_path, platform)
    closed = []
    r.ext["system"].overlay.close = lambda: closed.append(1)
    r.shutdown()
    assert closed == [1]


# ================================================================ 光圈：畫圖（純 Python）

def pixel(s: ov.Sprite, x: int, y: int) -> tuple[int, int, int, int]:
    i = (y * s.width + x) * 4
    return tuple(s.data[i:i + 4])


def fake_text(word: str, px: int) -> ov.Glyphs:
    """假的 GDI：每個字一塊實心的方塊。"""
    w, h = len(word) * px + 2, px + 2
    return ov.Glyphs(w, h, bytes([255]) * (w * h))


@pytest.mark.parametrize("state", ov.STATES)
def test_every_state_is_drawn_premultiplied_around_the_cursor(state):
    s = ov.halo_sprite(state, 1.0)
    assert s.width == s.height == ov.HALO_DIP and len(s.data) == s.width * s.height * 4
    for i in range(0, len(s.data), 4):  # premultiplied：顏色不會比透明度大
        assert max(s.data[i:i + 3]) <= s.data[i + 3]
    assert any(s.data[3::4]) and s.data[3] == 0  # 有畫東西、角落是透明的


def test_halo_shapes_follow_the_research_table():
    c = ov.HALO_DIP // 2
    engaged, dragging, paused = ov.halo_sprite("engaged"), ov.halo_sprite("dragging"), ov.halo_sprite("paused")
    assert pixel(engaged, c, c)[3] == 0 and pixel(engaged, c + 14, c)[3] > 200  # 半徑 14 的細圈，中間空的
    b, g, r, a = pixel(engaged, c + 14, c)
    assert (r, g, b) == pytest.approx(ov.CYAN, abs=40)  # 青＝接手
    assert pixel(dragging, c, c)[3] == 255  # 拖曳＝實心
    assert sum(paused.data[3::4]) < sum(engaged.data[3::4]) * 0.8  # 虛線
    b, g, r, a = pixel(ov.halo_sprite("paused"), c + 14, c)
    assert r > 200 and g > 150 and b < 100  # 琥珀
    big = ov.halo_sprite("engaged", 2.0)
    assert big.width == 2 * ov.HALO_DIP  # 跟著 DPI 放大
    with pytest.raises(ValueError):
        ov.halo_sprite("dancing")


def test_compose_puts_the_cursor_tip_at_the_halo_center():
    f = ov.compose("engaged", "", scale=1.0)
    assert (f.width, f.height, f.cx, f.cy) == (40, 40, 20, 20)
    labelled = ov.compose("blocked", "系統管理員：點不到", scale=1.0, text=fake_text)
    assert labelled.cx == 20 and labelled.width > 40 + ov.LABEL_GAP  # 小字在右邊（游標的箭頭在左下）
    assert ov.compose("blocked", "沒有字型也畫圈", scale=1.0).width == 40  # 沒有畫字的方法：只畫圈


def test_ring_slots_never_overlap_each_other_or_the_halo():
    h = ov.PILL_H / 2
    w = ov.PILL_MAX / 2
    boxes = {k: (x - w, y - h, x + w, y + h) for k, (x, y) in ov.RING_POS.items()}
    assert set(boxes) == set(ov.RING_SLOTS)
    half = ov.HALO_DIP / 2
    for k, (l1, t1, r1, b1) in boxes.items():
        assert r1 <= -half or l1 >= half or b1 <= -half or t1 >= half, k  # 不蓋到中間的光圈
        for k2, (l2, t2, r2, b2) in boxes.items():
            if k < k2:
                assert r1 <= l2 or r2 <= l1 or b1 <= t2 or b2 <= t1, (k, k2)
    f = ov.compose("ring", "Ctrl", [(k, "很長的一個名字") for k in ov.RING_SLOTS], "right", 1.0, fake_text)
    assert f.width >= 2 * 70 and f.height >= 2 * 62


def test_compose_reuses_drawn_parts(monkeypatch):
    sprites: dict = {}
    calls = []
    real = ov.halo_sprite
    monkeypatch.setattr(ov, "halo_sprite", lambda st, sc=1.0: (calls.append(st), real(st, sc))[1])
    for _ in range(3):
        ov.compose("engaged", "Ctrl", None, None, 1.0, fake_text, sprites)
    assert calls == ["engaged"]


# ================================================================ 光圈：LayeredOverlay（假的 backend）

class FakeBackend:
    def __init__(self, scale: float = 1.0) -> None:
        self.scale = scale
        self.calls: list[tuple] = []
        self.wakes = 0
        self.closed = False

    def wake(self, fn):
        self.wakes += 1
        fn()  # 真的是在視窗的執行緒上叫；這裡直接叫

    def scale_at(self, x, y):
        return self.scale

    def text(self, s, px):
        return fake_text(s, px)

    def present(self, frame, x, y):
        self.calls.append(("present", x, y, frame.width, frame.height))

    def move(self, x, y):
        self.calls.append(("move", x, y))

    def hide(self):
        self.calls.append(("hide",))

    def close(self):
        self.closed = True


def test_layered_overlay_only_touches_the_window_when_something_changes():
    b = FakeBackend()
    o = ov.LayeredOverlay(b)
    o.hide()
    assert b.wakes == 0  # 沒畫過：藏也不用叫醒
    o.show(100, 100, "engaged")
    o.show(100, 100, "engaged")
    assert b.calls == [("present", 80, 80, 40, 40)] and b.wakes == 1  # 一樣：連叫醒都不用
    o.show(110, 95, "engaged")
    assert b.calls[-1] == ("move", 90, 75)  # 只有位置變：搬視窗，不重畫
    o.show(110, 95, "paused")
    assert b.calls[-1][0] == "present"
    o.show(110, 95, "engaged")
    assert b.calls[-1][0] == "present" and o.renders == 3 and o.moves == 1
    o.ring({"up": "中鍵", "right": "右鍵"}, "up")
    assert b.calls[-1][0] == "present" and b.calls[-1][3] > 40
    o.ring({"up": "中鍵", "right": "右鍵"}, "up")
    assert b.calls[-1][0] == "present" and len(b.calls) == 5  # 同一個環：不重畫
    o.hide()
    o.hide()
    assert b.calls[-1] == ("hide",) and b.calls.count(("hide",)) == 1
    o.close()
    assert b.closed


def test_layered_overlay_caches_each_look(monkeypatch):
    b = FakeBackend(scale=1.5)
    o = ov.LayeredOverlay(b)
    composed = []
    real = ov.compose
    monkeypatch.setattr(ov, "compose", lambda *a, **k: (composed.append(a[0]), real(*a, **k))[1])
    for state in ("engaged", "paused", "engaged", "paused", "engaged"):
        o.show(500, 500, state)
    assert composed == ["engaged", "paused"]
    assert b.calls[0][3] == 60  # 150% 的螢幕：光圈也是 1.5 倍


def test_layered_overlay_validates_and_survives_a_broken_window():
    class Broken(FakeBackend):
        def wake(self, fn):
            raise OSError("CreateWindowExW 失敗")

    o = ov.LayeredOverlay(Broken())
    with pytest.raises(ValueError):
        o.show(0, 0, "dancing")
    with pytest.raises(ValueError):
        o.ring({"middle": "x"})
    o.show(1, 1, "engaged")  # 壞了：之後什麼都不畫，但不能丟到呼叫的人（鏡頭執行緒）
    o.show(2, 2, "engaged")
    o.hide()


def test_for_platform_picks_the_overlay():
    assert isinstance(ov.for_platform(DryRunPlatform()), ov.RecordingOverlay)
    other = type("Mac", (), {"dry_run": False, "name": "macos"})()
    assert isinstance(ov.for_platform(other), ov.NullOverlay)
    ov.NullOverlay().show(0, 0, "engaged")


def test_dpi_scale_is_quantized():
    assert ov.quantize_scale(1.0416) == 1.0 and ov.quantize_scale(1.26) == 1.25 and ov.quantize_scale(0.5) == 1.0
    assert ov.quantize_scale(float("nan")) == 1.0 and ov.quantize_scale(9) == 4.0


# ================================================================ 光圈：Windows 的 backend（假的 user32／gdi32）

def test_win32_bitmap_structures_match_windows():
    assert ctypes.sizeof(ov.BLENDFUNCTION) == 4
    assert ctypes.sizeof(ov.BITMAPINFOHEADER) == 40 and ctypes.sizeof(ov.BITMAPINFO) == 44
    bmi = ov._bitmap_info(30, 20)
    assert bmi.bmiHeader.biHeight == -20 and bmi.bmiHeader.biBitCount == 32  # 由上往下、32 位元


class FakeGdi:
    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.buffers: dict[int, ctypes.Array] = {}
        self.live: set[int] = set()
        self._next = 10

    def _new(self, kind):
        self._next += 1
        self.live.add(self._next)
        self.calls.append((kind, self._next))
        return self._next

    def CreateCompatibleDC(self, dc):
        return self._new("dc")

    def CreateDIBSection(self, dc, bmi, usage, bits_ref, section, offset):
        hdr = bmi._obj.bmiHeader
        buf = ctypes.create_string_buffer(hdr.biWidth * -hdr.biHeight * 4)
        h = self._new("dib")
        self.buffers[h] = buf
        bits_ref._obj.value = ctypes.addressof(buf)
        return h

    def SelectObject(self, dc, obj):
        self.calls.append(("select", dc, obj))
        return 1

    def DeleteObject(self, obj):
        self.live.discard(obj)
        return 1

    def DeleteDC(self, dc):
        self.live.discard(dc)
        return 1

    def CreateFontW(self, *args):
        assert args[-1] == ov.FONT and args[0] < 0  # 字的高度（負的＝字本身多高）、有中文字的字型
        return self._new("font")

    def GetTextExtentPoint32W(self, dc, s, n, ref):
        assert n == len(s.encode("utf-16-le")) // 2  # UTF-16 的長度（Unicode 的 API）
        ref._obj.cx, ref._obj.cy = 10 * n, 12
        return 1

    def SetBkMode(self, dc, mode):
        return 1

    def SetTextColor(self, dc, color):
        return 0

    def TextOutW(self, dc, x, y, s, n):
        buf = list(self.buffers.values())[-1]
        ctypes.memset(ctypes.addressof(buf) + 4 * (y * (10 * n + 2) + x), 0xFF, 4)  # 畫一個白點
        self.calls.append(("text", s))
        return 1

    def GdiFlush(self):
        return 1


class FakeLayeredUser32:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def GetDC(self, hwnd):
        return 5

    def ReleaseDC(self, hwnd, dc):
        self.calls.append(("ReleaseDC", dc))
        return 1

    def UpdateLayeredWindow(self, hwnd, screen, dst, size, src_dc, src, key, blend, flags):
        self.calls.append(("ULW", hwnd, dst._obj.x, dst._obj.y, size._obj.cx, size._obj.cy, blend._obj.AlphaFormat, flags))
        return 1

    def SetWindowPos(self, hwnd, after, x, y, cx, cy, flags):
        self.calls.append(("SetWindowPos", hwnd, after, x, y, flags))
        return 1

    def ShowWindow(self, hwnd, cmd):
        self.calls.append(("ShowWindow", hwnd, cmd))
        return 1


def _layered():
    from ctypes import wintypes

    gdi, u = FakeGdi(), FakeLayeredUser32()
    b = ov.Win32Layered(SimpleNamespace(w=wintypes, user32=u, gdi32=gdi, get_dpi_for_monitor=None))
    b._win = SimpleNamespace(hwnd=77)
    return b, u, gdi


def test_win32_layered_presents_premultiplied_pixels_and_never_activates():
    from gesture_toy.platform import win32

    b, u, gdi = _layered()
    frame = ov.compose("engaged", scale=1.0)
    b.present(frame, 380, 280)
    ulw = [c for c in u.calls if c[0] == "ULW"]
    assert ulw == [("ULW", 77, 380, 280, 40, 40, ov.AC_SRC_ALPHA, ov.ULW_ALPHA)]
    (dib,) = [c[1] for c in gdi.calls if c[0] == "dib"]
    assert gdi.buffers[dib].raw == frame.data  # 像素原封不動地交給 Windows
    (pos,) = [c for c in u.calls if c[0] == "SetWindowPos"]
    assert pos[2] == win32.HWND_TOPMOST and pos[5] & win32.SWP_NOACTIVATE and pos[5] & win32.SWP_SHOWWINDOW
    b.present(frame, 390, 280)
    assert len([c for c in gdi.calls if c[0] == "dib"]) == 1  # 一樣大：DIB 沿用
    b.move(400, 290)
    assert u.calls[-1] == ("SetWindowPos", 77, win32.HWND_TOPMOST, 400, 290, win32.SWP_NOSIZE | win32.SWP_NOACTIVATE)
    b.hide()
    assert u.calls[-1] == ("ShowWindow", 77, win32.SW_HIDE)
    b._teardown(77)
    assert not gdi.live  # DC、DIB 都放掉了
    assert b.scale_at(0, 0) == 1.0  # 舊的 Windows 沒有 GetDpiForMonitor：當成 100%


def test_win32_layered_draws_text_with_the_unicode_api_and_frees_everything():
    b, _u, gdi = _layered()
    g = b.text("系統管理員", 12)
    assert g.width == 10 * 5 + 2 and g.height == 14 and len(g.alpha) == g.width * g.height
    assert g.alpha[g.width * 1 + 1] == 255 and g.alpha[0] == 0  # 白字的地方＝不透明
    assert ("text", "系統管理員") in gdi.calls and not gdi.live
    assert b.text("", 12) is None
