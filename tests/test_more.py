"""S-B：空中滑鼠的「更多」環、中鍵（點、拖）、黏鍵、兩手縮放、量過才開的無名指（lab/more.py；v040-experience.md 9.3～9.6、9.10）。

上半是單元測試（直接餵 presence 過濾好的 ``HandSample``，跟 ``test_mouse_buttons.py`` 同一套樣子）；下半走真的管線
（runtime → HandTracker → presence → 空中滑鼠；``frames2`` 的兩隻手、``cursorlab`` 的 3D 手、``realistic`` 的日常動作）。
每一個測試結束時都沒有按著的鍵——**含鍵盤的修飾鍵**（DryRunMouse 把 Ctrl／Shift 也記在 ``down``）。
"""

from __future__ import annotations

import math
from dataclasses import replace

import pytest

from gesture_toy import config as configmod
from gesture_toy.config import ConfigError
from gesture_toy.gestures.library import realistic
from gesture_toy.gestures.synthetic import frames2, library_frames
from gesture_toy.lab import air_mouse as am
from gesture_toy.lab import cursorlab as cl
from gesture_toy.lab import more
from gesture_toy.lab.air_mouse import AirMouseConfig
from gesture_toy.platform import mouse as mousemod
from gesture_toy.platform.mouse import DryRunMouse
from gesture_toy.runtime import Runtime
from test_air_mouse import ASP, FPS, PALM, Clock, fake_windows, palms, s, slide, started

from conftest import PORT, TOKEN

R, L = "right", "left"


@pytest.fixture
def released():
    """任何一個測試結束時：沒有按著的鍵（滑鼠的鍵、Ctrl、Shift；9.10 第 8 條的最後一句）。"""
    made = []

    def make(*a, **k):
        got = started(*a, **k)
        made.append(got)
        return got
    yield make
    for air, m, c in made:
        air.stop(c.t, "test")
        assert m.down == set()


def ops(c: Clock, *names: str) -> list[dict]:
    return [e for e in c.out if e["op"] in names]


def buttons(m: DryRunMouse) -> list[tuple]:
    """滑鼠鍵與修飾鍵的每一下（照順序）。"""
    return [c for c in m.calls if c[0] in ("down", "up", "keydown", "keyup")]


def presses(m: DryRunMouse, start) -> list[tuple]:
    """每一次按下（滑鼠鍵）的時候游標在哪。"""
    pos, out = start, []
    for call in m.calls:
        if call[0] == "move":
            pos = (call[1], call[2])
        elif call[0] == "down":
            out.append((call[1], pos))
    return out


def ring_up(c: Clock, slot: str, x: float = 0.5, y: float = 0.5, *, hold: float = 0.7, dist: float = 0.65,
            release: bool = True) -> None:
    """捏住不動 ``hold`` 秒（環出現）→ 捏著往 ``slot`` 的方向移 ``dist`` 個手掌 → 放開（點擊在放開後 0.1 秒送出）。"""
    c.run(hold, x=x, y=y, pinch=True)
    dx, dy = more.DIRS[slot] if slot != "center" else (0.0, 0.0)
    c.run(0.25, make=lambda i, n: s(x + palms(dist * dx) * (i + 1) / n, y + dist * dy * PALM * (i + 1) / n, pinch=True))
    c.run(0.1, x=x + palms(dist * dx), y=y + dist * dy * PALM, pinch=True)
    if release:
        c.run(0.3, x=x + palms(dist * dx), y=y + dist * dy * PALM)
        c.run(0.3, make=slide(x + palms(dist * dx), x, y=y))  # 手回到原處（下一下從那裡開始）
        c.run(0.3, x=x, y=y)


def tap(c: Clock, x: float = 0.5, y: float = 0.5, hold: float = 0.1, after: float = 0.4) -> None:
    for k in range(3):
        c.run(1 / FPS, x=x, y=y, r=(0.9 - 0.5 * (k + 1) / 3, 1.0, 1.1))
    c.run(hold, x=x, y=y, pinch=True)
    c.run(after, x=x, y=y)


# ================================================================ 「更多」環

def test_holding_still_opens_the_ring_and_up_is_a_middle_click_at_the_frozen_point(released):
    """9.10 第 1 條：環 → 中鍵。捏住不動 0.6 秒 → 環長出來（光圈：「更多」環的格子）→ 往上 0.5 個手掌 → 放開＝中鍵，
    在凍住的那一點（游標在捏之前的位置），什麼左鍵都沒有。"""
    air, m, c = released()
    c.run(0.6, x=0.5)
    frozen = m.pos
    c.run(0.7, x=0.5, pinch=True)
    assert air.ring is not None and ops(c, "ring")[0]["phase"] == "open"
    state, label = air.halo_state()
    words, sel = air.halo_ring()
    assert state == "ring" and "取消" in label and sel is None
    assert words == {"up": "中鍵", "right": "右鍵", "down": "取消", "left": "+Ctrl", "up_left": "+Shift", "up_right": "中鍵拖"}
    assert m.down == set() and not buttons(m)  # 延後按下：環開著的時候什麼鍵都還沒按
    c.run(0.25, make=lambda i, n: s(0.5, 0.5 - 0.65 * PALM * (i + 1) / n, pinch=True))
    assert air.halo_ring()[1] == "up" and air.halo_state() == ("ring", "放開＝中鍵")
    assert m.pos == pytest.approx(frozen)  # 選格的時候游標不動
    c.run(0.3, x=0.5, y=0.5 - 0.65 * PALM)
    assert buttons(m) == [("down", "middle"), ("up", "middle")]
    assert presses(m, frozen) == [("middle", pytest.approx(frozen, abs=1e-3))]
    assert {"op": "click", "button": "middle", "count": 1} in c.out and air.ring is None


@pytest.mark.parametrize("slot,want", [("right", [("down", "right"), ("up", "right")]), ("down", []), ("center", [])])
def test_the_ring_right_is_a_right_click_down_and_the_middle_cancel(released, slot, want):
    """環 → 右鍵（拇指碰中指認不穩的人也有右鍵）；往下＝取消、原地放開＝取消（9.10 第 4 條：0.7 秒＝環、原地放開＝0 個事件）。"""
    air, m, c = released()
    c.run(0.6, x=0.5)
    ring_up(c, slot)
    assert buttons(m) == want
    if not want:
        assert {"op": "click_cancelled", "reason": "ring"} in c.out


