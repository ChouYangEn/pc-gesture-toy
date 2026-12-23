"""手的狀態（gestures/presence.py，P1）：關／暫停／對位／接手中／讓位、握拳離合器、邊緣預警、擁有權、手在忙、拖曳寬限。

驗收（docs/plans/v040-experience.md §11.1 的 P1）：settings-redesign.md §11.10 的 18 條（第 18 條的「三處一致」是 P4 的
Playwright；這裡驗網頁拿得到 presence 的狀態與事件）＋ v040-experience.md 4.3 的 6 條＋ A5、A6（任何時刻進入暫停或關之後，
沒有任何鍵是按著的：:func:`feed` 每一格都檢查）。另外 4.1（碰臉）、4.4（鍵盤帶、拿杯子、實體滑鼠讓位）、4.6（擁有權、遠的手）、
4.9（主要用哪隻手）。

全部是合成的手、DryRunPlatform、DryRunMouse：不碰真的鏡頭、不動真的游標。要真鏡頭的（握拳跟捏分不分得開、可信度的分佈、
DRAG_GRACE 的長度）在 docs/trial-week.md 的手動檢查表。
"""

from __future__ import annotations

import math
from dataclasses import replace

import pytest

from gesture_toy import config as configmod
from gesture_toy.gestures import presence as pm
from gesture_toy.gestures.navigator import HandSample
from gesture_toy.gestures.presence import Ctx, Presence, PresenceConfig
from gesture_toy.gestures.synthetic import frames2, hand
from gesture_toy.runtime import Runtime

from conftest import PORT, TOKEN, auth

R, L = "right", "left"
FPS = 30.0
PALM = 0.15                      # 合成的手的手掌大小（畫面高度）
PALM_X = PALM / (4 / 3)          # 一個手掌在 x（正規化座標）是多少

MINI = """
[[actions]]
id = "play"
type = "hotkey"
label = "播放"
keys = ["playpause"]
"""
# 固定增益（約 0.3.0 的手感：一個鏡頭畫面寬≈一個螢幕寬）：這裡測的是手的狀態，軌跡的幅度照舊（增益曲線是 P2 的 test_cursor_realism）
AIR = MINI + "\n[air_mouse]\nenabled = true\ngain = [0.02, 0.02, 10.0, 3.5]\n"


# ---------------------------------------------------------------- 共用

def make(tmp_path, platform, text: str = AIR, camera: bool = True) -> Runtime:
    r = Runtime(configmod.parse(text), platform, token=TOKEN, port=PORT, home=tmp_path)
    if camera:
        r.camera_state = {"state": "watching", "message": ""}  # 假裝鏡頭開著（測試沒有鏡頭）
    return r


def capture(r: Runtime) -> list[dict]:
    got: list[dict] = []
    real = r.hub.publish
    r.hub.publish = lambda ev: (got.append(ev), real(ev))[1]
    return got


def pres(r: Runtime) -> dict:
    return r.ext["presence"].public()


def feed(r: Runtime, seq, watch: list | None = None) -> None:
    """一格一格餵。A6：每一格之後，手的狀態不是「接手中」＝沒有任何鍵是按著的。``watch`` 收 (t, 狀態, 按著的鍵, 游標)。"""
    for t, hs in seq:
        r._on_frame(t, hs)
        st = pres(r)
        down = set(r.air.mouse.down)
        if st["state"] != "engaged":
            assert not down, (t, st, down)
        if not r.air.active:
            assert not down, (t, down)
        if watch is not None:
            watch.append((t, st, down, r.air.mouse.pos))


def calls(r: Runtime, kind: str) -> list[tuple]:
    return [c for c in r.air.mouse.calls if c[0] == kind]


def moves_after(r: Runtime, n: int) -> list[tuple]:
    return [c for c in r.air.mouse.calls[n:] if c[0] == "move"]


def end_of(seq) -> float:
    return seq[-1][0] + 1 / FPS


def ready_then_drag(x=0.5, y=0.5, to=(0.6, 0.5)):
    """張開停住（對位）→ 捏住（變成拖曳）→ 捏著往右拖。"""
    return frames2([(0.6, {R: ((x, y), None, "open")}), (0.6, {R: ((x, y), None, "pinch")}),
                    (0.4, {R: ((x, y), to, "pinch")}), (0.2, {R: (to, None, "pinch")})])


@pytest.fixture
def air(tmp_path, platform):
    r = make(tmp_path, platform)
    r.air_mouse_set(True)
    yield r
    r.shutdown()
    assert r.air.mouse.down == set()


def dragging(r: Runtime, seq) -> None:
    feed(r, seq)
    assert r.air.mouse.down == {"left"} and r.air.dragging
    assert pres(r)["state"] == "engaged" and pres(r)["mode"] == "mouse"


# ---------------------------------------------------------------- 契約：事件的形狀、設定、掛上去了

def test_the_event_and_state_carry_the_contract_fields(air):
    got = capture(air)
    st = pres(air)
    assert set(pm.idle()) <= set(st) and {"phase", "hold", "keep_open"} <= set(st)
    assert st["state"] in pm.STATES and st["mode"] in pm.MODES and st["edge"] in pm.EDGES and st["phase"] in pm.PHASES
    feed(air, frames2([(0.6, {R: ((0.5, 0.5), None, "open")})]))
    evs = [e for e in got if e["type"] == "presence"]
    assert evs and all(set(pm.idle()) <= set(e) for e in evs)
    assert [e["state"] for e in evs][-1] == "engaged" and evs[-1]["mode"] == "mouse" and evs[-1]["hand"] == R
    n = len(evs)
    feed(air, frames2([(0.3, {R: ((0.5, 0.5), None, "open")})], t0=0.7))
    assert len([e for e in got if e["type"] == "presence"]) == n  # 沒變就不推
    assert air.public_state()["presence"]["state"] == "engaged"


def test_presence_section_defaults_and_validation():
    cfg = configmod.parse("")
    assert cfg.presence == PresenceConfig()
    cfg = configmod.parse('[presence]\nmain_hand = "left"\ndisengage = "none"\nkeep_open = 5\n'
                          'face_zone = [0.2, 0.0, 0.8, 0.5]\nkeyboard_line = 0.85\n')
    p = cfg.presence
    assert (p.main_hand, p.disengage, p.keep_open, p.face_zone, p.keyboard_line) == (
        "left", "none", 5.0, (0.2, 0.0, 0.8, 0.5), 0.85)
    with pytest.raises(configmod.ConfigError) as exc:
        configmod.parse('[presence]\nkeep_open = -1\nkeyboard_line = 2\n')
    assert "keep_open" in str(exc.value) and "keyboard_line" in str(exc.value)


def test_off_when_nothing_continuous_is_on_and_when_the_camera_stops(tmp_path, platform):
    r = make(tmp_path, platform, MINI)
    try:
        r.ui_visible = False  # 收起來、空中滑鼠沒開：手勢照樣有，但沒有連續的控制＝關
        feed(r, frames2([(0.6, {R: ((0.5, 0.5), None, "open")})]))
        assert pres(r)["state"] == "off" and pres(r)["mode"] == ""
        r.ui_visible = True   # 展開＝用手選
        feed(r, frames2([(0.6, {R: ((0.5, 0.5), None, "open")})], t0=1.0))
        assert pres(r)["state"] == "engaged" and pres(r)["mode"] == "nav"
        r.camera_state = {"state": "off", "message": ""}
        r.ext["presence"]._frame_wall -= 5  # 好幾秒沒有影格了
        r.poll_extensions()
        assert pres(r)["state"] == "off" and pres(r)["reason"] == "camera"
    finally:
        r.shutdown()


