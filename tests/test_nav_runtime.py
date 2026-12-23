"""接上 GestureToy：鏡頭的手 → 工具列導覽（nav 事件）、空中滑鼠（實驗室）、預設的啟動狀態、設定檔的新欄位。

全部用合成的手、DryRunPlatform、DryRunMouse：不碰真的鏡頭、不動真的游標。
"""

from __future__ import annotations

import re

import pytest

from gesture_toy import config as configmod
from gesture_toy import paths
from gesture_toy.config import ConfigError
from gesture_toy.gestures import model as modelmod
from gesture_toy.gestures.synthetic import frames2
from gesture_toy.runtime import GestureError, Runtime

from conftest import PORT, TOKEN, auth, wait_for

MINI = """
[[actions]]
id = "play"
type = "hotkey"
label = "播放"
keys = ["playpause"]
"""


def make(tmp_path, platform, text: str = MINI) -> Runtime:
    cfg = configmod.parse(text)
    return Runtime(cfg, platform, token=TOKEN, port=PORT, home=tmp_path)


@pytest.fixture
def rt(tmp_path, platform):
    r = make(tmp_path, platform)
    yield r
    r.shutdown()


def capture(r: Runtime) -> list[dict]:
    got: list[dict] = []
    real = r.hub.publish
    r.hub.publish = lambda ev: (got.append(ev), real(ev))[1]
    return got


def feed(r: Runtime, seq) -> None:
    for t, hs in seq:
        r._on_frame(t, hs)


def nav(events, op=None):
    return [e for e in events if e["type"] == "nav" and (op is None or e["op"] == op)]


R = "right"


def pinch_down(x=0.6, y0=0.4, y1=0.62, t0=0.0, hand_name=R, settle=0.6, hold=0.4, release=True):
    """張開停一下 → 捏住 → 往下移 → 停住 → 放開（選好之後放開：不進入）。"""
    segs = [(settle, {hand_name: ((x, y0), None, "open")}), (0.2, {hand_name: ((x, y0), None, "pinch")}),
            (0.8, {hand_name: ((x, y0), (x, y1), "pinch")}), (hold, {hand_name: ((x, y1), None, "pinch")})]
    if release:
        segs.append((0.3, {hand_name: ((x, y1), None, "open")}))
    return frames2(segs, t0=t0)


# ---------------------------------------------------------------- 工具列導覽

def test_pinch_and_move_sends_nav_events_to_the_page(rt):
    got = capture(rt)
    feed(rt, pinch_down())
    ops = [e["op"] for e in nav(got)]
    assert ops[0] == "start" and ops[-1] == "end"
    assert sum(e["delta"] for e in nav(got, "move")) >= 3  # 0.22 個畫面高度 ÷ 0.15 的手掌 ≈ 1.5 個手掌
    assert not nav(got, "activate") and nav(got, "end")[-1]["reason"] == "move"  # 放開只是結束：焦點留在那裡
    assert all(e["hand"] == R for e in nav(got))


def snap(x=0.6, y=0.5, t0=0.0, pinch=0.2, settle=0.6, to=None, hand_name=R):
    """張開停一下 → 捏 ``pinch`` 秒（可以邊捏邊移到 ``to``）→ 放開。"""
    return frames2([(settle, {hand_name: ((x, y), None, "open")}), (pinch, {hand_name: ((x, y), to, "pinch")}),
                    (0.3, {hand_name: (to or (x, y), None, "open")})], t0=t0)


def test_a_quick_snap_enters_and_a_held_or_dragged_pinch_does_not(rt):
    got = capture(rt)
    feed(rt, snap())
    assert [e["how"] for e in nav(got, "activate")] == ["snap"]
    for i, frames in enumerate((
        snap(pinch=0.8),                     # 捏住一陣子（想一下、調一下）再放開
        snap(pinch=0.3, to=(0.6, 0.56)),     # 捏著往下拖了 0.3 個手掌（還不到一格）
        snap(pinch=0.3, to=(0.645, 0.5)),    # 往旁邊拖一點
        snap(settle=0.1),                    # 手剛伸進畫面就捏
    )):
        got.clear()
        feed(rt, [(t + 10 * (i + 1), hs) for t, hs in frames])
        assert nav(got, "start") and not nav(got, "activate"), i
    # 調好了再快速捏一下：照樣進入
    got.clear()
    feed(rt, snap(t0=60))
    assert len(nav(got, "activate")) == 1


