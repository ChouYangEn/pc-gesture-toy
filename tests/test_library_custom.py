"""手勢庫：自訂手勢——錄製流程與提示、辨識沒看過的樣本、拒絕無關的、衝突檢查、JSON 存讀與版本。"""

from __future__ import annotations

import json
import random

import pytest

from gesture_toy.gestures.library import (FEATURE_VERSION, SCHEMA_VERSION, CustomError, CustomGesture, CustomStore,
                                          Frame, GestureEngine, Recorder, RecordingError)
from gesture_toy.gestures.library.custom import build_pose, check_id
from gesture_toy.gestures.library.poses import POSES
from gesture_toy.gestures.library.synth import ASPECT, Script, circle, fired, make_hand, move, persona, play, still

SC = 0.15 / ASPECT
ME = persona(random.Random(7))   # 錄的人跟用的人是同一個人


# ---------------------------------------------------------------- 產生錄製用的畫面

def pose_session(pose: str, n: int = 5, seed: int = 0, hand: str = "Right", per: float = 2.6,
                 who=ME) -> list[Frame]:
    """每一次換個角度、距離、位置，停住 ``per`` 秒（錄製器自己決定什麼時候開始錄、錄多久）。"""
    rng = random.Random(seed)
    out, t = [], 0.0
    for _ in range(n):
        kw = dict(roll=rng.uniform(-0.4, 0.4), yaw=rng.uniform(-0.4, 0.4), pitch=rng.uniform(-0.3, 0.3),
                  size=rng.uniform(0.1, 0.2), center=(rng.uniform(0.35, 0.65), rng.uniform(0.35, 0.65)))
        for _ in range(int(per * 30)):
            out.append(Frame(t, (make_hand(pose, who=who, noise=0.015, rng=rng, hand=hand, **kw),)))
            t += 1 / 30
    return out


def feed(rec: Recorder, frames) -> list[str]:
    msgs = []
    for f in frames:
        st = rec.feed(f)
        if not msgs or msgs[-1] != st["message"]:
            msgs.append(st["message"])
    return msgs


def record_pose(pose: str, existing=(), **kw) -> CustomGesture:
    rec = Recorder("pose", f"我的{pose}", existing=existing)
    feed(rec, pose_session(pose, **kw))
    assert rec.done, rec.status()
    return rec.finish()


CHECK = [(1.0, 1.0, 0.18), (2.0, -2.2, 0.3)]          # 打勾：右下 → 右上
ZED = [(2.0, 0, 0.25), (-2.0, 2.0, 0.3), (2.0, 0, 0.25)]
ELL = [(0, 2.0, 0.25), (2.0, 0, 0.25)]


def stroke_frames(strokes, pose="point", seed=0, n=1, start_still=1.0, jitter=0.1) -> list[Frame]:
    """依筆劃（手掌單位的位移、秒數）畫 n 次，每次前後停住。"""
    rng = random.Random(seed)
    s = Script(seed=seed)
    for _ in range(n):
        x, y = rng.uniform(0.35, 0.45), rng.uniform(0.42, 0.5)
        s.add(start_still, still(pose, (x, y)))
        for dx, dy, dur in strokes:
            nx = x + dx * SC * rng.uniform(1 - jitter, 1 + jitter)
            ny = y + dy * 0.15 * rng.uniform(1 - jitter, 1 + jitter)
            s.add(dur * rng.uniform(0.85, 1.15), move(pose, (x, y), (nx, ny)))
            x, y = nx, ny
        s.add(0.6, still(pose, (x, y)))
    return s.build()


def record_motion(strokes, pose="point", name="打勾", existing=(), start="still") -> CustomGesture:
    rec = Recorder("motion", name, existing=existing, start=start)
    feed(rec, stroke_frames(strokes, pose, n=5))
    assert rec.done, rec.status()
    return rec.finish()


def engine_with(*gs: CustomGesture, enabled=None) -> GestureEngine:
    eng = GestureEngine(enabled=set())
    for g in gs:
        eng.add_custom(g, save=False)
    eng.set_enabled(enabled if enabled is not None else {g.gesture_id for g in gs})
    return eng