# ---------------------------------------------------------------- §11.10：離開、回來

def test_1_a_short_blip_changes_nothing(air):
    """手消失 0.2 秒再出現：沒有狀態變化、游標連續、沒有對位。"""
    seq = frames2([(0.6, {R: ((0.5, 0.5), None, "open")}), (0.4, {R: ((0.5, 0.5), (0.6, 0.5), "open")})])
    watch: list = []
    feed(air, seq, watch)
    assert air.air.status == "active"
    before = air.air.mouse.pos
    n = len(air.air.mouse.calls)
    t = end_of(seq)
    feed(air, frames2([(0.2, {}), (0.3, {R: ((0.62, 0.5), (0.7, 0.5), "open")})], t0=t), watch)
    states = {w[1]["state"] for w in watch if w[0] >= t}
    assert states == {"engaged"}  # 沒有暫停、沒有對位
    assert air.air.status == "active" and not [c for c in air.air.mouse.calls[n:] if c[0] in ("down", "up")]
    assert air.air.mouse.pos[0] > before[0]  # 回來馬上接著動（沒有等 0.4 秒）
    first = moves_after(air, n)[0]
    assert abs(first[1] - before[0]) < 0.12  # 連續：第一個移動是手的位移，不是跳到別的地方


def test_2_gone_for_a_second_pauses_and_nothing_moves(air):
    """手消失 1 秒：進暫停；之後沒有任何滑鼠事件；游標位置等於消失前最後一格。"""
    seq = frames2([(0.6, {R: ((0.5, 0.5), None, "open")}), (0.4, {R: ((0.5, 0.5), (0.6, 0.5), "open")}),
                   (0.3, {R: ((0.6, 0.5), None, "open")})])
    feed(air, seq)
    pos = air.air.mouse.pos
    n = len(air.air.mouse.calls)
    feed(air, frames2([(1.0, {})], t0=end_of(seq)))
    assert pres(air)["state"] == "paused" and pres(air)["reason"] == "lost" and pres(air)["phase"] == "away"
    assert air.air.mouse.calls[n:] == [] and air.air.mouse.pos == pos


def test_3_dragging_then_gone_lets_go_when_it_pauses(air):
    """拖曳中手消失：進暫停的那一格有一個 up，之後沒有任何鍵是按著的。"""
    seq = ready_then_drag()
    dragging(air, seq)
    watch: list = []
    feed(air, frames2([(1.5, {})], t0=end_of(seq)), watch)
    ups = calls(air, "up")
    assert len(ups) == 1 and air.air.mouse.down == set()
    paused_at = next(w[0] for w in watch if w[1]["state"] == "paused")
    released_at = next(w[0] for w in watch if not w[2])
    assert paused_at == released_at  # 同一格
    assert pres(air)["reason"] == "released"  # 畫面說「拖曳在這裡放開了」


def test_4_coming_back_elsewhere_settles_then_moves_relatively(air):
    """手從畫面另一個位置回來：0.4 秒內沒有移動事件；之後第一個移動是手的位移、沒有跳。"""
    seq = frames2([(0.6, {R: ((0.5, 0.5), None, "open")}), (0.4, {R: ((0.5, 0.5), (0.6, 0.5), "open")}),
                   (1.0, {})])
    feed(air, seq)
    pos = air.air.mouse.pos
    n = len(air.air.mouse.calls)
    t = end_of(seq)
    back = frames2([(0.4, {R: ((0.3, 0.7), None, "open")})], t0=t)
    watch: list = []
    feed(air, back, watch)
    assert moves_after(air, n) == [] and air.air.mouse.pos == pos
    assert {w[1]["phase"] for w in watch} <= {"settling", "engaged"}
    feed(air, frames2([(0.4, {R: ((0.3, 0.7), None, "open")}), (0.3, {R: ((0.3, 0.7), (0.35, 0.7), "open")})],
                      t0=end_of(back)))
    mv = moves_after(air, n)
    assert mv and abs(mv[0][1] - pos[0]) < 0.02  # 從游標原本的地方開始（不是跳到 0.3）
    assert air.air.mouse.pos[0] > pos[0]       # 手往右、游標往右


def test_5_coming_back_pinched_never_clicks_until_released(air):
    """捏著回來：沒有 down、沒有 click；放開再捏才有。"""
    seq = frames2([(0.6, {R: ((0.5, 0.5), None, "open")}), (1.0, {}),
                   (1.0, {R: ((0.5, 0.5), None, "pinch")})])
    feed(air, seq)
    assert not calls(air, "down") and not calls(air, "up")
    feed(air, frames2([(0.2, {R: ((0.5, 0.5), None, "open")}), (0.1, {R: ((0.5, 0.5), None, "pinch")}),
                       (0.5, {R: ((0.5, 0.5), None, "open")})], t0=end_of(seq)))
    assert len(calls(air, "down")) == 1 and len(calls(air, "up")) == 1  # 放開再捏一下＝點一下


def test_a_pinch_started_while_settling_needs_a_release(air):
    """對位的 0.4 秒裡開始捏、捏過了 0.4 秒才放開：不是點擊（11.9 第 1 條）；放開再捏才算。"""
    seq = frames2([(0.2, {R: ((0.5, 0.5), None, "open")}), (0.5, {R: ((0.5, 0.5), None, "pinch")}),
                   (0.3, {R: ((0.5, 0.5), None, "open")})])
    feed(air, seq)
    assert not calls(air, "down")
    feed(air, frames2([(0.1, {R: ((0.5, 0.5), None, "pinch")}), (0.4, {R: ((0.5, 0.5), None, "open")})], t0=end_of(seq)))
    assert len(calls(air, "down")) == 1


def test_6_fist_is_a_clutch(air):
    """握拳 0.3 秒：進暫停；握著拳移動 2 個手掌：游標不動；張開：SETTLE 秒後相對接續。"""
    seq = frames2([(0.6, {R: ((0.5, 0.5), None, "open")}), (0.3, {R: ((0.5, 0.5), (0.55, 0.5), "open")})])
    feed(air, seq)
    t = end_of(seq)
    fist = frames2([(0.4, {R: ((0.55, 0.5), None, "fist")})], t0=t)
    feed(air, fist)
    assert pres(air)["state"] == "paused" and pres(air)["reason"] == "fist"
    pos = air.air.mouse.pos
    n = len(air.air.mouse.calls)
    carry = frames2([(0.6, {R: ((0.55, 0.5), (0.55 - 2 * PALM_X, 0.5), "fist")})], t0=end_of(fist))
    feed(air, carry)
    assert moves_after(air, n) == [] and air.air.mouse.pos == pos
    reopen = frames2([(pm.SETTLE - 0.1, {R: ((0.55 - 2 * PALM_X, 0.5), None, "open")})], t0=end_of(carry))
    feed(air, reopen)
    assert pres(air)["state"] == "paused" and moves_after(air, n) == []  # 還在對位
    feed(air, frames2([(0.3, {R: ((0.55 - 2 * PALM_X, 0.5), None, "open")}),
                       (0.3, {R: ((0.55 - 2 * PALM_X, 0.5), (0.4, 0.5), "open")})], t0=end_of(reopen)))
    assert pres(air)["state"] == "engaged"
    mv = moves_after(air, n)
    assert mv and abs(mv[0][1] - pos[0]) < 0.03 and air.air.mouse.pos[0] > pos[0]  # 從原地相對接續


