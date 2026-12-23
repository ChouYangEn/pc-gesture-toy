"""空中滑鼠的每一個鍵（docs/plans/v040-experience.md 9.10 的合成測試；A17）。

上半是單元測試（直接餵 presence 過濾好的 ``HandSample``，拇指到每根手指的距離自己給）：點、雙擊、三擊、拖、右鍵、捲（直、橫、慣性）、
延後按下、點／拖／按住的邊界、拖曳的結束、哪一根手指（認錯鍵）、手在動與手指亂動、系統管理員的視窗、點太快了。
下半走**真的管線**（``lab/cursorlab.py`` 的合成的人：3D 手、MediaPipe 那樣的雜訊、runtime → HandTracker → presence → 空中滑鼠）：
每一個鍵一條該觸發的軌跡、1000 次食指捏 0 次右鍵／中鍵、1000 次中指捏 0 次左鍵。

9.10 裡「更多」環（中鍵、環上的右鍵、取消）、黏鍵、兩手縮放、無名指是 S-B 的（建在這裡的延後按下上：捏住不動滿 ``more_hold`` 秒
送 ``hold`` 事件、:attr:`AirMouse.ring`）；日常動作 10 分鐘 0 個按下是 A4（``tests/test_everyday.py``）＋研究 7.2 第 3 條
（``tests/test_cursor_realism.py``）。任何一個測試結束時都沒有按著的鍵（:func:`released`）。
"""

from __future__ import annotations

import math
import random

import pytest

from gesture_toy.lab import air_mouse as am
from gesture_toy.lab import cursorlab as cl
from gesture_toy.lab.air_mouse import AirMouseConfig
from gesture_toy.platform.mouse import DryRunMouse
from test_air_mouse import FPS, PALM, Clock, clicks, palms, s, slide, started

OPEN = (0.9, 1.1, 1.2)


def ratios(finger: str, near: float) -> tuple[float, float, float]:
    return (near, 1.0, 1.1) if finger == "index" else (1.0, near, 1.1)


def tap(c: Clock, x: float = 0.5, y: float = 0.5, *, finger: str = "index", hold: float = 0.1, after: float = 0.25,
        approach: int = 3) -> None:
    """拇指靠近（approach 格，距離從 0.9 縮到 0.4）→ 碰到 ``hold`` 秒 → 放開、等 ``after`` 秒（點擊在放開後 0.1 秒送出）。"""
    for k in range(approach):
        c.run(1 / FPS, x=x, y=y, r=ratios(finger, 0.9 - 0.5 * (k + 1) / approach))
    c.run(hold, x=x, y=y, pinch=finger == "index", middle=finger == "middle")
    c.run(after, x=x, y=y)


def downs(m: DryRunMouse, which: str | None = None) -> list[tuple]:
    return [c for c in m.calls if c[0] == "down" and (which is None or c[1] == which)]


def wheel(m: DryRunMouse, horizontal: bool = False) -> int:
    return sum(c[1] for c in m.calls if c[0] == ("hwheel" if horizontal else "wheel"))


def press_points(m: DryRunMouse, start) -> list[tuple]:
    """每一次按下的時候游標在哪（照 m.calls 的順序重播）。"""
    pos, out = start, []
    for call in m.calls:
        if call[0] == "move":
            pos = (call[1], call[2])
        elif call[0] == "down":
            out.append(pos)
    return out


def ops(c: Clock, *names: str) -> list[dict]:
    return [e for e in c.out if e["op"] in names]


@pytest.fixture
def released():
    """任何一個測試結束時：沒有按著的鍵（9.10 第 8 條的最後一句；含拖曳、捲動）。"""
    made = []

    def make(*a, **k):
        got = started(*a, **k)
        made.append(got)
        return got
    yield make
    for air, m, c in made:
        air.stop(c.t, "test")
        assert m.down == set()


# ---------------------------------------------------------------- 左鍵：點、雙擊、三擊

def test_a_quick_pinch_is_a_left_click_at_the_point_before_the_pinch(released):
    air, m, c = released(at=(0.3, 0.5))
    c.run(0.5, x=0.4)
    c.run(0.3, make=slide(0.4, 0.4 + palms(0.5)))  # 移過去……
    c.run(0.3, x=0.4 + palms(0.5))                  # ……停住
    before = m.pos
    tap(c, x=0.4 + palms(0.5))
    assert clicks(m) == [("down", "left"), ("up", "left")]
    assert ops(c, "click") == [{"op": "click", "button": "left", "count": 1}]
    assert math.hypot((press_points(m, before)[0][0] - before[0]) * 1920, (press_points(m, before)[0][1] - before[1]) * 1080) < 3


