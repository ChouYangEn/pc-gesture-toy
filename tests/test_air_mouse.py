"""實驗室：空中滑鼠（lab/air_mouse.py）的指向、暫停與接著移、設定，與滑鼠的平台層（platform/mouse.py）。

按鍵（點、雙擊、三擊、拖、右鍵、捲動、哪一根手指、延後按下）在 ``tests/test_mouse_buttons.py``；研究 7.2 的 12 條門檻
（合成的人、走真的管線）在 ``tests/test_cursor_realism.py``。

這裡是單元測試：直接餵 ``HandSample``（presence 已經過濾好的樣子），游標一律是 DryRunMouse（``pos`` 當成「真的游標現在在哪」）；
Windows 的 SendInput 只驗結構、旗標、座標換算與呼叫順序（假的 user32）。真的游標、真的點擊只能在 Windows 上試。

presence（P1）管手在不在：沒有手＝暫停（按著的鍵同一格放開）、``paused = "settling"``＝對位中（不動、不點）、
``paused = "frozen"``＝跟丟或在忙（什麼都不動、拖曳照樣按著）。
"""

from __future__ import annotations

import contextlib
import ctypes
import math
import random
from types import SimpleNamespace

import pytest

from gesture_toy import config as configmod
from gesture_toy.config import ConfigError
from gesture_toy.gestures.navigator import HandSample
from gesture_toy.lab import air_mouse as am
from gesture_toy.lab.air_mouse import (
    GAINS, HINT_HOLD, PRECISION_GAIN, AirMouse, AirMouseConfig, anchor_of, gain_at, region_map,
)
from gesture_toy.platform import mouse as mousemod
from gesture_toy.platform import win32
from gesture_toy.platform.dryrun import DryRunPlatform
from gesture_toy.platform.mouse import DryRunMouse

FPS = 30.0
PALM = 0.15
ASP = 4 / 3
OPEN = (0.9, 1.1, 1.2)       # 拇指尖到食指、中指、無名指 ÷ 手掌：張開
INDEX = (0.05, 0.9, 1.0)     # 拇指碰食指
MIDDLE = (0.9, 0.05, 1.0)    # 拇指碰中指


def s(x=0.5, y=0.5, *, pinch=False, middle=False, r=None, two=False, paused="", palm=PALM, tip=None) -> HandSample:
    """一隻手：手掌中心在 (x, y)（正規化座標）；食指根在手掌中心上方 0.45 個手掌、指尖再上去（錨點跟手掌一起動）。"""
    r = r or (INDEX if pinch else MIDDLE if middle else OPEN)
    knuckle = (x, y - 0.45 * palm)
    tip = tip or (x, y - 1.3 * palm)
    return HandSample(pinching=pinch, closing=r[0] < 0.55, point=(x * ASP, y), palm=palm, tip=tip, middle_pinch=middle,
                      two_up=two, tips2=tip, center=(x, y), palm_at=(x * ASP, y), knuckle=knuckle, fingers=r,
                      paused=paused)


class Clock:
    def __init__(self, air: AirMouse, hand: str = "right") -> None:
        self.am, self.hand, self.t, self.out = air, hand, 0.0, []

    def run(self, seconds: float, make=None, **kw) -> "Clock":
        n = max(1, round(seconds * FPS))
        for i in range(n):
            sample = make(i, n) if make else s(**kw)
            self.out += self.am.update(self.t, {} if sample is None else {self.hand: sample})
            self.t += 1 / FPS
        return self

    def gone(self, seconds: float) -> "Clock":
        return self.run(seconds, make=lambda i, n: None)


def started(cfg: AirMouseConfig | None = None, at=(0.5, 0.5), mouse: DryRunMouse | None = None):
    m = mouse or DryRunMouse()
    m.pos = at
    air = AirMouse(cfg or AirMouseConfig(enabled=True), m)
    air.start(0.0)
    return air, m, Clock(air)


def clicks(m: DryRunMouse) -> list[tuple]:
    return [c for c in m.calls if c[0] in ("down", "up")]


def moves(m: DryRunMouse) -> list[tuple]:
    return [c for c in m.calls if c[0] == "move"]


def slide(x0: float, x1: float, y: float = 0.5, ease: bool = True, **kw):
    """手掌中心從 x0 滑到 x1（Clock.run 的 make）；ease＝慢慢起步、慢慢停（像真的手）。"""
    def make(i, n):
        k = i / max(1, n - 1)
        if ease:
            k = k * k * (3 - 2 * k)
        return s(x0 + (x1 - x0) * k, y, **kw)
    return make


def ops(c: Clock, *names: str) -> list[str]:
    return [e["op"] for e in c.out if e["op"] in names]


def palms(n: float, palm: float = PALM) -> float:
    """n 個手掌在 x 方向是多少（正規化座標）。"""
    return n * palm / ASP


