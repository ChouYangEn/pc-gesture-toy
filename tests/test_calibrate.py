"""校正與空中滑鼠的教學（P12，``gesture_toy/lab/calibrate.py``）。

- 校正的算法：合成的軌跡（擦小窗戶、手放在鍵盤上、停住不動、捏三次、托下巴）→ 量到的值；「該改」與「不該改」各一條。
- 寫設定檔：同一個驗證器、要版本、先備份；請求裡沒有數字；「回到預設」拿掉校正寫的每一個鍵；校正過的值真的接到 presence、
  空中滑鼠、捏的門檻。
- 教學的安全：教學開著時游標在別的視窗上（或我們的視窗不在最前面）＝0 個按下、0 個捲動；在自己的視窗上照常點；
  放開一定送、收掉時沒有按著的鍵；網頁不見 30 秒自己收掉。
全部用 dry-run 的平台與 DryRunMouse：不碰真的鏡頭、不送真的按鍵。
"""

from __future__ import annotations

import math
import random
from dataclasses import replace

import pytest

from conftest import BASE, TOKEN, auth
from gesture_toy import config as configmod
from gesture_toy.gestures.detector import DetectorConfig
from gesture_toy.gestures.hands import HandTracker
from gesture_toy.gestures.presence import Presence, PresenceConfig
from gesture_toy.gestures.synthetic import frames2, hand
from gesture_toy.lab import air_mouse as airmod
from gesture_toy.lab import calibrate as cal
from gesture_toy.platform.browsers import Rect
from gesture_toy.platform.mouse import DryRunMouse
from gesture_toy.runtime import WINDOW_TITLE

R, L = "right", "left"
HAS_SPEEDS = hasattr(airmod, "GAINS") and hasattr(airmod, "SPEEDS")   # P2 的四組增益（併進來之前沒有）


# ================================================================ 合成的樣子

def samples_at(points, palm=0.16, hand_=R, pinch=1.0, fps=30.0, t0=0.0, aspect=4 / 3):
    """一串手掌中心（正規化）→ :class:`calibrate.Sample`（錨點＝手掌中心往上一點：跟食指根一起動）。"""
    return [cal.Sample(t0 + i / fps, hand_, (x, y), (x, y - 0.4 * palm), palm, pinch, aspect) for i, (x, y) in enumerate(points)]


def wipe(cx=0.55, cy=0.62, w=0.22, h=0.16, n=180, seed=1):
    """擦一扇小窗戶：兩個頻率的來回（Lissajous）＋一點手抖。"""
    rng = random.Random(seed)
    return [(cx + w / 2 * math.sin(2 * math.pi * 1.1 * i / 60) + rng.gauss(0, 0.003),
             cy + h / 2 * math.sin(2 * math.pi * 0.7 * i / 60 + 1) + rng.gauss(0, 0.003)) for i in range(n)]


def pinch_series(tight=0.05, rest=0.9, n=3, seed=2):
    """捏三次：放開 → 0.25 秒捏緊 → 停 0.3 秒 → 0.25 秒放開 → 停 0.6 秒（每一格一個拇指到食指的距離）。"""
    rng = random.Random(seed)
    out = [rest + rng.gauss(0, 0.02) for _ in range(15)]
    for _ in range(n):
        out += [rest + (tight - rest) * k / 7 + rng.gauss(0, 0.02) for k in range(8)]
        out += [tight + abs(rng.gauss(0, 0.01)) for _ in range(9)]
        out += [tight + (rest - tight) * k / 7 + rng.gauss(0, 0.02) for k in range(8)]
        out += [rest + rng.gauss(0, 0.02) for _ in range(18)]
    return out


def take_of(step, samples, frames=None):
    t = cal.Take(step, R, 0.0)
    t.samples = list(samples)
    t.frames = frames if frames is not None else len({s.t for s in samples})
    t.done = True
    return t


# ================================================================ 舒服的範圍

def test_region_wraps_where_the_hand_moved_with_room_and_stays_off_the_edges():
    pts = wipe()
    x0, y0, x1, y1 = cal.fit_region(pts)
    xs, ys = sorted(p[0] for p in pts), sorted(p[1] for p in pts)
    assert x0 < xs[int(0.05 * len(xs))] and x1 > xs[int(0.95 * len(xs)) - 1]     # 包住 5%～95%，各邊再放寬
    assert y0 < ys[int(0.05 * len(ys))] and y1 > ys[int(0.95 * len(ys)) - 1]
    assert (x1 - x0) == pytest.approx((xs[-1] - xs[0]) * 1.3, rel=0.15)
    assert min(x0, y0, 1 - x1, 1 - y1) >= cal.REGION_EDGE