def test_7_a_short_fist_is_not_leaving_and_a_pinch_is_not_a_fist(air):
    seq = frames2([(0.6, {R: ((0.5, 0.5), None, "open")}), (0.2, {R: ((0.5, 0.5), None, "fist")}),
                   (0.3, {R: ((0.5, 0.5), None, "open")}), (0.4, {R: ((0.5, 0.5), None, "pinch")}),
                   (0.4, {R: ((0.5, 0.5), (0.55, 0.5), "pinch")})])  # P2：延後按下，捏住移出死區才是拖曳
    watch: list = []
    feed(air, seq, watch)
    assert all(w[1]["state"] == "engaged" for w in watch if w[0] >= 0.45)
    assert air.air.dragging  # 捏住（另外三指鬆著）＝拖曳，不是握拳


@pytest.mark.parametrize("how", ["esc", "both_palms", "hotkey"])
def test_8_stop_while_paused_is_off_not_paused(tmp_path, platform, how):
    hotkeys: dict = {}
    real = platform.start_hotkey_listener
    platform.start_hotkey_listener = lambda keys, cb: (hotkeys.__setitem__(tuple(keys), cb), real(keys, cb))[1]
    r = make(tmp_path, platform)
    try:
        r.start()
        r.air_mouse_set(True)
        r.ui_visible = False
        seq = frames2([(0.6, {R: ((0.5, 0.5), None, "open")}), (1.0, {})])
        feed(r, seq)
        assert pres(r)["state"] == "paused"
        t = end_of(seq)
        if how == "both_palms":
            feed(r, frames2([(1.6, {L: ((0.3, 0.5), None, "open"), R: ((0.7, 0.5), None, "open")})], t0=t))
        else:
            hotkeys[("esc",) if how == "esc" else ("ctrl", "alt", "m")]()
            r.executor.submit(lambda: None).result()
        assert not r.air.active
        n = len(r.air.mouse.calls)
        feed(r, frames2([(1.0, {R: ((0.5, 0.5), (0.7, 0.5), "pinch")})], t0=t + 2))
        assert pres(r)["state"] == "off" and pres(r)["mode"] == ""
        assert r.air.mouse.calls[n:] == []  # 再有手也不會動
    finally:
        r.shutdown()


@pytest.mark.parametrize("idle_off, after, status", [(1.0, 61.0, "off"), (0.0, 3600.0, "paused")])
def test_9_idle_off(tmp_path, platform, idle_off, after, status):
    r = make(tmp_path, platform, AIR + f"idle_off = {idle_off}\n")
    try:
        r.air_mouse_set(True)
        r.ui_visible = False  # 啟動器收著（展開的話停了之後是「用手選」）
        feed(r, frames2([(0.6, {R: ((0.5, 0.5), None, "open")})]))
        feed(r, [(0.6 + after + i / FPS, []) for i in range(10)])
        assert r.air.status == status
        assert pres(r)["state"] == ("off" if status == "off" else "paused")
    finally:
        r.shutdown()


def nav_rt(tmp_path, platform) -> Runtime:
    r = make(tmp_path, platform, MINI)
    r.ui_visible = True
    return r


def navs(got, op=None):
    return [e for e in got if e["type"] == "nav" and (op is None or e["op"] == op)]


def test_10_pinch_select_lost_ends_without_entering_and_focus_stays(tmp_path, platform):
    """用手選：捏住移了 2 格、手消失 → end（lost）、沒有 activate；回來再捏住移 1 格 → 第 3 格。"""
    r = nav_rt(tmp_path, platform)
    try:
        got = capture(r)
        seq = frames2([(0.6, {R: ((0.6, 0.4), None, "open")}), (0.3, {R: ((0.6, 0.4), None, "pinch")}),
                       (0.8, {R: ((0.6, 0.4), (0.6, 0.4 + 0.75 * PALM), "pinch")}), (0.2, {R: ((0.6, 0.4 + 0.75 * PALM), None, "pinch")}),
                       (1.5, {})])
        feed(r, seq)
        assert sum(e["delta"] for e in navs(got, "move")) == 2
        assert navs(got, "end")[-1]["reason"] == "lost" and not navs(got, "activate")
        assert pres(r)["state"] == "paused" and pres(r)["mode"] == "nav"
        seq2 = frames2([(0.6, {R: ((0.6, 0.5), None, "open")}), (0.3, {R: ((0.6, 0.5), None, "pinch")}),
                        (0.5, {R: ((0.6, 0.5), (0.6, 0.5 + 0.5 * PALM), "pinch")}), (0.2, {R: ((0.6, 0.5 + 0.5 * PALM), None, "open")})],
                       t0=end_of(seq))
        feed(r, seq2)
        assert sum(e["delta"] for e in navs(got, "move")) == 3 and not navs(got, "activate")
    finally:
        r.shutdown()


def test_11_the_launcher_stays_open_for_keep_open_after_a_pause(tmp_path, platform):
    r = make(tmp_path, platform, MINI + "\n[presence]\nkeep_open = 20\n")
    r.ui_visible = True
    try:
        seq = frames2([(0.6, {R: ((0.6, 0.5), None, "open")}), (0.5, {})])
        feed(r, seq)
        core = r.ext["presence"].core
        assert pres(r)["state"] == "paused" and pres(r)["keep_open"] and core.keeps_open()
        assert core.keeps_open(core.paused_at + 19.9) and not core.keeps_open(core.paused_at + 20.1)
        feed(r, [(30.0, [])])
        assert not pres(r)["keep_open"]  # 20 秒之後照平常的規則收（P3／P4 問 keeps_open）
        feed(r, frames2([(0.6, {R: ((0.6, 0.5), None, "open")})], t0=31.0))
        assert pres(r)["state"] == "engaged" and not pres(r)["keep_open"]
    finally:
        r.shutdown()


def test_12_armed_then_gone_then_back_and_swipe_does_not_fire(tmp_path, platform):
    r = make(tmp_path, platform, MINI + '\n[gestures.bindings]\n"motion.swipe_up" = "play"\n')
    r.ui_visible = False
    try:
        got = capture(r)
        feed(r, frames2([(1.0, {R: ((0.5, 0.6), None, "open")}), (1.0, {}),
                         (0.2, {R: ((0.5, 0.6), (0.5, 0.2), "open")}), (0.5, {})]))
        assert not [e for e in got if e["type"] == "gesture" and e["gesture"] == "motion.swipe_up"]
        # 對照：準備好直接滑＝會觸發
        feed(r, frames2([(1.0, {R: ((0.5, 0.6), None, "open")}), (0.2, {R: ((0.5, 0.6), (0.5, 0.2), "open")}),
                         (0.5, {})], t0=10.0))
        assert [e for e in got if e["type"] == "gesture" and e["gesture"] == "motion.swipe_up" and not e["suppressed"]]
    finally:
        r.shutdown()


def test_13_gesture_box_pinch_carried_back_does_not_run(tmp_path, platform):
    """手勢盒：回來時捏著不執行（指標定住、移動超過半格才換格是網頁的事：practice.js，P12）。"""
    r = make(tmp_path, platform, MINI)
    r.set_panel("box")
    try:
        got = capture(r)
        feed(r, frames2([(0.6, {R: ((0.5, 0.5), None, "open")}), (1.0, {}), (0.15, {R: ((0.5, 0.5), None, "pinch")}),
                         (0.2, {R: ((0.5, 0.5), None, "open")})]))
        ups = [e for e in got if e["type"] == "pinch" and not e["down"]]
        assert ups and not any(e["snap"] for e in ups)
        assert pres(r)["mode"] == "nav"
        # 對照：穩住之後快速捏一下＝執行
        feed(r, frames2([(0.6, {R: ((0.5, 0.5), None, "open")}), (0.15, {R: ((0.5, 0.5), None, "pinch")}),
                         (0.2, {R: ((0.5, 0.5), None, "open")})], t0=5.0))
        ups = [e for e in got if e["type"] == "pinch" and not e["down"]]
        assert ups[-1]["snap"] is True
    finally:
        r.shutdown()


