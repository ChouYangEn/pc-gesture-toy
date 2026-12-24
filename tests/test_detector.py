"""手勢狀態機：全部用合成的關鍵點序列，不需要鏡頭。"""

from __future__ import annotations

import random

import pytest

from gesture_toy.gestures.detector import DetectorConfig, GestureDetector
from gesture_toy.gestures.landmarks import HandFrame
from gesture_toy.gestures.synthetic import frames, hand

HOLD = (1.0, None, "open")  # 停住一秒（> arm_hold 0.5）


def run(seq, cfg: DetectorConfig | None = None, det: GestureDetector | None = None):
    det = det or GestureDetector(cfg)
    events = []
    for t, h in seq:
        events.extend(det.update(t, h))
    return det, events


def gestures(events):
    return [e.gesture for e in events if e.kind == "gesture"]


def kinds(events):
    return [e.kind for e in events]


def hold_then(start, end, dur=0.2, pose="open", **kw):
    """在 start 停住一秒，然後 dur 秒內移到 end，再停一下。"""
    return frames([(1.0, start, None, "open"), (dur, start, end, pose), (0.4, end, None, pose)], **kw)


# ---------------------------------------------------------------- 手的幾何

def test_open_palm_and_fist_are_told_apart():
    assert hand(0.5, 0.5).is_open_palm()
    assert not hand(0.5, 0.5, pose="fist").is_open_palm()


def test_open_palm_survives_rotation_and_scale():
    for angle in (-0.5, 0.0, 0.5):
        for size in (0.08, 0.15, 0.25):
            assert hand(0.5, 0.5, size, angle=angle).is_open_palm(), (angle, size)


def test_hand_frame_needs_21_points():
    with pytest.raises(ValueError):
        HandFrame(((0.0, 0.0),) * 20)


# ---------------------------------------------------------------- 武裝

def test_holding_open_palm_arms():
    det, ev = run(frames([(0.7, (0.5, 0.5), None, "open")]))
    assert kinds(ev) == ["arming", "armed"]
    armed = next(e for e in ev if e.kind == "armed")
    assert 0.49 <= armed.t <= 0.6
    assert det.state == "armed"


def test_fist_never_arms():
    det, ev = run(frames([(2.0, (0.5, 0.5), None, "fist")]))
    assert ev == []
    assert det.state == "idle"


def test_moving_open_palm_does_not_arm():
    # 張開手但一直在動（例如揮手打招呼）：每一格都重新計時，不會武裝
    seq = frames([(1.5, (0.2, 0.5), (0.8, 0.5), "open")])
    _, ev = run(seq)
    assert "armed" not in kinds(ev)


def test_closing_hand_cancels_arming():
    seq = frames([(0.3, (0.5, 0.5), None, "open"), (0.3, (0.5, 0.5), None, "fist")])
    det, ev = run(seq)
    assert kinds(ev) == ["arming", "cancel", "miss"]
    assert ev[-1].reason == "closed"  # 練習場的提示：手掌合起來了（停了 0.3 秒，還沒解鎖）
    assert det.state == "idle"


def test_a_quick_open_close_is_not_reported_as_closed():
    # 手張開一下下就握起來（不是在試著解鎖）：不報原因
    _, ev = run(frames([(0.1, (0.5, 0.5), None, "open"), (0.3, (0.5, 0.5), None, "fist")]))
    assert kinds(ev) == ["arming", "cancel"]


def test_jittery_hold_still_arms():
    seq = frames([(0.8, (0.5, 0.5), None, "open")], jitter=0.004)
    _, ev = run(seq)
    assert "armed" in kinds(ev)


WINDOW = DetectorConfig().arm_window


def test_arming_times_out():
    seq = frames([(0.6, (0.5, 0.5), None, "open"), (WINDOW + 0.2, None, None, "open")])
    det, ev = run(seq)
    assert kinds(ev) == ["arming", "armed", "disarmed"]
    assert ev[-1].reason == "timeout"
    assert det.state == "idle"


def test_swipe_after_arm_window_does_not_count():
    seq = frames([
        (0.6, (0.5, 0.5), None, "open"),     # 武裝
        (WINDOW + 0.3, None, None, "open"),  # 手放下、等到過期
        (0.2, (0.5, 0.7), (0.5, 0.2), "fist"),  # 握拳往上（不是張開的手，不會重新武裝）
    ])
    _, ev = run(seq)
    assert gestures(ev) == []


# ---------------------------------------------------------------- 滑動

def test_swipe_up_after_arming():
    _, ev = run(hold_then((0.5, 0.65), (0.5, 0.2)))
    assert gestures(ev) == ["swipe_up"]


def test_swipe_down_after_arming():
    _, ev = run(hold_then((0.5, 0.3), (0.5, 0.8)))
    assert gestures(ev) == ["swipe_down"]


