"""兩隻手、捏、指標、雙手張開、左右手的判斷（mirror）、沒滑成的原因。全部用合成的手。

規矩照 test_detector.py：每個新規則都有一個「該觸發」和一個「不該觸發」的序列。
"""

from __future__ import annotations

import math

from gesture_toy.gestures.detector import DetectorConfig, GestureDetector
from gesture_toy.gestures.hands import HandTracker, assign
from gesture_toy.gestures.landmarks import HandFrame, handedness_label
from gesture_toy.gestures.synthetic import frames, frames2, hand


def feed(tr, seq):
    out = []
    for t, hs in seq:
        out += tr.update(t, hs)
    return out


def kinds(evs, kind):
    return [e for e in evs if e.kind == kind]


# ---------------------------------------------------------------- 左右手

def test_handedness_respects_mirror():
    # 翻過（自拍視角）的畫面裡你的右手看起來是左手：MediaPipe 說 Left＝你的右手（2026-12-23 擁有者實機截圖）
    assert handedness_label("Left", mirror=True) == "right" and handedness_label("Right", mirror=True) == "left"
    assert handedness_label("Left", mirror=False) == "left" and handedness_label("Right", mirror=False) == "right"
    # [camera] swap_hands：驅動自己先鏡像過的鏡頭，再對調一次
    assert handedness_label("Left", mirror=True, swap=True) == "left"
    assert handedness_label("Left", mirror=False, swap=True) == "right"
    assert handedness_label("", True) == "" and handedness_label("Unknown", False) == ""


def test_assign_uses_labels_then_position():
    l, r = hand(0.3, 0.5, handedness="left"), hand(0.7, 0.5, handedness="right")
    assert assign([r, l]) == {"left": l, "right": r}
    a, b = HandFrame(l.points), HandFrame(r.points)  # 沒有 handedness：照位置
    assert assign([b, a], mirror=True) == {"left": a, "right": b}
    assert assign([b, a], mirror=False) == {"left": b, "right": a}
    same = [HandFrame(l.points, handedness="right"), r]  # 兩隻都說是右手：也照位置
    assert assign(same, mirror=True)["left"].points == l.points
    assert assign([HandFrame(r.points)]) == {"right": HandFrame(r.points)}  # 一隻不知道的手：當右手
    assert assign([]) == {}


# ---------------------------------------------------------------- 每隻手各自滑動

def test_each_hand_swipes_on_its_own_and_events_say_which():
    seq = frames2([
        (1.0, {"left": ((0.3, 0.5), None, "open"), "right": ((0.75, 0.6), None, "fist")}),
        (0.2, {"left": ((0.3, 0.5), (0.3, 0.12), "open"), "right": ((0.75, 0.6), None, "fist")}),
        (0.4, {"right": ((0.75, 0.6), None, "fist")}),
    ])
    evs = feed(HandTracker(), seq)
    g = kinds(evs, "gesture")
    assert [(e.gesture, e.data["hand"]) for e in g] == [("swipe_up", "left")]
    assert all(e.data["hand"] in ("left", "right") for e in evs if e.kind in ("armed", "arming"))


def test_right_hand_swipe_left_is_reported_as_right():
    seq = frames2([(1.0, {"right": ((0.7, 0.5), None, "open")}), (0.2, {"right": ((0.7, 0.5), (0.2, 0.5), "open")})])
    g = kinds(feed(HandTracker(), seq), "gesture")
    assert [(e.gesture, e.data["hand"]) for e in g] == [("swipe_left", "right")]


# ---------------------------------------------------------------- 雙手張開停住

def test_both_palms_held_fires_once_until_released():
    hold = {"left": ((0.3, 0.5), None, "open"), "right": ((0.7, 0.5), None, "open")}
    seq = frames2([(1.4, hold)])
    tr = HandTracker()
    evs = feed(tr, seq)
    both = [e for e in kinds(evs, "gesture") if e.gesture == "both_palms"]
    assert len(both) == 1 and both[0].data["hand"] == "both"
    assert not [e for e in kinds(evs, "gesture") if e.gesture != "both_palms"]  # 不會接著變成滑動
    more = feed(tr, frames2([(2.0, hold)], t0=seq[-1][0] + 1 / 30))
    assert not [e for e in kinds(more, "gesture") if e.gesture == "both_palms"]  # 一直舉著：不會再來
    t = seq[-1][0] + 2.1
    feed(tr, frames2([(0.4, {})], t0=t))  # 放下
    again = feed(tr, frames2([(1.4, hold)], t0=t + 0.5))
    assert len([e for e in kinds(again, "gesture") if e.gesture == "both_palms"]) == 1