# ---------------------------------------------------------------- 對應、增益、濾波

def test_inner_region_maps_to_the_whole_screen():
    assert region_map((0.15, 0.15), 0.15, 0.15) == (0.0, 0.0)
    assert region_map((0.85, 0.85), 0.15, 0.15) == pytest.approx((1.0, 1.0))
    assert region_map((0.5, 0.5), 0.15, 0.15) == pytest.approx((0.5, 0.5))
    assert region_map((0.02, 0.99), 0.15, 0.15) == (0.0, 1.0)  # 外面的夾在邊上
    assert region_map((0.3, 0.5), 0.25, 0.1) == pytest.approx((0.1, 0.5))


def test_gain_curves_are_s_shaped_monotonic_and_the_four_presets_are_ordered():
    for name in am.SPEEDS:
        g = [gain_at(v, GAINS[name]) for v in range(0, 61)]
        assert all(b >= a for a, b in zip(g, g[1:])), name           # 單調
        lo, hi, mid, _w = GAINS[name]
        assert lo <= g[0] < lo + 0.25 * (hi - lo) and g[-1] == pytest.approx(hi, rel=0.02)
        assert gain_at(mid, GAINS[name]) == pytest.approx((lo + hi) / 2)  # S 形的中點
        assert hi / lo >= 4                                          # 慢＝準、快＝遠（研究：5～10 倍）
    for v in (1.0, 5.0, 10.0, 20.0, 40.0):
        got = [gain_at(v, GAINS[n]) for n in ("slow", "normal", "fast", "small")]
        assert got == sorted(got) and len(set(got)) == 4, v       # 慢 < 中 < 快 < 小動作
    assert gain_at(0, GAINS["fixed"]) == gain_at(50, GAINS["fixed"])  # 舊的 acceleration = "off"


def travel(palm: float, seconds: float, dist_palms: float = 2.0, speed: str = "normal") -> float:
    """手（手掌 ``palm`` 個畫面高）往右走 ``dist_palms`` 個手掌、花 ``seconds`` 秒：游標往右走了多少（主螢幕寬的比例）。"""
    air, m, c = started(AirMouseConfig(enabled=True, speed=speed, precision=False), at=(0.1, 0.5))
    x0 = 0.4
    c.run(0.3, x=x0, palm=palm)
    start = m.pos[0]
    c.run(seconds, make=slide(x0, x0 + palms(dist_palms, palm), palm=palm))
    c.run(0.4, x=x0 + palms(dist_palms, palm), palm=palm)
    return m.pos[0] - start


def test_the_cursor_moves_by_centimetres_so_near_and_far_hands_feel_the_same():
    near, far = travel(0.22, 0.5), travel(0.11, 0.5)  # 同樣 2 個手掌（約 18 公分），手離鏡頭近／遠
    assert near > 0.05 and far == pytest.approx(near, rel=0.1)


def test_slow_is_precise_and_fast_goes_far():
    slow, fast = travel(PALM, 4.0, dist_palms=1.0), travel(PALM, 0.3, dist_palms=1.0)  # 9 公分：慢慢移 vs 甩過去
    assert fast > 3 * slow > 0
    got = [travel(PALM, 0.3, dist_palms=0.4, speed=sp) for sp in ("slow", "normal", "fast", "small")]
    assert got == sorted(got) and got[-1] < 0.85  # 一樣的手：慢 < 中 < 快 < 小動作（都沒頂到螢幕邊）


def test_up_and_down_get_the_y_boost_and_the_screen_shape():
    air, m, c = started(AirMouseConfig(enabled=True, precision=False), at=(0.5, 0.2))
    c.run(0.3, x=0.5, y=0.4)
    c.run(0.5, make=lambda i, n: s(0.5, 0.4 + PALM * 0.5 * (lambda k: k * k * (3 - 2 * k))(i / (n - 1))))
    c.run(0.4, x=0.5, y=0.4 + PALM * 0.5)
    dy_px = (m.pos[1] - 0.2) * 1080
    dx_px = travel(PALM, 0.5, dist_palms=0.5) * 1920
    assert m.pos[1] < 0.95  # 沒頂到螢幕邊
    assert dy_px == pytest.approx(dx_px * 1.2, rel=0.15)  # 一樣的手、一樣的速度：上下多 1.2 倍（像素）


def test_the_filter_works_in_palm_units():
    """1€ 在手掌單位上：近的手（大）與遠的手（小）一樣的雜訊（手掌的比例），游標一樣穩。"""
    def jitter(palm: float) -> float:
        rng = random.Random(3)
        air, m, c = started(AirMouseConfig(enabled=True, precision=False))
        c.run(2.0, make=lambda i, n: s(0.5 + rng.gauss(0, 0.02 * palm / ASP), 0.5 + rng.gauss(0, 0.02 * palm), palm=palm))
        xs = [mv[1] * 1920 for mv in moves(m)[-30:]]
        mean = sum(xs) / len(xs)
        return math.sqrt(sum((x - mean) ** 2 for x in xs) / len(xs))
    assert jitter(0.22) == pytest.approx(jitter(0.11), rel=0.35)


