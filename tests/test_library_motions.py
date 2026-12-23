"""手勢庫：單手動態手勢（武裝後滑動／推／拉、畫圈、揮手、V 手勢滑、捏住拖曳）。

每一個「該觸發」都配「不該觸發」：沒武裝、慢慢飄、斜的、抖、收手、手離開又回來、追蹤跳動、掉格與模糊。
"""

from __future__ import annotations

import math
import statistics

import pytest

from gesture_toy.gestures.detector import DetectorConfig
from gesture_toy.gestures.library import BY_ID, EngineConfig, Frame
from gesture_toy.gestures.library.synth import (ASPECT, Script, circle, drop_between, fired, morph, move, play,
                                                still, wave, zoom)

SC = 0.15 / ASPECT   # 一個手掌（size 0.15）在 x 方向的正規化座標
SWIPES = {"right": ((0.3, 0.5), (0.75, 0.5)), "left": ((0.7, 0.5), (0.25, 0.5)),
          "up": ((0.5, 0.72), (0.5, 0.25)), "down": ((0.5, 0.28), (0.5, 0.78))}


def armed_swipe(a, b, dur=0.2, pose="open_palm", seed=0, size=0.15, **kw) -> list[Frame]:
    return (Script(seed=seed).add(0.9, still("open_palm", a, size=size, **kw))
            .add(dur, move(pose, a, b, size=size, **kw)).add(0.4, still(pose, b, size=size, **kw)).build())


def only(ev, prefix="motion."):
    return [n for n in fired(ev) if n.startswith(prefix)]


# ---------------------------------------------------------------- 武裝後的滑動

def test_swipe_thresholds_match_the_old_detector():
    d = DetectorConfig()
    for g in ("motion.swipe_up", "motion.swipe_down", "motion.swipe_left", "motion.swipe_right"):
        p = BY_ID[g].params
        k = d.up_scale if g == "motion.swipe_up" else 1.0   # 往上的距離打折（前臂繞手肘轉）
        assert (p["distance"], p["min_distance"], p["time"], p["axis_ratio"], p["blur_ratio"]) == \
               (d.swipe_distance * k, d.min_swipe_distance * k, d.swipe_time, d.axis_ratio, d.blur_ratio)
        assert (p["stroke_distance"], p["stroke_time"], p["stroke_speed"], p["exit_ratio"]) == \
               (d.stroke_distance * k, d.stroke_time, d.stroke_speed, d.exit_ratio)
    cfg = EngineConfig()
    assert (cfg.arm_hold, cfg.arm_window, cfg.clutch_still, cfg.lost_grace) == \
           (d.arm_hold, d.arm_window, d.still_tolerance, d.lost_grace)


@pytest.mark.parametrize("direction", list(SWIPES))
def test_swipe_after_arming(direction):
    a, b = SWIPES[direction]
    _, ev = play(armed_swipe(a, b))
    assert only(ev) == [f"motion.swipe_{direction}"]


@pytest.mark.parametrize("direction", list(SWIPES))
def test_swipe_with_tilted_small_left_hand(direction):
    # 人坐得遠（手只有一半大、滑動距離也減半）、左手、手斜 25°：照樣算
    a, b = SWIPES[direction]
    mid = (0.5, 0.5)
    a2 = (mid[0] + (a[0] - mid[0]) / 2, mid[1] + (a[1] - mid[1]) / 2)
    b2 = (mid[0] + (b[0] - mid[0]) / 2, mid[1] + (b[1] - mid[1]) / 2)
    _, ev = play(armed_swipe(a2, b2, size=0.075, hand="Left", roll=0.45))
    assert [(n, h) for n, h in fired(ev, with_hand=True) if n.startswith("motion.")] == \
           [(f"motion.swipe_{direction}", "left")]


def test_swipe_without_arming_is_ignored():
    frames = Script(seed=1).add(0.2, move("open_palm", (0.3, 0.5), (0.8, 0.5))).add(0.3, still("fist", (0.8, 0.5))).build()
    _, ev = play(frames)
    assert fired(ev) == []


def test_slow_drift_after_arming_does_not_swipe():
    frames = Script(seed=1).add(1.0, still("open_palm", (0.3, 0.5))).add(1.8, move("open_palm", (0.3, 0.5), (0.8, 0.5))).build()
    _, ev = play(frames)
    assert only(ev) == []


