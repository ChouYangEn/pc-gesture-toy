"""Runtime：鏡頭管線（合成的手 → 偵測器 → 動作）、顯示／收起、設定熱重載、模型快取。"""

from __future__ import annotations

import hashlib

import pytest

from gesture_toy.gestures import camera as cameramod
from gesture_toy.gestures import model as modelmod
from gesture_toy.gestures.synthetic import frames
from gesture_toy.runtime import WINDOW_TITLE, Runtime

from conftest import TOKEN, wait_for, write_config


@pytest.fixture
def events(runtime, monkeypatch):
    got: list[dict] = []
    real = runtime.hub.publish
    monkeypatch.setattr(runtime.hub, "publish", lambda ev: (got.append(ev), real(ev))[1])
    return got


def feed(rt: Runtime, seq):
    for t, h in seq:
        rt._on_frame(t, h)


def test_gesture_pipeline_fires_the_bound_action(runtime, platform, events):
    feed(runtime, frames([(1.0, (0.3, 0.5), None, "open"), (0.2, (0.3, 0.5), (0.75, 0.5), "open"),
                          (0.3, (0.75, 0.5), None, "open")]))
    assert wait_for(lambda: ("hotkey", ("ctrl", "win", "right")) in platform.calls)
    types = [e["type"] for e in events]
    assert "gesture" in types and "detector" in types and "landmarks" in types
    g = [e for e in events if e["type"] == "gesture"]
    assert len(g) == 1  # 偵測器與手勢庫都看到了這一下，但只有手勢庫會送（tests/test_gesture_link.py）
    assert g[0]["gesture"] == "motion.swipe_right" and g[0]["name"] == "向右滑" and g[0]["action"] == "desktop-next"
    assert wait_for(lambda: any(e["type"] == "action" and e["action_id"] == "desktop-next" for e in events))


def test_landmarks_are_points_only_never_images(runtime, events):
    feed(runtime, frames([(0.3, (0.5, 0.5), None, "open")]))
    lm = [e for e in events if e["type"] == "landmarks" and e.get("points")]
    assert lm
    for e in lm:
        assert set(e) <= {"type", "points", "hands", "aspect", "ts"}
        assert len(e["points"]) == 21 and all(len(p) == 2 for p in e["points"])
        for h in e["hands"]:  # 每隻手也只有座標：21 個點、指標、有沒有捏、是不是張開
            assert set(h) == {"hand", "points", "pointer", "pinch", "open"}
            assert len(h["points"]) == 21 and all(isinstance(v, float) for p in h["points"] for v in p)


def test_preview_off_sends_no_landmarks(example_config, platform, tmp_path, monkeypatch):
    from dataclasses import replace

    cfg = replace(example_config, camera=replace(example_config.camera, preview=False))
    rt = Runtime(cfg, platform, token=TOKEN, port=8765, home=tmp_path)
    got = []
    monkeypatch.setattr(rt.hub, "publish", got.append)
    feed(rt, frames([(0.3, (0.5, 0.5), None, "open")]))
    assert not [e for e in got if e["type"] == "landmarks"]
    rt.shutdown()


def test_swipe_up_summons_the_launcher(runtime, platform, events):
    runtime.ui_visible = False
    feed(runtime, frames([(1.0, (0.5, 0.7), None, "open"), (0.2, (0.5, 0.7), (0.5, 0.25), "open")]))
    assert wait_for(lambda: any(e["type"] == "ui" and e["op"] == "show" for e in events))
    assert runtime.ui_visible
    # 沒有網頁連著（dry-run）→ 會去開一個新視窗
    assert any(c[0] == "launch_browser" for c in platform.calls)


def test_toggle_and_hide(runtime, platform):
    runtime.ui_toggle("hotkey")
    assert runtime.ui_visible is False
    assert ("minimize", WINDOW_TITLE) in platform.calls
    runtime.ui_toggle("hotkey")
    assert runtime.ui_visible is True


def test_browser_none_never_opens_a_window(example_config, platform, tmp_path):
    from dataclasses import replace

    cfg = replace(example_config, app=replace(example_config.app, browser="none"))
    rt = Runtime(cfg, platform, token=TOKEN, port=8765, home=tmp_path)
    rt.ui_show(source="gesture")
    assert not any(c[0] == "launch_browser" for c in platform.calls)
    rt.shutdown()


def test_url_with_token_points_to_localhost(runtime):
    assert runtime.url == f"http://127.0.0.1:8765/?token={TOKEN}"