def test_precision_lock_kicks_in_when_slow_and_keeps_a_still_hand_still():
    rng = random.Random(1)
    sd = 0.0125 * PALM  # 錨點的雜訊：每一點 0.02 個手掌（研究 7.1）、0.6×食指根＋0.4×五點的平均
    still = lambda i, n: s(0.5 + rng.gauss(0, sd / ASP), 0.5 + rng.gauss(0, sd))  # noqa: E731
    air, m, c = started()
    c.run(1.0, make=still)  # 舉著不動（MediaPipe 的雜訊）
    assert air.lock and air.public()["precision"]
    n = len(moves(m))
    pos = m.pos
    c.run(3.0, make=still)
    xs = [mv[1] * 1920 for mv in moves(m)[n:]] or [pos[0] * 1920]
    mean = sum(xs) / len(xs)
    rms = math.sqrt(sum((x - mean) ** 2 for x in xs) / len(xs))
    assert rms < 0.5  # 精準鎖＋死區：靜止時游標幾乎不動（研究 7.2 第 5 條；走真的管線的在 test_cursor_realism）
    c.run(0.25, make=slide(0.5, 0.5 + palms(1.5)))  # 快起來：解開
    assert not air.lock


def test_precision_lock_slows_the_gain():
    air, m, c = started(AirMouseConfig(enabled=True, speed="fixed"))
    c.run(1.0, x=0.5)
    assert air.lock
    x0 = m.pos[0]
    c.run(3.0, make=slide(0.5, 0.5 + palms(0.4), ease=False))  # 很慢（約 1.2 公分／秒）：一直鎖著
    c.run(0.5, x=0.5 + palms(0.4))
    locked = m.pos[0] - x0
    expect = 0.4 * am.PALM_CM * GAINS["fixed"][0]
    assert air.lock and locked == pytest.approx(expect * PRECISION_GAIN, rel=0.15)


def test_the_knuckle_anchor_ignores_the_fingertip():
    """捏、點的時候動的是指尖：錨點（食指根＋手掌中心）不動，游標就不動；指尖模式會被拖走。"""
    for anchor, should_move in (("knuckle", False), ("palm", False), ("tip", True)):
        air, m, c = started(AirMouseConfig(enabled=True, anchor=anchor, precision=False))
        c.run(0.5, x=0.5)
        pos = m.pos
        c.run(0.4, make=lambda i, n: s(0.5, 0.5, tip=(0.5, 0.5 - 1.3 * PALM + 0.3 * PALM * i / (n - 1))))
        c.run(0.3, x=0.5, tip=(0.5, 0.5 - 1.0 * PALM))
        moved = math.hypot((m.pos[0] - pos[0]) * 1920, (m.pos[1] - pos[1]) * 1080)
        assert (moved > 10) == should_move, (anchor, moved)
    assert anchor_of(s(0.5, 0.5)) == pytest.approx((0.5, 0.5 - 0.6 * 0.45 * PALM))


# ---------------------------------------------------------------- 暫停、接著移（presence 決定手在不在）

def test_it_starts_paused_and_follows_as_soon_as_presence_hands_it_a_hand():
    air, m, c = started()
    assert air.public()["status"] == "paused" and air.public()["paused"] and air.public()["active"]
    c.gone(1.0)
    assert air.status == "paused" and not m.calls
    c.run(0.3, paused="settling")  # 對位中：presence 說還不能用
    assert air.status == "paused" and not moves(m) and air.halo_state() == ("paused", "對位中")
    c.run(0.5, make=slide(0.5, 0.5 + palms(1)))
    assert air.status == "active" and moves(m) and ops(c, "pause", "resume") == ["resume"]
    air.stop(c.t, "ui")
    assert air.public()["status"] == "off" and not air.public()["paused"] and not air.public()["active"]


def drag_right(c: Clock, x0: float = 0.4) -> float:
    """停住、捏住、捏著往右移出死區（＝拖曳）；回傳手最後在哪。"""
    c.run(0.5, x=x0)
    c.run(0.2, x=x0, pinch=True)
    c.run(0.4, make=slide(x0, x0 + palms(0.8), pinch=True))
    return x0 + palms(0.8)


def test_losing_the_hand_releases_the_button_the_same_frame_and_pauses():
    air, m, c = started()
    drag_right(c)
    assert m.down == {"left"} and air.dragging
    where = m.pos
    c.gone(1 / FPS)
    assert m.down == set() and clicks(m)[-1] == ("up", "left")
    assert air.status == "paused" and {"op": "up", "reason": "lost"} in c.out and {"op": "pause", "reason": "lost"} in c.out
    c.gone(30.0)
    assert air.active and air.status == "paused" and m.pos == where and not ops(c, "stop")


