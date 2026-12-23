"""手勢庫接上 GestureToy：鏡頭的一格 → 手勢庫 → 綁定；正式名稱與舊名字；只評估有綁的；參數；目錄；錄自訂手勢。

合成的手：舊的 2D 手（``gestures/synthetic.py``）與手勢庫的 3D 手（``library/synth.py``，用 ``synthetic.library_frames``
換成鏡頭送出來的樣子）。不開鏡頭、不送真的按鍵（DryRunPlatform）。
"""

from __future__ import annotations

import json
import random
import time
from dataclasses import replace

import pytest

from gesture_toy import config as configmod
from gesture_toy import paths
from gesture_toy.gestures import link, registry
from gesture_toy.gestures.landmarks import HandFrame
from gesture_toy.gestures.library import BUILTIN_IDS, CATEGORIES
from gesture_toy.gestures.library.synth import Script, make_hand, still
from gesture_toy.gestures.synthetic import frames, frames2, library_frames
from gesture_toy.runtime import Runtime

from conftest import PORT, TOKEN, auth, wait_for, write_config

BOTH = {"left": ((0.3, 0.5), None, "open"), "right": ((0.7, 0.5), None, "open")}


@pytest.fixture
def events(runtime, monkeypatch):
    got: list[dict] = []
    real = runtime.hub.publish
    monkeypatch.setattr(runtime.hub, "publish", lambda ev: (got.append(ev), real(ev))[1])
    return got


def feed(rt: Runtime, seq):
    for t, h in seq:
        rt._on_frame(t, h)


def gestures(events) -> list[dict]:
    return [e for e in events if e["type"] == "gesture"]


def hotkeys(platform) -> list:
    return [c for c in platform.calls if c[0] == "hotkey"]


def held(pose: str, secs: float = 1.6, t0: float = 0.0, hand: str = "Right", seed: int = 3):
    """手勢庫的 3D 手停住一個姿勢（有 z），換成鏡頭送出來的樣子。"""
    s = Script(seed=seed, t0=t0, noise=0.01, variation=0.0)
    s.add(secs, still(pose, (0.55, 0.5), hand=hand)).gone(0.4)
    return library_frames(s.build())


def runtime_with(tmp_path, platform, text: str, **kw) -> Runtime:
    path = write_config(tmp_path / "actions.toml", text)
    return Runtime(configmod.load(path), platform, token=TOKEN, port=PORT, home=tmp_path, **kw)


MINI = """
[[actions]]
id = "play"
type = "hotkey"
label = "播放"
keys = ["playpause"]

[[actions]]
id = "next"
type = "hotkey"
label = "下一個"
keys = ["ctrl", "win", "right"]
"""


# ---------------------------------------------------------------- 一個動作只觸發一次

def test_one_swipe_fires_once(runtime, platform, events):
    """偵測器（畫面用）與手勢庫都看到同一下右揮：只有一個手勢事件、只執行一次。"""
    feed(runtime, frames([(1.0, (0.3, 0.5), None, "open"), (0.2, (0.3, 0.5), (0.75, 0.5), "open"),
                          (0.6, (0.75, 0.5), None, "open"), (0.3, None, None, "open")]))
    assert runtime.detector.hands["right"].detector.last_gesture.gesture == "swipe_right"  # 偵測器也看到了
    g = gestures(events)
    assert [(e["gesture"], e["source"]) for e in g] == [("motion.swipe_right", "gesture")]
    assert wait_for(lambda: hotkeys(platform) == [("hotkey", ("ctrl", "win", "right"))])
    time.sleep(0.1)
    assert hotkeys(platform) == [("hotkey", ("ctrl", "win", "right"))]
    fired = [f for e in events if e["type"] == "detector" for f in e.get("fired", [])]
    assert fired == [{"gesture": "motion.swipe_right", "hand": "right"}]


def test_both_palms_lock_fires_once(runtime, events):
    feed(runtime, frames2([(1.6, BOTH), (0.5, {})]))
    g = gestures(events)
    assert [(e["gesture"], e["hand"], e["action"]) for e in g] == [("two.both_open", None, "ui.lock")]
    assert wait_for(lambda: runtime.locked)
    time.sleep(0.1)
    assert sum(1 for e in events if e["type"] == "lock") == 1


