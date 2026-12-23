"""手指組合滑動（``fingers.<組合>.swipe_<方向>``）：15 種組合 × 上／左／右。

每個組合、每個方向都要「該觸發」（旋轉、遠近、雜訊、左右手）；「不該觸發」：組合一直變、手只是慢慢飄、
比的是別的組合、沒停住就滑、捏著、收手；別名（1111＝武裝滑動、1100 左右＝V 手勢）一下動作只觸發一次；
設定檔與設定畫面收新名字（含 left./right.）、擋寫錯的組合；左右手的綁定；效能。
"""

from __future__ import annotations

import json
import math
import random
import time

import pytest

from gesture_toy import config as configmod
from gesture_toy.gestures import registry
from gesture_toy.gestures.library import BUILTIN_IDS, BY_ID, GestureEngine, catalog
from gesture_toy.gestures.library import finger_swipes as fs
from gesture_toy.gestures.library.synth import (ASPECT, T_FIST, T_OPEN, Script, circle, drop_between, finger_pose,
                                                fired, make_hand, move, play, still)
from gesture_toy.gestures.synthetic import library_frames
from gesture_toy.runtime import Runtime

from conftest import BASE, PORT, TOKEN, auth, write_config

OWN = [(m, d) for m in fs.MASKS for d in fs.DIRECTIONS if fs.gesture_id(m, d) not in fs.ALIASES]
FAMILY = set(fs.IDS)
STEP = {"up": (0.0, -1.0), "left": (-1.0, 0.0), "right": (1.0, 0.0), "down": (0.0, 1.0)}


def swipe(mask, direction, *, size=0.15, hand="Right", roll=0.0, yaw=0.0, seed=0, noise=0.015, thumb=T_FIST,
          dist=2.4, dur=0.22, hold=0.35, after=0.4, t0=0.0):
    """停住一個組合 ``hold`` 秒，``dur`` 秒內往 ``direction`` 滑 ``dist`` 個手掌，再停住。"""
    p = finger_pose(mask, thumb)
    sx, sy = STEP[direction]
    dx, dy = sx * dist * size / ASPECT, sy * dist * size
    a, b = (0.5 - dx / 2, 0.5 - dy / 2), (0.5 + dx / 2, 0.5 + dy / 2)
    k = dict(size=size, hand=hand, roll=roll, yaw=yaw)
    return (Script(seed=seed, noise=noise, t0=t0).add(hold, still(p, a, **k)).add(dur, move(p, a, b, **k))
            .add(after, still(p, b, **k)).build())


def reshape(frame, mask):
    """同一個位置、同樣大小，換成另一個組合（模擬鏡頭把某幾根手指看錯）。"""
    h = frame.hands[0]
    cx = sum(h.landmarks[i][0] for i in (0, 5, 9, 13, 17)) / 5
    cy = sum(h.landmarks[i][1] for i in (0, 5, 9, 13, 17)) / 5
    return type(frame)(frame.t, (make_hand(finger_pose(mask), center=(cx, cy), size=0.15, hand=h.handedness),),
                       frame.aspect)


def person(rng):
    return dict(size=rng.uniform(0.08, 0.2), hand=rng.choice(["Left", "Right"]), roll=rng.uniform(-0.4, 0.4),
                yaw=rng.uniform(-0.4, 0.4), thumb=rng.choice([T_FIST, T_OPEN]), noise=0.025)


# ---------------------------------------------------------------- 名字、目錄

