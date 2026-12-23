"""空中滑鼠的游標門檻（docs/plans/camera-controller.md 7.2 的 12 條；A17 的一半）。

跟 ``test_swipe_realism.py`` 一樣守**下限**：合成的人（``lab/cursorlab.py``：手掌大小、左右手、角度、骨頭長短都不一樣，
每一點有 MediaPipe 那樣的雜訊），走**真的管線**（runtime → HandTracker → presence → 空中滑鼠；DryRunPlatform、DryRunMouse），
螢幕當成 1920×1080。第 6 條（濾波的落後）與第 10 條（增益曲線）直接量 ``lab/air_mouse.py``。

數字是合成的手量的（``python -m gesture_toy.lab.cursorlab`` 印同一批數字）；真鏡頭上的在 docs/trial-week.md。
"""

from __future__ import annotations

import math
import random

import pytest

from gesture_toy.gestures.library import realistic
from gesture_toy.gestures.synthetic import library_frames
from gesture_toy.lab import air_mouse as am
from gesture_toy.lab import cursorlab as cl
from gesture_toy.lab.air_mouse import AirMouse, AirMouseConfig, anchor_of
from gesture_toy.platform.mouse import DryRunMouse
from test_air_mouse import ASP, PALM, s

W, H = cl.SCREEN
AT = (0.5, 0.55)


@pytest.fixture
def rig():
    made = []

    def make(extra: str = "") -> cl.Rig:
        r = cl.Rig(extra)
        made.append(r)
        return r
    yield make
    for r in made:
        r.close()
        assert r.mouse.down == set()  # 第 7 條：任何結束之後沒有按著的鍵


def pct(xs: list[float], p: float) -> float:
    v = sorted(xs)
    return v[min(len(v) - 1, max(0, math.ceil(p * len(v)) - 1))]


# ---------------------------------------------------------------- 1. 點的位置偏移

def test_01_a_click_lands_where_the_cursor_was_before_the_pinch(rig, record_property):
    """送出點擊的位置 vs. 手指開始靠近之前 100 ms 的游標：95% ≤ 3 像素；而且每一下都有送出。"""
    offsets, wanted = [], 0
    for who in cl.people(10, seed=0):
        r = rig()
        take = cl.targets_take(who, 20, random.Random(who.seed))
        r.feed(take.frames)
        offsets += cl.click_offsets(r, take)
        wanted += 20
    record_property("cursor", {"clicks": wanted, "sent": len(offsets), "offset_p50_px": round(pct(offsets, 0.5), 2),
                               "offset_p95_px": round(pct(offsets, 0.95), 2)})
    assert len(offsets) >= 0.95 * wanted
    assert pct(offsets, 0.95) <= 3.0


# ---------------------------------------------------------------- 2. 進來絕不點

def test_02_no_press_while_settling_coming_back_pinched_or_below_the_keyboard_line(rig):
    who = cl.Person(size=0.16, seed=5)
    take = cl.Take(who)
    take.reach((0.5, 1.1), AT, 0.3)
    take.pinch(AT)                      # 剛進來 0.4 秒內就捏
    take.still(0.8, AT)
    take.pinch(AT, held=1.0)            # 捏著……
    take.frames = take.frames[:-12] + [(t, []) for t, _ in take.frames[-12:]]  # ……手不見了 0.4 秒
    take.gone(0.6)
    mark = take.pinch(AT, close=0.03, held=0.8)  # 捏著回來（還捏著的那一次不算）
    take.still(0.8, AT)
    r = rig()
    r.feed(take.frames)
    assert not r.downs(), r.log
    low = (0.5, 0.88)                   # 鍵盤帶（校正過）以下的手
    take2 = cl.Take(who, t=take.t + 0.5)
    take2.enter(low)
    take2.pinch(low)
    take2.still(0.6, low)
    r2 = rig("[presence]\nkeyboard_line = 0.8\n")
    r2.feed(take2.frames)
    assert not r2.downs() and mark["kind"] == "click"


