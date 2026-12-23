"""手勢庫：手的幾何特徵與靜態姿勢的規則分類（單格、沒有時間）。全部用合成的 3D 手。"""

from __future__ import annotations

import collections
import json
import math
import random

import pytest

from gesture_toy.gestures.landmarks import HandFrame
from gesture_toy.gestures.library import Frame, Hand
from gesture_toy.gestures.library.geometry import FEATURE_DIM, HandGeometry
from gesture_toy.gestures.library.poses import POSES, PoseClassifier, _tri
from gesture_toy.gestures.library.synth import make_hand, persona

CATALOG_POSES = [p[5:] for p in POSES]          # open_palm, fist, …
NOT_IN_CATALOG = ["relaxed", "claw", "middle_only", "pinky_only", "gun_side"]


def classify(h: Hand) -> str | None:
    return PoseClassifier().classify(HandGeometry(h))[0]


def random_hand(pose: str, rng: random.Random, *, z: bool = True, spin: float = 1.0) -> Hand:
    """隨機的人、隨機的角度（讚／倒讚的轉動小一點：轉 180° 就是另一個手勢）、大小、左右手、雜訊。"""
    thumbs = pose.startswith("thumbs")
    roll = rng.uniform(-0.45, 0.45) if thumbs else rng.uniform(-0.7, 0.7)
    return make_hand(pose, center=(rng.uniform(0.25, 0.75), rng.uniform(0.25, 0.75)),
                     size=rng.uniform(0.06, 0.25), roll=roll * spin, yaw=rng.uniform(-0.6, 0.6) * spin,
                     pitch=rng.uniform(-0.45, 0.45) * spin, hand=rng.choice(["Left", "Right"]),
                     noise=0.02, rng=rng, who=persona(rng), z=z)


# ---------------------------------------------------------------- 幾何

def test_hand_needs_21_points():
    with pytest.raises(ValueError):
        Hand(((0.0, 0.0, 0.0),) * 20)


def test_hand_accepts_2d_points_and_old_handframe():
    h = Hand.from_points([(0.5, 0.5)] * 21)
    assert h.landmarks[0] == (0.5, 0.5, 0.0)
    old = HandFrame(tuple((0.1 * i, 0.2) for i in range(21)), aspect=16 / 9)
    f = Frame.from_hand_frame(1.5, old)
    assert f.t == 1.5 and len(f.hands) == 1 and f.aspect == pytest.approx(16 / 9)
    assert Frame.from_hand_frame(2.0, None).hands == ()


def test_frame_from_mediapipe_result_without_importing_mediapipe():
    class P:
        def __init__(self, x, y, z):
            self.x, self.y, self.z = x, y, z

    class Cat:
        def __init__(self, name, score):
            self.category_name, self.score = name, score

    class Result:
        hand_landmarks = [[P(0.1, 0.2, 0.01)] * 21, [P(0.7, 0.2, 0.0)] * 21, [P(0.9, 0.9, 0.0)] * 21]
        handedness = [[Cat("Left", 0.9)], [Cat("Right", 0.8)], [Cat("Right", 0.7)]]

    f = Frame.from_mediapipe(3.0, Result(), aspect=16 / 9)
    assert len(f.hands) == 2  # 最多兩隻
    assert f.hands[0].handedness == "Left" and f.hands[0].score == pytest.approx(0.9)
    assert f.hands[0].landmarks[0] == (0.1, 0.2, 0.01)
    empty = Frame.from_mediapipe(3.1, object())
    assert empty.hands == ()


def test_palm_size_follows_hand_size_and_features_do_not():
    small = HandGeometry(make_hand("v_sign", size=0.08))
    big = HandGeometry(make_hand("v_sign", size=0.24))
    assert big.palm / small.palm == pytest.approx(3.0, rel=0.02)
    for f in small.ext:
        assert small.ext[f] == pytest.approx(big.ext[f], abs=1e-6)
    assert small.pinch == pytest.approx(big.pinch, rel=1e-6)


def test_palm_size_is_stable_when_the_hand_tilts():
    # 手往後仰 40°：2D 的「手腕到中指根部」會縮成 0.77 倍，3D 的手掌尺幾乎不變
    flat = HandGeometry(make_hand("open_palm", size=0.15))
    tilted = HandGeometry(make_hand("open_palm", size=0.15, pitch=0.7))
    assert tilted.palm / flat.palm == pytest.approx(1.0, abs=0.03)