def test_nothing_is_pressed_while_the_pinch_is_held_still(released):
    """延後按下（9.10 第 5 條）：捏住不動的 0.6 秒內什麼鍵都還沒按；滿 more_hold 秒＝「按住」：S-B 的「更多」環長出來，
    原地放開＝0 個事件。沒有環（more_hold = 0）：滿 0.6 秒照樣是「按住」，原地放開＝0 個事件。"""
    air, m, c = released()
    c.run(0.5, x=0.5)
    c.run(0.59, x=0.5, pinch=True)
    assert m.down == set() and not downs(m) and not ops(c, "hold")
    c.run(0.1, x=0.5, pinch=True)
    assert ops(c, "hold") == [{"op": "hold", "button": "left"}] and air.halo_state()[0] == "ring"
    c.run(0.3, x=0.5)
    assert not clicks(m) and {"op": "click_cancelled", "reason": "ring"} in c.out
    air, m, c = released(AirMouseConfig(enabled=True, more_hold=0))
    c.run(0.5, x=0.5)
    c.run(0.69, x=0.5, pinch=True)
    assert ops(c, "hold") == [{"op": "hold", "button": "left"}] and air.halo_state() == ("pressed", "放開＝不點")
    c.run(0.3, x=0.5)
    assert not clicks(m) and {"op": "click_cancelled", "reason": "held"} in c.out


@pytest.mark.parametrize("held,clicked", [(0.3, True), (0.5, True), (0.7, False)])
def test_a_slow_click_still_counts_until_the_hold(released, held, clicked):
    """點還是環（9.5）：0.35 秒內放開＝點、0.35～0.6 秒還是點（不懲罰手慢的人）、滿 0.6 秒＝按住（原地放開不點）。"""
    air, m, c = released()
    c.run(0.5, x=0.5)
    tap(c, hold=held)
    assert (clicks(m) == [("down", "left"), ("up", "left")]) == clicked


@pytest.mark.parametrize("move,drag", [(0.2, False), (0.3, True)])
def test_the_press_dead_zone_decides_click_or_drag(released, move, drag):
    """點還是拖（9.10 第 4 條）：捏著移 0.2 個手掌放開＝點（在凍住的那一點）；0.3＝拖，按下在凍住的那一點。"""
    air, m, c = released()
    c.run(0.6, x=0.5)
    frozen = m.pos
    tap(c, hold=0.05, after=0.0)
    c.run(0.25, make=lambda i, n: s(0.5 + palms(move) * min(1.0, (i + 1) / (n * 0.6)), 0.5, pinch=True))
    c.run(0.3, x=0.5 + palms(move))
    pts = press_points(m, frozen)
    assert len(pts) == 1 and pts[0] == pytest.approx(frozen, abs=0.0015)
    kinds = [e["op"] for e in ops(c, "click", "down")]
    assert kinds == (["down"] if drag else ["click"])


def test_a_drag_starts_without_a_jump_and_repays_the_dead_zone(released):
    """研究 7.2 第 12 條：開始拖的那一格游標位移 ≤ 2 像素；死區裡走掉的 2.2 公分在 0.15 秒內慢慢還（拖的距離跟手一樣）。"""
    air, m, c = released(AirMouseConfig(enabled=True, speed="fixed"), at=(0.3, 0.5))
    c.run(0.6, x=0.4)
    tap(c, x=0.4, hold=0.15, after=0.0)
    at_press = m.pos
    traj = []
    for i in range(30):  # 1 秒、等速往右 1 個手掌
        x = 0.4 + palms(1.0) * (i + 1) / 30
        c.out += air.update(c.t, {"right": s(x, 0.5, pinch=True)})
        c.t += 1 / FPS
        traj.append((m.pos, air.dragging))
    start = next(i for i, (_p, d) in enumerate(traj) if d)
    before = traj[start - 1][0] if start else at_press
    jump = math.hypot((traj[start][0][0] - before[0]) * 1920, (traj[start][0][1] - before[1]) * 1080)
    assert before == pytest.approx(at_press, abs=1e-6) and jump <= 2.0
    c.run(0.3, x=0.4 + palms(1.0), pinch=True)
    moved = m.pos[0] - at_press[0]
    expect = 1.0 * am.PALM_CM * am.GAINS["fixed"][0]  # 整個 1 個手掌（含死區那一段）都算進去
    assert moved == pytest.approx(expect, rel=0.12)
    c.run(0.2, x=0.4 + palms(1.0))
    assert m.down == set()


