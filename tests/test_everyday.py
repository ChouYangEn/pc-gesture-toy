"""v0.4.0「可以給陌生人用」的自動驗收：docs/plans/v040-experience.md 5.5 的 A1～A18（說明：docs/acceptance.md）。

一般人在鏡頭前做的事（``library/realistic.py`` 的 :data:`~gesture_toy.gestures.library.realistic.EVERYDAY`：抓頭、推眼鏡、
撥頭髮、喝水、拿手機、打字、講話比手畫腳、伸懶腰、兩人入鏡、調整坐姿、托腮、用滑鼠、累了）與難的條件（暗、模糊、掉格、左撇子），
全部走**跟鏡頭一樣的路**：``runtime._on_frame``（HandTracker → 手勢庫 → 用手選／空中滑鼠 → 綁定），設定是全新安裝的種子
（``config/actions.example.toml``：**預設的綁定**），平台是 DryRunPlatform、滑鼠是 DryRunMouse。真的要執行的動作攔下來數、不跑。

慣例（``tools/acceptance_report.py`` 照這個印表）：

- 測試名 ``test_aNN_…``＝驗收第 NN 條；``test_s4_…``＝第 4 節的難條件（暗、模糊、掉格、左撇子、累了；沒有自己的 A 編號）；
  ``test_wording_…``＝畫面上的字；``test_gen_…``＝產生器本身。
- 量到的數字用 :func:`numbers` 記下來（``n_`` 開頭的跨參數加總）。
- 還沒併回的包負責的條件：``pending("P1", why=…)``＝``xfail(strict=False)``。**那一包併回後把它拿掉**（通過了會顯示 XPASS）。

決定性：所有軌跡都用固定的 seed（:data:`SEED`），同一份程式一定量到同一個數字。
"""

from __future__ import annotations

import json
import math
import re
import time
from dataclasses import replace
from pathlib import Path

import pytest

from gesture_toy import config as configmod
from gesture_toy import paths
from gesture_toy.gestures import camera as cameramod
from gesture_toy.gestures import swipelab
from gesture_toy.gestures.detector import DetectorConfig
from gesture_toy.gestures.library import realistic, synth
from gesture_toy.gestures.navigator import NavConfig
from gesture_toy.gestures.synthetic import frames2, library_frames
from gesture_toy.platform import DryRunPlatform
from gesture_toy.runtime import Runtime

from conftest import PORT, TOKEN, wait_for

SEED = 0
ROOT = Path(__file__).resolve().parent.parent
SEED_CONFIG = configmod.CONFIG_DIR / "actions.example.toml"
R, L = "right", "left"


def pending(*packages: str, why: str):
    """這一條要等 ``packages`` 併回才會過（integrator：那一包併回後拿掉這個標記）。"""
    return pytest.mark.xfail(strict=False, reason=f"{'、'.join(packages)}：{why}")


def numbers(record_property, **kv) -> None:
    """量到的數字（給 tools/acceptance_report.py）：``n_`` 開頭的跨參數加總，其他的照原樣印。"""
    record_property("acceptance", kv)


# ================================================================ 一個 dry-run 的 GestureToy

class Run:
    """全新安裝的 GestureToy（種子設定、預設綁定）：攔下真的要執行的動作（不真的跑）、記下送給網頁的事件、滑鼠的每一個鍵（帶時間）。"""

    def __init__(self, home: Path, cfg=None, *, visible: bool = True, air: bool = False) -> None:
        cfg = cfg or configmod.load(SEED_CONFIG)
        if air:
            cfg = replace(cfg, air_mouse=replace(cfg.air_mouse, enabled=True))
        home.mkdir(parents=True, exist_ok=True)
        self.rt = rt = Runtime(cfg, DryRunPlatform(), token=TOKEN, port=PORT, home=home, gestures_dir=home / "gestures")
        self.t = 0.0
        self.actions: list[tuple[float, str]] = []
        self.events: list[dict] = []
        self.buttons: list[tuple[float, str, bool, tuple]] = []   # (時間, 哪個鍵, 按下？, 游標位置)
        self.frame_ms: list[tuple[float, float]] = []            # (時間, 這一格的 Python 花了幾 ms)
        rt.run_action = lambda aid, source="ui", fire_id=None: self.actions.append((self.t, aid))
        rt.executor.submit = lambda fn, *a, **k: fn(*a, **k)
        real = rt.hub.publish
        rt.hub.publish = lambda ev: (self.events.append(ev), real(ev))[1]
        rt.ui_visible = visible
        if air:
            rt.camera_state = {"state": "watching", "message": ""}  # 假裝鏡頭開著（測試沒有鏡頭）
            rt.air_mouse_set(True)
            mouse = rt.air.mouse
            press = mouse.button

            def button(which: str, down: bool) -> None:
                self.buttons.append((self.t, which, down, tuple(mouse.pos)))
                press(which, down)
            mouse.button = button

    # ------------------------------------------------------------ 餵畫面

    def frame(self, t: float, hands) -> None:
        self.t = t
        t0 = time.perf_counter()
        self.rt._on_frame(t, hands)
        self.frame_ms.append((t, (time.perf_counter() - t0) * 1000))

    def feed(self, frames, t0: float | None = None, tail: float = 0.6) -> float:
        """手勢庫的 Frame 序列接在現在之後（或從 ``t0`` 開始）餵進去，後面再補 ``tail`` 秒沒有手；回傳下一段可以開始的時間。"""
        seq = library_frames(frames) if frames and not isinstance(frames[0], tuple) else frames
        start = (self.t + 0.5) if t0 is None else t0
        base = seq[0][0] if seq else 0.0
        for t, hands in seq:
            self.frame(start + t - base, hands)
        last = self.t
        for i in range(round(tail * 30)):
            self.frame(last + (i + 1) / 30, [])
        return self.t + 0.5

    def gone(self, seconds: float) -> None:
        last = self.t
        for i in range(round(seconds * 30)):
            self.frame(last + (i + 1) / 30, [])

    # ------------------------------------------------------------ 看結果

    def nav(self, *ops: str) -> list[dict]:
        return [e for e in self.events if e["type"] == "nav" and (not ops or e["op"] in ops)]

    def downs(self, which: str | None = None) -> list[tuple]:
        return [b for b in self.buttons if b[2] and (which is None or b[1] == which)]

    def ups(self) -> list[tuple]:
        return [b for b in self.buttons if not b[2]]

    def unwanted(self) -> dict[str, int]:
        """不該發生的事：執行的動作、用手選的「進入」、收起來時捏住展開、滑鼠按下。"""
        return {"actions": len(self.actions), "enters": len(self.nav("activate")), "summons": len(self.nav("summon")),
                "clicks": len(self.downs())}

    def close(self) -> None:
        self.rt.shutdown()
        # A6：任何測試結束時沒有任何鍵是按著的
        assert self.rt.air.mouse.down == set(), self.rt.air.mouse.down


