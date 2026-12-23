"""手勢庫：雙手（同時停住、捏住縮放）、左右手的分配（鏡像、標籤重複）、兩手各做各的。"""

from __future__ import annotations

from gesture_toy.gestures.library import EngineConfig, Frame, Hand
from gesture_toy.gestures.library.synth import Script, drop, fired, move, play, still

L, R = {"hand": "Left"}, {"hand": "Right"}


def both(pose_l, pose_r, dur=1.5, seed=0, at_l=(0.3, 0.5), at_r=(0.7, 0.5)):
    return Script(seed=seed).add(dur, still(pose_l, at_l, **L), still(pose_r, at_r, **R)).build()


def relabel(frames, label: str):
    return [Frame(f.t, tuple(Hand(h.landmarks, label, h.score) for h in f.hands), f.aspect) for f in frames]


# ---------------------------------------------------------------- 兩手同時停住

def test_both_palms_open_fires_once_for_both_hands():
    _, ev = play(both("open_palm", "open_palm", 3.0))
    assert fired(ev, with_hand=True) == [("two.both_open", "both")]   # 單手的 open_palm 不會跟著觸發
    edges = [e.phase for e in ev if e.name == "two.both_open" and e.phase != "hold"]
    assert edges == ["start", "fire", "end"]


def test_both_fists():
    _, ev = play(both("fist", "fist", 2.0))
    assert fired(ev) == ["two.both_fists"]


def test_one_open_hand_is_not_both():
    frames = Script(seed=1).add(2.0, still("open_palm", (0.3, 0.5), **L), still("fist", (0.7, 0.5), **R)).build()
    _, ev = play(frames, enabled={"two.both_open", "two.both_fists"})
    assert fired(ev) == []


def test_single_hand_pose_still_fires_when_the_two_hand_version_is_off():
    _, ev = play(both("fist", "fist", 2.0), enabled={"pose.fist"})
    assert sorted(fired(ev, with_hand=True)) == [("pose.fist", "left"), ("pose.fist", "right")]


def test_two_hand_hold_tolerates_dropped_frames():
    _, ev = play(drop(both("open_palm", "open_palm", 1.5), 0.2, seed=3), enabled={"two.both_open"})
    assert fired(ev) == ["two.both_open"]


def test_two_hand_hold_needs_both_to_stay_still():
    frames = Script(seed=1).add(2.0, move("fist", (0.2, 0.5), (0.4, 0.4), **L), still("fist", (0.7, 0.5), **R)).build()
    _, ev = play(frames, enabled={"two.both_fists"})
    assert fired(ev) == []


def test_releasing_and_redoing_fires_again():
    s = Script(seed=2)
    s.add(1.2, still("open_palm", (0.3, 0.5), **L), still("open_palm", (0.7, 0.5), **R))
    s.add(0.4, still("open_palm", (0.7, 0.5), **R))  # 左手放下
    s.add(1.5, still("open_palm", (0.3, 0.5), **L), still("open_palm", (0.7, 0.5), **R))
    _, ev = play(s.build(), enabled={"two.both_open"})
    assert fired(ev) == ["two.both_open", "two.both_open"]


# ---------------------------------------------------------------- 兩手各做各的、左右手

def test_each_hand_fires_its_own_pose():
    _, ev = play(both("thumbs_up", "v_sign", 1.5))
    assert sorted(fired(ev, with_hand=True)) == [("pose.thumbs_up", "left"), ("pose.v_sign", "right")]


def test_unmirrored_camera_swaps_the_labels():
    # 畫面沒有鏡像時，MediaPipe 的 "Left" 其實是使用者的右手
    frames = Script(seed=1).add(1.5, still("call_me", hand="Left")).build()
    _, ev = play(frames, config=EngineConfig(mirrored=False))
    assert fired(ev, with_hand=True) == [("pose.call_me", "right")]


def test_two_hands_with_the_same_label_still_get_two_slots():
    frames = relabel(both("open_palm", "open_palm", 1.5), "Right")
    _, ev = play(frames, enabled={"two.both_open"})
    assert fired(ev) == ["two.both_open"]


def test_same_label_hands_keep_their_slots_by_position():
    # 第一段標籤正常；之後兩隻手都被標成 Right：照上一格的位置分，左手還是左手
    frames = both("thumbs_up", "fist", 0.3) + relabel(Script(seed=1, t0=0.3).add(
        1.2, still("thumbs_up", (0.3, 0.5), **L), still("fist", (0.7, 0.5), **R)).build(), "Right")
    _, ev = play(frames, enabled={"pose.thumbs_up"})
    assert fired(ev, with_hand=True) == [("pose.thumbs_up", "left")]


