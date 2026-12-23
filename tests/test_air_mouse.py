"""實驗室：空中滑鼠（lab/air_mouse.py）與滑鼠的平台層（platform/mouse.py）。

游標一律是 DryRunMouse（只記錄；``pos`` 當成「真的游標現在在哪」）；Windows 的 SendInput 只驗結構、旗標、座標換算與
呼叫順序（假的 user32）。真的游標、真的點擊只能在 Windows 上試。

三個狀態：off／active／paused。手不見＝paused（不是關掉）；手回來先等 SETTLE 秒，再從游標現在的位置接著移。
"""

from __future__ import annotations

import contextlib
import ctypes
import random
from types import SimpleNamespace

import pytest

from gesture_toy.gestures.navigator import HandSample
from gesture_toy.lab.air_mouse import (
    BLIP, BURST_DOWNS, BURST_PAUSE, CLICK_GAP, COMMIT, HINT_HOLD, SETTLE, AirMouse, AirMouseConfig, air_gain,
    region_map,
)
from gesture_toy.platform import mouse as mousemod
from gesture_toy.platform import win32
from gesture_toy.platform.dryrun import DryRunPlatform
from gesture_toy.platform.mouse import DryRunMouse

FPS = 30.0
PALM = 0.15


def s(x=0.5, y=0.5, *, pinch=False, closing=None, middle=False, two=False, cx=None, cy=None) -> HandSample:
    return HandSample(pinching=pinch, closing=pinch if closing is None else closing, point=(x * 4 / 3, y), palm=PALM,
                      tip=(x, y), middle_pinch=middle, two_up=two, tips2=(x, y),
                      center=(x if cx is None else cx, (y + 0.1) if cy is None else cy))


class Clock:
    def __init__(self, am: AirMouse, hand: str = "right") -> None:
        self.am, self.hand, self.t, self.out = am, hand, 0.0, []

    def run(self, seconds: float, make=None, **kw) -> "Clock":
        n = max(1, round(seconds * FPS))
        for i in range(n):
            sample = make(i, n) if make else (s(**kw) if kw.get("present", True) else None)
            self.out += self.am.update(self.t, {} if sample is None else {self.hand: sample})
            self.t += 1 / FPS
        return self

    def gone(self, seconds: float) -> "Clock":
        return self.run(seconds, make=lambda i, n: None)


def started(cfg: AirMouseConfig | None = None, at=(0.5, 0.5)) -> tuple[AirMouse, DryRunMouse, Clock]:
    """開始；``at``＝真的游標一開始在哪（主螢幕 0～1）。"""
    m = DryRunMouse()
    m.pos = at
    am = AirMouse(cfg or AirMouseConfig(enabled=True), m)
    am.start(0.0)
    return am, m, Clock(am)


def clicks(m: DryRunMouse) -> list[tuple]:
    return [c for c in m.calls if c[0] in ("down", "up")]


def moves(m: DryRunMouse) -> list[tuple]:
    return [c for c in m.calls if c[0] == "move"]


def slide(x0: float, x1: float, y: float = 0.5, **kw):
    """手從 x0 平平滑到 x1（Clock.run 的 make）。"""
    return lambda i, n: s(x0 + (x1 - x0) * i / max(1, n - 1), y, **kw)


def ops(c: Clock, *names: str) -> list[str]:
    return [e["op"] for e in c.out if e["op"] in names]


# ---------------------------------------------------------------- 對應與平滑

def test_inner_region_maps_to_the_whole_screen():
    assert region_map((0.15, 0.15), 0.15, 0.15) == (0.0, 0.0)
    assert region_map((0.85, 0.85), 0.15, 0.15) == pytest.approx((1.0, 1.0))
    assert region_map((0.5, 0.5), 0.15, 0.15) == pytest.approx((0.5, 0.5))
    assert region_map((0.02, 0.99), 0.15, 0.15) == (0.0, 1.0)  # 外面的夾在邊上
    assert region_map((0.3, 0.5), 0.25, 0.1) == pytest.approx((0.1, 0.5))