@pytest.fixture
def runs(tmp_path):
    made: list[Run] = []

    def make(name: str = "run", **kw) -> Run:
        r = Run(tmp_path / f"{name}-{len(made)}", **kw)
        made.append(r)
        return r
    yield make
    for r in made:
        r.close()


# ================================================================ A1、A2：叫出啟動器，第一次就成

N_SUMMON = 200


def summon_rate(runs, swipes, visible: bool = False) -> tuple[float, dict]:
    """一次一次滑：只執行了一個 ``ui.show``＝成。回 (成功率, 左右手各自的成功率)。"""
    r = runs("summon", visible=visible)
    ok = {L: [0, 0], R: [0, 0]}
    t = 0.0
    for s, frames in swipes:
        r.rt.ui_visible = visible
        before = len(r.actions)
        t = r.feed(frames, t0=t)
        hand = L if s.hand.lower().startswith("l") else R
        ok[hand][0] += [a for _, a in r.actions[before:]] == ["ui.show"]
        ok[hand][1] += 1
    total = sum(v[0] for v in ok.values()) / max(1, sum(v[1] for v in ok.values()))
    return total, {h: round(v[0] / v[1], 3) for h, v in ok.items() if v[1]}


def test_a01_default_summon_works_first_try(runs, record_property):
    """A1：向上滑（容易）≥ 90%——全新安裝、收起來的時候，隨便找 200 個人往上滑一次，只叫出啟動器、沒有別的事。"""
    rate, by_hand = summon_rate(runs, realistic.swipe_set("up", N_SUMMON, seed=SEED))
    lib = swipelab.success(DetectorConfig(), directions=("up",), n=60, seed=SEED).rate("up")
    numbers(record_property, rate=round(rate, 3), n=N_SUMMON, by_hand=by_hand, library_rate_n60=round(lib, 3))
    assert rate >= 0.90, (rate, by_hand)


def test_a01_the_second_default_summon_v_swipe_up_works_too(runs, record_property):
    """A1（預設綁的第二個叫出，1.10「向上滑兩種」）：比 V 停一下往上滑，200 個人 ≥ 90%。"""
    rate, _ = summon_rate(runs, realistic.finger_swipe_set("up", N_SUMMON, seed=SEED))
    numbers(record_property, v_swipe_rate=round(rate, 3))
    assert rate >= 0.90


