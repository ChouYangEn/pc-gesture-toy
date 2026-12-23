"""滑動好不好滑（擁有者：「往上拉超級困難」）。

- 比較像真人的滑動（``library/realistic.py``：慢、短、斜、手指放鬆、手很大、滑出畫面）走跟鏡頭一樣的路
  （``swipelab.play``）：預設靈敏度的成功率下限、日常動作（抓頭、拿杯子、揮手、放下手…）的誤觸上限。
- ``strokes.SwipeJudge`` 的四條規則與沒滑成的原因（練習場的提示）。
- 靈敏度三組數字（easy／normal／strict）怎麼對到參數、設定檔怎麼寫。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from gesture_toy import config as configmod
from gesture_toy.gestures import link, swipelab
from gesture_toy.gestures.detector import (DEFAULT_SENSITIVITY, PRESETS, SENSITIVITIES, DetectorConfig,
                                           GestureDetector)
from gesture_toy.gestures.library.realistic import (Swipe, back_and_forth, camera_view, condition_swipe_set,
                                                     flip_labels, swipe_frames)
from gesture_toy.gestures.library.synth import ASPECT, Script, blend, move, still
from gesture_toy.gestures.strokes import SwipeJudge, SwipeParams, margins_of
from gesture_toy.gestures.synthetic import library_frames

EASY = DetectorConfig()
STRICT = DetectorConfig.preset("strict")


# ---------------------------------------------------------------- 靈敏度

def test_default_sensitivity_is_easy_and_matches_its_preset():
    assert DEFAULT_SENSITIVITY == "easy" and EASY.sensitivity == "easy"
    assert EASY == DetectorConfig.preset("easy")  # 欄位的預設值＝easy 那一組，兩邊不會分岔
    assert set(PRESETS) == set(SENSITIVITIES) == {"easy", "normal", "strict"}


def test_strict_is_the_old_rule():
    # 嚴格＝原本的規則：0.45 秒內 1.6 個手掌，完整的一筆跟快的一下一樣嚴，往上不打折
    s = STRICT
    assert (s.swipe_distance, s.swipe_time, s.stroke_distance, s.stroke_time, s.up_scale, s.arm_window) == \
           (1.6, 0.45, 1.6, 0.45, 1.0, 2.0)


def test_presets_get_gentler_in_order():
    e, n, s = (PRESETS[k] for k in ("easy", "normal", "strict"))
    for key in ("swipe_distance", "stroke_distance", "stroke_speed", "exit_ratio", "up_scale"):
        assert e[key] <= n[key] <= s[key], key
    for key in ("stroke_time", "arm_window"):
        assert e[key] >= n[key] >= s[key], key


def test_up_is_scaled_and_reaches_the_library_params():
    up, left = EASY.swipe_params("up"), EASY.swipe_params("left")
    assert up.stroke_distance == pytest.approx(left.stroke_distance * EASY.up_scale)
    assert up.distance == pytest.approx(left.distance * EASY.up_scale)
    ov = link.overrides(EASY, {})
    assert ov["motion.swipe_up"]["stroke_distance"] == pytest.approx(up.stroke_distance)
    assert ov["motion.swipe_left"]["stroke_time"] == EASY.stroke_time
    assert link.engine_config(EASY).arm_window == EASY.arm_window


def test_sensitivity_in_the_config_file():
    cfg = configmod.parse('[gestures]\nsensitivity = "normal"\nstroke_time = 0.9\n')
    d = cfg.detector
    assert d.sensitivity == "normal" and d.stroke_distance == PRESETS["normal"]["stroke_distance"]
    assert d.stroke_time == 0.9                                   # 逐個寫的蓋過那一組
    pub = cfg.public()["gestures"]
    assert pub["sensitivity"] == "normal" and pub["custom"] == ["stroke_time"]
    assert pub["swipe"]["up"]["stroke_distance"] < pub["swipe"]["left"]["stroke_distance"]
    assert configmod.parse("").detector == EASY                    # 沒寫＝easy
    with pytest.raises(configmod.ConfigError) as exc:
        configmod.parse('[gestures]\nsensitivity = "eazy"\nstroke_speed = 99\n')
    text = "\n".join(exc.value.problems)
    assert "'easy'" in text and "stroke_speed" in text


def test_example_config_documents_sensitivity():
    text = (configmod.CONFIG_DIR / "actions.example.toml").read_text(encoding="utf-8")
    assert re.search(r'^sensitivity = "easy"', text, re.M)
    assert configmod.load(configmod.CONFIG_DIR / "actions.example.toml").detector.sensitivity == "easy"


# ---------------------------------------------------------------- 比較像真人的滑動：成功率與誤觸

@pytest.fixture(scope="module")
def easy_report():
    return swipelab.success(EASY, n=40)


def test_realistic_swipes_succeed_with_the_default(easy_report):
    """40 個隨機的人 × 上／左／右（慢、短、斜、手指放鬆、手很大、滑出畫面…）：預設靈敏度至少 8 成。
    量到的是 91%／92%／89%（n=100，``python -m gesture_toy.gestures.swipelab``）。"""
    for d in ("up", "left", "right"):
        assert easy_report.rate(d) >= 0.8, (d, easy_report.rate(d), easy_report.misses)
    for tag in ("slow", "curl", "dip", "big_hand", "exits_frame"):
        assert easy_report.tag_rate("up", tag) >= 0.75, tag


def test_old_rules_were_why_swipe_up_was_hard(easy_report):
    """原本的規則（＝strict）：短的、慢的往上滑幾乎都失敗；往上比左右更難（量到 37% 對 48%／58%）。"""
    old = swipelab.success(STRICT, directions=("up",), n=40)
    assert old.rate("up") <= 0.5
    assert old.tag_rate("up", "short") <= 0.2
    assert easy_report.rate("up") - old.rate("up") >= 0.3


def test_everyday_motions_rarely_trigger():
    """日常動作 6 種 × 20 次（綁了上／左／右）：誤觸最多 3 次；抓頭、揮手、比手畫腳一次都不行。"""
    total, bad = swipelab.false_triggers(EASY, n_each=20)
    assert sum(total.values()) == 120
    assert sum(bad.values()) <= 3, dict(bad)
    for name in ("scratch_head", "wave_hello", "fidget", "lower_hand"):
        assert bad[name] == 0, name


def test_lowering_the_hand_is_still_a_swipe_down():
    """武裝了又把手放下＝往下滑：這是往下滑預設不綁的原因（新規則沒有讓它變好或變壞，只是說清楚）。"""
    total, bad = swipelab.false_triggers(EASY, n_each=10, enabled=swipelab.ALL_SWIPES)
    assert bad["lower_hand"] >= 8
    assert bad["scratch_head"] == bad["wave_hello"] == bad["fidget"] == 0


# ---------------------------------------------------------------- 同一隻手連續滑、左右手說反（2026-12-23）

def in_order(fired, want, hand="right") -> int:
    """照順序觸發了幾下（中間多了一個、或換到另一隻手，後面的都不算）。"""
    n = 0
    for (gid, h), w in zip(fired, want):
        if gid != f"motion.swipe_{w}" or h != hand:
            break
        n += 1
    return n


@pytest.mark.parametrize("fps", [30.0, 15.0, 8.0])
def test_the_same_hand_swipes_up_and_down_one_after_another(fps):
    """擁有者：「同一隻手往上下拉動……要等好幾秒才能夠執行下一個動作」。停 1 秒就滑下一下（冷卻 0.8 秒）：
    以前冷卻結束才開始算停住（0.8＋0.5＝1.3 秒），停 1 秒的每一下都沒武裝（120 下只成 0 下）；
    現在冷卻中停住的時間先算著，冷卻一結束就武裝好。慢的鏡頭（8、15 fps）也一樣。"""
    ok = total = 0
    for seed in range(10):
        want, frames = back_and_forth(n=6, pause=1.0, fps=fps, seed=seed)
        fired, _ = swipelab.play(camera_view(frames, seed=seed), EASY, enabled=swipelab.ALL_SWIPES)
        ok += in_order(fired, want)
        total += len(want)
    assert ok >= 0.9 * total, (fps, ok, total)


def test_the_cooldown_still_blocks_a_second_swipe():
    """冷卻不變：0.8 秒內的第二下不觸發（停 0.3 秒就滑回來＝收手，不是另一下）。"""
    for seed in range(5):
        want, frames = back_and_forth(n=2, pause=0.3, seed=seed)
        fired, _ = swipelab.play(camera_view(frames, seed=seed), EASY, enabled=swipelab.ALL_SWIPES)
        assert [g for g, _ in fired][1:2] != ["motion.swipe_down"], fired


def test_closing_the_hand_during_the_cooldown_resets_the_early_hold():
    """冷卻中停住先算著，但手合起來（握拳）就重來：停了 0.5 秒、握拳跨過冷卻結束、再張開，要再停 0.5 秒才武裝。"""
    from gesture_toy.gestures.library import GestureEngine
    from gesture_toy.gestures.library.synth import Track

    sc = Script(fps=30, seed=1, noise=0.01)
    kw = dict(size=0.16, hand="Right")
    sc.add(0.8, Track(pose="open_palm", pos=(0.55, 0.7), **kw))
    sc.add(0.25, Track(pose="open_palm", pos=lambda k: (0.55, 0.7 - 0.32 * k), **kw))  # 往上滑：觸發
    sc.add(0.5, Track(pose="open_palm", pos=(0.55, 0.38), **kw))                     # 冷卻中停住 0.5 秒（先算著）
    sc.add(0.4, Track(pose="fist", pos=(0.55, 0.38), **kw))                          # 握拳，跨過冷卻結束的那一刻
    sc.add(0.2, Track(pose="open_palm", pos=(0.55, 0.38), **kw))                     # 張開 0.2 秒（< 0.5）
    sc.add(0.25, Track(pose="open_palm", pos=lambda k: (0.55, 0.38 + 0.32 * k), **kw))  # 往下滑：不該觸發
    sc.gone(0.3)
    fired, _ = swipelab.play(sc.build(), EASY, enabled=swipelab.ALL_SWIPES)
    assert [g for g, _ in fired] == ["motion.swipe_up"], fired


@pytest.mark.parametrize("fps", [30.0, 8.0])
def test_mediapipe_flipping_left_and_right_does_not_break_a_swipe(fps):
    """MediaPipe 的左右手每一格各自猜：手一動就常常說反（:func:`flip_labels`：動的時候四成的格子）。
    以前一說反，武裝、滑到一半的那一筆就換到另一隻手、從頭來（量到：40% 以上的連續上下滑沒觸發）。
    現在同一隻手看位置接續（``hands.Identity``），說反不算。"""
    ok = total = 0
    for seed in range(10):
        want, frames = back_and_forth(n=6, pause=1.0, fps=fps, seed=seed)
        fired, _ = swipelab.play(camera_view(flip_labels(frames, seed), seed=seed), EASY,
                                 enabled=swipelab.ALL_SWIPES)
        ok += in_order(fired, want)
        total += len(want)
    assert ok >= 0.8 * total, (fps, ok, total)
    for d in ("up", "left", "right"):
        flipped = condition_swipe_set(d, 30, seed=0, condition="label_flips")
        clean = condition_swipe_set(d, 30, seed=0)
        rate = [sum(swipelab.play(v, EASY)[0] == [(f"motion.swipe_{d}", "right" if s.hand == "Right" else "left")]
                    for s, v in sets) for sets in (flipped, clean)]
        assert rate[0] >= rate[1] - 2, (d, rate)  # 說反的跟沒說反的差不到兩下


# ---------------------------------------------------------------- 具體的情況

def armed_then(*segments, size=0.15, at=(0.5, 0.62), seed=1, noise=0.012):
    s = Script(seed=seed, noise=noise).add(0.8, still("open_palm", at, size=size))
    for dur, track in segments:
        s.add(dur, track)
    return s.build()


def fired(frames, det=EASY, enabled=swipelab.DEFAULT_BOUND):
    return [name for name, _ in swipelab.play(frames, det, enabled)[0]]


def test_slow_long_swipe_counts_but_a_long_drift_does_not():
    a, b = (0.3, 0.5), (0.3 + 2.0 * 0.15 / ASPECT, 0.5)
    slow = armed_then((0.8, move("open_palm", a, b, ease=True)), (0.4, still("open_palm", b)), at=a)
    assert fired(slow) == ["motion.swipe_right"]
    assert fired(slow, STRICT) == []                     # 原本的規則：太慢
    far = (0.3 + 3.0 * 0.15 / ASPECT, 0.5)
    drift = armed_then((2.0, move("open_palm", a, far, ease=True)), (0.4, still("open_palm", far)), at=a)
    assert fired(drift) == []                            # 整筆 2 秒、3 個手掌：慢慢挪過去，不是滑


def test_fingers_may_relax_after_arming():
    a, b = (0.5, 0.65), (0.5, 0.65 - 1.6 * 0.15)
    curl = armed_then((0.35, move(lambda k: blend("open_palm", "fist", k), a, b, ease=True)),
                      (0.4, still("fist", b)), at=a)
    assert fired(curl) == ["motion.swipe_up"]


def test_swiping_up_out_of_the_top_completes():
    # 手很大、舉在胸前，往上滑：手指出了畫面上緣、手就不見了——還沒走滿一筆的距離也算
    s = Swipe("up", size=0.24, start=(0.5, 0.5), distance=2.2, duration=0.55, hold=0.8, after="gone")
    frames = camera_view(swipe_frames(s, seed=3), seed=3)
    got, _ = swipelab.play(frames, EASY)
    assert [n for n, _ in got] == ["motion.swipe_up"]


def test_a_dip_before_lifting_is_fine():
    a = (0.5, 0.6)
    low = (0.5, 0.63)
    top = (0.5, 0.6 - 1.4 * 0.15)
    frames = armed_then((0.12, move("open_palm", a, low, ease=True)), (0.4, move("open_palm", low, top, ease=True)),
                        (0.4, still("open_palm", top)), at=a)
    assert fired(frames) == ["motion.swipe_up"]


def test_a_failed_attempt_uses_up_the_arm():
    # 往上滑太短（沒成）、手收回來往下：不會變成往下滑（這次武裝用掉了）
    a, b = (0.5, 0.6), (0.5, 0.6 - 0.8 * 0.15)
    frames = armed_then((0.3, move("open_palm", a, b, ease=True)), (0.3, still("open_palm", b)),
                        (0.3, move("open_palm", b, (0.5, 0.9), ease=True)), at=a)
    assert fired(frames, enabled=swipelab.ALL_SWIPES) == []


# ---------------------------------------------------------------- 裁判：四條規則與原因

P = SwipeParams(distance=1.4, min_distance=0.0, time=0.45, axis_ratio=1.6, blur_ratio=0.6, stroke_distance=1.2,
                stroke_time=1.0, stroke_speed=1.4, exit_ratio=0.65)
PALM = 0.15


def judge():
    return SwipeJudge({d: P for d in ("up", "down", "left", "right")}, PALM, 0.0, 0.7, 0.6)


def feed_up(j, palms, secs, fps=30, top_margin_end=0.3):
    """手往上走 palms 個手掌、secs 秒（等速）；手指離上緣的距離從 0.3 線性降到 top_margin_end。"""
    n = round(secs * fps)
    out = []
    for i in range(1, n + 1):
        k = i / n
        y = 0.6 - palms * PALM * k
        m = {"up": 0.3 + (top_margin_end - 0.3) * k, "down": 0.3, "left": 0.3, "right": 0.3}
        out.append(j.update(i / fps, 0.7, y, m))
    return [v for v in out if v is not None], n / fps


def test_judge_exit_rule():
    j = judge()
    v, t = feed_up(j, 0.9, 0.45, top_margin_end=0.0)           # 0.9 手掌就碰到上緣、不見了
    assert v == []
    hit = j.missing(t + 1 / 30, first=True)
    assert hit is not None and (hit.kind, hit.direction, hit.rule) == ("fire", "up", "exit")


def test_judge_vanishing_mid_frame_slowly_is_not_an_exit():
    j = judge()
    feed_up(j, 0.9, 0.45, top_margin_end=0.25)                 # 離上緣還很遠就不見了（被擋住、轉手）
    assert j.missing(0.5, first=True) is None
    assert j.lost() is not None and j.lost() is None           # 有在試：報一次原因（不是 exited_early）


def test_judge_exiting_too_early_is_reported():
    j = judge()
    feed_up(j, 0.5, 0.25, top_margin_end=0.0)                  # 走 0.5 個手掌就出去了
    assert j.missing(0.3, first=True) is None
    v = j.lost()
    assert (v.kind, v.reason) == ("miss", "exited_early")


def test_judge_stroke_reasons_and_meter():
    def stroke(dx_palms, dy_palms, secs):
        j = judge()
        n = round(secs * 30)
        out = []
        for i in range(1, n + 1):
            k = (i / n) ** 2 * (3 - 2 * i / n)  # 起步、收尾慢
            out.append(j.update(i / 30, 0.7 + dx_palms * PALM * k, 0.6 + dy_palms * PALM * k, {}))
        for i in range(1, 8):
            out.append(j.update(secs + i / 30, 0.7 + dx_palms * PALM, 0.6 + dy_palms * PALM, {}))
        return [v for v in out if v is not None], j

    got, j = stroke(1.5, 0.0, 0.7)
    assert [(v.kind, v.rule, v.direction) for v in got] == [("fire", "stroke", "right")]
    got, _ = stroke(-0.9, 0.0, 0.3)
    assert [(v.kind, v.reason) for v in got] == [("miss", "too_short")] and got[0].data["short_cm"] > 0
    got, _ = stroke(0.0, -2.0, 1.6)
    assert [(v.kind, v.reason) for v in got] == [("miss", "too_slow")]
    got, _ = stroke(1.3, -1.1, 0.4)
    assert [(v.kind, v.reason) for v in got] == [("miss", "diagonal")]
    j = judge()
    for i in range(1, 6):
        j.update(i / 30, 0.7 + 0.1 * i * PALM, 0.6, {})
    m = j.meter(0.2)
    assert m["dir"] == "right" and m["moving"] and 0.3 < m["distance"] < 0.6 and m["need"] == 1.2


def test_margins_are_in_frame_heights():
    m = margins_of([(0.1, -0.05), (0.9, 0.5)], aspect=4 / 3)
    assert m["up"] == pytest.approx(-0.05) and m["left"] == pytest.approx(0.1 * 4 / 3)
    assert m["right"] == pytest.approx(0.1 * 4 / 3) and m["down"] == pytest.approx(0.5)


# ---------------------------------------------------------------- 練習場的原因（偵測器）

def detector_run(frames, det=EASY):
    d = GestureDetector(det)
    evs = []
    for t, hands in library_frames(frames):
        evs += d.update(t, hands[0] if hands else None)
    return evs


def test_detector_reports_too_early_when_swiping_before_unlocked():
    a, b = (0.5, 0.6), (0.5, 0.6 - 1.8 * 0.15)
    frames = (Script(seed=2, noise=0.01).add(0.3, still("open_palm", a))       # 只停了 0.3 秒
              .add(0.3, move("open_palm", a, b, ease=True)).add(0.5, still("open_palm", b)).build())
    misses = [(e.reason, e.data.get("direction")) for e in detector_run(frames) if e.kind == "miss"]
    assert misses[:1] == [("too_early", "up")]
    assert fired(frames) == []


def test_detector_reports_exited_early():
    # 手很大、已經舉得很高：往上滑一點點手指就全出去了
    s = Swipe("up", size=0.24, start=(0.5, 0.3), distance=1.6, duration=0.45, hold=0.8, after="gone")
    frames = camera_view(swipe_frames(s, seed=4), seed=4)
    evs = detector_run(frames)
    assert [e.reason for e in evs if e.kind == "miss"] == ["exited_early"]
    assert fired(frames) == []                           # 手勢庫也沒觸發：練習場說的跟真的一致


# ---------------------------------------------------------------- 練習場拿得到的東西

def test_practice_explains_every_miss_reason():
    from gesture_toy.gestures.detector import MISS_REASONS

    js = (Path(configmod.__file__).parent / "web" / "practice.js").read_text(encoding="utf-8")
    tips = js[js.index("const MISS_TIP"):]
    for reason in MISS_REASONS:
        assert re.search(rf"\b{reason}: \(", tips), reason
    assert configmod.parse("").public()["gestures"]["presets"]["strict"]["stroke_distance"] == 1.6


def test_runtime_sends_the_miss_reason_and_numbers(runtime):
    got = []
    runtime.hub.publish = got.append
    a, b = (0.5, 0.6), (0.5, 0.6 - 0.7 * 0.15)     # 往上只滑 0.7 個手掌
    s = Script(seed=3, noise=0.01).add(0.9, still("open_palm", a)).add(0.35, move("open_palm", a, b, ease=True))
    s.add(0.5, still("open_palm", b)).gone(0.3)
    for t, hands in library_frames(s.build()):
        runtime._on_frame(t, hands)
    miss = [e for e in got if e["type"] == "miss"]
    assert [(m["reason"], m["direction"], m["hand"]) for m in miss] == [("too_short", "up", "right")]
    assert miss[0]["short_cm"] > 0 and miss[0]["max_time"] == EASY.stroke_time and miss[0]["need"] > miss[0]["palms"]
    strokes = [e["stroke"] for e in got if e["type"] == "detector" and e.get("stroke")]
    assert strokes and max(s["distance"] for s in strokes) > 0.3      # 量表：滑的時候看得到走了多遠
    assert not [e for e in got if e["type"] == "gesture"]