def test_14_at_the_screen_edge_the_cursor_comes_back_at_once(air):
    seq = frames2([(0.6, {R: ((0.3, 0.5), None, "open")}), (0.6, {R: ((0.3, 0.5), (0.85, 0.5), "open")}),
                   (0.3, {R: ((0.85, 0.5), (0.9, 0.5), "open")})])
    feed(air, seq)
    assert air.air.mouse.pos[0] == 1.0  # 推到螢幕邊了
    n = len(air.air.mouse.calls)
    feed(air, frames2([(0.2, {R: ((0.9, 0.5), (0.85, 0.5), "open")})], t0=end_of(seq)))
    mv = moves_after(air, n)
    assert mv and mv[-1][1] < 1.0 and mv[0][1] < 1.0  # 手往回一動游標馬上往回（沒有死區）


def test_15_edge_warning_only_when_moving_outward(tmp_path, platform):
    r = nav_rt(tmp_path, platform)
    try:
        got = capture(r)
        seq = frames2([(0.6, {R: ((0.6, 0.5), None, "open")}), (0.3, {R: ((0.6, 0.5), (0.95, 0.5), "open")})])
        feed(r, seq)
        assert any(e["type"] == "presence" and e["edge"] == "right" for e in got)
        got.clear()
        feed(r, frames2([(0.6, {R: ((0.95, 0.5), (0.6, 0.5), "open")}), (0.6, {R: ((0.6, 0.5), None, "open")})],
                        t0=end_of(seq) + 2.0))
        assert pres(r)["edge"] == ""
        feed(r, frames2([(0.5, {R: ((0.95, 0.5), (0.9, 0.5), "open")})], t0=10.0))  # 在帶子裡、往裡面走
        assert pres(r)["edge"] == ""
    finally:
        r.shutdown()


def test_16_absolute_mapping_never_clicks_while_coming_back(tmp_path, platform):
    r = make(tmp_path, platform, AIR + 'mapping = "absolute"\n')
    try:
        r.air_mouse_set(True)
        feed(r, frames2([(0.6, {R: ((0.5, 0.5), None, "open")}), (1.0, {}), (0.1, {R: ((0.3, 0.6), None, "open")}),
                         (0.3, {R: ((0.3, 0.6), None, "pinch")}), (0.2, {R: ((0.3, 0.6), None, "open")})]))
        assert not calls(r, "down")  # 對位那 0.4 秒裡的捏不算（滑過去用滑的是 P2 的）
    finally:
        r.shutdown()


@pytest.mark.parametrize("hand_cfg, takes", [("right", False), ("any", True)])
def test_17_the_other_hand_cannot_take_over_unless_allowed(tmp_path, platform, hand_cfg, takes):
    r = make(tmp_path, platform, AIR + f'hand = "{hand_cfg}"\n')
    try:
        r.air_mouse_set(True)
        seq = frames2([(0.6, {R: ((0.6, 0.5), None, "open")}), (0.1, {})])
        feed(r, seq)
        n = len(r.air.mouse.calls)
        t = end_of(seq)
        feed(r, frames2([(0.25, {L: ((0.4, 0.5), None, "open")})], t0=t))
        assert pres(r)["state"] == "paused" and pres(r)["hand"] == R  # 擁有者剛離開：先等它
        assert moves_after(r, n) == []
        feed(r, frames2([(1.2, {L: ((0.4, 0.5), (0.3, 0.5), "open")})], t0=t + 0.25))
        assert (pres(r)["hand"] == L) is takes
        assert bool(moves_after(r, n)) is takes
    finally:
        r.shutdown()


def test_18_the_page_gets_the_state_and_every_change(client, runtime):
    st = client.get("/api/state", headers=auth()).json()
    assert st["presence"]["state"] == "off" and set(pm.idle()) <= set(st["presence"])
    got = capture(runtime)
    runtime.ui_visible = True
    for t, hs in frames2([(0.6, {R: ((0.6, 0.5), None, "open")}), (0.5, {})]):
        runtime._on_frame(t, hs)
    states = [e["state"] for e in got if e["type"] == "presence"]
    assert "engaged" in states and states[-1] == "paused"


# ---------------------------------------------------------------- 4.3：拖到一半手不見了

def test_43a_tracking_blip_mid_drag_keeps_holding_and_continues_without_a_jump(air):
    """拖曳中掉 0.5 秒、原地回來還捏著 → 只有一個 down、沒有 up；回來後第一個 move 沒有跳。"""
    seq = ready_then_drag()
    dragging(air, seq)
    pos = air.air.mouse.pos
    watch: list = []
    t = end_of(seq)
    gap = frames2([(0.5, {})], t0=t)
    feed(air, gap, watch)
    assert air.air.mouse.down == {"left"} and air.air.mouse.pos == pos  # 按著、游標定住
    assert pres(air)["hold"] and pres(air)["phase"] == "grace"
    n = len(air.air.mouse.calls)
    feed(air, frames2([(0.1, {R: ((0.61, 0.5), None, "pinch")}), (0.3, {R: ((0.61, 0.5), (0.66, 0.5), "pinch")})],
                      t0=end_of(gap)), watch)
    assert len(calls(air, "down")) == 1 and not calls(air, "up")
    mv = moves_after(air, n)
    assert mv and abs(mv[0][1] - pos[0]) < 0.02  # 接著拖：從定住的地方開始，不跳
    assert air.air.mouse.pos[0] > pos[0] + 0.03  # 手往右、拖著的東西往右
    assert air.air.mouse.down == {"left"}


def test_43b_coming_back_open_drops_it_where_it_was_held(air):
    """掉 0.5 秒回來沒捏 → 一個 up，位置＝定住的位置（拖到那裡放下）。"""
    seq = ready_then_drag()
    dragging(air, seq)
    pos = air.air.mouse.pos
    watch: list = []
    feed(air, frames2([(0.5, {}), (0.3, {R: ((0.6, 0.5), None, "open")})], t0=end_of(seq)), watch)
    assert len(calls(air, "up")) == 1 and air.air.mouse.down == set()
    released = next(w for w in watch if not w[2])
    assert released[3] == pos  # 放開的那一格，游標還在定住的地方


def test_43c_too_long_lets_go_at_one_second(air):
    seq = ready_then_drag()
    dragging(air, seq)
    t = end_of(seq)
    watch: list = []
    feed(air, frames2([(1.2, {})], t0=t), watch)
    released = next(w[0] for w in watch if not w[2])
    assert pm.DRAG_GRACE - 0.05 <= released - t <= pm.DRAG_GRACE + 0.08
    assert pres(air)["state"] == "paused" and pres(air)["reason"] == "released"


def test_43d_leaving_through_the_edge_lets_go_after_edge_exit(air):
    seq = frames2([(0.6, {R: ((0.6, 0.5), None, "open")}), (0.6, {R: ((0.6, 0.5), None, "pinch")}),
                   (0.25, {R: ((0.6, 0.5), (0.935, 0.5), "pinch")})])
    dragging(air, seq)
    t = end_of(seq)
    watch: list = []
    feed(air, frames2([(0.6, {})], t0=t), watch)
    released = next(w[0] for w in watch if not w[2])
    assert pm.EDGE_EXIT - 0.05 <= released - t <= pm.EDGE_EXIT + 0.08


