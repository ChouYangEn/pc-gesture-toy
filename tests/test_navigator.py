"""用手操作工具列（gestures/navigator.py）：捏住上下選、放開進入、左右換頁、加速、點一下、捏太久取消、食指模式。

軌跡是合成的（手掌大小 0.15 個畫面高度、每秒 30 格）。規矩照 test_detector.py：每條規則都有「該做」與「不該做」。
"""

from __future__ import annotations

from gesture_toy.gestures.navigator import (
    HandSample, NavConfig, Navigator, accel_gain, sample, samples_from,
)
from gesture_toy.gestures.hands import HandTracker
from gesture_toy.gestures.landmarks import HandFrame
from gesture_toy.gestures.synthetic import hand

PALM = 0.15
FPS = 30.0


def smp(x: float, y: float, pinching: bool, *, pointing: bool = False, closing: bool | None = None) -> HandSample:
    return HandSample(pinching=pinching, closing=pinching if closing is None else closing, point=(x, y), palm=PALM,
                      tip=(x / (4 / 3), y), pointing=pointing)


def script(segments, t0: float = 0.0, hand_name: str = "right"):
    """``(秒數, 起點, 終點, 捏著嗎)``；起點 None＝這隻手不在畫面裡。座標是手掌單位（×PALM 變成畫面高度）。"""
    out = []
    t = t0
    for dur, a, b, pinching in segments:
        n = max(1, round(dur * FPS))
        for i in range(n):
            if a is None:
                out.append((t, {}))
            else:
                k = i / max(1, n - 1)
                b_ = b if b is not None else a
                x = (a[0] + (b_[0] - a[0]) * k) * PALM
                y = (a[1] + (b_[1] - a[1]) * k) * PALM
                out.append((t, {hand_name: smp(x, y, pinching)}))
            t += 1 / FPS
    return out


def feed(nav: Navigator, frames, visible: bool = True):
    evs = []
    for t, s in frames:
        evs += nav.update(t, s, visible)
    return evs


def ops(evs, op=None):
    return [e for e in evs if op is None or e.op == op]


def moves(evs) -> int:
    return sum(e.data["delta"] for e in ops(evs, "move"))


def ready(x=3.0, y=3.0, dur=0.5):
    """手先在畫面裡停一下（不是剛伸進來的手）。"""
    return [(dur, (x, y), None, False)]


# ---------------------------------------------------------------- 上下：一格一格

def test_pinch_and_move_down_steps_through_items_with_detents():
    nav = Navigator(NavConfig(acceleration="off"))
    evs = feed(nav, script(ready() + [(0.3, (3, 3), None, True), (1.0, (3, 3), (3, 4.0), True),
                                       (0.4, (3, 4.0), None, True), (0.2, (3, 4.0), None, False)]))
    assert [e.op for e in evs][0] == "start"
    assert moves(evs) == 2  # 1.0 個手掌 ÷ 0.35 ＝ 2 格（第三格要再 0.05）
    assert all(e.data["delta"] == 1 for e in ops(evs, "move"))  # 慢慢動：一次一格
    act = ops(evs, "activate")
    assert len(act) == 1 and act[0].data["how"] == "release"  # 放開＝進入焦點那一個
    assert evs[-1].op == "end"


def test_moving_the_hand_up_moves_the_highlight_up():
    nav = Navigator(NavConfig(acceleration="off"))
    evs = feed(nav, script(ready() + [(0.2, (3, 3), None, True), (1.2, (3, 3), (3, 1.9), True), (0.3, (3, 1.9), None, True)]))
    assert moves(evs) == -3


def test_small_jitter_never_moves_back_and_forth():
    import random

    rng = random.Random(3)
    nav = Navigator(NavConfig(acceleration="off"))
    frames = script(ready() + [(0.2, (3, 3), None, True)])
    t = frames[-1][0]
    for _ in range(60):  # 停著抖（±0.1 個手掌）
        t += 1 / FPS
        frames.append((t, {"right": smp(3 * PALM + rng.uniform(-0.1, 0.1) * PALM, 3 * PALM + rng.uniform(-0.1, 0.1) * PALM, True)}))
    assert not ops(feed(nav, frames), "move")


# ---------------------------------------------------------------- 加速

def test_acceleration_curve_is_one_when_slow_and_grows_when_fast():
    assert accel_gain(0.5, "high") == 1.0 and accel_gain(0.5, "low") == 1.0
    assert accel_gain(20, "off") == 1.0
    assert accel_gain(20, "low") == 2.0 and accel_gain(20, "high") == 3.5
    assert 1.0 < accel_gain(4, "low") < accel_gain(4, "high")