def test_the_family_is_fifteen_combos_times_three_directions():
    assert len(fs.MASKS) == len(set(fs.MASKS)) == 15 and "0000" not in fs.MASKS
    assert all(len(m) == 4 and set(m) <= {"0", "1"} for m in fs.MASKS)
    assert fs.DIRECTIONS == ("up", "left", "right")
    # 45 種裡 5 種本來就有：四指全開＝武裝滑動、1100 左右＝V 手勢
    assert fs.ALIASES == {"fingers.1111.swipe_up": "motion.swipe_up", "fingers.1111.swipe_left": "motion.swipe_left",
                          "fingers.1111.swipe_right": "motion.swipe_right",
                          "fingers.1100.swipe_left": "motion.v_swipe_left",
                          "fingers.1100.swipe_right": "motion.v_swipe_right"}
    assert len(fs.IDS) == 40 and set(fs.IDS) <= set(BUILTIN_IDS)
    for m in fs.MASKS:
        for d in fs.DIRECTIONS:
            assert fs.resolve(m, d) in BY_ID, (m, d)
            assert fs.parse(fs.gesture_id(m, d)) == (m, d)


def test_catalog_entries_for_the_family():
    rows = {r["id"]: r for r in catalog() if r["category"] == "fingers"}
    assert list(rows) == list(fs.IDS)
    for gid, r in rows.items():
        m, d = fs.parse(gid)
        assert r["category_label"] == "手指組合" and r["hands"] == 1 and r["fires"] and not r["clutch"]
        assert r["params"] == {"hold": 0.2, "cooldown": 0.8}
        assert r["name"] == fs.label(m, d) and fs.mask_label(m) in r["how"]
        if r["risk"] != "low":
            assert r["risk_note"]
    assert rows["fingers.1100.swipe_up"]["name"] == "食指＋中指 上滑"
    assert rows["fingers.0110.swipe_left"]["name"] == "中指＋無名指 左滑"
    # 很難比的組合（無名指單獨、無名指＋小指…）標「高」並說明
    for m in ("0010", "0011", "1010", "0101", "1101", "1011", "0110"):
        assert rows[f"fingers.{m}.swipe_up"]["risk"] == "high" and "很難比" in rows[f"fingers.{m}.swipe_up"]["risk_note"]
    assert rows["fingers.1001.swipe_right"]["risk"] == "low"
    assert len({r["name"] for r in rows.values()}) == len(rows)


def test_registry_knows_the_family_and_explains_bad_names():
    for ok in ("fingers.1100.swipe_up", "left.fingers.0001.swipe_left", "right.fingers.1000.swipe_right",
               "fingers.1111.swipe_up", "right.fingers.1100.swipe_left"):
        assert registry.valid_binding_key(ok), ok
    assert registry.canonical_key("right.fingers.1111.swipe_left") == "right.motion.swipe_left"
    assert registry.canonical_key("fingers.1100.swipe_right") == "motion.v_swipe_right"
    assert registry.look("fingers.1000.swipe_up") == ("arrow-up", "⬆️")
    for bad, why in (("fingers.0000.swipe_up", "至少要伸出一根"), ("fingers.110.swipe_up", "不是四個 0 或 1"),
                     ("fingers.11000.swipe_up", "不是四個 0 或 1"), ("fingers.11a0.swipe_up", "不是四個 0 或 1"),
                     ("fingers.1100.swipe_down", "沒有往下滑"), ("fingers.1100.wave", "方向只有"),
                     ("left.fingers.0000.swipe_left", "至少要伸出一根")):
        assert why in registry.why_not(bad), (bad, registry.why_not(bad))


# ---------------------------------------------------------------- 每個組合、每個方向都觸發得了

@pytest.mark.parametrize("mask,direction", OWN, ids=lambda v: v)
def test_every_combo_and_direction_fires_for_many_people(mask, direction):
    """8 個隨機的人（大小、左右手、手的角度、大拇指收或張、雜訊）：只觸發那一個，而且是那隻手。"""
    gid = fs.gesture_id(mask, direction)
    for seed in range(8):
        rng = random.Random(seed * 97 + int(mask, 2) * 7 + len(direction))
        k = person(rng)
        _, ev = play(swipe(mask, direction, seed=seed, dur=rng.uniform(0.15, 0.3), dist=rng.uniform(2.0, 2.8), **k))
        assert fired(ev, with_hand=True) == [(gid, k["hand"].lower())], (seed, k["hand"], fired(ev))


