"""兩隻手：每隻手一個 :class:`GestureDetector`（武裝、滑動），加上捏（手勢盒的「點」）、指標、雙手手勢。

純 Python、不碰鏡頭，用合成的手測（tests/test_hands.py）。

**現在只給畫面用**（骨架、指標、捏、武裝動畫、沒滑成的原因）：會執行動作的手勢（含雙手張開停住＝``two.both_open``）
全部來自手勢庫，見 ``gestures/link.py``。``HandTracker.last``（分好的左右手）也是手勢庫的輸入，兩邊的「左手」一定是同一隻。

- **哪隻手**：MediaPipe 的 handedness（camera.py 已經照 mirror 換成你的手）；兩隻手說成同一邊、或沒說的話，
  用畫面上的左右位置分（鏡像的畫面：你的左手在左邊）。
- **捏**：拇指尖到食指尖的距離（手掌大小的倍數，平滑過）低於 ``pinch_on`` 算捏住、高於 ``pinch_off`` 才算放開，
  中間不變（hysteresis：不會在門檻上抖）。快捏快放的人放開時手指常常只鬆到中間（P14 的 A7「lazy」）：捏住 ``LOOSEN_WITHIN``
  秒內、比捏得最緊的時候又張開 ``LOOSEN`` 個手掌（而且離 ``pinch_on`` 夠遠）也算放開。事件 ``pinch_start``／``pinch_end``；``pinch_end`` 帶這一次捏的量測
  （``held`` 捏了幾秒、``moved`` 手掌中心最遠動了幾個手掌、``settled`` 捏之前手在畫面裡幾秒），
  runtime 拿它們問 ``navigator.is_snap``：手勢盒只在「快速捏一下」的放開時執行（跟工具列同一條規則）。
- **指標**：食指尖（平滑過）。手指開始往拇指靠（比 ``pinch_off`` 近）時指標先定住，捏的那一下才不會把指標拖走。
- **雙手張開停住**（``both_palms``）：兩隻手都張開、都停住 ``both_hold`` 秒＝一次；兩隻手要先放下（不是張開）
  才會有下一次。觸發後兩隻手的偵測器都重來，不會接著變成滑動。
- **左右手說反**（P1）：畫面裡只有一隻手、在同一個位置、上一格才看到，MediaPipe 卻換了左右＝說反了（側面、動態模糊）：
  先照上一格的名字，新的名字連續 ``FLIP_ACCEPT`` 秒才換過去（真的換手不會在同一個位置）。每一次說反都記下來
  （:meth:`HandTracker.flips`；``presence`` 拿它判「手看不清楚」）。
- **這一次捏不算**（P1，:meth:`HandTracker.veto`）：presence 說這隻手還沒穩、在忙、握拳、在鍵盤帶…，那一次捏放開時
  ``pinch_end`` 的 ``settled`` 寫 0、帶 ``veto``：手勢盒就不會把它當成「快速捏一下」執行。
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field, replace

from .detector import DetectorConfig, Event, GestureDetector
from .landmarks import HandFrame
from .strokes import ema_weight

HANDS = ("left", "right")
FLIP_NEAR = 0.6     # 換了左右的手離上一格那隻手幾個手掌以內＝同一隻手（說反了）
LOOSEN = 0.15       # 快捏快放：捏住之後拇指尖到食指尖比最近的時候又張開這麼多（手掌的倍數）＝放開了
LOOSEN_FLOOR = 0.05  # 而且至少比 pinch_on 遠這麼多（在門檻上抖不算）
LOOSEN_WITHIN = 0.6  # 只看捏住這麼短之內的（快捏快放；捏住拖曳、選到一半照原本的 pinch_off，提早放開很貴）
FLIP_ACCEPT = 0.3   # 新的名字連續這麼久才換過去（不是閃一下）


def assign(hands: list[HandFrame], mirror: bool = True) -> dict[str, HandFrame]:
    """最多兩隻手 → {"left": …, "right": …}。"""
    hands = [h for h in hands if h is not None][:2]
    if not hands:
        return {}
    if len(hands) == 1:
        h = hands[0]
        return {h.handedness or "right": h}
    a, b = hands
    if a.handedness and b.handedness and a.handedness != b.handedness:
        return {a.handedness: a, b.handedness: b}
    # 說不清楚：照畫面上的位置。鏡像的畫面裡你的左手在左邊；沒鏡像就反過來
    first, second = sorted(hands, key=lambda h: h.palm_center[0])
    return {"left": first, "right": second} if mirror else {"left": second, "right": first}


@dataclass
class HandState:
    detector: GestureDetector
    pinching: bool = False
    ratio: float | None = None          # 平滑過的捏的距離
    pointer: tuple[float, float] | None = None
    seen: bool = False
    open: bool = False
    seen_since: float = 0.0             # 這隻手這一次進畫面的時間（消失不到 lost_grace 秒的不算離開）
    last_seen: float = -math.inf
    press: tuple[float, tuple[float, float], float] | None = None  # 這一次捏：(開始時間, 手掌中心, 捏之前在畫面裡幾秒)
    moved: float = 0.0                  # 這一次捏，手掌中心離開始的地方最遠幾個手掌
    veto: str = ""                      # 這一次捏不算（presence 說的原因）：放開時不是「快速捏一下」
    tightest: float = 9.0               # 這一次捏，拇指尖到食指尖最近多少（平滑過）
    flip_times: deque = field(default_factory=lambda: deque(maxlen=16))  # 這隻手被說反的時間


@dataclass
class TwoHands:
    since: float | None = None
    anchor: dict = field(default_factory=dict)  # 開始停住時兩隻手的手掌中心
    ready: bool = True                  # 放下之後才能再一次
    cooldown_until: float = 0.0
    events: list = field(default_factory=list)


class HandTracker:
    def __init__(self, cfg: DetectorConfig | None = None, mirror: bool = True) -> None:
        self.cfg = cfg or DetectorConfig()
        self.mirror = mirror
        self.hands = {h: HandState(GestureDetector(self.cfg)) for h in HANDS}
        self.both = TwoHands()
        self.last: dict[str, HandFrame] = {}
        self._flip: tuple[str, float] | None = None  # 說反了的那個新名字、從什麼時候開始

    def flips(self, hand: str, t: float, window: float = 1.0) -> int:
        """最近 ``window`` 秒這隻手被說反（左右手互換）幾次。"""
        st = self.hands.get(hand)
        return 0 if st is None else sum(1 for x in st.flip_times if t - x <= window)

    def veto(self, hand: str, reason: str) -> None:
        """presence（P1）：這隻手現在不算數（剛回來還沒穩、手在忙、握拳、鍵盤帶…）：進行中的這一次捏放開時不算
        「快速捏一下」（``pinch_end`` 的 ``settled`` 寫 0、帶 ``veto``）。手勢盒就不會執行它。沒在捏＝什麼都不做。"""
        st = self.hands.get(hand)
        if st is not None and st.press is not None and not st.veto:
            st.veto = reason or "presence"

    # ------------------------------------------------------------ 對外

    def update(self, t: float, hands: list[HandFrame] | HandFrame | None) -> list[Event]:
        if isinstance(hands, HandFrame):
            hands = [hands]
        got = self._steady(t, assign(list(hands or []), self.mirror))
        self.last = got
        events: list[Event] = []
        for name in HANDS:
            st = self.hands[name]
            frame = got.get(name)
            for ev in st.detector.update(t, frame):
                events.append(_with_hand(ev, name))
            st.seen = frame is not None
            st.open = bool(frame and frame.is_open_palm(self.cfg.require_thumb))
            self._pinch(t, name, st, frame, events)
        self._both(t, events)
        return events

    def snapshot(self, t: float) -> dict:
        snaps = {h: self.hands[h].detector.snapshot(t) for h in HANDS}
        order = {"armed": 4, "cooldown": 3, "arming": 2, "idle": 1}
        lead = max(HANDS, key=lambda h: (order.get(snaps[h]["state"], 0), snaps[h]["hand"], h == "right"))
        out = dict(snaps[lead])
        out["lead"] = lead
        out["hands"] = snaps
        if self.both.since is not None:
            out["both"] = round(min(1.0, (t - self.both.since) / self.cfg.both_hold), 3)
        return out

    def hand_info(self) -> list[dict]:
        """給網頁的：每隻手的 21 個點、指標、有沒有捏、是不是張開（只有座標，沒有影像）。"""
        out = []
        for name, frame in self.last.items():
            st = self.hands[name]
            out.append({
                "hand": name,
                "points": [[round(x, 4), round(y, 4)] for x, y in frame.points],
                "pointer": [round(st.pointer[0], 4), round(st.pointer[1], 4)] if st.pointer else None,
                "pinch": st.pinching,
                "open": st.open,
            })
        return out

    def _steady(self, t: float, got: dict[str, HandFrame]) -> dict[str, HandFrame]:
        """只有一隻手、上一格也只有一隻、在同一個位置卻換了左右＝MediaPipe 說反了：先照上一格的名字（記一次說反）；
        新的名字連續 FLIP_ACCEPT 秒才換過去。"""
        if len(got) != 1 or len(self.last) != 1:
            self._flip = None
            return got
        (new, f), = got.items()
        (old, pf), = self.last.items()
        if new == old:
            self._flip = None
            return got
        prev = self.hands[old]
        cx, cy = f.palm_center
        px, py = pf.palm_center
        if t - prev.last_seen > self.cfg.lost_grace or math.hypot(cx - px, cy - py) > FLIP_NEAR * max(pf.palm_size, 1e-4):
            self._flip = None
            return got  # 不同位置（或上一隻早就不見了）：真的換手
        if self._flip is None or self._flip[0] != new:
            self._flip = (new, t)
            prev.flip_times.append(t)
        if t - self._flip[1] >= FLIP_ACCEPT:
            self._flip = None
            return got  # 一直是新的名字：換過去（原本說反的是之前那幾格）
        return {old: replace(f, handedness=old)}

    # ------------------------------------------------------------ 捏、指標

    def _pinch(self, t: float, name: str, st: HandState, frame: HandFrame | None, events: list[Event]) -> None:
        c = self.cfg
        if frame is None:
            if st.pinching:
                st.pinching = False
                events.append(Event("pinch_end", t, data={"hand": name, "reason": "lost", **self._measure(t, st)}))
            st.ratio = None
            st.pointer = None
            return
        dt = t - st.last_seen
        if dt > c.lost_grace:
            st.seen_since = t  # 剛進畫面（或離開夠久又回來）
        st.last_seen = t
        r = frame.pinch_ratio
        k = ema_weight(0.5, dt)  # 照時間平滑（30 fps 時一半一半）：鏡頭掉到 15 fps，捏也不會晚兩倍才認出來
        st.ratio = r if st.ratio is None else k * r + (1 - k) * st.ratio
        closing = min(r, st.ratio) < c.pinch_off  # 看原始值：平滑過的會慢一拍，指標會先被拖走
        tip = frame.index_tip
        if st.pointer is None:
            st.pointer = tip
        elif not closing:  # 手指往拇指靠的時候先定住指標
            a = ema_weight(c.pointer_smoothing, dt)
            st.pointer = (a * tip[0] + (1 - a) * st.pointer[0], a * tip[1] + (1 - a) * st.pointer[1])
        hub, size = frame.palm_center, max(frame.palm_size, 1e-4)
        if st.pinching and st.press is not None:
            ax, ay = st.press[1]
            st.moved = max(st.moved, math.hypot(hub[0] - ax, hub[1] - ay) / size)
        if not st.pinching and st.ratio < c.pinch_on:
            st.pinching = True
            st.press, st.moved, st.veto, st.tightest = (t, hub, t - st.seen_since), 0.0, "", st.ratio
            events.append(Event("pinch_start", t, data={"hand": name, "pointer": st.pointer}))
        elif st.pinching:
            st.tightest = min(st.tightest, st.ratio)
            quick = st.press is not None and t - st.press[0] <= LOOSEN_WITHIN
            if st.ratio > c.pinch_off or (quick and st.ratio > max(c.pinch_on + LOOSEN_FLOOR, st.tightest + LOOSEN)):
                st.pinching = False
                events.append(Event("pinch_end", t, data={"hand": name, **self._measure(t, st)}))

    @staticmethod
    def _measure(t: float, st: HandState) -> dict:
        """這一次捏的量測（給 ``navigator.is_snap``）：捏了幾秒、手掌中心最遠動了幾個手掌、捏之前手在畫面裡幾秒。"""
        if st.press is None:
            return {}
        t0, _, settled = st.press
        st.press = None
        out = {"held": round(t - t0, 4), "moved": round(st.moved, 4), "settled": round(settled, 4)}
        if st.veto:  # presence 說這一次不算：手勢盒看 settled（navigator.is_snap）就不會執行
            out.update(settled=0.0, veto=st.veto)
            st.veto = ""
        return out

    # ------------------------------------------------------------ 雙手

    def _both(self, t: float, events: list[Event]) -> None:
        c = self.cfg
        b = self.both
        if not any(self.hands[h].open for h in HANDS):
            b.ready = True
        both_open = all(self.hands[h].open for h in HANDS) and len(self.last) == 2
        if not both_open or not b.ready or t < b.cooldown_until:
            b.since = None
            return
        centers = {h: self.last[h].palm_center for h in HANDS}
        moved = b.since is not None and any(
            math.hypot(centers[h][0] - b.anchor[h][0], centers[h][1] - b.anchor[h][1])
            > c.still_tolerance * 2 * self.last[h].palm_size for h in HANDS)
        if b.since is None or moved:  # 開始停住（或動了：重新計時）
            b.since = t
            b.anchor = centers
            return
        if t - b.since >= c.both_hold:
            b.since = None
            b.ready = False
            b.cooldown_until = t + c.cooldown
            for h in HANDS:  # 兩隻手重來：停住的手不會接著被當成滑動
                d = self.hands[h].detector
                d.reset()
                d.state = "cooldown"
                d._cooldown_until = t + c.cooldown
            ev = Event("gesture", t, gesture="both_palms", data={"hand": "both"})
            events.append(ev)


def _with_hand(ev: Event, hand: str) -> Event:
    return Event(ev.kind, ev.t, ev.gesture, ev.reason, {**ev.data, "hand": hand})


def palm_distance(a: HandFrame, b: HandFrame) -> float:
    (ax, ay), (bx, by) = a.palm_center, b.palm_center
    return math.hypot(ax - bx, ay - by)
