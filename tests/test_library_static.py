"""手勢庫：引擎裡的靜態姿勢（停住才觸發、只觸發一次、掉格與判錯的寬容、冷卻、只評估有開的）。"""

from __future__ import annotations

import random

import pytest

from gesture_toy.gestures.library import EngineConfig, Frame, GestureEngine
from gesture_toy.gestures.library.poses import POSES
from gesture_toy.gestures.library.synth import (Script, drop, fired, glitch, make_hand, morph, move, persona,
                                                play, still)

CATALOG_POSES = [p[5:] for p in POSES]


def hold(pose: str, dur: float = 2.0, seed: int = 0, **kw) -> list[Frame]:
    return Script(seed=seed).add(dur, still(pose, **kw)).build()


# ---------------------------------------------------------------- 每個姿勢停住就觸發一次

@pytest.mark.parametrize("pose", CATALOG_POSES)
def test_each_pose_fires_exactly_once_when_held(pose):
    frames = Script(seed=1).add(2.5, still(pose)).gone(0.5).build()
    eng, ev = play(frames)
    mine = [e for e in ev if e.name == f"pose.{pose}"]
    assert [e.phase for e in mine if e.phase != "hold"] == ["start", "fire", "end"]
    assert [e.name for e in ev if e.phase == "fire" and e.name.startswith("pose.")] == [f"pose.{pose}"]
    fire = next(e for e in mine if e.phase == "fire")
    assert fire.hand == "right" and 0.5 <= fire.confidence <= 1.0
    want = eng.p(f"pose.{pose}")["hold"]
    assert want <= fire.t <= want + 0.15


@pytest.mark.parametrize("pose", CATALOG_POSES)
def test_pose_confusion_at_engine_level(pose):
    """每個姿勢、隨機的人與角度各 6 次：停住只會觸發那一個姿勢（不會觸發別的）。"""
    rng = random.Random(sum(map(ord, pose)))
    for i in range(6):
        thumbs = pose.startswith("thumbs")
        kw = dict(roll=rng.uniform(-0.4, 0.4) if thumbs else rng.uniform(-0.6, 0.6), yaw=rng.uniform(-0.5, 0.5),
                  pitch=rng.uniform(-0.4, 0.4), size=rng.uniform(0.07, 0.22), hand=rng.choice(["Left", "Right"]))
        frames = Script(seed=rng.randrange(10_000), noise=0.02).add(2.0, still(pose, **kw)).build()
        _, ev = play(frames)
        poses = [n for n in fired(ev) if n.startswith("pose.")]
        assert poses == [f"pose.{pose}"], (i, kw, poses)


@pytest.mark.parametrize("pose", ["relaxed", "claw", "middle_only", "pinky_only", "gun_side"])
def test_poses_outside_the_catalog_never_fire(pose):
    _, ev = play(Script(seed=4, noise=0.02).add(3.0, still(pose)).build())
    assert fired(ev) == []


def test_hold_progress_is_reported_and_throttled():
    _, ev = play(hold("thumbs_up", 1.0))
    prog = [e.data["progress"] for e in ev if e.name == "pose.thumbs_up" and e.phase == "hold"]
    assert prog == sorted(prog) and 0 < prog[0] < 0.3 and prog[-1] > 0.75
    assert 4 <= len(prog) <= 7  # 每 0.1 秒一次，不是每格


def test_holding_longer_does_not_fire_again():
    _, ev = play(hold("v_sign", 5.0))
    assert fired(ev) == ["pose.v_sign"]


def test_release_and_redo_fires_again():
    frames = Script(seed=2).add(1.0, still("point")).gone(0.6).add(1.0, still("point")).build()
    _, ev = play(frames)
    assert fired(ev) == ["pose.point", "pose.point"]