def test_canonical_vector_is_invariant_to_rotation_scale_and_hand():
    base = HandGeometry(make_hand("l_shape", size=0.15)).canonical(False)
    assert len(base) == FEATURE_DIM
    for kw, left in (({"roll": 0.6, "size": 0.09}, False), ({"yaw": 0.5, "pitch": -0.3}, False),
                     ({"hand": "Left", "roll": -0.4}, True)):
        v = HandGeometry(make_hand("l_shape", **kw)).canonical(left)
        rms = math.sqrt(sum((a - b) ** 2 for a, b in zip(base, v)) / len(v))
        assert rms < 0.01, (kw, rms)


def test_finger_state_hysteresis():
    assert _tri(None, 0.7) == "ext"
    assert _tri(None, 0.5) == "?"
    assert _tri("ext", 0.5) == "ext"       # 已經伸直：掉到 0.45 以下才離開
    assert _tri("ext", 0.44) == "?"
    assert _tri("curl", 0.5) == "curl"
    assert _tri("curl", 0.56) == "?"


# ---------------------------------------------------------------- 每個姿勢

def test_canonical_poses_are_exact():
    for p in CATALOG_POSES:
        assert classify(make_hand(p)) == f"pose.{p}", p
        assert classify(make_hand(p, hand="Left")) == f"pose.{p}", p


@pytest.mark.parametrize("pose", CATALOG_POSES)
def test_pose_survives_rotation_scale_noise_and_hands(pose):
    rng = random.Random(sum(map(ord, pose)))
    got = collections.Counter(classify(random_hand(pose, rng)) for _ in range(120))
    right = got[f"pose.{pose}"]
    wrong = sum(c for k, c in got.items() if k not in (None, f"pose.{pose}"))
    assert right >= 0.9 * 120, got
    assert wrong <= 0.06 * 120, got  # 認不出來（None）可以；認成別的要很少


def test_confusion_matrix_across_all_static_poses():
    """每個姿勢 150 個隨機樣本的混淆矩陣：對角線 ≥ 90%，任何一格的誤認 ≤ 5%。"""
    rng = random.Random(2026)
    labels = [f"pose.{p}" for p in CATALOG_POSES]
    matrix = {a: collections.Counter() for a in labels}
    for p in CATALOG_POSES:
        for _ in range(150):
            matrix[f"pose.{p}"][classify(random_hand(p, rng))] += 1
    report = json.dumps({a: dict(c) for a, c in matrix.items()}, ensure_ascii=False, indent=0)
    for a in labels:
        assert matrix[a][a] >= 135, report
        for b in labels:
            if b != a:
                assert matrix[a][b] <= 7, f"{a} → {b}\n{report}"


@pytest.mark.parametrize("pose", NOT_IN_CATALOG)
def test_poses_outside_the_catalog_are_mostly_unknown(pose):
    rng = random.Random(7)
    got = collections.Counter(classify(random_hand(pose, rng)) for _ in range(120))
    assert got[None] >= 0.9 * 120, got


def test_upright_poses_work_with_2d_only_input():
    # 舊的鏡頭路徑只給 (x, y)：手大致正對鏡頭時一樣要認得
    rng = random.Random(11)
    for p in CATALOG_POSES:
        if p == "ok":
            continue  # OK 的食指往鏡頭彎，只有 2D 時看不出「碰到」——見 docs/gestures.md 的限制
        hits = sum(classify(random_hand(p, rng, z=False, spin=0.5)) == f"pose.{p}" for _ in range(40))
        assert hits >= 34, (p, hits)


def test_ok_without_depth_degrades_to_unknown_not_to_another_pose():
    rng = random.Random(12)
    got = collections.Counter(classify(random_hand("ok", rng, z=False, spin=0.5)) for _ in range(60))
    assert sum(c for k, c in got.items() if k not in (None, "pose.ok", "pose.pinch")) == 0, got


def test_claw_is_not_a_thumbs_up():
    # 爪子狀的手（手指彎但指尖離手掌很遠）＋大拇指朝上：不是讚
    assert classify(make_hand("claw")) is None


def test_thumbs_up_turned_sideways_is_not_up_or_down():
    h = make_hand("thumbs_up", roll=math.radians(90))
    assert classify(h) is None