def test_double_and_triple_clicks_land_on_the_first_point(released):
    """9.10 第 7 條：間隔 250 ms 的兩下＝一個雙擊、同一點；三下＝三擊；第四下是新的一群（要等群與群之間的間隔）。"""
    air, m, c = released()
    c.run(0.6, x=0.5)
    first = m.pos
    tap(c, hold=0.05, after=0.05)
    c.run(1 / FPS, make=slide(0.5, 0.5 + palms(0.01)))  # 兩下之間手飄了一點點
    tap(c, x=0.5 + palms(0.01), hold=0.05, after=0.05)
    tap(c, x=0.5 + palms(0.01), hold=0.05, after=0.2)
    got = ops(c, "click")
    assert [e["count"] for e in got] == [1, 2, 3] and got[1].get("double") and got[2].get("triple")
    pts = press_points(m, first)
    assert len(pts) == 3 and pts[0] == pts[1] == pts[2]  # 同一個點：Windows 才認得是連按兩下、三下
    gap = [e for e in c.out if e["op"] == "click"]
    assert len(gap) == 3
    tap(c, hold=0.05, after=0.2)  # 第四下：新的一群
    assert [e["count"] for e in ops(c, "click")] == [1, 2, 3, 1]


def test_clicks_far_apart_in_time_are_singles_and_a_rapid_fourth_is_held_back(released):
    air, m, c = released()
    c.run(0.6, x=0.5)
    tap(c, hold=0.05, after=0.45)
    tap(c, hold=0.05, after=0.25)   # 600 ms 之後：兩個單擊
    assert [e["count"] for e in ops(c, "click")] == [1, 1]
    air2, m2, c2 = released(AirMouseConfig(enabled=True, triple_click=False))
    c2.run(0.6, x=0.5)
    for _ in range(3):
        tap(c2, hold=0.05, after=0.05)
    c2.run(0.3, x=0.5)
    kinds = [e["count"] if e["op"] == "click" else e["reason"] for e in ops(c2, "click", "click_cancelled")]
    assert kinds == [1, 2, "rate"]  # 不要三擊：第三下是新的一群，離上一下太近就不送


def test_the_double_click_time_comes_from_the_system(released):
    class Quick(DryRunMouse):
        def double_click_time(self):
            return 0.2  # 控制台把「連按兩下」調得很快

    air, m, c = released(mouse=Quick())
    c.run(0.6, x=0.5)
    tap(c, hold=0.05, after=0.05)
    tap(c, hold=0.05, after=0.2)  # 0.3 秒後：不算連按兩下，而且還沒到群與群的間隔
    assert len(downs(m)) == 1 and {"op": "click_cancelled", "reason": "rate"} in c.out


# ---------------------------------------------------------------- 拖曳

def test_a_one_frame_flicker_does_not_end_a_drag_but_two_frames_do(released):
    """9.10 第 6 條：一格的「分開」不放開（提早放開很貴）、連續兩格才放。"""
    air, m, c = released(at=(0.2, 0.5))
    c.run(0.6, x=0.4)
    tap(c, x=0.4, hold=0.15, after=0.0)
    c.run(0.4, make=slide(0.4, 0.4 + palms(0.8), pinch=True))
    assert m.down == {"left"}
    c.run(1 / FPS, x=0.4 + palms(0.8))  # 一格看起來分開了
    c.run(0.3, x=0.4 + palms(0.8), pinch=True)
    assert m.down == {"left"} and len(downs(m)) == 1
    c.run(2 / FPS, x=0.4 + palms(0.8))
    assert m.down == set() and clicks(m)[-1] == ("up", "left")