def test_diagonal_swipe_is_rejected():
    _, ev = play(armed_swipe((0.3, 0.7), (0.65, 0.35)))
    assert only(ev) == []


def test_short_flick_is_not_enough():
    _, ev = play(armed_swipe((0.5, 0.5), (0.5 + 1.0 * SC, 0.5), dur=0.1))
    assert only(ev) == []


def test_jitter_while_armed_does_not_swipe():
    frames = Script(seed=3, noise=0.04).add(2.4, still("open_palm")).build()
    _, ev = play(frames, enabled={"motion.swipe_left", "motion.swipe_right", "motion.swipe_up", "motion.swipe_down"})
    assert fired(ev) == []


def test_return_stroke_is_not_a_second_swipe():
    frames = (Script(seed=1).add(1.0, still("open_palm", (0.3, 0.5)))
              .add(0.2, move("open_palm", (0.3, 0.5), (0.75, 0.5)))
              .add(0.2, move("open_palm", (0.75, 0.5), (0.3, 0.5)))
              .add(0.3, still("fist", (0.3, 0.5))).build())
    _, ev = play(frames)
    assert only(ev) == ["motion.swipe_right"]


def test_rearm_allows_the_next_swipe():
    frames = armed_swipe((0.3, 0.5), (0.75, 0.5))
    frames += Script(seed=2, t0=frames[-1].t + 0.6).add(1.0, still("open_palm", (0.7, 0.5))) \
        .add(0.2, move("open_palm", (0.7, 0.5), (0.25, 0.5))).add(0.3, still("open_palm", (0.25, 0.5))).build()
    _, ev = play(frames)
    assert only(ev) == ["motion.swipe_right", "motion.swipe_left"]


def test_dropped_frames_mid_swipe_still_count():
    frames = drop_between(armed_swipe((0.5, 0.75), (0.5, 0.22), dur=0.25), 0.9, 1.15, every=2)
    _, ev = play(frames)
    assert only(ev) == ["motion.swipe_up"]


def test_motion_blur_vanish_counts():
    frames = (Script(seed=1).add(0.9, still("open_palm", (0.5, 0.75)))
              .add(0.1, move("open_palm", (0.5, 0.75), (0.5, 0.58))).gone(0.5).build())
    _, ev = play(frames)
    hits = [e for e in ev if e.phase == "fire"]
    assert [e.name for e in hits] == ["motion.swipe_up"] and hits[0].data["blur"] is True


def test_vanish_after_slow_motion_does_not_count():
    frames = (Script(seed=1).add(0.9, still("open_palm", (0.5, 0.75)))
              .add(0.6, move("open_palm", (0.5, 0.75), (0.5, 0.58))).gone(0.5).build())
    _, ev = play(frames)
    assert only(ev) == []


def test_reentering_from_the_side_is_not_a_swipe():
    frames = (Script(seed=1).add(0.7, still("open_palm", (0.3, 0.5))).gone(0.4)
              .add(0.5, still("fist", (0.8, 0.5))).build())
    _, ev = play(frames)
    assert only(ev) == []


def test_tracking_teleport_is_not_a_swipe():
    frames = Script(seed=1).add(1.0, still("open_palm", (0.2, 0.5))).add(0.4, still("open_palm", (0.85, 0.5))).build()
    _, ev = play(frames, enabled={"motion.swipe_right"})
    assert fired(ev) == []


def test_disabled_direction_still_uses_up_the_arm():
    # 只開了右滑：往左滑不會觸發，而且武裝用掉了（收手往右不會被算成右滑）
    frames = (Script(seed=1).add(1.0, still("open_palm", (0.7, 0.5)))
              .add(0.2, move("open_palm", (0.7, 0.5), (0.25, 0.5)))
              .add(0.2, move("open_palm", (0.25, 0.5), (0.7, 0.5))).build())
    _, ev = play(frames, enabled={"motion.swipe_right"})
    assert fired(ev) == []


def test_arming_times_out():
    window = EngineConfig().arm_window
    frames = (Script(seed=1).add(0.6, still("open_palm")).gone(window + 0.3)
              .add(0.2, move("fist", (0.5, 0.7), (0.5, 0.2))).build())
    _, ev = play(frames, enabled={"motion.swipe_up"})
    assert fired(ev) == []
    assert [e.data.get("reason") for e in ev if e.name == "clutch" and e.phase == "end"] == ["timeout"]