def test_43e_coming_back_far_away_lets_go_first_then_settles(air):
    seq = ready_then_drag()
    dragging(air, seq)
    pos = air.air.mouse.pos
    t = end_of(seq)
    far = (0.6 + 2 * PALM_X, 0.5)
    watch: list = []
    back = frames2([(0.4, {}), (0.6, {R: (far, None, "pinch")})], t0=t)
    feed(air, back, watch)
    assert len(calls(air, "up")) == 1 and len(calls(air, "down")) == 1  # 先放開；還捏著的不算新的拖曳
    assert air.air.mouse.pos == pos  # 放在定住的地方、沒有跳到新的手
    assert any(w[1]["phase"] == "settling" for w in watch)
    n = len(air.air.mouse.calls)
    feed(air, frames2([(0.6, {R: (far, None, "open")}), (0.3, {R: (far, (far[0] + 0.05, 0.5), "open")})],
                      t0=end_of(back)))
    mv = moves_after(air, n)
    assert mv and abs(mv[0][1] - pos[0]) < 0.02  # 重新對位之後從原地相對接續


def test_43f_esc_during_the_gap_lets_go_at_once(tmp_path, platform):
    hotkeys: dict = {}
    real = platform.start_hotkey_listener
    platform.start_hotkey_listener = lambda keys, cb: (hotkeys.__setitem__(tuple(keys), cb), real(keys, cb))[1]
    r = make(tmp_path, platform)
    try:
        r.start()
        r.air_mouse_set(True)
        seq = ready_then_drag()
        dragging(r, seq)
        feed(r, frames2([(0.3, {})], t0=end_of(seq)))
        assert r.air.mouse.down == {"left"}
        hotkeys[("esc",)]()
        r.executor.submit(lambda: None).result()
        assert r.air.mouse.down == set() and not r.air.active
        feed(r, frames2([(0.2, {})], t0=end_of(seq) + 0.3))
        assert pres(r)["mode"] != "mouse" and r.air.mouse.down == set()
    finally:
        r.shutdown()


def test_drag_never_stays_held_longer_than_drag_max(air):
    seq = ready_then_drag()
    dragging(air, seq)
    t = end_of(seq)
    long = [(t + i * 0.5, [hand(0.6, 0.5, PALM, pose="pinch", handedness=R)]) for i in range(int(pm.DRAG_MAX * 2) + 4)]
    feed(air, long)
    assert air.air.mouse.down == set() and len(calls(air, "up")) == 1
    assert len(calls(air, "down")) == 1  # 還捏著：不會自己又按下去（要先放開）


# ---------------------------------------------------------------- 系統暫停（P3：鎖定、安全畫面、全螢幕遊戲）

@pytest.mark.parametrize("how", ["game", "secure"])
def test_a_system_pause_is_paused_by_the_system_not_the_hand_leaving(air, platform, how):
    """P3 暫停全部（遊戲、UAC）：presence 說 paused／system（不是「手離開」：不寬限、不說「在這裡放開了」），按著的鍵放開；
    結束之後還在的手重新對位，還捏著的要先放開。"""
    seq = ready_then_drag()
    dragging(air, seq)
    if how == "game":
        platform.fullscreen = "game"
    else:
        platform.secure = True
    air.poll_extensions(100.0)
    t = end_of(seq)
    watch: list = []
    pinch = frames2([(0.6, {R: ((0.6, 0.5), None, "pinch")})], t0=t)
    feed(air, pinch, watch)
    assert air.air.mouse.down == set() and len(calls(air, "up")) == 1  # 同一格就放開（沒有拖曳寬限）
    st = pres(air)
    assert (st["state"], st["phase"], st["reason"], st["hold"]) == ("paused", "system", how, False)
    platform.fullscreen, platform.secure = "none", False
    air.poll_extensions(101.0)
    watch.clear()
    feed(air, frames2([(0.6, {R: ((0.6, 0.5), None, "pinch")}), (0.3, {R: ((0.6, 0.5), None, "open")})],
                      t0=end_of(pinch)), watch)
    assert any(w[1]["phase"] == "settling" for w in watch)  # 重新對位
    assert len(calls(air, "down")) == 1  # 暫停時還捏著的那一下不算


# ---------------------------------------------------------------- 4.4：實體滑鼠、鍵盤帶

def test_the_physical_mouse_always_wins(air):
    seq = frames2([(0.6, {R: ((0.5, 0.5), None, "open")}), (0.6, {R: ((0.5, 0.5), None, "pinch")}),
                   (0.3, {R: ((0.5, 0.5), (0.55, 0.5), "pinch")})])
    dragging(air, seq)
    air.air.mouse.pos = (0.1, 0.1)  # 你自己動了滑鼠（不是我們送的）
    n = len(air.air.mouse.calls)
    t = end_of(seq)
    feed(air, frames2([(0.5, {R: ((0.55, 0.5), (0.6, 0.5), "pinch")})], t0=t))
    assert air.air.mouse.down == set()  # 放開我們按著的鍵
    assert pres(air)["state"] == "paused" and pres(air)["reason"] == "yield"
    assert moves_after(air, n) == []    # 不跟你搶游標
    # 實體滑鼠還在動：一直讓
    air.air.mouse.pos = (0.2, 0.2)
    feed(air, frames2([(0.9, {R: ((0.6, 0.5), None, "open")})], t0=t + 0.5))
    assert pres(air)["reason"] == "yield" and moves_after(air, n) == []
    # 停 1 秒＋手穩 0.4 秒：從游標現在的位置相對接續
    feed(air, frames2([(1.6, {R: ((0.6, 0.5), None, "open")}), (0.3, {R: ((0.6, 0.5), (0.65, 0.5), "open")})],
                      t0=t + 1.4))
    assert pres(air)["state"] == "engaged"
    mv = moves_after(air, n)
    assert mv and abs(mv[0][1] - 0.2) < 0.03 and air.air.mouse.pos[0] > 0.2


def test_our_own_moves_are_not_the_physical_mouse(air):
    feed(air, frames2([(0.6, {R: ((0.3, 0.5), None, "open")}), (1.5, {R: ((0.3, 0.5), (0.8, 0.4), "open")})]))
    assert pres(air)["state"] == "engaged" and calls(air, "move")


def test_hands_below_the_keyboard_line_do_nothing(tmp_path, platform):
    r = make(tmp_path, platform, AIR + "\n[presence]\nkeyboard_line = 0.8\n")
    try:
        r.air_mouse_set(True)
        seq = frames2([(0.6, {R: ((0.5, 0.9), None, "open")}), (0.3, {R: ((0.5, 0.9), None, "pinch")}),
                       (0.3, {R: ((0.5, 0.9), None, "open")})])
        feed(r, seq)
        assert not calls(r, "down") and not calls(r, "move")
        assert pres(r)["state"] == "paused" and pres(r)["reason"] == "keyboard"
        # 移到線以上穩 0.4 秒：會點
        up = frames2([(0.2, {R: ((0.5, 0.9), (0.5, 0.6), "open")}), (0.5, {R: ((0.5, 0.6), None, "open")}),
                      (0.1, {R: ((0.5, 0.6), None, "pinch")}), (0.4, {R: ((0.5, 0.6), None, "open")})], t0=end_of(seq))
        feed(r, up)
        assert len(calls(r, "down")) == 1
    finally:
        r.shutdown()


