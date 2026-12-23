"""鏡頭偵測範圍（擁有者：「他似乎只是偵測一個……不可以真的就只偵測一點點範圍喔」）與左右手的綁定。

- 鏡頭：永遠兩隻手、整個畫面（沒有裁切、沒有 ROI、沒有縮小），手出了畫面的點照原樣送；
  只綁一個手勢時另一隻手照樣追蹤。狀態球裡放大的骨架只是畫面。
- 左右手照 ``[camera] mirror`` 換算：mirror 開或關，綁在 ``right.``／``left.`` 的動作都對得上（方向是畫面上的方向）。
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from gesture_toy import config as configmod
from gesture_toy.gestures import camera
from gesture_toy.gestures.library.synth import ASPECT, Script, make_hand, move, still
from gesture_toy.gestures.synthetic import library_frames
from gesture_toy.runtime import Runtime

from conftest import PORT, TOKEN, wait_for, write_config


MINI = """
[[actions]]
id = "next"
type = "hotkey"
label = "下一個"
keys = ["ctrl", "win", "right"]

[[actions]]
id = "play"
type = "hotkey"
label = "播放"
keys = ["playpause"]

[gestures.bindings]
"""


# ---------------------------------------------------------------- 鏡頭：整個畫面、兩隻手

def test_camera_always_tracks_two_hands_on_the_whole_frame():
    opts = camera.landmarker_options(configmod.CameraSettings())
    assert camera.MAX_HANDS == 2 and opts["num_hands"] == 2 and opts["running_mode"] == "VIDEO"
    assert set(opts) == {"running_mode", "num_hands", "min_hand_detection_confidence",
                         "min_hand_presence_confidence", "min_tracking_confidence"}  # 沒有 ROI、裁切之類的設定


def test_camera_feeds_the_whole_frame():
    src = Path(camera.__file__).read_text(encoding="utf-8")
    loop = src[src.index("def _run"):]
    assert not re.search(r"\b(frame|rgb)\[", loop)                 # 沒有切一塊出來
    assert not re.search(r"\bcrop\b|\broi\b", loop, re.I)          # 沒有裁切
    assert "num_hands=" not in loop or "num_hands=MAX_HANDS" in loop


def test_inference_size_scales_the_whole_view_down_and_keeps_its_shape():
    """縮小是等比例縮整個畫面（視野不變，只是像素少），寬最多 INFER_WIDTH；本來就小的不放大。"""
    assert camera.infer_size(1280, 720) == (640, 360)
    assert camera.infer_size(1920, 1080) == (640, 360)
    assert camera.infer_size(640, 480) == (640, 480)
    assert camera.infer_size(320, 240) == (320, 240)
    w, h = camera.infer_size(1280, 960)
    assert w == camera.INFER_WIDTH and abs(w / h - 1280 / 960) < 0.01


def _fake_result(hands):
    """MediaPipe 結果的樣子：[(21 個 (x, y, z), "Left"/"Right")]。"""
    lm = [[SimpleNamespace(x=x, y=y, z=z) for x, y, z in pts] for pts, _ in hands]
    cats = [[SimpleNamespace(category_name=label, score=0.9)] for _, label in hands]
    return SimpleNamespace(hand_landmarks=lm, handedness=cats)


def test_camera_keeps_points_outside_the_frame_and_maps_hands():
    h = make_hand("open_palm", center=(0.5, 0.08), size=0.2)        # 手指出了上緣
    res = _fake_result([(h.landmarks, "Right"), (make_hand(center=(0.2, 0.5), hand="Left").landmarks, "Left")])
    got = camera.hands_from_result(res, 640, 480, mirror=True)
    assert [g.handedness for g in got] == ["left", "right"]         # 翻過的畫面裡 MediaPipe 說 Right＝你的左手
    assert min(y for _, y in got[0].points) < 0                     # 沒有夾回畫面裡
    assert [g.handedness for g in camera.hands_from_result(res, 640, 480, mirror=False)] == ["right", "left"]
    assert [g.handedness for g in camera.hands_from_result(res, 640, 480, mirror=True, swap=True)] == ["right", "left"]
    assert got[0].aspect == pytest.approx(4 / 3) and len(got[0].z) == 21


def test_both_hands_are_tracked_even_with_one_bound_gesture(tmp_path, platform):
    rt = Runtime(configmod.load(write_config(tmp_path / "a.toml", MINI + '"right.motion.swipe_left" = "next"\n')),
                 platform, token=TOKEN, port=PORT, home=tmp_path)
    try:
        assert rt.engine.enabled == ["motion.swipe_left"]
        s = (Script(seed=1, noise=0.01).add(0.6, still("fist", (0.25, 0.6), hand="Left"),
                                            still("open_palm", (0.75, 0.4), hand="Right")))
        for t, hands in library_frames(s.build()):
            rt._on_frame(t, hands)
        lib = rt.engine.snapshot()["hands"]
        assert [h["hand"] for h in lib if h["present"]] == ["left", "right"]   # 兩隻手都看得到
        assert set(rt.detector.last) == {"left", "right"}
    finally:
        rt.shutdown()


# ---------------------------------------------------------------- 左右手的綁定：mirror 開與關



def _camera_sees(frames, mirror: bool):
    """手勢庫的合成手是「自拍視角」（＝mirror 開著、翻過之後的畫面）。mirror 關著時鏡頭看到的是沒翻的畫面：
    x 左右相反。MediaPipe 說的是送進去那張畫面裡看起來的手：翻過的畫面裡你的右手看起來是左手，沒翻的就是你的手
    （2026-12-23 擁有者實機截圖確認）。都走 ``camera.hands_from_result``。"""
    out = []
    for f in frames:
        hands = []
        for h in f.hands:
            pts = h.landmarks if mirror else tuple((1.0 - x, y, z) for x, y, z in h.landmarks)
            mine = h.handedness.capitalize()
            label = ("Left" if mine == "Right" else "Right") if mirror else mine
            hands.append((pts, label))
        out.append((f.t, camera.hands_from_result(_fake_result(hands), 640, 480, mirror)))
    return out


@pytest.mark.parametrize("mirror", [True, False])
def test_per_hand_bindings_resolve_with_mirror_on_and_off(tmp_path, platform, mirror):
    text = MINI + '"right.motion.swipe_left" = "next"\n"left.motion.swipe_left" = "play"\n' \
                  '"right.motion.swipe_right" = "next"\n"left.motion.swipe_right" = "play"\n'
    text += f"\n[camera]\nmirror = {'true' if mirror else 'false'}\n"
    rt = Runtime(configmod.load(write_config(tmp_path / "a.toml", text)), platform, token=TOKEN, port=PORT,
                 home=tmp_path)
    got = []
    rt.hub.publish = got.append
    try:
        a, b = (0.75, 0.55), (0.75 - 2.0 * 0.15 / ASPECT, 0.55)
        # 你的右手往（自拍畫面上的）左滑，左手握拳放在旁邊；接著換左手往左滑
        s = Script(seed=2, noise=0.01)
        s.add(0.8, still("open_palm", a, hand="Right"), still("fist", (0.2, 0.6), hand="Left"))
        s.add(0.3, move("open_palm", a, b, ease=True, hand="Right"), still("fist", (0.2, 0.6), hand="Left"))
        s.add(0.4, still("open_palm", b, hand="Right"), still("fist", (0.2, 0.6), hand="Left")).gone(1.0)
        c, d = (0.4, 0.55), (0.4 - 2.0 * 0.15 / ASPECT, 0.55)
        s.add(0.8, still("open_palm", c, hand="Left")).add(0.3, move("open_palm", c, d, ease=True, hand="Left"))
        s.add(0.4, still("open_palm", d, hand="Left")).gone(0.3)
        for t, hands in _camera_sees(s.build(), mirror):
            rt._on_frame(t, hands)
        g = [(e["gesture"], e["hand"], e["action"]) for e in got if e["type"] == "gesture"]
        # 方向是「畫面上的」：mirror 關著時，畫面沒翻，你往自己的左邊滑在畫面上是往右
        way = "motion.swipe_left" if mirror else "motion.swipe_right"
        assert g == [(way, "right", "next"), (way, "left", "play")]
        assert wait_for(lambda: len([c for c in platform.calls if c[0] == "hotkey"]) == 2)
        time.sleep(0.05)
        assert [c[1] for c in platform.calls if c[0] == "hotkey"] == [("ctrl", "win", "right"), ("playpause",)]
    finally:
        rt.shutdown()


# ---------------------------------------------------------------- 16:9 的完整視野 vs 從中間切出來的 4:3

def test_the_full_16_9_view_sees_the_same_gestures_as_its_4_3_center_crop(tmp_path, platform):
    """擁有者：「偵測的範圍變小很多」。鏡頭現在預設用完整的 16:9（gestures/camera.py 的自動大小），
    舊的 640×480 常常是從它中間切出來的 4:3（左右各少 1/8）。同一串動作在兩種畫面裡觸發的手勢要一模一樣：
    距離都用手掌當尺、x 乘上寬高比（``HandFrame.aspect``），沒有藏著 4:3 的假設。差別只在 16:9 兩邊多了畫面。"""
    text = MINI + '"motion.swipe_up" = "next"\n"motion.swipe_left" = "next"\n"motion.swipe_right" = "play"\n'
    s = Script(seed=3, noise=0.01)
    for a, b in (((0.5, 0.65), (0.5, 0.65 - 2.2 * 0.15)),                      # 上滑
                 ((0.62, 0.55), (0.62 - 2.0 * 0.15 / ASPECT, 0.55)),           # 左滑
                 ((0.38, 0.55), (0.38 + 2.0 * 0.15 / ASPECT, 0.55))):          # 右滑
        s.add(0.8, still("open_palm", a, hand="Right")).add(0.3, move("open_palm", a, b, ease=True, hand="Right"))
        s.add(0.4, still("open_palm", b, hand="Right")).gone(1.0)
    frames = s.build()

    def seen_through(view: str) -> list:
        rt = Runtime(configmod.load(write_config(tmp_path / f"{view}.toml", text)), platform, token=TOKEN, port=PORT,
                     home=tmp_path)
        got: list[dict] = []
        rt.hub.publish = got.append
        try:
            for f in frames:
                hands = []
                for h in f.hands:  # 4:3 的畫面是 16:9 中間那 3/4：x' = 1/8 + 3/4·x，z 跟著 x 的尺度
                    pts = h.landmarks if view == "crop" else tuple((0.125 + 0.75 * x, y, 0.75 * z)
                                                                   for x, y, z in h.landmarks)
                    hands.append((pts, h.handedness))
                size = (640, 480) if view == "crop" else (1280, 720)
                rt._on_frame(f.t, camera.hands_from_result(_fake_result(hands), *size, mirror=True))
            return [(e["gesture"], e["hand"]) for e in got if e["type"] == "gesture"]
        finally:
            rt.shutdown()

    crop, wide = seen_through("crop"), seen_through("wide")
    assert [g for g, _ in crop] == ["motion.swipe_up", "motion.swipe_left", "motion.swipe_right"]
    assert wide == crop

    # 更嚴的：手勢庫量到的手掌大小、手掌中心（換成手掌當尺）兩種畫面完全一樣（只差一個平移）
    from gesture_toy.gestures import link
    from gesture_toy.gestures.library.geometry import HandGeometry

    def geometry(view: str, f) -> HandGeometry:
        h = f.hands[0]
        pts = h.landmarks if view == "crop" else tuple((0.125 + 0.75 * x, y, 0.75 * z) for x, y, z in h.landmarks)
        size = (640, 480) if view == "crop" else (1280, 720)
        hf = camera.hands_from_result(_fake_result([(pts, h.handedness)]), *size, mirror=True)[0]
        fr = link.to_frame(f.t, {"right": hf})
        return HandGeometry(fr.hands[0], fr.aspect)

    shown = [f for f in frames if f.hands]
    first = (geometry("crop", shown[0]), geometry("wide", shown[0]))
    shift = first[1].center[0] - first[0].center[0]
    for f in shown[::7]:
        a, b = geometry("crop", f), geometry("wide", f)
        assert b.palm == pytest.approx(a.palm, rel=1e-6)
        assert b.center[0] - a.center[0] == pytest.approx(shift, abs=1e-6) and b.center[1] == pytest.approx(a.center[1])