def test_old_and_new_names_bind_the_same_gesture(tmp_path, platform):
    rt = runtime_with(tmp_path, platform, MINI + """
[gestures.bindings]
swipe_right = "next"
""")
    try:
        assert rt.config.bindings == {"motion.swipe_right": "next"}
        assert rt.engine.enabled == ["motion.swipe_right"]
        got = []
        rt.hub.publish = got.append
        feed(rt, frames([(1.0, (0.3, 0.5), None, "open"), (0.2, (0.3, 0.5), (0.75, 0.5), "open"),
                         (0.4, (0.75, 0.5), None, "open")]))
        assert [e["gesture"] for e in got if e["type"] == "gesture"] == ["motion.swipe_right"]
        assert wait_for(lambda: ("hotkey", ("ctrl", "win", "right")) in platform.calls)
    finally:
        rt.shutdown()


# ---------------------------------------------------------------- 名字：正式名稱、舊名字、左右手

def test_registry_knows_every_catalog_gesture_and_the_old_names():
    names = {g.name for g in registry.all_gestures()}
    assert set(BUILTIN_IDS) <= names and len(BUILTIN_IDS) == 30 + 40  # 30 個基本＋40 個手指組合滑動
    assert registry.canonical("swipe_up") == "motion.swipe_up" and registry.canonical("both_palms") == "two.both_open"
    assert registry.canonical_key("right.swipe_left") == "right.motion.swipe_left"
    assert registry.canonical_key("left.pose.fist") == "left.pose.fist"
    for ok in ("pose.thumbs_up", "left.pose.thumbs_up", "right.motion.circle_cw", "two.spread", "swipe_up",
               "right.swipe_left", "both_palms", "custom.c1a2b3c4", "left.custom.my-claw"):
        assert registry.valid_binding_key(ok), ok
    for bad in ("left.two.both_open", "right.both_palms", "motion.pinch_drag", "two.zoom", "pose.nope",
                "middle.pose.fist", "custom.", "custom.../x", "custom.UPPER", "wave"):
        assert not registry.valid_binding_key(bad), bad
    assert "連續" in registry.why_not("motion.pinch_drag") and "兩隻手" in registry.why_not("left.two.both_open")


def test_old_config_keys_keep_working(tmp_path):
    cfg = configmod.load(write_config(tmp_path / "a.toml", MINI + """
[gestures.bindings]
swipe_up = "ui.show"
right.swipe_left = "play"
"left.swipe_left" = "next"
both_palms = "ui.lock"
"""))
    assert cfg.bindings == {"motion.swipe_up": "ui.show", "right.motion.swipe_left": "play",
                            "left.motion.swipe_left": "next", "two.both_open": "ui.lock"}
    assert cfg.resolve_binding("swipe_left", "right") == "play"            # 舊名字查得到
    assert cfg.resolve_binding("motion.swipe_left", "left") == "next"
    assert cfg.resolve_binding("motion.swipe_left") is None               # 不分手的沒綁
    assert cfg.resolve_binding("both_palms") == cfg.resolve_binding("two.both_open") == "ui.lock"
    assert cfg.bound_gestures() == {"motion.swipe_up", "motion.swipe_left", "two.both_open"}


def test_new_and_old_name_for_the_same_gesture_is_an_error():
    with pytest.raises(configmod.ConfigError) as exc:
        configmod.parse(MINI + """
[gestures.bindings]
swipe_up = "play"
"motion.swipe_up" = "next"
"right.swipe_left" = "play"
"right.motion.swipe_left" = "next"
""")
    text = "\n".join(exc.value.problems)
    assert text.count("是同一個手勢") == 2 and "'swipe_up' 是舊名字" in text and "'right.swipe_left' 是舊名字" in text


def test_binding_validation_covers_custom_ids_hands_and_continuous_gestures():
    cfg = configmod.parse(MINI + """
[gestures.bindings]
"pose.thumbs_up" = "play"
"left.pose.v_sign" = "next"
"custom.my-claw" = "play"
"right.custom.c1a2b3c4" = "next"
"two.spread" = "ui.show"
""")
    assert cfg.bindings["custom.my-claw"] == "play" and cfg.bindings["right.custom.c1a2b3c4"] == "next"
    with pytest.raises(configmod.ConfigError) as exc:
        configmod.parse(MINI + """
[gestures.bindings]
"left.two.spread" = "play"
"motion.pinch_drag" = "play"
"custom.Bad_ID!" = "play"
"pose.thumbs_upp" = "play"
"pose.fist" = "ghost"
""")
    text = "\n".join(exc.value.problems)
    assert "不能加 left." in text and "連續的手勢" in text and "自訂手勢的 id" in text
    assert "'pose.thumbs_up'" in text  # 打錯字：是不是 …
    assert "'ghost'" in text