def test_one_palm_or_moving_hands_is_not_both_palms():
    one = frames2([(2.0, {"left": ((0.3, 0.5), None, "open"), "right": ((0.7, 0.5), None, "fist")})])
    assert not [e for e in kinds(feed(HandTracker(), one), "gesture") if e.gesture == "both_palms"]
    waving = frames2([(0.5, {"left": ((0.2, 0.5), (0.4, 0.5), "open"), "right": ((0.8, 0.5), (0.6, 0.5), "open")}),
                      (0.5, {"left": ((0.4, 0.5), (0.2, 0.5), "open"), "right": ((0.6, 0.5), (0.8, 0.5), "open")})] * 2)
    assert not [e for e in kinds(feed(HandTracker(), waving), "gesture") if e.gesture == "both_palms"]


# ---------------------------------------------------------------- 捏與指標

def test_pinch_starts_and_ends_with_hysteresis():
    seq = frames2([(0.3, {"right": ((0.6, 0.5), None, "open")}), (0.3, {"right": ((0.6, 0.5), None, "pinch")}),
                   (0.3, {"right": ((0.6, 0.5), None, "open")})])
    evs = feed(HandTracker(), seq)
    assert [e.kind for e in evs if e.kind.startswith("pinch")] == ["pinch_start", "pinch_end"]
    assert kinds(evs, "pinch_start")[0].data["hand"] == "right"


def test_pinch_end_measures_how_long_how_far_and_how_settled():
    """手勢盒的「快速捏一下」（runtime 拿這三個數字問 navigator.is_snap）：捏了幾秒、手掌中心動了幾個手掌、捏之前在畫面裡幾秒。"""
    end = lambda seq: kinds(feed(HandTracker(), seq), "pinch_end")[0].data  # noqa: E731
    quick = end(frames2([(0.6, {"right": ((0.6, 0.5), None, "open")}), (0.2, {"right": ((0.6, 0.5), None, "pinch")}),
                         (0.2, {"right": ((0.6, 0.5), None, "open")})]))
    assert 0.08 < quick["held"] < 0.25 and quick["moved"] < 0.05 and quick["settled"] > 0.5
    held = end(frames2([(0.6, {"right": ((0.6, 0.5), None, "open")}), (1.0, {"right": ((0.6, 0.5), None, "pinch")}),
                        (0.2, {"right": ((0.6, 0.5), None, "open")})]))
    assert held["held"] > 0.8 and held["moved"] < 0.05
    dragged = end(frames2([(0.6, {"right": ((0.6, 0.5), None, "open")}), (0.4, {"right": ((0.6, 0.5), (0.6, 0.6), "pinch")}),
                           (0.2, {"right": ((0.6, 0.6), None, "open")})]))
    assert dragged["moved"] > 0.4  # 0.1 個畫面高度 ÷ 0.15 的手掌（捏到才開始量）
    entering = end(frames2([(0.1, {"right": ((0.6, 0.5), None, "open")}), (0.2, {"right": ((0.6, 0.5), None, "pinch")}),
                            (0.2, {"right": ((0.6, 0.5), None, "open")})], t0=5))
    assert entering["settled"] < 0.3
    # 掉一兩格不算離開畫面（跟工具列一樣的 lost_grace）
    gap = frames2([(0.6, {"right": ((0.6, 0.5), None, "open")}), (0.1, {}), (0.2, {"right": ((0.6, 0.5), None, "pinch")}),
                   (0.2, {"right": ((0.6, 0.5), None, "open")})])
    assert end(gap)["settled"] > 0.6


def _with_pinch(ratio: float) -> HandFrame:
    """一隻張開的右手，拇指尖放在離食指尖剛好 ratio 個手掌的地方。"""
    h = hand(0.5, 0.5, handedness="right")
    pts = list(h.points)
    ix, iy = pts[8]
    pts[4] = (ix + ratio * h.palm_size / h.aspect, iy)
    return HandFrame(tuple(pts), h.aspect, "right")


def test_pinch_ratio_between_the_thresholds_does_not_flicker():
    tr = HandTracker(DetectorConfig(pinch_on=0.35, pinch_off=0.55))
    # 捏住一陣子（超過 LOOSEN_WITHIN：快捏快放的「鬆開就算放開」不適用）再在兩個門檻中間晃
    plan = [1.2] * 3 + [0.1] * 20 + [0.45] * 6 + [0.25] * 4 + [0.45] * 6 + [0.9] * 4 + [0.45] * 6
    got = []
    for i, r in enumerate(plan):
        got += [e.kind for e in tr.update(i / 30, [_with_pinch(r)]) if e.kind.startswith("pinch")]
    assert got == ["pinch_start", "pinch_end"]  # 在兩個門檻中間晃：不會一直開開關關