# ---------------------------------------------------------------- 3. 日常動作

def test_03_ten_minutes_of_everyday_motion_press_at_most_once(rig, record_property):
    """日常動作 10 分鐘（接手中）：按下 ≤ 1 次（A4 是同一批動作的另一個種子，要 0 次）。"""
    downs, minutes = 0, 0.0
    for _kind, frames in realistic.everyday_session(seconds_each=600 / len(realistic.EVERYDAY), seed=1):
        r = rig()
        r.feed(library_frames(frames))
        downs += len(r.downs())
        minutes += realistic.minutes(frames)
    record_property("cursor", {"everyday_minutes": round(minutes, 1), "everyday_downs": downs})
    assert minutes >= 9.5 and downs <= 1


# ---------------------------------------------------------------- 4. 相對接續

def test_04_coming_back_continues_without_a_jump(rig):
    """回來後的第一個移動 ≤ 手的位移 × 增益 ＋ 1 像素（不跳到「指的地方」）。"""
    who = cl.Person(size=0.16, seed=7)
    take = cl.Take(who)
    take.enter((0.45, 0.55))
    take.reach((0.45, 0.55), (0.55, 0.55), 0.5)
    take.still(0.4, (0.55, 0.55))
    take.leave()
    back = take.t
    take.enter((0.3, 0.6))                      # 回來在很遠的地方
    take.reach((0.3, 0.6), (0.36, 0.6), 0.5)
    take.still(0.4, (0.36, 0.6))
    r = rig()
    r.feed(take.frames)
    after = [(t, p) for t, p in r.moves if t >= back]
    assert after
    before = r.cursor_at(back)
    t1, p1 = after[0]
    first = cl.px(p1, before)
    step_cm = 0.06 * ASP / who.size * am.PALM_CM / 15  # 那一段每一格最多走多少（0.5 秒、minimum-jerk 的最快那一格 ≈ 1.9 倍平均）
    bound = 1.9 * step_cm * am.GAINS["normal"][1] * W + 1.0
    assert first <= bound, (first, bound)


# ---------------------------------------------------------------- 5. 靜止抖動

def test_05_a_still_hand_keeps_the_cursor_still(rig, record_property):
    """靜止抖動（精準增益、濾波後）：每一秒裡對那一秒的平均 ≤ 0.5 像素 RMS（12 個人合起來）；3 秒裡游標總共漂不到 3 像素。
    （預設的 min_cutoff；校正 P12 會照每個人的靜止抖動調。）"""
    sq, worst, wander = [], 0.0, 0.0
    for who in cl.people(12, seed=3):
        r = rig()
        take = cl.Take(who)
        take.enter(AT)
        take.still(4.0, AT)
        r.feed(take.frames)
        assert r.air.lock  # 停住：精準鎖
        ts = [t for t, _ in take.frames if t > take.t - 3.0]
        cur = [r.cursor_at(t) for t in ts]
        mine = []
        for w in range(0, len(cur) - 29, 30):
            win = cur[w:w + 30]
            mx, my = sum(p[0] for p in win) / 30, sum(p[1] for p in win) / 30
            mine += [((p[0] - mx) * W) ** 2 + ((p[1] - my) * H) ** 2 for p in win]
        sq += mine
        worst = max(worst, math.sqrt(sum(mine) / len(mine)))
        wander = max(wander, max(cl.px(p, cur[0]) for p in cur))
    rms = math.sqrt(sum(sq) / len(sq))
    record_property("cursor", {"still_rms_px": round(rms, 2), "still_worst_px": round(worst, 2),
                               "still_wander_px": round(wander, 2)})
    assert rms <= 0.5 and worst <= 1.0 and wander <= 3.0


# ---------------------------------------------------------------- 6. 濾波的落後