def test_frozen_samples_hold_everything_and_a_drag_keeps_holding():
    air, m, c = started(at=(0.2, 0.5))
    x = drag_right(c)
    pos, n = m.pos, len(m.calls)
    c.run(0.8, make=lambda i, n: s(x + palms(2.0) * i / n, 0.5, pinch=True, paused="frozen"))  # 跟丟：presence 補凍住的手
    assert m.calls[n:] == [] and m.down == {"left"} and air.status == "active"
    air.regrab(s(0.6, 0.5, pinch=True), c.t)  # 捏著回來、離得不遠：接著拖
    c.run(0.1, x=0.6, pinch=True)
    assert m.pos == pytest.approx(pos, abs=0.002)  # 從定住的地方接著，不跳到新的手
    c.run(0.4, make=slide(0.6, 0.6 + palms(0.8), pinch=True))
    assert m.pos[0] > pos[0] + 0.02 and m.down == {"left"}
    c.run(0.2, x=0.6 + palms(0.8))
    assert m.down == set()


def test_rebase_after_a_busy_hand_continues_from_the_frozen_cursor():
    air, m, c = started()
    c.run(0.5, x=0.5)
    pos = m.pos
    c.run(0.6, x=0.5, paused="frozen")  # 手在忙（碰臉）：凍住
    air.rebase(s(0.3, 0.6), c.t)       # 在忙結束：手在別的地方
    c.run(0.3, x=0.3, y=0.6)
    assert m.pos == pytest.approx(pos, abs=0.002)  # 不追在忙時走的路
    c.run(0.4, make=slide(0.3, 0.3 + palms(1), 0.6))
    assert m.pos[0] > pos[0]


def test_reentry_continues_from_where_the_real_cursor_is_now():
    air, m, c = started()
    c.run(0.6, x=0.5)
    c.gone(1.0)
    m.pos = (0.2, 0.3)  # 暫停的時候用真的滑鼠移走了
    c.run(0.4, x=0.7)   # 手回來在別的地方
    assert m.pos == pytest.approx((0.2, 0.3), abs=0.002)  # 不跳到「指的地方」
    c.run(0.4, make=slide(0.7, 0.7 + palms(1)))
    c.run(0.3, x=0.7 + palms(1))
    assert m.pos[0] > 0.22 and m.pos[1] == pytest.approx(0.3, abs=0.01)


def test_every_pause_re_anchors_like_lifting_a_mouse():
    air, m, c = started(at=(0.1, 0.5))
    xs = []
    for _ in range(3):
        c.run(0.4, x=0.4)
        c.run(0.4, make=slide(0.4, 0.4 + palms(0.6)))
        c.run(0.3, x=0.4 + palms(0.6))
        xs.append(m.pos[0])
        c.gone(0.5)  # 放下手、回到左邊再來（像滑鼠拿起來放回滑鼠墊中間）
    assert xs[0] < xs[1] < xs[2]
    assert xs[2] - xs[1] == pytest.approx(xs[1] - xs[0], rel=0.15)
    assert ops(c, "pause", "resume") == ["resume", "pause"] * 3 and not clicks(m)


def test_absolute_mapping_points_glides_back_and_reaches_the_edges():
    air, m, c = started(AirMouseConfig(enabled=True, mapping="absolute"), at=(0.9, 0.9))
    c.run(1 / FPS, x=0.5, y=0.5)
    assert m.pos == pytest.approx((0.9, 0.9), abs=0.02)  # 回來的第一格：從游標現在的地方開始滑
    c.run(0.4, x=0.5, y=0.5)
    an = anchor_of(s(0.5, 0.5))
    assert m.pos == pytest.approx(region_map(an, 0.15, 0.15), abs=0.03)  # 0.25 秒後在指的地方
    c.run(0.5, x=0.15, y=0.5)  # 範圍的邊（再一點點）：螢幕的邊點得到
    assert m.pos[0] == 0.0 and air.hint == ""


def test_region_edge_hint_when_the_hand_runs_out_of_room_before_the_cursor():
    air, m, c = started(at=(0.8, 0.5))
    c.run(0.4, x=0.3)
    c.run(2.0, make=slide(0.3, 0.1))  # 手慢慢往左走出範圍（範圍左邊是 0.15）
    c.run(0.3, x=0.1)
    assert 0.0 < m.pos[0] < 0.8 and air.hint == "region"  # 游標還沒到邊：「到邊了：放下手再回來」
    c.gone(0.5)
    assert air.hint == "" and air.status == "paused"