def test_a_third_hand_is_ignored():
    frames = both("fist", "fist", 1.5)
    extra = Script(seed=9).add(1.5, still("thumbs_up", (0.5, 0.2))).build()
    frames = [Frame(a.t, a.hands + b.hands, a.aspect) for a, b in zip(frames, extra)]
    _, ev = play(frames, enabled={"pose.thumbs_up", "two.both_fists"})
    assert fired(ev) == ["two.both_fists"]


# ---------------------------------------------------------------- 雙手捏住縮放

def zoom_frames(start_l, start_r, end_l, end_r, dur=0.5, seed=0):
    return (Script(seed=seed).add(0.4, still("pinch", start_l, **L), still("pinch", start_r, **R))
            .add(dur, move("pinch", start_l, end_l, **L), move("pinch", start_r, end_r, **R))
            .add(0.3, still("pinch", end_l, **L), still("pinch", end_r, **R)).build())


def test_spread_fires_once_and_zoom_streams_the_ratio():
    frames = zoom_frames((0.4, 0.5), (0.6, 0.5), (0.15, 0.5), (0.85, 0.5))
    _, ev = play(frames, enabled={"two.zoom", "two.spread", "two.together"})
    assert fired(ev, with_hand=True) == [("two.spread", "both")]
    ratios = [e.data["ratio"] for e in ev if e.name == "two.zoom" and e.phase == "hold"]
    assert ratios[0] < 1.1 and ratios[-1] > 2.0
    assert max(abs(b - a) for a, b in zip(ratios, ratios[1:])) < 0.6  # 連續、沒有亂跳
    assert [e.phase for e in ev if e.name == "two.zoom" and e.phase != "hold"] == ["start"]


def test_together():
    _, ev = play(zoom_frames((0.2, 0.5), (0.8, 0.5), (0.4, 0.5), (0.6, 0.5)))
    assert fired(ev) == ["two.together"]


def test_small_wobble_while_pinching_is_not_a_zoom():
    frames = zoom_frames((0.35, 0.5), (0.65, 0.5), (0.33, 0.51), (0.67, 0.49), dur=0.6)
    _, ev = play(frames, enabled={"two.spread", "two.together"})
    assert fired(ev) == []


def test_zoom_needs_both_hands_pinching():
    frames = (Script(seed=1).add(0.4, still("pinch", (0.4, 0.5), **L), still("open_palm", (0.6, 0.5), **R))
              .add(0.5, move("pinch", (0.4, 0.5), (0.15, 0.5), **L), move("open_palm", (0.6, 0.5), (0.85, 0.5), **R))
              .build())
    _, ev = play(frames, enabled={"two.zoom", "two.spread"})
    assert ev == []


def test_zoom_ends_when_a_hand_lets_go():
    frames = zoom_frames((0.4, 0.5), (0.6, 0.5), (0.3, 0.5), (0.7, 0.5))
    frames += Script(seed=2, t0=frames[-1].t + 1 / 30).add(0.4, still("pinch", (0.3, 0.5), **L),
                                                            still("open_palm", (0.7, 0.5), **R)).build()
    _, ev = play(frames, enabled={"two.zoom"})
    ends = [e for e in ev if e.name == "two.zoom" and e.phase == "end"]
    assert len(ends) == 1 and ends[0].data["reason"] == "released"


def test_pinch_drag_steps_aside_while_both_hands_pinch():
    frames = zoom_frames((0.4, 0.5), (0.6, 0.5), (0.15, 0.5), (0.85, 0.5))
    _, ev = play(frames, enabled={"motion.pinch_drag", "two.spread", "pose.pinch"})
    assert [e for e in ev if e.name == "motion.pinch_drag"] == []
    assert fired(ev) == ["two.spread"]


def test_snapshot_reports_zoom_and_two_hand_progress():
    from gesture_toy.gestures.library import GestureEngine

    eng = GestureEngine()
    for f in zoom_frames((0.4, 0.5), (0.6, 0.5), (0.3, 0.5), (0.7, 0.5))[:20]:
        eng.update(f)
    assert "zoom" in eng.snapshot()
    eng = GestureEngine()
    for f in both("fist", "fist", 0.5):
        eng.update(f)
    two = eng.snapshot()["two"]
    assert two[0]["name"] == "two.both_fists" and 0.3 < two[0]["progress"] < 0.8