def test_keyboard_band_also_mutes_gestures_and_navigation(tmp_path, platform):
    r = make(tmp_path, platform, MINI + '\n[presence]\nkeyboard_line = 0.8\n[gestures.bindings]\n"pose.fist" = "play"\n')
    r.ui_visible = True
    try:
        got = capture(r)
        feed(r, frames2([(0.6, {R: ((0.5, 0.9), None, "open")}), (0.3, {R: ((0.5, 0.9), None, "pinch")}),
                         (0.6, {R: ((0.5, 0.9), (0.5, 0.95), "pinch")}), (0.2, {R: ((0.5, 0.95), None, "open")}),
                         (2.0, {R: ((0.5, 0.9), None, "fist")})]))
        assert not navs(got)
        fists = [e for e in got if e["type"] == "gesture" and e["gesture"] == "pose.fist"]
        assert fists and all(e["suppressed"] == "keyboard" for e in fists)
        assert "鍵盤" in fists[0]["why"]
    finally:
        r.shutdown()


# ---------------------------------------------------------------- 4.1、4.4、4.6：手在忙、遠的手、擁有權

def ctx(**kw) -> Ctx:
    return Ctx(**{"mode": "nav", "consumer": "nav", **kw})


def drive(p: Presence, segs, t0=0.0, size=PALM, **kw):
    """直接餵 Presence（不經過 runtime）。``segs``：(秒數, {手: (起點, 終點, 姿勢)})；姿勢 pinch＝捏著。"""
    out = []
    for t, hs in frames2(segs, t0=t0, size=size):
        frames = {h.handedness: h for h in hs}
        pinching = frozenset(n for n, f in frames.items() if f.pinch_ratio < 0.4)
        p.update(t, frames, ctx(pinching=pinching, **kw))
        out.append((t, p.public(), {n: tr.occupied for n, tr in p.tracks.items()}))
    return out


def scaled(seq, k):
    """把每一格的手放大或縮小（手掌大小乘 k；位置不變）。"""
    out = []
    for t, hs in seq:
        new = []
        for h in hs:
            cx, cy = h.palm_center
            pts = tuple(((x * h.aspect - cx) * k / h.aspect + cx / h.aspect, (y - cy) * k + cy) for x, y in h.points)
            new.append(replace(h, points=pts))
        out.append((t, new))
    return out


FACE_CAL = '\n[presence]\nface_zone = [0.30, 0.0, 0.70, 0.45]\n'  # 校正過的臉的區域


def test_face_guard_needs_a_calibrated_zone():
    """沒校正（不知道臉在哪裡）：畫面上半部中間（往上滑的終點）不擋。"""
    p = Presence()
    drive(p, [(3.0, {R: ((0.5, 0.6), None, "open")})])
    out = drive(p, [(1.0, {R: ((0.5, 0.25), None, "open")})], t0=3.1, size=PALM * 0.7)
    assert out[-1][2][R] != "face"


def test_touching_the_face_is_busy_but_the_same_move_elsewhere_is_not(tmp_path, platform):
    """手從中間移到頭的區域、縮小到 0.7 倍、做捏的形狀（抓頭髮）→ 0 個點擊；同一段在區域外、大小正常 → 會點。"""
    def run(zone_y, k):
        r = make(tmp_path / f"{zone_y}-{k}", platform, AIR + FACE_CAL)  # 碰臉只在校正過、知道臉在哪裡時才擋
        try:
            r.air_mouse_set(True)
            settle = frames2([(3.0, {R: ((0.5, 0.6), None, "open")})])
            feed(r, settle)
            t = end_of(settle)
            move = scaled(frames2([(0.6, {R: ((0.5, 0.6), (0.5, zone_y), "open")}), (0.6, {R: ((0.5, zone_y), None, "open")})],
                                  t0=t), k)
            feed(r, move)
            grab = scaled(frames2([(0.15, {R: ((0.5, zone_y), None, "pinch")}), (0.5, {R: ((0.5, zone_y), None, "open")})],
                                  t0=end_of(move)), k)
            feed(r, grab)
            return calls(r, "down"), pres(r)
        finally:
            r.shutdown()
    downs, st = run(0.25, 0.7)
    assert not downs and st["occupied"] and st["reason"] == "face" and st["state"] == "engaged"
    downs, st = run(0.6, 1.0)
    assert len(downs) == 1 and not st["occupied"]


def test_the_camera_moving_does_not_move_the_cursor_or_fire(tmp_path, platform):
    """4.2：手不動、整個畫面平移 0.3（鏡頭被碰到）→ 游標位移 < 門檻、0 個觸發。"""
    r = make(tmp_path, platform, AIR + '\n[gestures.bindings]\n"motion.swipe_right" = "play"\n')
    try:
        got = capture(r)
        r.air_mouse_set(True)
        seq = frames2([(0.8, {R: ((0.4, 0.5), None, "open")})])
        feed(r, seq)
        pos = r.air.mouse.pos
        moved = frames2([(1.0, {R: ((0.7, 0.5), None, "open")})], t0=end_of(seq))
        watch: list = []
        feed(r, moved, watch)
        assert any(w[1]["reason"] == "jump" for w in watch)  # 跳了一大格：那一下當成手在忙
        x, y = r.air.mouse.pos
        assert abs(x - pos[0]) < 0.003 and abs(y - pos[1]) < 0.003
        assert not [e for e in got if e["type"] == "gesture" and not e["suppressed"]]
        feed(r, frames2([(0.4, {R: ((0.7, 0.5), (0.75, 0.5), "open")})], t0=end_of(moved)))
        assert r.air.mouse.pos[0] > x  # 之後照常（從定住的地方相對接續）
    finally:
        r.shutdown()


def test_after_touching_the_face_the_cursor_continues_from_where_it_stopped(tmp_path, platform):
    r = make(tmp_path, platform, AIR + FACE_CAL)
    try:
        r.air_mouse_set(True)
        settle = frames2([(3.0, {R: ((0.5, 0.6), None, "open")})])
        feed(r, settle)
        face = scaled(frames2([(0.4, {R: ((0.5, 0.6), (0.5, 0.25), "open")}), (1.0, {R: ((0.5, 0.25), None, "open")})],
                              t0=end_of(settle)), 0.7)
        feed(r, face)
        assert pres(r)["occupied"]
        held = r.air.mouse.pos
        back = frames2([(0.4, {R: ((0.3, 0.7), None, "open")}), (0.6, {R: ((0.3, 0.7), None, "open")})], t0=end_of(face))
        feed(r, back)
        assert not pres(r)["occupied"]
        x, y = r.air.mouse.pos
        assert abs(x - held[0]) < 0.01 and abs(y - held[1]) < 0.01  # 不追手在忙時走的路（手回來在別的地方，游標不跳）
    finally:
        r.shutdown()


def test_face_guard_can_be_turned_off():
    p = Presence(PresenceConfig(face_guard=False))
    drive(p, [(3.0, {R: ((0.5, 0.6), None, "open")})])
    p.tracks[R].median = PALM
    out = drive(p, [(0.4, {R: ((0.5, 0.25), None, "open")})], t0=3.1, size=PALM * 0.7)
    assert not out[-1][2][R]


def test_low_confidence_and_flipping_hands_are_busy():
    p = Presence()
    drive(p, [(0.6, {R: ((0.5, 0.6), None, "open")})])
    f = replace(hand(0.5, 0.6, PALM, handedness=R), score=0.2)
    p.update(0.7, {R: f}, ctx())
    assert p.tracks[R].occupied == "unsure" and p.skip(R) == "unsure"
    p2 = Presence()
    drive(p2, [(0.6, {R: ((0.5, 0.6), None, "open")})])
    p2.update(0.7, {R: hand(0.5, 0.6, PALM, handedness=R)}, ctx(flips={R: 2}))
    assert p2.tracks[R].occupied == "unsure"