def run_fresh(eng: GestureEngine, frames):
    eng.reset()
    _, ev = play(frames, engine=eng)
    return fired(ev)


# ---------------------------------------------------------------- 自訂姿勢

@pytest.fixture(scope="module")
def claw() -> CustomGesture:
    return record_pose("claw")


def test_recorder_walks_the_user_through_each_sample():
    rec = Recorder("pose", "爪子")
    msgs = feed(rec, [Frame(i / 30, ()) for i in range(10)] + pose_session("claw", seed=1))
    assert msgs[0] == "手不在畫面中"
    for i in range(1, 6):
        assert any(m.startswith(f"第 {i}/5 次 OK") for m in msgs), msgs
    assert rec.status()["done"] and rec.status()["can_finish"]
    assert "錄好了" in rec.status()["message"]


def test_custom_pose_definition_contains_only_numbers(claw):
    data = claw.to_json()
    assert data["kind"] == "pose" and data["schema"] == SCHEMA_VERSION
    assert len(data["samples"]) == 5
    assert all(isinstance(v, float) for s in data["samples"] for v in s)
    assert 0.1 <= claw.threshold <= 0.32


def test_custom_pose_recognizes_new_samples(claw):
    eng = engine_with(claw)
    rng = random.Random(42)
    hits = 0
    for i in range(10):
        kw = dict(roll=rng.uniform(-0.5, 0.5), yaw=rng.uniform(-0.4, 0.4), size=rng.uniform(0.08, 0.22),
                  hand="Left" if i % 3 == 0 else "Right")
        frames = Script(seed=100 + i, noise=0.02).add(1.2, still("claw", **kw)).build()
        # Script 的人跟錄的人不一樣：換成同一個人
        frames = [Frame(f.t, (make_hand("claw", who=ME, noise=0.02, rng=rng, **kw),)) for f in frames]
        hits += run_fresh(eng, frames) == [claw.gesture_id]
    assert hits >= 9


@pytest.mark.parametrize("pose", [p[5:] for p in POSES] + ["gun_side", "pinky_only"])
def test_custom_pose_ignores_other_poses(claw, pose):
    eng = engine_with(claw)
    frames = [Frame(i / 30, (make_hand(pose, who=ME, noise=0.02, rng=random.Random(i)),)) for i in range(60)]
    assert run_fresh(eng, frames) == []


def test_builtin_pose_wins_over_a_custom_one(claw):
    # 自訂姿勢只在內建規則認不出來時才比：比讚還是讚
    eng = engine_with(claw, enabled={claw.gesture_id, "pose.thumbs_up"})
    assert run_fresh(eng, Script(seed=1).add(1.2, still("thumbs_up")).build()) == ["pose.thumbs_up"]


def test_recording_a_builtin_pose_is_refused_with_the_reason():
    with pytest.raises(RecordingError) as err:
        record_pose("thumbs_up")
    ids = [c.id for c in err.value.conflicts]
    assert "pose.thumbs_up" in ids
    assert "讚" in str(err.value)
    assert err.value.to_dict()["conflicts"][0]["name"]


def test_hint_warns_during_recording_that_it_looks_builtin():
    rec = Recorder("pose", "像讚")
    msgs = feed(rec, pose_session("thumbs_up", n=1))
    assert any("看起來像內建的「讚」" in m for m in msgs)


def test_recording_the_same_pose_twice_conflicts_with_the_first(claw):
    with pytest.raises(RecordingError) as err:
        record_pose("claw", existing=[claw], seed=5)
    assert [c.id for c in err.value.conflicts] == [claw.gesture_id]


def test_two_different_custom_poses_live_together(claw):
    gun = record_pose("gun_side", existing=[claw], seed=3)
    eng = engine_with(claw, gun)
    assert run_fresh(eng, [Frame(i / 30, (make_hand("gun_side", who=ME),)) for i in range(40)]) == [gun.gesture_id]
    assert run_fresh(eng, [Frame(i / 30, (make_hand("claw", who=ME),)) for i in range(40)]) == [claw.gesture_id]