def test_fast_flick_moves_more_items_with_acceleration():
    flick = ready() + [(0.2, (3, 3), None, True), (0.25, (3, 3), (3, 5.5), True), (0.5, (3, 5.5), None, True)]
    got = {mode: moves(feed(Navigator(NavConfig(acceleration=mode)), script(flick))) for mode in ("off", "low", "high")}
    assert got["off"] in (6, 7)  # 2.5 個手掌 ÷ 0.35
    assert got["off"] < got["low"] < got["high"]
    # 同樣的距離慢慢動：加速不影響（一樣準）
    slow = ready() + [(0.2, (3, 3), None, True), (2.5, (3, 3), (3, 5.5), True), (0.5, (3, 5.5), None, True)]
    assert moves(feed(Navigator(NavConfig(acceleration="high")), script(slow))) == got["off"]


# ---------------------------------------------------------------- 放開、點一下、取消

def test_quick_pinch_without_moving_is_a_click():
    nav = Navigator()
    evs = feed(nav, script(ready() + [(0.2, (3, 3), None, True), (0.2, (3, 3), None, False)]))
    act = ops(evs, "activate")
    assert len(act) == 1 and act[0].data["how"] == "tap"
    assert not ops(evs, "move")


def test_pinch_as_the_hand_enters_the_frame_is_not_a_click():
    nav = Navigator()
    evs = feed(nav, script([(0.3, None, None, False), (0.2, (3, 3), None, True), (0.2, (3, 3), None, False)]))
    assert not ops(evs, "activate")


def test_a_one_frame_pinch_is_ignored():
    nav = Navigator()
    evs = feed(nav, script(ready() + [(1 / FPS, (3, 3), None, True), (0.2, (3, 3), None, False)]))
    assert not evs


def test_holding_still_then_releasing_still_enters():
    nav = Navigator()
    evs = feed(nav, script(ready() + [(1.2, (3, 3), None, True), (0.2, (3, 3), None, False)]))
    act = ops(evs, "activate")
    assert len(act) == 1 and act[0].data["how"] == "release"


def test_holding_still_for_more_than_three_seconds_cancels():
    nav = Navigator()
    evs = feed(nav, script(ready() + [(3.3, (3, 3), None, True), (0.2, (3, 3), None, False)]))
    assert not ops(evs, "activate")
    assert [e.data for e in ops(evs, "cancel")] == [{"reason": "held"}]
    assert ops(evs, "end")[0].data["reason"] == "cancel"


def test_losing_the_hand_while_pinching_never_enters():
    nav = Navigator(NavConfig(acceleration="off"))
    evs = feed(nav, script(ready() + [(0.2, (3, 3), None, True), (0.6, (3, 3), (3, 4.2), True), (0.5, None, None, False)]))
    assert moves(evs) >= 2
    assert not ops(evs, "activate")
    assert ops(evs, "end")[0].data["reason"] == "lost"


def test_a_dropped_frame_does_not_end_the_pinch():
    nav = Navigator(NavConfig(acceleration="off"))
    frames = script(ready() + [(0.2, (3, 3), None, True), (0.1, None, None, False), (0.4, (3, 3), (3, 4.0), True),
                               (0.3, (3, 4.0), None, True), (0.1, (3, 4.0), None, False)])
    evs = feed(nav, frames)
    assert len(ops(evs, "start")) == 1 and ops(evs, "end")[0].data["reason"] == "done"
    assert len(ops(evs, "activate")) == 1


# ---------------------------------------------------------------- 左右：換頁

def test_pinch_and_move_left_goes_in_and_right_goes_back_out():
    nav = Navigator()
    evs = feed(nav, script(ready() + [(0.2, (3, 3), None, True), (0.4, (3, 3), (1.8, 3.05), True), (0.2, (1.8, 3.05), None, True),
                                       (0.2, (1.8, 3.05), None, False)]))
    assert [e.data["dir"] for e in ops(evs, "page")] == ["in"]  # 往左＝往裡面一頁（跟 ← 一樣）
    assert not ops(evs, "move")
    assert not ops(evs, "activate")  # 最後做的是換頁：放開不再進入
    assert ops(evs, "end")[0].data["reason"] == "page"
    evs = feed(nav, script(ready(1.8, 3.05) + [(0.2, (1.8, 3), None, True), (0.4, (1.8, 3), (3.0, 3), True), (0.2, (3, 3), None, False)],
                           t0=10))
    assert [e.data["dir"] for e in ops(evs, "page")] == ["out"]  # 往右＝退回（跟 → Esc 一樣）