@pytest.mark.parametrize("start,end,expected", [
    ((0.3, 0.5), (0.75, 0.5), "swipe_right"),
    ((0.7, 0.5), (0.25, 0.5), "swipe_left"),
])
def test_horizontal_swipes(start, end, expected):
    _, ev = run(hold_then(start, end))
    assert gestures(ev) == [expected]


def test_swipe_without_arming_is_ignored():
    seq = frames([(0.2, (0.3, 0.5), (0.8, 0.5), "open"), (0.3, (0.8, 0.5), None, "fist")])
    _, ev = run(seq)
    assert gestures(ev) == []


def test_slow_drift_after_arming_does_not_trigger():
    # 武裝後 1.8 秒內慢慢往右飄了半個畫面：總距離很長，但任何 0.45 秒內都不夠
    seq = frames([(1.0, (0.3, 0.5), None, "open"), (1.8, (0.3, 0.5), (0.8, 0.5), "open")])
    _, ev = run(seq)
    assert gestures(ev) == []


def test_jitter_while_armed_does_not_trigger():
    seq = frames([(2.4, (0.5, 0.5), None, "open")], jitter=0.006, seed=3)
    _, ev = run(seq)
    assert gestures(ev) == []


def test_diagonal_swipe_is_rejected():
    _, ev = run(hold_then((0.3, 0.7), (0.65, 0.35)))
    assert gestures(ev) == []


def test_short_flick_is_not_enough():
    # 只動了一個手掌的距離（< 1.6 個手掌）
    _, ev = run(hold_then((0.5, 0.5), (0.5 + 0.15 / (4 / 3), 0.5), dur=0.1))
    assert gestures(ev) == []


def test_swipe_is_scale_invariant():
    # 人坐得比較遠：手只有一半大、滑動距離也只有一半，照樣算
    seq = frames([(1.0, (0.4, 0.5), None, "open"), (0.2, (0.4, 0.5), (0.62, 0.5), "open"),
                  (0.3, (0.62, 0.5), None, "open")], size=0.075)
    _, ev = run(seq)
    assert gestures(ev) == ["swipe_right"]


# ---------------------------------------------------------------- 冷卻與去抖動

def test_one_swipe_fires_once():
    # 滑完繼續往同方向走一段：還是只算一次
    seq = frames([(1.0, (0.2, 0.5), None, "open"), (0.6, (0.2, 0.5), (0.9, 0.5), "open")])
    _, ev = run(seq)
    assert gestures(ev) == ["swipe_right"]


def test_return_stroke_is_ignored():
    # 右滑完把手收回來（左移）：沒有重新武裝，不算左滑
    seq = frames([
        (1.0, (0.3, 0.5), None, "open"),
        (0.2, (0.3, 0.5), (0.75, 0.5), "open"),
        (0.2, (0.75, 0.5), (0.3, 0.5), "open"),
        (0.2, (0.3, 0.5), None, "fist"),
    ])
    _, ev = run(seq)
    assert gestures(ev) == ["swipe_right"]


def test_cooldown_blocks_immediate_second_swipe():
    cfg = DetectorConfig(cooldown=0.8)
    seq = frames([
        (1.0, (0.3, 0.5), None, "open"),
        (0.15, (0.3, 0.5), (0.7, 0.5), "open"),
        (0.15, (0.7, 0.5), (0.3, 0.5), "open"),
        (0.15, (0.3, 0.5), (0.7, 0.5), "open"),
    ])
    det, ev = run(seq, cfg)
    assert gestures(ev) == ["swipe_right"]


def test_rearm_after_cooldown_allows_next_gesture():
    seq = hold_then((0.3, 0.5), (0.75, 0.5))
    t_end = seq[-1][0] + 1 / 30
    seq += frames([(1.0, (0.7, 0.5), None, "open"), (0.2, (0.7, 0.5), (0.25, 0.5), "open")], t0=t_end + 0.5)
    _, ev = run(seq)
    assert gestures(ev) == ["swipe_right", "swipe_left"]


def test_holding_still_during_the_cooldown_counts_toward_the_next_arm():
    """2026-12-23 擁有者：「要等好幾秒才能夠執行下一個動作」。觸發之後停著不動：冷卻（0.8 秒）一結束就武裝好，
    不是再等 0.5 秒（同一隻手連續兩下最快從 1.3 秒變 0.8 秒）。跟手勢庫（``ClutchMotions._prehold``）同一條規則。"""
    cfg = DetectorConfig(cooldown=0.8, arm_hold=0.5)
    seq = frames([(1.0, (0.3, 0.5), None, "open"), (0.15, (0.3, 0.5), (0.7, 0.5), "open"),
                  (1.2, (0.7, 0.5), None, "open")])
    det, ev = run(seq, cfg)
    fired = next(e.t for e in ev if e.kind == "gesture")
    armed = [e.t for e in ev if e.kind == "armed" and e.t > fired]
    assert armed and armed[0] - fired <= cfg.cooldown + 0.1, (fired, armed)
    # 冷卻中手在動（收手、還沒停）：從停住的那一刻才開始算
    seq = frames([(1.0, (0.3, 0.5), None, "open"), (0.15, (0.3, 0.5), (0.7, 0.5), "open"),
                  (0.7, (0.7, 0.5), (0.3, 0.5), "open"), (1.2, (0.3, 0.5), None, "open")])
    det, ev = run(seq, cfg)
    fired = next(e.t for e in ev if e.kind == "gesture")
    armed = [e.t for e in ev if e.kind == "armed" and e.t > fired]
    assert gestures(ev) == ["swipe_right"] and armed[0] - fired >= 0.15 + 0.7 + cfg.arm_hold - 0.1