def test_busy_clears_only_after_it_stopped_for_a_while():
    p = Presence()
    drive(p, [(0.6, {R: ((0.5, 0.6), None, "open")})])
    p.update(0.7, {R: replace(hand(0.5, 0.6, PALM, handedness=R), score=0.2)}, ctx())
    out = drive(p, [(0.5, {R: ((0.5, 0.6), None, "open")})], t0=0.73)
    cleared = next(t for t, _st, occ in out if not occ[R])
    assert cleared - 0.73 >= pm.OCCUPIED_CLEAR - 0.04


def test_size_far_off_the_usual_is_busy():
    p = Presence()
    drive(p, [(3.0, {R: ((0.5, 0.6), None, "open")})])
    assert p.tracks[R].median == pytest.approx(PALM, rel=0.05)
    out = drive(p, [(0.3, {R: ((0.5, 0.6), None, "open")})], t0=3.1, size=PALM * 2.8)
    assert out[-1][2][R] == "size" and p.skip(R) == "hand_size"
    # 慢慢往前靠（10 秒裡）：中位數跟上，不算
    p2 = Presence()
    drive(p2, [(3.0, {R: ((0.5, 0.6), None, "open")})])
    t, k = 3.1, 1.0
    for _ in range(40):
        k *= 1.012
        out = drive(p2, [(0.5, {R: ((0.5, 0.6), None, "open")})], t0=t, size=PALM * k)
        t += 0.5
        assert not out[-1][2][R]


def test_reaching_for_a_cup_is_busy_and_clicks_nothing(tmp_path, platform):
    """拿杯子：手快速伸向畫面下方（> 4 個手掌／秒）、抓握的手型 → 手在忙：0 個點擊。"""
    r = make(tmp_path, platform)
    try:
        r.air_mouse_set(True)
        # 手一直在動（沒有停住準備）：不是要滑動
        seq = frames2([(0.6, {R: ((0.45, 0.5), (0.55, 0.5), "open")}), (0.2, {R: ((0.55, 0.5), (0.6, 0.9), "fist")}),
                       (0.1, {R: ((0.6, 0.9), None, "pinch")}), (0.3, {R: ((0.6, 0.9), (0.5, 0.5), "fist")}),
                       (0.5, {R: ((0.5, 0.5), None, "open")})])
        watch: list = []
        feed(r, seq, watch)
        assert any(w[1]["reason"] == "reach" for w in watch)
        assert not calls(r, "down")
    finally:
        r.shutdown()


def test_a_much_smaller_second_hand_cannot_do_anything_while_you_drag(air):
    seq = ready_then_drag()
    dragging(air, seq)
    t = end_of(seq)
    small = 0.5
    two = []
    for tt, hs in frames2([(0.8, {R: ((0.6, 0.5), (0.65, 0.5), "pinch")})], t0=t):
        two.append((tt, hs + [hand(0.3, 0.4, PALM * small, pose="pinch", handedness=L)]))
    feed(air, two)
    assert pres(air)["hand"] == R and len(calls(air, "down")) == 1 and air.air.owner == R


@pytest.mark.parametrize("ignore, takes", [(True, False), (False, True)])
def test_a_far_hand_cannot_take_over_after_you_leave(tmp_path, platform, ignore, takes):
    r = make(tmp_path, platform, AIR + f"\n[presence]\nignore_far_hands = {str(ignore).lower()}\n")
    try:
        r.air_mouse_set(True)
        seq = frames2([(2.0, {R: ((0.6, 0.5), None, "open")}), (0.6, {})])
        feed(r, seq)
        n = len(r.air.mouse.calls)
        far = [(t, [hand(x, 0.45, PALM * 0.35, handedness=L)])
               for (t, _), x in zip(frames2([(1.5, {})], t0=end_of(seq)), (0.3 + i * 0.002 for i in range(60)))]
        feed(r, far)
        assert (pres(r)["hand"] == L) is takes
        assert bool(moves_after(r, n)) is takes
    finally:
        r.shutdown()


def test_far_hands_do_not_fire_gestures_while_you_are_there(tmp_path, platform):
    r = make(tmp_path, platform, MINI + '\n[gestures.bindings]\n"left.pose.fist" = "play"\n')
    r.ui_visible = False
    try:
        got = capture(r)
        seq = []
        for t, hs in frames2([(4.0, {R: ((0.6, 0.5), None, "open")})]):
            extra = [hand(0.3, 0.4, PALM * 0.35, pose="fist", handedness=L)] if t > 1.0 else []
            seq.append((t, hs + extra))
        feed(r, seq)
        fists = [e for e in got if e["type"] == "gesture" and e["gesture"] == "pose.fist" and e["hand"] == L]
        assert fists and all(e["suppressed"] == "far_hand" for e in fists)
    finally:
        r.shutdown()


def test_main_hand_left_gets_the_air_mouse_when_both_are_there(tmp_path, platform):
    r = make(tmp_path, platform, AIR + '\n[presence]\nmain_hand = "left"\n')
    try:
        r.air_mouse_set(True)
        # 兩隻手都在（右手在動：不是雙手張開停住＝停）
        feed(r, frames2([(0.8, {L: ((0.35, 0.5), None, "open"), R: ((0.65, 0.5), (0.7, 0.45), "open")}),
                         (0.4, {L: ((0.35, 0.5), (0.4, 0.5), "open"), R: ((0.7, 0.45), (0.65, 0.5), "open")})]))
        assert pres(r)["hand"] == L and r.air.owner == L
    finally:
        r.shutdown()


def test_talking_with_both_hands_is_not_a_pause_gesture(tmp_path, platform):
    """4.5（P14 的 A3「講話」）：兩隻手一拍一拍比手畫腳、再攤開停一下＝不是「暫停全部手勢」；停下來不講話再做就照常。"""
    r = make(tmp_path, platform, MINI + '\n[gestures.bindings]\n"two.both_open" = "ui.lock"\n')
    r.ui_visible = False
    try:
        got = capture(r)
        segs = [(0.6, {L: ((0.3, 0.6), None, "open"), R: ((0.7, 0.6), None, "open")})]
        for i in range(8):  # 兩隻手一拍一拍地動（講話）
            a, b = (0.6, 0.72) if i % 2 == 0 else (0.72, 0.6)
            segs.append((0.25, {L: ((0.3, a), (0.3, b), "open"), R: ((0.7, a), (0.7, b), "open")}))
            segs.append((0.15, {L: ((0.3, b), None, "open"), R: ((0.7, b), None, "open")}))
        segs.append((1.6, {L: ((0.3, 0.6), None, "open"), R: ((0.7, 0.6), None, "open")}))  # 攤開停住
        seq = frames2(segs)
        feed(r, seq)
        locks = [e for e in got if e["type"] == "gesture" and e["gesture"] == "two.both_open"]
        assert locks and all(e["suppressed"] == "talk" for e in locks) and not r.locked
        # 不講話了：手放下、再舉起來停住＝照常暫停手勢
        feed(r, frames2([(1.0, {}), (2.0, {L: ((0.3, 0.6), None, "open"), R: ((0.7, 0.6), None, "open")})], t0=end_of(seq)))
        assert r.locked
    finally:
        r.shutdown()