def lag_ms(speed_cm: float, palm: float = PALM) -> float:
    """手等速移動：濾過的錨點比原始的錨點晚多少（毫秒；找讓兩條線最對得上的時間差＝互相關的峰）。"""
    air = AirMouse(AirMouseConfig(enabled=True, precision=False), DryRunMouse())
    air.start(0.0)
    v = speed_cm / am.PALM_CM * palm / ASP  # 正規化座標／秒
    raw, filt = [], []
    for i in range(30):
        t = i / 30
        smp = s(0.08 + v * t, 0.5, palm=palm)
        air.update(t, {"right": smp})
        raw.append((t, anchor_of(smp)[0] * ASP))
        filt.append((t, air.anchor[0]))

    def raw_at(t: float) -> float:
        for (t0, x0), (t1, x1) in zip(raw, raw[1:]):
            if t0 <= t <= t1:
                return x0 + (x1 - x0) * (t - t0) / (t1 - t0)
        return raw[0][1]

    steady = [(t, x) for t, x in filt if t >= 0.5]
    best = min(range(0, 121), key=lambda ms: sum((x - raw_at(t - ms / 1000)) ** 2 for t, x in steady))
    return float(best)


@pytest.mark.parametrize("speed,limit", [(45.0, 25.0), (20.0, 45.0)])
def test_06_the_filter_does_not_lag(speed, limit, record_property):
    got = lag_ms(speed)
    record_property("cursor", {f"lag_{int(speed)}cm_ms": got})
    assert got <= limit
    assert lag_ms(speed, palm=0.22) == pytest.approx(got, abs=2)  # 手掌單位：離鏡頭遠近都一樣


# ---------------------------------------------------------------- 7. 暫停、讓位、關之後

@pytest.mark.parametrize("how", ["lost", "yield", "stop"])
def test_07_nothing_is_held_after_a_pause_a_yield_or_off(rig, how):
    who = cl.Person(size=0.16, seed=9)
    take = cl.Take(who)
    take.enter(AT)
    take.pinch(AT, held=0.9, hold_before=0.2, to=(0.6, 0.55), move=0.5)
    take.frames = take.frames[:-4]  # 還捏著（拖曳中）
    r = rig()
    r.feed(take.frames)
    assert r.mouse.down == {"left"}
    t = take.frames[-1][0]
    if how == "lost":
        r.feed([(t + (i + 1) / 30, []) for i in range(40)])
        assert r.air.status == "paused"
    elif how == "yield":
        r.mouse.pos = (0.1, 0.9)  # 你自己動了滑鼠（不是我們送的）
        last = take.frames[-1][1]
        r.feed([(t + (i + 1) / 30, last) for i in range(5)])
    else:
        r.rt.air_mouse_stop("esc")
    assert r.mouse.down == set() and len(r.ups()) == len(r.downs()) == 1


# ---------------------------------------------------------------- 8. 雙擊

@pytest.mark.parametrize("gap,counts", [(0.25, [1, 2]), (0.6, [1, 1])])
def test_08_two_pinches_250_ms_apart_are_a_double_click_on_one_point(rig, gap, counts):
    who = cl.Person(size=0.16, seed=13)
    take = cl.Take(who)
    take.enter(AT)
    a = take.pinch(AT, close=0.07, held=0.07, release=0.07)
    take.still(max(1 / 30, gap - (take.t - a["start"])), AT)
    take.pinch(AT, close=0.07, held=0.07, release=0.07)
    take.still(0.6, AT)
    r = rig()
    r.feed(take.frames)
    assert [e["count"] for e in r.ops("click")] == counts
    pts = [d[3] for d in r.downs("left")]
    if counts == [1, 2]:
        assert pts[0] == pts[1]  # 同一點


# ---------------------------------------------------------------- 9. 捲動的慣性