@pytest.mark.parametrize("mapping", ["relative", "absolute"])
def test_cursor_follows_the_fingertip_and_is_smoothed(mapping):
    # relative：游標從 0.5 開始、手也在 0.5，所以兩種對應走到同一個地方
    am, m, c = started(AirMouseConfig(enabled=True, mapping=mapping))
    rng = random.Random(5)
    c.run(1.5, make=lambda i, n: s(0.5 + rng.uniform(-0.01, 0.01), 0.5 + rng.uniform(-0.01, 0.01)))
    xs = [call[1] for call in m.calls if call[0] == "move"][-20:]
    raw_spread = 0.02 / 0.7  # 原始抖動（換成螢幕比例）
    assert max(xs) - min(xs) < raw_spread * 0.6  # 1€ 把停著的抖動壓下來
    assert abs(sum(xs) / len(xs) - 0.5) < 0.02
    c.run(0.6, make=lambda i, n: s(0.5 + 0.3 * i / (n - 1), 0.5))
    c.run(0.5, x=0.8, y=0.5)
    assert m.pos[0] == pytest.approx(region_map((0.8, 0.5), 0.15, 0.15)[0], abs=0.01)


def test_acceleration_moves_further_when_fast_and_less_when_slow():
    assert air_gain(0.01, "low") < 1.0 < air_gain(5, "low") < air_gain(5, "high")
    assert air_gain(5, "off") == 1.0

    def travel(mode, seconds):
        am, m, c = started(AirMouseConfig(enabled=True, acceleration=mode, min_cutoff=5.0, beta=0.0), at=(0.1, 0.5))
        c.run(SETTLE + 0.1, x=0.3, y=0.5)  # 先穩住
        start = m.pos[0]
        c.run(seconds, make=lambda i, n: s(0.3 + 0.2 * i / (n - 1), 0.5))
        c.run(0.3, x=0.5, y=0.5)
        return m.pos[0] - start

    absolute = travel("off", 0.2)
    assert travel("high", 0.15) > absolute * 1.3   # 快：走更遠
    assert travel("high", 3.0) < absolute          # 慢：更準（走得比較少）


# ---------------------------------------------------------------- 點擊、拖曳

def pinch_tap(c: Clock, x=0.5, y=0.5, hold=0.15) -> None:
    c.run(0.08, x=x, y=y, pinch=False, closing=True)  # 食指往大拇指靠
    c.run(hold, x=x, y=y + 0.02, pinch=True)          # 捏住（指尖被拖下來一點）
    c.run(0.3, x=x, y=y, pinch=False)


def test_quick_pinch_is_a_left_click_at_the_frozen_position():
    am, m, c = started()
    c.run(0.8, x=0.5, y=0.5)
    before = m.pos
    pinch_tap(c)
    assert clicks(m) == [("down", "left"), ("up", "left")]
    assert {"op": "click", "button": "left"} in c.out
    assert abs(m.pos[1] - before[1]) < 0.01  # 捏的時候游標定住了：點在原本的位置


def test_no_click_right_after_the_hand_enters_the_frame():
    am, m, c = started()
    c.run(0.1, x=0.5, y=0.5)
    assert c.t < SETTLE
    pinch_tap(c)
    assert not clicks(m)


def test_no_click_at_the_edge_of_the_frame_and_it_warns_first():
    am, m, c = started()
    c.run(0.8, x=0.5, y=0.5)
    assert am.hint == ""
    c.run(0.3, x=0.98, y=0.5)  # 手在畫面邊上：正在進來或離開
    assert am.hint == "frame" and am.public()["hint"] == "frame"  # 「快出畫面了」
    assert {"op": "hint", "hint": "frame"} in c.out
    pinch_tap(c, x=0.98)
    assert not clicks(m)  # 提醒的地方＝不點的地方
    assert am.active and am.status == "active"  # 還沒離開：只是提醒
    c.run(HINT_HOLD / 2, x=0.5, y=0.5)
    assert am.hint == "frame"  # 剛離開邊上：提醒留一下，不閃
    c.run(HINT_HOLD, x=0.5, y=0.5)
    assert am.hint == ""
    assert [e["hint"] for e in c.out if e["op"] == "hint"] == ["frame", ""]


def test_click_is_cancelled_when_the_hand_leaves_right_after():
    am, m, c = started()
    c.run(0.8, x=0.5, y=0.5)
    c.run(0.05, x=0.5, y=0.5, closing=True)
    c.run(0.15, x=0.5, y=0.5, pinch=True)
    c.run(1 / FPS, x=0.5, y=0.5)  # 放開的那一格
    c.gone(COMMIT + 0.1)
    assert not clicks(m)
    assert {"op": "click_cancelled", "reason": "lost"} in c.out