def test_the_pinch_release_tells_the_gesture_box_whether_it_was_a_snap(tmp_path, platform):
    """手勢盒只在「快速捏一下」的放開時執行：server 在放開的 pinch 事件帶 snap（跟工具列同一條規則 is_snap）。"""
    r = make(tmp_path, platform, MINI + "\n[navigation]\ntap_max = 0.6\n")
    try:
        r.set_panel("box")  # 手勢盒開著：工具列不導覽，捏是給盒子用的
        got = capture(r)

        def releases(frames, t0):
            got.clear()
            feed(r, [(t + t0, hs) for t, hs in frames])
            assert not nav(got)
            return [e["snap"] for e in got if e["type"] == "pinch" and not e["down"]]

        assert releases(snap(), 0) == [True]
        assert releases(snap(pinch=0.5), 10) == [True]       # 設定檔把 tap_max 放寬到 0.6 秒
        assert releases(snap(pinch=0.9), 20) == [False]      # 捏住不放
        assert releases(snap(pinch=0.3, to=(0.6, 0.56)), 30) == [False]  # 捏著拖
        assert releases(snap(settle=0.1), 40) == [False]     # 手剛伸進來
        lost = frames2([(0.6, {R: ((0.6, 0.5), None, "open")}), (0.2, {R: ((0.6, 0.5), None, "pinch")}), (0.4, {})])
        assert releases(lost, 50) == [False]                 # 捏著手不見了
    finally:
        r.shutdown()


def test_navigating_suppresses_that_hands_gestures_but_a_still_pinch_still_fires_a_bound_pose(tmp_path, platform):
    # 合成的 2D「捏」其他手指是張開的：手勢庫認成「OK」（大拇指碰食指的靜態手勢），正好拿來測
    r = make(tmp_path, platform, MINI + '\n[gestures.bindings]\n"pose.ok" = "play"\n')
    try:
        got = capture(r)
        feed(r, pinch_down(hold=1.5))  # 選過之後停住 1.5 秒：「OK」不該觸發（那隻手正在操作工具列）
        assert not [e for e in got if e["type"] == "gesture"]
        assert nav(got, "move") and not nav(got, "activate")
        got.clear()
        still = frames2([(0.6, {R: ((0.6, 0.5), None, "open")}), (1.4, {R: ((0.6, 0.5), None, "pinch")}),
                         (0.3, {R: ((0.6, 0.5), None, "open")})], t0=20)
        feed(r, still)  # 沒動過的捏讓給手勢庫：「OK」觸發，這次捏不算導覽、放開不進入
        assert [e["gesture"] for e in got if e["type"] == "gesture"] == ["pose.ok"]
        assert not nav(got, "activate") and nav(got, "end")[0]["reason"] == "gesture"
    finally:
        r.shutdown()


def test_the_other_hand_still_swipes_while_one_hand_navigates(tmp_path, platform):
    r = make(tmp_path, platform, MINI + '\n[gestures.bindings]\n"motion.swipe_up" = "play"\n')
    try:
        got = capture(r)
        seq = frames2([
            (0.9, {"left": ((0.3, 0.6), None, "open"), R: ((0.7, 0.4), None, "open")}),
            (0.2, {"left": ((0.3, 0.6), (0.3, 0.15), "open"), R: ((0.7, 0.4), None, "pinch")}),
            (0.4, {"left": ((0.3, 0.15), None, "open"), R: ((0.7, 0.4), (0.7, 0.5), "pinch")}),
        ])
        feed(r, seq)
        g = [e for e in got if e["type"] == "gesture"]
        assert [(e["gesture"], e["hand"]) for e in g] == [("motion.swipe_up", "left")]
    finally:
        r.shutdown()


def test_lock_panels_and_the_off_switch_stop_navigation(rt):
    got = capture(rt)
    rt.locked = True
    feed(rt, pinch_down())
    assert not nav(got)
    rt.locked = False
    rt.set_panel("practice")  # 練習場、手勢盒、設定開著：捏是給它們用的
    feed(rt, pinch_down(t0=10))
    assert not nav(got)
    rt.set_panel("none")
    rt.apply_config(configmod.parse(MINI + "\n[navigation]\nenabled = false\n"))
    feed(rt, pinch_down(t0=20))
    assert not nav(got)