# ---------------------------------------------------------------- 只評估有綁的手勢；設定改了跟著改

def test_only_bound_gestures_are_evaluated(tmp_path, platform):
    rt = runtime_with(tmp_path, platform, MINI)
    try:
        got = []
        rt.hub.publish = got.append
        assert rt.engine.enabled == []
        feed(rt, held("thumbs_up"))
        assert not [e for e in got if e["type"] == "gesture"]          # 沒綁：不評估、不觸發
        assert any(h.get("pose") == "pose.thumbs_up" for e in got if e["type"] == "detector"
                   for h in e["lib"]["hands"])                          # 但畫面還看得到現在比的是讚
    finally:
        rt.shutdown()


def test_enabled_set_follows_hot_reload_and_settings_save(tmp_path, platform):
    import os

    rt = runtime_with(tmp_path, platform, MINI)
    path = rt.config.source
    try:
        assert rt.engine.enabled == []
        path.write_text(MINI + '\n[gestures.bindings]\n"pose.thumbs_up" = "play"\n', encoding="utf-8")
        os.utime(path, (time.time() + 5, time.time() + 5))
        assert rt.reload_if_changed() is True
        assert rt.engine.enabled == ["pose.thumbs_up"]
        got = []
        rt.hub.publish = got.append
        feed(rt, held("thumbs_up", t0=10.0))
        assert [e["gesture"] for e in got if e["type"] == "gesture"] == ["pose.thumbs_up"]
        assert wait_for(lambda: ("hotkey", ("playpause",)) in platform.calls)
        # 設定畫面存檔（同一個驗證器）→ 馬上套用，不等檔案監看
        cfg = rt.store.apply([{"op": "set_bindings", "bindings": {"pose.thumbs_up": None, "left.pose.v_sign": "next"}}],
                             rt.store.rev())
        rt.settings_applied(cfg)
        assert rt.engine.enabled == ["pose.v_sign"]
    finally:
        rt.shutdown()


def test_practice_evaluates_everything_but_never_runs_anything(tmp_path, platform):
    rt = runtime_with(tmp_path, platform, MINI + '\n[gestures.bindings]\n"pose.thumbs_up" = "play"\n')
    try:
        got = []
        rt.hub.publish = got.append
        rt.set_panel("practice")
        assert set(rt.engine.enabled) == set(BUILTIN_IDS)               # 練習場：每個手勢都看
        feed(rt, held("v_sign", t0=0.0) + held("thumbs_up", t0=3.0))
        g = [e for e in got if e["type"] == "gesture"]
        assert [(e["gesture"], e["practice"]) for e in g] == [("pose.v_sign", True), ("pose.thumbs_up", True)]
        assert g[1]["action"] == "play"                                 # 告訴你會做什麼……
        time.sleep(0.15)
        assert not [c for c in platform.calls if c[0] == "hotkey"]      # ……但不做
        rt.set_panel("none")
        assert rt.engine.enabled == ["pose.thumbs_up"]
    finally:
        rt.shutdown()


# ---------------------------------------------------------------- 參數：舊的 [gestures] 數字＋[gestures.params]

def test_params_reach_the_engine(tmp_path, platform):
    rt = runtime_with(tmp_path, platform, MINI + """
[gestures]
swipe_distance = 1.2
both_hold = 1.5

[gestures.params]
"pose.thumbs_up" = { hold = 1.1 }
"motion.swipe_left" = { distance = 2.0 }
""")
    try:
        p = rt.engine.p
        assert p("pose.thumbs_up")["hold"] == 1.1 and p("pose.fist")["hold"] == 0.8      # 沒寫的用目錄的預設
        assert p("motion.swipe_down")["distance"] == 1.2                                 # 舊的 [gestures] 數字
        assert p("motion.swipe_up")["distance"] == pytest.approx(1.2 * rt.config.detector.up_scale)  # 往上打折
        assert p("motion.swipe_left")["distance"] == 2.0                                 # 逐個手勢的優先
        assert p("two.both_open")["hold"] == 1.5
        assert rt.engine.cfg.arm_hold == rt.config.detector.arm_hold
    finally:
        rt.shutdown()