def test_clicks_are_rate_limited():
    am, m, c = started()
    c.run(0.8, x=0.5, y=0.5)
    for _ in range(3):  # 三次很快的捏（間隔比 CLICK_GAP 短）
        c.run(2 / FPS, x=0.5, y=0.5, pinch=True)
        c.run(2 / FPS, x=0.5, y=0.5)
    assert 1 <= len(clicks(m)) // 2 < 3
    t_clicks = [e for e in c.out if e["op"] == "click"]
    assert len(t_clicks) * CLICK_GAP <= c.t + CLICK_GAP


def tap(c: Clock, x=0.5, y=0.5, open_after=6) -> None:
    """很快的捏一下：靠近 2 格、捏 3 格、放開 ``open_after`` 格（30 fps）。"""
    c.run(2 / FPS, x=x, y=y, closing=True)
    c.run(3 / FPS, x=x, y=y + 0.01, pinch=True)
    c.run(open_after / FPS, x=x, y=y)


def click_points(m: DryRunMouse, start) -> list[tuple]:
    """每一次按下的時候游標在哪（照 m.calls 的順序重播）。"""
    pos, out = start, []
    for call in m.calls:
        if call[0] == "move":
            pos = (call[1], call[2])
        elif call[0] == "down":
            out.append(pos)
    return out


def test_a_quick_double_pinch_is_a_double_click_at_the_same_point():
    am, m, c = started()
    c.run(0.6, x=0.5, y=0.5)
    c.run(0.3, make=slide(0.5, 0.55))  # 先動一下：游標不在一開始的地方
    c.run(0.3, x=0.55, y=0.5)
    first_at = m.pos
    tap(c, x=0.55)
    c.run(2 / FPS, make=slide(0.56, 0.58))  # 兩下之間手飄了一點
    tap(c, x=0.58)
    assert clicks(m) == [("down", "left"), ("up", "left")] * 2  # 第二下沒有被頻率上限擋掉
    assert [e.get("double", False) for e in c.out if e["op"] == "click"] == [False, True]
    pts = click_points(m, first_at)
    assert pts[0] == pts[1] == pytest.approx(first_at, abs=1e-4)  # 同一個點：Windows 才認得是連按兩下


def test_a_third_rapid_pinch_starts_a_new_group_that_waits_for_the_gap():
    am, m, c = started()
    c.run(0.8, x=0.5, y=0.5)
    for _ in range(5):  # 一直很快地捏（每 0.33 秒一下）
        tap(c, open_after=5)
    kinds = [("double" if e.get("double") else "click") if e["op"] == "click" else e["reason"]
             for e in c.out if e["op"] in ("click", "click_cancelled")]
    assert kinds == ["click", "double", "rate", "click", "double"]  # 第三下是新的一組：離上一下不到 CLICK_GAP，不送
    t_clicks = [e for e in c.out if e["op"] == "click"]
    assert len(t_clicks) == 4


def test_the_double_click_time_comes_from_the_system():
    class Quick(DryRunMouse):
        def double_click_time(self):
            return 0.2  # 控制台把「連按兩下」調得很快

    m = Quick()
    am = AirMouse(AirMouseConfig(enabled=True), m)
    am.start(0.0)
    c = Clock(am)
    c.run(0.8, x=0.5, y=0.5)
    tap(c, open_after=5)
    tap(c, open_after=5)  # 0.33 秒後：不算連點兩下，而且還沒到 CLICK_GAP
    assert len(clicks(m)) == 2 and {"op": "click_cancelled", "reason": "rate"} in c.out
    assert not [e for e in c.out if e.get("double")]


def test_clicking_too_fast_pauses_for_a_moment():
    am, m, c = started()
    c.run(0.8, x=0.5, y=0.5)
    for _ in range(BURST_DOWNS + 2):  # 每 0.37 秒捏一下（每一下都過得了頻率上限）
        tap(c)
    assert len(clicks(m)) == 2 * BURST_DOWNS  # 3 秒內最多按下 6 次：第 7 次不送
    assert {"op": "click_cancelled", "reason": "burst"} in c.out and {"op": "pause", "reason": "burst"} in c.out
    assert am.active and am.status == "paused" and am.hint == "burst"  # 「點太快了，先暫停一下」
    tap(c)
    assert len(clicks(m)) == 2 * BURST_DOWNS and am.status == "paused"  # 暫停中：不點
    c.run(BURST_PAUSE + SETTLE, x=0.5, y=0.5)
    assert am.status == "active" and am.hint == "" and ops(c, "resume")[-1:] == ["resume"]
    tap(c)
    assert len(clicks(m)) == 2 * BURST_DOWNS + 2  # 之後照常