def test_locking_mid_pinch_ends_the_hint_without_entering(rt):
    got = capture(rt)
    feed(rt, pinch_down(release=False))
    rt.locked = True
    feed(rt, frames2([(0.2, {R: ((0.6, 0.62), None, "open")})], t0=5))
    assert nav(got, "end")[-1]["reason"] == "off"
    assert not nav(got, "activate")


def test_hand_setting_restricts_navigation(tmp_path, platform):
    r = make(tmp_path, platform, MINI + '\n[navigation]\nhand = "left"\n')
    try:
        got = capture(r)
        feed(r, pinch_down(hand_name=R))
        assert not nav(got)
        feed(r, pinch_down(hand_name="left", x=0.35, t0=10))
        assert nav(got, "move") and {e["hand"] for e in nav(got)} == {"left"}
    finally:
        r.shutdown()


def test_collapsed_pinch_hold_expands_the_launcher(rt):
    got = capture(rt)
    rt.ui_visible = False
    feed(rt, frames2([(0.6, {R: ((0.6, 0.5), None, "open")}), (1.2, {R: ((0.6, 0.5), None, "pinch")}),
                      (0.3, {R: ((0.6, 0.5), None, "open")})]))
    assert len(nav(got, "summon")) == 1 and not nav(got, "activate")
    assert wait_for(lambda: any(e["type"] == "ui" and e["op"] == "show" and e["source"] == "gesture" for e in got))


# ---------------------------------------------------------------- 空中滑鼠（實驗室）

AIR = MINI + "\n[air_mouse]\nenabled = true\nlost_stop = 1.0\n"


def air_rt(tmp_path, platform, text=AIR) -> Runtime:
    r = make(tmp_path, platform, text)
    r.camera_state = {"state": "watching", "message": ""}  # 假裝鏡頭開著（測試沒有鏡頭）
    return r


def test_air_mouse_is_off_until_enabled_in_settings(rt):
    with pytest.raises(GestureError) as exc:
        rt.air_mouse_set(True)
    assert exc.value.status == 409 and "實驗室" in exc.value.message
    assert not rt.air.active


def test_air_mouse_start_moves_the_cursor_and_esc_is_registered(tmp_path, platform):
    r = air_rt(tmp_path, platform)
    try:
        r.start()
        assert ("hotkey_listener", ("ctrl", "alt", "m")) in platform.calls  # 打開了才註冊開關
        got = capture(r)
        state = r.air_mouse_set(True)
        assert state["active"] and state["enabled"] and state["dry_run"]
        assert ("hotkey_listener", ("esc",)) in platform.calls  # 開著的時候 Esc＝停
        assert any(e["type"] == "air_mouse" and e["op"] == "start" for e in got)
        assert any(e["type"] == "ui" and e["op"] == "show" for e in got)  # 一定看得到「空中滑鼠開啟中」
        feed(r, frames2([(0.6, {R: ((0.5, 0.5), (0.7, 0.4), "open")})]))
        moves = [c for c in r.air.mouse.calls if c[0] == "move"]
        assert moves and moves[-1][1] > 0.6
        assert not nav(got)  # 空中滑鼠開著：不導覽工具列
    finally:
        r.shutdown()
    assert not r.air.active  # 結束時一定停


def test_both_palms_stop_the_air_mouse_without_locking_gestures(tmp_path, platform):
    r = air_rt(tmp_path, platform, AIR + '\n[gestures.bindings]\n"two.both_open" = "ui.lock"\n')
    try:
        got = capture(r)
        r.air_mouse_set(True)
        hold = {"left": ((0.3, 0.5), None, "open"), R: ((0.7, 0.5), None, "open")}
        feed(r, frames2([(1.6, hold), (0.4, {})]))
        assert not r.air.active
        assert any(e["type"] == "air_mouse" and e["op"] == "stop" and e["reason"] == "both_palms" for e in got)
        assert not r.locked  # 那一下是「停」：不要同時把手勢鎖上
        assert not [e for e in got if e["type"] == "gesture" and e["gesture"] == "two.both_open"]
    finally:
        r.shutdown()


