"""手勢庫：目錄（單一真理）、參數覆寫的檢查、每個內建手勢都真的觸發得了、效能、CLI、文件、不碰鏡頭套件。"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

from gesture_toy.gestures.library import (BUILTIN_IDS, BY_ID, CATEGORIES, DROPPED, Frame, GestureEngine,
                                          catalog, validate_overrides)
from gesture_toy.gestures.library.__main__ import bench, demo_frames, main, run_demo
from gesture_toy.gestures.library import finger_swipes
from gesture_toy.gestures.library.catalog import RISKS
from gesture_toy.gestures.library.synth import (ASPECT, Script, circle, finger_pose, fired, morph, move, play, still,
                                                wave, zoom)

ROOT = Path(__file__).resolve().parent.parent
LIB = ROOT / "gesture_toy" / "gestures" / "library"
SC = 0.15 / ASPECT
CJK = re.compile(r"[\u4e00-\u9fff]")
L, R = {"hand": "Left"}, {"hand": "Right"}


# ---------------------------------------------------------------- 目錄

def test_catalog_is_json_and_well_formed():
    rows = catalog()
    json.dumps(rows, ensure_ascii=False)
    ids = [r["id"] for r in rows]
    assert len(ids) == len(set(ids)) == len(BUILTIN_IDS)
    for r in rows:
        assert re.fullmatch(r"(pose|motion|two)\.[a-z_]+|fingers\.[01]{4}\.swipe_(up|left|right)", r["id"]), r["id"]
        assert r["category"] in CATEGORIES and r["category_label"] == CATEGORIES[r["category"]]
        assert CJK.search(r["name"]) or r["id"] in ("pose.ok",), r["id"]
        assert CJK.search(r["how"]) and r["uses"], r["id"]
        assert r["risk"] in RISKS and r["risk_label"] == RISKS[r["risk"]]
        assert r["hands"] == (2 if r["id"].startswith("two.") else 1)
        assert all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in r["params"].values()), r["id"]
        assert ("fire" in r["phases"]) == r["fires"]
        if r["risk"] != "low":
            assert r["risk_note"], r["id"]


def test_catalog_has_the_promised_gestures():
    cats = {c: [r["id"] for r in catalog() if r["category"] == c] for c in ("static", "motion", "fingers", "two")}
    assert len(cats["static"]) == 13 and len(cats["motion"]) == 12 and len(cats["two"]) == 5
    # 手指組合：15 種組合 × 上／左／右＝45，扣掉跟武裝滑動（1111）、V 手勢左右滑（1100）是同一下的 5 個
    assert cats["fingers"] == list(finger_swipes.IDS) and len(cats["fingers"]) == 15 * 3 - 5
    assert "two.clap" in DROPPED and "two.clap" not in BY_ID


def test_custom_gestures_appear_in_the_catalog():
    from gesture_toy.gestures.library import CustomGesture
    from gesture_toy.gestures.library.geometry import FEATURE_DIM

    g = CustomGesture("c0ffee01", "我的手勢", "pose", [[0.0] * FEATURE_DIM] * 3, 0.15, {"hold": 0.7, "cooldown": 1.0})
    row = catalog([g])[-1]
    assert row["id"] == "custom.c0ffee01" and row["category"] == "custom" and row["category_label"] == "自訂"
    assert row["name"] == "我的手勢" and row["params"]["hold"] == 0.7
    json.dumps(row, ensure_ascii=False)


# ---------------------------------------------------------------- 覆寫參數的檢查（給 config.py）

def test_validate_overrides_accepts_good_values():
    assert validate_overrides({"pose.fist": {"hold": 1.0}, "motion.swipe_left": {"distance": 2.0, "cooldown": 0}}) == []
    assert validate_overrides({"custom.c1": {"hold": 0.8}}) == []
    assert validate_overrides({"custom.c1": {"hold": 0.8}}, custom_ids=["custom.c1"]) == []


def test_validate_overrides_lists_every_problem():
    errs = validate_overrides({
        "pose.fsit": {"hold": 1.0},
        "pose.fist": {"hodl": 1.0, "hold": 99, "cooldown": "fast"},
        "motion.wave": {"reversals": True},
        "two.spread": 3,
        "custom.zz": {"hold": 1.0},
    }, custom_ids=["custom.c1"])
    text = "\n".join(errs)
    assert len(errs) == 7, errs
    assert "不認得的手勢 'pose.fsit'" in text
    assert "不認得的手勢 'custom.zz'" in text  # 給了自訂手勢清單，就照清單檢查
    assert "沒有參數 'hodl'" in text and "可用：cooldown, hold" in text
    assert "pose.fist.hold = 99" in text
    assert "pose.fist.cooldown：要是數字" in text
    assert "motion.wave.reversals：要是數字" in text
    assert "two.spread：要是一個表格" in text
    assert validate_overrides([]) == ["手勢參數要是一個表格：{手勢 id: {參數: 值}}"]


# ---------------------------------------------------------------- 每一個內建手勢都觸發得了

def _armed(a, b, pose="open_palm"):
    return Script(seed=1).add(0.9, still("open_palm", a)).add(0.2, move(pose, a, b)).add(0.4, still(pose, b)).build()


def _pinch_zoom(a_l, a_r, b_l, b_r):
    return (Script(seed=1).add(0.4, still("pinch", a_l, **L), still("pinch", a_r, **R))
            .add(0.5, move("pinch", a_l, b_l, **L), move("pinch", a_r, b_r, **R)).build())


SCENARIOS = {
    **{f"pose.{p}": (lambda p=p: Script(seed=1).add(2.0, still(p)).build())
       for p in ("open_palm", "fist", "point", "v_sign", "three", "four", "thumbs_up", "thumbs_down", "ok",
                 "pinch", "rock", "call_me", "l_shape")},
    "motion.swipe_up": lambda: _armed((0.5, 0.72), (0.5, 0.25)),
    "motion.swipe_down": lambda: _armed((0.5, 0.28), (0.5, 0.78)),
    "motion.swipe_left": lambda: _armed((0.7, 0.5), (0.25, 0.5)),
    "motion.swipe_right": lambda: _armed((0.3, 0.5), (0.75, 0.5)),
    "motion.push": lambda: Script(seed=1).add(0.9, still("open_palm")).add(0.3, zoom("open_palm", (0.5, 0.5), 0.15, 0.22)).build(),
    "motion.pull": lambda: Script(seed=1).add(0.9, still("open_palm")).add(0.3, zoom("open_palm", (0.5, 0.5), 0.15, 0.1)).build(),
    "motion.circle_cw": lambda: Script(seed=1).add(0.3, still("point", (0.5 + 1.2 * SC, 0.5))).add(1.0, circle("point", (0.5, 0.5), 1.2, cw=True)).build(),
    "motion.circle_ccw": lambda: Script(seed=1).add(0.3, still("point", (0.5 + 1.2 * SC, 0.5))).add(1.0, circle("point", (0.5, 0.5), 1.2, cw=False)).build(),
    "motion.wave": lambda: Script(seed=1).add(0.3, still("open_palm")).add(1.5, wave("open_palm", (0.5, 0.5), 1.0, 2.5)).build(),
    "motion.v_swipe_left": lambda: Script(seed=1).add(0.35, still("v_sign")).add(0.22, move("v_sign", (0.5, 0.5), (0.5 - 2.2 * SC, 0.5))).build(),
    "motion.v_swipe_right": lambda: Script(seed=1).add(0.35, still("v_sign")).add(0.22, move("v_sign", (0.5, 0.5), (0.5 + 2.2 * SC, 0.5))).build(),
    "motion.pinch_drag": lambda: Script(seed=1).add(0.3, still("pinch")).add(0.5, move("pinch", (0.5, 0.5), (0.6, 0.45))).add(0.3, morph("pinch", "open_palm", (0.6, 0.45))).build(),
    "two.zoom": lambda: _pinch_zoom((0.4, 0.5), (0.6, 0.5), (0.15, 0.5), (0.85, 0.5)),
    "two.spread": lambda: _pinch_zoom((0.4, 0.5), (0.6, 0.5), (0.15, 0.5), (0.85, 0.5)),
    "two.together": lambda: _pinch_zoom((0.2, 0.5), (0.8, 0.5), (0.4, 0.5), (0.6, 0.5)),
    "two.both_open": lambda: Script(seed=1).add(1.5, still("open_palm", (0.3, 0.5), **L), still("open_palm", (0.7, 0.5), **R)).build(),
    "two.both_fists": lambda: Script(seed=1).add(1.5, still("fist", (0.3, 0.5), **L), still("fist", (0.7, 0.5), **R)).build(),
}


def _finger_swipe(mask, direction):
    p = finger_pose(mask)
    b = {"up": (0.5, 0.5 - 2.4 * 0.15), "left": (0.5 - 2.4 * SC, 0.5), "right": (0.5 + 2.4 * SC, 0.5)}[direction]
    return Script(seed=1).add(0.35, still(p)).add(0.22, move(p, (0.5, 0.5), b)).add(0.3, still(p, b)).build()


SCENARIOS.update({gid: (lambda m=m, d=d: _finger_swipe(m, d))
                  for gid in finger_swipes.IDS for m, d in [finger_swipes.parse(gid)]})


def test_every_catalog_entry_has_a_scenario():
    assert set(SCENARIOS) == set(BUILTIN_IDS)


@pytest.mark.parametrize("gid", list(BUILTIN_IDS))
def test_every_builtin_gesture_triggers_when_it_alone_is_enabled(gid):
    _, ev = play(SCENARIOS[gid](), enabled={gid})
    mine = [e for e in ev if e.name == gid]
    if BY_ID[gid].fires:
        assert [e.phase for e in mine].count("fire") == 1, [e.phase for e in mine]
    else:
        phases = [e.phase for e in mine]
        assert phases[0] == "start" and "hold" in phases and "fire" not in phases
    assert {e.name for e in ev} <= {gid, "clutch"}  # 只開這一個：不會有別的手勢的事件


# ---------------------------------------------------------------- 效能

def test_per_frame_cost_is_far_below_a_millisecond():
    r = bench(repeat=2)
    # 很寬的上限（CI 機器可能很慢）；實測這台約 30 µs／格
    assert r["mean_us"] < 1000, r
    assert r["p99_us"] < 5000, r


def test_two_hands_with_everything_enabled_is_still_cheap():
    import time

    frames = Script(seed=2).add(3.0, move("open_palm", (0.3, 0.5), (0.35, 0.45), **L),
                                move("pinch", (0.7, 0.5), (0.65, 0.55), **R)).build()
    eng = GestureEngine()
    t0 = time.perf_counter()
    for f in frames:
        eng.update(f)
    per = (time.perf_counter() - t0) / len(frames)
    assert per < 0.002, per


def test_no_hand_frames_cost_almost_nothing():
    import time

    eng = GestureEngine()
    t0 = time.perf_counter()
    for i in range(300):
        eng.update(Frame(i / 30))
    assert (time.perf_counter() - t0) / 300 < 0.0005


# ---------------------------------------------------------------- CLI 與示範

def test_demo_fires_the_expected_sequence(capsys):
    ev = run_demo()
    out = capsys.readouterr().out
    assert fired(ev) == ["pose.thumbs_up", "pose.v_sign", "motion.swipe_right", "motion.circle_cw", "motion.wave",
                         "motion.v_swipe_left", "motion.push", "two.both_open", "two.spread"]
    assert "握拳慢慢晃（不該觸發）" in out and "★" in out
    assert "motion.pinch_drag" in out  # 連續的手勢印 start／end


def test_cli_catalog_and_bench(capsys):
    assert main(["--catalog"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert len(rows) == len(BUILTIN_IDS)
    assert main(["--bench"]) == 0
    assert "mean_us" in json.loads(capsys.readouterr().out)


def test_demo_frames_are_deterministic():
    a, _ = demo_frames()
    b, _ = demo_frames()
    assert [f.hands for f in a[:50]] == [f.hands for f in b[:50]]


# ---------------------------------------------------------------- 規矩

def test_library_never_imports_camera_packages():
    for f in LIB.glob("*.py"):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for n in names:
                assert not n.split(".")[0] in ("cv2", "mediapipe", "numpy"), f"{f.name}: import {n}"


def test_docs_describe_every_gesture():
    doc = (ROOT / "docs" / "gestures.md").read_text(encoding="utf-8")
    for gid in [*BUILTIN_IDS, *DROPPED]:
        assert f"`{gid}`" in doc, gid
    for word in ("GestureEngine", "Frame.from_mediapipe", "start_recording", "finish_recording", "catalog()",
                 "validate_overrides", "snapshot()", "已知限制"):
        assert word in doc, word


def test_time_going_backwards_resets_cleanly():
    eng = GestureEngine()
    play(Script(seed=1, t0=100.0).add(0.4, still("fist")).build(), engine=eng)
    _, ev = play(Script(seed=1, t0=0.0).add(1.2, still("fist")).build(), engine=eng)
    assert fired(ev) == ["pose.fist"]