def test_moving_during_capture_restarts_the_sample():
    rec = Recorder("pose", "爪子")
    frames = Script(seed=1).add(0.6, still("claw", (0.4, 0.5))).add(0.6, move("claw", (0.4, 0.5), (0.7, 0.5))).build()
    msgs = feed(rec, frames)
    assert "手在動，請停住再錄一次" in msgs
    assert rec.count == 0


def test_hand_leaving_during_capture_restarts_the_sample():
    rec = Recorder("pose", "爪子")
    msgs = feed(rec, Script(seed=1).add(0.8, still("claw")).gone(0.5).build())
    assert "手不在畫面中，這一次重來" in msgs and rec.count == 0


def test_changing_pose_during_capture_is_unstable():
    rec = Recorder("pose", "亂變")
    frames = []
    for i in range(60):
        frames.append(Frame(i / 30, (make_hand("open_palm" if (i // 4) % 2 else "fist"),)))
    msgs = feed(rec, frames)
    assert "姿勢不穩定（手指在動），這一次重來" in msgs and rec.count == 0


def test_finish_needs_at_least_three_samples():
    rec = Recorder("pose", "太少")
    feed(rec, pose_session("claw", n=2))
    assert rec.count == 2 and not rec.status()["can_finish"]
    with pytest.raises(RecordingError, match="至少要錄 3 次"):
        rec.finish()


def test_discard_last_sample():
    rec = Recorder("pose", "重錄")
    feed(rec, pose_session("claw", n=2))
    rec.discard_last()
    assert rec.count == 1 and "1/5" in rec.status()["message"]


def test_recorder_rejects_bad_arguments():
    with pytest.raises(CustomError):
        Recorder("dance", "x")
    with pytest.raises(CustomError):
        Recorder("pose", "  ")
    with pytest.raises(CustomError):
        Recorder("motion", "x", start="later")


# ---------------------------------------------------------------- 自訂動作

@pytest.fixture(scope="module")
def check() -> CustomGesture:
    return record_motion(CHECK)


def test_custom_motion_definition(check):
    assert check.kind == "motion" and len(check.samples) == 5
    assert check.params["start"] == "still"
    lo, hi = check.params["duration"]
    assert 0.2 < lo <= hi < 1.0


def test_custom_motion_recognizes_new_demonstrations(check):
    eng = engine_with(check)
    hits = sum(run_fresh(eng, stroke_frames(CHECK, seed=100 + i)) == [check.gesture_id] for i in range(10))
    assert hits >= 9


@pytest.mark.parametrize("name,strokes,pose", [
    ("Z", ZED, "point"), ("L", ELL, "point"), ("swipe", [(2.5, 0, 0.25)], "point"),
    ("same path, open palm", CHECK, "open_palm"), ("same path, too slow", [(1.0, 1.0, 1.0), (2.0, -2.2, 1.4)], "point"),
])
def test_custom_motion_ignores_other_motions(check, name, strokes, pose):
    eng = engine_with(check)
    for i in range(5):
        assert run_fresh(eng, stroke_frames(strokes, pose, seed=200 + i)) == [], (name, i)


def test_custom_motion_ignores_a_drawn_circle(check):
    eng = engine_with(check)
    frames = Script(seed=1).add(1.0, still("point", (0.5 + 1.2 * SC, 0.5))).add(
        1.0, circle("point", (0.5, 0.5), 1.2)).add(0.6, still("point", (0.5 + 1.2 * SC, 0.5))).build()
    assert run_fresh(eng, frames) == []


def test_custom_motion_needs_a_still_start(check):
    # 沒有先停住、一路動過來直接畫：不算（避免隨便動都在比對）
    eng = engine_with(check)
    s = Script(seed=3).add(0.5, move("point", (0.2, 0.3), (0.4, 0.45)))
    x, y = 0.4, 0.45
    for dx, dy, dur in CHECK:
        s.add(dur, move("point", (x, y), (x + dx * SC, y + dy * 0.15)))
        x, y = x + dx * SC, y + dy * 0.15
    s.add(0.6, still("point", (x, y)))
    assert run_fresh(eng, s.build()) == []


def test_recording_a_straight_swipe_conflicts_with_the_builtin_swipe():
    with pytest.raises(RecordingError) as err:
        record_motion([(2.4, 0, 0.25)], pose="open_palm", name="右滑")
    assert "motion.swipe_right" in [c.id for c in err.value.conflicts]


def test_recording_the_same_motion_twice_conflicts(check):
    with pytest.raises(RecordingError) as err:
        record_motion(CHECK, existing=[check])
    assert [c.id for c in err.value.conflicts] == [check.gesture_id]


def test_motion_recorder_says_too_short():
    rec = Recorder("motion", "太短")
    msgs = feed(rec, stroke_frames([(0.6, 0, 0.1)], n=1))
    assert "動作太快／太短，再做一次（動作大一點）" in msgs and rec.count == 0


def test_motion_recorder_reports_progress_and_no_hand():
    rec = Recorder("motion", "打勾")
    msgs = feed(rec, [Frame(i / 30, ()) for i in range(5)] + stroke_frames(CHECK, n=3))
    assert msgs[0] == "手不在畫面中"
    assert any(m.startswith("準備好了") for m in msgs)
    assert any(m.startswith("第 3/5 次 OK") for m in msgs)


def test_clutch_start_motion_needs_an_open_palm_first():
    g = record_motion(CHECK, pose="open_palm", name="張手打勾", start="clutch")
    assert g.params["start"] == "clutch" and g.spec().clutch
    eng = engine_with(g)
    assert run_fresh(eng, stroke_frames(CHECK, "open_palm", seed=300)) == [g.gesture_id]
    # 同樣的動作、但開始前比的是拳頭：不算
    s = stroke_frames(CHECK, "open_palm", seed=301)
    s = [Frame(f.t, (make_hand("fist", center=(0.4, 0.46)),)) if f.t < 0.9 else f for f in s]
    assert run_fresh(eng, s) == []


# ---------------------------------------------------------------- 存檔與版本

def test_store_round_trip_is_utf8_and_atomic(tmp_path, claw, check):
    store = CustomStore(tmp_path / "gestures")
    for g in (claw, check):
        p = store.save(g)
        assert p.name == f"{g.id}.json"
        raw = p.read_bytes().decode("utf-8")
        assert claw.name in raw or check.name in raw  # 中文名字原樣存（不是 \\u 跳脫）
    assert sorted(x.name for x in (tmp_path / "gestures").iterdir()) == sorted([f"{claw.id}.json", f"{check.id}.json"])
    items, errors = store.load_all()
    assert errors == []
    back = {g.id: g for g in items}
    for g in (claw, check):
        b = back[g.id]
        assert (b.name, b.kind, b.params) == (g.name, g.kind, g.params)
        assert b.threshold == pytest.approx(g.threshold, abs=1e-5)
        assert b.samples[0] == pytest.approx(g.samples[0], abs=1e-5)


def test_store_skips_broken_files_and_explains(tmp_path, claw):
    store = CustomStore(tmp_path)
    store.save(claw)
    (tmp_path / "broken.json").write_text("{not json", encoding="utf-8")
    newer = claw.to_json() | {"schema": SCHEMA_VERSION + 1, "id": "newer"}
    (tmp_path / "newer.json").write_text(json.dumps(newer), encoding="utf-8")
    old_features = claw.to_json() | {"feature_version": FEATURE_VERSION - 1, "id": "oldfeat"}
    (tmp_path / "oldfeat.json").write_text(json.dumps(old_features), encoding="utf-8")
    (tmp_path / "renamed.json").write_text(json.dumps(claw.to_json()), encoding="utf-8")
    no_schema = {k: v for k, v in claw.to_json().items() if k != "schema"} | {"id": "noschema"}
    (tmp_path / "noschema.json").write_text(json.dumps(no_schema), encoding="utf-8")
    short = claw.to_json() | {"id": "short", "samples": [[0.1, 0.2]]}
    (tmp_path / "short.json").write_text(json.dumps(short), encoding="utf-8")
    items, errors = store.load_all()
    assert [g.id for g in items] == [claw.id]
    text = "\n".join(errors)
    assert "broken.json" in text
    assert "比較新的版本" in text
    assert "要重錄" in text
    assert "跟檔名對不上" in text
    assert "schema" in text
    assert "長度不對" in text


def test_store_reads_a_file_with_a_bom(tmp_path, claw):
    (tmp_path / f"{claw.id}.json").write_text(json.dumps(claw.to_json(), ensure_ascii=False), encoding="utf-8-sig")
    assert CustomStore(tmp_path).load(claw.id).name == claw.name


def test_ids_cannot_escape_the_folder(tmp_path, claw):
    for bad in ("../evil", "a/b", "A", "", "x" * 40, "a b"):
        with pytest.raises(CustomError):
            check_id(bad)
    with pytest.raises(CustomError):
        CustomStore(tmp_path).path("../../etc/passwd")
    assert check_id("c1a2b3c4") == "c1a2b3c4"


def test_store_delete(tmp_path, claw):
    store = CustomStore(tmp_path)
    store.save(claw)
    assert store.delete(claw.id) is True
    assert store.delete(claw.id) is False
    assert store.load_all() == ([], [])


def test_missing_folder_is_just_empty(tmp_path):
    assert CustomStore(tmp_path / "nope").load_all() == ([], [])


# ---------------------------------------------------------------- 跟引擎接起來

def test_engine_records_saves_and_recognizes(tmp_path):
    eng = GestureEngine(custom_dir=tmp_path)
    rec = eng.start_recording("pose", "爪子")
    assert isinstance(rec, Recorder)
    for f in pose_session("claw"):
        assert eng.update(f) == []  # 錄的時候不觸發任何手勢
    assert eng.snapshot()["recording"]["done"]
    g = eng.finish_recording()
    assert (tmp_path / f"{g.id}.json").is_file()
    assert any(c["id"] == g.gesture_id and c["category"] == "custom" for c in eng.catalog())
    frames = Script(seed=5, t0=1000.0).add(1.2, still("claw")).build()
    frames = [Frame(f.t, (make_hand("claw", who=ME),)) for f in frames]
    _, ev = play(frames, engine=eng)
    assert fired(ev) == [g.gesture_id]
    # 重開一個引擎：從資料夾讀回來
    again = GestureEngine(custom_dir=tmp_path)
    assert g.gesture_id in again.custom and again.custom_errors == []
    assert again.delete_custom(g.gesture_id) is True
    assert not (tmp_path / f"{g.id}.json").exists()


def test_engine_does_not_fire_while_recording():
    eng = GestureEngine()
    eng.start_recording("pose", "隨便")
    _, ev = play(Script(seed=1).add(1.5, still("thumbs_up")).build(), engine=eng)
    assert ev == []
    eng.cancel_recording()
    _, ev = play(Script(seed=1, t0=10).add(1.5, still("thumbs_up")).build(), engine=eng)
    assert fired(ev) == ["pose.thumbs_up"]


def test_engine_finish_without_recording_is_an_error():
    with pytest.raises(CustomError):
        GestureEngine().finish_recording()


def test_engine_keeps_the_recorder_after_a_conflict():
    eng = GestureEngine()
    eng.start_recording("pose", "讚")
    play(pose_session("thumbs_up"), engine=eng)
    with pytest.raises(RecordingError):
        eng.finish_recording()
    assert eng.recorder is not None  # UI 可以讓人重錄或取消


def test_custom_gesture_validates_itself():
    with pytest.raises(CustomError):
        CustomGesture("ok1", "x", "dance", [[0.0]], 0.1)
    with pytest.raises(CustomError):
        CustomGesture("ok1", "x", "pose", [[0.0] * 3], 0.1)
    with pytest.raises(CustomError):
        build_pose("x", [[[0.0] * 79]] * 2)