def test_pinch_and_hold_drags_and_release_lets_go():
    am, m, c = started()
    c.run(0.8, x=0.4, y=0.5)
    c.run(0.08, x=0.4, y=0.5, closing=True)
    c.run(0.5, x=0.4, y=0.52, pinch=True)  # 捏住超過 CLICK_MAX：按下
    assert clicks(m) == [("down", "left")]
    start = m.pos
    c.run(0.5, make=lambda i, n: s(0.4 + 0.2 * i / (n - 1), 0.52, pinch=True))  # 拖
    assert m.pos[0] > start[0] + 0.2
    c.run(0.2, x=0.6, y=0.5)
    assert clicks(m) == [("down", "left"), ("up", "left")]
    assert [e["op"] for e in c.out if e["op"] in ("down", "up")] == ["down", "up"]


def test_losing_the_hand_mid_drag_releases_the_button_immediately():
    am, m, c = started()
    c.run(0.8, x=0.4, y=0.5)
    c.run(0.6, x=0.4, y=0.5, pinch=True)
    assert m.down == {"left"}
    c.gone(2 / FPS)
    assert m.down == set() and clicks(m)[-1] == ("up", "left")


def test_right_click_with_thumb_and_middle_finger_and_it_can_be_turned_off():
    am, m, c = started()
    c.run(0.8, x=0.5, y=0.5)
    c.run(0.15, x=0.5, y=0.5, middle=True)
    c.run(0.3, x=0.5, y=0.5)
    assert clicks(m) == [("down", "right"), ("up", "right")]
    am, m, c = started(AirMouseConfig(enabled=True, right_click=False))
    c.run(0.8, x=0.5, y=0.5)
    c.run(0.15, x=0.5, y=0.5, middle=True)
    c.run(0.3, x=0.5, y=0.5)
    assert not clicks(m)


def test_two_finger_scroll_only_when_turned_on():
    am, m, c = started(AirMouseConfig(enabled=True, scroll=True))
    c.run(0.8, x=0.5, y=0.6)
    c.run(0.5, make=lambda i, n: s(0.5, 0.6 - 0.15 * i / (n - 1), two=True))  # 手往上一個手掌
    up = sum(call[1] for call in m.calls if call[0] == "scroll")
    assert up == 4  # 1 個手掌 ÷ 0.25
    c.run(0.5, make=lambda i, n: s(0.5, 0.45 + 0.075 * i / (n - 1), two=True))
    assert sum(call[1] for call in m.calls if call[0] == "scroll") == 2  # 往下半個手掌：滾回兩格
    am, m, c = started()
    c.run(0.8, x=0.5, y=0.6)
    c.run(0.5, make=lambda i, n: s(0.5, 0.6 - 0.15 * i / (n - 1), two=True))
    assert not [call for call in m.calls if call[0] == "scroll"]  # 預設關


# ---------------------------------------------------------------- 暫停（手不見）與接著移

def test_it_starts_paused_until_a_hand_settles():
    am, m, c = started()
    assert am.public()["status"] == "paused" and am.public()["paused"] and am.public()["active"]
    c.run(SETTLE - 0.05, make=slide(0.3, 0.6))  # 手剛進來：還在等它穩住
    assert am.status == "paused" and not moves(m)  # 不動
    c.run(0.2, make=slide(0.6, 0.7))
    assert am.status == "active" and moves(m) and ops(c, "pause", "resume") == ["resume"]
    am.stop(c.t, "ui")
    assert am.public()["status"] == "off" and not am.public()["paused"] and not am.public()["active"]


def test_losing_the_hand_pauses_instead_of_turning_it_off():
    am, m, c = started()
    c.run(0.8, x=0.4, y=0.5)
    c.run(0.6, x=0.4, y=0.5, pinch=True)  # 拖曳中
    assert m.down == {"left"} and am.status == "active"
    where = m.pos
    c.gone(2 / FPS)
    assert m.down == set() and clicks(m) == [("down", "left"), ("up", "left")]  # 鍵馬上放開：拖曳結束
    c.gone(30.0)  # 以前 3 秒就自己關掉
    assert am.active and am.status == "paused" and am.public()["paused"]
    assert {"op": "up", "reason": "lost"} in c.out and {"op": "pause", "reason": "lost"} in c.out
    assert not ops(c, "stop") and m.pos == where  # 游標留在原地
    assert clicks(m) == [("down", "left"), ("up", "left")]