def test_a_drag_is_let_go_after_thirty_seconds(released):
    air, m, c = released(at=(0.2, 0.5))
    c.run(0.6, x=0.4)
    tap(c, x=0.4, hold=0.15, after=0.0)
    c.run(0.4, make=slide(0.4, 0.4 + palms(0.8), pinch=True))
    c.run(am.DRAG_MAX + 0.5, x=0.4 + palms(0.8), pinch=True)
    assert m.down == set() and {"op": "up", "button": "left", "reason": "too_long"} in c.out
    c.run(0.5, x=0.4 + palms(1.6), pinch=True)  # 還捏著：不會再按下去
    assert len(downs(m)) == 1


def test_dragging_needs_a_calm_hand_before_the_pinch(released):
    """手在動（> 1.5 個手掌／秒）時開始的捏不算；停不到 0.1 秒就捏的可以點、不能拖。"""
    air, m, c = released(at=(0.2, 0.5))
    c.run(0.5, x=0.3)
    c.run(0.3, make=lambda i, n: s(0.3 + palms(1.5) * i / n, 0.5, pinch=i >= n - 3))  # 一邊甩過去一邊捏
    c.run(0.3, make=slide(0.3 + palms(1.5), 0.3 + palms(2.3), pinch=True))
    c.run(0.3, x=0.3 + palms(2.3))
    assert not clicks(m)


# ---------------------------------------------------------------- 右鍵、捲動

def test_right_click_with_the_middle_finger_and_it_can_be_turned_off(released):
    air, m, c = released()
    c.run(0.6, x=0.5)
    before = m.pos
    tap(c, finger="middle")
    assert clicks(m) == [("down", "right"), ("up", "right")] and press_points(m, before)[0] == pytest.approx(before, abs=0.0015)
    air, m, c = released(AirMouseConfig(enabled=True, right_click=False))
    c.run(0.6, x=0.5)
    tap(c, finger="middle")
    assert not clicks(m)


def test_a_slow_middle_pinch_is_not_a_right_click(released):
    air, m, c = released()
    c.run(0.6, x=0.5)
    tap(c, finger="middle", hold=0.5)  # 0.35 秒以上：不是右鍵（托腮、推眼鏡的手常常這樣）
    assert not clicks(m)


@pytest.mark.parametrize("direction,dy,dx,want_v,want_h", [
    ("natural", -1.0, 0.0, -1, 0),  # 手往上＝內容往上＝往下捲（像觸控板）
    ("natural", 1.0, 0.0, 1, 0),
    ("wheel", -1.0, 0.0, 1, 0),     # 像滾輪：手往上＝往上捲
    ("natural", 0.0, 1.0, 0, -1),   # 手往右＝內容往右＝往左捲
    ("wheel", 0.0, 1.0, 0, 1),
])
def test_middle_pinch_and_move_scrolls_one_axis(released, direction, dy, dx, want_v, want_h):
    """拇指碰中指捏住拖＝捲：第一個 1 公分決定直的還是橫的，之後鎖住；這一次不會右鍵。可以小於一格（平滑捲動）。"""
    air, m, c = released(AirMouseConfig(enabled=True, scroll_direction=direction, momentum=False))
    c.run(0.6, x=0.5, y=0.5)
    tap(c, finger="middle", hold=0.1, after=0.0)
    n = 20
    for i in range(n):
        k = (i + 1) / n
        x = 0.5 + palms(1.0) * dx * k + palms(0.15) * dy * math.sin(6 * k)  # 斜一點點也不會換軸
        y = 0.5 + PALM * 1.0 * dy * k + PALM * 0.12 * dx * math.sin(6 * k)
        c.out += air.update(c.t, {"right": s(x, y, middle=True)})
        c.t += 1 / FPS
    c.run(0.3, x=x, y=y)
    v, h = wheel(m), wheel(m, horizontal=True)
    assert (v > 0) - (v < 0) == want_v and (h > 0) - (h < 0) == want_h
    assert abs(v or h) > 120 and not clicks(m) and air.scroll_ref is None
    assert all(abs(call[1]) <= am.SCROLL_MAX for call in m.calls if call[0] in ("wheel", "hwheel"))
    assert any(0 < abs(call[1]) < 120 for call in m.calls if call[0] in ("wheel", "hwheel"))  # 小於一格的也送