def test_region_is_never_smaller_than_the_minimum_or_closer_than_6pct_to_the_frame():
    tiny = cal.fit_region([(0.5 + 0.001 * math.sin(i), 0.5) for i in range(60)])   # 幾乎沒動
    assert tiny[2] - tiny[0] >= cal.REGION_MIN[0] - 1e-9 and tiny[3] - tiny[1] >= cal.REGION_MIN[1] - 1e-9
    corner = cal.fit_region(wipe(cx=0.06, cy=0.95, w=0.08, h=0.05))             # 擠在畫面角落
    assert corner[0] >= cal.REGION_EDGE and corner[3] <= 1 - cal.REGION_EDGE
    assert corner[2] - corner[0] >= cal.REGION_MIN[0] - 1e-9 and corner[3] - corner[1] >= cal.REGION_MIN[1] - 1e-9
    assert cal.fit_region(wipe(n=10)) is None                                     # 點太少：不算


def test_margins_enclose_the_region_because_the_air_mouse_range_is_symmetric():
    region = (0.30, 0.45, 0.80, 0.85)
    mx, my = cal.margins_of(region)
    assert (mx, my) == (0.2, 0.15)
    assert mx <= region[0] and 1 - mx >= region[2] and my <= region[1] and 1 - my >= region[3]
    assert cal.margins_of((0.0, 0.0, 1.0, 1.0)) == (0.0, 0.0)
    assert cal.margins_of((0.45, 0.45, 0.55, 0.55)) == (0.4, 0.4)              # 驗證器的上限


@pytest.mark.skipif(not HAS_SPEEDS, reason="P2 的四組增益還沒併進來")
def test_speed_follows_how_wide_your_comfortable_range_is():
    assert cal.speed_for(5.0) == "small"         # 只轉手腕
    assert cal.speed_for(26.0) == "normal"       # 手肘放桌上、正常的範圍
    assert cal.speed_for(14.0) == "fast"
    assert cal.speed_for(55.0) == "slow"         # 整隻手臂大動作
    widths = [cal.speed_for(w) for w in (4, 8, 15, 30, 60)]
    order = ["small", "fast", "normal", "slow"]
    assert [order.index(s) for s in widths] == sorted(order.index(s) for s in widths)   # 越寬越慢，單調
    # 選出來的那一組：以中等速度移過你的範圍 ≈ 1.2 個螢幕寬（比別的組都近）
    w = 26.0
    got = cal._gain(cal.SWEEP_SPEED, airmod.GAINS[cal.speed_for(w)]) * w
    assert abs(math.log(got / cal.SWEEP)) <= min(abs(math.log(cal._gain(cal.SWEEP_SPEED, airmod.GAINS[s]) * w / cal.SWEEP))
                                                 for s in airmod.SPEEDS) + 1e-9


def test_span_and_usual_palm_come_from_the_moving_hand():
    pts = wipe(w=0.3)
    width = cal.span_cm(pts, 0.16, 4 / 3)
    assert width == pytest.approx(0.3 * 0.95 * 4 / 3 / 0.16 * 9, rel=0.2)
    s = samples_at(pts, palm=0.17)
    assert cal.usual_palm(s) == pytest.approx(0.17)
    assert cal.usual_palm(s[:3]) is None
    assert cal.usual_palm(samples_at(pts, palm=0.95)) is None                  # 不合理的大小：不寫


# ================================================================ 鍵盤帶

def test_keyboard_line_sits_just_above_the_hands_on_the_keyboard():
    s = samples_at([(0.4 + 0.01 * math.sin(i), 0.90) for i in range(60)])
    s += samples_at([(0.65, 0.93)] * 60, hand_=L)                              # 另一隻手比較低：看比較高的那一隻
    line, why = cal.keyboard_line(s, 60)
    assert why == "" and line == pytest.approx(0.87, abs=0.005)


def test_keyboard_line_is_not_set_when_the_keyboard_is_out_of_view_too_high_or_inside_your_range():
    assert cal.keyboard_line([], 60) == (None, "not_seen")                     # 鏡頭看不到鍵盤：不用鍵盤帶
    assert cal.keyboard_line(samples_at([(0.5, 0.9)] * 10), 60)[1] == "not_seen"
    assert cal.keyboard_line(samples_at([(0.5, 0.45)] * 60), 60)[1] == "high"
    assert cal.keyboard_line(samples_at([(0.5, 0.86)] * 60), 60, region_y=0.85)[1] == "overlap"
    assert cal.keyboard_line(samples_at([(0.5, 0.92)] * 60), 60, region_y=0.80)[0] == pytest.approx(0.89)


# ================================================================ 停住不動：抖動 → 平滑