def test_lost_hand_ends_a_pinch():
    seq = frames2([(0.3, {"right": ((0.6, 0.5), None, "pinch")}), (0.2, {})])
    evs = feed(HandTracker(), seq)
    assert [e.kind for e in evs if e.kind.startswith("pinch")] == ["pinch_start", "pinch_end"]
    assert kinds(evs, "pinch_end")[0].data["reason"] == "lost"


def test_pointer_follows_the_index_tip_smoothly_and_freezes_while_pinching():
    tr = HandTracker(DetectorConfig(pointer_smoothing=0.5))
    tr.update(0, [hand(0.3, 0.5, handedness="right")])
    p0 = tr.hands["right"].pointer
    tr.update(1 / 30, [hand(0.6, 0.5, handedness="right")])
    p1 = tr.hands["right"].pointer
    tip = hand(0.6, 0.5, handedness="right").index_tip
    assert p0[0] < p1[0] < tip[0]  # 往那邊走，但平滑過（還沒到）
    for i in range(10):
        tr.update((2 + i) / 30, [hand(0.6, 0.5, handedness="right")])
    settled = tr.hands["right"].pointer
    for i in range(3):  # 捏下去（平滑過的距離要幾格才會低於門檻）
        tr.update(0.5 + i / 30, [hand(0.62, 0.52, pose="pinch", handedness="right")])
        assert tr.hands["right"].pointer == settled  # 捏的那幾格指標不動
    info = tr.hand_info()
    assert info[0]["hand"] == "right" and info[0]["pinch"] is True and len(info[0]["points"]) == 21
    assert set(info[0]) == {"hand", "points", "pointer", "pinch", "open"}  # 只有座標，沒有影像


# ---------------------------------------------------------------- 沒滑成的原因（練習場的提示）

def _armed_then(moves):
    # 滑完停一下再離開：這一筆照「完整的一筆」判（手在半路就消失的是模糊／滑出畫面，另外測）
    end = moves[-1][2] or moves[-1][1]
    seq = frames([(1.0, (0.5, 0.5), None, "open")] + moves + [(0.3, end, None, "open"), (3.0, None, None, "open")])
    d = GestureDetector()
    evs = []
    for t, h in seq:
        evs += d.update(t, h)
    return [e for e in evs if e.kind in ("miss", "gesture")]


def test_slow_swipe_is_reported_as_too_slow():
    got = _armed_then([(1.4, (0.5, 0.5), (0.5, 0.15), "open")])  # 距離夠，但慢慢地
    assert [(e.kind, e.reason) for e in got] == [("miss", "too_slow")]
    assert got[0].data["distance"] >= 1.0 and got[0].data["seconds"] > got[0].data["limit"]


def test_short_and_diagonal_swipes_are_reported():
    short = _armed_then([(0.2, (0.5, 0.5), (0.5 + 0.13 / (4 / 3), 0.5), "open")])  # 往右 0.87 個手掌
    assert [(e.kind, e.reason) for e in short] == [("miss", "too_short")]
    assert short[0].data["short_cm"] > 0 and short[0].data["direction"] == "right"
    assert [(e.kind, e.reason) for e in _armed_then([(0.2, (0.5, 0.5), (0.72, 0.28), "open")])] == [("miss", "diagonal")]


def test_holding_still_after_arming_is_not_a_miss():
    assert _armed_then([(1.0, (0.5, 0.5), None, "open")]) == []
    ok = _armed_then([(0.2, (0.5, 0.5), (0.5, 0.1), "open")])
    assert [(e.kind, e.gesture) for e in ok] == [("gesture", "swipe_up")]  # 真的滑成了：沒有 miss


# ---------------------------------------------------------------- 左右手說反、這一次捏不算（P1）

R, L = "right", "left"


def test_a_one_frame_handedness_flip_keeps_the_hand_and_is_counted():
    tr = HandTracker()
    for i in range(20):
        tr.update(i / 30.0, [hand(0.5, 0.5, 0.15, handedness=R)])
    for i in range(20, 23):
        side = L if i == 21 else R
        tr.update(i / 30.0, [hand(0.5, 0.5, 0.15, handedness=side)])
        assert list(tr.last) == [R]
    assert tr.flips(R, 23 / 30.0) == 1
    # 一直說是左手（真的換了）：FLIP_ACCEPT 秒之後換過去
    for i in range(23, 40):
        tr.update(i / 30.0, [hand(0.5, 0.5, 0.15, handedness=L)])
    assert list(tr.last) == [L]


def test_switching_hands_at_another_place_is_not_a_flip():
    tr = HandTracker()
    for i in range(10):
        tr.update(i / 30.0, [hand(0.7, 0.5, 0.15, handedness=R)])
    tr.update(10 / 30.0, [hand(0.3, 0.5, 0.15, handedness=L)])
    assert list(tr.last) == [L] and tr.flips(R, 1.0) == 0