def test_scroll_momentum_decays_and_stops_on_a_new_pinch_or_a_pause(released):
    """研究 7.2 第 9 條：甩一下放開＝慣性，單調衰減；再捏一下、手不見（暫停）的那一格就停。"""
    for stop in ("pinch", "lost", None):
        air, m, c = released()
        c.run(0.6, x=0.5, y=0.6)
        tap(c, y=0.6, finger="middle", hold=0.05, after=0.0)
        c.run(0.2, make=lambda i, n: s(0.5, 0.6 - PALM * 1.5 * (i + 1) / n, middle=True))  # 甩上去（約 70 公分／秒）
        c.run(2 / FPS, x=0.5, y=0.6 - PALM * 1.5)  # 放開
        assert air.momentum is not None
        n = len(m.calls)
        c.run(0.2, x=0.5, y=0.6 - PALM * 1.5)
        coast = [call[1] for call in m.calls[n:] if call[0] == "wheel"]
        assert coast and all(x < 0 for x in coast)
        if stop == "pinch":
            tap(c, y=0.6 - PALM * 1.5, after=0.0)
            assert air.momentum is None
        elif stop == "lost":
            c.gone(1 / FPS)
            assert air.momentum is None
        else:
            n2 = len(m.calls)
            c.run(2.0, x=0.5, y=0.6 - PALM * 1.5)
            later = [abs(call[1]) for call in m.calls[n2:] if call[0] == "wheel"]
            assert air.momentum is None and later  # 慢到不用捲就自己停
        k = len(m.calls)
        c.run(0.3, x=0.5, y=0.6 - PALM * 1.5)
        assert not [call for call in m.calls[k:] if call[0] == "wheel"]


def test_coming_back_with_the_middle_finger_pinched_needs_a_release(released):
    air, m, c = released()
    c.run(0.5, x=0.5)
    c.gone(1.0)
    c.run(0.6, x=0.5, middle=True)  # 帶著拇指碰中指回來（presence 只管食指）
    c.run(0.3, x=0.5)
    assert not clicks(m)
    tap(c, finger="middle")  # 放開再碰才算
    assert clicks(m) == [("down", "right"), ("up", "right")]


# ---------------------------------------------------------------- 哪一根手指（認錯鍵）

def test_a_thumb_between_two_fingers_sends_nothing_and_says_so(released):
    """9.10 第 2 條：拇指落在食指與中指中間（兩根的距離差 < 1.5 倍）→ 0 個事件；光圈說「沒認出是哪根手指」。"""
    air, m, c = released()
    c.run(0.6, x=0.5)
    c.run(0.15, x=0.5, pinch=True, r=(0.2, 0.26, 0.9))
    assert air.halo_state() == ("blocked", "沒認出是哪根手指")
    c.run(0.3, x=0.5)
    c.run(0.4, x=0.5, middle=True, r=(0.6, 0.2, 0.25))  # 中指贏但無名指也碰到了：一樣不確定
    c.run(0.3, x=0.5)
    assert not clicks(m) and len([e for e in c.out if e.get("reason") == "unsure"]) == 2


def test_the_finger_is_decided_at_the_start_and_never_changes(released):
    """捏到一半中指也靠過來 → 還是左鍵（開頭的 0.1 秒就決定了）；開頭 0.1 秒裡換手指 → 不確定。"""
    air, m, c = released()
    c.run(0.6, x=0.5)
    c.run(0.12, x=0.5, pinch=True)
    c.run(0.1, x=0.5, pinch=True, r=(0.05, 0.12, 0.9))  # 中指也彎過來了
    c.run(0.3, x=0.5)
    assert clicks(m) == [("down", "left"), ("up", "left")]
    c.run(0.5, x=0.5)
    c.run(1 / FPS, x=0.5, middle=True)
    c.run(2 / FPS, x=0.5, pinch=True)
    c.run(0.3, x=0.5)
    assert len(downs(m)) == 1  # 開頭換了手指：寧可漏


@pytest.mark.parametrize("r", [(0.05, 0.32, 1.0), (0.05, 0.9, 0.3), (0.2, 0.28, 0.9)])
def test_index_must_win_clearly(released, r):
    air, m, c = released()
    c.run(0.6, x=0.5)
    tap(c)  # 先證明一般的捏會點
    c.run(0.5, x=0.5)
    c.run(0.15, x=0.5, pinch=True, r=r)
    c.run(0.3, x=0.5)
    assert len(downs(m)) == 1