def test_a_steady_hand_keeps_the_default_smoothing_and_a_shaky_one_gets_smoother():
    rng = random.Random(3)
    steady = samples_at([(0.5 + rng.gauss(0, 0.0004), 0.6 + rng.gauss(0, 0.0004)) for _ in range(60)])
    sigma, fps = cal.jitter(steady)
    assert fps == pytest.approx(30.0) and sigma < 0.01
    assert cal.cutoff_for(sigma, fps) is None                                   # 比預設穩：照預設
    shaky = samples_at([(0.5 + rng.gauss(0, 0.006), 0.6 + rng.gauss(0, 0.006)) for _ in range(60)])
    s2, _ = cal.jitter(shaky)
    mc = cal.cutoff_for(s2, fps)
    assert mc is not None and cal.CUTOFF_MIN <= mc < airmod.AirMouseConfig().min_cutoff
    worse = cal.cutoff_for(s2 * 3, fps)
    assert worse is not None and worse <= mc                                     # 越抖越穩（單調）


def test_slow_drift_is_not_jitter():
    drift = samples_at([(0.5 + 0.0015 * i, 0.6 - 0.001 * i) for i in range(60)])   # 慢慢飄（手酸往下掉）
    sigma, _ = cal.jitter(drift)
    assert sigma < 1e-6
    assert cal.jitter(drift[:5]) is None


def test_the_cutoff_model_meets_half_a_pixel_at_rest():
    """模型自己對得上：照它選的截止頻率，白雜訊過一階低通剩下的抖動（精準增益下）≈ 0.5 像素。"""
    sigma, fps = 0.03, 30.0
    mc = cal.cutoff_for(sigma, fps)
    fc = mc * getattr(airmod, "PRECISION_CUTOFF", 1.0)
    alpha = 1 / (1 + fps / (2 * math.pi * fc))
    curve = getattr(airmod, "GAINS", {"normal": (0.012,)})["normal"]
    px = sigma * math.sqrt(alpha / (2 - alpha)) * curve[0] * getattr(airmod, "PRECISION_GAIN", 0.6) * 9 * cal.SCREEN_W
    assert px == pytest.approx(cal.JITTER_PX, rel=0.05) or mc == cal.CUTOFF_MIN


# ================================================================ 捏三次：你自己的門檻

def test_a_typical_pinch_keeps_the_default_thresholds():
    p, why = cal.pinch_thresholds(pinch_series(tight=0.05, rest=0.9))
    assert why == "" and (p.on, p.off) == (0.35, 0.55) and not p.loose
    assert p.tight == pytest.approx(0.05, abs=0.03) and p.rest == pytest.approx(0.9, abs=0.03)


def test_a_lazy_release_lowers_the_release_threshold_below_where_your_fingers_stop():
    """放開時手指只鬆到 0.58（預設的放開 0.55 就在旁邊：一轉手就放不開）→ 放開的門檻比你放開時近，捏住的跟著留遲滯。"""
    p, _ = cal.pinch_thresholds(pinch_series(tight=0.05, rest=0.58))
    assert p.off <= 0.58 - cal.PINCH_MARGIN[0] + 1e-9 and p.off < 0.55
    assert p.off - p.on >= cal.PINCH_GAP - 1e-9 and p.on > p.tight


def test_a_loose_pinch_raises_the_pinch_threshold_and_says_so():
    p, _ = cal.pinch_thresholds(pinch_series(tight=0.3, rest=0.95))
    assert p.on == pytest.approx(0.4, abs=0.03) and p.off == 0.55 and p.loose


def test_pinches_that_do_not_separate_are_not_written():
    assert cal.pinch_thresholds([0.5] * 80)[1] in ("few", "no_pinch")
    assert cal.pinch_thresholds(pinch_series(tight=0.3, rest=0.5))[1] == "no_pinch"
    assert cal.pinch_thresholds(pinch_series(n=1))[1] == "few"
    assert cal.pinch_thresholds(pinch_series()[:20])[1] == "not_seen"


def thumb_at(ratio: float, t: float, at=(0.5, 0.55), size=0.16):
    """一隻手（張開，其他手指不動），拇指尖離食指尖剛好 ``ratio`` 個手掌（捏住≈0.05、放鬆≈0.5～0.6、張開≈1）。"""
    from gesture_toy.gestures.landmarks import HandFrame

    h = hand(at[0], at[1], size, pose="open", handedness=R)
    pts = list(h.points)
    tip = pts[8]
    pts[4] = (tip[0] - ratio * size * 0.6 / h.aspect, tip[1] + ratio * size * 0.8)   # 0.6／0.8：斜下方，長度剛好 ratio 個手掌
    return t, [HandFrame(tuple(pts), aspect=h.aspect, handedness=R)]


def _series_frames(ratios, t0=0.0):
    return [thumb_at(r, t0 + i / 30) for i, r in enumerate(ratios)]


def _lazy_hold(on, off, release_to):
    """捏住 1 秒（拖曳、選）再放開——放開時手指只鬆到 ``release_to``（拇指尖到食指尖，手掌）。回傳放開了沒。"""
    tr = HandTracker(DetectorConfig(pinch_on=on, pinch_off=off))
    ratios = [0.8] * 15 + [0.8 - 0.75 * k / 6 for k in range(7)] + [0.05] * 30
    ratios += [0.05 + (release_to - 0.05) * k / 7 for k in range(8)] + [release_to] * 24
    ends = []
    for t, hs in _series_frames(ratios):
        ends += [e for e in tr.update(t, hs) if e.kind == "pinch_end"]
    return bool(ends)