def test_air_mouse_stops_on_lock_hand_loss_and_disable(tmp_path, platform):
    r = air_rt(tmp_path, platform)
    try:
        got = capture(r)
        r.air_mouse_set(True)
        r.ui_lock("ui")
        assert not r.air.active and r.locked
        with pytest.raises(GestureError):
            r.air_mouse_set(True)  # 鎖著不能開
        r.ui_lock("ui")
        r.air_mouse_set(True)
        feed(r, frames2([(0.4, {R: ((0.5, 0.5), None, "open")}), (1.3, {})]))
        assert not r.air.active
        assert any(e["type"] == "air_mouse" and e["op"] == "stop" and e["reason"] == "lost" for e in got)
        r.air_mouse_set(True)
        r.apply_config(configmod.parse(MINI))  # 設定裡關掉：馬上停
        assert not r.air.active
    finally:
        r.shutdown()


def test_air_mouse_hand_does_not_fire_gestures(tmp_path, platform):
    r = air_rt(tmp_path, platform, AIR + '\n[gestures.bindings]\n"pose.pinch" = "play"\n')
    try:
        got = capture(r)
        r.air_mouse_set(True)
        feed(r, frames2([(0.6, {R: ((0.5, 0.5), None, "open")}), (1.5, {R: ((0.5, 0.5), None, "pinch")}),
                         (0.3, {R: ((0.5, 0.5), None, "open")})]))
        assert not [e for e in got if e["type"] == "gesture"]
        assert ("down", "left") in r.air.mouse.calls and r.air.mouse.down == set()  # 捏住＝拖曳，放開＝放開
    finally:
        r.shutdown()


def test_air_mouse_endpoint(client, runtime):
    assert client.post("/api/lab/air-mouse", json={"on": True}).status_code == 403  # 要 token
    for bad in ({}, {"on": "yes"}, {"on": True, "x": 1}):
        assert client.post("/api/lab/air-mouse", json=bad, headers=auth()).status_code == 422
    r = client.post("/api/lab/air-mouse", json={"on": True}, headers=auth())
    assert r.status_code == 409 and "實驗室" in r.json()["error"]  # 範例設定：預設關
    assert client.post("/api/lab/air-mouse", json={"on": False}, headers=auth()).json()["air_mouse"]["active"] is False
    state = client.get("/api/state", headers=auth()).json()
    assert state["air_mouse"]["enabled"] is False and state["air_mouse"]["active"] is False
    assert state["config"]["navigation"]["enabled"] is True and state["config"]["start_view"] == "status"


# ---------------------------------------------------------------- 預設的啟動狀態

def test_camera_starts_at_launch_only_when_packages_and_model_are_there(tmp_path, platform, monkeypatch):
    from gesture_toy import runtime as runtimemod

    started = []
    for support, model, expect in ((False, False, False), (True, False, False), (True, True, True)):
        r = make(tmp_path, platform)
        monkeypatch.setattr(runtimemod, "camera_support", lambda s=support: (s, "" if s else "還沒安裝鏡頭套件"))
        monkeypatch.setattr(modelmod, "model_ready", lambda d, p="", m=model: m)
        monkeypatch.setattr(r, "camera_on", lambda: started.append(True) or r.camera_state)
        r.start()
        assert bool(started) is expect, (support, model)
        assert r.camera_state["state"] == "off"  # 沒開成的：照常啟動、不報錯（狀態球說「未安裝」，按一下一鍵安裝）
        started.clear()
        r.shutdown()


def test_an_explicit_camera_off_still_wins_and_camera_on_forces_it(tmp_path, platform, monkeypatch):
    from gesture_toy import runtime as runtimemod

    monkeypatch.setattr(runtimemod, "camera_support", lambda: (True, ""))
    monkeypatch.setattr(modelmod, "model_ready", lambda d, p="": False)
    r = make(tmp_path, platform, MINI + "\n[camera]\nenabled = false\n")
    calls = []
    monkeypatch.setattr(r, "camera_on", lambda: calls.append("on") or r.camera_state)
    r.start()
    assert not calls  # 你寫了 false：啟動不開
    r.camera_forced = True  # --camera on（start-camera.bat）：模型還沒下載也開（第一次會下載）
    r.start()
    assert calls == ["on"]
    r.shutdown()