def test_coming_back_to_the_middle_cancels(released):
    air, m, c = released()
    c.run(0.6, x=0.5)
    c.run(0.7, x=0.5, pinch=True)
    c.run(0.25, make=lambda i, n: s(0.5 + palms(0.7) * (i + 1) / n, 0.5, pinch=True))
    assert air.halo_ring()[1] == "right"
    c.run(0.25, make=lambda i, n: s(0.5 + palms(0.7) * (1 - (i + 1) / n), 0.5, pinch=True))
    assert air.halo_ring()[1] is None
    c.run(0.3, x=0.5)
    assert not buttons(m)


def test_three_seconds_without_choosing_cancels_the_ring(released):
    air, m, c = released()
    c.run(0.6, x=0.5)
    c.run(0.7 + more.TIMEOUT + 0.1, x=0.5, pinch=True)
    assert air.ring is None and {"op": "click_cancelled", "reason": "ring_timeout"} in c.out
    c.run(0.25, make=lambda i, n: s(0.5, 0.5 - 0.7 * PALM * (i + 1) / n, pinch=True))  # 太晚了：移動也不會再選
    c.run(0.3, x=0.5, y=0.5 - 0.7 * PALM)
    assert not buttons(m) and air.halo_ring() is None


def test_a_moving_pinch_never_opens_the_ring(released):
    """捏著移出死區＝拖（不是環）；捏住滿 0.6 秒的那一刻手還在動（要開始拖了）＝不開環，接著照樣是拖。"""
    air, m, c = released()
    c.run(0.6, x=0.5)
    c.run(0.15, x=0.5, pinch=True)
    c.run(0.9, make=slide(0.5, 0.5 + palms(1.2), pinch=True))
    c.run(0.3, x=0.5 + palms(1.2))
    assert not ops(c, "ring") and buttons(m) == [("down", "left"), ("up", "left")]
    air, m, c = released()
    c.run(0.6, x=0.5)
    c.run(0.45, x=0.5, pinch=True)
    c.run(0.6, make=slide(0.5, 0.5 + palms(1.0), ease=False, pinch=True))  # 0.45 秒開始穩穩地移：滿 0.6 秒時正在動
    c.run(0.3, x=0.5 + palms(1.0))
    assert not ops(c, "ring") and buttons(m) == [("down", "left"), ("up", "left")]


def test_a_quick_click_and_a_slow_click_are_still_clicks(released):
    """點還是環（9.5）：0.6 秒內放開照舊是點；環要捏住不動滿 0.6 秒。"""
    air, m, c = released()
    c.run(0.6, x=0.5)
    tap(c, hold=0.5)
    assert buttons(m) == [("down", "left"), ("up", "left")] and not ops(c, "ring")


def test_no_ring_when_more_hold_is_zero_or_the_thumb_only_rests(released):
    air, m, c = released(AirMouseConfig(enabled=True, more_hold=0))
    c.run(0.6, x=0.5)
    c.run(1.0, x=0.5, pinch=True)
    assert air.ring is None and not ops(c, "ring")
    c.run(0.3, x=0.5)
    air, m, c = released()
    c.run(0.6, x=0.5)
    c.run(1.0, x=0.5, pinch=True, r=(0.3, 0.9, 1.0))  # 拇指只是靠著（拿手機）：不開環
    assert air.ring is None
    c.run(0.3, x=0.5)
    assert not buttons(m)


def test_the_ring_slots_follow_the_settings():
    base = AirMouseConfig(enabled=True)
    assert set(more.slots_for(base)) == {"up", "right", "down", "left", "up_left", "up_right"}
    assert set(more.slots_for(replace(base, middle_click="off"))) == {"right", "down", "left", "up_left"}
    assert set(more.slots_for(replace(base, sticky_keys=False))) == {"up", "right", "down", "up_right"}
    assert more.slots_for(replace(base, more_hold=0)) == {}
    for words in (more.Ring(0.0, (0, 0), more.slots_for(base)).words(more.Sticky()),):
        assert all(len(w) <= 6 for w in words.values())  # overlay.RING_TEXT：一格最多 6 個字


def test_picking_a_slot_has_hysteresis_and_needs_half_a_palm():
    r = more.Ring(0.0, (0.0, 0.0), more.slots_for(AirMouseConfig()))
    assert not r.point(0.1, (0.0, -0.45)) and r.selected is None       # 還不到半個手掌
    assert r.point(0.2, (0.0, -0.55)) and r.selected == "up"
    ang = math.radians(-90 - 22.5 - 4)  # 上與左上的正中間再偏一點點（近了 8 度 < 12 度）：還是「上」（換格要明顯）
    assert not r.point(0.3, (0.6 * math.cos(ang), 0.6 * math.sin(ang))) and r.selected == "up"
    assert r.point(0.4, (-0.45, -0.45)) and r.selected == "up_left"
    assert r.point(0.5, (0.0, -0.3)) and r.selected is None             # 回到中間


# ================================================================ 鍵盤

def test_the_ring_works_by_keyboard(released):
    """環開著的時候：方向鍵選（像指南針：↑ 再 ← ＝左上）、Enter 送出；之後放開這一次捏什麼都不送。"""
    air, m, c = released()
    c.run(0.6, x=0.5)
    c.run(0.7, x=0.5, pinch=True)
    assert air.ring_key("right") and air.ring.selected == "right"
    air.ring_key("left")
    assert air.ring.selected is None
    air.ring_key("up")
    air.ring_key("left")
    assert air.ring.selected == "up_left"
    air.ring_key("down")
    air.ring_key("right")
    assert air.ring.selected is None
    air.ring_key("right")
    out = air.ring_key("enter")
    assert air.ring is None and {"op": "ring_choose", "do": "right"} in out
    c.run(0.2, x=0.5, pinch=True)
    c.run(0.3, x=0.5)
    assert buttons(m) == [("down", "right"), ("up", "right")]
    assert air.ring_key("enter") == []  # 環沒開：鍵盤什麼都不做