def test_calibrated_thresholds_let_a_lazy_releaser_end_a_long_pinch():
    """A7 的「lazy」之外的那一半（P1 的「放鬆就算」只管 0.6 秒內的快捏快放）：捏住 1 秒再只鬆到 0.52 個手掌的人，
    預設的門檻（放開 0.55）看不到放開；校正（捏三次，經過 HandFrame 量的）之後用他自己的門檻就看得到。"""
    frames = _series_frames(pinch_series(tight=0.05, rest=0.52))
    vals = [cal.sample_of(t, R, hs[0]).pinch for t, hs in frames]
    p, why = cal.pinch_thresholds(vals)
    assert why == "" and p.off < 0.5 and p.rest == pytest.approx(0.52, abs=0.03)
    assert not _lazy_hold(0.35, 0.55, release_to=0.52)
    assert _lazy_hold(p.on, p.off, release_to=0.52)
    assert _lazy_hold(0.35, 0.55, release_to=0.85)                          # 對照：放開比較開的人，預設本來就看得到


# ================================================================ 托下巴：頭的區域

def test_face_zone_reaches_from_the_top_down_to_your_chin():
    zone, why = cal.face_zone(samples_at([(0.52, 0.42)] * 40))
    assert why == "" and zone == (0.32, 0.0, 0.72, 0.47)
    assert cal.face_zone(samples_at([(0.52, 0.95)] * 40))[1] == "high"
    assert cal.face_zone(samples_at([(0.1, 0.4)] * 40))[0][0] == 0.0            # 夾在畫面裡
    assert cal.face_zone(samples_at([(0.5, 0.4)] * 3))[1] == "not_seen"


# ================================================================ 一步錄完 → 結果

def test_analyze_turns_each_step_into_settings_and_says_why_when_it_cannot():
    reg = cal.analyze(take_of("region", samples_at(wipe())), {})
    assert reg["ok"] and set(reg["values"]) >= {"air_mouse.margin_x", "air_mouse.margin_y", "presence.palm"}
    assert ("air_mouse.speed" in reg["values"]) == HAS_SPEEDS
    kb = cal.analyze(take_of("keyboard", samples_at([(0.5, 0.9)] * 60)), {"region": reg})
    assert kb["ok"] and kb["values"] == {"presence.keyboard_line": 0.87}
    none = cal.analyze(take_of("keyboard", [], frames=60), {"region": reg})
    assert none["ok"] and none["values"] == {"presence.keyboard_line": None} and none["show"]["absent"]
    lost = cal.analyze(take_of("region", samples_at(wipe(n=40)), frames=180), {})
    assert not lost["ok"] and lost["why"] == "not_seen"                          # 只看到 40／180 格
    pin = cal.analyze(take_of("pinch", samples_at([(0.5, 0.6)] * 0)), {})
    assert not pin["ok"]
    face = cal.analyze(take_of("face", samples_at([(0.5, 0.4)] * 40)), {})
    assert face["values"] == {"presence.face_zone": [0.3, 0.0, 0.7, 0.45]}


def test_a_typical_pinch_step_writes_nothing_so_future_defaults_still_apply():
    vals = pinch_series()
    s = [cal.Sample(i / 30, R, (0.5, 0.6), (0.5, 0.55), 0.16, v) for i, v in enumerate(vals)]
    r = cal.analyze(take_of("pinch", s), {})
    assert r["ok"] and r["values"] == {"gestures.pinch_on": None, "gestures.pinch_off": None}


# ================================================================ 錄：鏡頭執行緒只留數字

def _frames_for(points, pose="open", size=0.16, hand_=R, t0=0.0):
    return [(t0 + i / 30, [hand(x, y, size, pose=pose, handedness=hand_)]) for i, (x, y) in enumerate(points)]


def test_a_take_records_only_numbers_from_the_chosen_hand_for_its_seconds():
    tk = cal.Take("region", R, 0.0)
    for t, hs in _frames_for(wipe(n=240)):
        tk.add(t, {h.handedness: h for h in hs})
    assert tk.done and tk.frames == 181                                           # 6 秒（30 fps）
    assert all(isinstance(s, cal.Sample) for s in tk.samples) and len(tk.samples) == 181
    assert all(isinstance(v, (float, str, tuple)) for s in tk.samples for v in vars(s).values())   # 沒有影像、沒有手的物件
    other = cal.Take("still", R, 0.0)
    for t, hs in _frames_for([(0.5, 0.6)] * 90, hand_=L):
        other.add(t, {h.handedness: h for h in hs})                               # 舉的是另一隻手（畫面裡只有一隻）：照樣量
    assert other.samples and other.samples[0].hand == L