# ---------------------------------------------------------------- 推／拉

def test_push_after_arming():
    frames = Script(seed=1).add(0.9, still("open_palm")).add(0.3, zoom("open_palm", (0.5, 0.5), 0.15, 0.22)) \
        .add(0.3, still("open_palm", size=0.22)).build()
    _, ev = play(frames)
    hits = [e for e in ev if e.phase == "fire"]
    assert [e.name for e in hits] == ["motion.push"] and hits[0].data["ratio"] >= 1.3


def test_pull_after_arming():
    frames = Script(seed=1).add(0.9, still("open_palm")).add(0.3, zoom("open_palm", (0.5, 0.5), 0.15, 0.10)) \
        .add(0.3, still("open_palm", size=0.10)).build()
    _, ev = play(frames)
    assert only(ev) == ["motion.pull"]


def test_push_without_arming_is_ignored():
    frames = Script(seed=1).add(0.3, zoom("open_palm", (0.5, 0.5), 0.15, 0.24)).add(0.3, still("fist", size=0.24)).build()
    _, ev = play(frames, enabled={"motion.push"})
    assert fired(ev) == []


def test_slow_lean_toward_the_camera_is_not_a_push():
    frames = Script(seed=1).add(0.9, still("open_palm")).add(1.5, zoom("open_palm", (0.5, 0.5), 0.15, 0.21)).build()
    _, ev = play(frames, enabled={"motion.push"})
    assert fired(ev) == []


def test_growing_while_moving_sideways_is_not_a_push():
    frames = (Script(seed=1).add(0.9, still("open_palm", (0.35, 0.5)))
              .add(0.4, move("open_palm", (0.35, 0.5), (0.55, 0.5), size=lambda k: 0.15 + 0.07 * k)).build())
    _, ev = play(frames, enabled={"motion.push"})
    assert fired(ev) == []


def test_off_center_push_with_perspective_drift_still_counts():
    # 手在畫面左邊往鏡頭推：透視讓手看起來也往外偏一點（放大 1.4 倍，中心往外移約 0.7 個手掌）
    frames = (Script(seed=1).add(0.9, still("open_palm", (0.3, 0.5)))
              .add(0.3, move("open_palm", (0.3, 0.5), (0.22, 0.5), size=lambda k: 0.15 + 0.06 * k))
              .add(0.3, still("open_palm", (0.22, 0.5), size=0.21)).build())
    _, ev = play(frames, enabled={"motion.push"})
    assert fired(ev) == ["motion.push"]


# ---------------------------------------------------------------- 畫圈

def drawn_circle(cw=True, radius=1.2, dur=1.0, turns=1.0, pose="point", start=0.0, seed=0, **kw):
    c = (0.5, 0.5)
    first = (c[0] + radius * SC * math.cos(start), c[1] + radius * 0.15 * math.sin(start))
    return (Script(seed=seed).add(0.3, still(pose, first, **kw))
            .add(dur, circle(pose, c, radius, cw=cw, turns=turns, start=start, **kw))
            .add(0.3, still(pose, first, **kw)).build())


@pytest.mark.parametrize("cw", [True, False])
@pytest.mark.parametrize("radius,start", [(1.2, 0.0), (0.8, 2.0), (2.0, -1.0)])
def test_circle_both_directions(cw, radius, start):
    _, ev = play(drawn_circle(cw, radius, start=start))
    assert only(ev) == ["motion.circle_cw" if cw else "motion.circle_ccw"]


def test_circle_with_a_tilted_left_hand():
    _, ev = play(drawn_circle(True, 1.3, hand="Left", roll=-0.4))
    assert [(n, h) for n, h in fired(ev, with_hand=True) if n.startswith("motion.")] == [("motion.circle_cw", "left")]


def test_circle_with_dropped_frames():
    _, ev = play(drop_between(drawn_circle(False), 0.4, 1.2, every=3))
    assert only(ev) == ["motion.circle_ccw"]


def test_circle_with_open_palm_is_not_a_circle():
    _, ev = play(drawn_circle(True, pose="open_palm"), enabled={"motion.circle_cw", "motion.circle_ccw"})
    assert fired(ev) == []