def test_two_hand_gestures_are_not_blocked_by_one_hands_reasons():
    p = Presence(PresenceConfig(keyboard_line=0.5))
    drive(p, [(0.6, {R: ((0.5, 0.9), None, "open")})])
    assert p.skip(R) == "keyboard" and p.skip(None) is None


# ---------------------------------------------------------------- 用手選：跟丟 ≤ 1 秒接著選、暫停的手

def test_pinch_select_blip_continues_the_same_pinch(tmp_path, platform):
    r = nav_rt(tmp_path, platform)
    try:
        got = capture(r)
        y0 = 0.4
        seq = frames2([(0.6, {R: ((0.6, y0), None, "open")}), (0.3, {R: ((0.6, y0), None, "pinch")}),
                       (0.5, {R: ((0.6, y0), (0.6, y0 + 0.4 * PALM), "pinch")}), (0.6, {}),
                       (0.1, {R: ((0.61, y0 + 0.42 * PALM), None, "pinch")}),
                       (0.5, {R: ((0.61, y0 + 0.42 * PALM), (0.61, y0 + 0.8 * PALM), "pinch")}),
                       (0.2, {R: ((0.61, y0 + 0.8 * PALM), None, "open")})])
        feed(r, seq)
        assert len(navs(got, "start")) == 1  # 同一次捏
        assert sum(e["delta"] for e in navs(got, "move")) == 2  # 回來沒有亂跳格
        assert not navs(got, "activate") and navs(got, "end")[-1]["reason"] == "move"
    finally:
        r.shutdown()


def test_a_fist_ends_the_pinch_select_without_entering(tmp_path, platform):
    r = nav_rt(tmp_path, platform)
    try:
        got = capture(r)
        feed(r, frames2([(0.6, {R: ((0.6, 0.4), None, "open")}), (0.3, {R: ((0.6, 0.4), None, "pinch")}),
                         (0.5, {R: ((0.6, 0.4), None, "fist")}), (0.6, {R: ((0.6, 0.4), None, "open")})]))
        assert not navs(got, "activate")
        assert pres(r)["state"] == "engaged"  # 張開了、穩住了：回來
    finally:
        r.shutdown()


def test_view_strips_pinches_of_settling_hands_and_pauses_blocked_ones():
    p = Presence(PresenceConfig(keyboard_line=0.8))
    s = HandSample(pinching=True, closing=True, point=(0.6, 0.5), palm=PALM, tip=(0.45, 0.5))
    drive(p, [(0.1, {R: ((0.5, 0.5), None, "pinch")}), (0.1, {L: ((0.5, 0.9), None, "open")})])
    out = p.view(0.2, {R: s, L: s}, ctx())
    assert out[R].pinching is False and not out[R].paused     # 剛進來還捏著：要先放開
    assert out[L].pinching is False and out[L].paused == "keyboard"


# ---------------------------------------------------------------- 小工具

def test_grace_verdicts_and_limits():
    g = pm.Grace(0.0, (1.0, 0.5), PALM, out=False, held=True)
    assert g.limit == pm.DRAG_GRACE and not g.expired(0.9) and g.expired(1.1)
    assert g.back((1.0 + 1.4 * PALM, 0.5), PALM, True) == "regrab"
    assert g.back((1.0 + 1.6 * PALM, 0.5), PALM, True) == "far"
    assert g.back((1.0, 0.5), PALM, False) == "release"
    assert pm.Grace(0.0, (0, 0), PALM, out=True, held=True).limit == pm.EDGE_EXIT
    assert pm.Grace(0.0, (0, 0), PALM, out=True, held=False).limit == pm.LOST_GRACE


@pytest.mark.parametrize("pt, vel, want", [((0.97, 0.5), (0.0, 0.0), "right"), ((0.94, 0.5), (0.5, 0.0), "right"),
                                           ((0.94, 0.5), (-0.5, 0.0), ""), ((0.5, 0.95), (0.0, 0.4), "bottom"),
                                           ((0.5, 0.5), (3.0, 0.0), "")])
def test_leaving(pt, vel, want):
    assert pm.leaving((pt,), vel) == want


def test_the_numbers_are_the_documented_ones():
    assert (pm.LOST_GRACE, pm.SETTLE, pm.FIST_HOLD, pm.DRAG_GRACE, pm.EDGE_EXIT, pm.REGRAB) == (0.3, 0.4, 0.3, 1.0, 0.3, 1.5)
    assert (pm.EDGE_WARN, pm.EDGE_BLOCK, pm.OWNER_GRACE, pm.YIELD_PX, pm.YIELD_QUIET) == (0.08, 0.04, 0.5, 8.0, 1.0)
    assert pm.SETTLE_NAV == 0.25 and pm.SETTLE_NAV <= pm.SETTLE
    assert math.isclose(pm.FAR_HAND, 0.45) and pm.SIZE_BAND == (0.4, 2.5) and math.isclose(pm.LOW_SCORE, 0.35)


def test_a_relaxed_half_curled_hand_is_not_a_fist_for_the_toolbar_but_is_for_the_air_mouse():
    """2026-12-23：放鬆、半彎的手（捏之前最常見的手）四指都「沒伸直」，以前算握拳 → 用手選 0.3 秒就暫停，快速捏一下的範圍
    86% → 4%。用手選要真的拳頭（指尖都收回手掌附近）；空中滑鼠照舊四指收起就算（打字、講話的手不點，A4）。"""
    from gesture_toy.gestures.library.synth import make_hand
    from gesture_toy.gestures.landmarks import HandFrame

    def frame(pose: str) -> HandFrame:
        h = make_hand(pose, center=(0.5, 0.5), size=0.15, aspect=16 / 9)
        return HandFrame(tuple((x, y) for x, y, _ in h.landmarks), aspect=16 / 9, handedness="right",
                         z=tuple(z for _, _, z in h.landmarks), score=0.97)

    relaxed, fist = frame("relaxed"), hand(0.5, 0.5, 0.15, pose="fist", aspect=16 / 9, handedness="right")
    assert pm.fist_reach(fist) <= pm.FIST_MAX_REACH < pm.fist_reach(relaxed)
    for consumer, mode, want in (("nav", "nav", ""), ("mouse", "mouse", "fist")):
        p = Presence()
        ctx = Ctx(mode=mode, consumer=consumer)
        for i in range(40):
            p.update(i / 30, {"right": relaxed}, ctx)
        assert p.tracks["right"].blocked == want, consumer
        q = Presence()
        for i in range(40):
            q.update(i / 30, {"right": fist}, ctx)
        assert q.tracks["right"].blocked == "fist", consumer  # 真的拳頭兩邊都是離合器


@pytest.mark.parametrize("consumer, at, want", [
    ("nav", (0.06, 0.5), "present"), ("mouse", (0.06, 0.5), "present"),    # 預警帶（4%～8%）：照樣對位
    ("mouse", (0.02, 0.5), "settling"), ("mouse", (0.5, 0.98), "settling"),  # 空中滑鼠：最邊上（< 4%）不對位
    ("nav", (0.02, 0.5), "present"), ("nav", (0.5, 0.02), "present"),       # 用手選：左、右、上的最邊上照常
    ("nav", (0.5, 0.98), "settling"),                                       # 下緣（鍵盤、桌上的手）不對位
])
def test_the_edge_band_only_warns_and_only_the_very_edge_holds_settling(consumer, at, want):
    p = Presence()
    ctx = Ctx(mode=consumer, consumer=consumer)
    for i in range(30):
        p.update(i / 30, {"right": hand(at[0], at[1], 0.15, pose="open", handedness="right")}, ctx)
    assert p.tracks["right"].phase == want