def test_a_stalled_camera_still_finishes_the_step():
    tk = cal.Take("keyboard", R, wall=100.0)
    assert not tk.stalled(100.0 + cal.RECORD["keyboard"]) and tk.stalled(100.0 + cal.RECORD["keyboard"] + cal.STALL + 0.1)


# ================================================================ 接進 runtime：錄、存、回到預設

def _ext(runtime):
    runtime.camera_state = {"state": "watching", "message": ""}
    return runtime.ext["calibrate"]


def _record(rt, ext, step, frames, hand_=None):
    ext.record({"step": step, **({"hand": hand_} if hand_ else {})})
    for t, hs in frames:
        rt._on_frame(t, hs)
    return ext.state()


def test_recording_through_the_camera_path_and_saving_writes_the_measured_values(runtime):
    rt = runtime
    ext = _ext(rt)
    st = _record(rt, ext, "region", _frames_for(wipe(n=200)), hand_=L)
    assert st["recording"] is None and st["results"]["region"]["ok"], st["results"]
    st = _record(rt, ext, "keyboard", _frames_for([(0.45, 0.9)] * 70, t0=10.0))
    assert st["results"]["keyboard"]["values"]["presence.keyboard_line"] == pytest.approx(0.87, abs=0.01)
    rev = st["rev"]
    out = ext.apply({"rev": rev, "steps": ["hand", "region", "keyboard"], "hand": L})
    w = out["written"]
    assert w["presence.main_hand"] == L and w["presence.keyboard_line"] == pytest.approx(0.87, abs=0.01)
    assert {"air_mouse.margin_x", "air_mouse.margin_y", "presence.palm"} <= set(w)
    cfg = rt.config
    assert cfg.presence.main_hand == L and cfg.presence.keyboard_line == w["presence.keyboard_line"]
    assert cfg.presence.palm == pytest.approx(0.16, abs=0.01)
    assert cfg.air_mouse.margin_x == w["air_mouse.margin_x"]
    text = cfg.source.read_text(encoding="utf-8")
    assert "keyboard_line" in text and "main_hand" in text
    assert list((cfg.source.parent / "backups").glob("actions-*.toml"))       # 先備份
    assert rt.ext["presence"].core.cfg.keyboard_line == w["presence.keyboard_line"]   # presence 拿到新的值


def test_only_the_steps_you_keep_are_written_and_a_stale_version_is_refused(runtime):
    from gesture_toy.settings import SettingsError

    rt = runtime
    ext = _ext(rt)
    st = _record(rt, ext, "face", _frames_for([(0.5, 0.4)] * 70))
    before = rt.config.source.read_text(encoding="utf-8")
    with pytest.raises(SettingsError):
        ext.apply({"rev": "stale", "steps": ["face"]})
    assert rt.config.source.read_text(encoding="utf-8") == before
    out = ext.apply({"rev": st["rev"], "steps": ["keyboard"]})                  # 沒量 keyboard：什麼都不寫
    assert out["written"] == {} and rt.config.source.read_text(encoding="utf-8") == before
    out = ext.apply({"rev": st["rev"], "steps": ["face"]})
    assert out["written"] == {"presence.face_zone": [0.3, 0.0, 0.7, 0.45]}
    assert rt.config.presence.face_zone == (0.3, 0.0, 0.7, 0.45)


def test_reset_removes_every_calibrated_value(runtime):
    rt = runtime
    ext = _ext(rt)
    _record(rt, ext, "region", _frames_for(wipe(n=200)))
    _record(rt, ext, "face", _frames_for([(0.5, 0.4)] * 70, t0=10.0))
    st = _record(rt, ext, "keyboard", _frames_for([(0.45, 0.9)] * 70, t0=20.0))
    ext.apply({"rev": st["rev"], "steps": ["hand", "region", "keyboard", "face"], "hand": L})
    assert rt.config.presence.keyboard_line and rt.config.presence.face_zone and rt.config.presence.palm
    out = ext.reset({"rev": ext.state()["rev"]})
    cfg = rt.config
    assert cfg.presence.main_hand == "right" and cfg.presence.keyboard_line is None
    assert cfg.presence.face_zone is None and cfg.presence.palm is None
    d = airmod.AirMouseConfig()
    assert (cfg.air_mouse.margin_x, cfg.air_mouse.margin_y) == (d.margin_x, d.margin_y)
    assert (cfg.detector.pinch_on, cfg.detector.pinch_off) == (0.35, 0.55)
    assert "keyboard_line" not in cfg.source.read_text(encoding="utf-8")
    assert ext.state()["results"] == {} and "presence.main_hand" in out["written"]


