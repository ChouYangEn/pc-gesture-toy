"""用手操作工具列（gestures/navigator.py）：捏住上下選、快速捏一下進入、左右換頁、加速、放開什麼都不做、食指模式。

軌跡是合成的（手掌大小 0.15 個畫面高度、每秒 30 格）。規矩照 test_detector.py：每條規則都有「該做」與「不該做」。
"""

from __future__ import annotations

from gesture_toy.gestures.navigator import (
    HandSample, NavConfig, Navigator, accel_gain, is_snap, sample, samples_from,
)
from gesture_toy.gestures.hands import HandTracker
from gesture_toy.gestures.landmarks import HandFrame
from gesture_toy.gestures.presence import EDGE_EXIT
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
    assert not ops(evs, "activate")  # 選完放開：只是結束，焦點留在那裡（進入要另外快速捏一下）
    assert evs[-1].op == "end" and evs[-1].data["reason"] == "move"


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


# ---------------------------------------------------------------- 快速捏一下＝進入；放開本身什麼都不做

def snap_frames(dur=0.2, a=(3, 3), b=None, settle=0.5):
    """手先停在畫面裡 → 捏 ``dur`` 秒（從 a 到 b）→ 放開。"""
    return script(ready(*a, dur=settle) + [(dur, a, b, True), (0.2, b or a, None, False)])


def test_is_snap_is_quick_still_and_settled():
    c = NavConfig()
    assert (c.tap_max, c.tap_move) == (0.4, 0.25)
    assert is_snap(c, 0.2, 0.0) and is_snap(c, 0.4, 0.24, settled=0.3)
    assert not is_snap(c, 0.41, 0.0)          # 捏住一陣子了
    assert not is_snap(c, 0.2, 0.25)          # 捏著動了
    assert not is_snap(c, 0.2, 0.0, settled=0.1)  # 手剛伸進畫面
    assert is_snap(NavConfig(tap_max=0.6, tap_move=0.4), 0.55, 0.3)  # 設定檔可以放寬


def test_quick_still_snap_enters():
    evs = feed(Navigator(), snap_frames(0.2))
    act = ops(evs, "activate")
    assert len(act) == 1 and act[0].data["how"] == "snap"
    assert not ops(evs, "move") and ops(evs, "end")[0].data["reason"] == "done"


def test_a_slower_but_still_quick_snap_enters():
    assert ops(feed(Navigator(), snap_frames(0.35)), "activate")  # 0.35 秒：還在 tap_max（0.4）裡


def test_snap_with_small_jitter_under_tap_move_enters():
    import random

    for seed in range(5):
        rng = random.Random(seed)
        nav = Navigator()
        frames = script(ready())
        t = frames[-1][0]
        for _ in range(7):  # 0.23 秒，手抖 ±0.08 個手掌
            t += 1 / FPS
            frames.append((t, {"right": smp((3 + rng.uniform(-0.08, 0.08)) * PALM, (3 + rng.uniform(-0.08, 0.08)) * PALM, True)}))
        frames.append((t + 1 / FPS, {"right": smp(3 * PALM, 3 * PALM, False)}))
        assert len(ops(feed(nav, frames), "activate")) == 1, seed


def test_snap_that_moves_more_than_tap_move_is_a_move_not_an_entry():
    for b in ((3, 3.32), (3, 2.68), (3.32, 3), (2.7, 3.15)):  # 0.3 個手掌：還不到一格（0.35）也不到換頁
        evs = feed(Navigator(), snap_frames(0.25, b=b))
        assert not ops(evs, "move") and not ops(evs, "page"), b
        assert not ops(evs, "activate"), b
        assert ops(evs, "end")[0].data["reason"] == "drag", b
    # 捏著調一下位置就放開（再快、再短都一樣）：從來不進入。量的是原始的手掌中心，濾波的延遲不會把它吃掉
    for dur in (0.12, 0.25, 0.38):
        for dist in (0.27, 0.5, 0.8):
            for dx, dy in ((0, 1), (0, -1), (1, 0), (-1, 0), (0.7, 0.7)):
                b = (3 + dx * dist, 3 + dy * dist)
                assert not ops(feed(Navigator(), snap_frames(dur, b=b)), "activate"), (dur, dist, dx, dy)