def test_no_click_at_the_edge_of_the_frame_and_it_warns_first():
    air, m, c = started()
    c.run(0.5, x=0.5)
    assert air.hint == ""
    c.run(0.3, x=0.985, y=0.5, tip=(0.985, 0.3))
    assert air.hint == "frame" and air.public()["hint"] == "frame" and {"op": "hint", "hint": "frame"} in c.out
    assert air.halo_state() == ("warn", "快出畫面了")
    c.run(0.15, x=0.985, y=0.5, pinch=True, tip=(0.985, 0.3))
    c.run(0.3, x=0.985, y=0.5, tip=(0.985, 0.3))
    assert not clicks(m)  # 提醒的地方＝不點的地方
    c.run(HINT_HOLD / 2, x=0.5)
    assert air.hint == "frame"  # 剛離開邊上：提醒留一下，不閃
    c.run(HINT_HOLD, x=0.5)
    assert air.hint == ""


def test_a_fingertip_outside_the_frame_counts_as_gone():
    air, m, c = started()
    c.run(0.5, x=0.5)
    c.run(0.3, x=0.5, tip=(1.05, 0.5))  # MediaPipe 猜到畫面外面
    assert air.status == "paused" and {"op": "pause", "reason": "lost"} in c.out


def test_idle_off_turns_it_off_after_a_long_absence_and_is_off_by_default():
    air, m, c = started(AirMouseConfig(enabled=True, idle_off=0.05))  # 3 秒
    c.run(0.5, x=0.5)
    c.gone(2.5)
    assert air.active and air.status == "paused"
    c.gone(0.7)
    assert not air.active and air.reason == "idle" and {"op": "stop", "reason": "idle"} in c.out
    before = len(m.calls)
    c.run(0.5, x=0.6)
    assert len(m.calls) == before  # 停了之後：手回來也不動游標
    air, m, c = started()
    c.gone(120.0)  # 預設 0＝不關
    assert air.active and air.status == "paused"


def test_stop_releases_a_held_button_and_start_resets():
    air, m, c = started()
    drag_right(c)
    assert air.dragging
    assert air.stop(c.t, "esc") == {"op": "stop", "reason": "esc"}
    assert m.down == set() and not air.dragging and air.status == "off"
    assert air.stop(c.t, "esc") is None
    assert air.start(c.t) and not air.start(c.t) and air.status == "paused"


def test_hand_setting_picks_which_hand_drives():
    air, m, c = started(AirMouseConfig(enabled=True, hand="left"))
    c.run(1.0, make=slide(0.3, 0.6))  # 右手：不理它
    assert not m.calls and air.status == "paused"
    c.hand = "left"
    c.run(1.0, make=slide(0.3, 0.6))
    assert m.calls and air.status == "active" and air.owner == "left"


def test_a_mouse_error_stops_the_air_mouse():
    class Broken(DryRunMouse):
        def move(self, u, v):
            raise NotImplementedError("macOS 還沒做")

    air = AirMouse(AirMouseConfig(enabled=True), Broken())
    air.start(0.0)
    out = []
    for i in range(30):
        out += air.update(i / FPS, {"right": s(0.3 + 0.01 * i)})
    assert not air.active and out and out[-1]["op"] == "stop" and "macOS" in out[-1]["reason"]


def test_an_unreadable_cursor_position_falls_back_to_the_remembered_one():
    class NoPos(DryRunMouse):
        def position(self):
            raise OSError("拿不到")

    air, m, c = started(mouse=NoPos())
    c.run(0.5, x=0.5)
    assert air.active and air.status == "active" and air.cursor is not None  # 第一次不知道：從指的地方開始（只有這一次）
    c.run(0.4, make=slide(0.5, 0.5 + palms(1)))
    c.run(0.3, x=0.5 + palms(1))
    here = m.pos
    c.gone(1.0)
    c.run(0.4, x=0.3)
    assert m.pos == pytest.approx(here, abs=0.002)  # 之後從自己記得的位置接著走


def test_two_finger_scroll_only_when_chosen():
    air, m, c = started(AirMouseConfig(enabled=True, scroll="two_finger"))
    c.run(0.5, x=0.5, y=0.6)
    c.run(0.5, make=lambda i, n: s(0.5, 0.6, two=True, tip=(0.5, 0.6 - PALM * i / (n - 1))))  # 指尖往上一個手掌
    assert sum(call[1] for call in m.calls if call[0] == "scroll") == 4  # 1 個手掌 ÷ 0.25
    air, m, c = started()
    c.run(0.5, x=0.5, y=0.6)
    c.run(0.5, make=lambda i, n: s(0.5, 0.6, two=True, tip=(0.5, 0.6 - PALM * i / (n - 1))))
    assert not [call for call in m.calls if call[0] in ("scroll", "wheel")]  # 預設是拇指碰中指捏住拖