def test_ops_never_write_an_air_mouse_key_the_validator_does_not_know():
    ops = cal.ops_for({"air_mouse.speed": "small", "air_mouse.margin_x": 0.2, "air_mouse.min_cutoff": 0.5,
                       "presence.palm": 0.2, "gestures.pinch_off": 0.45})
    air = next(o for o in ops if o["section"] == "air_mouse")["values"]
    known = configmod.AIR_FIELDS
    assert set(air) <= set(known)
    assert ("speed" in air) == ("speed" in known) and ("d_cutoff" in air) == ("d_cutoff" in known)
    text = "[presence]\n[air_mouse]\n[gestures]\n"
    for o in ops:   # 每一個值都過得了驗證器
        sec = o["section"]
        lines = "\n".join(f"{k} = {v!r}" if isinstance(v, str) else f"{k} = {v}" for k, v in o["values"].items() if v is not None)
        text = text.replace(f"[{sec}]\n", f"[{sec}]\n{lines.replace(chr(39), chr(34))}\n")
    configmod.parse(text + '[[actions]]\nid = "x"\nlabel = "x"\ntype = "url"\nurl = "https://example.com"\n'
                    '[launcher]\nitems = ["x"]\n')


def test_requests_carry_no_numbers(runtime):
    ext = _ext(runtime)
    for bad in ({"step": "region", "seconds": 60}, {"step": "nope"}, {"step": "region", "hand": "both"}, []):
        with pytest.raises(ValueError):
            ext.record(bad)
    for bad in ({"rev": "x", "steps": ["region"], "values": {"presence.palm": 0.5}}, {"rev": "x", "steps": ["rm -rf"]},
                {"rev": "x", "steps": "region"}):
        with pytest.raises(ValueError):
            ext.apply(bad)
    with pytest.raises(ValueError):
        ext.reset({"rev": "x", "keys": ["presence.palm"]})
    runtime.camera_state = {"state": "off", "message": ""}
    with pytest.raises(LookupError):
        ext.record({"step": "region"})


def test_routes_need_the_token_and_refuse_extra_fields(client):
    assert client.get("/api/calibrate/state").status_code == 401 or client.get("/api/calibrate/state").status_code == 403
    r = client.get("/api/calibrate/state", headers=auth())
    assert r.status_code == 200 and r.json()["steps"] == list(cal.STEPS)
    assert client.post("/api/calibrate/record", json={"step": "region"}, headers=auth()).status_code == 409   # 鏡頭關著
    assert client.post("/api/calibrate/record", json={"step": "x"}, headers=auth()).status_code == 422
    assert client.post("/api/calibrate/cancel", json={"x": 1}, headers=auth()).status_code == 422
    assert client.post("/api/calibrate/cancel", json={}, headers=auth()).status_code == 200
    assert client.post("/api/calibrate/apply", json={"rev": "stale", "steps": ["hand"], "hand": "left"},
                       headers=auth()).status_code == 409
    rev = client.get("/api/calibrate/state", headers=auth()).json()["rev"]
    r = client.post("/api/calibrate/apply", json={"rev": rev, "steps": ["hand"], "hand": "left"}, headers=auth())
    assert r.status_code == 200 and r.json()["written"] == {"presence.main_hand": "left"}
    assert client.post("/api/calibrate/tutorial", json={"on": "yes"}, headers=auth()).status_code == 422
    assert client.get("/api/state", headers=auth()).json()["calibrate"] == {"tutorial": False, "recording": None}


# ================================================================ 校正過的值接到 presence

def _frame(cx, cy, size, t, pose="open"):
    return t, {R: hand(cx, cy, size, pose=pose, handedness=R)}


def _presence_run(cfg, seq):
    from gesture_toy.gestures.presence import Ctx

    p = Presence(cfg)
    out = []
    for t, frames in seq:
        p.update(t, frames, Ctx(mode="nav", consumer="nav"))
        out.append(p.tracks[R].occupied)
    return out


def test_a_hand_that_goes_straight_to_the_chin_is_busy_once_you_have_calibrated_your_palm():
    """4.1：手直接伸到下巴（托腮）、比平常小。沒校正（沒有 ``face_zone``）＝什麼都不擋（2026-12-23 的修正：只在校正過才擋）；
    只有區域：這一次進畫面還沒有自己的中位數，認不出；區域＋``palm``：一開始就是「碰臉」，2 秒後這隻手有了自己的中位數就照它。"""
    zone = (0.3, 0.0, 0.7, 0.45)                                                 # 校正量的頭的區域（沒校正＝沒有「碰臉」這一條）
    seq = [_frame(0.5, 0.35, 0.11, i / 30) for i in range(45)]
    assert not any(_presence_run(PresenceConfig(), seq))                         # 沒校正：什麼都不擋（跟以前一樣）
    assert not any(_presence_run(PresenceConfig(face_zone=zone), seq))           # 只有區域：還沒有這隻手的中位數，認不出
    calibrated = _presence_run(PresenceConfig(face_zone=zone, palm=0.17), seq)
    assert calibrated[20] == "face" and calibrated.count("face") >= 25
    long = [_frame(0.5, 0.35, 0.11, i / 30) for i in range(30 * 6)]
    later = _presence_run(PresenceConfig(face_zone=zone, palm=0.17), long)
    assert later[-1] == ""                                                       # 有了自己的中位數：不再擋（躺著用的人）
    normal = _presence_run(PresenceConfig(face_zone=zone, palm=0.17), [_frame(0.5, 0.7, 0.17, i / 30) for i in range(45)])
    assert not any(normal)                                                       # 平常的大小、在胸前：不擋
    assert not any(_presence_run(PresenceConfig(palm=0.17), seq))                # 只有手掌、沒有區域：不擋