def test_releasing_after_holding_longer_than_tap_max_does_nothing():
    for held in (0.5, 1.2, 3.3):
        evs = feed(Navigator(), snap_frames(held))
        assert not ops(evs, "activate"), held
        assert not ops(evs, "cancel")  # 沒有「取消」了：放開本來就什麼都不做
        assert ops(evs, "end")[0].data["reason"] == "held", held


def test_releasing_after_moving_does_nothing_even_when_moved_back():
    nav = Navigator(NavConfig(acceleration="off"))
    # 往下選一格、又回到原處：一樣不進入（選過就是在選，不是快速捏一下）
    evs = feed(nav, script(ready() + [(0.5, (3, 3), (3, 4), True), (0.5, (3, 4), (3, 3), True), (0.1, (3, 3), None, False)]))
    assert [e.data["delta"] for e in ops(evs, "move")] == [1, -1] and not ops(evs, "activate")
    assert ops(evs, "end")[0].data["reason"] == "move"


def test_pinch_as_the_hand_enters_the_frame_is_not_a_click():
    # 帶著捏進畫面：那一次完全不算（要先放開，presence 11.9 第 1 條），放開之後馬上捏也還沒穩（settle）
    nav = Navigator()
    evs = feed(nav, script([(0.3, None, None, False), (0.2, (3, 3), None, True), (0.2, (3, 3), None, False)]))
    assert not evs and not nav.session
    evs = feed(Navigator(), script([(0.3, None, None, False), (0.05, (3, 3), None, False), (0.2, (3, 3), None, True),
                                    (0.2, (3, 3), None, False)]))
    assert not ops(evs, "activate")
    assert ops(evs, "end")[0].data["reason"] == "settle"
    # 一樣的捏，手已經在畫面裡一下了：進入
    assert ops(feed(Navigator(), script([(0.4, (3, 3), None, False), (0.2, (3, 3), None, True), (0.2, (3, 3), None, False)])),
               "activate")


def test_a_one_frame_pinch_is_ignored():
    nav = Navigator()
    evs = feed(nav, script(ready() + [(1 / FPS, (3, 3), None, True), (0.2, (3, 3), None, False)]))
    assert not evs


def test_snap_after_a_long_hold_works_again():
    nav = Navigator()
    frames = snap_frames(1.2)
    evs = feed(nav, frames)
    assert not ops(evs, "activate")
    evs = feed(nav, script([(0.5, (3, 3), None, False), (0.2, (3, 3), None, True), (0.2, (3, 3), None, False)],
                           t0=frames[-1][0] + 1 / FPS))
    assert len(ops(evs, "activate")) == 1  # 想好了再快速捏一下：進入


def test_losing_the_hand_while_pinching_never_enters():
    # 選到一半跟丟：先留著 DRAG_GRACE 秒（追蹤閃了還可以接著選），超過才結束（不進入）
    nav = Navigator(NavConfig(acceleration="off"))
    frames = script(ready() + [(0.2, (3, 3), None, True), (0.6, (3, 3), (3, 4.2), True), (0.5, None, None, False)])
    evs = feed(nav, frames)
    assert moves(evs) >= 2 and not ops(evs, "end") and nav.session is not None  # 0.5 秒：還在等它回來
    evs += feed(nav, script([(0.7, None, None, False)], t0=frames[-1][0] + 1 / FPS))
    assert not ops(evs, "activate")
    assert ops(evs, "end")[0].data["reason"] == "lost"


def test_a_dropped_frame_does_not_end_the_pinch():
    nav = Navigator(NavConfig(acceleration="off"))
    frames = script(ready() + [(0.2, (3, 3), None, True), (0.1, None, None, False), (0.4, (3, 3), (3, 4.0), True),
                               (0.3, (3, 4.0), None, True), (0.1, (3, 4.0), None, False)])
    evs = feed(nav, frames)
    assert len(ops(evs, "start")) == 1 and ops(evs, "end")[0].data["reason"] == "move"
    assert moves(evs) == 2 and not ops(evs, "activate")
    # 快速捏一下的中間掉一格：照樣是快速捏一下
    evs = feed(Navigator(), script(ready() + [(0.1, (3, 3), None, True), (1 / FPS, None, None, False),
                                              (0.1, (3, 3), None, True), (0.1, (3, 3), None, False)]))
    assert len(ops(evs, "activate")) == 1


# ---------------------------------------------------------------- 左右：換頁