def test_the_halo_says_what_the_air_mouse_is_doing():
    air, m, c = started()
    assert air.halo_state() == ("paused", "")
    c.run(0.5, x=0.5)
    assert air.halo_state() == ("engaged", "")
    c.run(0.15, x=0.5, pinch=True)
    assert air.halo_state() == ("pressed", "")
    c.run(0.4, make=slide(0.5, 0.5 + palms(0.8), pinch=True))
    assert air.halo_state() == ("dragging", "")
    c.run(0.2, x=0.5 + palms(0.8))
    air.stop(c.t, "ui")
    assert air.halo_state() is None


# ---------------------------------------------------------------- 設定（[air_mouse]）

def test_air_mouse_settings_defaults_and_validation():
    d = configmod.parse("").air_mouse
    assert (d.speed, d.anchor, d.precision, d.scroll, d.scroll_direction, d.momentum, d.triple_click, d.more_hold,
            d.overlay, d.right_click) == ("normal", "knuckle", True, "middle_drag", "natural", True, True, 0.6, True, True)
    assert (d.min_cutoff, d.beta, d.d_cutoff) == (0.8, 1.5, 1.0)
    ok = configmod.parse('[air_mouse]\nspeed = "small"\ngain = [0.01, 0.1, 9.0, 3.0]\nanchor = "palm"\nprecision = false\n'
                         'y_boost = 1.5\nscroll = "off"\nscroll_direction = "wheel"\nscroll_speed = 90\nmomentum = false\n'
                         'triple_click = false\nmore_hold = 0\noverlay = false\nd_cutoff = 1.2\n').air_mouse
    assert ok.curve() == (0.01, 0.1, 9.0, 3.0) and ok.anchor == "palm" and not ok.precision and ok.scroll == "off"
    assert (ok.scroll_direction, ok.scroll_speed, ok.momentum, ok.triple_click, ok.more_hold, ok.overlay) == \
           ("wheel", 90.0, False, False, 0.0, False)
    with pytest.raises(ConfigError) as exc:
        configmod.parse('[air_mouse]\nspeed = "turbo"\ngain = [0.1, 0.01, 9, 3]\nanchor = "wrist"\nscroll = "sideways"\n'
                        'more_hold = 0.1\nscroll_speed = 5\n')
    text = "\n".join(exc.value.problems)
    for want in ("[air_mouse].speed", "[air_mouse].gain", "[air_mouse].anchor", "[air_mouse].scroll",
                 "[air_mouse].more_hold", "[air_mouse].scroll_speed"):
        assert want in text, want


def test_old_air_mouse_settings_read_unchanged():
    """0.3.0 的設定檔一個字都不用改：acceleration 換成一組增益、scroll 的 true／false、舊單位的平滑數字。"""
    old = configmod.parse('[air_mouse]\nacceleration = "off"\nscroll = true\nright_click = false\nmin_cutoff = 1.0\n'
                          'beta = 2.0\nlost_stop = 3.0\n').air_mouse
    assert old.speed == "fixed" and old.curve() == GAINS["fixed"] and old.acceleration == "off"
    assert old.scroll == "two_finger" and old.scroll_two and not old.right_click
    assert (old.min_cutoff, old.beta) == (0.8, 1.5)  # 以前的預設＝新的預設
    assert configmod.parse('[air_mouse]\nacceleration = "low"\n').air_mouse.speed == "normal"
    assert configmod.parse('[air_mouse]\nacceleration = "high"\n').air_mouse.speed == "fast"
    assert configmod.parse('[air_mouse]\nacceleration = "high"\nspeed = "slow"\n').air_mouse.speed == "slow"  # speed 贏
    assert configmod.parse('[air_mouse]\nscroll = false\n').air_mouse.scroll == "off"
    tuned = configmod.parse('[air_mouse]\nbeta = 5.0\n').air_mouse
    assert tuned.beta == pytest.approx(5.0 * am.LEGACY_PALM)  # 自己調過的：照手掌換成新的單位
    new = configmod.parse('[air_mouse]\nbeta = 5.0\nd_cutoff = 1.0\n').air_mouse
    assert new.beta == 5.0  # 寫了 d_cutoff＝新的單位


def test_the_seed_uses_the_new_air_mouse_settings():
    seed = configmod.load(configmod.CONFIG_DIR / "actions.example.toml").air_mouse
    assert not seed.enabled and seed.speed == "normal" and seed.scroll == "middle_drag" and seed.right_click
    assert (seed.min_cutoff, seed.beta) == (0.8, 1.5)


# ---------------------------------------------------------------- 平台層：滑鼠