def test_fidgeting_fingers_do_not_click_but_a_double_click_still_does(released):
    """手指一直在碰（打字、按空白鍵、比手畫腳：1 秒裡已經有兩次沒變成點擊的碰到）：這一下也不算。連點兩下不受影響。"""
    air, m, c = released()
    c.run(0.6, x=0.5)
    for _ in range(3):  # 很短的碰（一格）：拇指按空白鍵
        c.run(1 / FPS, x=0.5, r=(0.2, 0.9, 1.0))
        c.run(3 / FPS, x=0.5)
    tap(c, hold=0.1)
    assert not clicks(m)
    c.run(1.2, x=0.5)
    tap(c, hold=0.05, after=0.05)
    tap(c, hold=0.05, after=0.2)
    assert [e["count"] for e in ops(c, "click")] == [1, 2]


# ---------------------------------------------------------------- 系統管理員的視窗、點太快了

def test_an_elevated_window_under_the_cursor_gets_no_press(released):
    class Elevated(DryRunMouse):
        def elevated_at(self, u, v):
            return True

    air, m, c = released(mouse=Elevated())
    c.run(0.6, x=0.5)
    tap(c)
    assert not clicks(m) and {"op": "click_cancelled", "reason": "elevated"} in c.out
    assert air.halo_state() == ("blocked", "系統管理員：點不到")
    c.run(1.0, x=0.5)
    tap(c, hold=0.15, after=0.0)
    c.run(0.4, make=slide(0.5, 0.5 + palms(0.8), pinch=True))  # 拖也不按
    c.run(0.2, x=0.5 + palms(0.8))
    assert not clicks(m)


def test_clicking_too_fast_pauses_for_a_moment(released):
    """研究 7.2 第 11 條：3 秒內超過 6 次按下 → 自動暫停（「點太快了」），之後拇指要先放開才算。"""
    air, m, c = released()
    c.run(0.6, x=0.5)
    for _ in range(am.BURST_DOWNS + 2):
        tap(c, hold=0.05, after=0.25)
    assert len(downs(m)) == am.BURST_DOWNS
    assert {"op": "click_cancelled", "reason": "burst"} in c.out and {"op": "pause", "reason": "burst"} in c.out
    assert air.status == "paused" and air.hint == "burst" and air.halo_state() == ("blocked", "點太快了")
    c.run(am.BURST_PAUSE + 0.1, x=0.5)
    assert air.status == "active" and air.hint == ""
    tap(c)
    assert len(downs(m)) == am.BURST_DOWNS + 1


# ---------------------------------------------------------------- 走真的管線：合成的人、3D 手、雜訊

@pytest.fixture
def rig():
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


def test_every_button_has_a_trajectory_that_fires(rig):
    """9.10 第 1 條（P2 的那幾個）：左、雙、三、拖、右、捲（直、橫、慣性）——3D 的合成手走真的管線。"""
    at = (0.5, 0.55)
    take = cl.Take(WHO)
    take.enter(at)
    take.pinch(at)                                        # 左
    take.still(0.8, at)
    for _ in range(2):                                    # 雙（兩下之間手指張開一下下）
        take.pinch(at, held=0.06, release=0.07)
        take.still(0.07, at)
    take.still(0.8, at)
    for _ in range(3):                                    # 三
        take.pinch(at, held=0.06, release=0.07)
        take.still(0.07, at)
    take.still(0.8, at)
    take.pinch(at, held=0.9, hold_before=0.2, to=(0.58, 0.55), move=0.5, kind="drag")  # 拖
    take.still(0.8, (0.58, 0.55))
    take.pinch((0.58, 0.55), finger="middle")             # 右
    take.still(0.8, (0.58, 0.55))
    take.pinch((0.58, 0.55), finger="middle", held=0.9, hold_before=0.2, to=(0.58, 0.42), move=0.5,
               kind="scroll")                             # 直的捲（慢慢放開：沒有慣性）
    take.still(0.8, (0.58, 0.42))
    take.pinch((0.58, 0.42), finger="middle", held=0.7, hold_before=0.2, to=(0.48, 0.42), move=0.3,
               kind="hscroll")                            # 橫的捲
    take.still(0.8, (0.48, 0.42))
    take.pinch((0.48, 0.42), finger="middle", held=0.45, hold_before=0.15, to=(0.48, 0.6), move=0.15,
               release=0.04, kind="fling")                # 甩一下（慣性）
    take.still(1.5, (0.48, 0.6))
    take.leave()
    r = rig()
    r.feed(take.frames)
    counts = [e["count"] for e in r.ops("click") if e["button"] == "left"]
    assert counts == [1, 1, 2, 1, 2, 3], r.ops("click", "click_cancelled")
    assert [e["button"] for e in r.ops("click")].count("right") == 1
    assert len(r.ops("down")) == 1 and len(r.downs("left")) == 7
    fling = take.marks[-1]
    assert r.wheel() != 0 and r.wheel(horizontal=True) != 0
    coast = [e for e in r.log if e[1] == "wheel" and e[0] > fling["end"] + 0.1]
    assert coast and r.ops("scroll").count({"op": "scroll", "axis": "h"}) == 1


