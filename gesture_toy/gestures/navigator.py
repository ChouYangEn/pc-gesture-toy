"""用手操作右邊那一排球：捏住上下移動＝選、快速捏一下＝進入、捏住左右＝換頁；可選的「食指模式」。

純 Python、不碰鏡頭（tests/test_navigator.py 用合成的軌跡測）。**它不執行任何動作**：只送 ``nav`` 事件給網頁，
網頁照著移動焦點圈；「進入」跟按 Enter 一樣，由網頁用 id 呼叫 ``POST /api/actions/{id}``（跟滑鼠點一樣）。
會觸發綁定的手勢還是只從手勢庫來（``gestures/library``）。

對應（跟鍵盤同一套，``web/orbs.js``）::

    捏住往上／往下   ＝ ↑ ↓   在現在這一排（球，或打開的選項）裡移動焦點；一格＝``step`` 個手掌，有「段落感」
    快速捏一下       ＝ Enter  打開那顆球／執行那個選項（展開子選單）
    捏住往左        ＝ ←      往裡面一頁：打開選項、展開子選單（選項就是往左展開的，手跟著它走）
    捏住往右        ＝ → Esc  退回上一頁（往螢幕邊、球那邊回去）

**放開本身什麼都不做**（2026-12 擁有者實際用過之後改的：捏住之後常常要先調位置，放開就進入會誤點）：
- 進入只有「快速捏一下」（snap）：``tap_max`` 秒內放開、捏著的時候手幾乎沒動（手掌中心 < ``tap_move`` 個手掌）、
  這一次捏沒有選過也沒有換過頁（:func:`is_snap`；手勢盒用同一條規則）。
- 捏住上下選、左右換頁之後放開＝結束，焦點留在那裡；捏住超過 ``tap_max`` 秒再放開、捏著動了一點再放開＝什麼都不做。
  所以可以先捏住、想好、調好位置再動，不用怕放開的那一下。

安全（手的狀態只有一個模型：``gestures/presence.py``；這裡用它的數字與 :class:`~gesture_toy.gestures.presence.Grace`）：
- 手剛進畫面（< ``settle`` 秒）的捏不算快速捏一下（剛伸進來抓東西的）；被中斷的捏、**帶著捏回來的手**要先放開（``need_release``）。
- 捏著選到一半追蹤閃了（在畫面中間跟丟）：這一次捏先留著，最多 ``presence.DRAG_GRACE`` 秒（從邊緣出去 ``EDGE_EXIT`` 秒）；
  回來還捏著、離不見的地方不遠＝**接著選**（從回來的位置重新算，不跳；焦點不動）；回來沒捏著、離太遠、超過時間＝結束（**不進入**）。
  跟丟過的那一次捏放開也不進入。
- presence 說這隻手暫停了（握拳、鍵盤帶、遠的手：:attr:`HandSample.paused`）＝那一次捏馬上結束、不進入。
- 收成右邊一條時：捏住不動 ``summon_hold`` 秒＝展開（``summon``）；這一次的捏到放開為止都不再做別的。
- 正在導覽的那隻手（含放開後 ``after`` 秒）不觸發任何手勢：``busy(hand, t)``（runtime 拿它過濾手勢庫的 fire）。
  例外：還沒選過、沒換過頁的捏讓給手勢庫（``yields``）——綁了「OK」「捏」的人停住照樣觸發，那一次捏就不算導覽。

加速（``acceleration``）：像滑鼠的指標加速，手動得快，一個手掌距離走的格數變多（off｜low｜high）。

食指模式（``pointer``）：比「食指」（只有食指伸直）時，食指尖的上下位置對到清單（畫面中間 ``POINT_BAND`` 那一段＝整排）；
快速捏一下＝進入。手指往大拇指靠的那一下會把位置拖走，所以捏的時候焦點退回 0.2 秒前的位置。
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from typing import Iterable, Mapping

from .landmarks import INDEX_MCP, INDEX_TIP, MIDDLE_TIP, RING_TIP, THUMB_TIP, HandFrame
from .library.tracking import OneEuro
from .presence import LOST_GRACE, Grace, leaving
from .strokes import ema_weight

HANDS = ("left", "right")
HAND_CHOICES = ("any", "left", "right")
ACCELERATIONS = ("off", "low", "high")

# 加速曲線：手的速度（手掌／秒）從 V_LO 到 V_HI，倍率從 1 平滑升到上限
ACCEL_MAX = {"off": 1.0, "low": 2.0, "high": 3.5}
V_LO, V_HI = 1.5, 6.0
MAX_STEPS_PER_FRAME = 4      # 一格畫面最多走幾格（追蹤跳一下不會整排飛過去）
VERTICAL_OK = 0.6            # 上下要至少是左右的這麼多倍才算「上下」（斜的不算換頁也不算選）
PAGE_DOMINANCE = 1.5         # 左右要是上下的這麼多倍才算換頁
POINT_BAND = (0.2, 0.8)      # 食指模式：畫面高度的這一段對到整排（手不用舉到鏡頭邊上）
POINT_SETTLE = 0.15          # 比「食指」要穩住多久才開始移動焦點
POINT_MIN_CHANGE = 0.01      # 位置變多少才送一次
POINT_REWIND = 0.2           # 捏的時候焦點退回幾秒前的位置
SUMMON_STILL = 0.3           # 收起時捏住展開：捏的那一點離起點最多幾個手掌（再多＝在動，不展開）


@dataclass(frozen=True)
class NavConfig:
    enabled: bool = True
    hand: str = "any"            # any｜left｜right：哪隻手可以操作
    step: float = 0.35           # 上下移動幾個手掌＝一格
    page: float = 0.9            # 左右移動幾個手掌＝換一頁
    acceleration: str = "low"    # off｜low｜high
    pointer: bool = False        # 食指模式
    summon_hold: float = 0.8     # 收起來時：捏住不動幾秒展開（0＝不用捏住展開）
    confirm: float = 0.08        # 捏住多久才算開始（擋一兩格的誤判）
    tap_max: float = 0.4         # 快速捏一下（＝進入）：捏住到放開要在這麼短之內；更久再放開＝什麼都不做
    tap_move: float = 0.25       # 快速捏一下：捏著的時候手掌中心最多動幾個手掌；更多＝在移動，放開不進入
    settle: float = 0.3          # 手要先在畫面裡這麼久，快速捏一下才算（剛伸進來抓東西的不算）
    after: float = 0.3           # 放開後這隻手還要「忙」多久（不觸發手勢）
    min_cutoff: float = 1.5      # 1€ 濾波（捏的那一點）
    beta: float = 0.4


@dataclass(frozen=True)
class HandSample:
    """一隻手這一格給導覽（與空中滑鼠）用的樣子。座標：``point``／``center`` 是「畫面高度＝1」的單位，
    ``tip``／``tips2`` 是 0～1 的正規化座標（跟網頁一樣）。"""

    pinching: bool                       # 大拇指碰食指（hands.py 的 hysteresis）
    closing: bool                        # 食指正在往大拇指靠（比放開的門檻近）：指標先定住
    point: tuple[float, float]           # 捏的那一點（拇指尖與食指尖的中點）
    palm: float                          # 手掌大小（手腕到中指根部）
    tip: tuple[float, float]             # 食指尖
    pointing: bool = False               # 只有食指伸直（「食指」）
    middle_pinch: bool = False           # 大拇指碰中指（食指沒碰）：空中滑鼠的右鍵
    two_up: bool = False                 # 食指＋中指伸直、無名指小指收起：空中滑鼠的捲動
    tips2: tuple[float, float] = (0.0, 0.0)  # 食指尖與中指尖的中點
    center: tuple[float, float] = (0.5, 0.5)  # 手掌中心（正規化座標）
    palm_at: tuple[float, float] | None = None  # 手掌中心（「畫面高度＝1」的單位）：量「手有沒有動」，手指開合不會動到它
                                                # （沒有的話用 ``point``；合成的測試軌跡就是這樣）
    paused: str = ""                     # presence 說這隻手暫停了（fist｜keyboard｜far）：不導覽、進行中的那一次捏結束
                                         # （給空中滑鼠的另外有 settling＝對位中、frozen＝凍住的手：presence._view_mouse）
    knuckle: tuple[float, float] | None = None  # 食指根（MediaPipe 第 5 點，正規化座標）：空中滑鼠的錨點（P2）
    fingers: tuple[float, float, float] | None = None  # 拇指尖到食指、中指、無名指指尖的距離 ÷ 手掌：空中滑鼠「哪一根贏」（P2）

    @property
    def where(self) -> tuple[float, float]:
        """量快速捏一下「手有沒有動」用的位置。"""
        return self.palm_at if self.palm_at is not None else self.point


@dataclass(frozen=True)
class NavEvent:
    op: str            # start｜move｜page｜activate｜end｜summon｜point
    hand: str
    data: dict

    def public(self) -> dict:
        return {"type": "nav", "op": self.op, "hand": self.hand, **self.data}


def sample(frame: HandFrame, pinching: bool, pinch_off: float = 0.55, pinch_on: float = 0.35) -> HandSample:
    """``HandTracker`` 的一隻手 → :class:`HandSample`（捏用 tracker 的判斷：跟畫面上畫的一樣）。"""
    size = frame.palm_size or 1e-4
    thumb, index, middle = frame.p(THUMB_TIP), frame.p(INDEX_TIP), frame.p(MIDDLE_TIP)
    ratio = math.hypot(thumb[0] - index[0], thumb[1] - index[1]) / size
    mid_ratio = math.hypot(thumb[0] - middle[0], thumb[1] - middle[1]) / size
    ring = frame.p(RING_TIP)
    ring_ratio = math.hypot(thumb[0] - ring[0], thumb[1] - ring[1]) / size
    ext = {f: frame.finger_extended(f) for f in ("index", "middle", "ring", "pinky")}
    pointing = ext["index"] and not (ext["middle"] or ext["ring"] or ext["pinky"])
    two_up = ext["index"] and ext["middle"] and not (ext["ring"] or ext["pinky"]) and ratio > pinch_off
    tip = frame.points[INDEX_TIP]
    mtip = frame.points[MIDDLE_TIP]
    cx, cy = frame.palm_center
    return HandSample(
        pinching=pinching,
        closing=ratio < pinch_off,
        point=((thumb[0] + index[0]) / 2, (thumb[1] + index[1]) / 2),
        palm=size,
        tip=(tip[0], tip[1]),
        pointing=pointing,
        middle_pinch=mid_ratio < pinch_on and ratio > pinch_off,
        two_up=two_up,
        tips2=((tip[0] + mtip[0]) / 2, (tip[1] + mtip[1]) / 2),
        center=(cx / frame.aspect, cy),
        palm_at=(cx, cy),
        knuckle=(frame.points[INDEX_MCP][0], frame.points[INDEX_MCP][1]),
        fingers=(ratio, mid_ratio, ring_ratio),
    )


def samples_from(tracker) -> dict[str, HandSample]:
    """``HandTracker`` 這一格（``last``＋每隻手的 ``pinching``）→ {"left": …, "right": …}（沒看到的手沒有）。"""
    c = tracker.cfg
    return {name: sample(frame, tracker.hands[name].pinching, c.pinch_off, c.pinch_on)
            for name, frame in tracker.last.items()}


def is_snap(cfg: NavConfig, held: float, moved: float, settled: float = math.inf) -> bool:
    """快速捏一下（snap）＝進入／執行：捏住到放開 ``tap_max`` 秒內、捏著的時候手幾乎沒動（< ``tap_move`` 個手掌）、
    捏之前手已經在畫面裡 ``settle`` 秒（剛伸進來抓東西的不算）。

    工具列（:class:`Navigator`，另外要求這一次捏沒有選過、沒有換過頁）與手勢盒（runtime 給 ``pinch`` 放開的事件帶 ``snap``）
    共用這一條：規則只寫在這裡。捏住一陣子、捏著拖動之後的放開都不算，人可以先捏住調位置。"""
    return held <= cfg.tap_max and moved < cfg.tap_move and settled >= cfg.settle


def accel_gain(speed: float, mode: str) -> float:
    """手的速度（手掌／秒）→ 倍率。慢的時候 1（一格一格很準），快的時候到上限（一下走很多格）。"""
    top = ACCEL_MAX.get(mode, 1.0)
    if top <= 1.0:
        return 1.0
    k = min(1.0, max(0.0, (speed - V_LO) / (V_HI - V_LO)))
    k = k * k * (3 - 2 * k)
    return 1.0 + (top - 1.0) * k


class _Session:
    """一次捏（從捏住到放開）。"""

    def __init__(self, hand: str, t: float) -> None:
        self.hand = hand
        self.t0 = t              # 開始捏的時間
        self.state = "pending"   # pending｜active
        self.origin = (0.0, 0.0)
        self.palm = 1.0
        self.prev = (0.0, 0.0)
        self.prev_t = t
        self.speed = 0.0
        self.ty = 0.0            # 加速過的上下累積（手掌單位）
        self.rx = 0.0            # 從上一個段落到現在的左右位移（原始，手掌單位）
        self.ry = 0.0
        self.far = 0.0           # 捏的那一點離起點最遠多少（濾波過，手掌單位；收起時捏住展開用）
        self.anchor = (0.0, 0.0)  # 開始捏那一格的手掌中心（:attr:`HandSample.where`）
        self.moved = 0.0         # 手掌中心離 anchor 最遠多少（原始，手掌單位；快速捏一下用）
        self.settled = math.inf  # 開始捏之前，手已經在畫面裡多久
        self.last_op = ""        # move｜page
        self.moves = 0
        self.consumed = False    # 收起時捏住展開了：這次捏到放開都不再做別的
        self.lapse: Grace | None = None  # 跟丟的這一段（presence.Grace：等多久、回來算不算接著選）
        self.blinked = False     # 這一次捏跟丟過（超過 LOST_GRACE）：放開不進入
        self.at = (0.0, 0.0)     # 最後看到的手掌中心（:attr:`HandSample.where`）與手掌大小
        self.at_palm = 1.0
        self.center: tuple[float, float] | None = None  # 最後看到的手掌中心（正規化）與時間：算速度
        self.center_t = t
        self.vel = (0.0, 0.0)    # 手掌中心的速度（畫面比例／秒）
        self.out = False         # 最後看到的時候在邊緣帶而且往外（跟丟＝手走了）
        self.raw = (0.0, 0.0)    # 最後看到的捏的那一點（原始）
        self.shift = (0.0, 0.0)  # 接著選：回來的手跟不見的地方差多少（之後的點都扣掉它，像手從沒離開）
        self.filter = OneEuro()


class Navigator:
    def __init__(self, cfg: NavConfig | None = None) -> None:
        self.cfg = cfg or NavConfig()
        self.session: _Session | None = None
        self.seen_since: dict[str, float] = {}
        self.last_seen: dict[str, float] = {}
        self.busy_until: dict[str, float] = {}
        self.need_release: set[str] = set()  # 被中斷的捏：要先放開，同一次捏不會又變成新的一次
        self.point_hand: str | None = None
        self.point_since: float | None = None
        self.point_sent: float | None = None
        self.point_hist: deque[tuple[float, float]] = deque(maxlen=30)

    # ------------------------------------------------------------ 對外

    def set_config(self, cfg: NavConfig) -> None:
        self.cfg = cfg  # 關掉的話，下一格 runtime 會 abort（網頁收得到 end）

    def abort(self, t: float, reason: str) -> list[NavEvent]:
        """不能再導覽了（鎖上、開了別的畫面、空中滑鼠開了…）：進行中的那一次結束（不進入），網頁把提示收掉。"""
        out: list[NavEvent] = []
        if self.session is not None:
            self.need_release.add(self.session.hand)
            self._finish(t, self.session, reason, out)
        if self.point_hand is not None:
            self._stop_point()
        return out

    def reset(self) -> None:
        self.session = None
        self.point_hand = None
        self.point_since = None
        self.point_sent = None
        self.point_hist.clear()

    @property
    def active(self) -> bool:
        """有沒有一次捏正在進行（網頁要畫焦點圈與提示）。"""
        return self.session is not None and self.session.state == "active"

    def busy(self, hand: str | None, t: float) -> bool:
        """這隻手現在（或剛放開、或食指模式正指著）在操作工具列：它的手勢不該觸發。
        ``hand`` 是 both／None（雙手手勢、不知道哪隻手）一律不算忙：雙手張開停住（手勢鎖）永遠比得出來。"""
        if hand in HANDS:
            return self._busy(hand, t)
        return False

    def yields(self, hand: str | None) -> bool:
        """這隻手正在捏、但還沒選過也沒換過頁：讓給手勢庫。綁了「OK」「捏」這種靜態手勢的人，停住觸發了那個手勢，
        這次捏就不算導覽（runtime 接著呼叫 :meth:`abort`，放開也不會進入）。"""
        s = self.session
        return s is not None and s.hand == hand and s.moves == 0 and not s.last_op and not s.consumed

    def _busy(self, hand: str, t: float) -> bool:
        s = self.session
        if s is not None and s.hand == hand:
            return True
        if self.point_hand == hand and self.point_since is not None:
            return True
        return t < self.busy_until.get(hand, -math.inf)

    def allowed(self, hand: str) -> bool:
        return self.cfg.hand == "any" or self.cfg.hand == hand

    def update(self, t: float, samples: Mapping[str, HandSample], visible: bool = True) -> list[NavEvent]:
        """餵一格（兩隻手的樣子；沒看到的手不放），回傳這一格要給網頁的事件。

        ``visible``：啟動器現在是不是展開的。收起時只認「捏住不動＝展開」。
        """
        out: list[NavEvent] = []
        if not self.cfg.enabled:
            return out
        for h in HANDS:
            smp = samples.get(h)
            if smp is None or not smp.pinching:
                self.need_release.discard(h)
            if smp is not None:
                if t - self.last_seen.get(h, -math.inf) > LOST_GRACE:
                    self.seen_since[h] = t  # 剛進畫面（或離開夠久又回來）
                    if smp.pinching and (self.session is None or self.session.hand != h):
                        self.need_release.add(h)  # 帶著捏回來的：要先放開（回來絕不點）
                self.last_seen[h] = t
        s = self.session
        if s is None:
            s = self._maybe_start(t, samples)
        if s is not None:
            self._run(t, s, samples.get(s.hand), visible, out)
        if self.session is None and self.cfg.pointer and visible:
            self._point(t, samples, out)
        elif self.session is None:
            self._stop_point()
        return out

    # ------------------------------------------------------------ 捏

    def _maybe_start(self, t: float, samples: Mapping[str, HandSample]) -> _Session | None:
        for h in self._order():
            smp = samples.get(h)
            if smp is None or not smp.pinching or smp.paused or not self.allowed(h) or h in self.need_release:
                continue
            s = _Session(h, t)
            s.settled = t - self.seen_since.get(h, t)
            s.anchor = smp.where
            s.at, s.at_palm, s.raw = smp.where, max(smp.palm, 1e-3), smp.point
            self.session = s
            return s
        return None

    def _order(self) -> tuple[str, ...]:
        # 食指模式正在用的那隻手優先；其他照右、左
        if self.point_hand in HANDS:
            other = "left" if self.point_hand == "right" else "right"
            return (self.point_hand, other)
        return ("right", "left")

    def _run(self, t: float, s: _Session, smp: HandSample | None, visible: bool, out: list[NavEvent]) -> None:
        c = self.cfg
        if smp is None:
            # 跟丟了：選到一半（active）的那一次先留著（presence 的拖曳寬限），還沒開始的照 LOST_GRACE
            if s.lapse is None:  # 從最後看到的那一格算
                s.lapse = Grace(min(t, s.center_t), s.at, s.at_palm, s.out, held=s.state == "active")
            if s.lapse.expired(t):
                self._finish(t, s, "lost", out)
            return
        if smp.paused:  # presence：這隻手暫停了（握拳、鍵盤帶、遠的手）：這一次捏結束、不進入
            self.need_release.add(s.hand)
            self._finish(t, s, smp.paused, out)
            return
        if s.lapse is not None:
            lapse, s.lapse = s.lapse, None
            if self._back(t, s, smp, lapse, out):
                return
        self._track(t, s, smp)
        hx, hy = smp.where[0] - s.shift[0], smp.where[1] - s.shift[1]
        s.moved = max(s.moved, math.hypot(hx - s.anchor[0], hy - s.anchor[1]) / max(smp.palm, 1e-3))
        point = (smp.point[0] - s.shift[0], smp.point[1] - s.shift[1])
        if not smp.pinching:
            if s.state == "pending":  # 一兩格的捏：當成沒發生
                self.session = None
                return
            self._release(t, s, visible, out)
            return
        if s.state == "pending":
            if t - s.t0 < c.confirm:
                return
            s.state = "active"
            s.filter = OneEuro(c.min_cutoff, c.beta)
            p = s.filter(t, point)
            s.origin = s.prev = p
            s.prev_t = t
            s.palm = max(smp.palm, 1e-3)
            out.append(NavEvent("start", s.hand, {"visible": visible}))
            if self.point_hist and c.pointer:
                self._rewind_point(t, s, out)
            self._stop_point()
            return
        p = s.filter(t, point)
        dt = max(1e-3, t - s.prev_t)
        dx = (p[0] - s.prev[0]) / s.palm
        dy = (p[1] - s.prev[1]) / s.palm
        s.prev, s.prev_t = p, t
        v = math.hypot(dx, dy) / dt
        s.speed = v if s.speed == 0.0 else 0.5 * v + 0.5 * s.speed
        s.far = max(s.far, math.hypot((p[0] - s.origin[0]) / s.palm, (p[1] - s.origin[1]) / s.palm))
        if s.consumed:
            return
        if not visible:
            hold = c.summon_hold
            if hold > 0 and t - s.t0 >= hold and s.far < SUMMON_STILL:
                s.consumed = True
                out.append(NavEvent("summon", s.hand, {}))
            return
        s.rx += dx
        s.ry += dy
        s.ty += dy * accel_gain(s.speed, c.acceleration)
        # 左右：換頁（要夠遠、而且主要是左右）
        if abs(s.rx) >= c.page and abs(s.rx) >= PAGE_DOMINANCE * abs(s.ry):
            out.append(NavEvent("page", s.hand, {"dir": "in" if s.rx < 0 else "out"}))
            s.rx = s.ry = s.ty = 0.0
            s.last_op = "page"
            return
        # 上下：一格一格（帶加速）。主要在左右動的時候不算
        q = s.ty / c.step
        n = int(q + math.copysign(1e-9, q))  # 剛好一整格的時候浮點數別少算一格
        if n and abs(s.ry) >= VERTICAL_OK * abs(s.rx):
            n = max(-MAX_STEPS_PER_FRAME, min(MAX_STEPS_PER_FRAME, n))
            out.append(NavEvent("move", s.hand, {"delta": n}))
            s.ty -= n * c.step
            s.rx = s.ry = 0.0
            s.last_op = "move"
            s.moves += abs(n)

    def _track(self, t: float, s: _Session, smp: HandSample) -> None:
        """記下最後看到的地方、速度、是不是正在往畫面外走（跟丟時 :class:`Grace` 要知道）。"""
        dt = t - s.center_t
        if s.center is not None and 0 < dt <= LOST_GRACE:
            k = ema_weight(0.5, dt)
            vx, vy = (smp.center[0] - s.center[0]) / dt, (smp.center[1] - s.center[1]) / dt
            s.vel = (k * vx + (1 - k) * s.vel[0], k * vy + (1 - k) * s.vel[1])
        s.center, s.center_t = smp.center, t
        s.at, s.at_palm, s.raw = smp.where, max(smp.palm, 1e-3), smp.point
        s.out = bool(leaving((smp.center, smp.tip), s.vel))

    def _back(self, t: float, s: _Session, smp: HandSample, lapse: Grace, out: list[NavEvent]) -> bool:
        """跟丟之後回來了（4.3 同一套給用手選）：還捏著、離不見的地方不遠＝接著選（從回來的位置重新算，不跳、焦點不動）；
        離太遠＝結束（可能是另一隻手）；跟丟超過 LOST_GRACE 又沒捏著＝結束（不進入）。回傳 True＝這一格處理完了。"""
        verdict = lapse.back(smp.where, smp.palm, smp.pinching)
        long_gap = t - lapse.since > LOST_GRACE
        if verdict == "far":
            if smp.pinching:
                self.need_release.add(s.hand)
            self._finish(t, s, s.last_op or "lost", out)
            return True
        if verdict == "release":
            if long_gap:
                self._finish(t, s, s.last_op or "lost", out)
                return True
            return False  # 掉一兩格就放開：照一般的放開
        s.blinked = s.blinked or long_gap
        # 接著選：之後的點都扣掉「回來的地方 − 不見的地方」，像手從沒離開（濾波、起點、離起點多遠都不跳；
        # 不見之前還沒追上的那一點點照樣算進去）
        s.shift = (s.shift[0] + smp.point[0] - s.raw[0], s.shift[1] + smp.point[1] - s.raw[1])
        s.center = None
        return False

    def _release(self, t: float, s: _Session, visible: bool, out: list[NavEvent]) -> None:
        """放開。只有「快速捏一下」會進入（:func:`is_snap`）；其他的放開只是結束，焦點留在原地。"""
        if s.consumed or not visible:
            self._finish(t, s, "summoned" if s.consumed else "hidden", out)
            return
        if s.blinked:  # 這一次捏跟丟過：放開不進入（焦點留著）
            self._finish(t, s, s.last_op or "lost", out)
            return
        if s.last_op:  # 捏著選過（move）或換過頁（page）：放開只是結束
            self._finish(t, s, s.last_op, out)
            return
        held = t - s.t0
        if is_snap(self.cfg, held, s.moved, s.settled):
            out.append(NavEvent("activate", s.hand, {"how": "snap"}))
            self._finish(t, s, "done", out)
            return
        # 沒進入（end 的 reason；網頁不用分）：手剛伸進畫面、捏住太久、捏著拖動了一點（還不到一格）
        reason = "settle" if s.settled < self.cfg.settle else "held" if held > self.cfg.tap_max else "drag"
        self._finish(t, s, reason, out)

    def _finish(self, t: float, s: _Session, reason: str, out: list[NavEvent]) -> None:
        if s.state == "active":
            out.append(NavEvent("end", s.hand, {"reason": reason}))
        self.busy_until[s.hand] = t + self.cfg.after
        self.session = None

    # ------------------------------------------------------------ 食指模式

    def _point(self, t: float, samples: Mapping[str, HandSample], out: list[NavEvent]) -> None:
        h = self.point_hand
        keep = h is not None and h in samples and not samples[h].paused and (samples[h].pointing or samples[h].closing)
        if not keep:
            h = next((x for x in self._order() if x in samples and samples[x].pointing and not samples[x].paused
                      and self.allowed(x)), None)
            if h != self.point_hand:
                self._stop_point()
                self.point_hand = h
                self.point_since = t if h is not None else None
        if h is None:
            return
        smp = samples[h]
        since = self.point_since if self.point_since is not None else t
        if smp.closing or t - since < POINT_SETTLE:
            return
        lo, hi = POINT_BAND
        y = min(1.0, max(0.0, (smp.tip[1] - lo) / (hi - lo)))
        self.point_hist.append((t, y))
        if self.point_sent is None or abs(y - self.point_sent) >= POINT_MIN_CHANGE:
            self.point_sent = y
            out.append(NavEvent("point", h, {"y": round(y, 3)}))

    def _rewind_point(self, t: float, s: _Session, out: list[NavEvent]) -> None:
        """開始捏的時候：手指往大拇指靠會把位置往下拖。退回 POINT_REWIND 秒前的位置。"""
        before = [y for (tt, y) in self.point_hist if tt <= s.t0 - POINT_REWIND]
        y = before[-1] if before else self.point_hist[0][1]
        if self.point_sent is None or abs(y - self.point_sent) >= POINT_MIN_CHANGE:
            out.append(NavEvent("point", s.hand, {"y": round(y, 3), "rewind": True}))
            self.point_sent = y

    def _stop_point(self) -> None:
        if self.point_hand is not None:
            self.busy_until[self.point_hand] = max(self.busy_until.get(self.point_hand, -math.inf),
                                                   (self.point_hist[-1][0] if self.point_hist else 0.0) + self.cfg.after)
        self.point_hand = None
        self.point_since = None
        self.point_sent = None
        self.point_hist.clear()


def events_public(events: Iterable[NavEvent]) -> list[dict]:
    return [e.public() for e in events]