def test_dry_run_mouse_records_and_rejects_unknown_buttons():
    m = DryRunMouse(keep=3)
    m.move(2.0, -1.0)
    assert m.pos == (1.0, 0.0)
    m.click("right")
    m.scroll(-2)
    assert m.calls == [("down", "right"), ("up", "right"), ("scroll", -2)]  # 只留最近 3 筆
    with pytest.raises(mousemod.PlatformError):
        m.button("wheel", True)
    m.click("x1")
    m.hscroll(3)
    assert m.calls == [("down", "x1"), ("up", "x1"), ("hscroll", 3)]  # v0.4.0：側鍵、水平捲動
    m.wheel(-40)
    m.wheel(30, horizontal=True)
    assert m.calls[-2:] == [("wheel", -40), ("hwheel", 30)]  # 小於一格的捲動（平滑捲動）
    assert not m.down


def test_dry_run_mouse_asks_the_platform_about_elevated_windows_and_the_screen():
    plat = DryRunPlatform()
    m = mousemod.for_platform(plat)
    assert isinstance(m, DryRunMouse) and m.screen_size() == (1920, 1080) and m.double_click_range() == (4, 4)
    assert m.elevated_at(0.5, 0.5) is False
    plat.elevated = True
    assert m.elevated_at(0.5, 0.5) is True
    plat.elevated = None
    assert m.elevated_at(0.5, 0.5) is None  # 不知道
    assert DryRunMouse().elevated_at(0.5, 0.5) is None  # 沒有平台：不知道


def test_the_default_wheel_only_sends_whole_notches():
    class Notches(mousemod.Mouse):
        def __init__(self):
            self.got = []

        def move(self, u, v):
            pass

        def button(self, which, down):
            pass

        def scroll(self, notches):
            self.got.append(("v", notches))

        def hscroll(self, notches):
            self.got.append(("h", notches))

    n = Notches()
    n.wheel(60)
    n.wheel(-250)
    n.wheel(360, horizontal=True)
    assert n.got == [("v", -2), ("h", 3)]


def test_mouse_for_each_platform(monkeypatch):
    assert isinstance(mousemod.for_platform(DryRunPlatform()), DryRunMouse)
    fake_win = SimpleNamespace(name="windows", dry_run=False)
    assert isinstance(mousemod.for_platform(fake_win), mousemod.WindowsMouse)
    monkeypatch.setattr(mousemod.sys, "platform", "darwin")
    mac = mousemod.for_platform(SimpleNamespace(name="macos", dry_run=False))
    assert isinstance(mac, mousemod.MacMouse)
    with pytest.raises(NotImplementedError):
        mac.move(0.5, 0.5)
    assert mac.elevated_at(0.5, 0.5) is None


def test_mouse_input_struct_and_flags():
    expected = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
    assert ctypes.sizeof(win32.INPUT) == expected
    assert ctypes.sizeof(win32.MOUSEINPUT) == (32 if expected == 40 else 24)
    arr = mousemod.mouse_inputs([mousemod.button_event("left", True), mousemod.wheel_event(-1)])
    assert [i.type for i in arr] == [mousemod.INPUT_MOUSE] * 2
    assert arr[0].mi.dwFlags == mousemod.MOUSEEVENTF_LEFTDOWN
    assert arr[1].mi.dwFlags == mousemod.MOUSEEVENTF_WHEEL and arr[1].mi.mouseData == (-120) & 0xFFFFFFFF
    side = mousemod.mouse_inputs([mousemod.button_event("x1", True), mousemod.button_event("x2", False),
                                  mousemod.button_event("middle", True), mousemod.hwheel_event(2),
                                  mousemod.raw_wheel_event(-30), mousemod.raw_wheel_event(45, horizontal=True)])
    assert (side[0].mi.dwFlags, side[0].mi.mouseData) == (mousemod.MOUSEEVENTF_XDOWN, mousemod.XBUTTON1)
    assert (side[1].mi.dwFlags, side[1].mi.mouseData) == (mousemod.MOUSEEVENTF_XUP, mousemod.XBUTTON2)
    assert (side[2].mi.dwFlags, side[2].mi.mouseData) == (mousemod.MOUSEEVENTF_MIDDLEDOWN, 0)
    assert side[3].mi.dwFlags == mousemod.MOUSEEVENTF_HWHEEL and side[3].mi.mouseData == 240
    assert side[4].mi.dwFlags == mousemod.MOUSEEVENTF_WHEEL and side[4].mi.mouseData == (-30) & 0xFFFFFFFF
    assert side[5].mi.dwFlags == mousemod.MOUSEEVENTF_HWHEEL and side[5].mi.mouseData == 45
    dx, dy, data, flags = mousemod.move_event(1.0, 1.0, (1920, 1080), (0, 0, 1920, 1080))
    assert (dx, dy) == (65535, 65535)
    assert flags == mousemod.MOUSEEVENTF_MOVE | mousemod.MOUSEEVENTF_ABSOLUTE | mousemod.MOUSEEVENTF_VIRTUALDESK