def test_camera_unavailable_is_reported(runtime, monkeypatch, events):
    monkeypatch.setattr("gesture_toy.runtime.camera_support", lambda: (False, "沒有安裝 cv2"))
    state = runtime.camera_on()
    assert state["state"] == "unavailable" and "cv2" in state["message"]


def test_camera_support_detects_missing_packages(monkeypatch):
    monkeypatch.setattr(cameramod.importlib.util, "find_spec", lambda name: None)
    ok, why = cameramod.camera_support()
    assert not ok and "requirements-camera.txt" in why


def test_fake_camera_runs_and_stops(example_config, platform, tmp_path):
    rt = Runtime(example_config, platform, token=TOKEN, port=8765, home=tmp_path, fake_camera=True)
    try:
        rt.camera_on()
        assert wait_for(lambda: rt.camera_state["state"] == "watching")
        rt.camera_off()
        assert rt.camera_state["state"] == "off"
    finally:
        rt.shutdown()


def test_config_hot_reload(tmp_path, platform):
    from gesture_toy import config as configmod

    path = write_config(tmp_path / "actions.toml", """
[[actions]]
id = "one"
type = "url"
label = "一"
url = "https://example.com/1"
""")
    rt = Runtime(configmod.load(path), platform, token=TOKEN, port=8765, home=tmp_path)
    got = []
    rt.hub.publish = got.append
    assert rt.reload_if_changed() is False

    import os
    import time

    path.write_text(path.read_text(encoding="utf-8") + """
[[actions]]
id = "two"
type = "url"
label = "二"
url = "https://example.com/2"
""", encoding="utf-8")
    os.utime(path, (time.time() + 5, time.time() + 5))
    assert rt.reload_if_changed() is True
    assert "two" in rt.config.actions
    assert got[-1]["type"] == "config"

    path.write_text("[[actions]]\nid = 'broken'\ntype = 'nope'\n", encoding="utf-8")
    os.utime(path, (time.time() + 10, time.time() + 10))
    assert rt.reload_if_changed() is False
    assert "two" in rt.config.actions            # 壞掉的不套用，繼續用舊的
    assert got[-1]["type"] == "config_error" and got[-1]["problems"]
    rt.shutdown()


def test_camera_flag_survives_settings_writes_until_the_file_changes_it(tmp_path, platform, monkeypatch):
    """``--camera off``：第一次存設定（第一次的工具組選擇、任何一次存檔）重新載入，設定檔的 ``enabled = true`` 不能把鏡頭開回來；
    要等設定檔的 ``[camera] enabled`` 自己變了（人明確改了鏡頭的設定）才照設定檔。``--camera on`` 反過來也一樣。"""
    import os
    import time

    from gesture_toy import config as configmod

    body = '[camera]\nenabled = {on}\n\n[[actions]]\nid = "one"\ntype = "url"\nlabel = "一"\nurl = "https://example.com/1"\n'
    path = write_config(tmp_path / "actions.toml", body.format(on="true"))
    rt = Runtime(configmod.load(path), platform, token=TOKEN, port=8765, home=tmp_path)
    calls: list[str] = []
    monkeypatch.setattr(rt, "camera_on", lambda: calls.append("on"))
    monkeypatch.setattr(rt, "camera_off", lambda: calls.append("off"))
    bump = iter(range(5, 100, 5))

    def write(text: str, how: str) -> None:
        path.write_text(text, encoding="utf-8")
        t = time.time() + next(bump)
        os.utime(path, (t, t))
        if how == "settings":
            rt.settings_applied(configmod.load(path))   # 設定畫面寫完檔
        else:
            assert rt.reload_if_changed()               # 檔案監看
    try:
        rt.override_camera(False, file_enabled=True)    # __main__：--camera off
        assert rt.config.camera.enabled is False
        write(body.format(on="true") + '\n[[actions]]\nid = "two"\ntype = "url"\nlabel = "二"\nurl = "https://example.com/2"\n',
              "settings")
        assert "two" in rt.config.actions and rt.config.camera.enabled is False and calls == []
        write(body.format(on="true"), "watch")
        assert rt.config.camera.enabled is False and calls == []
        assert rt.config_public()["camera"]["enabled"] is False
        # 人明確改了鏡頭的設定：從此照設定檔
        write(body.format(on="false"), "settings")
        assert rt.config.camera.enabled is False and calls == []
        write(body.format(on="true"), "watch")
        assert rt.config.camera.enabled is True and calls == ["on"]

        # --camera on（start-camera.bat）、設定檔寫 false：存檔也不關
        calls.clear()
        rt.override_camera(True, file_enabled=True)
        write(body.format(on="false"), "watch")          # 這是「改了」：照設定檔
        assert rt.config.camera.enabled is False and calls == ["off"]
        calls.clear()
        rt.override_camera(True, file_enabled=False)
        write(body.format(on="false") + "\n", "settings")
        assert rt.config.camera.enabled is True and calls == []
    finally:
        rt.shutdown()