def test_reentry_waits_then_continues_from_the_cursor_without_jumping():
    am, m, c = started()
    c.run(0.6, x=0.5, y=0.5)
    c.run(0.5, make=slide(0.5, 0.64))  # 往右 0.14＝螢幕的 0.2
    c.run(0.4, x=0.64, y=0.5)
    here = m.pos
    assert here[0] == pytest.approx(0.7, abs=0.01)
    c.gone(1.0)
    n = len(m.calls)
    c.run(SETTLE - 0.05, x=0.3, y=0.7, pinch=False)  # 手回來在別的地方：先等它穩住
    assert len(m.calls) == n and am.status == "paused"  # 不動、不點
    c.run(0.3, x=0.3, y=0.7)
    assert am.status == "active"
    assert m.pos == pytest.approx(here, abs=1e-3)  # 沒有跳到「指的地方」（absolute 會是 0.21, 0.79）
    c.run(0.5, make=slide(0.3, 0.37, 0.7))  # 再往右 0.07＝螢幕的 0.1
    c.run(0.4, x=0.37, y=0.7)
    assert m.pos[0] - here[0] == pytest.approx(0.1, abs=0.01)  # 從游標原本的位置接著走
    assert m.pos[1] == pytest.approx(here[1], abs=0.01)
    assert max(abs(mv[1] - here[0]) for mv in moves(m)[-40:]) < 0.12  # 一路上都沒有跳


def test_every_pause_re_anchors_like_lifting_a_mouse():
    am, m, c = started(at=(0.1, 0.5))
    for k in range(3):
        c.run(0.6, x=0.4, y=0.5)  # 手回到中間偏左：穩住（不動游標）
        c.run(0.4, make=slide(0.4, 0.54))  # 往右 0.14＝螢幕的 0.2
        c.run(0.3, x=0.54, y=0.5)
        assert m.pos[0] == pytest.approx(0.1 + 0.2 * (k + 1), abs=0.015)
        c.gone(0.5)  # 放下手、回到左邊再來（像滑鼠拿起來放回滑鼠墊中間）
    assert am.active and am.status == "paused"
    assert ops(c, "pause", "resume") == ["resume", "pause"] * 3
    assert not clicks(m)


def test_reentry_continues_from_where_the_real_cursor_is_now():
    am, m, c = started()
    c.run(0.8, x=0.5, y=0.5)
    c.gone(1.0)
    m.pos = (0.2, 0.3)  # 暫停的時候用真的滑鼠移走了
    c.run(0.6, x=0.5, y=0.5)
    c.run(0.4, make=slide(0.5, 0.57))
    c.run(0.3, x=0.57, y=0.5)
    assert m.pos == pytest.approx((0.3, 0.3), abs=0.01)


def test_absolute_mapping_goes_where_you_point_after_the_settle():
    am, m, c = started(AirMouseConfig(enabled=True, mapping="absolute"), at=(0.9, 0.9))
    c.run(SETTLE - 0.05, x=0.5, y=0.5)
    assert not moves(m)  # 穩住之前不動
    c.run(0.6, x=0.5, y=0.5)
    assert m.pos == pytest.approx((0.5, 0.5), abs=0.01)  # 指哪到哪（不管游標原本在哪）
    c.gone(1.0)
    assert am.status == "paused" and m.pos == pytest.approx((0.5, 0.5), abs=0.01)
    c.run(0.8, x=0.32, y=0.5)
    assert m.pos[0] == pytest.approx(region_map((0.32, 0.5), 0.15, 0.15)[0], abs=0.01)
    c.run(0.4, x=0.06, y=0.5)  # absolute：範圍的邊＝螢幕的邊，不用提醒「到邊了」
    assert m.pos[0] == pytest.approx(0.0, abs=0.005) and am.hint == ""


def test_region_edge_hint_when_the_finger_runs_out_of_room_before_the_cursor():
    am, m, c = started(at=(0.8, 0.5))
    c.run(0.6, x=0.5, y=0.5)  # 游標在 0.8、手在中間
    c.run(0.5, make=slide(0.5, 0.12))  # 手往左走出範圍（範圍左邊是 0.15）
    c.run(0.3, x=0.12, y=0.5)
    assert m.pos[0] == pytest.approx(0.3, abs=0.01)  # 游標只走到 0.3：手先到邊了
    assert am.hint == "region" and {"op": "hint", "hint": "region"} in c.out  # 「到邊了：放下手再回來可以接著移」
    c.gone(0.5)  # 放下手
    assert am.hint == "" and am.status == "paused"
    c.run(0.6, x=0.5, y=0.5)  # 回到中間
    c.run(0.5, make=slide(0.5, 0.2))
    c.run(0.3, x=0.2, y=0.5)
    assert m.pos[0] == 0.0  # 接著往左，走到螢幕的邊
    assert am.hint == ""  # 游標也到邊了：不用提醒