def test_absolute_coordinates_cover_the_virtual_desktop():
    virtual = (-1920, 0, 4480, 1440)  # 主螢幕 2560×1440（150% 縮放下的實體像素），左邊還有一台 1920 寬的螢幕
    x0, _ = mousemod.absolute(0, 0, virtual)
    assert x0 == round(1920 * 65535 / 4479)
    assert mousemod.absolute(-1920, 0, virtual) == (0, 0)
    assert mousemod.absolute(2559, 1439, virtual) == (65535, 65535)
    assert mousemod.primary_pixel(0.5, 0.5, (2560, 1440)) == (1280, 720)
    assert mousemod.primary_pixel(-1, 9, (2560, 1440)) == (0, 1439)


def fake_windows(metrics, **user32):
    calls = []

    def send(n, arr, size):
        calls.append([(arr[i].mi.dx, arr[i].mi.dy, arr[i].mi.dwFlags, arr[i].mi.mouseData) for i in range(n)])
        assert size == ctypes.sizeof(win32.INPUT)
        return n

    plat = object.__new__(win32.WindowsPlatform)
    ctx = []
    plat.api = SimpleNamespace(user32=SimpleNamespace(GetSystemMetrics=lambda i: metrics[i], SendInput=send, **user32),
                               set_thread_dpi_context=lambda c: (ctx.append(c), 0x11)[1])
    return mousemod.WindowsMouse(plat), calls, ctx


def test_windows_mouse_reads_metrics_per_monitor_and_sends_inputs():
    metrics = {0: 2560, 1: 1440, 76: -1920, 77: 0, 78: 4480, 79: 1440, 36: 8, 37: 6}
    m, calls, ctx = fake_windows(metrics)
    m.move(0.0, 0.0)
    m.click("left")
    m.scroll(0)  # 0 格：不送
    m.wheel(0)
    m.wheel(-36)
    assert ctx and ctx[0] == win32.DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2  # 用實體像素讀螢幕大小
    assert calls[0][0][:2] == mousemod.absolute(0, 0, (-1920, 0, 4480, 1440))
    # 點一下＝一次 SendInput（按下、放開中間不會插進別的輸入，也不會只送出一半停在「按著」；S-B）
    assert [e[2] for e in calls[1]] == [mousemod.MOUSEEVENTF_LEFTDOWN, mousemod.MOUSEEVENTF_LEFTUP]
    assert calls[2][0][2:] == (mousemod.MOUSEEVENTF_WHEEL, (-36) & 0xFFFFFFFF)
    assert m.screen_size() == (2560, 1440) and m.double_click_range() == (8, 6)


def test_windows_mouse_asks_p3_about_the_window_under_the_cursor():
    metrics = {0: 2560, 1: 1440, 76: 0, 77: 0, 78: 2560, 79: 1440}
    m, _calls, _ctx = fake_windows(metrics)
    asked = []
    m.platform.elevated_at = lambda x, y: (asked.append((x, y)), True)[1]
    assert m.elevated_at(0.5, 0.5) is True and asked == [(1280, 720)]  # 實體像素


def test_windows_mouse_reports_blocked_input():
    plat = object.__new__(win32.WindowsPlatform)
    plat.api = SimpleNamespace(user32=SimpleNamespace(SendInput=lambda n, arr, size: 0), set_thread_dpi_context=None)
    with pytest.raises(mousemod.PlatformError):
        mousemod.WindowsMouse(plat).button("left", True)


def test_mouse_position_and_double_click_time():
    m = DryRunMouse()
    m.move(0.25, 0.75)
    assert m.position() == (0.25, 0.75) and m.double_click_time() == 0.5
    assert mousemod.MacMouse().position() is None  # 不知道：空中滑鼠就用自己記得的位置
    metrics = {0: 2560, 1: 1440, 76: -1920, 77: 0, 78: 4480, 79: 1440}
    where = [(1280, 720)]
    plat = SimpleNamespace(api=SimpleNamespace(user32=SimpleNamespace(GetSystemMetrics=lambda i: metrics[i],
                                                                      GetDoubleClickTime=lambda: 300)),
                           _per_monitor_dpi=contextlib.nullcontext, cursor_pos=lambda: where[0])
    wm = mousemod.WindowsMouse(plat)
    assert wm.double_click_time() == 0.3  # GetDoubleClickTime（毫秒）
    assert wm.position() == pytest.approx((1280 / 2559, 720 / 1439))  # 實體像素 → 主螢幕 0～1（primary_pixel 反過來）
    where[0] = (-500, 100)  # 在左邊那台螢幕上：超出 0～1（空中滑鼠會夾回主螢幕）
    assert wm.position()[0] < 0
    where[0] = None  # 鎖定畫面時拿不到
    assert wm.position() is None