def test_model_ready_checks_custom_path_cache_and_hash(tmp_path):
    assert not modelmod.model_ready(tmp_path)
    (tmp_path / modelmod.MODEL_NAME).write_bytes(b"not the model")
    assert not modelmod.model_ready(tmp_path)  # 雜湊對不上不算
    custom = tmp_path / "mine.task"
    custom.write_bytes(b"x")
    assert modelmod.model_ready(tmp_path, str(custom))
    assert not modelmod.model_ready(tmp_path, str(tmp_path / "missing.task"))


def test_a_fresh_install_opens_expanded_with_status_and_camera_on():
    setup = paths.ensure_user_config()
    cfg = configmod.load(setup.path)
    assert cfg.camera.enabled is True and cfg.app.start_view == "status"
    assert cfg.navigation.enabled and not cfg.air_mouse.enabled
    old = configmod.parse(MINI + '\n[camera]\nenabled = false\n[app]\nstart_view = "rail"\n')  # 舊使用者自己的選擇
    assert old.camera.enabled is False and old.app.start_view == "rail"


# ---------------------------------------------------------------- 設定檔：[navigation]、[air_mouse]、start_view

def problems(text: str) -> str:
    with pytest.raises(ConfigError) as exc:
        configmod.parse(MINI + text)
    return "\n".join(exc.value.problems)


def test_new_sections_are_validated_with_hints():
    text = problems('\n[navigation]\nhand = "both"\nstep = 9\nacceleraton = "high"\nsummon_hold = 0.1\n'
                    '[air_mouse]\nmargin_x = 0.6\nhotkey = ["ctrl", "alt", "space"]\nbeta = -1\n'
                    '[app]\nstart_view = "grid"\n')
    for want in ("[navigation].hand", "[navigation].step", "'acceleration'", "[navigation].summon_hold",
                 "[air_mouse].margin_x", "[air_mouse].hotkey", "[air_mouse].beta", "[app].start_view"):
        assert want in text, want
    ok = configmod.parse(MINI + '\n[navigation]\nhand = "right"\npointer = true\nacceleration = "off"\nsummon_hold = 0\n'
                         '[air_mouse]\nenabled = true\nhotkey = []\nscroll = true\n')
    assert ok.navigation.hand == "right" and ok.navigation.pointer and ok.navigation.summon_hold == 0
    assert ok.air_mouse.enabled and ok.air_mouse.hotkey == () and ok.air_mouse.scroll


def test_snap_thresholds_are_settings_and_the_old_cancel_hold_is_accepted(caplog):
    ok = configmod.parse(MINI + "\n[navigation]\ntap_max = 0.5\ntap_move = 0.3\n")
    assert (ok.navigation.tap_max, ok.navigation.tap_move) == (0.5, 0.3)
    d = configmod.parse(MINI).navigation
    assert (d.tap_max, d.tap_move) == (0.4, 0.25)
    text = problems("\n[navigation]\ntap_max = 3\ntap_move = 0\ntapmove = 0.2\n")
    for want in ("[navigation].tap_max", "[navigation].tap_move", "'tap_move'"):
        assert want in text, want
    # 舊設定檔的 cancel_hold（捏住不動 3 秒再放開＝取消）：照樣讀得進來、不再有作用，log 說一聲可以刪
    with caplog.at_level("INFO", logger="gesture_toy.config"):
        old = configmod.parse(MINI + "\n[navigation]\ncancel_hold = 3.0\nstep = 0.4\n")
    assert old.navigation.step == 0.4 and not hasattr(old.navigation, "cancel_hold")
    assert "cancel_hold" in caplog.text


def test_settings_screen_can_write_the_new_sections(tmp_path):
    from gesture_toy.settings import Store

    path = tmp_path / "actions.toml"
    path.write_text(MINI, encoding="utf-8")
    store = Store(path)
    cfg = store.apply([{"op": "set_section", "section": "navigation",
                        "values": {"hand": "left", "pointer": True, "tap_max": 0.35, "tap_move": 0.2}},
                       {"op": "set_section", "section": "air_mouse", "values": {"enabled": True, "margin_x": 0.2}}],
                      store.rev())
    assert cfg.navigation.hand == "left" and cfg.navigation.pointer
    assert (cfg.navigation.tap_max, cfg.navigation.tap_move) == (0.35, 0.2)  # 設定畫面「快速捏一下」那兩格
    assert cfg.air_mouse.enabled and cfg.air_mouse.margin_x == 0.2
    snap = store.snapshot(cfg)
    assert snap["sections"]["air_mouse"] == {"enabled": True, "margin_x": 0.2}
    from gesture_toy.settings import SettingsError

    with pytest.raises(SettingsError) as exc:  # 同一個驗證器：不合格的整批不寫
        store.apply([{"op": "set_section", "section": "air_mouse", "values": {"margin_x": 0.9}}], store.rev())
    assert any("margin_x" in p for p in exc.value.problems)


