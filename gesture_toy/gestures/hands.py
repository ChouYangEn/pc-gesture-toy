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
- **同一隻手一直是同一隻**（:class:`Identity`，2026-12-23 擁有者：「同一隻手上下拉，它一直換來換去，卡好幾秒」）：
  MediaPipe 的左右手是**每一格各自猜的**，手一動（動態模糊、側面、捏起來）就常常說反。以前只有「一隻手、幾乎沒動」
  才不信它，滑動中一說反，那隻手的武裝、捏、手勢庫的狀態就整個換到另一隻手、從頭來，presence 還說「看不清楚」擋掉。
  現在**看位置接續**：上一格看到的手，這一格在它跑得到的地方（照速度預測，最快 :data:`MAX_HAND_SPEED`）＝同一隻，
  名字不變。MediaPipe 說反只在手慢下來（< :data:`FLIP_SLOW` 個手掌／秒）、連續 :data:`FLIP_ACCEPT` 秒才改名（一開始猜錯
  時更正）；手在動的時候說反不算（不記、不改）。跑不到的地方冒出來的＝另一隻手，照 MediaPipe 的名字。
  手慢的時候說反才記下來（:meth:`HandTracker.flips`；``presence`` 拿它判「手看不清楚」）。
- **這一次捏不算**（P1，:meth:`HandTracker.veto`）：presence 說這隻手還沒穩、在忙、握拳、在鍵盤帶…，那一次捏放開時
  ``pinch_end`` 的 ``settled`` 寫 0、帶 ``veto``：手勢盒就不會把它當成「快速捏一下」執行。
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field

from .detector import DetectorConfig, Event, GestureDetector
from .landmarks import HandFrame
from .strokes import ema_weight

HANDS = ("left", "right")
OTHER = {"left": "right", "right": "left"}
LOOSEN = 0.15       # 快捏快放：捏住之後拇指尖到食指尖比最近的時候又張開這麼多（手掌的倍數）＝放開了
LOOSEN_FLOOR = 0.05  # 而且至少比 pinch_on 遠這麼多（在門檻上抖不算）
LOOSEN_WITHIN = 0.6  # 只看捏住這麼短之內的（快捏快放；捏住拖曳、選到一半照原本的 pinch_off，提早放開很貴）
# 同一隻手（:class:`Identity`）
SAME_HAND_SLACK = 0.6   # 離預測的位置幾個手掌以內一定算同一隻（點的雜訊、手掌大小在變）
MAX_HAND_SPEED = 4.0    # 手最快每秒跑幾個畫面高度（快的滑動約 1～2.5）；比這快才跑得到的地方＝另一隻手
GAP_SPEED = 1.0         # 斷了幾格又出現、MediaPipe 還說是另一隻：在動的手要在照速度預測的地方附近（每秒這麼多誤差）、
                        # 停著的手要在原地（SAME_HAND_SLACK）才算同一隻
FLIP_SLOW = 2.0         # 手比這慢（手掌／秒）MediaPipe 的左右手才算數；滑動約 5～10
FLIP_ACCEPT = 0.5       # 手慢、MediaPipe 連續說反這麼久才改名（一開始猜錯時更正；閃一下不算）
VEL_SMOOTH = 0.5        # 速度的平滑（30 fps 時新的一格佔一半；照時間算，strokes.ema_weight）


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
class _Seen:
    """一隻手上一次在哪裡（:class:`Identity`）。位置、速度的單位是畫面高度（跟 ``HandFrame.palm_center`` 一樣）。"""

    t: float
    pos: tuple[float, float]
    palm: float
    vel: tuple[float, float] = (0.0, 0.0)  # 每秒（平滑過）
    now: float = 0.0                       # 這一格的速度（每秒幾個手掌，沒平滑）
    contra: float | None = None            # 手慢、MediaPipe 從這時候開始一直說它是另一隻

    def speed(self) -> float:
        """每秒幾個手掌：平滑過的與這一格的取大的（平滑的會慢一拍，轉向之後第一格就已經在快了）。"""
        return max(math.hypot(*self.vel) / max(self.palm, 1e-4), self.now)