def test_tiny_circle_is_ignored():
    _, ev = play(drawn_circle(True, radius=0.3), enabled={"motion.circle_cw", "motion.circle_ccw"})
    assert fired(ev) == []


def test_half_circle_is_not_enough():
    _, ev = play(drawn_circle(True, turns=0.5, dur=0.5), enabled={"motion.circle_cw", "motion.circle_ccw"})
    assert fired(ev) == []


def test_very_slow_circle_is_ignored():
    _, ev = play(drawn_circle(True, dur=3.5), enabled={"motion.circle_cw", "motion.circle_ccw"})
    assert fired(ev) == []


def test_pointing_back_and_forth_is_not_a_circle():
    frames = Script(seed=1).add(0.3, still("point", (0.4, 0.5))).add(1.5, wave("point", (0.5, 0.5), 1.5, 2.0)).build()
    _, ev = play(frames, enabled={"motion.circle_cw", "motion.circle_ccw"})
    assert fired(ev) == []


def test_flat_ellipse_is_not_a_circle():
    frames = Script(seed=1).add(0.3, still("point", (0.5 + 2.0 * SC, 0.5))).add(
        1.0, circle("point", (0.5, 0.5), 2.0, cw=True)).build()
    # 把 y 壓扁成 1/5：一條細長的橢圓（來回揮的軌跡）
    squashed = [Frame(f.t, tuple(type(h)(tuple((x, 0.5 + (y - 0.5) * 0.2, z) for x, y, z in h.landmarks),
                                         h.handedness, h.score) for h in f.hands)) for f in frames]
    _, ev = play(squashed, enabled={"motion.circle_cw", "motion.circle_ccw"})
    assert fired(ev) == []


# ---------------------------------------------------------------- 揮手

def test_wave():
    frames = Script(seed=1).add(0.3, still("open_palm")).add(1.5, wave("open_palm", (0.5, 0.5), 1.0, 2.5)).build()
    _, ev = play(frames)
    assert only(ev) == ["motion.wave"]


def test_one_back_and_forth_is_not_a_wave():
    frames = Script(seed=1).add(0.3, still("open_palm")).add(0.7, wave("open_palm", (0.5, 0.5), 1.0, 0.75)).build()
    _, ev = play(frames, enabled={"motion.wave"})
    assert fired(ev) == []


def test_slow_sway_is_not_a_wave():
    frames = Script(seed=1).add(5.0, wave("open_palm", (0.5, 0.5), 1.0, 1.5)).build()
    _, ev = play(frames, enabled={"motion.wave"})
    assert fired(ev) == []


def test_shaking_a_fist_is_not_a_wave():
    frames = Script(seed=1).add(1.5, wave("fist", (0.5, 0.5), 1.0, 2.5)).build()
    _, ev = play(frames, enabled={"motion.wave"})
    assert fired(ev) == []


def test_small_tremor_is_not_a_wave():
    frames = Script(seed=1, noise=0.03).add(2.0, wave("open_palm", (0.5, 0.5), 0.25, 4.0)).build()
    _, ev = play(frames, enabled={"motion.wave"})
    assert fired(ev) == []


def test_vertical_waving_is_not_a_wave():
    frames = Script(seed=1).add(1.5, wave("open_palm", (0.5, 0.5), 1.0, 2.5, roll=0.0)).build()
    rotated = [Frame(f.t, tuple(type(h)(tuple((0.5 + (y - 0.5) / ASPECT, 0.5 + (x - 0.5) * ASPECT, z)
                                              for x, y, z in h.landmarks), h.handedness, h.score)
                                for h in f.hands)) for f in frames]
    _, ev = play(rotated, enabled={"motion.wave"})
    assert fired(ev) == []


# ---------------------------------------------------------------- V 手勢左右滑

def v_swipe(d=1, hold=0.35, pose="v_sign", seed=0, **kw):
    a = (0.5, 0.5)
    b = (0.5 + d * 2.2 * SC, 0.5)
    return (Script(seed=seed).add(hold, still(pose, a, **kw)).add(0.22, move(pose, a, b, **kw))
            .add(0.4, still(pose, b, **kw)).build())