def test_the_runtime_registers_the_ring_keys_only_while_the_ring_is_open(tmp_path, platform, monkeypatch):
    rt = Runtime(configmod.parse("[air_mouse]\nenabled = true\n"), platform, token=TOKEN, port=PORT, home=tmp_path)
    rt.camera_state = {"state": "watching", "message": ""}
    rt.executor.submit = lambda fn, *a, **k: fn(*a, **k)
    keys: dict[str, object] = {}
    stopped: list[str] = []

    def listen(ks, cb):
        keys[ks[0]] = cb
        return lambda k=ks[0]: stopped.append(k)
    monkeypatch.setattr(platform, "start_hotkey_listener", listen)
    try:
        rt.air_mouse_set(True)
        assert set(keys) == {"esc"}
        air = rt.air
        c = Clock(air)
        real = air.update
        air.update = lambda t, smp, **k: [rt._air_event(e) for e in real(t, smp, **k)] and []  # 事件照 runtime 那樣送
        c.run(0.6, x=0.5)
        c.run(0.7, x=0.5, pinch=True)
        assert set(keys) == {"esc", *more.RingKeys.KEYS} and not stopped
        keys["right"]()
        keys["enter"]()
        assert sorted(stopped) == sorted(more.RingKeys.KEYS)  # 送出了＝環收起來＝鍵放掉（Esc 照舊）
        c.run(0.3, x=0.5)
        assert [x for x in air.mouse.calls if x[0] in ("down", "up")] == [("down", "right"), ("up", "right")]
    finally:
        rt.shutdown()
    assert rt.air.mouse.down == set()


# ================================================================ 黏鍵：下一下加 Ctrl／Shift

def test_ctrl_applies_to_exactly_the_next_click(released):
    """9.10 第 8 條：選「加 Ctrl」後的下一次點擊前後有 Ctrl 的按下與放開；再下一次沒有。光圈旁一直看得到「Ctrl」。"""
    air, m, c = released()
    c.run(0.6, x=0.5)
    ring_up(c, "left")
    assert air.sticky.mods == {"ctrl": "once"} and air.halo_state() == ("engaged", "Ctrl")
    assert air.public()["sticky"]["ctrl"] == "once" and not buttons(m)  # 修飾鍵不是一直按著：點的時候才一起送
    c.run(0.5, x=0.5)
    tap(c)
    tap(c)
    assert buttons(m) == [("keydown", "ctrl"), ("down", "left"), ("up", "left"), ("keyup", "ctrl"),
                          ("down", "left"), ("up", "left")]
    assert air.halo_state() == ("engaged", "") and {"op": "click", "button": "left", "count": 1, "mods": ["ctrl"]} in c.out


def test_shift_and_ctrl_together_and_on_a_right_click(released):
    air, m, c = released()
    c.run(0.6, x=0.5)
    ring_up(c, "up_left")
    c.run(0.5, x=0.5)
    ring_up(c, "left")
    assert air.halo_state() == ("engaged", "Ctrl＋Shift")
    c.run(0.5, x=0.5)
    ring_up(c, "right")  # 環上的右鍵也帶著
    assert buttons(m) == [("keydown", "ctrl"), ("keydown", "shift"), ("down", "right"), ("up", "right"),
                          ("keyup", "shift"), ("keyup", "ctrl")]


def test_an_unused_ctrl_lets_go_after_five_seconds(released):
    air, m, c = released()
    c.run(0.6, x=0.5)
    ring_up(c, "left")
    c.run(more.ONCE + 0.2, x=0.5)
    assert not air.sticky.mods and {"op": "sticky", "ctrl": "", "shift": "", "middle_drag": False, "label": ""} in c.out
    tap(c)
    assert buttons(m) == [("down", "left"), ("up", "left")]


def test_choosing_ctrl_twice_locks_it_until_chosen_again_or_thirty_seconds(released):
    air, m, c = released()
    c.run(0.6, x=0.5)
    ring_up(c, "left")
    c.run(0.5, x=0.5)
    ring_up(c, "left")
    assert air.sticky.mods == {"ctrl": "lock"} and air.halo_state() == ("engaged", "Ctrl 鎖住")
    for _ in range(3):
        c.run(0.3, x=0.5)
        tap(c)
    assert [b for b in buttons(m) if b[0] == "keydown"] == [("keydown", "ctrl")] * 3  # 連續多選
    c.run(0.5, x=0.5)
    ring_up(c, "left")  # 第三次＝放掉
    assert not air.sticky.mods
    ring_up(c, "left")
    ring_up(c, "left")
    c.run(more.LOCKED + 0.5, x=0.5)
    assert not air.sticky.mods  # 鎖住的 30 秒沒點＝放掉


@pytest.mark.parametrize("how", ["lost", "stop", "burst"])
def test_any_pause_or_stop_lets_go_of_the_sticky_keys(released, how):
    """9.6：鎖住的也一樣——任何暫停、離開、停都放開（忘了放開的 Ctrl 會讓下一個點擊變成 Ctrl＋點）。"""
    air, m, c = released()
    c.run(0.6, x=0.5)
    ring_up(c, "left")
    ring_up(c, "left")
    assert air.sticky.mods == {"ctrl": "lock"}
    if how == "lost":
        c.gone(0.2)
        c.run(0.6, x=0.5)
    elif how == "stop":
        air.stop(c.t, "esc")
        air.start(c.t)
        c.run(0.6, x=0.5)
    else:
        air._burst(c.t, c.out)
        c.run(am.BURST_PAUSE + 0.5, x=0.5)
    assert not air.sticky.mods
    tap(c)
    assert ("keydown", "ctrl") not in buttons(m) and m.down == set()


def test_a_drag_carries_the_sticky_key_and_lets_go_of_both_on_hand_loss(released):
    """「下一下」也可以是拖：Ctrl＋拖（複製檔案）——按著 Ctrl 按下、拖、放開滑鼠鍵再放開 Ctrl；手不見＝同一格兩個都放開。"""
    air, m, c = released()
    c.run(0.6, x=0.5)
    ring_up(c, "left")
    c.run(0.5, x=0.5)
    c.run(0.15, x=0.5, pinch=True)
    c.run(0.5, make=slide(0.5, 0.5 + palms(1.0), pinch=True))
    assert m.down == {"ctrl", "left"} and air.halo_state() == ("dragging", "Ctrl")
    c.run(0.1, x=0.5 + palms(1.0))
    assert m.down == set() and buttons(m)[-2:] == [("up", "left"), ("keyup", "ctrl")]
    ring_up(c, "left", x=0.5 + palms(1.0))
    c.run(0.5, x=0.5 + palms(1.0))
    c.run(0.15, x=0.5 + palms(1.0), pinch=True)
    c.run(0.5, make=slide(0.5 + palms(1.0), 0.5, pinch=True))
    assert m.down == {"ctrl", "left"}
    c.gone(1 / FPS)
    assert m.down == set() and buttons(m)[-2:] == [("up", "left"), ("keyup", "ctrl")]


# ================================================================ 中鍵拖（自動捲動、平移畫布）