def test_a_fast_moving_hand_keeps_its_name_whatever_mediapipe_says():
    """上下快速來回（最快每秒約 2 個畫面高度）、MediaPipe 每隔一格說反：一直是右手。
    說反的只在手快的時候（動態模糊；轉向那一下手停住、看得清楚）：不算「說反」——presence 不會因此說「看不清楚」擋掉。"""
    for fps in (30.0, 8.0):
        for fast_only in (False, True):
            tr = HandTracker()
            n = int(3 * fps)
            y0 = None
            for i in range(n):
                t = i / fps
                y = 0.5 + 0.25 * math.sin(t * 2 * math.pi * 1.2)
                fast = y0 is not None and abs(y - y0) * fps / 0.15 > 3.0  # 跟上一格比：每秒 3 個手掌以上
                y0 = y
                flip = i % 2 and (fast or not fast_only)
                tr.update(t, [hand(0.5, y, 0.15, handedness=L if flip else R)])
                assert list(tr.last) == [R], (fps, i)
            if fast_only:
                assert tr.flips(R, n / fps, window=10.0) == 0, fps


def test_two_hands_keep_their_names_when_mediapipe_swaps_both():
    tr = HandTracker()
    for i in range(10):
        tr.update(i / 30.0, [hand(0.3, 0.5, 0.15, handedness=L), hand(0.7, 0.5, 0.15, handedness=R)])
    for i in range(10, 14):  # 兩隻都說反、順序也換了
        tr.update(i / 30.0, [hand(0.7, 0.5, 0.15, handedness=L), hand(0.3, 0.5, 0.15, handedness=R)])
        assert tr.last[L].palm_center[0] < tr.last[R].palm_center[0]


def test_the_other_hand_after_a_dropout_does_not_inherit_the_name():
    """右手停著、放下（斷了 0.1 秒），左手在旁邊舉起來：左手（不是接走右手的名字；空中滑鼠的擁有權靠它）。
    同一隻右手斷了一下、回到原地，MediaPipe 這一格說成左手：還是右手。"""
    tr = HandTracker()
    for i in range(10):
        tr.update(i / 30.0, [hand(0.6, 0.5, 0.15, handedness=R)])
    for i in range(10, 13):
        tr.update(i / 30.0, [])
    tr.update(13 / 30.0, [hand(0.4, 0.5, 0.15, handedness=L)])
    assert list(tr.last) == [L]
    tr = HandTracker()
    for i in range(10):
        tr.update(i / 30.0, [hand(0.6, 0.5, 0.15, handedness=R)])
    tr.update(10 / 30.0, [])
    tr.update(11 / 30.0, [hand(0.61, 0.5, 0.15, handedness=L)])
    assert list(tr.last) == [R]


def test_veto_makes_the_release_not_a_snap():
    tr = HandTracker()
    evs = []
    seq = frames2([(0.6, {R: ((0.5, 0.5), None, "open")}), (0.15, {R: ((0.5, 0.5), None, "pinch")}),
                   (0.1, {R: ((0.5, 0.5), None, "open")})])
    for t, hs in seq:
        evs += tr.update(t, hs)
        if tr.hands[R].press is not None:
            tr.veto(R, "settling")
    end = [e for e in evs if e.kind == "pinch_end"][0]
    assert end.data["settled"] == 0.0 and end.data["veto"] == "settling"
    tr.veto(R, "x")  # 沒在捏：什麼都不做
    assert tr.hands[R].veto == ""


def test_a_quick_pinch_that_only_loosens_still_ends():
    """A7「lazy」：快捏快放、放開時手指只鬆到兩個門檻中間（比捏得最緊的時候張開 LOOSEN）＝放開；
    捏住久了（拖曳、選）照原本的 pinch_off，在門檻上抖也不算放開。"""
    from gesture_toy.gestures.hands import LOOSEN_WITHIN

    def run(ratios, dt=1 / 30.0):
        tr = HandTracker()
        evs = []
        for i in range(15):
            evs += tr.update(i * dt, [_with_pinch(0.9)])
        for j, r in enumerate(ratios):
            evs += tr.update((15 + j) * dt, [_with_pinch(r)])
        return [e.kind for e in evs if e.kind.startswith("pinch")]

    loosen = [0.15] * 5 + [0.5] * 6            # 捏 0.17 秒、鬆到 0.5（還沒到 pinch_off 0.55）
    assert run(loosen) == ["pinch_start", "pinch_end"]
    held = [0.15] * int(LOOSEN_WITHIN * 30 + 6) + [0.5] * 6  # 捏住久了：鬆到 0.5 不算放開
    assert run(held) == ["pinch_start"]
    jitter = [0.15, 0.3, 0.2, 0.33, 0.18, 0.32, 0.2, 0.3]  # 在門檻附近抖
    assert run(jitter) == ["pinch_start"]