def test_the_calibrated_keyboard_band_pauses_a_typing_hand():
    from gesture_toy.gestures.presence import Ctx

    p = Presence(PresenceConfig(keyboard_line=0.85))
    for i in range(30):
        p.update(i / 30, {R: hand(0.5, 0.9, 0.15, handedness=R)}, Ctx(mode="mouse", consumer="mouse"))
    assert p.tracks[R].keyboard and p.phase == "keyboard"
    for i in range(30, 60):
        p.update(i / 30, {R: hand(0.5, 0.6, 0.15, handedness=R)}, Ctx(mode="mouse", consumer="mouse"))
    assert not p.tracks[R].keyboard and p.state == "engaged"


def test_config_reads_the_calibrated_palm_and_checks_its_range():
    base = '[[actions]]\nid = "x"\nlabel = "x"\ntype = "url"\nurl = "https://example.com"\n[launcher]\nitems = ["x"]\n'
    assert configmod.parse(base + "[presence]\npalm = 0.18\n").presence.palm == 0.18
    assert configmod.parse(base).presence.palm is None
    with pytest.raises(configmod.ConfigError):
        configmod.parse(base + "[presence]\npalm = 2.0\n")


# ================================================================ 教學：只在自己的視窗上點

WIN = Rect(1480, 0, 1920, 1040)   # 側邊欄：主螢幕右邊 440 像素


class Spy:
    def __init__(self):
        self.blocked = []

    def __call__(self, what):
        self.blocked.append(what)


def guard_with(platform, rect=WIN, front=True):
    platform.rects = {WINDOW_TITLE: rect} if rect else {}
    platform.window_visible = front
    inner = DryRunMouse()
    spy = Spy()
    g = cal.GuardMouse(inner, lambda u, v: cal.own_window_at(platform, inner, u, v), spy)
    return g, inner, spy


def test_guard_clicks_only_on_our_own_window(platform):
    g, inner, spy = guard_with(platform)
    g.move(0.9, 0.5)                                    # 在側邊欄上
    g.click("left")
    assert [c[0] for c in inner.calls if c[0] in ("down", "up")] == ["down", "up"] and not spy.blocked
    inner.calls.clear()
    g.move(0.3, 0.5)                                    # 在別的視窗上
    g.click("left")
    g.click("right")
    g.wheel(-120)
    g.scroll(-1)
    g.hscroll(1)
    assert not [c for c in inner.calls if c[0] in ("down", "up", "wheel", "scroll", "hscroll")]
    assert spy.blocked == ["click", "click", "scroll", "scroll", "scroll"]
    assert inner.pos == (0.3, 0.5)                      # 游標照樣動
    assert inner.down == set()


def test_guard_refuses_when_our_window_is_behind_another_or_unknown(platform):
    for rect, front in ((WIN, False), (None, True)):
        g, inner, spy = guard_with(platform, rect, front)
        g.move(0.9, 0.5)
        g.click("left")
        assert inner.down == set() and not [c for c in inner.calls if c[0] == "down"] and spy.blocked == ["click"]
    g, inner, _ = guard_with(platform)
    inner.position = lambda: None                       # 讀不到游標在哪：用最後送的位置；也沒有＝不點
    g.click("left")
    assert not [c for c in inner.calls if c[0] == "down"]


def test_guard_always_releases_what_it_pressed_even_after_leaving_the_window(platform):
    g, inner, _ = guard_with(platform)
    g.move(0.9, 0.5)
    g.button("left", True)                              # 在視窗裡開始拖
    g.move(0.2, 0.5)                                    # 拖出去
    g.button("left", False)                             # 放開一定送
    assert inner.down == set() and ("up", "left") in inner.calls
    g.button("right", False)                            # 沒按過的鍵：不送沒有按下的放開
    assert ("up", "right") not in inner.calls
    g2, inner2, _ = cal.GuardMouse(inner, lambda u, v: False, Spy(), held={"left"}), inner, None
    inner.button("left", True)                          # 裝上之前就按著的（拖曳中開始教學）
    g2.button("left", False)
    assert inner.down == set()


