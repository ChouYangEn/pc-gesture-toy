"""手勢偵測：一個純 Python 的狀態機，吃「時間 + 一隻手（或沒有手）」，吐出事件。

不 import mediapipe／OpenCV，所以可以用合成的關鍵點序列做單元測試（tests/test_detector.py）。

**現在只給畫面用**：狀態球的武裝動畫、練習場「沒滑成的原因」。會執行動作的滑動來自手勢庫
（``gestures/library``，正式名稱 ``motion.swipe_*``；同一組數字，見 ``gestures/link.py``），這裡的 ``gesture`` 事件不執行任何東西。

狀態::

    idle ──張開手掌──▶ arming ──停住 arm_hold 秒──▶ armed ──快速滑動──▶ cooldown ──▶ idle
      ▲                  │ 握拳／手不見了                │ arm_window 秒沒動作
      └──────────────────┴──────────────────────────────┘

為什麼要「先武裝」：手勢最大的問題是 Midas touch——抓頭、拿杯子、揮手打招呼都長得像手勢。
要求「張開手掌、停住 0.5 秒」這個不自然的動作當開關（clutch），之後 2 秒內的滑動才算數。

距離都用「手掌大小」當尺（手腕到中指根部），人離鏡頭遠近都一樣；另外有一個以畫面高度計的下限。
滑動要在 ``swipe_time`` 秒內完成，所以慢慢飄移（例如手放下來的過程）累積不了距離。

便宜的 webcam 在快速揮動時會因為動態模糊丟掉幾格（MediaPipe 會「看不到手」）：
- 丟幾格（< ``lost_grace``）不算手離開，回來時接著算位移；
- 武裝中、而且手是在高速朝某個方向移動時消失的，只要已經走了 ``blur_ratio`` 的距離就算數。
"""

from __future__ import annotations

import math
import statistics
from collections import deque
from dataclasses import dataclass, field
from typing import ClassVar

from .landmarks import HandFrame

GESTURES = ("swipe_up", "swipe_down", "swipe_left", "swipe_right")

# 一格之間的移動快到不像人手（畫面高度／秒）＝追蹤跳到別的東西上了，不算滑動
TELEPORT_SPEED = 8.0


@dataclass(frozen=True)
class DetectorConfig:
    arm_hold: float = 0.5          # 張開手掌要停住幾秒才武裝
    arm_window: float = 2.0        # 武裝後幾秒內的滑動才算數
    cooldown: float = 0.8          # 觸發後幾秒內不再觸發
    still_tolerance: float = 0.25  # 「停住」的容許晃動（手掌大小的倍數）
    swipe_distance: float = 1.6    # 滑動至少要多遠（手掌大小的倍數）
    min_swipe_distance: float = 0.12  # 滑動距離的下限（畫面高度的倍數；手很遠很小時用）
    swipe_time: float = 0.45       # 上面那段距離要在幾秒內完成
    axis_ratio: float = 1.6        # 主方向要比另一個方向大幾倍（斜斜的不算）
    lost_grace: float = 0.25       # 手消失幾秒內不算離開（模糊掉格）
    blur_ratio: float = 0.6        # 高速中消失時，走了幾成距離就算
    smoothing: float = 0.6         # 判斷「停住」時手掌中心的指數平滑（新值的權重；1 = 不平滑）
    require_thumb: bool = True     # 張開手掌要不要連大拇指也打開
    pinch_on: float = 0.35         # 拇指尖到食指尖 < 手掌的幾倍＝捏住（手勢盒的「點」）
    pinch_off: float = 0.55        # > 幾倍＝放開（兩個門檻中間不變：不會抖）
    pointer_smoothing: float = 0.45  # 手勢盒的指標（食指尖）平滑：新值的權重（1＝不平滑）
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
        "smoothing": (0.05, 1.0),
        "pinch_on": (0.05, 1.5),
        "pinch_off": (0.1, 2.0),
        "pointer_smoothing": (0.05, 1.0),
        "both_hold": (0.3, 5.0),
    }


# 武裝了但沒滑成（給練習場的提示）：太慢、太短、斜的
MISS_REASONS = ("too_slow", "too_short", "diagonal")