def test_a_pinch_held_when_the_hand_comes_back_does_not_count_until_pinched_again():
    am, m, c = started()
    c.run(0.8, x=0.5, y=0.5)
    c.gone(1.0)
    c.run(1.2, x=0.5, y=0.5, pinch=True)  # 帶著捏回來、一直捏著（等完穩住也一樣）
    c.run(0.5, make=slide(0.5, 0.6, pinch=True))  # 捏著移動也不是拖曳
    c.run(0.3, x=0.6, y=0.5)  # 放開
    c.run(COMMIT + 0.2, x=0.6, y=0.5)
    assert not clicks(m) and not ops(c, "click", "down")
    pinch_tap(c, x=0.6)  # 放開再捏：才算
    assert clicks(m) == [("down", "left"), ("up", "left")]


def test_a_tracking_blip_ends_the_drag_and_the_held_pinch_does_not_resume_it():
    am, m, c = started()
    c.run(0.8, x=0.4, y=0.5)
    c.run(0.6, x=0.4, y=0.5, pinch=True)  # 拖曳中
    c.gone(2 / FPS)  # 追蹤閃一下
    assert 2 / FPS < BLIP
    c.run(0.8, x=0.4, y=0.5, pinch=True)  # 回來還捏著：不再按下去
    assert clicks(m) == [("down", "left"), ("up", "left")]
    assert am.status == "active" and not ops(c, "pause")  # 閃一下不算暫停
    c.run(0.4, x=0.4, y=0.5)
    pinch_tap(c, x=0.4)
    assert clicks(m)[2:] == [("down", "left"), ("up", "left")]


def test_a_fingertip_outside_the_frame_counts_as_gone():
    am, m, c = started()
    c.run(0.8, x=0.5, y=0.5)
    c.run(0.5, x=1.05, y=0.5)  # MediaPipe 猜到畫面外面
    assert am.status == "paused" and {"op": "pause", "reason": "lost"} in c.out


def test_idle_off_turns_it_off_after_a_long_absence_and_is_off_by_default():
    am, m, c = started(AirMouseConfig(enabled=True, idle_off=0.05))  # 3 秒
    c.run(0.8, x=0.5, y=0.5)
    c.run(0.6, x=0.5, y=0.5, pinch=True)  # 拖曳中
    c.gone(2.5)
    assert am.active and am.status == "paused" and m.down == set()
    c.gone(0.7)
    assert not am.active and am.reason == "idle" and am.status == "off"
    assert {"op": "stop", "reason": "idle"} in c.out
    before = len(m.calls)
    c.run(0.8, x=0.6, y=0.5)  # 停了之後：手回來也不動游標
    assert len(m.calls) == before

    am, m, c = started(AirMouseConfig(enabled=True, idle_off=0.05))
    c.gone(3.1)  # 從來沒看到手也算
    assert not am.active and am.reason == "idle"

    am, m, c = started()
    c.gone(120.0)  # 預設 0＝不關
    assert am.active and am.status == "paused"


# ---------------------------------------------------------------- 停下來（明確的）

def test_stop_releases_a_held_button_and_start_resets():
    am, m, c = started()
    c.run(0.8, x=0.5, y=0.5)
    c.run(0.6, x=0.5, y=0.5, pinch=True)
    assert am.dragging
    assert am.stop(c.t, "esc") == {"op": "stop", "reason": "esc"}
    assert m.down == set() and not am.dragging and am.status == "off"
    assert am.stop(c.t, "esc") is None  # 已經停了
    assert am.start(c.t) and not am.start(c.t)
    assert am.status == "paused"  # 重新開始：等手


def test_stop_while_paused_turns_it_off():
    am, m, c = started()
    c.run(0.8, x=0.5, y=0.5)
    c.gone(1.0)
    assert am.stop(c.t, "hotkey") == {"op": "stop", "reason": "hotkey"}
    assert am.status == "off" and am.update(c.t, {"right": s()}) == []