def _air_runtime(runtime):
    rt = runtime
    rt.apply_config(replace(rt.config, air_mouse=replace(rt.config.air_mouse, enabled=True)))
    rt.camera_state = {"state": "watching", "message": ""}
    rt.air_mouse_set(True)
    return rt


def _click(rt, t0, at=(0.5, 0.5), settle=0.8):
    """一隻手進來、對位、拇指碰食指快捏一下、放開、離開。"""
    P = "pinch"
    seq = frames2([(settle, {R: (at, None, "open")}), (0.12, {R: (at, None, P)}), (0.6, {R: (at, None, "open")})], t0=t0)
    for t, hs in seq:
        rt._on_frame(t, hs)
    for i in range(20):
        rt._on_frame(seq[-1][0] + (i + 1) / 30, [])
    return seq[-1][0] + 1.0


def _downs(mouse):
    return [c for c in mouse.calls if c[0] == "down"]


def test_the_air_mouse_clicks_nothing_outside_during_the_tutorial_and_normally_inside(runtime):
    """教學的安全（4.8.2「練習的限制」）：同一個捏，游標在別的視窗上＝0 個按下（說一聲），在 GestureToy 的視窗上＝點得到。"""
    rt = _air_runtime(runtime)
    ext = rt.ext["calibrate"]
    events = []
    real = rt.hub.publish
    rt.hub.publish = lambda ev: (events.append(ev), real(ev))[1]
    rt.platform.rects = {WINDOW_TITLE: WIN}
    rt.platform.window_visible = True
    inner = rt.air.mouse
    inner.pos = (0.2, 0.5)                              # 游標在別的視窗上
    ext.tutorial_on()
    assert rt.air.mouse is ext.guard and rt.public_state()["calibrate"]["tutorial"]
    t = _click(rt, 0.0)
    assert not _downs(inner), inner.calls[-10:]
    assert any(e["type"] == "air_mouse" and e.get("reason") == "outside" for e in events)
    assert ext.state()["tutorial"]["blocked"] >= 1
    inner.calls.clear()
    inner.pos = (0.9, 0.5)                              # 回到我們的視窗上（游標一跳＝presence 當成你動了滑鼠：讓位 1 秒＋對位）
    _click(rt, t + 2.0, settle=2.0)
    assert _downs(inner) and inner.down == set()
    ext.tutorial_off("closed")
    assert rt.air.mouse is inner and inner.down == set()


def test_without_the_tutorial_the_same_pinch_clicks_anywhere(runtime):
    """對照組：不在教學裡，同一個捏在別的視窗上照樣點（空中滑鼠本來就是點哪裡都可以）。"""
    rt = _air_runtime(runtime)
    inner = rt.air.mouse
    inner.pos = (0.2, 0.5)
    _click(rt, 0.0)
    assert _downs(inner)


def test_the_tutorial_ends_by_itself_when_the_page_goes_quiet_and_on_shutdown(runtime, monkeypatch):
    rt = _air_runtime(runtime)
    ext = rt.ext["calibrate"]
    clock = [1000.0]
    monkeypatch.setattr(cal.time, "monotonic", lambda: clock[0])
    ext.tutorial_on()
    clock[0] += cal.TUTORIAL_IDLE - 1
    ext.poll(0)
    assert ext.guard is not None
    ext.tutorial_on()                                   # 網頁說「還開著」
    clock[0] += cal.TUTORIAL_IDLE - 1
    ext.poll(0)
    assert ext.guard is not None
    clock[0] += 2
    ext.poll(0)
    assert ext.guard is None and rt.air.mouse.__class__ is not cal.GuardMouse
    ext.tutorial_on()
    for _ in range(int(cal.TUTORIAL_MAX // (cal.TUTORIAL_IDLE - 1)) + 2):   # 一直說「還開著」也最多 15 分鐘
        clock[0] += cal.TUTORIAL_IDLE - 1
        ext.poll(0)
        if ext.guard is None:
            break
        ext.tutorial_on()
    assert ext.guard is None
    ext.tutorial_on()
    rt.air.mouse.inner.button("left", True)
    ext.guard.pressed.add("left")
    rt.shutdown()
    assert ext.guard is None and rt.air.mouse.down == set()


def test_the_tutorial_route_only_switches_the_guard(client, runtime):
    r = client.post("/api/calibrate/tutorial", json={"on": True}, headers=auth())
    assert r.status_code == 200 and r.json()["on"] is True
    assert isinstance(runtime.air.mouse, cal.GuardMouse)
    assert not runtime.air.active                       # 不會自己開空中滑鼠
    r = client.post("/api/calibrate/tutorial", json={"on": False}, headers=auth())
    assert r.json()["on"] is False and not isinstance(runtime.air.mouse, cal.GuardMouse)
    assert client.post("/api/calibrate/tutorial", json={"on": True, "x": 1, "y": 2}, headers=auth()).status_code == 422