def pinch_people(finger: str, n: int, per: int = 50, seed: int = 0):
    """``n`` 次捏（每 ``per`` 次換一個人）：指一下、停一下、捏、快快放開——跟 A17 一樣的形狀，``finger`` 是食指或中指。"""
    frames, t = [], 0.0
    for p0 in range(0, n, per):
        who = cl.people(1, seed=seed * 1000 + p0)[0]
        rng = random.Random(f"buttons:{finger}:{seed}:{p0}")
        take = cl.Take(who, t=t)
        at = (rng.uniform(0.4, 0.6), rng.uniform(0.45, 0.62))
        take.enter(at, settle=0.6)
        for _ in range(min(per, n - p0)):
            b = (min(0.68, max(0.32, at[0] + rng.uniform(-0.06, 0.06))), min(0.72, max(0.35, at[1] + rng.uniform(-0.05, 0.05))))
            take.reach(at, b, rng.uniform(0.15, 0.35))
            take.still(rng.uniform(0.2, 0.35), b)
            take.pinch(b, finger=finger, close=rng.uniform(0.05, 0.1), held=rng.uniform(0.05, 0.2),
                       release=rng.uniform(0.06, 0.12), drift=rng.uniform(0.0, 0.05))
            at = b
        take.leave().gone(1.6)  # 換人：上一個人的手走了 1.5 秒以上（不然比他小很多的手會被當成後面的人，presence 4.6）
        frames += take.frames
        t = take.t
    return frames


def test_a_thousand_index_pinches_never_send_right_or_middle(rig, record_property):
    """9.10 第 2 條（A17 的另一份：cursorlab 的人）：1000 次食指捏 → 右鍵、中鍵 0 次；左鍵漏掉的 ≤ 5%。"""
    r = rig()
    r.feed(pinch_people("index", 1000))
    left, right, middle = len(r.downs("left")), len(r.downs("right")), len(r.downs("middle"))
    record_property("buttons", {"index_pinches": 1000, "left": left, "right": right, "middle": middle})
    assert right == 0 and middle == 0 and left >= 950


def test_a_thousand_middle_pinches_never_send_left(rig, record_property):
    """9.10 第 2 條：1000 次中指捏 → 左鍵 0 次（漏掉的右鍵可以有：右鍵也在 S-B 的環上）。"""
    r = rig()
    r.feed(pinch_people("middle", 1000))
    left, right = len(r.downs("left")), len(r.downs("right"))
    record_property("buttons", {"middle_pinches": 1000, "left": left, "right": right})
    assert left == 0 and len(r.downs("middle")) == 0 and right >= 900


def test_a_thumb_only_resting_on_the_finger_is_not_a_click(released):
    """要碰實：拿著手機滑螢幕、握杯子時拇指只是靠著（最近 0.3 個手掌：tracker 說「捏著」，但沒碰到）→ 不點、不拖。"""
    air, m, c = released()
    c.run(0.6, x=0.5)
    c.run(0.15, x=0.5, pinch=True, r=(0.3, 0.9, 1.0))
    c.run(0.3, x=0.5)
    c.run(0.15, x=0.5, pinch=True, r=(0.3, 0.9, 1.0))
    c.run(0.4, make=slide(0.5, 0.5 + palms(0.8), pinch=True, r=(0.3, 0.9, 1.0)))
    c.run(0.3, x=0.5 + palms(0.8))
    assert not clicks(m)
    tap(c, x=0.5 + palms(0.8))
    assert clicks(m) == [("down", "left"), ("up", "left")]