def test_hand_setting_picks_which_hand_drives():
    am, m, c = started(AirMouseConfig(enabled=True, hand="left"))
    c.run(1.0, make=slide(0.3, 0.6))  # 右手：不理它
    assert not m.calls and am.status == "paused"
    c.hand = "left"
    c.run(1.0, make=slide(0.3, 0.6))
    assert m.calls and am.status == "active"


def test_a_mouse_error_stops_the_air_mouse():
    class Broken(DryRunMouse):
        def move(self, u, v):
            raise NotImplementedError("macOS 還沒做")

    am = AirMouse(AirMouseConfig(enabled=True), Broken())
    am.start(0.0)
    out = []
    for i in range(30):
        out += am.update(i / FPS, {"right": s(0.3 + 0.01 * i)})
    assert not am.active and out and out[-1]["op"] == "stop" and "macOS" in out[-1]["reason"]


# ---------------------------------------------------------------- 平台層：滑鼠

def test_dry_run_mouse_records_and_rejects_unknown_buttons():
    m = DryRunMouse(keep=3)
    m.move(2.0, -1.0)
    assert m.pos == (1.0, 0.0)
    m.click("right")
    m.scroll(-2)
    assert m.calls == [("down", "right"), ("up", "right"), ("scroll", -2)]  # 只留最近 3 筆
    with pytest.raises(mousemod.PlatformError):
        m.button("wheel", True)
    m.click("x1")
    m.hscroll(3)
    assert m.calls == [("down", "x1"), ("up", "x1"), ("hscroll", 3)]  # v0.4.0：側鍵、水平捲動
    assert not m.down


def test_mouse_for_each_platform(monkeypatch):
    assert isinstance(mousemod.for_platform(DryRunPlatform()), DryRunMouse)
    fake_win = SimpleNamespace(name="windows", dry_run=False)
    assert isinstance(mousemod.for_platform(fake_win), mousemod.WindowsMouse)
    monkeypatch.setattr(mousemod.sys, "platform", "darwin")
    mac = mousemod.for_platform(SimpleNamespace(name="macos", dry_run=False))
    assert isinstance(mac, mousemod.MacMouse)
    with pytest.raises(NotImplementedError):
        mac.move(0.5, 0.5)


def test_mouse_input_struct_and_flags():
    expected = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
    assert ctypes.sizeof(win32.INPUT) == expected
    assert ctypes.sizeof(win32.MOUSEINPUT) == (32 if expected == 40 else 24)
    arr = mousemod.mouse_inputs([mousemod.button_event("left", True), mousemod.wheel_event(-1)])
    assert [i.type for i in arr] == [mousemod.INPUT_MOUSE] * 2
    assert arr[0].mi.dwFlags == mousemod.MOUSEEVENTF_LEFTDOWN
    assert arr[1].mi.dwFlags == mousemod.MOUSEEVENTF_WHEEL and arr[1].mi.mouseData == (-120) & 0xFFFFFFFF
    # v0.4.0：中鍵、側鍵（哪一顆寫在 mouseData）、水平滾輪
    side = mousemod.mouse_inputs([mousemod.button_event("x1", True), mousemod.button_event("x2", False),
                                  mousemod.button_event("middle", True), mousemod.hwheel_event(2)])
    assert (side[0].mi.dwFlags, side[0].mi.mouseData) == (mousemod.MOUSEEVENTF_XDOWN, mousemod.XBUTTON1)
    assert (side[1].mi.dwFlags, side[1].mi.mouseData) == (mousemod.MOUSEEVENTF_XUP, mousemod.XBUTTON2)
    assert (side[2].mi.dwFlags, side[2].mi.mouseData) == (mousemod.MOUSEEVENTF_MIDDLEDOWN, 0)
    assert side[3].mi.dwFlags == mousemod.MOUSEEVENTF_HWHEEL and side[3].mi.mouseData == 240
    dx, dy, data, flags = mousemod.move_event(1.0, 1.0, (1920, 1080), (0, 0, 1920, 1080))
    assert (dx, dy) == (65535, 65535)
    assert flags == mousemod.MOUSEEVENTF_MOVE | mousemod.MOUSEEVENTF_ABSOLUTE | mousemod.MOUSEEVENTF_VIRTUALDESK