def test_two_pages_in_one_pinch_and_select_after_paging_enters():
    nav = Navigator(NavConfig(acceleration="off"))
    evs = feed(nav, script(ready(5, 3) + [(0.2, (5, 3), None, True), (0.3, (5, 3), (3.9, 3), True), (0.3, (3.9, 3), (2.8, 3), True),
                                          (0.6, (2.8, 3), (2.8, 3.8), True), (0.3, (2.8, 3.8), None, True), (0.1, (2.8, 3.8), None, False)]))
    assert [e.data["dir"] for e in ops(evs, "page")] == ["in", "in"]
    assert moves(evs) == 2
    assert len(ops(evs, "activate")) == 1  # 換頁之後又選了：放開＝進入


def test_diagonal_wobble_is_neither_a_page_nor_a_step():
    nav = Navigator(NavConfig(acceleration="off"))
    evs = feed(nav, script(ready() + [(0.2, (3, 3), None, True), (0.5, (3, 3), (3.5, 3.3), True), (0.5, (3.5, 3.3), (3, 3), True)]))
    assert not ops(evs, "page") and not ops(evs, "move")


# ---------------------------------------------------------------- 哪隻手、忙、收起時

def test_hand_restriction():
    seq = ready() + [(0.2, (3, 3), None, True), (0.2, (3, 3), None, False)]
    assert not feed(Navigator(NavConfig(hand="left")), script(seq, hand_name="right"))
    assert ops(feed(Navigator(NavConfig(hand="left")), script(seq, hand_name="left")), "activate")
    assert ops(feed(Navigator(NavConfig(hand="right")), script(seq, hand_name="right")), "activate")
    assert ops(feed(Navigator(NavConfig(hand="any")), script(seq, hand_name="left")), "activate")


def test_the_first_hand_to_pinch_owns_it_until_release():
    nav = Navigator(NavConfig(acceleration="off"))
    t = 0.0
    evs = []
    for i in range(60):
        t = i / FPS
        both = {"left": smp(1 * PALM, (3 + (i / 60) * 1.2) * PALM, i >= 15),
                "right": smp(5 * PALM, (3 - (i / 60) * 1.2) * PALM, i >= 20)}
        evs += nav.update(t, both)
    assert {e.hand for e in evs} == {"left"}
    assert moves(evs) > 0
    assert nav.busy("left", t) and not nav.busy("right", t)


def test_busy_covers_the_pinch_and_a_moment_after():
    nav = Navigator()
    frames = script(ready() + [(0.3, (3, 3), None, True), (0.05, (3, 3), None, False)])
    feed(nav, frames)
    t_end = frames[-1][0]
    assert nav.busy("right", t_end) and nav.busy("right", t_end + 0.2)
    assert not nav.busy("right", t_end + 0.5)
    assert not nav.busy("left", t_end) and not nav.busy("both", t_end) and not nav.busy(None, t_end)


def test_collapsed_pinch_and_hold_summons_once_and_does_nothing_else():
    nav = Navigator()
    evs = feed(nav, script(ready() + [(1.2, (3, 3), None, True), (0.6, (3, 3), (3, 5), True), (0.2, (3, 5), None, False)]),
               visible=False)
    assert len(ops(evs, "summon")) == 1
    assert not ops(evs, "move") and not ops(evs, "activate")
    # 收起時隨手捏一下、或一邊動一邊捏：不展開
    evs = feed(Navigator(), script(ready() + [(0.3, (3, 3), None, True), (0.2, (3, 3), None, False)]), visible=False)
    assert not ops(evs, "summon") and not ops(evs, "activate")
    evs = feed(Navigator(), script(ready() + [(1.2, (3, 3), (3, 6), True)]), visible=False)
    assert not ops(evs, "summon")
    assert not ops(feed(Navigator(NavConfig(summon_hold=0)), script(ready() + [(1.5, (3, 3), None, True)]), visible=False),
                   "summon")  # 0＝不用捏住展開


def test_disabled_does_nothing():
    nav = Navigator(NavConfig(enabled=False))
    assert not feed(nav, script(ready() + [(0.2, (3, 3), None, True), (1.0, (3, 3), (3, 5), True), (0.2, (3, 5), None, False)]))
    assert not nav.busy("right", 5.0)


# ---------------------------------------------------------------- 食指模式

def test_pointer_mode_maps_the_fingertip_height_onto_the_list():
    nav = Navigator(NavConfig(pointer=True))
    frames = []
    for i in range(45):
        t = i / FPS
        y = 0.2 + 0.6 * min(1.0, i / 40)
        frames.append((t, {"right": smp(0.6, y, False, pointing=True, closing=False)}))
    evs = feed(nav, frames)
    pts = [e.data["y"] for e in ops(evs, "point")]
    assert pts and pts[0] < 0.2 and pts[-1] == 1.0
    assert pts == sorted(pts)
    assert nav.busy("right", frames[-1][0])  # 指著的時候這隻手的手勢不觸發（例如綁了「食指」）
    # 沒開食指模式：不送位置
    assert not ops(feed(Navigator(), frames), "point")