def test_params_are_checked_by_the_library_validator():
    with pytest.raises(configmod.ConfigError) as exc:
        configmod.parse(MINI + """
[gestures.params]
"pose.fist" = { hold = 99 }
"motion.wave" = { reversal = 3 }
"pose.nope" = { hold = 1 }
"custom.c1" = { distance = 1 }
""")
    text = "\n".join(exc.value.problems)
    assert "0.1～5.0" in text and "'reversal'" in text and "'pose.nope'" in text and "'distance'" in text
    cfg = configmod.parse(MINI + '[gestures.params.pose.fist]\nhold = 1.0\n[gestures.params."custom.c1"]\nhold = 0.4\n')
    assert cfg.gesture_params == {"pose.fist": {"hold": 1.0}, "custom.c1": {"hold": 0.4}}


# ---------------------------------------------------------------- 鏡頭的一格：深度、左右手

def test_camera_frames_carry_depth_and_handedness_into_the_library():
    h = make_hand("ok", hand="Left")
    pts = tuple((x, y) for x, y, _ in h.landmarks)
    zs = tuple(z for _, _, z in h.landmarks)
    hf = HandFrame(pts, handedness="left", z=zs, score=0.8)
    f = link.to_frame(1.0, {"left": hf})
    assert f.hands[0].handedness == "Left" and f.hands[0].score == 0.8
    assert [p[2] for p in f.hands[0].landmarks] == list(zs)
    flat = link.to_frame(1.0, {"right": HandFrame(pts)})                # 沒有深度的來源：z 都是 0
    assert all(p[2] == 0.0 for p in flat.hands[0].landmarks) and flat.hands[0].handedness == "Right"
    with pytest.raises(ValueError):
        HandFrame(pts, z=(0.0,) * 5)


def test_ok_needs_depth_and_gets_it_from_the_camera_path(tmp_path, platform):
    rt = runtime_with(tmp_path, platform, MINI + '\n[gestures.bindings]\n"pose.ok" = "play"\n')
    try:
        got = []
        rt.hub.publish = got.append
        feed(rt, held("ok"))
        assert [e["gesture"] for e in got if e["type"] == "gesture"] == ["pose.ok"]
    finally:
        rt.shutdown()


# ---------------------------------------------------------------- GET /api/gestures

def test_catalog_endpoint_shape(client):
    assert client.get("/api/gestures").status_code == 403
    data = client.get("/api/gestures", headers=auth()).json()
    by_id = {g["id"]: g for g in data["gestures"]}
    assert list(by_id)[:len(BUILTIN_IDS)] == list(BUILTIN_IDS)
    assert [c["id"] for c in data["categories"]] == list(CATEGORIES)
    for g in data["gestures"]:
        for key in ("name", "how", "category", "category_label", "hands", "risk", "risk_label", "risk_note",
                    "clutch", "gate", "params", "effective", "limits", "bindable", "two_hands", "icon", "glyph",
                    "evaluated", "aliases"):
            assert key in g, (g["id"], key)
    wave = by_id["motion.wave"]
    assert wave["risk"] == "high" and wave["clutch"] is False and wave["risk_note"]
    assert by_id["motion.swipe_up"]["clutch"] is True
    assert by_id["motion.swipe_up"]["aliases"] == ["swipe_up", "fingers.1111.swipe_up"]  # 舊名字＋手指組合的別名
    assert by_id["two.zoom"]["bindable"] is False and by_id["two.both_open"]["two_hands"] is True
    assert by_id["pose.fist"]["limits"]["hold"] == [0.1, 5.0]
    assert by_id["two.both_open"]["effective"]["hold"] == 1.0           # [gestures] both_hold 的預設
    assert by_id["motion.swipe_up"]["evaluated"] and not by_id["pose.fist"]["evaluated"]
    assert data["bindings"]["motion.swipe_up"] == "ui.show" and data["aliases"]["both_palms"] == "two.both_open"
    assert data["recording"] is None and data["custom_errors"] == []
    st = client.get("/api/state", headers=auth()).json()
    assert st["gesture_meta"]["pose.thumbs_up"]["name"] == "讚" and "lib" in st["detector"]