@pytest.mark.parametrize("d,name", [(1, "motion.v_swipe_right"), (-1, "motion.v_swipe_left")])
def test_v_swipe(d, name):
    _, ev = play(v_swipe(d))
    assert only(ev) == [name]
    assert fired(ev) == [name]  # 也沒有觸發 pose.v_sign


def test_v_swipe_with_a_rotated_left_hand():
    _, ev = play(v_swipe(1, hand="Left", roll=0.4, yaw=0.3))
    assert only(ev) == ["motion.v_swipe_right"]


def test_v_swipe_needs_the_v_held_first():
    frames = (Script(seed=1).add(0.25, move("v_sign", (0.3, 0.5), (0.75, 0.5))).add(0.4, still("fist", (0.75, 0.5))).build())
    _, ev = play(frames, enabled={"motion.v_swipe_left", "motion.v_swipe_right"})
    assert fired(ev) == []


def test_swiping_with_another_pose_is_not_a_v_swipe():
    _, ev = play(v_swipe(1, pose="point"), enabled={"motion.v_swipe_left", "motion.v_swipe_right"})
    assert fired(ev) == []


def test_v_swipe_return_stroke_is_ignored():
    a, b = (0.35, 0.5), (0.35 + 2.2 * SC, 0.5)
    frames = (Script(seed=1).add(0.35, still("v_sign", a)).add(0.22, move("v_sign", a, b))
              .add(0.22, move("v_sign", b, a)).add(0.3, still("fist", a)).build())
    _, ev = play(frames)
    assert only(ev) == ["motion.v_swipe_right"]


def test_v_swipe_blur_vanish_counts():
    a = (0.4, 0.5)
    frames = (Script(seed=1).add(0.35, still("v_sign", a)).add(0.1, move("v_sign", a, (0.4 + 1.0 * SC, 0.5)))
              .gone(0.5).build())
    _, ev = play(frames)
    hits = [e for e in ev if e.phase == "fire"]
    assert [e.name for e in hits] == ["motion.v_swipe_right"] and hits[0].data["blur"] is True


# ---------------------------------------------------------------- 捏住拖曳

def pinch_drag_frames(seed=0, **kw):
    return (Script(seed=seed).add(0.3, still("pinch", (0.45, 0.5), **kw))
            .add(0.6, move("pinch", (0.45, 0.5), (0.65, 0.42), **kw))
            .add(0.2, still("pinch", (0.65, 0.42), **kw))
            .add(0.3, morph("pinch", "open_palm", (0.65, 0.42), **kw)).build())


def test_pinch_drag_start_hold_end():
    _, ev = play(pinch_drag_frames(), enabled={"motion.pinch_drag"})
    phases = [e.phase for e in ev]
    assert phases[0] == "start" and phases[-1] == "end" and set(phases[1:-1]) == {"hold"}
    assert "fire" not in phases
    last_hold = [e for e in ev if e.phase == "hold"][-1]
    assert last_hold.data["dx"] == pytest.approx(0.2 * ASPECT / 0.15, rel=0.2)
    assert last_hold.data["dy"] == pytest.approx(-0.08 / 0.15, abs=0.25)
    assert 0 <= last_hold.data["x"] <= 1 and last_hold.data["distance"] < 0.42
    assert ev[-1].data["reason"] == "released"


def test_pinch_drag_pointer_is_smoothed():
    frames = Script(seed=4, noise=0.03).add(2.0, still("pinch")).build()
    eng, ev = play(frames, enabled={"motion.pinch_drag"})
    xs = [e.data["x"] for e in ev if e.phase == "hold"][10:]
    raw = []
    for f in frames[13:]:
        h = f.hands[0].landmarks
        raw.append((h[4][0] + h[8][0]) / 2)
    assert statistics.pstdev(xs) < 0.6 * statistics.pstdev(raw)


def test_pinch_drag_ends_when_the_hand_is_lost():
    frames = Script(seed=1).add(0.5, still("pinch")).gone(0.5).build()
    _, ev = play(frames, enabled={"motion.pinch_drag"})
    assert [e.phase for e in ev if e.phase != "hold"] == ["start", "end"]
    assert ev[-1].data["reason"] == "lost"


def test_ok_sign_does_not_start_a_drag():
    _, ev = play(Script(seed=1).add(1.0, still("ok")).build(), enabled={"motion.pinch_drag"})
    assert ev == []