def test_cooldown_blocks_a_quick_second_fire():
    # 0.6 秒觸發、離開 0.3 秒、馬上又比：冷卻（1 秒）結束前不會再觸發
    frames = Script(seed=2).add(0.7, still("l_shape")).gone(0.3).add(1.5, still("l_shape")).build()
    _, ev = play(frames)
    times = [e.t for e in ev if e.phase == "fire"]
    assert len(times) == 2 and times[1] - times[0] >= 1.0


def test_moving_hand_does_not_fire_a_pose():
    # 比著讚、手一直在移動（例如手勢只是路過）：不算停住
    frames = Script(seed=3).add(2.5, move("thumbs_up", (0.15, 0.5), (0.85, 0.45))).build()
    _, ev = play(frames)
    assert fired(ev) == []


def test_slight_wobble_still_counts_as_holding():
    frames = Script(seed=3, noise=0.03).add(1.2, move("rock", (0.5, 0.5), (0.52, 0.51))).build()
    _, ev = play(frames)
    assert fired(ev) == ["pose.rock"]


def test_dropped_frames_do_not_reset_the_hold():
    frames = drop(hold("call_me", 1.2), prob=0.25, seed=5)
    _, ev = play(frames)
    assert fired(ev) == ["pose.call_me"]


def test_a_long_gap_ends_the_hold():
    frames = Script(seed=2).add(0.35, still("three")).gone(0.5).add(0.35, still("three")).build()
    _, ev = play(frames)
    phases = [e.phase for e in ev if e.name == "pose.three" and e.phase != "hold"]
    assert phases == ["start", "end", "start"]
    assert next(e for e in ev if e.phase == "end").data["reason"] == "lost"
    assert fired(ev) == []


def test_a_few_misclassified_frames_are_tolerated():
    frames = hold("fist", 1.4)
    # 中間插 2 格「張開手掌」（追蹤閃一下）：不算放掉
    frames[12] = Frame(frames[12].t, (make_hand("open_palm"),))
    frames[13] = Frame(frames[13].t, (make_hand("open_palm"),))
    _, ev = play(frames)
    assert fired(ev) == ["pose.fist"]
    edges = [(e.phase, e.data.get("reason")) for e in ev if e.name == "pose.fist" and e.phase in ("start", "end")]
    assert edges == [("start", None), ("end", "fired")]  # 中間沒有斷掉重來


def test_glitchy_landmarks_do_not_break_the_hold():
    frames = glitch(hold("four", 1.2), prob=0.1, amount=0.6)
    _, ev = play(frames)
    assert fired(ev) == ["pose.four"]


def test_passing_through_poses_quickly_fires_nothing():
    s = Script(seed=6)
    for p in ("point", "v_sign", "three", "four", "open_palm", "fist", "thumbs_up", "rock"):
        s.add(0.3, still(p))
    _, ev = play(s.build())
    assert fired(ev) == []


def test_transition_fires_only_the_final_pose():
    frames = Script(seed=7).add(0.5, morph("open_palm", "fist")).add(1.2, still("fist")).build()
    _, ev = play(frames)
    assert fired(ev) == ["pose.fist"]


def test_random_fidgeting_never_fires():
    """20 秒亂動：放鬆的手隨機移動、偶爾變成爪子或拳頭又放開、偶爾不見。全部手勢都開著。"""
    rng = random.Random(99)
    s = Script(seed=99, noise=0.02)
    pos = (0.5, 0.5)
    for _ in range(40):
        nxt = (min(0.8, max(0.2, pos[0] + rng.uniform(-0.08, 0.08))),
               min(0.8, max(0.2, pos[1] + rng.uniform(-0.08, 0.08))))
        kind = rng.random()
        if kind < 0.15:
            s.gone(rng.uniform(0.1, 0.4))
        elif kind < 0.35:
            s.add(0.4, morph("relaxed", rng.choice(["claw", "fist", "relaxed"]), pos))
        else:
            s.add(rng.uniform(0.3, 0.7), move("relaxed", pos, nxt, ease=True))
            pos = nxt
    _, ev = play(s.build())
    assert fired(ev) == []