# ---------------------------------------------------------------- 錄自訂手勢：端點、驗證、存檔

def claw_session(t0: float = 0.0, n: int = 5, pose: str = "claw", seed: int = 0):
    """錄製用：每一次換個角度、距離，停住 2.6 秒（錄製器自己決定什麼時候錄）。"""
    rng = random.Random(seed)
    s = Script(seed=seed, t0=t0, noise=0.012, variation=0.0)
    for _ in range(n):
        kw = dict(roll=rng.uniform(-0.3, 0.3), yaw=rng.uniform(-0.3, 0.3), size=rng.uniform(0.12, 0.18))
        s.add(2.6, still(pose, (rng.uniform(0.4, 0.6), rng.uniform(0.4, 0.6)), **kw))
    return library_frames(s.build())


def watching(rt: Runtime) -> None:
    rt.camera_state = {"state": "watching", "message": ""}  # 假裝鏡頭開著（畫面由測試自己餵）


def post(client, path, body=None):
    return client.post(path, headers=auth(), content=json.dumps(body or {}))


def test_recording_endpoints_need_the_token_and_take_no_commands(client):
    for path in ("/api/gestures/record/start", "/api/gestures/record/discard", "/api/gestures/record/cancel",
                 "/api/gestures/record/finish", "/api/gestures/custom/c1/rename", "/api/gestures/custom/c1/delete"):
        r = client.post(path, headers={"Content-Type": "application/json"}, content=b"{}")
        assert r.status_code == 403, path
        r = client.post(path, headers={"X-GestureToy-Token": TOKEN, "Content-Type": "text/plain"}, content=b"{}")
        assert r.status_code == 415, path


def test_recording_needs_the_camera_and_valid_parameters(client, runtime):
    r = post(client, "/api/gestures/record/start", {"kind": "pose", "name": "爪子"})
    assert r.status_code == 409 and "鏡頭沒開" in r.json()["error"] and "練習場" in r.json()["error"]
    watching(runtime)
    for body in ({"kind": "video", "name": "x"}, {"kind": "pose", "name": ""}, {"kind": "pose", "name": "x" * 30},
                 {"kind": "pose", "name": "x", "samples": 99}, {"kind": "pose", "name": "x", "samples": "5"},
                 {"kind": "motion", "name": "x", "start": "now"}, {"kind": "pose", "name": "x", "argv": ["calc"]}):
        assert post(client, "/api/gestures/record/start", body).status_code == 422, body
    assert post(client, "/api/gestures/record/start", {"kind": "pose", "name": "讚"}).status_code == 409  # 名字撞內建的
    for path in ("discard", "finish"):
        assert post(client, f"/api/gestures/record/{path}").status_code == 409  # 現在沒有在錄
    for gid in ("nope", "..", "C%3A", "UPPER"):
        assert post(client, f"/api/gestures/custom/{gid}/delete").status_code == 404, gid
    assert runtime.engine.recorder is None