def test_pinch_and_move_left_goes_in_and_right_goes_back_out():
    nav = Navigator()
    evs = feed(nav, script(ready() + [(0.2, (3, 3), None, True), (0.4, (3, 3), (1.8, 3.05), True), (0.2, (1.8, 3.05), None, True),
                                       (0.2, (1.8, 3.05), None, False)]))
    assert [e.data["dir"] for e in ops(evs, "page")] == ["in"]  # 往左＝往裡面一頁（跟 ← 一樣）
    assert not ops(evs, "move")
    assert not ops(evs, "activate")  # 換頁之後放開：只是結束
    assert ops(evs, "end")[0].data["reason"] == "page"
    evs = feed(nav, script(ready(1.8, 3.05) + [(0.2, (1.8, 3), None, True), (0.4, (1.8, 3), (3.0, 3), True), (0.2, (3, 3), None, False)],
                           t0=10))
    assert [e.data["dir"] for e in ops(evs, "page")] == ["out"]  # 往右＝退回（跟 → Esc 一樣）


def test_two_pages_in_one_pinch_then_select_then_snap_to_enter():
    nav = Navigator(NavConfig(acceleration="off"))
    frames = script(ready(5, 3) + [(0.2, (5, 3), None, True), (0.3, (5, 3), (3.9, 3), True), (0.3, (3.9, 3), (2.8, 3), True),
                                   (0.6, (2.8, 3), (2.8, 3.8), True), (0.3, (2.8, 3.8), None, True), (0.1, (2.8, 3.8), None, False)])
    evs = feed(nav, frames)
    assert [e.data["dir"] for e in ops(evs, "page")] == ["in", "in"]
    assert moves(evs) == 2
    assert not ops(evs, "activate")  # 換頁、選好之後放開：焦點留在那裡
    evs = feed(nav, script([(0.5, (2.8, 3.8), None, False), (0.2, (2.8, 3.8), None, True), (0.2, (2.8, 3.8), None, False)],
                           t0=frames[-1][0] + 1 / FPS))
    assert [e.op for e in evs] == ["start", "activate", "end"]  # 再快速捏一下：進入


def test_paging_then_releasing_quickly_still_does_not_enter():
    # 往左一撥就馬上放開：那一下是換頁，不是快速捏一下
    evs = feed(Navigator(), script(ready() + [(0.4, (3, 3), (1.2, 3), True), (0.1, (1.2, 3), None, False)]))
    assert [e.data["dir"] for e in ops(evs, "page")] == ["in"]
    assert not ops(evs, "activate") and ops(evs, "end")[0].data["reason"] == "page"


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
    assert ops(evs, "end")[0].data["reason"] == "summoned"
    # 展開之後馬上變成看得到的：同一次捏放開還是什麼都不做（不會順手進入）
    nav = Navigator()
    frames = script(ready() + [(0.9, (3, 3), None, True)])
    evs = feed(nav, frames, visible=False)
    assert len(ops(evs, "summon")) == 1
    evs = feed(nav, script([(0.1, (3, 3), None, True), (0.2, (3, 3), None, False)], t0=frames[-1][0] + 1 / FPS))
    assert [e.op for e in evs] == ["end"] and evs[0].data["reason"] == "summoned"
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
    assert [e.data["how"] for e in ops(evs, "activate")] == ["snap"]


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


# ---------------------------------------------------------------- 跟丟（presence 的拖曳寬限，v040-experience.md 4.3「同一套給用手選」）

def test_a_blip_mid_select_continues_the_same_pinch_without_jumping():
    """選到一半跟丟 0.6 秒、在差不多的地方（不到 1.5 個手掌）捏著回來：同一次捏、焦點不動、接著選；回來的位置差不會變成格數。"""
    nav = Navigator(NavConfig(acceleration="off"))
    frames = script(ready() + [(0.3, (3, 3), None, True), (1.0, (3, 3), (3, 4.0), True), (0.6, None, None, False),
                               (0.1, (3.3, 4.3), None, True), (0.6, (3.3, 4.3), (3.3, 4.8), True),
                               (0.3, (3.3, 4.8), None, True), (0.1, (3.3, 4.8), None, False)])
    evs = feed(nav, frames)
    assert len(ops(evs, "start")) == 1 and len(ops(evs, "end")) == 1
    assert moves(evs) == 4  # 1.0＋0.5 個手掌＝4 格；回來時差的那 0.3 個手掌不算
    assert not ops(evs, "activate") and ops(evs, "end")[0].data["reason"] == "move"