# ---------------------------------------------------------------- 模型快取

def test_model_custom_path_must_exist(tmp_path):
    with pytest.raises(FileNotFoundError) as exc:
        modelmod.ensure_model(tmp_path, str(tmp_path / "nope.task"))
    assert isinstance(exc.value, modelmod.ModelError)  # 要人處理的那一種：鏡頭執行緒不自動重試（camera._prepare）
    f = tmp_path / "mine.task"
    f.write_bytes(b"x")
    assert modelmod.ensure_model(tmp_path, str(f)) == f


def test_cached_model_is_used_without_network(tmp_path, monkeypatch):
    data = b"pretend model"
    (tmp_path / modelmod.MODEL_NAME).write_bytes(data)
    monkeypatch.setattr(modelmod, "MODEL_SHA256", hashlib.sha256(data).hexdigest())

    def no_network(*a, **k):
        raise AssertionError("不該連網")

    monkeypatch.setattr(modelmod.urllib.request, "urlopen", no_network)
    assert modelmod.ensure_model(tmp_path).read_bytes() == data


def test_downloaded_model_with_wrong_hash_is_discarded(tmp_path, monkeypatch):
    import io

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(modelmod.urllib.request, "urlopen", lambda *a, **k: Resp(b"tampered"))
    with pytest.raises(modelmod.ModelError) as exc:
        modelmod.ensure_model(tmp_path)
    assert "SHA-256" in str(exc.value)
    assert not (tmp_path / modelmod.MODEL_NAME).exists()
    assert not list(tmp_path.glob("*.part"))


def test_two_hands_bindings_lock_and_practice(runtime, platform, events):
    from gesture_toy.gestures.synthetic import frames2

    # 右手左揮 → 跟不分手的一樣（right.swipe_left 沒綁）
    t = 0.0
    seq = frames2([(1.0, {"right": ((0.7, 0.5), None, "open")}), (0.2, {"right": ((0.7, 0.5), (0.2, 0.5), "open")}),
                   (0.3, {})], t0=t)
    feed(runtime, seq)
    g = [e for e in events if e["type"] == "gesture"]
    assert g[-1]["gesture"] == "motion.swipe_left" and g[-1]["hand"] == "right" and g[-1]["action"] == "desktop-prev"
    assert wait_for(lambda: ("hotkey", ("ctrl", "win", "left")) in platform.calls)
    # 雙手張開停住 → 手勢鎖（預設綁 ui.lock）
    hold = {"left": ((0.3, 0.5), None, "open"), "right": ((0.7, 0.5), None, "open")}
    t = seq[-1][0] + 1.0
    feed(runtime, frames2([(1.4, hold), (0.5, {})], t0=t))
    assert wait_for(lambda: runtime.locked)
    assert any(e["type"] == "lock" and e["locked"] for e in events)
    n = sum(1 for c in platform.calls if c[0] == "hotkey")
    runtime.handle_gesture("swipe_right", "simulate")  # 鎖著：不執行
    assert [e for e in events if e["type"] == "gesture"][-1]["locked"] is True
    runtime.ui_lock("ui")
    # 練習場：只報告，不執行
    runtime.set_panel("practice")
    runtime.handle_gesture("swipe_right", "simulate")
    last = [e for e in events if e["type"] == "gesture"][-1]
    assert last["practice"] is True and last["action"] == "desktop-next"
    import time as _t
    _t.sleep(0.1)
    assert sum(1 for c in platform.calls if c[0] == "hotkey") == n


def test_pinch_events_reach_the_page(runtime, events):
    from gesture_toy.gestures.synthetic import frames2

    feed(runtime, frames2([(0.3, {"right": ((0.6, 0.5), None, "open")}), (0.3, {"right": ((0.6, 0.5), None, "pinch")}),
                           (0.3, {"right": ((0.6, 0.5), None, "open")})]))
    pinches = [(e["hand"], e["down"]) for e in events if e["type"] == "pinch"]
    assert pinches == [("right", True), ("right", False)]