def test_fake_camera_demo_never_drives_the_toolbar(tmp_path, platform):
    """--fake-camera 的示範裡有捏：不能拿它來點工具列（會把焦點亂點、甚至把鏡頭關掉）。"""
    cfg = configmod.parse(MINI)
    r = Runtime(cfg, platform, token=TOKEN, port=PORT, home=tmp_path, fake_camera=True)
    try:
        got = capture(r)
        feed(r, pinch_down())
        assert not nav(got)
    finally:
        r.shutdown()


# ---------------------------------------------------------------- 網頁：跟鍵盤同一套、只呼叫存在的端點

def test_the_page_maps_nav_events_onto_the_keyboard_model(client):
    from pathlib import Path

    web = Path(__file__).resolve().parent.parent / "gesture_toy" / "web"
    orbs = (web / "orbs.js").read_text(encoding="utf-8")
    # 往左＝←（往裡面一頁）、往右＝→（退回）、快速捏一下＝Enter、上下＝↑↓：跟鍵盤是同一條路
    assert "key(arg === 'in' ? 'ArrowLeft' : 'ArrowRight')" in orbs
    assert "key(arg > 0 ? 'ArrowDown' : 'ArrowUp')" in orbs and "key('Enter')" in orbs
    assert "navGuard === 'camera'" in orbs  # 用手關不了鏡頭
    text = "".join(p.read_text(encoding="utf-8") for p in web.glob("*.js"))
    called = set(re.findall(r"'(/api/lab/[\w-]+)'", text))
    routes = {r.path for r in client.app.app.routes}
    assert called == {"/api/lab/air-mouse"} and called <= routes
    nav_js = (web / "nav.js").read_text(encoding="utf-8")
    assert "fetch(" not in nav_js and "/api/actions" not in nav_js  # 畫面不自己執行動作：一律走 layout 的鍵盤那一套


@pytest.mark.parametrize("pause", [0.5, 1.0])
@pytest.mark.parametrize("away", [(0.95, "right"), (0.25, "left")])
def test_moving_the_hand_away_after_navigating_is_not_a_swipe(tmp_path, platform, pause, away):
    """張開手舉起來（停住就武裝了）→ 捏住往下選 → 放開（不進入）→ 停一下 → 把手移開：只有選，沒有滑動。
    以前武裝留著，移開的那一下在 2.5 秒內被當成左右揮（一個動作做了兩件事）。"""
    r = make(tmp_path, platform, MINI + '\n[gestures.bindings]\n"motion.swipe_left" = "play"\n"motion.swipe_right" = "play"\n')
    r.ui_visible = True
    try:
        got = capture(r)
        x1, _ = away
        y = 0.5
        feed(r, frames2([(0.7, {R: ((0.6, 0.4), None, "open")}), (0.15, {R: ((0.6, 0.4), None, "pinch")}),
                         (0.3, {R: ((0.6, 0.4), (0.6, y), "pinch")}), (0.1, {R: ((0.6, y), None, "pinch")}),
                         (pause, {R: ((0.6, y), None, "open")}), (0.2, {R: ((0.6, y), (x1, y), "open")}),
                         (0.5, {R: ((x1, y), None, "open")})]))
        assert nav(got, "move") and not nav(got, "activate")
        assert not [e for e in got if e["type"] == "gesture"]
        # 同一個人：沒有捏，張開手停住（武裝）再揮一下，照樣是滑動（只有操作工具列的那一次作廢）
        got.clear()
        feed(r, frames2([(0.7, {R: ((0.6, y), None, "open")}), (0.2, {R: ((0.6, y), (x1, y), "open")}),
                         (0.5, {R: ((x1, y), None, "open")})], t0=10))
        assert [e["gesture"] for e in got if e["type"] == "gesture"] == ["motion.swipe_" + away[1]]
    finally:
        r.shutdown()