def test_a01_left_handed_people_summon_as_well(runs, record_property):
    """A1／4.9：左撇子（100 個人的右手滑動鏡像成左手）一樣 ≥ 90%。"""
    rate, _ = summon_rate(runs, realistic.condition_swipe_set("up", N_SUMMON // 2, seed=SEED, condition="left_handed"))
    numbers(record_property, left_handed_rate=round(rate, 3))
    assert rate >= 0.90


def test_a02_summon_with_every_third_frame_dropped(runs, record_property):
    """A2：每 3 格掉 1 格（暗、電腦忙）時向上滑 ≥ 80%。"""
    rate, _ = summon_rate(runs, realistic.condition_swipe_set("up", N_SUMMON, seed=SEED, condition="dropouts"))
    numbers(record_property, dropped_rate=round(rate, 3))
    assert rate >= 0.80


# ================================================================ §4：難的條件（4.7 光線與模糊、4.8 累、4.9 左撇子）——沒有自己的 A 編號

@pytest.mark.parametrize("condition", [
    pytest.param("low_light", marks=pending("P13", "P1", why="4.7 的自動放寬（更新率 < 20 時滑動的時間門檻 ×1.5）還沒有")),
    "blur",
])
def test_s4_summon_in_low_light_and_blur(runs, record_property, condition):
    """4.7：暗（15 fps、雜訊多、模型沒把握、掉一成）與動態模糊——跟 A2 同一個下限 80%（自動放寬是 P13／P1 的事）。"""
    rate, _ = summon_rate(runs, realistic.condition_swipe_set("up", 40, seed=SEED, condition=condition))
    numbers(record_property, **{f"{condition}_rate": round(rate, 3)})
    assert rate >= 0.80


def test_s4_tired_small_swipes_are_measured(runs, record_property):
    """4.8：累了、手肘放在桌上（只動手腕、滑得短）。沒有寫死的目標（「小動作」模式是 P2 的）：只記下來，守一個不退步的下限。"""
    rate, _ = summon_rate(runs, realistic.condition_swipe_set("up", 40, seed=SEED, small=True))
    numbers(record_property, small_rate=round(rate, 3))
    assert rate >= 0.75


# ================================================================ A3、A4：日常動作，預設綁定，0 個動作、0 個點擊

SECONDS_EACH = 60.0


@pytest.fixture(scope="module")
def everyday():
    """每一種日常動作 60 秒（13 種＝約 13 分鐘）。"""
    return dict(realistic.everyday_session(seconds_each=SECONDS_EACH, seed=SEED))


def _kind(kind: str, *pkgs: str, why: str = ""):
    return pytest.param(kind, marks=pending(*pkgs, why=why)) if pkgs else kind


# 在基準（6531090）上量到的：哪幾種會誤觸、該誰修（integrator：那一包併回後把它改回純字串）
A3_KINDS = [
    "scratch_head", "adjust_glasses",
    _kind("brush_hair", "P5", "P1", why="撥頭髮在額頭停一下就準備好，往旁邊撥＝左右滑（P5 預設不綁左右；P1 臉的區域）"),
    _kind("drink", "P5", "P1", why="放下杯子張開手、收手＝左右滑（P5 預設不綁左右；P1 手在忙：快速伸手）"),
    _kind("phone", "P1", why="拿手機時拇指靠近食指＝捏住，收起來時捏住不動＝展開（P1 手在忙：可信度低）"),
    _kind("typing", "P1", why="打字的手在畫面下緣，拇指按空白鍵＝快捏快放＝進入（P1 手在忙／鍵盤帶）"),
    _kind("talk", "P1", "P5", why="講話時兩手攤開停住＝暫停手勢、一拍往右＝右滑（P1 雙手手勢的條件；P5 預設不綁左右）"),
    "stretch",
    _kind("second_person", "P1", "P5", why="後面的人舉手停一下再揮＝左右滑（P1 ignore_far_hands；P5 預設不綁左右）"),
    "reposition", "rest_chin", "mouse", "tired",
]


def test_gen_a3_a4_lists_cover_every_everyday_kind():
    for kinds in (A3_KINDS, A4_KINDS):
        names = [p if isinstance(p, str) else p.values[0] for p in kinds]
        assert names == list(realistic.EVERYDAY)


def halves(frames):
    """切成前後兩半（切在中間之後第一格沒有手的地方）：前一半啟動器開著、後一半收著。"""
    mid = frames[0].t + (frames[-1].t - frames[0].t) / 2
    cut = next((i for i, f in enumerate(frames) if f.t >= mid and not f.hands), len(frames) // 2)
    return frames[:cut], frames[cut:]


@pytest.mark.parametrize("kind", A3_KINDS)
def test_a03_everyday_motion_runs_nothing(runs, everyday, record_property, kind):
    """A3：一種日常動作做 60 秒（前 30 秒啟動器開著、後 30 秒收著）：0 個執行的動作、0 個「進入」、0 次展開、0 個點擊。
    用手選的焦點動了幾格只記下來（不算執行；n_focus_moves）。"""
    frames = everyday[kind]
    r = runs(kind, visible=True)
    shown, hidden = halves(frames)
    r.feed(shown, t0=0.0, tail=0.3)
    r.rt.ui_visible = False
    r.feed(hidden, t0=r.t + 1 / 30 + hidden[0].t - shown[-1].t)
    bad = r.unwanted()
    what = [a for _, a in r.actions] + [e["op"] for e in r.nav("activate", "summon")]
    numbers(record_property, n_minutes=round(realistic.minutes(frames), 2), n_actions=bad["actions"],
            n_enters=bad["enters"], n_summons=bad["summons"], n_clicks=bad["clicks"],
            n_focus_moves=len(r.nav("move", "page")))
    assert not any(bad.values()), (bad, what)


CONDITION_SECONDS = 6.0


@pytest.mark.parametrize("condition", [
    pytest.param("low_light", marks=pending("P1", "P5", why="正常光線下就有誤觸（同 A3）")),
    pytest.param("blur", marks=pending("P1", "P5", why="正常光線下就有誤觸（同 A3）")),
    pytest.param("dropouts", marks=pending("P1", "P5", why="正常光線下就有誤觸（同 A3）")),
    pytest.param("left_handed", marks=pending("P1", "P5", why="正常光線下就有誤觸（同 A3）")),
])
def test_s4_everyday_motion_under_hard_conditions_runs_nothing(runs, record_property, condition):
    """4.7／4.9（A3 的條件換成難的）：每一種日常動作 6 秒，在暗、模糊、掉格、左撇子的條件下（啟動器開著）：一樣 0。"""
    total = {"actions": 0, "enters": 0, "summons": 0, "clicks": 0}
    mins = 0.0
    for kind, frames in realistic.everyday_session(seconds_each=CONDITION_SECONDS, seed=SEED + 1, condition=condition):
        r = runs(f"{condition}-{kind}", visible=True)
        r.feed(frames, t0=0.0)
        for k, v in r.unwanted().items():
            total[k] += v
        mins += realistic.minutes(frames)
    numbers(record_property, n_everyday_minutes=round(mins, 1), **{f"{condition}_unwanted": sum(total.values())})
    assert not any(total.values()), total


A4_KINDS = [
    "scratch_head",
    _kind("adjust_glasses", "P1", "P2", why="捏著鏡框＝點（P1 臉的區域；P2 哪一根要贏得明顯）"),
    "brush_hair", "drink",
    _kind("phone", "P1", "P2", why="拿手機時拇指碰食指＝點"),
    _kind("typing", "P1", "P2", why="打字的手在畫面下緣捏＝點（P2 鍵盤帶）"),
    _kind("talk", "P1", "P2", why="講話比手畫腳的捏＝點"),
    "stretch",
    _kind("second_person", "P1", "P2", why="後面的人的手接手、捏＝點（P1 擁有權）"),
    "reposition",
    _kind("rest_chin", "P1", "P2", why="托腮時拇指碰中指＝右鍵（P1 臉的區域）"),
    _kind("mouse", "P1", "P2", why="握著真的滑鼠的手捏＝點（P2 實體滑鼠讓位）"),
    "tired",
]


@pytest.mark.parametrize("kind", A4_KINDS)
def test_a04_everyday_motion_with_the_air_mouse_never_clicks(runs, everyday, record_property, kind):
    """A4：同一批日常動作、空中滑鼠開著：0 個按下、結束時沒有按著的鍵（Run.close 檢查）。手勢觸發的動作也算。"""
    r = runs(kind, air=True)
    r.feed(everyday[kind], t0=0.0)
    downs = r.downs()
    numbers(record_property, n_minutes=round(realistic.minutes(everyday[kind]), 2), n_clicks=len(downs),
            n_right=sum(b[1] == "right" for b in downs), n_actions=len(r.actions))
    assert not downs and not r.actions, (downs[:5], r.actions[:5])
    assert r.rt.air.mouse.down == set()


# ================================================================ A5：暫停／回來（4.3 的六條；§11.10 的 18 條在 P1 的 test_presence.py）

P_OPEN, P_PINCH = "open", "pinch"


def _drag_until_lost(r: Run, at=(0.5, 0.5), to=(0.56, 0.5)) -> float:
    """空中滑鼠：手進來穩住、捏住（變成拖曳）、捏著移一點；回傳最後一格看得到手的時間。"""
    r.feed(frames2([(0.7, {R: (at, None, P_OPEN)}), (0.5, {R: (at, None, P_PINCH)}), (0.4, {R: (at, to, P_PINCH)})]),
           t0=0.0, tail=0.0)
    return r.t


def _ups_after(r: Run, t: float) -> list[tuple]:
    return [b for b in r.ups() if b[0] > t - 1e-6]


DRAG_CASES = [
    pytest.param("blip_back_pinching", marks=pending("P1", "P2", why="4.3：追蹤閃了（≤ 1 秒）回來還捏著＝接著拖；現在手一不見就放開")),
    "blip_back_open",
    pytest.param("gone_1_2s", marks=pending("P1", "P2", why="4.3：DRAG_GRACE＝1.0 秒才放開；現在手一不見就放開")),
    pytest.param("exits_edge", marks=pending("P1", "P2", why="4.3：從邊緣出去 0.3 秒寬限後放開；現在手一不見就放開")),
    "back_far_away",
    "esc_while_gone",
]


@pytest.mark.parametrize("case", DRAG_CASES)
def test_a05_drag_survives_tracking_blips_but_not_leaving(runs, record_property, case):
    """A5（4.3）：拖曳到一半手不見了——追蹤閃了接著拖、手真的走了才放開，Esc 立刻放開。"""
    r = runs(case, air=True)
    if case == "exits_edge":
        r.feed(frames2([(0.7, {R: ((0.8, 0.5), None, P_OPEN)}), (0.5, {R: ((0.8, 0.5), None, P_PINCH)}),
                        (0.35, {R: ((0.8, 0.5), (0.99, 0.5), P_PINCH)})]), t0=0.0, tail=0.0)
        lost = r.t
    else:
        lost = _drag_until_lost(r)
    downs = r.downs("left")
    assert len(downs) == 1, r.buttons   # 拖曳開始了
    frozen = r.rt.air.mouse.pos
    if case in ("blip_back_pinching", "blip_back_open", "back_far_away", "esc_while_gone"):
        if case == "esc_while_gone":
            r.gone(0.3)
            r.rt.air_mouse_stop("esc")
            numbers(record_property, **{case: f"Esc 之後按著 {sorted(r.rt.air.mouse.down)}"})
            assert r.rt.air.mouse.down == set() and not r.rt.air.active
            return
        r.gone(0.5)
        back = {"blip_back_pinching": ((0.56, 0.5), (0.6, 0.5), P_PINCH), "blip_back_open": ((0.56, 0.5), None, P_OPEN),
                "back_far_away": ((0.56 + 2.0 * 0.15 / (4 / 3), 0.5), None, P_PINCH)}[case]
        r.feed(frames2([(0.5, {R: back})]), tail=0.0, t0=r.t + 1 / 30)
        ups = _ups_after(r, lost)
        numbers(record_property, **{case: f"放開 {len(ups)} 次、按下 {len(r.downs())} 次"})
        if case == "blip_back_pinching":
            assert not ups and len(r.downs()) == 1, r.buttons     # 接著拖：沒有放開、沒有第二次按下
            assert r.rt.air.mouse.down == {"left"}
        elif case == "blip_back_open":
            assert len(ups) == 1 and ups[0][3] == pytest.approx(frozen, abs=0.01)  # 放在定住的地方
        else:
            assert ups and ups[0][3] == pytest.approx(frozen, abs=0.01)           # 先在定住的地方放開……
            assert len(r.downs()) == 1                                          # ……再重新對位，不會帶著捏回來就按下
        return
    r.gone(1.5)
    ups = _ups_after(r, lost)
    assert len(ups) == 1 and r.rt.air.mouse.down == set()
    waited = ups[0][0] - lost
    numbers(record_property, **{case: f"{waited:.2f} 秒後放開"})
    want = 1.0 if case == "gone_1_2s" else 0.3
    assert waited == pytest.approx(want, abs=0.1)


@pending("P1", why="presence 還是 P0 的空殼（永遠是「關」）")
def test_a05_presence_tells_engaged_and_paused(runs, record_property):
    """A5（契約第 3 節的 presence 事件）：空中滑鼠接手中＝engaged／mouse；手不見 > 0.3 秒＝paused；/api/state 一樣。"""
    r = runs("presence", air=True)
    r.feed(frames2([(1.0, {R: ((0.5, 0.5), (0.6, 0.5), P_OPEN)})]), t0=0.0, tail=0.0)
    seen = [e for e in r.events if e["type"] == "presence"]
    assert seen and seen[-1]["state"] == "engaged" and seen[-1]["mode"] == "mouse" and seen[-1]["hand"] == R
    r.gone(0.6)
    seen = [e for e in r.events if e["type"] == "presence"]
    numbers(record_property, states=[e["state"] for e in seen][-4:])
    assert seen[-1]["state"] == "paused"
    assert r.rt.public_state()["presence"]["state"] == "paused"


# ================================================================ A6：暫停或關之後沒有按著的鍵

STOPS = ["lost", "esc", "both_palms", "lock", "camera_off", "settings_off", "shutdown"]


@pytest.mark.parametrize("how", STOPS)
def test_a06_nothing_is_held_after_any_pause_or_stop(runs, record_property, how):
    """A6：拖曳到一半，任何一種暫停或關（手走了、Esc、雙手張開、暫停手勢、鏡頭關、設定關掉、結束）之後沒有任何鍵是按著的。"""
    r = runs(how, air=True)
    r.feed(frames2([(0.7, {R: ((0.5, 0.5), None, P_OPEN)}), (0.6, {R: ((0.5, 0.5), (0.55, 0.5), P_PINCH)})]),
           t0=0.0, tail=0.0)
    assert r.rt.air.mouse.down == {"left"}, r.buttons
    rt = r.rt
    if how == "lost":
        r.gone(1.5)                                  # 超過任何寬限（DRAG_GRACE 1.0 秒）
        assert rt.air.active and rt.air_public()["status"] == "paused"
    elif how == "esc":
        rt.air_mouse_stop("esc")
    elif how == "both_palms":
        r.feed(frames2([(1.6, {L: ((0.3, 0.5), None, P_OPEN), R: ((0.7, 0.5), None, P_OPEN)})]), tail=0.3)
    elif how == "lock":
        rt.ui_lock("ui")
    elif how == "camera_off":
        rt.camera_off()
    elif how == "settings_off":
        rt.apply_config(replace(rt.config, air_mouse=replace(rt.config.air_mouse, enabled=False)))
    elif how == "shutdown":
        rt.shutdown()
    numbers(record_property, n_stops=1, n_still_held=len(rt.air.mouse.down))
    assert rt.air.mouse.down == set()
    assert len(r.ups()) == len(r.downs())


# ================================================================ A7：快捏快放進入、捏住調位置不進入

N_PINCH = 60


def enter_counts(runs, kind: str, n: int = N_PINCH) -> list[int]:
    r = runs(f"pinch-{kind}", visible=True)
    out = []
    t = 0.0
    for _p, frames in realistic.pinch_set(kind, n, seed=SEED):
        r.rt.ui_visible = True
        before = len(r.nav("activate"))
        t = r.feed(frames, t0=t)
        out.append(len(r.nav("activate")) - before)
    assert not r.actions                     # 用手選只送 nav 事件，捏本身不執行任何綁定
    return out


def test_a07_a_quick_pinch_enters(runs, record_property):
    """A7：快捏快放（停住、捏 0.05～0.25 秒、放開回到半張開）的進入成功率 ≥ 90%（60 次）。
    放開後手指只鬆到「放鬆」的人（lazy：拇指尖到食指尖落在捏住／放開兩個門檻中間）只記下來。"""
    got = enter_counts(runs, "snap")
    rate = sum(1 for n in got if n == 1) / len(got)
    lazy = enter_counts(runs, "lazy", 40)
    lazy_rate = sum(1 for n in lazy if n == 1) / len(lazy)
    numbers(record_property, snap_rate=round(rate, 3), lazy_release_rate=round(lazy_rate, 3), snaps=N_PINCH)
    assert rate >= 0.90, got


def test_a07_holding_or_adjusting_then_releasing_never_enters(runs, record_property):
    """A7：捏住調位置（上下 1～3 格）再放開（50 次）、捏住不動 0.6～1.5 秒再放開（30 次）：誤進入 0%。"""
    adjust, hold = enter_counts(runs, "adjust", 50), enter_counts(runs, "hold", 30)
    numbers(record_property, adjust_false_enter=sum(adjust), hold_false_enter=sum(hold), held_pinches=len(adjust) + len(hold))
    assert sum(adjust) == 0 and sum(hold) == 0


# ================================================================ A8、A10、A14、A15、A16：網頁那一半在 e2e（Playwright）

E2E = ROOT / "tests" / "e2e" / "e2e.cjs"


@pytest.mark.parametrize("item", [
    pytest.param("A8", marks=pending("P8", why="精靈還沒有；e2e 的那一步要標「A8」並數點擊")),
    pytest.param("A10", marks=pending("P11", "P4", why="440 px 每一頁的檢查（主控台、toast 蓋住、名字）還沒有標「A10」的那一步")),
    pytest.param("A14", marks=pending("P4", why="那條光／球對手勢的反應時間（performance.now）還沒有標「A14」的那一步")),
    pytest.param("A15", marks=pending("P4", why="叫出 → 可以操作的時間還沒有標「A15」的那一步")),
    pytest.param("A16", marks=pending("P10", "S-快選環", why="打字搜尋、快選環還沒有；數字鍵 1～9 已經有，量時間的那一步要標「A16」")),
])
def test_a08_a10_a14_a15_a16_have_a_tagged_e2e_step(item):
    """網頁才量得到的：負責的包在 tests/e2e/e2e.cjs 的那一步寫一個註解 ``// A8``（docs/acceptance.md）。
    這裡只確定那一步在；真的跑要 ``GESTURE_TOY_E2E=1 python -m pytest tests/test_e2e.py``。"""
    assert re.search(rf"//.*\b{item}\b", E2E.read_text(encoding="utf-8")), item


# ================================================================ A9：全新的設定資料夾，首頁每一項都成功或「沒送出＋原因」

# 1.9「有後果」的鍵：預設開著的項目不能有（關視窗、關分頁、鎖定、剪下、關桌面）
CONSEQUENTIAL = [{"alt", "f4"}, {"ctrl", "w"}, {"win", "l"}, {"ctrl", "x"}, {"ctrl", "win", "f4"}]


def _home_items(cfg) -> list:
    seen: list[str] = []

    def walk(ids):
        for aid in ids:
            if aid in seen:
                continue
            seen.append(aid)
            a = cfg.action(aid)
            if a is not None and a.type == "menu":
                walk(a.items)
    walk(cfg.launcher)
    return [cfg.action(a) for a in seen]


def test_a09_fresh_install_every_home_item_runs_or_says_why(tmp_path, record_property):
    """A9：全新的設定資料夾（從種子複製）＋dry-run 平台：首頁看得到的每一項（含選單裡的）執行都「成功」或「沒送出＋原因」，
    0 個錯誤；預設開著的項目沒有 1.9 清單上的鍵。（內建工具組的部分 P5 的 test_kits 一組一組跑。）"""
    setup = paths.ensure_user_config()
    assert setup.created
    cfg = configmod.load(setup.path)
    rt = Runtime(cfg, DryRunPlatform(), token=TOKEN, port=PORT, home=tmp_path, gestures_dir=tmp_path / "g")
    try:
        items = _home_items(cfg)
        assert all(a is not None for a in items)
        runnable = [a for a in items if a.type != "menu"]
        bad, skipped = [], 0
        for a in runnable:
            res = rt.run_action(a.id, "ui")
            if res.skipped:
                skipped += 1
                assert res.message, a.id                  # 沒送出一定說為什麼
            elif not res.ok:
                bad.append((a.id, res.message))
        risky = [a.id for a in runnable if a.type == "hotkey" and {k.lower() for k in a.keys} in CONSEQUENTIAL]
        numbers(record_property, items=len(runnable), ok=len(runnable) - len(bad) - skipped, skipped=skipped,
                errors=len(bad), consequential=len(risky), commands=sum(a.type == "command" for a in runnable))
        assert not bad and not risky, (bad, risky)
    finally:
        rt.shutdown()


# ================================================================ A11：鏡頭執行緒丟任何例外

@pending("P13", why="現在是「出錯了」＋OpenCV 的英文原文；要「關」＋人話＋30 秒後重試")
def test_a11_camera_thread_exception_is_off_with_a_human_reason(tmp_path, monkeypatch, record_property):
    """A11：鏡頭執行緒丟任何例外 → app 不掛、狀態是「關」、原因是人話（不出現例外的英文字）、其他功能照常。
    （30 秒後重試、在開／設定解析度／讀取／釋放各丟一次：P13 的 test_camera_lifecycle.py）"""
    import gesture_toy.runtime as runtimemod

    def boom(*_a, **_k):
        raise RuntimeError("cv2.error: OpenCV(4.10.0) :-1: error: (-5:Bad argument) in function 'VideoCapture'")
    monkeypatch.setattr(runtimemod, "camera_support", lambda: (True, ""))
    monkeypatch.setattr(cameramod, "ensure_model", boom)
    rt = Runtime(configmod.load(SEED_CONFIG), DryRunPlatform(), token=TOKEN, port=PORT, home=tmp_path)
    try:
        rt.camera_on()
        assert wait_for(lambda: rt.camera_state["state"] not in ("starting",), 5.0)
        state = dict(rt.camera_state)
        numbers(record_property, state=state["state"], message=state["message"][:60])
        assert rt.run_action("snip", "ui").ok                       # 其他功能照常
        assert state["state"] == "off", state
        msg = state["message"]
        assert re.search(r"[\u4e00-\u9fff]", msg) and not re.search(r"cv2|Bad argument|Error|error", msg), msg
    finally:
        rt.shutdown()


# ================================================================ A12：0.3.0 的設定檔不改一個字就讀得進來、行為相同

V030_SPICED = '''
[app]
port = 8765
browser = "edge"
window = "sidebar"
layout = "orbs"
summon_hotkey = ["ctrl", "alt", "space"]
dock = "tray"
edge_dwell = 0.4

[camera]
enabled = false
device = 1
mirror = false
width = 640
height = 480

[gestures]
sensitivity = "normal"
arm_hold = 0.6
cooldown = 1.2
both_hold = 1.5

[gestures.params]
"pose.thumbs_up" = { hold = 0.8 }

[gestures.bindings]
swipe_up = "ui.show"
both_palms = "ui.lock"
"right.motion.swipe_left" = "next"
"left.motion.swipe_left" = "desk-left"
"pose.thumbs_up" = "play"
"fingers.1100.swipe_up" = "ui.toggle"

[navigation]
enabled = true
hand = "right"
step = 0.3
summon_hold = 0
tap_max = 0.5

[air_mouse]
enabled = true
mapping = "absolute"
acceleration = "low"
right_click = false
hotkey = ["ctrl", "alt", "n"]

[media]
target = "spotify"
seek_seconds = 15

[gesture_box]
menu = "music"

[launcher]
items = ["music", "work", "notes"]

[[actions]]
id = "music"
type = "menu"
label = "音樂"
items = ["play", "next", "lofi"]

[[actions]]
id = "play"
type = "hotkey"
label = "播放"
keys = ["playpause"]

[[actions]]
id = "next"
type = "hotkey"
label = "下一首"
keys = ["nexttrack"]
hide_first = true

[[actions]]
id = "desk-left"
type = "hotkey"
label = "左邊的桌面"
keys = ["ctrl", "win", "left"]

[[actions]]
id = "lofi"
type = "url"
label = "Lo-fi"
url = "https://example.com/lofi"
browser = "chrome"
profile = "Profile 1"
private = true

[[actions]]
id = "work"
type = "menu"
label = "工作"
items = ["status", "folder"]

[[actions]]
id = "status"
type = "command"
label = "git status"
argv = ["git", "status"]
cwd = "C:/work/sandbox-app"
mode = "capture"
timeout = 10

[[actions]]
id = "folder"
type = "open"
label = "專案資料夾"
path = "C:/work/sandbox-app"

[[actions]]
id = "notes"
type = "url"
label = "example.com 筆記"
url = "https://example.com/notes"
'''


def test_a12_a_spiced_v030_config_reads_unchanged_and_behaves_the_same(record_property):
    """A12：0.3.0 寫法的設定檔（舊名字、分左右手、手指組合、逐手勢參數、導覽、空中滑鼠、媒體、各種動作；沒有任何 v0.4.0 的節）
    不改一個字就讀得進來，綁定、首頁、動作、手勢的數字跟 0.3.0 一樣。（種子那一份：P5 的 test_kits）"""
    cfg = configmod.parse(V030_SPICED)
    sig = {
        "bindings": {g: cfg.resolve_binding(g, h) for g, h in [
            ("motion.swipe_up", R), ("two.both_open", None), ("motion.swipe_left", R), ("motion.swipe_left", L),
            ("pose.thumbs_up", L), ("fingers.1100.swipe_up", R), ("motion.swipe_right", R)]},
        "launcher": list(cfg.launcher),
        "types": {a: cfg.action(a).type for a in ("music", "play", "next", "lofi", "status", "folder", "notes")},
    }
    numbers(record_property, actions=len([a for a in cfg.actions.values() if not a.builtin]), bindings=len(cfg.bindings))
    assert sig == {
        "bindings": {"motion.swipe_up": "ui.show", "two.both_open": "ui.lock", "motion.swipe_left": "desk-left",
                     "pose.thumbs_up": "play", "fingers.1100.swipe_up": "ui.toggle", "motion.swipe_right": None},
        "launcher": ["music", "work", "notes"],
        "types": {"music": "menu", "play": "hotkey", "next": "hotkey", "lofi": "url", "status": "command",
                  "folder": "open", "notes": "url"},
    }
    assert cfg.resolve_binding("motion.swipe_left", R) == "next"
    d = cfg.detector
    assert (d.sensitivity, d.arm_hold, d.cooldown, d.both_hold) == ("normal", 0.6, 1.2, 1.5)
    assert cfg.gesture_params == {"pose.thumbs_up": {"hold": 0.8}}
    nxt, lofi, status = cfg.action("next"), cfg.action("lofi"), cfg.action("status")
    assert nxt.hide_first and nxt.keys == ("nexttrack",)
    assert (lofi.browser, lofi.profile, lofi.private) == ("chrome", "Profile 1", True)
    assert status.argv == ("git", "status") and status.cwd == "C:/work/sandbox-app" and status.timeout == 10
    assert (cfg.navigation.hand, cfg.navigation.step, cfg.navigation.summon_hold, cfg.navigation.tap_max) == \
           (R, 0.3, 0.0, 0.5)
    am = cfg.air_mouse
    assert (am.enabled, am.mapping, am.acceleration, am.right_click, am.hotkey) == \
           (True, "absolute", "low", False, ("ctrl", "alt", "n"))
    assert (cfg.camera.enabled, cfg.camera.device, cfg.camera.mirror) == (False, 1, False)
    assert (cfg.app.browser, cfg.app.dock, cfg.app.edge_dwell) == ("edge", "tray", 0.4)
    assert cfg.gesture_box.menu == "music" and cfg.media.target == "spotify" and cfg.media.seek_seconds == 15
    # v0.4.0 的新節沒寫＝0.3.0 的行為：沒有開任何工具組
    assert not cfg.kits.enabled


# ================================================================ A13：內建工具組升級（少一項、多一項、改名）

def test_a13_kits_pointing_at_missing_kits_or_items_still_load():
    """A13（契約第 5 節，P0 已經接上）：[kits] 指到不存在的組、不存在的項目（升級時少一項、改名）不是錯誤。"""
    cfg = configmod.parse('[kits]\nenabled = ["media", "gone-kit"]\n\n[kits.item."kit.gone-kit.old-name"]\nlabel = "改過的"\n')
    assert list(cfg.kits.enabled) == ["media", "gone-kit"]


def _first_kit_item() -> tuple[str, str] | None:
    kits = sorted(paths.kits_dir().glob("*.toml")) if paths.kits_dir().is_dir() else []
    for f in kits:
        m = re.search(r'^\s*id\s*=\s*"(kit\.[^"]+)"', f.read_text(encoding="utf-8"), re.M)
        if m and m.group(1).count(".") >= 2:
            return f.stem, m.group(1)
    return None


@pending("P5", why="config/kits/ 還沒有組、[kits] 還沒有合併（KitsConfig 只是形狀）")
def test_a13_a_user_rename_survives_and_the_kit_item_is_there():
    """A13：開一組內建工具組、改它一項的名字、再指一個已經不存在的項目：讀得進來、那一項是改過的名字（使用者的修改都在）。"""
    found = _first_kit_item()
    assert found, "config/kits/ 裡沒有工具組"
    kit, item = found
    cfg = configmod.parse(f'[kits]\nenabled = ["{kit}"]\n\n[kits.item."{item}"]\nlabel = "我改的名字"\n\n'
                          f'[kits.item."kit.{kit}.removed-in-this-version"]\nlabel = "舊的"\n')
    a = cfg.action(item)
    assert a is not None and a.label == "我改的名字"
    assert cfg.action(f"kit.{kit}.removed-in-this-version") is None


# ================================================================ A14、A15、A16：多快

def _prompt_swipes(n: int):
    import random
    out = []
    for i in range(n):
        s = realistic.prompt_swipe("up", random.Random(f"prompt:{SEED}:{i}"))
        out.append((s, realistic.camera_view(realistic.swipe_frames(s, seed=i), seed=i)))
    return out


def _pct(xs: list[float], p: float) -> float:
    v = sorted(xs)
    return v[min(len(v) - 1, max(0, math.ceil(p * len(v)) - 1))] if v else math.nan


@pytest.fixture(scope="module")
def prompt_timing(tmp_path_factory):
    """60 個「圈圈跑滿就滑」的人（收起來的時候）：(張開停住 → ui.show 送出的秒數, 觸發那一格的 Python 花幾 ms)。"""
    r = Run(tmp_path_factory.mktemp("a16"), visible=False)
    took, frame_ms = [], []
    t = 0.0
    try:
        for _s, frames in _prompt_swipes(60):
            r.rt.ui_visible = False
            before = len(r.actions)
            hold_start = t + 0.3 + 0.4          # swipe_frames：0.3 秒沒有手、0.4 秒舉起來，之後停住
            start_frame = len(r.frame_ms)
            t = r.feed(frames, t0=t)
            new = r.actions[before:]
            if [a for _, a in new] == ["ui.show"]:
                took.append(new[0][0] - hold_start)
                frame_ms.append(dict(r.frame_ms[start_frame:])[new[0][0]])
    finally:
        r.close()
    return took, frame_ms


def test_a16_a_direct_gesture_reaches_the_action_within_1_5_s(prompt_timing, record_property):
    """A16（直接手勢）：看到圈圈跑滿就滑的人，從張開手掌停住到動作送出 p95 ≤ 1.5 秒（手勢規定的時間＋延遲；合成的時間軸）。
    另外三條路（快選環、數字鍵、搜尋）在網頁：e2e 標「A16」的那一步。"""
    took, _ = prompt_timing
    p95 = _pct(took, 0.95)
    numbers(record_property, gesture_p50_s=round(_pct(took, 0.5), 2), gesture_p95_s=round(p95, 2), n_ok=len(took))
    assert len(took) >= 54                  # 這些人滑得很標準（≥ 1.4 個手掌、不沉）：≥ 9 成要成
    assert p95 <= 1.5


def test_a14_a15_the_python_half_of_the_reaction_is_fast(prompt_timing, record_property):
    """A14／A15 的 Python 那一半：手勢完成的那一格從進來到判完、送出 ``ui.show`` 的時間 p95 ≤ 75 ms
    （A14 的 150 ms 只給 Python 一半，剩下給網頁；dry-run、CI 的機器）。網頁那一半在 e2e 標「A14」「A15」的那一步。"""
    _, frame_ms = prompt_timing
    p95 = _pct(frame_ms, 0.95)
    numbers(record_property, python_fire_frame_p50_ms=round(_pct(frame_ms, 0.5), 2), python_fire_frame_p95_ms=round(p95, 2))
    assert frame_ms and p95 <= 150 / 2


# ================================================================ A17：食指捏 1000 次不會送出右鍵或中鍵

def test_a17_a_thousand_index_pinches_never_send_right_or_middle(runs, record_property):
    """A17：空中滑鼠開著，20 個人各捏 50 次（拇指碰食指、快快放開；手的大小、角度、骨頭都不一樣）：右鍵、中鍵 0 次；
    左鍵漏掉的 ≤ 5%。（9.10 的 1～10、研究的 12 條門檻：P2 的 test_mouse_buttons.py／test_cursor_realism.py）"""
    r = runs("a17", air=True)
    r.feed(realistic.index_pinch_stream(1000, seed=SEED), t0=0.0)
    by = {}
    for b in r.downs():
        by[b[1]] = by.get(b[1], 0) + 1
    numbers(record_property, pinches=1000, left=by.get("left", 0), right=by.get("right", 0), middle=by.get("middle", 0))
    assert by.get("right", 0) == 0 and by.get("middle", 0) == 0
    assert by.get("left", 0) >= 950


# ================================================================ A18：紀錄與隱私

def _run_some(cfg, home: Path) -> Runtime:
    rt = Runtime(cfg, DryRunPlatform(), token=TOKEN, port=PORT, home=home, gestures_dir=home / "g")
    for aid in ("snip", "play-pause", "wiki"):
        rt.run_action(aid, "ui")
        rt.handle_gesture("motion.swipe_left", "simulate", hand=R)
    return rt


def _history_lines() -> list[str]:
    f = paths.history_file()
    return f.read_text(encoding="utf-8").splitlines() if f.exists() else []


def test_a18_history_off_leaves_nothing_on_disk(tmp_path, record_property):
    """A18：``[privacy] history = "off"``：執行了動作、觸發了手勢，硬碟上 0 筆紀錄。"""
    text = SEED_CONFIG.read_text(encoding="utf-8") + '\n[privacy]\nhistory = "off"\n'
    rt = _run_some(configmod.parse(text), tmp_path)
    rt.shutdown()
    numbers(record_property, history_lines=len(_history_lines()))
    assert _history_lines() == []


@pending("P11", why="紀錄還沒有寫檔（history.py 是空殼）")
def test_a18_history_keep_writes_ids_not_contents(tmp_path, record_property):
    """A18 的另一半（不讓上面那條變成「什麼都沒寫所以過」）：``history = "keep"`` 會寫，而且只有 id，沒有網址、路徑、指令。"""
    text = SEED_CONFIG.read_text(encoding="utf-8") + '\n[privacy]\nhistory = "keep"\n'
    rt = _run_some(configmod.parse(text), tmp_path)
    rt.shutdown()
    lines = _history_lines()
    numbers(record_property, history_lines=len(lines))
    assert lines and any("snip" in ln for ln in lines)
    assert not any("wikipedia" in ln or "http" in ln for ln in lines)


# ================================================================ 負責的包自己的測試檔（tools/acceptance_report.py 也會跑它們）

OWNER_SUITES = [
    ("A5", "tests/test_presence.py", "P1"),
    ("A13", "tests/test_kits.py", "P5"),
    ("A17", "tests/test_mouse_buttons.py", "P2"),
    ("A17", "tests/test_cursor_realism.py", "P2"),
    ("A18", "tests/test_myfiles.py", "P9"),
    ("A18", "tests/test_history.py", "P11"),
]


@pytest.mark.parametrize("item,path", [
    pytest.param(a, p, marks=pending(pkg, why=f"{p} 還沒有"), id=f"{a}-{Path(p).stem}") for a, p, pkg in OWNER_SUITES])
def test_a05_a13_a17_a18_owner_suites_exist(item, path):
    assert (ROOT / path).is_file(), path


# ================================================================ P14：畫面上的字

OLD_WORDS = ("解鎖", "手勢鎖")


@pending("P4", "P12", "契約", why="「解鎖」→「準備好」、「手勢鎖」→「暫停手勢」（app.js、settings.js 是共用檔：要改契約）")
def test_wording_the_screen_no_longer_says_unlock_or_gesture_lock(record_property):
    """1.10、P14：畫面上不再出現「解鎖」「手勢鎖」（v0.4.0 叫「準備」「暫停手勢」）。掃 web/ 的 .js 與 .html。"""
    hits = {}
    for f in sorted((ROOT / "gesture_toy" / "web").glob("*")):
        if f.suffix in (".js", ".html"):
            n = sum(f.read_text(encoding="utf-8").count(w) for w in OLD_WORDS)
            if n:
                hits[f.name] = n
    numbers(record_property, files=hits)
    assert not hits, hits


# ================================================================ 產生器本身（library/realistic.py、synth.py）

def test_gen_everyday_kinds_are_deterministic_and_show_hands(everyday):
    for kind, frames in everyday.items():
        assert realistic.minutes(frames) >= 0.99, kind
        seen = sum(1 for f in frames if f.hands) / len(frames)
        assert 0.3 < seen < 0.95, (kind, seen)
        assert all(b.t > a.t for a, b in zip(frames, frames[1:])), kind
    again = realistic.everyday_stream("typing", SECONDS_EACH, SEED)
    assert [f.hands for f in again] == [f.hands for f in everyday["typing"]]
    other = realistic.everyday_stream("typing", 10, SEED + 1)
    assert [f.hands for f in other[:60]] != [f.hands for f in everyday["typing"][:60]]


def test_gen_face_motions_are_in_the_face_zone_and_smaller():
    """抓頭、推眼鏡、撥頭髮：手掌中心進到 4.1 的頭的區域，而且比同一個人在胸前時小（≤ 0.75 倍＝presence 的訊號）。"""
    import random
    import statistics

    x0, y0, x1, y1 = realistic.FACE_ZONE
    for kind in ("scratch_head", "adjust_glasses", "brush_hair"):
        for i in range(5):
            size = random.Random(f"everyday:{kind}:{SEED}:{i}").uniform(0.11, 0.24)   # everyday_clip 的第一個亂數＝這個人的手
            palms = []
            for f in realistic.everyday_clip(kind, SEED, i):
                for h in f.hands:
                    lm = h.landmarks
                    cx, cy = sum(lm[j][0] for j in (0, 5, 9, 13, 17)) / 5, sum(lm[j][1] for j in (0, 5, 9, 13, 17)) / 5
                    if x0 <= cx <= x1 and y0 <= cy <= y1:
                        palms.append(math.hypot((lm[9][0] - lm[0][0]) * f.aspect, lm[9][1] - lm[0][1]))
            assert palms, (kind, i)
            assert statistics.median(palms) <= 0.8 * size, (kind, i, statistics.median(palms), size)


def test_gen_conditions_do_what_they_say():
    s = realistic.Swipe("up", size=0.16, start=(0.5, 0.6), distance=1.8, duration=0.4)
    frames = realistic.swipe_frames(s, seed=1)
    with_hands = [f for f in frames if f.hands]
    dropped = synth.drop_every(frames, 3)
    assert sum(1 for f in dropped if f.hands) == len(with_hands) - len(with_hands) // 3
    m = synth.mirror(frames)
    assert {h.handedness for f in m for h in f.hands} == {"Left"}
    assert m[20].hands[0].landmarks[0][0] == pytest.approx(1 - frames[20].hands[0].landmarks[0][0])
    d = synth.dim(frames, score=0.5)
    assert d[20].hands[0].score == pytest.approx(frames[20].hands[0].score * 0.5)
    low = realistic.everyday_stream("talk", 5, SEED, "low_light")
    assert low[1].t - low[0].t == pytest.approx(1 / 15)
    joined = synth.concat([frames, frames])
    assert all(b.t > a.t for a, b in zip(joined, joined[1:])) and len(joined) == 2 * len(frames)
    left = realistic.condition_swipe_set("right", 3, seed=SEED, condition="left_handed")
    assert all(sw.direction == "right" and sw.hand == "Left" for sw, _ in left)


def test_gen_pinch_kinds_differ_the_way_the_navigator_cares_about():
    import random

    nav = NavConfig()
    made = {k: [realistic.random_pinch(k, random.Random(f"pinch:{k}:{SEED}:{i}")) for i in range(30)]
            for k in ("snap", "lazy", "adjust", "hold")}
    for p in made["snap"] + made["lazy"]:
        assert p.held + p.close < nav.tap_max and p.drift < nav.tap_move and p.settle >= nav.settle
    assert all(abs(p.steps) >= nav.step for p in made["adjust"])
    assert all(p.held > nav.tap_max for p in made["hold"])
    p, frames = realistic.pinch_set("snap", 1, seed=SEED)[0]
    assert p == made["snap"][0] and any(f.hands for f in frames)   # pinch_set 用的就是同一個亂數


def test_gen_track_score_reaches_the_camera_frame():
    sc = synth.Script(seed=1).add(0.2, synth.Track(pose="open_palm", pos=(0.5, 0.5), score=0.42))
    (t, hands), *_ = library_frames(sc.build())
    assert hands[0].score == pytest.approx(0.42)
    default = synth.Script(seed=1).add(0.2, synth.still("open_palm", (0.5, 0.5))).build()
    assert default[0].hands[0].score == pytest.approx(0.97)      # 沒寫＝跟以前一樣


def test_gen_every_acceptance_test_is_a_row_of_the_report(monkeypatch):
    """tools/acceptance_report.py 照測試名把結果放進 A1～A18（＋§4、字串）：這裡的每一個驗收測試都要對得到一列。"""
    import importlib.util
    import sys

    spec = importlib.util.spec_from_file_location("acceptance_report", ROOT / "tools" / "acceptance_report.py")
    report = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "acceptance_report", report)   # dataclass 要找得到自己的模組
    spec.loader.exec_module(report)
    rows = {item[0] for item in report.ITEMS}
    assert {f"A{i}" for i in range(1, 19)} <= rows
    tests = [n for n in globals() if n.startswith("test_") and not n.startswith("test_gen_")]
    assert len(tests) >= 25
    for name in tests:
        assert report.item_of(f"tests/test_everyday.py::{name}") in rows, name
    assert report.item_of("tests/test_everyday.py::test_a05_a13_a17_a18_owner_suites_exist[A13-test_kits]") == "A13"
    json.dumps([{"numbers": {"rate": 0.9, "files": {"app.js": 1}}}], ensure_ascii=False)   # --json 寫得出來