@pytest.mark.parametrize("direction", fs.DIRECTIONS)
def test_both_hands_at_once_fire_their_own_combo(direction):
    left = swipe("1000", direction, hand="Left", seed=1)
    right = swipe("0001", direction, hand="Right", seed=2)
    frames = [type(a)(a.t, a.hands + b.hands, a.aspect) for a, b in zip(left, right)]
    _, ev = play(frames, enabled=FAMILY)
    assert sorted(fired(ev, with_hand=True)) == sorted([(f"fingers.1000.swipe_{direction}", "left"),
                                                        (f"fingers.0001.swipe_{direction}", "right")])


def test_ring_and_pinky_misread_for_a_few_frames_mid_swipe_still_counts():
    """動態模糊最常把無名指、小指看錯：滑的途中有 3 格看成 1111、2 格看成 1110，照樣算 1100。"""
    frames = swipe("1100", "up", seed=3)
    out = [reshape(f, "1111" if f.t < 0.49 else "1110") if 0.42 <= f.t < 0.52 else f for f in frames]
    assert sum(1 for a, b in zip(frames, out) if a is not b) == 3
    _, ev = play(out, enabled=FAMILY)
    assert fired(ev) == ["fingers.1100.swipe_up"]


def test_motion_blur_vanish_counts():
    p = finger_pose("1001")
    frames = (Script(seed=1).add(0.35, still(p, (0.5, 0.75))).add(0.1, move(p, (0.5, 0.75), (0.5, 0.58)))
              .gone(0.5).build())
    _, ev = play(frames, enabled=FAMILY)
    hits = [e for e in ev if e.phase == "fire"]
    assert [e.name for e in hits] == ["fingers.1001.swipe_up"] and hits[0].data["blur"] is True
    assert hits[0].data["mask"] == "1001" and hits[0].data["direction"] == "up"


# ---------------------------------------------------------------- 不該觸發