@pytest.mark.parametrize("end", ["coast", "pause"])
def test_09_scroll_momentum_decays_and_stops_the_frame_it_pauses(rig, end):
    who = cl.Person(size=0.16, seed=17)
    take = cl.Take(who)
    take.enter(AT)
    fling = take.pinch(AT, finger="middle", held=0.4, hold_before=0.15, to=(0.5, 0.72), move=0.15, release=0.04)
    if end == "pause":
        take.still(0.15, (0.5, 0.72))
        lost = take.t
        take.gone(0.6)
    else:
        take.still(2.0, (0.5, 0.72))
    r = rig()
    r.feed(take.frames)
    coast = [(t, n) for t, kind, n, _ in r.log if kind == "wheel" and t > fling["end"] + 0.05]
    assert coast and all(n > 0 for _, n in coast)  # 手往下甩＝內容往下＝往上捲（natural）
    if end == "pause":
        assert all(t < lost + 1 / 30 + 1e-6 for t, _ in coast)  # 手不見的那一格就停
        return
    # 單調衰減：每一格送的量一直變少（之後慢到一格不夠一次的最小量，就隔幾格送一次）
    every = [n for (t0, n), (t1, _n) in zip(coast, coast[1:]) if t1 - t0 < 1.5 / 30]
    assert len(every) >= 10 and all(b <= a for a, b in zip(every, every[1:]))
    assert sum(n for t, n in coast if t > coast[-1][0] - 0.3) < sum(n for t, n in coast if t < coast[0][0] + 0.3) / 4
    assert r.air.momentum is None  # 慢到 50 像素／秒以下就自己停


# ---------------------------------------------------------------- 10. 增益曲線

def test_10_gain_curves_are_monotonic_and_the_presets_are_ordered():
    names = ("slow", "normal", "fast", "small")
    for name in names:
        g = [am.gain_at(v / 2, am.GAINS[name]) for v in range(0, 120)]
        assert all(b >= a for a, b in zip(g, g[1:]))
    for v in (1.0, 5.0, 10.0, 20.0, 40.0):
        got = [am.gain_at(v, am.GAINS[n]) for n in names]
        assert got == sorted(got)


# ---------------------------------------------------------------- 11. 點太快了

def test_11_jittery_pinching_pauses_after_six_presses_in_three_seconds(rig):
    who = cl.Person(size=0.16, seed=19)
    take = cl.Take(who)
    take.enter(AT)
    for _ in range(10):  # 每 0.4 秒捏一下（像偵測在門檻上抖）
        take.pinch(AT, close=0.07, held=0.07, release=0.07, drift=0.0)
        take.still(0.2, AT)
    take.still(0.5, AT)
    r = rig()
    r.feed(take.frames)
    assert len(r.downs()) == am.BURST_DOWNS
    assert any(e.get("reason") == "burst" for e in r.ops("pause"))
    first, last = r.downs()[0][0], r.downs()[-1][0]
    assert last - first <= am.BURST_WINDOW


# ---------------------------------------------------------------- 12. 按下的死區

@pytest.mark.parametrize("move,drag", [(0.18, False), (0.5, True)])
def test_12_the_press_dead_zone(rig, move, drag):
    """移 < 0.25 手掌放開＝點；> 0.25＝拖，開始拖那一格游標位移 ≤ 2 像素。"""
    who = cl.Person(size=0.16, seed=23)
    take = cl.Take(who)
    take.enter(AT)
    to = (AT[0] + move * who.size / ASP, AT[1])
    take.pinch(AT, held=0.42, hold_before=0.1, to=to, move=0.25)  # 0.6 秒內放開（不是「按住」）
    take.still(0.5, to)
    r = rig()
    r.feed(take.frames)
    if not drag:
        assert [e["op"] for e in r.ops("click", "down")] == ["click"]
        return
    assert [e["op"] for e in r.ops("click", "down")] == ["down"]
    t_down = r.downs()[0][0]
    before = r.cursor_at(t_down - 1e-6)
    at_down = r.cursor_at(t_down)
    assert cl.px(at_down, before) <= 2.0 and cl.px(r.downs()[0][3], before) <= 2.0
    assert r.cursor_at(t_down + 0.5)[0] > at_down[0] + 0.01  # 之後游標跟著拖