def test_pointer_mode_pinch_rewinds_then_clicks():
    nav = Navigator(NavConfig(pointer=True))
    frames = []
    t = 0.0
    for i in range(30):  # 指在 0.5 那裡
        frames.append((t, {"right": smp(0.6, 0.5, False, pointing=True, closing=False)}))
        t += 1 / FPS
    for i in range(4):  # 食指往大拇指彎：指尖往下掉（手指還算「指著」，正在靠近大拇指）
        frames.append((t, {"right": smp(0.6, 0.5 + 0.03 * (i + 1), False, pointing=True, closing=i >= 2)}))
        t += 1 / FPS
    for i in range(6):  # 捏住
        frames.append((t, {"right": smp(0.6, 0.62, True)}))
        t += 1 / FPS
    for i in range(3):
        frames.append((t, {"right": smp(0.6, 0.62, False, closing=False)}))
        t += 1 / FPS
    evs = feed(nav, frames)
    pts = ops(evs, "point")
    assert pts[-1].data.get("rewind") and abs(pts[-1].data["y"] - 0.5) < 0.02  # 捏的那一下被拖走的位置退回去
    assert [e.data["how"] for e in ops(evs, "activate")] == ["tap"]


def test_pointer_mode_respects_the_hand_setting():
    frames = [(i / FPS, {"left": smp(0.3, 0.5, False, pointing=True, closing=False)}) for i in range(20)]
    assert not feed(Navigator(NavConfig(pointer=True, hand="right")), frames)
    assert feed(Navigator(NavConfig(pointer=True, hand="left")), frames)


# ---------------------------------------------------------------- 從 HandTracker 來的樣子

def _point_frame(cx=0.5, cy=0.5, size=0.15) -> HandFrame:
    fist = hand(cx, cy, size, pose="fist")
    opened = hand(cx, cy, size, pose="open")
    pts = list(fist.points)
    pts[5:9] = opened.points[5:9]  # 只有食指伸直
    return HandFrame(tuple(pts), aspect=fist.aspect)


def test_samples_come_from_the_tracker_and_tell_pinch_point_and_pose():
    tr = HandTracker()
    for i in range(10):
        tr.update(i / FPS, [hand(0.5, 0.5, pose="pinch", handedness="right")])
    s = samples_from(tr)["right"]
    assert s.pinching and s.closing and not s.pointing
    assert abs(s.palm - 0.15) < 0.02
    o = sample(hand(0.5, 0.5, pose="open"), False)
    assert not o.closing and not o.pointing and not o.two_up
    p = sample(_point_frame(), False)
    assert p.pointing and not p.closing
    assert 0 < p.tip[0] < 1 and 0 < p.tip[1] < 1


def test_the_web_gets_plain_json():
    nav = Navigator()
    evs = feed(nav, script(ready() + [(0.2, (3, 3), None, True), (0.2, (3, 3), None, False)]))
    pub = [e.public() for e in evs]
    assert all(p["type"] == "nav" and p["hand"] == "right" for p in pub)
    assert [p["op"] for p in pub] == ["start", "activate", "end"]


# ---------------------------------------------------------------- 讓給手勢庫、被中斷

def test_a_still_pinch_yields_to_a_bound_pose_but_a_moving_one_does_not():
    nav = Navigator(NavConfig(acceleration="off"))
    frames = script(ready() + [(0.5, (3, 3), None, True)])
    feed(nav, frames)
    assert nav.yields("right") and not nav.yields("left")
    t = frames[-1][0]
    end = nav.abort(t, "gesture")
    assert [(e.op, e.data["reason"]) for e in end] == [("end", "gesture")]
    more = feed(nav, script([(0.5, (3, 3), None, True), (0.2, (3, 3), None, False)], t0=t + 1 / FPS))
    assert not more  # 還捏著的那一次不會又變成新的一次；放開也不進入
    nav2 = Navigator(NavConfig(acceleration="off"))
    feed(nav2, script(ready() + [(0.2, (3, 3), None, True), (0.6, (3, 3), (3, 4), True)]))
    assert not nav2.yields("right")  # 已經選過了：手勢庫讓它（那隻手的手勢不觸發）
    assert nav2.abort(5.0, "off") and nav2.abort(5.0, "off") == []