# ---------------------------------------------------------------- 掉格、模糊、跳動

def test_dropped_frames_mid_swipe_still_count():
    seq = hold_then((0.5, 0.7), (0.5, 0.2), dur=0.25)
    # 滑動那一段每隔一格就丟掉（低畫質鏡頭常見）
    t_swipe = 1.0
    seq = [(t, None if (t_swipe <= t < t_swipe + 0.25 and i % 2) else h) for i, (t, h) in enumerate(seq)]
    _, ev = run(seq)
    assert gestures(ev) == ["swipe_up"]


def test_motion_blur_vanish_mid_swipe_counts():
    # 手在高速移動中消失（動態模糊）：已經走了一大半距離，就算數
    seq = frames([(1.0, (0.5, 0.75), None, "open"), (0.1, (0.5, 0.75), (0.5, 0.58), "open"),
                  (0.5, None, None, "open")])
    det, ev = run(seq)
    g = [e for e in ev if e.kind == "gesture"]
    assert [e.gesture for e in g] == ["swipe_up"]
    assert g[0].data["blur"] is True


def test_vanish_after_slow_motion_does_not_count():
    # 慢慢移動之後手離開畫面：速度不夠，不算
    seq = frames([(1.0, (0.5, 0.75), None, "open"), (0.6, (0.5, 0.75), (0.5, 0.58), "open"),
                  (0.5, None, None, "open")])
    _, ev = run(seq)
    assert gestures(ev) == []


def test_short_gap_during_hold_is_tolerated():
    seq = frames([(0.25, (0.5, 0.5), None, "open"), (0.1, None, None, "open"), (0.4, (0.5, 0.5), None, "open")])
    _, ev = run(seq)
    assert "armed" in kinds(ev)
    assert "cancel" not in kinds(ev)


def test_long_gap_during_hold_cancels():
    seq = frames([(0.3, (0.5, 0.5), None, "open"), (0.5, None, None, "open")])
    det, ev = run(seq)
    assert kinds(ev) == ["arming", "cancel"]
    assert ev[-1].reason == "lost"


def test_reentering_from_the_side_is_not_a_swipe():
    # 武裝後手離開畫面，再從另一邊出現：位置跳了很遠，但不是滑動
    seq = frames([
        (0.6, (0.3, 0.5), None, "open"),
        (0.4, None, None, "open"),
        (0.5, (0.8, 0.5), None, "fist"),
    ])
    _, ev = run(seq)
    assert gestures(ev) == []


def test_tracking_teleport_is_not_a_swipe():
    # 追蹤一格之內跳到另一隻手（畫面另一邊）：不能當成右滑
    seq = frames([(1.0, (0.2, 0.5), None, "open")])
    t = seq[-1][0] + 1 / 30
    seq += frames([(0.4, (0.85, 0.5), None, "fist")], t0=t)
    _, ev = run(seq)
    assert gestures(ev) == []


def test_random_noise_never_fires():
    # 隨機亂晃的握拳＋偶爾消失：不該有任何手勢
    rng = random.Random(42)
    seq = []
    t = 0.0
    x, y = 0.5, 0.5
    for _ in range(600):
        x = min(0.9, max(0.1, x + rng.uniform(-0.01, 0.01)))
        y = min(0.9, max(0.1, y + rng.uniform(-0.01, 0.01)))
        seq.append((t, None if rng.random() < 0.1 else hand(x, y, pose="fist")))
        t += 1 / 30
    _, ev = run(seq)
    assert gestures(ev) == []


# ---------------------------------------------------------------- 給 UI 的快照

def test_snapshot_reports_progress_and_remaining():
    det = GestureDetector()
    seq = frames([(0.3, (0.5, 0.5), None, "open")])
    for t, h in seq:
        det.update(t, h)
    snap = det.snapshot(seq[-1][0])
    assert snap["state"] == "arming"
    assert 0.4 < snap["progress"] < 0.7
    for t, h in frames([(0.4, (0.5, 0.5), None, "open")], t0=seq[-1][0] + 1 / 30):
        det.update(t, h)
    snap = det.snapshot(t)
    assert snap["state"] == "armed"
    assert 0 < snap["remaining"] <= WINDOW
    assert snap["hand"] is True
