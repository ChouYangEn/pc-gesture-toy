"""手勢偵測：一個純 Python 的狀態機，吃「時間 + 一隻手（或沒有手）」，吐出事件。

不 import mediapipe／OpenCV，所以可以用合成的關鍵點序列做單元測試（tests/test_detector.py）。

**現在只給畫面用**：狀態球的武裝動畫、練習場「沒滑成的原因」與即時量表。會執行動作的滑動來自手勢庫
（``gestures/library``，正式名稱 ``motion.swipe_*``；同一組數字，見 ``gestures/link.py``），這裡的 ``gesture`` 事件不執行任何東西。
武裝之後「算不算滑動」兩邊都交給同一個裁判 ``strokes.SwipeJudge``，所以練習場說的原因跟真的觸發一致。

狀態::

    idle ──張開手掌──▶ arming ──停住 arm_hold 秒──▶ armed ──滑動──▶ cooldown ──▶ idle
      ▲                  │ 握拳／手不見了                │ arm_window 秒沒動作、或滑了但沒滑成
      └──────────────────┴──────────────────────────────┘

為什麼要「先武裝」：手勢最大的問題是 Midas touch——抓頭、拿杯子、揮手打招呼都長得像手勢。
要求「張開手掌、停住 0.5 秒」這個不自然的動作當開關（clutch），之後幾秒內（``arm_window``）的滑動才算數。
武裝之後手指可以放鬆：只有武裝那一刻要張開。

數字的起點是 ``[gestures] sensitivity``（easy｜normal｜strict，:data:`PRESETS`）；距離都用「手掌大小」當尺
（手腕到中指根部），人離鏡頭遠近都一樣。規則（快的一下、完整的一筆、滑出畫面、動態模糊）寫在 ``strokes.py``。

沒滑成的原因（``miss`` 事件的 ``reason``）：``too_slow``、``too_short``、``diagonal``、``exited_early``（手太早跑出畫面），
加上武裝那一段的 ``too_early``（還沒解鎖就滑了）與 ``closed``（停了一下手掌就合起來了，解鎖被取消）。
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from typing import ClassVar

from .landmarks import HandFrame
from .strokes import DIRS, SwipeJudge, SwipeParams, Verdict, ema_weight, margins_of

GESTURES = ("swipe_up", "swipe_down", "swipe_left", "swipe_right")

# 一格之間的移動快到不像人手（畫面高度／秒）＝追蹤跳到別的東西上了，不算滑動
TELEPORT_SPEED = 8.0


# 滑動的靈敏度：三組數字（[gestures] sensitivity）。寫在 [gestures] 的單一數字（swipe_distance…）蓋過這裡。
# easy 的根據：tests/test_swipe_realism.py 量的「比較像真人的滑動」（慢、短、斜、手指放鬆、滑出畫面）
# 與日常動作（抓頭、拿杯子、揮手、放下手、武裝了又不滑）；數字、怎麼量寫在 docs/gestures.md「滑動為什麼難」。
SENSITIVITIES = ("easy", "normal", "strict")
DEFAULT_SENSITIVITY = "easy"
PRESETS: dict[str, dict[str, float]] = {
    # 容易：完整的一筆 1.15 個手掌、1 秒內；往上打 85 折；滑出畫面走了 65% 就算；武裝後 2.5 秒內
    "easy": {"swipe_distance": 1.4, "swipe_time": 0.45, "stroke_distance": 1.15, "stroke_time": 1.0,
             "stroke_speed": 1.4, "exit_ratio": 0.65, "up_scale": 0.85, "arm_window": 2.5},
    "normal": {"swipe_distance": 1.6, "swipe_time": 0.45, "stroke_distance": 1.35, "stroke_time": 0.8,
               "stroke_speed": 1.8, "exit_ratio": 0.8, "up_scale": 0.9, "arm_window": 2.0},
    # 嚴格＝原本的規則：0.45 秒內 1.6 個手掌（完整的一筆跟快的一下一樣嚴）
    "strict": {"swipe_distance": 1.6, "swipe_time": 0.45, "stroke_distance": 1.6, "stroke_time": 0.45,
               "stroke_speed": 3.5, "exit_ratio": 1.0, "up_scale": 1.0, "arm_window": 2.0},
}


@dataclass(frozen=True)
class DetectorConfig:
    sensitivity: str = DEFAULT_SENSITIVITY  # 滑動的靈敏度：easy｜normal｜strict（決定下面滑動相關數字的預設，PRESETS）
    arm_hold: float = 0.5          # 張開手掌要停住幾秒才武裝
    arm_window: float = 2.5        # 武裝後幾秒內的滑動才算數
    cooldown: float = 0.8          # 觸發後幾秒內不再觸發
    still_tolerance: float = 0.25  # 「停住」的容許晃動（手掌大小的倍數）
    swipe_distance: float = 1.4    # 快的一下：至少多遠（手掌大小的倍數）……
    min_swipe_distance: float = 0.12  # 滑動距離的下限（畫面高度的倍數；手很遠很小時用）
    swipe_time: float = 0.45       # ……在幾秒內（這樣快的話滑到一半就觸發）
    axis_ratio: float = 1.6        # 主方向要比另一個方向大幾倍（斜斜的不算）
    lost_grace: float = 0.25       # 手消失幾秒內不算離開（模糊掉格）
    blur_ratio: float = 0.6        # 高速中消失時，走了幾成距離就算
    stroke_distance: float = 1.15  # 完整的一筆（從停著到慢下來）：至少幾個手掌……
    stroke_time: float = 1.0       # ……整筆不超過幾秒（慢慢飄過去的不算）……
    stroke_speed: float = 1.4      # ……平均每秒至少幾個手掌（這一筆收尾時觸發）
    exit_ratio: float = 0.65       # 往畫面邊緣滑出去：走了 stroke_distance 的幾成就算
    up_scale: float = 0.85         # 往上滑的距離打幾折（前臂繞手肘轉，往上走在畫面上看起來比左右短）
    smoothing: float = 0.6         # 判斷「停住」時手掌中心的指數平滑（30 fps 時新值的權重；1 = 不平滑；照時間換算，strokes.ema_weight）
    require_thumb: bool = True     # 張開手掌要不要連大拇指也打開
    pinch_on: float = 0.35         # 拇指尖到食指尖 < 手掌的幾倍＝捏住（手勢盒的「點」）
    pinch_off: float = 0.55        # > 幾倍＝放開（兩個門檻中間不變：不會抖）
    pointer_smoothing: float = 0.45  # 手勢盒的指標（食指尖）平滑：30 fps 時新值的權重（1＝不平滑；照時間換算）
    both_hold: float = 1.0         # 雙手張開要停住幾秒（雙手手勢）

    LIMITS: ClassVar[dict[str, tuple[float, float]]] = {
        "arm_hold": (0.1, 3.0),
        "arm_window": (0.5, 10.0),
        "cooldown": (0.0, 5.0),
        "still_tolerance": (0.05, 2.0),
        "swipe_distance": (0.3, 10.0),
        "min_swipe_distance": (0.0, 1.0),
        "swipe_time": (0.1, 2.0),
        "axis_ratio": (1.0, 5.0),
        "lost_grace": (0.0, 1.0),
        "blur_ratio": (0.1, 1.0),
        "stroke_distance": (0.5, 10.0),
        "stroke_time": (0.2, 2.0),
        "stroke_speed": (0.3, 10.0),
        "exit_ratio": (0.3, 1.0),
        "up_scale": (0.5, 1.5),
        "smoothing": (0.05, 1.0),
        "pinch_on": (0.05, 1.5),
        "pinch_off": (0.1, 2.0),
        "pointer_smoothing": (0.05, 1.0),
        "both_hold": (0.3, 5.0),
    }

    @classmethod
    def preset(cls, sensitivity: str = DEFAULT_SENSITIVITY, **overrides) -> "DetectorConfig":
        """一組靈敏度的數字，再蓋上 ``overrides``（設定檔裡逐個寫的）。"""
        if sensitivity not in PRESETS:
            raise ValueError(f"sensitivity 只能是 {' | '.join(SENSITIVITIES)}")
        return cls(sensitivity=sensitivity, **{**PRESETS[sensitivity], **overrides})

    def swipe_params(self, direction: str) -> SwipeParams:
        """一個方向（up／down／left／right）的滑動門檻：往上的距離打 ``up_scale`` 折。"""
        k = self.up_scale if direction == "up" else 1.0
        return SwipeParams(
            distance=self.swipe_distance * k, min_distance=self.min_swipe_distance * k, time=self.swipe_time,
            axis_ratio=self.axis_ratio, blur_ratio=self.blur_ratio, stroke_distance=self.stroke_distance * k,
            stroke_time=self.stroke_time, stroke_speed=self.stroke_speed, exit_ratio=self.exit_ratio)


# 沒滑成的原因（給練習場的提示）：武裝之後的一筆（strokes.py）＋武裝那一段的兩個
MISS_REASONS = ("too_slow", "too_short", "diagonal", "exited_early", "too_early", "closed")

EARLY_WINDOW = 0.6   # 停住被「動」打斷之後幾秒內走了一筆的距離＝還沒解鎖就滑了（too_early）
CLOSED_AFTER = 0.2   # 張開停住了幾秒以上才合起來，才報「手掌合起來了」（closed）
QUIET_AFTER = 1.5    # 滑成或沒滑成之後幾秒內不報武裝那一段的原因（收手、放下手不會把剛剛的提示蓋掉）


@dataclass(frozen=True)
class Event:
    kind: str  # arming | cancel | armed | disarmed | gesture | miss（有在試卻沒滑成，reason 說為什麼）
    t: float
    gesture: str = ""
    reason: str = ""
    data: dict = field(default_factory=dict)


class GestureDetector:
    def __init__(self, cfg: DetectorConfig | None = None) -> None:
        self.cfg = cfg or DetectorConfig()
        self.reset()

    def reset(self) -> None:
        self.state = "idle"
        self._smooth: tuple[float, float] | None = None
        self._raw_prev: tuple[float, float, float] | None = None  # (t, x, y)
        self._last_seen: float | None = None
        self._missing_since: float | None = None
        self._hold: list[tuple[float, float, float]] = []
        self._hold_sizes: list[float] = []
        self._palm_ref = 0.0
        self._armed_until = 0.0
        self._judge: SwipeJudge | None = None
        self._restart_judge = False
        self._cooldown_until = 0.0
        self._early: tuple[float, float, float, float] | None = None  # (t, x, y, 手掌)：停住被動打斷的那一刻
        self._held_before_early = 0.0
        self._quiet_until = -math.inf
        self.last_gesture: Event | None = None

    def _params(self) -> dict[str, SwipeParams]:
        return {d: self.cfg.swipe_params(d) for d in DIRS}

    # ------------------------------------------------------------ 對外

    def update(self, t: float, hand: HandFrame | None) -> list[Event]:
        events: list[Event] = []
        c = self.cfg

        if self.state == "cooldown" and t >= self._cooldown_until:
            self.state = "idle"
            if self._hold:  # 冷卻中已經停住的那一段（_prehold）：接著算，不從頭來
                self.state = "arming"
                events.append(Event("arming", t))
        if self.state == "armed" and t > self._armed_until and not self._finishing(t):
            miss = self._judge.timeout_miss() if self._judge is not None else None
            self._to_idle()
            self._quiet_until = t + QUIET_AFTER
            events.append(Event("disarmed", t, reason="timeout"))
            if miss:
                events.append(Event("miss", t, reason=miss.reason, data={**miss.data, "direction": miss.direction}))

        if hand is None:
            self._on_missing(t, events)
            return events

        # ---- 有手 ----
        raw = hand.palm_center
        teleport = False
        if self._raw_prev is not None:
            pt, px, py = self._raw_prev
            dt = t - pt
            if dt > 0 and math.hypot(raw[0] - px, raw[1] - py) / dt > TELEPORT_SPEED:
                teleport = True
        self._raw_prev = (t, raw[0], raw[1])

        gap = (t - self._last_seen) if self._last_seen is not None else math.inf
        if self._smooth is None or gap > c.lost_grace or teleport:
            self._smooth = raw
        else:
            a = ema_weight(c.smoothing, gap)
            self._smooth = (a * raw[0] + (1 - a) * self._smooth[0], a * raw[1] + (1 - a) * self._smooth[1])
        self._last_seen = t
        self._missing_since = None
        x, y = self._smooth

        if self.state == "cooldown":
            self._prehold(t, x, y, hand, teleport)
            return events
        if teleport:
            # 追蹤跳到別處：武裝中的軌跡從這裡重來，正在停住的重來
            self._early = None
            if self.state == "arming":
                self._start_hold(t, x, y, hand)
            if self.state == "armed" and self._judge is not None:
                self._judge.restart(t, raw[0], raw[1])
            return events

        if self.state in ("idle", "arming"):
            self._check_early(t, raw, events)
            self._update_arming(t, x, y, hand, events, raw)
        elif self.state == "armed" and self._judge is not None:
            # 滑動用沒平滑過的位置：平滑會落後，手在半路模糊消失時會少算距離
            if self._restart_judge:
                self._judge.restart(t, raw[0], raw[1])  # 手離開又回來：從回來的地方重新算
                self._restart_judge = False
            v = self._judge.update(t, raw[0], raw[1], margins_of(hand.points, hand.aspect))
            if v is not None:
                self._verdict(t, v, events)
        return events

    def snapshot(self, t: float) -> dict:
        c = self.cfg
        present = self._last_seen is not None and t - self._last_seen <= c.lost_grace
        snap: dict = {"state": self.state, "hand": present}
        if self.state == "arming" and self._hold:
            snap["progress"] = max(0.0, min(1.0, (t - self._hold[0][0]) / c.arm_hold))
        if self.state == "armed":
            snap["remaining"] = max(0.0, self._armed_until - t)
            snap["window"] = c.arm_window
            if self._judge is not None:
                snap["stroke"] = self._judge.meter(t)
        return snap

    # ------------------------------------------------------------ 內部

    def _finishing(self, t: float) -> bool:
        """武裝時間到了，但這一筆已經開始在滑：給它滑完（最多 stroke_time 秒）。"""
        j = self._judge
        return j is not None and j.mid_stroke and t - j.anchor[0] <= self.cfg.stroke_time

    def _to_idle(self) -> None:
        self.state = "idle"
        self._hold.clear()
        self._hold_sizes.clear()
        self._judge = None

    def _start_hold(self, t: float, x: float, y: float, hand: HandFrame) -> None:
        self._hold = [(t, x, y)]
        self._hold_sizes = [hand.palm_size]

    def _prehold(self, t: float, x: float, y: float, hand: HandFrame, teleport: bool) -> None:
        """冷卻中：張開手掌停住的時間先算著（跟手勢庫的 ``ClutchMotions._prehold`` 同一條規則：冷卻一結束、停夠了就武裝）。"""
        if teleport or not hand.is_open_palm(self.cfg.require_thumb):
            self._hold.clear()
            self._hold_sizes.clear()
            return
        if self._hold:
            mx = sum(h[1] for h in self._hold) / len(self._hold)
            my = sum(h[2] for h in self._hold) / len(self._hold)
            if math.hypot(x - mx, y - my) <= self.cfg.still_tolerance * statistics.median(self._hold_sizes):
                self._hold.append((t, x, y))
                self._hold_sizes.append(hand.palm_size)
                return
        self._start_hold(t, x, y, hand)

    def _check_early(self, t: float, raw: tuple[float, float], events: list[Event]) -> None:
        """還沒解鎖就滑了：停住被「動」打斷之後不久，手走了一筆的距離。"""
        if self._early is None:
            return
        t0, x0, y0, palm = self._early
        if t - t0 > EARLY_WINDOW:
            self._early = None
            return
        dx, dy = raw[0] - x0, raw[1] - y0
        d = max(DIRS, key=lambda k: dx * DIRS[k][0] + dy * DIRS[k][1])
        if math.hypot(dx, dy) >= 0.9 * self.cfg.swipe_params(d).stroke_distance * palm:
            self._early = None
            held = round(self._held_before_early, 2)
            events.append(Event("miss", t, reason="too_early", data={"direction": d, "held": held,
                                                                       "need": self.cfg.arm_hold}))

    def _update_arming(self, t: float, x: float, y: float, hand: HandFrame, events: list[Event],
                       raw: tuple[float, float]) -> None:
        # 停住與否用平滑過的 (x, y)；武裝之後的軌跡用原始的 raw
        c = self.cfg
        if not hand.is_open_palm(c.require_thumb):
            if self.state == "arming":
                held = t - self._hold[0][0] if self._hold else 0.0
                self._to_idle()
                events.append(Event("cancel", t, reason="not_open"))
                if held >= CLOSED_AFTER and self._early is None and t >= self._quiet_until:
                    events.append(Event("miss", t, reason="closed", data={"held": round(held, 2),
                                                                          "need": c.arm_hold}))
            return
        if self.state == "idle":
            self.state = "arming"
            self._start_hold(t, x, y, hand)
            events.append(Event("arming", t))
            return
        mx = sum(h[1] for h in self._hold) / len(self._hold)
        my = sum(h[2] for h in self._hold) / len(self._hold)
        tol = c.still_tolerance * statistics.median(self._hold_sizes)
        if math.hypot(x - mx, y - my) > tol:
            held = t - self._hold[0][0]
            if held >= CLOSED_AFTER and self._early is None and t >= self._quiet_until:
                # 停了一下又動了（還沒解鎖）：如果接著是一筆滑動，就是「還沒解鎖就滑了」
                self._early = (t, mx, my, statistics.median(self._hold_sizes))
                self._held_before_early = held
            self._start_hold(t, x, y, hand)  # 還在動：從這一格重新計時
            return
        self._hold.append((t, x, y))
        self._hold_sizes.append(hand.palm_size)
        if t - self._hold[0][0] >= c.arm_hold:
            self._palm_ref = statistics.median(self._hold_sizes)
            self.state = "armed"
            self._armed_until = t + c.arm_window
            self._hold.clear()
            self._early = None
            self._judge = SwipeJudge(self._params(), self._palm_ref, t, raw[0], raw[1])
            self._restart_judge = False
            events.append(Event("armed", t, data={"palm": round(self._palm_ref, 4)}))

    def _verdict(self, t: float, v: Verdict, events: list[Event]) -> None:
        if v.kind == "fire":
            self._fire(t, "swipe_" + v.direction, events, blur=v.rule == "blur", rule=v.rule)
            return
        # 有在試、沒滑成：說為什麼，這次武裝用掉了（收手不會變成反方向）
        self._to_idle()
        self._quiet_until = t + QUIET_AFTER
        events.append(Event("disarmed", t, reason="missed"))
        events.append(Event("miss", t, reason=v.reason, data={**v.data, "direction": v.direction}))

    def _on_missing(self, t: float, events: list[Event]) -> None:
        c = self.cfg
        first_missing = self._missing_since is None
        if first_missing:
            self._missing_since = t
        gap = (t - self._last_seen) if self._last_seen is not None else math.inf

        if self.state == "armed" and first_missing and self._judge is not None:
            v = self._judge.missing(t, first=True)
            if v is not None:
                self._verdict(t, v, events)
                return
        if gap > c.lost_grace:
            self._smooth = None
            self._raw_prev = None
            self._early = None
            if self.state == "arming":
                self._to_idle()
                events.append(Event("cancel", t, reason="lost"))
            elif self.state == "cooldown":  # 冷卻中停住的那一段（_prehold）：手走了就不算
                self._hold.clear()
                self._hold_sizes.clear()
            elif self.state == "armed" and self._judge is not None and not self._restart_judge:
                # 手離開畫面：軌跡作廢，免得從旁邊再進來被當成滑動（武裝本身留到時間到）
                v = self._judge.lost()
                self._restart_judge = True
                if v is not None:
                    self._verdict(t, v, events)

    def _fire(self, t: float, gesture: str, events: list[Event], blur: bool = False, rule: str = "") -> None:
        ev = Event("gesture", t, gesture=gesture, data={"blur": blur, "rule": rule})
        self.last_gesture = ev
        events.append(ev)
        self.state = "cooldown"
        self._cooldown_until = t + self.cfg.cooldown
        self._hold.clear()
        self._hold_sizes.clear()
        self._judge = None
        self._early = None
        self._quiet_until = t + QUIET_AFTER