@dataclass(frozen=True)
class Event:
    kind: str  # arming | cancel | armed | disarmed | gesture | miss（武裝了卻沒滑成，reason 說為什麼）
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
        self._track: deque[tuple[float, float, float]] = deque()
        self._cooldown_until = 0.0
        self.last_gesture: Event | None = None
        self._origin: tuple[float, float] | None = None  # 武裝那一刻手在哪（原始位置）
        self._far = (0.0, 0.0, 0.0)  # 武裝之後離起點最遠的那一下：(dx, dy, 花了幾秒)
        self._armed_at = 0.0

    # ------------------------------------------------------------ 對外

    def update(self, t: float, hand: HandFrame | None) -> list[Event]:
        events: list[Event] = []
        c = self.cfg

        if self.state == "cooldown" and t >= self._cooldown_until:
            self.state = "idle"
        if self.state == "armed" and t > self._armed_until:
            miss = self._miss()
            self._to_idle()
            events.append(Event("disarmed", t, reason="timeout"))
            if miss:
                events.append(Event("miss", t, reason=miss, data=self._miss_data()))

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
            a = c.smoothing
            self._smooth = (a * raw[0] + (1 - a) * self._smooth[0], a * raw[1] + (1 - a) * self._smooth[1])
        self._last_seen = t
        self._missing_since = None
        x, y = self._smooth

        if self.state == "cooldown":
            return events
        if teleport:
            # 追蹤跳到別處：武裝中的軌跡作廢，正在停住的重來
            self._track.clear()
            if self.state == "arming":
                self._start_hold(t, x, y, hand)
            if self.state == "armed":
                self._track.append((t, raw[0], raw[1]))
            return events

        if self.state in ("idle", "arming"):
            self._update_arming(t, x, y, hand, events, raw)
        elif self.state == "armed":
            # 滑動用沒平滑過的位置：平滑會落後，手在半路模糊消失時會少算距離；
            # 門檻（> 1 個手掌）遠大於關鍵點的抖動，不需要平滑
            self._track.append((t, raw[0], raw[1]))
            while self._track and t - self._track[0][0] > max(c.swipe_time, 0.1) + 0.5:
                self._track.popleft()
            if self._origin is not None:
                dx, dy = raw[0] - self._origin[0], raw[1] - self._origin[1]
                if math.hypot(dx, dy) > math.hypot(self._far[0], self._far[1]):
                    self._far = (dx, dy, t - self._armed_at)
            g = self._find_swipe(t, raw[0], raw[1], ratio=1.0)
            if g:
                self._fire(t, g, events)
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
        return snap

    # ------------------------------------------------------------ 內部

    def _threshold(self) -> float:
        c = self.cfg
        return max(c.swipe_distance * self._palm_ref, c.min_swipe_distance)

    def _to_idle(self) -> None:
        self.state = "idle"
        self._hold.clear()
        self._hold_sizes.clear()
        self._track.clear()

    def _start_hold(self, t: float, x: float, y: float, hand: HandFrame) -> None:
        self._hold = [(t, x, y)]
        self._hold_sizes = [hand.palm_size]

    def _update_arming(self, t: float, x: float, y: float, hand: HandFrame, events: list[Event],
                       raw: tuple[float, float]) -> None:
        # 停住與否用平滑過的 (x, y)；武裝之後的軌跡用原始的 raw
        c = self.cfg
        if not hand.is_open_palm(c.require_thumb):
            if self.state == "arming":
                self._to_idle()
                events.append(Event("cancel", t, reason="not_open"))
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
            self._start_hold(t, x, y, hand)  # 還在動：從這一格重新計時
            return
        self._hold.append((t, x, y))
        self._hold_sizes.append(hand.palm_size)
        if t - self._hold[0][0] >= c.arm_hold:
            self._palm_ref = statistics.median(self._hold_sizes)
            self.state = "armed"
            self._armed_until = t + c.arm_window
            self._hold.clear()
            self._track = deque([(t, raw[0], raw[1])])
            self._origin = raw
            self._armed_at = t
            self._far = (0.0, 0.0, 0.0)
            events.append(Event("armed", t, data={"palm": round(self._palm_ref, 4)}))

    def _on_missing(self, t: float, events: list[Event]) -> None:
        c = self.cfg
        first_missing = self._missing_since is None
        if first_missing:
            self._missing_since = t
        gap = (t - self._last_seen) if self._last_seen is not None else math.inf

        if self.state == "armed" and first_missing and self._track:
            g = self._blur_swipe()
            if g:
                self._fire(t, g, events, blur=True)
                return
        if gap > c.lost_grace:
            self._smooth = None
            self._raw_prev = None
            if self.state == "arming":
                self._to_idle()
                events.append(Event("cancel", t, reason="lost"))
            elif self.state == "armed":
                # 手離開畫面：軌跡作廢，免得從旁邊再進來被當成滑動（武裝本身留到時間到）
                miss = self._miss() if self._track else None
                self._track.clear()
                if miss:
                    events.append(Event("miss", t, reason=miss, data=self._miss_data()))
                self._far = (0.0, 0.0, 0.0)

    def _find_swipe(self, t: float, x: float, y: float, ratio: float) -> str | None:
        c = self.cfg
        thr = self._threshold() * ratio
        best: tuple[str, float] | None = None
        for ti, xi, yi in self._track:
            if t - ti > c.swipe_time:
                continue
            dx, dy = x - xi, y - yi
            ax, ay = abs(dx), abs(dy)
            if ax >= thr and ax >= c.axis_ratio * ay:
                g, mag = ("swipe_right" if dx > 0 else "swipe_left"), ax
            elif ay >= thr and ay >= c.axis_ratio * ax:
                g, mag = ("swipe_down" if dy > 0 else "swipe_up"), ay
            else:
                continue
            if best is None or mag > best[1]:
                best = (g, mag)
        return best[0] if best else None

    def _blur_swipe(self) -> str | None:
        """手在高速移動中消失（動態模糊）：走了 blur_ratio 的距離、而且最後一段速度夠快就算。"""
        c = self.cfg
        if len(self._track) < 2:
            return None
        t1, x1, y1 = self._track[-1]
        g = self._find_swipe(t1, x1, y1, ratio=c.blur_ratio)
        if not g:
            return None
        # 最後 ~0.1 秒的速度要跟一次完整滑動的平均速度差不多，而且方向一致
        ref = next((s for s in reversed(self._track) if t1 - s[0] >= 0.08), self._track[0])
        dt = t1 - ref[0]
        if dt <= 0:
            return None
        vx, vy = (x1 - ref[1]) / dt, (y1 - ref[2]) / dt
        need = self._threshold() / c.swipe_time
        axis_v = {"swipe_right": vx, "swipe_left": -vx, "swipe_down": vy, "swipe_up": -vy}[g]
        return g if axis_v >= need else None

    def _miss(self) -> str | None:
        """武裝了、手也動了，卻沒滑成：為什麼（給練習場的提示）。動得太少（不到門檻一半）就不算有在試。"""
        c = self.cfg
        dx, dy, _dt = self._far
        ax, ay = abs(dx), abs(dy)
        thr = self._threshold()
        if max(ax, ay) < thr * 0.5:
            return None
        if max(ax, ay) < c.axis_ratio * min(ax, ay):
            return "diagonal"
        if max(ax, ay) >= thr:
            return "too_slow"  # 距離夠了，但沒有在 swipe_time 之內滑完
        return "too_short"

    def _miss_data(self) -> dict:
        dx, dy, dt = self._far
        thr = self._threshold()
        return {"distance": round(max(abs(dx), abs(dy)) / thr, 2) if thr else 0.0, "seconds": round(dt, 2)}

    def _fire(self, t: float, gesture: str, events: list[Event], blur: bool = False) -> None:
        ev = Event("gesture", t, gesture=gesture, data={"blur": blur})
        self.last_gesture = ev
        events.append(ev)
        self.state = "cooldown"
        self._cooldown_until = t + self.cfg.cooldown
        self._hold.clear()
        self._hold_sizes.clear()
        self._track.clear()
        self._far = (0.0, 0.0, 0.0)