def test_flickering_pattern_never_settles_so_nothing_fires():
    """手型每兩格就變一次（1100 ↔ 1110）：停不住，沒有準備好，滑了也不算。"""
    frames = swipe("1100", "up", seed=4)
    out = [reshape(f, "1110") if (i // 2) % 2 else f for i, f in enumerate(frames)]
    _, ev = play(out, enabled=FAMILY)
    assert fired(ev) == []


def test_switching_combos_while_still_swipes_with_the_new_one():
    """停著比 1000，換成 1100 停一下再滑：算 1100（不會被前一個組合的準備搶走）。"""
    one, two = finger_pose("1000"), finger_pose("1100")
    a, b = (0.5, 0.75), (0.5, 0.75 - 2.4 * 0.15)
    frames = (Script(seed=2).add(0.4, still(one, a)).add(0.4, still(two, a)).add(0.2, move(two, a, b))
              .add(0.3, still(two, b)).build())
    _, ev = play(frames, enabled=FAMILY)
    assert fired(ev) == ["fingers.1100.swipe_up"]


def test_slow_drift_is_not_a_swipe():
    p = finger_pose("1100")
    frames = Script(seed=1).add(0.4, still(p, (0.5, 0.75))).add(1.6, move(p, (0.5, 0.75), (0.5, 0.25))).build()
    _, ev = play(frames, enabled=FAMILY)
    assert fired(ev) == []


def test_swiping_without_holding_first_is_ignored():
    p = finger_pose("1000")
    frames = Script(seed=1).add(0.22, move(p, (0.3, 0.5), (0.75, 0.5))).add(0.4, still("fist", (0.75, 0.5))).build()
    _, ev = play(frames, enabled=FAMILY)
    assert fired(ev) == []


@pytest.mark.parametrize("held,meant", [("1000", "0100"), ("1110", "1101"), ("0011", "0001"), ("1001", "1000")])
def test_a_different_combo_held_fires_that_combo_not_this_one(held, meant):
    _, ev = play(swipe(held, "up"), enabled={f"fingers.{meant}.swipe_up"})
    assert fired(ev) == []
    _, ev = play(swipe(held, "up"), enabled=FAMILY)
    assert fired(ev) == [f"fingers.{held}.swipe_up"]


def test_return_stroke_after_a_pause_is_not_the_opposite_swipe():
    p = finger_pose("1000")
    a, b = (0.3, 0.5), (0.3 + 2.4 * 0.15 / ASPECT, 0.5)
    frames = (Script(seed=1).add(0.35, still(p, a)).add(0.2, move(p, a, b)).add(0.3, still(p, b))
              .add(0.2, move(p, b, a)).add(0.4, still(p, a)).build())
    _, ev = play(frames, enabled=FAMILY)
    assert fired(ev) == ["fingers.1000.swipe_right"]


def test_repeated_up_swipes_each_count():
    """往上滑、放下來、停一下、再往上滑：兩次都算（放下來不會擋住下一次）。"""
    p = finger_pose("0001")
    lo, hi = (0.5, 0.75), (0.5, 0.75 - 2.4 * 0.15)
    s = Script(seed=2)
    for _ in range(2):
        s.add(0.35, still(p, lo)).add(0.2, move(p, lo, hi)).add(0.3, still(p, hi)).add(0.35, move(p, hi, lo))
    _, ev = play(s.add(0.3, still(p, lo)).build(), enabled=FAMILY)
    assert fired(ev) == ["fingers.0001.swipe_up", "fingers.0001.swipe_up"]


def test_lowering_the_hand_then_raising_it_is_not_an_up_swipe():
    """停住、手放下（往下：只用掉這次準備）、馬上舉回來：不是往上滑。"""
    p = finger_pose("1100")
    hi, lo = (0.5, 0.3), (0.5, 0.3 + 2.4 * 0.15)
    frames = (Script(seed=1).add(0.35, still(p, hi)).add(0.2, move(p, hi, lo)).add(0.2, move(p, lo, hi))
              .add(0.3, still("fist", hi)).build())
    _, ev = play(frames, enabled=FAMILY)
    assert fired(ev) == []


def test_pinching_hand_is_not_a_finger_combo():
    """OK（大拇指碰食指、其他三根伸直）往上滑：那是捏，不是 0111。"""
    frames = (Script(seed=1).add(0.4, still("ok", (0.5, 0.75))).add(0.2, move("ok", (0.5, 0.75), (0.5, 0.35)))
              .add(0.3, still("ok", (0.5, 0.35))).build())
    _, ev = play(frames, enabled=FAMILY)
    assert fired(ev) == []


def test_a_bound_pose_held_too_long_fires_the_pose_then_the_hand_must_change_shape():
    """比 V 停滿 0.6 秒＝pose.v_sign；手型沒換就往上滑，不會再觸發 1100 上滑（一個動作只算一個手勢）。"""
    p = finger_pose("1100")
    frames = (Script(seed=1).add(1.0, still(p, (0.5, 0.75))).add(0.2, move(p, (0.5, 0.75), (0.5, 0.35)))
              .add(0.3, still(p, (0.5, 0.35))).build())
    _, ev = play(frames, enabled={"pose.v_sign", "fingers.1100.swipe_up"})
    assert fired(ev) == ["pose.v_sign"]


@pytest.mark.parametrize("seed", range(40))
def test_drawing_circles_with_a_pointed_finger_is_not_a_swipe(seed):
    """比食指畫圈（大小、起點、速度、掉格都隨機）：只有畫圈，沒有 1000 的滑動。"""
    rng = random.Random(seed)
    k = dict(size=rng.uniform(0.08, 0.2), hand=rng.choice(["Left", "Right"]), roll=rng.uniform(-0.4, 0.4))
    r, st, cw = rng.uniform(0.8, 2.4), rng.uniform(-math.pi, math.pi), rng.random() < 0.5
    first = (0.5 + r * k["size"] / ASPECT * math.cos(st), 0.5 + r * k["size"] * math.sin(st))
    frames = (Script(seed=seed, noise=0.025).add(0.3, still("point", first, **k))
              .add(rng.uniform(0.6, 1.5), circle("point", (0.5, 0.5), r, cw=cw, start=st, turns=1.1, **k))
              .add(0.3, still("point", first, **k)).build())
    if seed % 2:
        frames = drop_between(frames, 0.4, 1.2, every=3)
    _, ev = play(frames)
    assert fired(ev) == ["motion.circle_cw" if cw else "motion.circle_ccw"]


# ---------------------------------------------------------------- 別名：同一下動作只觸發一次

@pytest.mark.parametrize("direction", fs.DIRECTIONS)
def test_open_hand_swipe_is_the_armed_swipe_only(direction):
    """四指全開＝張開手掌：武裝後滑一下，只有 motion.swipe_*，手指組合不會再觸發一次。"""
    _, ev = play(swipe("1111", direction, thumb=(50.0, 15.0, 10.0, 5.0, 45.0), hold=0.9))
    assert fired(ev) == [f"motion.swipe_{direction}"]


@pytest.mark.parametrize("direction", ["left", "right"])
def test_v_swipe_left_right_fires_once_as_the_v_swipe(direction):
    _, ev = play(swipe("1100", direction))
    assert fired(ev) == [f"motion.v_swipe_{direction}"]


def test_v_swipe_up_is_the_finger_combo():
    _, ev = play(swipe("1100", "up"))
    assert fired(ev) == ["fingers.1100.swipe_up"]


def test_alias_names_in_the_config_become_the_existing_gestures(tmp_path):
    p = write_config(tmp_path / "a.toml", MINI + """
[gestures.bindings]
"fingers.1111.swipe_up" = "play"
"right.fingers.1100.swipe_left" = "next"
""")
    cfg = configmod.load(p)
    assert cfg.bindings == {"motion.swipe_up": "play", "right.motion.v_swipe_left": "next"}
    both = write_config(tmp_path / "b.toml", MINI + """
[gestures.bindings]
"fingers.1111.swipe_up" = "play"
"motion.swipe_up" = "next"
""")
    with pytest.raises(configmod.ConfigError) as e:
        configmod.load(both)
    assert "同一個手勢" in str(e.value)


# ---------------------------------------------------------------- 設定檔、左右手、設定畫面

MINI = """
[[actions]]
id = "play"
type = "hotkey"
label = "播放"
keys = ["playpause"]

[[actions]]
id = "next"
type = "hotkey"
label = "下一首"
keys = ["nexttrack"]

[[actions]]
id = "prev"
type = "hotkey"
label = "上一首"
keys = ["prevtrack"]
"""


def test_per_hand_bindings_resolve(tmp_path):
    p = write_config(tmp_path / "a.toml", MINI + """
[gestures.bindings]
"right.fingers.1000.swipe_right" = "next"
left.fingers.1000.swipe_right = "prev"
fingers.0110.swipe_up = "play"

[gestures.params]
"fingers.0110.swipe_up" = { hold = 0.4 }
""")
    cfg = configmod.load(p)
    assert cfg.resolve_binding("fingers.1000.swipe_right", "right") == "next"
    assert cfg.resolve_binding("fingers.1000.swipe_right", "left") == "prev"
    assert cfg.resolve_binding("fingers.0110.swipe_up", "left") == "play"
    assert cfg.resolve_binding("fingers.0110.swipe_up", "right") == "play"
    assert cfg.resolve_binding("fingers.0110.swipe_left", "right") is None
    assert cfg.bound_gestures() == {"fingers.1000.swipe_right", "fingers.0110.swipe_up"}
    assert cfg.gesture_params == {"fingers.0110.swipe_up": {"hold": 0.4}}


@pytest.mark.parametrize("key", ["fingers.0000.swipe_up", "fingers.110.swipe_up", "fingers.11a0.swipe_left",
                                 "right.fingers.12000.swipe_up", "fingers.1100.swipe_down"])
def test_config_rejects_malformed_combos(tmp_path, key):
    p = write_config(tmp_path / "a.toml", MINI + f'\n[gestures.bindings]\n"{key}" = "play"\n')
    with pytest.raises(configmod.ConfigError) as e:
        configmod.load(p)
    assert "fingers.<四個 0 或 1>" in str(e.value) or "至少要伸出一根" in str(e.value) or "往下" in str(e.value)


def test_params_only_take_hold_and_cooldown(tmp_path):
    p = write_config(tmp_path / "a.toml", MINI + '\n[gestures.params]\n"fingers.1000.swipe_up" = { distance = 2 }\n')
    with pytest.raises(configmod.ConfigError) as e:
        configmod.load(p)
    assert "可用：cooldown, hold" in str(e.value)


def test_finger_swipes_read_the_main_swipe_thresholds():
    """滑多遠：讀主滑動（motion.swipe_up）的參數——調了主滑動，手指組合跟著變。
    快的一下（distance）與完整的一筆（stroke_distance）都要調高才擋得住：跟武裝滑動是同一個裁判。"""
    frames = swipe("1000", "up", dist=2.0)
    _, ev = play(frames, enabled={"fingers.1000.swipe_up"})
    assert fired(ev) == ["fingers.1000.swipe_up"]
    from gesture_toy.gestures.library import EngineConfig
    far = {"motion.swipe_up": {"distance": 2.6, "stroke_distance": 2.6}}
    eng = GestureEngine(EngineConfig(overrides=far), enabled={"fingers.1000.swipe_up"})
    _, ev = play(frames, engine=eng)
    assert fired(ev) == []
    # 同樣的數字，武裝滑動也一樣滑不成（同一套規則）
    a, b = (0.5, 0.75), (0.5, 0.75 - 2.0 * 0.15)
    armed = (Script(seed=1).add(0.7, still("open_palm", a)).add(0.22, move("open_palm", a, b))
             .add(0.4, still("open_palm", b)).build())
    _, ev = play(armed, engine=GestureEngine(EngineConfig(overrides=far), enabled={"motion.swipe_up"}))
    assert fired(ev) == []
    _, ev = play(armed, enabled={"motion.swipe_up"})
    assert fired(ev) == ["motion.swipe_up"]


def test_a_slower_complete_stroke_counts_like_the_armed_swipe():
    """慢一點的一筆（0.8 秒、1.8 個手掌：快的一下的規則不夠快）照「完整的一筆」算，跟武裝滑動一樣好滑。"""
    _, ev = play(swipe("1001", "right", dist=1.8, dur=0.8), enabled=FAMILY)
    hits = [e for e in ev if e.phase == "fire"]
    assert [e.name for e in hits] == ["fingers.1001.swipe_right"] and hits[0].data["rule"] == "stroke"


def test_swiping_up_out_of_the_top_counts():
    """手指先出了畫面上緣、手就不見了（往上滑最常這樣）：還沒走滿一筆也算，跟武裝滑動的「滑出畫面」同一條。"""
    p = finger_pose("1000")
    frames = Script(seed=1).add(0.35, still(p, (0.5, 0.3))).add(0.4, move(p, (0.5, 0.3), (0.5, 0.18))).gone(0.5).build()
    _, ev = play(frames, enabled=FAMILY)
    hits = [e for e in ev if e.phase == "fire"]
    assert [e.name for e in hits] == ["fingers.1000.swipe_up"] and hits[0].data["rule"] == "exit"


def test_a_failed_short_stroke_uses_up_the_hold():
    """往右滑太短（有在試、沒成）、接著把手往左收：不會變成往左滑（這次準備用掉了，要再停一次）。"""
    p = finger_pose("1000")
    a, b = (0.4, 0.5), (0.4 + 0.8 * 0.15 / ASPECT, 0.5)
    c = (0.4 - 1.6 * 0.15 / ASPECT, 0.5)
    frames = (Script(seed=1).add(0.35, still(p, a)).add(0.3, move(p, a, b)).add(0.15, still(p, b))
              .add(0.25, move(p, b, c)).add(0.4, still(p, c)).build())
    _, ev = play(frames, enabled=FAMILY)
    assert fired(ev) == []


def test_a_finger_combo_runs_its_hand_specific_binding_end_to_end(tmp_path, platform):
    """鏡頭那條路（HandTracker → link → 手勢庫）：右手、左手各自跑自己綁的動作。"""
    path = write_config(tmp_path / "actions.toml", MINI + """
[gestures.bindings]
"right.fingers.1000.swipe_right" = "next"
"left.fingers.1000.swipe_right" = "prev"
""")
    rt = Runtime(configmod.load(path), platform, token=TOKEN, port=PORT, home=tmp_path)
    try:
        assert set(rt.engine.enabled) == {"fingers.1000.swipe_right"}
        got = []
        rt.hub.publish = got.append
        for hand, t0 in (("Right", 0.0), ("Left", 3.0)):
            s = Script(seed=5, t0=t0, noise=0.01, variation=0.0)
            p = finger_pose("1000")
            s.add(0.4, still(p, (0.35, 0.5), hand=hand)).add(0.22, move(p, (0.35, 0.5), (0.7, 0.5), hand=hand))
            s.add(0.4, still(p, (0.7, 0.5), hand=hand)).gone(0.5)
            for t, hands in library_frames(s.build()):
                rt._on_frame(t, hands)
        g = [(e["gesture"], e["hand"], e["action"]) for e in got if e["type"] == "gesture"]
        assert g == [("fingers.1000.swipe_right", "right", "next"), ("fingers.1000.swipe_right", "left", "prev")]
    finally:
        rt.shutdown()


def test_settings_accept_the_new_names_and_reject_bad_combos(tmp_path):
    from gesture_toy.settings import SettingsError, Store

    path = write_config(tmp_path / "actions.toml", MINI)
    store = Store(path)
    cfg = store.apply([{"op": "set_bindings", "bindings": {"fingers.1100.swipe_up": "play",
                                                           "left.fingers.0001.swipe_left": "prev",
                                                           "right.fingers.1111.swipe_right": "next"}},
                       {"op": "set_gesture_params", "gesture": "fingers.1100.swipe_up", "values": {"hold": 0.3}}],
                      store.rev())
    assert cfg.bindings == {"fingers.1100.swipe_up": "play", "left.fingers.0001.swipe_left": "prev",
                            "right.motion.swipe_right": "next"}  # 別名寫成正式名稱
    assert cfg.gesture_params == {"fingers.1100.swipe_up": {"hold": 0.3}}
    text = path.read_text(encoding="utf-8")
    assert '"left.fingers.0001.swipe_left" = "prev"' in text and "fingers.1111" not in text
    for bad in ("fingers.0000.swipe_up", "fingers.101.swipe_up", "fingers.10x1.swipe_up", "right.fingers.1100.swipe_down"):
        with pytest.raises(SettingsError):
            store.apply([{"op": "set_bindings", "bindings": {bad: "play"}}], store.rev())


def test_catalog_endpoint_lists_the_family(client):
    data = client.get("/api/gestures", headers=auth()).json()
    rows = [g for g in data["gestures"] if g["category"] == "fingers"]
    assert [g["id"] for g in rows] == list(fs.IDS)
    assert {"id": "fingers", "label": "手指組合"} in data["categories"]
    one = next(g for g in rows if g["id"] == "fingers.1100.swipe_up")
    assert one["bindable"] and not one["two_hands"] and one["limits"]["hold"] == [0.1, 5.0] and one["glyph"] == "⬆️"
    sim = client.post("/api/gestures/right.fingers.1000.swipe_up/simulate", headers=auth())
    assert sim.status_code == 200 and sim.json()["gesture"] == "fingers.1000.swipe_up"
    assert client.post("/api/gestures/fingers.0000.swipe_up/simulate", headers=auth()).status_code == 404


# ---------------------------------------------------------------- 給 UI 的快照

def test_snapshot_shows_the_finger_mask_and_the_hold():
    p = finger_pose("1100")
    eng = GestureEngine(enabled={"fingers.1100.swipe_up"})
    frames = Script(seed=1).add(0.12, still(p)).build()
    play(frames, engine=eng)
    hand = next(h for h in eng.snapshot()["hands"] if h["present"])
    assert hand["mask"] == "1100" and hand["finger_swipe"]["state"] == "holding"
    assert 0 < hand["finger_swipe"]["progress"] < 1
    play(Script(seed=1, t0=frames[-1].t + 1 / 30).add(0.3, still(p)).build(), engine=eng)
    hand = next(h for h in eng.snapshot()["hands"] if h["present"])
    assert hand["finger_swipe"] == {"state": "ready", "mask": "1100"}
    json.dumps(eng.snapshot())
    # 沒綁任何手指組合：還是看得到組合（練習場、手勢盒），但沒有 finger_swipe
    eng2 = GestureEngine(enabled=set())
    play(frames, engine=eng2)
    hand = next(h for h in eng2.snapshot()["hands"] if h["present"])
    assert hand["mask"] == "1100" and "finger_swipe" not in hand


def test_the_family_detector_only_runs_when_one_of_it_is_bound():
    assert "fingers" not in GestureEngine(enabled={"pose.thumbs_up", "motion.swipe_up", "motion.v_swipe_left"})._active
    assert "fingers" in GestureEngine(enabled={"fingers.1000.swipe_up"})._active
    # 只開了 0001 的上滑：比 1000 往上滑不會觸發任何東西
    _, ev = play(swipe("1000", "up"), enabled={"fingers.0001.swipe_up"})
    assert fired(ev) == []


def test_hold_param_is_respected():
    from gesture_toy.gestures.library import EngineConfig

    eng = GestureEngine(EngineConfig(overrides={"fingers.0110.swipe_left": {"hold": 0.8}}), enabled=FAMILY)
    _, ev = play(swipe("0110", "left", hold=0.4), engine=eng)
    assert fired(ev) == []  # 只停了 0.4 秒
    eng = GestureEngine(EngineConfig(overrides={"fingers.0110.swipe_left": {"hold": 0.8}}), enabled=FAMILY)
    _, ev = play(swipe("0110", "left", hold=1.0), engine=eng)
    assert fired(ev) == ["fingers.0110.swipe_left"]


# ---------------------------------------------------------------- 效能

def test_the_whole_family_enabled_costs_far_below_a_millisecond_per_frame():
    frames = []
    t0 = 0.0
    for i, (m, d) in enumerate(OWN[:12]):
        part = swipe(m, d, seed=i, t0=t0)
        frames += part
        t0 = part[-1].t + 1 / 30
    eng = GestureEngine(enabled=FAMILY)
    play(frames[:30], engine=GestureEngine(enabled=FAMILY))  # 暖身
    best = math.inf
    for _ in range(3):
        eng.reset()
        eng.t = 0.0
        start = time.perf_counter()
        for f in frames:
            eng.update(f)
        best = min(best, (time.perf_counter() - start) / len(frames))
    # 很寬的上限（CI 機器可能很慢）；這台實測見 docs/gestures.md「效能」
    assert best < 0.001, best