def test_record_a_custom_pose_end_to_end(client, runtime, platform, isolated_home):
    watching(runtime)
    r = post(client, "/api/gestures/record/start", {"kind": "pose", "name": "  爪子 ", "samples": 5})
    assert r.status_code == 200 and r.json()["name"] == "爪子" and r.json()["total"] == 5
    assert post(client, "/api/gestures/record/start", {"kind": "pose", "name": "另一個"}).status_code == 409
    got = []
    real = runtime.hub.publish
    runtime.hub.publish = lambda ev: (got.append(ev), real(ev))[1]
    feed(runtime, claw_session())
    rec = [e["lib"]["recording"] for e in got if e["type"] == "detector" and e["lib"].get("recording")]
    msgs = [m for s in rec for m in s["log"]]
    assert any(m.startswith("第 3/5 次 OK") for m in msgs) and rec[-1]["done"]
    assert not [e for e in got if e["type"] == "gesture"]              # 錄的時候什麼都不觸發
    r = post(client, "/api/gestures/record/finish")
    assert r.status_code == 200, r.json()
    g = r.json()
    gid = g["id"]
    assert gid.startswith("custom.") and g["name"] == "爪子" and g["category"] == "custom"
    # 存在使用者資料夾（GESTURE_TOY_HOME／%APPDATA%\GestureToy\gestures），只有數字
    path = paths.gestures_dir() / f"{gid[7:]}.json"
    assert path.parent == isolated_home / "gestures" and path.is_file()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert all(isinstance(v, float) for s in data["samples"] for v in s)
    assert set(data) <= {"schema", "feature_version", "kind", "id", "name", "created", "threshold", "params", "meta",
                         "samples"}
    listing = client.get("/api/gestures", headers=auth()).json()
    mine = next(x for x in listing["gestures"] if x["id"] == gid)
    assert mine["custom"]["kind"] == "pose" and mine["custom"]["samples"] == 5 and mine["evaluated"] is False
    # 綁起來就會觸發（走同一個設定檔驗證器）
    cfg = runtime.store.apply([{"op": "set_bindings", "bindings": {gid: "desktop-next"}}], runtime.store.rev()) \
        if runtime.store and runtime.store.writable()[0] else None
    if cfg is None:  # 範例設定是唯讀的：直接換一份設定
        cfg = replace(runtime.config, bindings={**runtime.config.bindings, gid: "desktop-next"})
    runtime.settings_applied(cfg)
    assert gid in runtime.engine.enabled
    got.clear()
    feed(runtime, claw_session(t0=100.0, n=1, seed=9))
    assert [e["gesture"] for e in got if e["type"] == "gesture"] == [gid]
    assert next(e for e in got if e["type"] == "gesture")["name"] == "爪子"
    # 改名、刪掉
    r = post(client, f"/api/gestures/custom/{gid[7:]}/rename", {"name": "老鷹爪"})
    assert r.status_code == 200 and r.json()["name"] == "老鷹爪"
    assert json.loads(path.read_text(encoding="utf-8"))["name"] == "老鷹爪"
    assert post(client, f"/api/gestures/custom/{gid[7:]}/rename", {"name": "讚"}).status_code == 409
    r = post(client, f"/api/gestures/custom/{gid[7:]}/delete")
    assert r.status_code == 200 and r.json()["bindings"] == [gid] and not path.exists()
    assert gid not in [x["id"] for x in client.get("/api/gestures", headers=auth()).json()["gestures"]]


def test_a_pose_like_a_builtin_is_refused_with_the_clashing_name(client, runtime):
    watching(runtime)
    assert post(client, "/api/gestures/record/start", {"kind": "pose", "name": "我的讚", "samples": 3}).status_code == 200
    feed(runtime, claw_session(pose="thumbs_up", n=3))
    r = post(client, "/api/gestures/record/finish")
    assert r.status_code == 409
    body = r.json()
    assert "讚" in body["error"] and any(c["id"] == "pose.thumbs_up" and c["name"] == "讚" for c in body["conflicts"])
    assert body["recording"]["sample"] == 3                            # 錄到的還在：可以丟掉一次重錄或取消
    r = post(client, "/api/gestures/record/discard")
    assert r.status_code == 200 and r.json()["sample"] == 2
    assert post(client, "/api/gestures/record/cancel").json() == {"cancelled": True}
    assert runtime.engine.recorder is None and not list(paths.gestures_dir().glob("*.json"))


def test_camera_off_cancels_a_recording(runtime):
    watching(runtime)
    runtime.record_start("pose", "爪子")
    runtime.camera_off()
    assert runtime.engine.recorder is None


def test_custom_gestures_survive_a_restart(tmp_path, platform, client, runtime):
    watching(runtime)
    post(client, "/api/gestures/record/start", {"kind": "pose", "name": "爪子"})
    feed(runtime, claw_session())
    gid = post(client, "/api/gestures/record/finish").json()["id"]
    rt2 = runtime_with(tmp_path, platform, MINI + f'\n[gestures.bindings]\n"{gid}" = "play"\n')
    try:
        assert gid in rt2.engine.custom and rt2.engine.enabled == [gid]
        assert rt2.gesture_name(gid) == "爪子"
    finally:
        rt2.shutdown()


def test_a_broken_custom_file_is_skipped_and_reported(tmp_path, platform):
    d = paths.gestures_dir()
    d.mkdir(parents=True, exist_ok=True)
    (d / "broken.json").write_text("{not json", encoding="utf-8")
    rt = runtime_with(tmp_path, platform, MINI)
    try:
        data = rt.gestures_public()
        assert len(data["gestures"]) == len(BUILTIN_IDS) and data["custom_errors"] and "broken.json" in data["custom_errors"][0]
    finally:
        rt.shutdown()