def test_the_ring_arms_a_middle_drag_at_the_frozen_point(released):
    air, m, c = released()
    c.run(0.6, x=0.5)
    ring_up(c, "up_right")
    assert air.halo_state() == ("engaged", "中鍵拖") and air.public()["sticky"]["middle_drag"]
    c.run(0.5, x=0.5)
    frozen = m.pos
    c.run(0.15, x=0.5, pinch=True)
    c.run(0.6, make=lambda i, n: s(0.5, 0.5 + 1.0 * PALM * (i + 1) / n, pinch=True))
    assert m.down == {"middle"} and air.halo_state() == ("dragging", "中鍵") and air.public()["drag_button"] == "middle"
    assert presses(m, frozen)[-1] == ("middle", pytest.approx(frozen, abs=1e-3))
    c.run(0.2, x=0.5, y=0.5 + PALM)
    assert m.down == set() and buttons(m) == [("down", "middle"), ("up", "middle")]
    tap(c, y=0.5 + PALM)  # 用掉了：下一下照舊是左鍵
    assert buttons(m)[-2:] == [("down", "left"), ("up", "left")]


def test_a_tap_after_arming_a_middle_drag_sends_nothing(released):
    """選了「下一下拖用中鍵」卻只點一下：不送（寧可漏：中鍵點一下走環的「中鍵」），用掉。"""
    air, m, c = released()
    c.run(0.6, x=0.5)
    ring_up(c, "up_right")
    c.run(0.5, x=0.5)
    tap(c)
    assert not buttons(m) and {"op": "click_cancelled", "reason": "middle_drag"} in c.out
    tap(c)
    assert buttons(m) == [("down", "left"), ("up", "left")]


def test_a_middle_drag_lets_go_the_same_frame_the_hand_is_lost(released):
    air, m, c = released()
    c.run(0.6, x=0.5)
    ring_up(c, "up_right")
    c.run(0.5, x=0.5)
    c.run(0.15, x=0.5, pinch=True)
    c.run(0.5, make=slide(0.5, 0.5 + palms(1.0), pinch=True))
    assert m.down == {"middle"}
    c.gone(1 / FPS)
    assert m.down == set() and {"op": "up", "reason": "lost", "button": "middle"} in c.out
    assert air.status == "paused"


# ================================================================ 無名指＝中鍵（進階、量過才開）

RING_TOUCH = (1.0, 0.9, 0.05)  # 拇指碰無名指：食指、中指都遠


def ring_tap(c: Clock, x=0.5, y=0.5, hold=0.12):
    for k in range(3):
        c.run(1 / FPS, x=x, y=y, r=(1.0, 0.9, 0.9 - 0.5 * (k + 1) / 3))
    c.run(hold, x=x, y=y, r=RING_TOUCH)
    c.run(0.35, x=x, y=y)


def test_the_ring_finger_is_a_middle_click_only_after_calibration(released):
    """9.10 第 9 條：沒通過校正時 middle_click = "ring_pinch"＝驗證器接受、執行時還是走環；通過後拇指碰無名指＝中鍵、捏住拖＝中鍵拖。"""
    cfg = configmod.parse('[air_mouse]\nenabled = true\nmiddle_click = "ring_pinch"\n').air_mouse
    assert cfg.middle_click == "ring_pinch" and not cfg.ring_pinch_on and cfg.ring_on  # 讀得進來；沒量過＝環照舊
    air, m, c = released(cfg)
    c.run(0.6, x=0.5)
    ring_tap(c)
    assert not buttons(m)
    ok = replace(cfg, ring_pinch_ok=True)
    assert ok.ring_pinch_on
    air, m, c = released(ok)
    c.run(0.6, x=0.5)
    ring_tap(c)
    assert buttons(m) == [("down", "middle"), ("up", "middle")]
    c.run(0.4, x=0.5)
    c.run(0.15, x=0.5, r=RING_TOUCH)
    c.run(0.5, make=slide(0.5, 0.5 + palms(1.0), r=RING_TOUCH))
    assert m.down == {"middle"}
    c.run(0.2, x=0.5 + palms(1.0))
    assert m.down == set()


def test_a_ring_pinch_that_is_not_clearly_the_ring_finger_sends_nothing(released):
    """中指跟著無名指一起彎過來（9.4：最常見的）：分不清楚＝什麼都不送（寧可漏：中指 ↔ 無名指認錯＝右鍵 ↔ 中鍵）。"""
    air, m, c = released(AirMouseConfig(enabled=True, middle_click="ring_pinch", ring_pinch_ok=True))
    c.run(0.6, x=0.5)
    for near in ((1.0, 0.4, 0.08), (1.0, 0.15, 0.1), (0.5, 0.9, 0.08)):
        c.run(0.15, x=0.5, r=near)
        c.run(0.4, x=0.5)
    assert not buttons(m)


def test_the_new_air_mouse_keys_are_validated():
    cfg = configmod.parse('[air_mouse]\nmiddle_click = "off"\nsticky_keys = false\nzoom = "off"\nring_pinch_ok = true\n').air_mouse
    assert (cfg.middle_click, cfg.sticky_keys, cfg.zoom, cfg.ring_pinch_ok) == ("off", False, "off", True)
    d = AirMouseConfig()
    assert (d.middle_click, d.sticky_keys, d.zoom, d.ring_pinch_ok) == ("menu", True, "two_hands", False)
    for bad in ('middle_click = "ring"', 'zoom = "pinch"', 'sticky_keys = "yes"', "ring_pinch_ok = 1"):
        with pytest.raises(ConfigError):
            configmod.parse("[air_mouse]\n" + bad + "\n")


# ================================================================ 兩手縮放（單元：另一隻手直接給）

def zoom_run(c: Clock, seconds: float, mine, theirs) -> None:
    """兩隻手：``mine``／``theirs`` 是 (i, n) → HandSample。"""
    n = max(1, round(seconds * FPS))
    for i in range(n):
        c.out += c.am.update(c.t, {c.hand: mine(i, n)}, other=theirs(i, n))
        c.t += 1 / FPS


def pinched_at(x, y=0.5):
    return lambda i, n: s(x, y, pinch=True)


def apart(x0, x1, y=0.5):
    return lambda i, n: s(x0 + (x1 - x0) * (i + 1) / n, y, pinch=True)