class Identity:
    """每一格的手 → 你的哪一隻手，**同一隻手一直是同一個名字**（模組說明「同一隻手一直是同一隻」）。

    1. 前 ``lost_grace`` 秒內有看到的手（``live``）：這一格的手在它跑得到的地方（:meth:`_gap`）就是它——
       兩隻手時挑加起來離預測位置最近的配法。名字照舊，不管 MediaPipe 這一格怎麼說。只有一種例外：那隻手斷了幾格
       （上一格沒看到）、MediaPipe 又說是另一隻：停著的手要在原地、在動的手要在照速度預測的地方附近（:data:`GAP_SPEED`）——
       右手放下、左手馬上在旁邊舉起來，左手不能接走右手的名字（空中滑鼠的擁有權，presence）。
    2. 配不到的手是新的：還有一個名字沒人用就是那個；都沒人（剛開始、或手都離開夠久）照 :func:`assign`（MediaPipe、位置）。
    3. MediaPipe 說反（:meth:`_relabel`）：手慢才算——記一次說反（presence 的「看不清楚」），連續 :data:`FLIP_ACCEPT`
       秒才改名（只有一隻手；兩隻手時兩隻都說反才對調）。手快的時候它說什麼都不算。
    純 Python；``HandTracker`` 每一格叫一次。
    """

    def __init__(self, lost_grace: float, mirror: bool = True) -> None:
        self.lost_grace = lost_grace
        self.mirror = mirror
        self.seen: dict[str, _Seen] = {}
        self.flip_times: dict[str, deque] = {h: deque(maxlen=16) for h in HANDS}
        self.prev_t = -math.inf  # 上一格的時間：那時候有看到的手＝沒斷

    def update(self, t: float, hands: list[HandFrame]) -> dict[str, HandFrame]:
        hands = [h for h in hands if h is not None][:2]
        live = {s: k for s, k in self.seen.items() if t - k.t <= self.lost_grace}
        got, matched = self._follow(t, hands, live)
        self._remember(t, got, matched)  # 先更新速度：MediaPipe 說的算不算看這一格手快不快
        got = self._relabel(t, got, matched)
        self.prev_t = t
        return {s: got[s] for s in HANDS if s in got}  # 固定左、右的順序（給網頁的骨架一格一格不會換位置）

    def flips(self, hand: str, t: float, window: float) -> int:
        return sum(1 for x in self.flip_times.get(hand, ()) if t - x <= window)

    # ------------------------------------------------------------ 配對

    def _gap(self, t: float, h: HandFrame, side: str, k: _Seen) -> float | None:
        """這隻手離 ``side``（上一次在 ``k``）預測的位置多遠；不可能是它回 None。"""
        dt = max(t - k.t, 0.0)
        hx, hy = h.palm_center
        guess = math.hypot(hx - (k.pos[0] + k.vel[0] * dt), hy - (k.pos[1] + k.vel[1] * dt))
        slack = SAME_HAND_SLACK * max(k.palm, h.palm_size, 1e-4)
        if k.t < self.prev_t and h.handedness and h.handedness != side:  # 斷過、又被說是另一隻
            drift = GAP_SPEED * dt if k.speed() >= FLIP_SLOW else 0.0
            return guess if guess <= slack + drift else None
        moved = math.hypot(hx - k.pos[0], hy - k.pos[1])  # 速度估錯（剛轉向）時照實際移動算
        return guess if min(guess, moved) <= slack + MAX_HAND_SPEED * dt else None

    def _follow(self, t: float, hands: list[HandFrame], live: dict[str, _Seen]):
        best: tuple[tuple[int, float], tuple[tuple[int, str], ...]] | None = None
        for pairs in _pairings(len(hands), tuple(live)):
            cost = 0.0
            for i, side in pairs:
                gap = self._gap(t, hands[i], side, live[side])
                if gap is None:
                    break
                cost += gap
            else:
                key = (len(pairs), -cost)
                if best is None or key > best[0]:
                    best = (key, pairs)
        pairs = best[1] if best else ()
        if not pairs:
            return assign(hands, self.mirror), set()
        got = {side: hands[i] for i, side in pairs}
        taken = {i for i, _ in pairs}
        for i, h in enumerate(hands):  # 新來的手（最多一隻）：另一個名字
            free = [s for s in HANDS if s not in got]
            if i not in taken and free:
                got[free[0]] = h
        return got, {side for _, side in pairs}

    # ------------------------------------------------------------ MediaPipe 說反

    def _relabel(self, t: float, got: dict[str, HandFrame], matched: set[str]) -> dict[str, HandFrame]:
        doubted = []
        for side in matched:
            k, h = self.seen[side], got[side]
            if not h.handedness or h.handedness == side or k.speed() >= FLIP_SLOW:
                k.contra = None  # 說對了、沒說、或手在動（動的時候它的左右手不可信）
                continue
            if k.contra is None:
                k.contra = t
                self.flip_times[side].append(t)
            if t - k.contra >= FLIP_ACCEPT:
                doubted.append(side)
        if not doubted or len(doubted) != len(got):  # 兩隻手只有一隻說反：名字被另一隻佔著，不換
            return got
        records = {OTHER[s]: self.seen.pop(s) for s in got}  # 改名：這隻手的軌跡跟著過去
        for k in records.values():
            k.contra = None
        self.seen.update(records)
        return {OTHER[s]: h for s, h in got.items()}

    def _remember(self, t: float, got: dict[str, HandFrame], matched: set[str]) -> None:
        for side, h in got.items():
            k = self.seen.get(side)
            pos, palm = h.palm_center, h.palm_size
            if side in matched and k is not None and t > k.t:
                dt = t - k.t
                a = ema_weight(VEL_SMOOTH, dt)
                vx, vy = (pos[0] - k.pos[0]) / dt, (pos[1] - k.pos[1]) / dt
                k.vel = (a * vx + (1 - a) * k.vel[0], a * vy + (1 - a) * k.vel[1])
                k.now = math.hypot(vx, vy) / max(palm, 1e-4)
                k.t, k.pos, k.palm = t, pos, palm
            elif side not in matched or k is None:
                self.seen[side] = _Seen(t, pos, palm)


def _pairings(n: int, sides: tuple[str, ...]):
    """``n``（≤ 2）隻手配 ``sides`` 的每一種配法（一隻手最多一個名字、一個名字最多一隻手），含一個都不配。"""
    yield ()
    for i in range(n):
        for s in sides:
            yield ((i, s),)
    if n == 2 and len(sides) == 2:
        yield ((0, sides[0]), (1, sides[1]))
        yield ((0, sides[1]), (1, sides[0]))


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
        self.identity = Identity(self.cfg.lost_grace, mirror)

    def flips(self, hand: str, t: float, window: float = 1.0) -> int:
        """最近 ``window`` 秒這隻手（慢的時候）被 MediaPipe 說成另一隻幾次（:class:`Identity`）。"""
        return self.identity.flips(hand, t, window)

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
        got = self.identity.update(t, list(hands or []))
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