def test_coming_back_open_after_a_long_gap_ends_without_entering():
    nav = Navigator()
    evs = feed(nav, script(ready() + [(0.15, (3, 3), None, True), (0.5, None, None, False), (0.2, (3, 3), None, False)]))
    assert not ops(evs, "activate") and ops(evs, "end")[0].data["reason"] == "lost"


def test_a_snap_with_a_long_blip_in_the_middle_does_not_enter():
    nav = Navigator()
    evs = feed(nav, script(ready() + [(0.15, (3, 3), None, True), (0.4, None, None, False), (0.05, (3, 3), None, True),
                                       (0.2, (3, 3), None, False)]))
    assert not ops(evs, "activate")  # 跟丟過的那一次捏：放開不進入


def test_coming_back_far_away_ends_the_pinch_and_must_be_released():
    nav = Navigator(NavConfig(acceleration="off"))
    frames = script(ready() + [(0.3, (3, 3), None, True), (0.6, (3, 3), (3, 3.8), True), (0.3, (3, 3.8), None, True),
                               (0.4, None, None, False), (0.5, (6, 3.8), (6, 4.8), True)])
    evs = feed(nav, frames)
    assert len(ops(evs, "start")) == 1 and ops(evs, "end")[0].data["reason"] == "move"
    assert moves(evs) == 2 and nav.session is None  # 回來那隻手（可能是另一隻）不接著選、也不是新的一次（要先放開）
    evs = feed(nav, script([(0.1, (6, 4.8), None, False), (0.5, (6, 4.8), None, False), (0.3, (6, 4.8), None, True)],
                           t0=frames[-1][0] + 1 / FPS))
    assert ops(evs, "start")  # 放開再捏：新的一次


def edge_smp(x: float, pinching: bool) -> HandSample:
    """手掌中心在畫面右邊（正規化 x）。"""
    return HandSample(pinching=pinching, closing=pinching, point=(x * 4 / 3, 0.5), palm=PALM, tip=(x, 0.45),
                      center=(x, 0.5), palm_at=(x * 4 / 3, 0.5))


def test_a_pinch_that_leaves_through_the_edge_ends_after_edge_exit():
    nav = Navigator(NavConfig(acceleration="off"))
    t, evs = 0.0, []
    for i in range(20):  # 停一下
        evs += nav.update(t, {"right": edge_smp(0.7, False)})
        t += 1 / FPS
    for i in range(10):  # 捏住
        evs += nav.update(t, {"right": edge_smp(0.7, True)})
        t += 1 / FPS
    for i in range(8):   # 捏著往右邊走出去
        evs += nav.update(t, {"right": edge_smp(0.7 + 0.03 * (i + 1), True)})
        t += 1 / FPS
    gone = t
    while not ops(evs, "end") and t < gone + 2:
        evs += nav.update(t, {})
        t += 1 / FPS
    assert ops(evs, "end") and t - gone <= EDGE_EXIT + 0.1  # 從邊緣出去：不用等 DRAG_GRACE


def test_a_paused_hand_ends_the_pinch_at_once_and_cannot_start_one():
    from dataclasses import replace
    nav = Navigator(NavConfig(acceleration="off"))
    frames = script(ready() + [(0.3, (3, 3), None, True), (0.6, (3, 3), (3, 3.8), True)])
    evs = feed(nav, frames)
    t = frames[-1][0] + 1 / FPS
    evs += nav.update(t, {"right": replace(smp(3 * PALM, 3.8 * PALM, False), paused="fist")})
    assert ops(evs, "end")[-1].data["reason"] == "fist" and not ops(evs, "activate")
    later = nav.update(t + 0.5, {"right": replace(smp(3 * PALM, 3.8 * PALM, True), paused="fist")})
    assert not later and nav.session is None


def test_a_settled_pinch_survives_a_blip_in_the_gate_too():
    from gesture_toy.gestures.navgate import PinchGate
    gate = PinchGate()
    palms = {"right": ((0.6, 0.5), PALM)}
    s = smp(0.6, 0.5, True)
    for i in range(10):
        gate.update(i / FPS, {"right": s}, palms)
    assert gate.settled("right")
    for i in range(10, 28):  # 0.6 秒不見（比 LOST_GRACE 久、比 DRAG_GRACE 短）
        gate.update(i / FPS, {}, {})
    out = gate.update(28 / FPS, {"right": s}, palms)
    assert out["right"].pinching and gate.settled("right")  # 同一次捏，不用重新過試用期