def test_absolute_coordinates_cover_the_virtual_desktop():
    # 主螢幕 2560×1440（150% 縮放下的實體像素），左邊還有一台 1920 寬的螢幕
    virtual = (-1920, 0, 4480, 1440)
    x0, _ = mousemod.absolute(0, 0, virtual)  # 主螢幕的左上角在虛擬桌面的中間偏右
    assert x0 == round(1920 * 65535 / 4479)
    assert mousemod.absolute(-1920, 0, virtual) == (0, 0)
    assert mousemod.absolute(2559, 1439, virtual) == (65535, 65535)
    assert mousemod.primary_pixel(0.5, 0.5, (2560, 1440)) == (1280, 720)
    assert mousemod.primary_pixel(-1, 9, (2560, 1440)) == (0, 1439)


def test_windows_mouse_reads_metrics_per_monitor_and_sends_inputs():
    calls = []
    metrics = {0: 2560, 1: 1440, 76: -1920, 77: 0, 78: 4480, 79: 1440}

    def send(n, arr, size):
        calls.append([(arr[i].mi.dx, arr[i].mi.dy, arr[i].mi.dwFlags) for i in range(n)])
        assert size == ctypes.sizeof(win32.INPUT)
        return n

    plat = object.__new__(win32.WindowsPlatform)
    ctx = []
    plat.api = SimpleNamespace(user32=SimpleNamespace(GetSystemMetrics=lambda i: metrics[i], SendInput=send),
                               set_thread_dpi_context=lambda c: (ctx.append(c), 0x11)[1])
    m = mousemod.WindowsMouse(plat)
    m.move(0.0, 0.0)
    m.click("left")
    m.scroll(0)  # 0 格：不送
    assert ctx and ctx[0] == win32.DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2  # 用實體像素讀螢幕大小
    assert calls[0][0][:2] == mousemod.absolute(0, 0, (-1920, 0, 4480, 1440))
    assert [c[0][2] for c in calls[1:]] == [mousemod.MOUSEEVENTF_LEFTDOWN, mousemod.MOUSEEVENTF_LEFTUP]


def test_windows_mouse_reports_blocked_input():
    plat = object.__new__(win32.WindowsPlatform)
    plat.api = SimpleNamespace(user32=SimpleNamespace(SendInput=lambda n, arr, size: 0), set_thread_dpi_context=None)
    with pytest.raises(mousemod.PlatformError):
        mousemod.WindowsMouse(plat).button("left", True)


def test_mouse_position_and_double_click_time():
    m = DryRunMouse()
    m.move(0.25, 0.75)
    assert m.position() == (0.25, 0.75) and m.double_click_time() == 0.5
    assert mousemod.MacMouse().position() is None  # 不知道：空中滑鼠就用自己記得的位置
    metrics = {0: 2560, 1: 1440, 76: -1920, 77: 0, 78: 4480, 79: 1440}
    where = [(1280, 720)]
    plat = SimpleNamespace(api=SimpleNamespace(user32=SimpleNamespace(GetSystemMetrics=lambda i: metrics[i],
                                                                      GetDoubleClickTime=lambda: 300)),
                           _per_monitor_dpi=contextlib.nullcontext, cursor_pos=lambda: where[0])
    wm = mousemod.WindowsMouse(plat)
    assert wm.double_click_time() == 0.3  # GetDoubleClickTime（毫秒）
    assert wm.position() == pytest.approx((1280 / 2559, 720 / 1439))  # 實體像素 → 主螢幕 0～1（primary_pixel 反過來）
    where[0] = (-500, 100)  # 在左邊那台螢幕上：超出 0～1（空中滑鼠會夾回主螢幕）
    assert wm.position()[0] < 0
    where[0] = None  # 鎖定畫面時拿不到
    assert wm.position() is None


def test_an_unreadable_cursor_position_falls_back_to_the_remembered_one():
    class NoPos(DryRunMouse):
        def position(self):
            raise OSError("拿不到")

    m = NoPos()
    am = AirMouse(AirMouseConfig(enabled=True), m)
    am.start(0.0)
    c = Clock(am)
    c.run(0.8, x=0.5, y=0.5)
    assert am.active and am.status == "active"
    c.run(0.4, make=slide(0.5, 0.57))
    c.run(0.3, x=0.57, y=0.5)
    assert m.pos[0] == pytest.approx(0.6, abs=0.01)  # 第一次不知道游標在哪：從指的地方開始（只有這一次）
    c.gone(1.0)
    c.run(0.6, x=0.3, y=0.5)
    c.run(0.4, make=slide(0.3, 0.37))
    c.run(0.3, x=0.37, y=0.5)
    assert m.pos[0] == pytest.approx(0.7, abs=0.01)  # 之後從自己記得的位置接著走