def zooms(m: DryRunMouse) -> list[int]:
    """每一格 Ctrl＋滾輪（keydown ctrl, wheel, keyup ctrl）的方向。"""
    calls, out = m.calls, []
    for i, c in enumerate(calls):
        if c[0] == "wheel" and i and calls[i - 1] == ("keydown", "ctrl") and calls[i + 1] == ("keyup", "ctrl"):
            out.append(c[1] // 120)
    return out


def test_two_hands_pulling_apart_zooms_in_and_together_zooms_out(released):
    """9.10 第 1 條：兩手縮放送的是 Ctrl 按下＋滾輪＋Ctrl 放開；每 10% 一格；這一次捏不是點、不是拖、不是環；游標不動。"""
    air, m, c = released()
    zoom_run(c, 0.6, lambda i, n: s(0.6), lambda i, n: s(0.4))
    frozen = m.pos
    zoom_run(c, 0.4, pinched_at(0.6), pinched_at(0.4))
    assert air.zoom.state == "active" and air.halo_state() == ("pressed", "縮放")
    zoom_run(c, 0.8, apart(0.6, 0.7), apart(0.4, 0.3))  # 距離 0.2 → 0.4（×2）
    zoom_run(c, 0.4, pinched_at(0.7), pinched_at(0.3))
    got = zooms(m)
    assert got == [1] * len(got) and 6 <= len(got) <= 8  # log(2)/log(1.1) ≈ 7.3
    zoom_run(c, 0.8, apart(0.7, 0.6), apart(0.3, 0.4))  # ×0.5
    zoom_run(c, 0.4, pinched_at(0.6), pinched_at(0.4))
    out = zooms(m)[len(got):]
    assert out == [-1] * len(out) and 6 <= len(out) <= 8
    zoom_run(c, 0.4, lambda i, n: s(0.6), lambda i, n: s(0.4))
    assert air.zoom.state == "idle" and {"op": "zoom", "phase": "end", "reason": "released", "notches": 0, "was": "active"} in c.out
    assert not [b for b in buttons(m) if b[0] in ("down", "up")] and not ops(c, "ring", "hold")
    assert m.pos == pytest.approx(frozen, abs=0.002)  # 縮放的時候游標不動


def test_zoom_is_rate_limited(released):
    """甩得很快（0.1 秒變 3 倍）：一格一格送、間隔至少 ZOOM_GAP 秒、最多欠兩格（手停了不會一直縮放）。"""
    air, m, c = released()
    zoom_run(c, 0.6, lambda i, n: s(0.6), lambda i, n: s(0.4))
    zoom_run(c, 0.4, pinched_at(0.6), pinched_at(0.4))
    times = []
    real = m.zoom
    m.zoom = lambda n: (times.append(c.t), real(n))[1]
    zoom_run(c, 0.1, apart(0.6, 0.8), apart(0.4, 0.2))
    zoom_run(c, 1.0, pinched_at(0.8), pinched_at(0.2))
    assert all(b - a >= more.ZOOM_GAP - 1e-9 for a, b in zip(times, times[1:]))
    assert 2 <= len(times) <= 5 and len(times) < math.log(3) / math.log(more.ZOOM_STEP)


@pytest.mark.parametrize("case", ["off", "fast", "late", "one_hand", "elevated"])
def test_no_zoom_when_it_should_not(released, case, platform):
    """縮放關掉；另一隻手捏下去的時候在動（講話、拿東西）；另一隻手早就捏著（拿著筆）——這隻手照樣點得到；只有一隻手；系統管理員的視窗。"""
    cfg = AirMouseConfig(enabled=True, zoom="off" if case == "off" else "two_hands")
    mouse = DryRunMouse(platform=platform)
    air, m, c = released(cfg, mouse=mouse)
    zoom_run(c, 0.6, lambda i, n: s(0.6), lambda i, n: s(0.4))
    if case == "fast":
        zoom_run(c, 0.2, lambda i, n: s(0.6), lambda i, n: s(0.4 - 0.15 * (i + 1) / n, pinch=True))
        zoom_run(c, 0.4, pinched_at(0.6), pinched_at(0.25))
        zoom_run(c, 0.6, apart(0.6, 0.75), apart(0.25, 0.1))
    elif case == "late":
        zoom_run(c, 1.0, lambda i, n: s(0.6), pinched_at(0.4))
        zoom_run(c, 0.12, pinched_at(0.6), pinched_at(0.4))
        zoom_run(c, 0.4, lambda i, n: s(0.6), pinched_at(0.4))
        assert buttons(m) == [("down", "left"), ("up", "left")]  # 另一隻手一直捏著：這隻手的點照樣是點
        return
    elif case == "one_hand":
        c.run(0.4, x=0.6, pinch=True)
        c.run(0.6, make=slide(0.6, 0.7, pinch=True))
    else:
        if case == "elevated":
            platform.elevated = True
        zoom_run(c, 0.4, pinched_at(0.6), pinched_at(0.4))
        zoom_run(c, 0.8, apart(0.6, 0.7), apart(0.4, 0.3))
    assert zooms(m) == [] and ("keydown", "ctrl") not in m.calls
    if case == "elevated":
        assert air.zoom.state == "active" and air.halo_state() == ("blocked", "系統管理員：點不到")


def test_losing_either_hand_ends_the_zoom(released):
    air, m, c = released()
    zoom_run(c, 0.6, lambda i, n: s(0.6), lambda i, n: s(0.4))
    zoom_run(c, 0.4, pinched_at(0.6), pinched_at(0.4))
    zoom_run(c, 0.1, pinched_at(0.6), lambda i, n: None)
    assert air.zoom.state == "idle" and any(e.get("reason") == "lost" for e in ops(c, "zoom"))
    zoom_run(c, 0.4, lambda i, n: s(0.6), lambda i, n: s(0.4))
    zoom_run(c, 0.4, pinched_at(0.6), pinched_at(0.4))
    c.gone(1 / FPS)
    assert air.zoom.state == "idle" and m.down == set()


# ================================================================ 平台層：一次送完、Windows 的 SendInput

def test_dry_run_mouse_clicks_with_modifiers_and_zooms_without_leaving_anything_down():
    m = DryRunMouse()
    m.click("left", ("ctrl", "shift"))
    m.zoom(-2)
    m.zoom(0)
    assert m.calls == [("keydown", "ctrl"), ("keydown", "shift"), ("down", "left"), ("up", "left"), ("keyup", "shift"),
                       ("keyup", "ctrl"), ("keydown", "ctrl"), ("wheel", -240), ("keyup", "ctrl")]
    assert m.down == set()
    with pytest.raises(mousemod.PlatformError):
        m.click("left", ("alt",))  # 只有 Ctrl、Shift（Alt、Win 會叫出選單、開始畫面）


def test_windows_sends_a_modified_click_and_a_zoom_in_one_sendinput():
    metrics = {0: 2560, 1: 1440, 76: 0, 77: 0, 78: 2560, 79: 1440}
    sent = []

    def send(n, arr, size):
        sent.append([(arr[i].type, arr[i].ki.wVk, arr[i].ki.dwFlags) if arr[i].type == 1
                     else (arr[i].type, arr[i].mi.dwFlags, arr[i].mi.mouseData) for i in range(n)])
        return n
    m, _calls, _ctx = fake_windows(metrics, MapVirtualKeyW=lambda vk, kind: 0x1D)
    m.platform.api.user32.SendInput = send
    m.click("middle", ("ctrl",))
    m.zoom(1)
    m.keys(("shift",), True)
    m.keys(("shift",), False)
    up = mousemod.KEYEVENTF_KEYUP
    assert sent[0] == [(1, 0x11, 0), (0, mousemod.MOUSEEVENTF_MIDDLEDOWN, 0), (0, mousemod.MOUSEEVENTF_MIDDLEUP, 0),
                       (1, mousemod.VK_MASK, 0), (1, mousemod.VK_MASK, up), (1, 0x11, up)]
    assert sent[1] == [(1, 0x11, 0), (0, mousemod.MOUSEEVENTF_WHEEL, 120), (1, mousemod.VK_MASK, 0),
                       (1, mousemod.VK_MASK, up), (1, 0x11, up)]
    assert sent[2:] == [[(1, 0x10, 0)], [(1, 0x10, up)]]


# ================================================================ 走真的管線：runtime → HandTracker → presence → 空中滑鼠

AIR = '[[actions]]\nid = "play"\ntype = "hotkey"\nlabel = "播放"\nkeys = ["playpause"]\n\n[air_mouse]\nenabled = true\n'


@pytest.fixture
def rig(tmp_path, platform):
    """dry-run 的 GestureToy（空中滑鼠開著）：餵兩隻手的畫面（``frames2``）、記下事件。結束時什麼鍵都沒按著。"""
    made = []

    def make(extra: str = "", text: str = AIR):
        rt = Runtime(configmod.parse(text + extra), platform, token=TOKEN, port=PORT, home=tmp_path / f"r{len(made)}")
        rt.camera_state = {"state": "watching", "message": ""}
        rt.executor.submit = lambda fn, *a, **k: fn(*a, **k)
        rt.run_action = lambda *a, **k: None
        got: list[dict] = []
        real = rt.hub.publish
        rt.hub.publish = lambda ev: (got.append(ev), real(ev))[1]
        rt.air_mouse_set(True)
        made.append(rt)
        return rt, got
    yield make
    for rt in made:
        rt.shutdown()
        assert rt.air.mouse.down == set(), rt.air.mouse.down


def feed(rt: Runtime, frames) -> None:
    for t, hands in frames:
        rt._on_frame(t, hands)


def air_ops(got: list[dict], *names: str) -> list[dict]:
    return [e for e in got if e["type"] == "air_mouse" and e["op"] in names]


def middle_dragging(rt: Runtime, at=(0.5, 0.5), to=(0.56, 0.5)) -> float:
    """對位 → 選「下一下拖用中鍵」→ 捏住、捏著移（中鍵拖）。回傳最後一格的時間。"""
    seq = frames2([(0.7, {R: (at, None, "open")})])
    feed(rt, seq)
    rt.air.sticky.arm(seq[-1][0], "middle_drag")  # 環的那一段另外測過：這裡直接選好
    seq = frames2([(0.15, {R: (at, None, "pinch")}), (0.4, {R: (at, to, "pinch")})], t0=seq[-1][0] + 1 / FPS)
    feed(rt, seq)
    assert rt.air.mouse.down == {"middle"} and rt.air.dragging
    return seq[-1][0]


@pytest.mark.parametrize("case", ["blip", "gone", "edge_exit", "esc", "drag_max"])
def test_a_middle_drag_follows_the_drag_grace_rules(rig, case):
    """中鍵拖＝自動捲動、平移畫布：手不見的規則跟左鍵拖一樣（P1 的拖曳寬限，4.3）——追蹤閃一下照樣按著、回來接著拖；
    不見超過 1 秒、從邊緣出去、Esc、按太久都放開；而且放開的是中鍵。"""
    rt, got = rig()
    t = middle_dragging(rt, *(((0.5, 0.5), (0.9, 0.5)) if case == "edge_exit" else ()))
    if case == "blip":
        feed(rt, frames2([(0.5, {})], t0=t + 1 / FPS))
        assert rt.air.mouse.down == {"middle"}  # 寬限內：照樣按著
        feed(rt, frames2([(0.3, {R: ((0.56, 0.5), (0.6, 0.5), "pinch")})], t0=t + 0.55))
        assert rt.air.mouse.down == {"middle"} and rt.air.dragging
        feed(rt, frames2([(0.3, {R: ((0.6, 0.5), None, "open")})], t0=t + 0.9))
        assert rt.air.mouse.down == set() and ("up", "middle") in rt.air.mouse.calls
    elif case in ("gone", "edge_exit"):
        feed(rt, frames2([(1.3, {})], t0=t + 1 / FPS))
        assert rt.air.mouse.down == set() and ("up", "middle") in rt.air.mouse.calls
    elif case == "esc":
        feed(rt, frames2([(0.2, {})], t0=t + 1 / FPS))
        rt.air_mouse_stop("esc")
        assert rt.air.mouse.down == set() and rt.air.status == "off"
    else:
        feed(rt, frames2([(am.DRAG_MAX + 1.0, {R: ((0.56, 0.5), None, "pinch")})], t0=t + 1 / FPS))
        assert rt.air.mouse.down == set()
    assert ("down", "left") not in rt.air.mouse.calls


def two_hands(*segments, t0=0.0):
    return frames2(list(segments), t0=t0)


def zoom_seq(t0=0.0, pull=(0.3, 0.7), start=(0.4, 0.6)):
    """兩隻手：張開對位 → 都捏住停一下 → 拉開（或靠近）→ 放開。"""
    a, b = start
    return two_hands((0.8, {L: ((a, 0.5), None, "open"), R: ((b, 0.5), None, "open")}),
                     (0.45, {L: ((a, 0.5), None, "pinch"), R: ((b, 0.5), None, "pinch")}),
                     (0.6, {L: ((a, 0.5), (pull[0], 0.5), "pinch"), R: ((b, 0.5), (pull[1], 0.5), "pinch")}),
                     (0.3, {L: ((pull[0], 0.5), None, "pinch"), R: ((pull[1], 0.5), None, "pinch")}),
                     (0.4, {L: ((pull[0], 0.5), None, "open"), R: ((pull[1], 0.5), None, "open")}), t0=t0)


def test_two_hand_zoom_through_presence_sends_ctrl_wheel_and_nothing_else(rig):
    rt, got = rig('\n[gestures.bindings]\n"pose.pinch" = "play"\n"two.spread" = "play"\n')
    fired = []
    rt.handle_gesture = lambda name, *a, **k: fired.append(name)
    feed(rt, zoom_seq())
    z = zooms(rt.air.mouse)
    assert z and z == [1] * len(z) and 5 <= len(z) <= 9
    assert not [c for c in rt.air.mouse.calls if c[0] in ("down", "up")]  # 不是點、不是拖
    assert {"start", "end"} <= {e.get("phase") for e in air_ops(got, "zoom")}
    assert all(e["zoom"] in ("idle", "pending", "active") for e in air_ops(got, "zoom"))
    assert "two.spread" not in fired  # 縮放中，兩隻手的手勢都不是手勢
    feed(rt, frames2([(0.8, {})], t0=3.0))  # 手放下（不然兩手張開停住加起來＝「停」）
    feed(rt, zoom_seq(t0=4.0, start=(0.3, 0.7), pull=(0.38, 0.62)))  # 靠近＝縮小
    assert rt.air.active
    assert zooms(rt.air.mouse)[len(z):] and set(zooms(rt.air.mouse)[len(z):]) == {-1}


def test_two_hand_zoom_can_be_turned_off(rig):
    rt, got = rig("zoom = \"off\"\n")
    feed(rt, zoom_seq())
    assert zooms(rt.air.mouse) == [] and not air_ops(got, "zoom")


def test_the_zoom_partner_has_to_pass_presence(rig, monkeypatch):
    """另一隻手要過 presence 的規則：在講話、在忙、遠的手、還沒對好位＝不給（P1 的 busy／talk）。"""
    rt, _got = rig()
    feed(rt, zoom_seq()[:30])
    raw = {h: s(0.4 if h == L else 0.6) for h in (L, R)}
    assert rt.air.owner == R and more.zoom_partner(rt, raw) is raw[L]
    core = rt.ext["presence"].core
    for what, fake in (("talking", lambda hand: True), ("skip", lambda hand: "talk" if hand == L else None),
                       ("skip", lambda hand: "far_hand"), ("not_ready", lambda hand: "settling" if hand == L else "")):
        with monkeypatch.context() as mp:
            mp.setattr(core, what, fake)
            assert more.zoom_partner(rt, raw) is None, what
    assert more.zoom_partner(rt, {R: raw[R]}) is None
    assert more.zoom_partner(rt, {**raw, L: replace(raw[L], paused="fist")}) is None


def talk_frames(seconds: float = 90.0, seed: int = 3):
    """講話比手畫腳（P14 的 realistic：三成是兩隻手一起比，捏著強調的那一拍兩隻手一起捏、一起移）。只留兩隻手的那幾段。"""
    frames = realistic.everyday_stream("talk", seconds, seed)
    return library_frames(frames)


def test_talking_hands_never_zoom(rig, record_property):
    """講話時兩隻手一起捏著強調、拉開又靠近（4.5）：0 格縮放、0 個修飾鍵、0 次從環上選、0 個中鍵。
    （講話的捏變成左鍵是 P1／P2 還開著的 A4「talk」：這裡只記數字。）"""
    rt, got = rig()
    seq = talk_frames()
    assert sum(1 for _t, hs in seq if len(hs) == 2) > 300  # 真的有兩隻手一起比
    feed(rt, seq)
    calls = rt.air.mouse.calls
    record_property("talk", {"left": calls.count(("down", "left")), "right": calls.count(("down", "right")),
                             "zoom_pending": len([e for e in air_ops(got, "zoom") if e.get("phase") == "pending"])})
    assert zooms(rt.air.mouse) == [] and not [c for c in calls if c[0] == "keydown" or c == ("down", "middle")]
    assert not air_ops(got, "ring_choose") and not [e for e in air_ops(got, "zoom") if e.get("phase") == "start"]


def test_the_halo_draws_the_ring_with_p3s_overlay(rig, platform):
    """「更多」環畫在 P3 的光圈上（只有一個：``rt.ext["system"].overlay``）：開、選格、收起都只畫一次。"""
    rt, _got = rig()
    platform.cursor = (400, 300)
    ov = rt.ext["system"].overlay
    seq = frames2([(0.7, {R: ((0.5, 0.5), None, "open")}), (0.9, {R: ((0.5, 0.5), None, "pinch")}),
                   (0.3, {R: ((0.5, 0.5), (0.5, 0.4), "pinch")}), (0.2, {R: ((0.5, 0.4), None, "pinch")}),
                   (0.4, {R: ((0.5, 0.4), None, "open")})])
    feed(rt, seq)
    rings = [c for c in ov.calls if c[0] == "ring"]
    assert rings[0][1] == {"up": "中鍵", "right": "右鍵", "down": "取消", "left": "+Ctrl", "up_left": "+Shift",
                           "up_right": "中鍵拖"} and rings[0][2] is None
    assert [r[2] for r in rings[1:-1]] == ["up"] and rings[-1] == ("ring", None, None)
    assert any(c[0] == "show" and c[3] == "ring" for c in ov.calls)
    assert [c for c in rt.air.mouse.calls if c[0] in ("down", "up")] == [("down", "middle"), ("up", "middle")]


def test_air_mouse_events_carry_the_ring_and_the_sticky_keys_for_the_banner(rig):
    rt, got = rig()
    feed(rt, frames2([(0.7, {R: ((0.5, 0.5), None, "open")}), (0.9, {R: ((0.5, 0.5), None, "pinch")})]))
    ring = air_ops(got, "ring")[-1]
    assert ring["ring"]["selected"] is None and ring["ring"]["slots"]["up"] == {"do": "middle", "word": "中鍵", "name": "中鍵"}
    assert ring["sticky"] == {"ctrl": "", "shift": "", "middle_drag": False, "label": ""}
    assert rt.air_public()["ring"] is not None
    feed(rt, frames2([(0.3, {R: ((0.5, 0.5), (0.42, 0.5), "pinch")}), (0.4, {R: ((0.42, 0.5), None, "open")})], t0=1.6))
    last = air_ops(got, "sticky")[-1]
    assert last["sticky"]["ctrl"] == "once" and last["ring"] is None and rt.air_public()["sticky"]["label"] == "Ctrl"


# ================================================================ 3D 手（cursorlab 的人、MediaPipe 那樣的雜訊）

@pytest.fixture
def lab():
    made = []

    def make(extra: str = "") -> cl.Rig:
        r = cl.Rig(extra)
        made.append(r)
        return r
    yield make
    for r in made:
        r.close()
        assert r.mouse.down == set()


WHO = cl.Person(size=0.16, hand="Right", seed=11)


def test_the_ring_with_a_3d_hand_and_noise(lab):
    """9.10 第 1 條（S-B）：環 → 中鍵、環 → 右鍵、環 → 原地放開（0 個事件）——3D 的合成手走真的管線。"""
    at = (0.5, 0.55)
    take = cl.Take(WHO)
    take.enter(at)
    take.pinch(at, held=1.25, hold_before=0.85, to=(0.5, 0.45), move=0.3, kind="ring_up")      # 往上＝中鍵
    take.still(0.8, (0.5, 0.45))
    take.reach((0.5, 0.45), at, 0.4)
    take.still(0.5, at)
    take.pinch(at, held=1.25, hold_before=0.85, to=(0.575, 0.55), move=0.3, kind="ring_right")  # 往右＝右鍵
    take.still(0.8, (0.575, 0.55))
    take.reach((0.575, 0.55), at, 0.4)
    take.still(0.5, at)
    take.pinch(at, held=1.2, kind="ring_cancel")                                                 # 原地放開
    take.still(0.8, at)
    take.leave()
    r = lab()
    r.feed(take.frames)
    assert [e[1:3] for e in r.log if e[1] in ("down", "up")] == [("down", "middle"), ("up", "middle"),
                                                                ("down", "right"), ("up", "right")]
    assert len([e for e in r.ops("ring") if e["phase"] == "open"]) == 3


def test_a_thousand_index_pinches_never_send_middle_even_with_the_ring_finger_on(lab, record_property):
    """A17 照樣成立：S-B 全開（環、縮放、量過的無名指＝中鍵）時 1000 次食指捏 → 中鍵、右鍵 0 次，左鍵漏掉的 ≤ 5%。"""
    from test_mouse_buttons import pinch_people

    r = lab('middle_click = "ring_pinch"\nring_pinch_ok = true\n')
    r.feed(pinch_people("index", 1000))
    left, right, middle = len(r.downs("left")), len(r.downs("right")), len(r.downs("middle"))
    record_property("buttons", {"index_pinches": 1000, "left": left, "right": right, "middle": middle})
    assert right == 0 and middle == 0 and left >= 950
    assert not [e for e in r.ops("ring") if e["phase"] == "open"]


def test_everyday_motion_never_opens_a_choice_a_modifier_or_a_zoom(tmp_path, platform, record_property):
    """9.10 第 10 條：日常動作（P14 的 13 種，空中滑鼠開著、S-B 全開）：0 個按下、0 個修飾鍵、0 格縮放、0 次從環上選。"""
    rt = Runtime(configmod.parse(AIR), platform, token=TOKEN, port=PORT, home=tmp_path)
    rt.camera_state = {"state": "watching", "message": ""}
    rt.executor.submit = lambda fn, *a, **k: fn(*a, **k)
    rt.run_action = lambda *a, **k: None
    got: list[dict] = []
    real = rt.hub.publish
    rt.hub.publish = lambda ev: (got.append(ev), real(ev))[1]
    rt.air_mouse_set(True)
    t, minutes = 0.0, 0.0
    try:
        for kind, frames in realistic.everyday_session(seconds_each=40.0, seed=5):
            seq = library_frames(frames)
            base = seq[0][0]
            for ft, hands in seq:
                rt._on_frame(t + ft - base, hands)
            t += seq[-1][0] - base + 2.0
            for i in range(30):
                rt._on_frame(t - 2.0 + i / 30, [])
            minutes += realistic.minutes(frames)
        calls = rt.air.mouse.calls
        chosen = air_ops(got, "ring_choose")
        record_property("everyday", {"minutes": round(minutes, 1), "rings": len(air_ops(got, "ring")), "chosen": len(chosen),
                                     "zoom": len(zooms(rt.air.mouse))})
        assert minutes >= 8.0
        # 左鍵、右鍵是 P2／P1 的 A4（test_everyday.py）；S-B 加的鍵一個都不能有
        assert not [c for c in calls if c[0] == "keydown" or c == ("down", "middle")]
        assert zooms(rt.air.mouse) == [] and not chosen
    finally:
        rt.shutdown()
    assert rt.air.mouse.down == set()


# ================================================================ 校正的捏（[gestures] pinch_on／pinch_off）也管空中滑鼠

@pytest.mark.parametrize("on,off,contact,clicks", [(0.35, 0.55, 0.2, True), (0.25, 0.4, 0.2, False), (0.5, 0.75, 0.3, True),
                                                   (0.35, 0.55, 0.3, False)])
def test_the_air_mouse_follows_the_calibrated_pinch(released, on, off, contact, clicks):
    """P12 校正寫自己的 pinch_on／pinch_off：碰到、分開照它，「要碰實」照 pinch_on 的比例（捏得鬆的人碰 0.3 也算、捏得緊的人 0.2 只是靠著）。"""
    air, m, c = released()
    air.set_pinch(on, off)
    assert (air.pinch_on, air.pinch_off) == (on, off) and air.firm == pytest.approx(am.FIRM * on / am.PINCH_ON)
    c.run(0.6, x=0.5)
    c.run(0.12, x=0.5, pinch=True, r=(contact, 1.0, 1.1))
    c.run(0.4, x=0.5)
    assert (buttons(m) == [("down", "left"), ("up", "left")]) == clicks


def test_the_runtime_gives_the_air_mouse_the_configured_pinch(tmp_path, platform):
    rt = Runtime(configmod.parse(AIR + "\n[gestures]\npinch_on = 0.45\npinch_off = 0.7\n"), platform, token=TOKEN, port=PORT,
                 home=tmp_path)
    try:
        assert (rt.air.pinch_on, rt.air.pinch_off) == (0.45, 0.7)
        rt.apply_config(configmod.parse(AIR))
        assert (rt.air.pinch_on, rt.air.pinch_off, rt.air.firm) == (am.PINCH_ON, am.PINCH_OFF, am.FIRM)
    finally:
        rt.shutdown()