def test_a_fist_does_not_start_a_drag():
    _, ev = play(Script(seed=1).add(1.0, still("fist")).build(), enabled={"motion.pinch_drag"})
    assert ev == []


# ---------------------------------------------------------------- 很多不同的人、角度、速度

def _person(rng):
    return dict(size=rng.uniform(0.08, 0.2), hand=rng.choice(["Left", "Right"]), roll=rng.uniform(-0.4, 0.4),
                yaw=rng.uniform(-0.4, 0.4))


def _swipe_case(direction):
    def build(rng, seed):
        k = _person(rng)
        sz = k["size"]
        dist = rng.uniform(1.9, 2.8)
        dx, dy = {"right": (dist * sz / ASPECT, 0), "left": (-dist * sz / ASPECT, 0), "up": (0, -dist * sz),
                  "down": (0, dist * sz)}[direction]
        a, b = (0.5 - dx / 2, 0.5 - dy / 2), (0.5 + dx / 2, 0.5 + dy / 2)
        return (Script(seed=seed, noise=0.025).add(rng.uniform(0.7, 1.2), still("open_palm", a, **k))
                .add(rng.uniform(0.15, 0.3), move("open_palm", a, b, ease=rng.random() < 0.5, **k))
                .add(0.4, still("open_palm", b, **k)).build())
    return build


def _circle_case(cw):
    def build(rng, seed):
        k = _person(rng)
        sz = k["size"]
        r, st = rng.uniform(0.8, 2.0), rng.uniform(-3, 3)
        first = (0.5 + r * sz / ASPECT * math.cos(st), 0.5 + r * sz * math.sin(st))
        return (Script(seed=seed, noise=0.025).add(0.3, still("point", first, **k))
                .add(rng.uniform(0.6, 1.5), circle("point", (0.5, 0.5), r, cw=cw, start=st,
                                                   turns=rng.uniform(1.0, 1.2), **k))
                .add(0.3, still("point", first, **k)).build())
    return build


def _v_case(d):
    def build(rng, seed):
        k = _person(rng)
        a = (0.5, 0.5)
        b = (0.5 + d * rng.uniform(1.7, 2.6) * k["size"] / ASPECT, 0.5)
        return (Script(seed=seed, noise=0.025).add(rng.uniform(0.3, 0.5), still("v_sign", a, **k))
                .add(rng.uniform(0.15, 0.3), move("v_sign", a, b, **k)).add(0.4, still("v_sign", b, **k)).build())
    return build


def _zoom_case(grow):
    def build(rng, seed):
        k = _person(rng)
        s0 = k.pop("size")
        s1 = s0 * (rng.uniform(1.4, 1.6) if grow else 1 / rng.uniform(1.4, 1.6))
        return (Script(seed=seed, noise=0.025).add(0.9, still("open_palm", size=s0, **k))
                .add(rng.uniform(0.2, 0.4), zoom("open_palm", (0.5, 0.5), s0, s1, **k))
                .add(0.3, still("open_palm", size=s1, **k)).build())
    return build


def _wave_case(rng, seed):
    k = _person(rng)
    return (Script(seed=seed, noise=0.025).add(0.3, still("open_palm", **k))
            .add(rng.uniform(1.0, 1.6), wave("open_palm", (0.5, 0.5), rng.uniform(0.8, 1.5), rng.uniform(2.2, 3.0), **k))
            .build())


CASES = {
    **{f"motion.swipe_{d}": _swipe_case(d) for d in ("right", "left", "up", "down")},
    "motion.circle_cw": _circle_case(True), "motion.circle_ccw": _circle_case(False),
    "motion.v_swipe_right": _v_case(1), "motion.v_swipe_left": _v_case(-1),
    "motion.push": _zoom_case(True), "motion.pull": _zoom_case(False), "motion.wave": _wave_case,
}


@pytest.mark.parametrize("gid", list(CASES))
def test_motion_works_for_many_people_and_speeds(gid):
    """15 個隨機的人（大小、左右手、手的角度、速度、雜訊）：每一次都只觸發那一個手勢。"""
    import random

    for seed in range(15):
        rng = random.Random(seed * 31 + len(gid))
        _, ev = play(CASES[gid](rng, seed))
        assert fired(ev) == [gid], (seed, fired(ev))