# ---------------------------------------------------------------- 只評估有開的、參數覆寫

def test_disabled_poses_produce_no_events_at_all():
    _, ev = play(hold("thumbs_up", 1.5), enabled={"pose.fist"})
    assert ev == []


def test_enabled_list_can_change_at_runtime():
    eng = GestureEngine(enabled=set())
    _, ev = play(hold("ok", 1.0), engine=eng)
    assert ev == []
    eng.set_enabled({"pose.ok"})
    _, ev = play(Script(seed=1, t0=5.0).add(1.0, still("ok")).build(), engine=eng)
    assert fired(ev) == ["pose.ok"]
    assert eng.enabled == ["pose.ok"]


def test_unknown_ids_in_the_enabled_list_are_ignored():
    eng = GestureEngine(enabled={"pose.nope", "pose.fist"})
    assert eng.enabled == ["pose.fist"]


def test_override_changes_the_hold_time():
    cfg = EngineConfig(overrides={"pose.fist": {"hold": 1.5}})
    _, ev = play(hold("fist", 2.0), config=cfg)
    t = [e.t for e in ev if e.phase == "fire"]
    assert len(t) == 1 and 1.5 <= t[0] <= 1.65


def test_open_palm_holds_longer_than_the_clutch():
    # 張開手掌 0.5 秒先武裝（clutch），停滿 1.5 秒才是 pose.open_palm；觸發後武裝解除
    _, ev = play(hold("open_palm", 2.0))
    clutch = [(e.phase, e.data.get("state") or e.data.get("reason")) for e in ev if e.name == "clutch"]
    assert clutch[:2] == [("start", "arming"), ("hold", "armed")]
    assert clutch[-1] == ("end", "consumed")
    assert fired(ev) == ["pose.open_palm"]


# ---------------------------------------------------------------- 給 UI 的快照

def test_snapshot_shows_pose_progress_and_clutch():
    eng = GestureEngine()
    for f in hold("open_palm", 0.8):
        eng.update(f)
    snap = eng.snapshot()
    right = next(h for h in snap["hands"] if h["hand"] == "right")
    left = next(h for h in snap["hands"] if h["hand"] == "left")
    assert right["present"] and not left["present"]
    assert right["pose"] == "pose.open_palm"
    assert 0.4 < right["hold"]["progress"] < 0.8
    assert right["clutch"]["state"] == "armed"
    assert set(right["fingers"]) == {"thumb", "index", "middle", "ring", "pinky"}
    assert 0 <= right["center"][0] <= 1
    import json
    json.dumps(snap)  # 可以直接送給網頁


def test_low_confidence_hands_can_be_ignored():
    frames = [Frame(f.t, tuple(type(h)(h.landmarks, h.handedness, 0.3) for h in f.hands)) for f in hold("fist")]
    _, ev = play(frames, config=EngineConfig(min_hand_score=0.5))
    assert ev == []


def test_left_hand_is_reported_as_left():
    _, ev = play(Script(seed=1).add(1.5, still("v_sign", hand="Left")).build())
    assert [(e.name, e.hand) for e in ev if e.phase == "fire"] == [("pose.v_sign", "left")]


def test_a_different_person_still_works():
    rng = random.Random(5)
    for _ in range(5):
        who = persona(rng, 1.5)  # 比一般變化大的手
        frames = [Frame(i / 30, (make_hand("thumbs_up", who=who, noise=0.02, rng=rng),)) for i in range(45)]
        _, ev = play(frames)
        assert fired(ev) == ["pose.thumbs_up"]


def test_snapshot_shows_the_pose_even_when_nothing_is_bound():
    # 手勢盒／練習模式：沒有綁任何手勢，也要看得到現在比的是什麼（但不送事件）
    eng, ev = play(hold("rock", 0.5), enabled=set())
    assert ev == []
    right = next(h for h in eng.snapshot()["hands"] if h["hand"] == "right")
    assert right["pose"] == "pose.rock"
