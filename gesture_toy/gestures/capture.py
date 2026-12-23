"""鏡頭的兩條執行緒怎麼交接（純 Python，不 import OpenCV／MediaPipe；測試用假的鏡頭）。

    鏡頭執行緒（camera.py）：cap.read() → 記下「拍到」的時間 → FrameSlot.put()   一直讀，跟著鏡頭的速度
    推論執行緒（Processor）：FrameSlot.take() → 鏡像＋換色 → MediaPipe → 手勢     只拿最新的那一格

為什麼分兩條（2026-12 擁有者：「反應很慢……開了很多次以後才辨識出來」，量測在 docs/research.md「效能」）：

- **只處理最新的一格**（grab-latest）：推論比鏡頭慢的時候，以前是讀一格、做一格，鏡頭驅動程式（尤其 MSMF）會把畫面
  排在緩衝裡，越排越舊——手已經滑完了，程式還在看半秒前的畫面。現在讀到的每一格都先放進只有一格的信箱，
  推論做完拿的永遠是最新的，舊的直接丟（報告裡的「跳過舊的」）。
- **時間戳是拍到的那一刻**：以前是「開始推論」的時間，推論慢的時候每一格的間隔被拉長，同一個滑動在手勢庫看起來
  變慢、變短（量過：推論 60 ms、畫面排隊時，比較像真人的滑動的成功率從 89% 掉到 73%）。
- **沒看到手的時候省一點**（:class:`Pacer`）：連續 ``idle_after`` 秒沒看到手就降到 ``idle_fps``；看到手立刻回到每一格都做。
  沒有任何東西要用手（沒綁手勢、沒開工具列導覽、沒開畫面、沒開空中滑鼠）時更省（``rest_fps``）。
  MediaPipe 沒看到手的時候每一格都要在整張畫面找手掌，是鏡頭開著時最大的固定成本。
- **閒置時畫面一動就馬上做**（``wake``，2026-12-23）：降速的那段等待裡每來一格就問 ``wake.changed(frame)``
  （鏡頭那邊的 :class:`~gesture_toy.gestures.camera.Stir`：跟上一次處理的那一格比，有沒有一塊變了）；變了＝手可能伸進來了，
  這一格**馬上**處理，不等閒置的間隔（以前手伸進來最多晚 1/15 秒、沒東西要用手時晚 1/5 秒才第一次被看到）。

隱私：畫面只在這個信箱裡待到被處理或被下一格換掉，關鏡頭時清空（:meth:`FrameSlot.close`）。

**說出來，不要默默變差**（v0.4.0 計畫 4.7，:class:`Hints`）：鏡頭執行緒另外算兩個數字——平均亮度（每秒一次、
每隔幾個像素取一個點，:func:`brightness`）與送來的 fps——算完就丟，只留一句給人看的話（「太暗了：…開個燈」）。
"""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable


class FrameSlot:
    """只放一格的信箱：新的一格進來就把還沒被拿走的舊格換掉。"""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._item: tuple[Any, float] | None = None
        self._closed = False
        self.put_count = 0
        self.replaced = 0

    def put(self, frame: Any, t: float) -> bool:
        """放一格（``t``＝拍到的時間）。回 True＝把一格還沒處理的舊格換掉了（丟了一格）。"""
        with self._cond:
            if self._closed:
                return False
            dropped = self._item is not None
            self._item = (frame, t)
            self.put_count += 1
            self.replaced += dropped
            self._cond.notify_all()
            return dropped

    def take(self, timeout: float = 0.5) -> tuple[Any, float] | None:
        """拿最新的一格（拿走就空了）；``timeout`` 秒內沒有新的回 None。"""
        with self._cond:
            if self._item is None and not self._closed:
                self._cond.wait(timeout)
            item, self._item = self._item, None
            return item

    def close(self) -> None:
        """關鏡頭：清空、叫醒在等的推論執行緒。"""
        with self._cond:
            self._closed = True
            self._item = None
            self._cond.notify_all()

    @property
    def closed(self) -> bool:
        return self._closed


@dataclass(frozen=True)
class Pace:
    idle_after: float = 3.0   # 連續幾秒沒看到手＝idle
    idle_fps: float = 15.0    # idle 時每秒處理幾格（手伸進來最多晚 1/15 秒看到；武裝本來就要停 0.5 秒）
    rest_fps: float = 5.0     # 沒有任何東西要用手時（骨架預覽照樣會動，只是慢）


class Pacer:
    """決定推論執行緒現在多久處理一格：active（每一格）｜idle｜rest。"""

    def __init__(self, pace: Pace | None = None, needed: Callable[[], bool] | None = None) -> None:
        self.pace = pace or Pace()
        self.needed = needed or (lambda: True)

    def mode(self, now: float, last_hand: float) -> str:
        if not self.needed():
            return "rest"
        return "idle" if now - last_hand >= self.pace.idle_after else "active"

    def interval(self, mode: str) -> float:
        if mode == "rest":
            return 1.0 / self.pace.rest_fps
        if mode == "idle":
            return 1.0 / self.pace.idle_fps
        return 0.0


class Processor(threading.Thread):
    """推論執行緒：一直拿最新的一格交給 ``process(frame, t_capture) -> 看到幾隻手``。

    出錯時把例外留在 ``error``（鏡頭執行緒每一圈會看，丟出去給 UI 看），自己結束。
    """

    def __init__(self, slot: FrameSlot, process: Callable[[Any, float], int], *, pacer: Pacer | None = None,
                 perf=None, clock: Callable[[], float] = time.monotonic, name: str = "camera-infer",
                 wake: Any = None) -> None:
        super().__init__(name=name, daemon=True)
        self.slot = slot
        self.process = process
        self.pacer = pacer
        self.perf = perf
        self.clock = clock
        self.wake = wake      # 有 changed(frame) -> bool、remember(frame) 的物件（camera.Stir）；None＝閒置時照間隔等
        self.error: BaseException | None = None
        self.mode = ""
        self.processed = 0
        self.woken = 0        # 閒置時畫面動了、提早處理的次數
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()
        self.slot.close()

    def run(self) -> None:
        try:
            self._loop()
        except BaseException as exc:  # noqa: BLE001 — 交給鏡頭執行緒回報（UI 一定看得到）
            self.error = exc

    def _loop(self) -> None:
        last_start = -math.inf
        last_hand = self.clock()  # 一開始算 active：剛開鏡頭的人通常馬上就要用
        while not self._stop_event.is_set():
            mode = self.pacer.mode(self.clock(), last_hand) if self.pacer else "active"
            if mode != self.mode:
                self.mode = mode
                if self.perf is not None:
                    self.perf.set_mode(mode)
            item = None
            if self.pacer is not None:
                until = last_start + self.pacer.interval(mode)
                if until > self.clock():
                    if self.wake is None:
                        if self._stop_event.wait(until - self.clock()):  # 中間進來的格子只留最新的一格
                            break
                    else:
                        item = self._doze(until)  # 畫面動了就提早回來
                        if self._stop_event.is_set():
                            break
            if item is None:
                item = self.slot.take(timeout=0.5)
            if item is None:
                if self.slot.closed:
                    break
                continue
            frame, t = item
            last_start = self.clock()
            seen = self.process(frame, t)
            if self.wake is not None and mode != "active":
                self._remember(frame)
            del frame, item
            self.processed += 1
            if seen:
                last_hand = self.clock()

    def _doze(self, until: float) -> tuple[Any, float] | None:
        """閒置的等待：每來一格問 ``wake.changed``；變了＝馬上回傳這一格。時間到了回傳最新的一格（可能是 None）。"""
        held = None
        while not self._stop_event.is_set():
            left = until - self.clock()
            if left <= 0:
                newer = self.slot.take(timeout=0.0)
                return newer if newer is not None else held
            got = self.slot.take(timeout=left)
            if got is None:
                if self.slot.closed:
                    return None
                continue
            held = got
            try:
                stirred = bool(self.wake.changed(got[0]))
            except Exception:  # noqa: BLE001 — 只是提早，算不出來就照間隔等
                stirred = False
            if stirred:
                self.woken += 1
                return held
        return None

    def _remember(self, frame: Any) -> None:
        try:
            self.wake.remember(frame)
        except Exception:  # noqa: BLE001
            pass


# ---------------------------------------------------------------- 光線與速度的提示（計畫 4.7；只給畫面）

def brightness(frame: Any) -> float | None:
    """一格畫面的平均亮度（0～255，三個顏色一起平均）。每隔幾個像素取一個點（720p 約 3600 個點、幾十微秒），
    鏡頭執行緒每秒算一次；算完只留這一個數字，不留任何像素。拿不到（測試的假畫面、奇怪的格式）回 None。"""
    try:
        h, w = frame.shape[:2]
        step = max(1, min(int(h), int(w)) // 48)
        return float(frame[::step, ::step].mean())
    except Exception:  # noqa: BLE001 — 只是提示：算不出來就不說
        return None


@dataclass(frozen=True)
class LightRules:
    """什麼時候說「太暗」「太慢」。數字是開發機上用合成畫面定的起點，**還沒在真鏡頭上量過**（docs/research.md「效能」）。"""

    dark: float = 45.0         # 平均亮度低於這個＝太暗（自動曝光已經拉到底；MediaPipe 開始找不到手）
    bright_again: float = 60.0  # 回到這個以上才算亮回來（遲滯：不在門檻附近閃）
    slow_fps: float = 20.0     # 送來的畫面低於這個＝慢（滑動的門檻是秒數，15 fps 照樣滑得成，但揮快會糊）
    hold: float = 3.0          # 要連續這麼久才說（開燈、關燈的那一下不算）
    clear: float = 3.0         # 好了這麼久才收起來
    repeat: float = 600.0      # 同一句話最多 10 分鐘說一次（計畫 4.7：提示太吵＝沒人看）


DARK_TEXT = "太暗了：手會看不清楚，開個燈"


def slow_text(fps: float) -> str:
    return f"鏡頭有點慢（{fps:.0f} 格／秒）：滑慢一點、距離長一點"


class _Condition:
    """一個「持續 hold 秒才算、好了 clear 秒才收」的條件，外加同一句話的冷卻。"""

    def __init__(self, rules: LightRules) -> None:
        self.rules = rules
        self.on = False
        self._bad_since: float | None = None
        self._good_since: float | None = None
        self._said_at = -math.inf

    def update(self, t: float, bad: bool, good: bool) -> None:
        """``bad``＝這一刻不好；``good``＝這一刻確定好了（兩個都不是＝在遲滯的中間，維持原狀）。"""
        r = self.rules
        if bad:
            self._good_since = None
            if self._bad_since is None:
                self._bad_since = t
            if not self.on and t - self._bad_since >= r.hold and t - self._said_at >= r.repeat:
                self.on, self._said_at = True, t
        elif good:
            self._bad_since = None
            if self._good_since is None:
                self._good_since = t
            if self.on and t - self._good_since >= r.clear:
                self.on = False


class Hints:
    """鏡頭執行緒的兩個數字 → 狀態上的一句話（沒事＝空字串）。純 Python、時間由呼叫的人給（測試好控制）。

    - :meth:`level`：每秒一次的平均亮度（:func:`brightness`）。
    - :meth:`frame`：每讀到一格叫一次；每滿一秒算一次送來的 fps。
    - 太暗優先（暗通常就是慢的原因：自動曝光把每一格拉長）；``slow=False``＝打開時就已經說過這支鏡頭慢，不再說一次。
    """

    def __init__(self, rules: LightRules | None = None, *, slow: bool = True) -> None:
        self.rules = rules or LightRules()
        self.slow_enabled = slow
        self.fps = 0.0
        self.level_now: float | None = None
        self._dark = _Condition(self.rules)
        self._slow = _Condition(self.rules)
        self._slow_fps = 0.0
        self._win_start: float | None = None
        self._win_n = 0

    def level(self, t: float, value: float | None) -> None:
        if value is None:
            return
        self.level_now = value
        r = self.rules
        self._dark.update(t, value < r.dark, value >= r.bright_again)

    def frame(self, t: float) -> None:
        if self._win_start is None:
            self._win_start, self._win_n = t, 0
            return
        self._win_n += 1
        span = t - self._win_start
        if span < 1.0:
            return
        self.fps = self._win_n / span
        self._win_start, self._win_n = t, 0
        if self.slow_enabled:
            was = self._slow.on
            self._slow.update(t, self.fps < self.rules.slow_fps, self.fps >= self.rules.slow_fps)
            if self._slow.on and not was:
                self._slow_fps = self.fps  # 那句話裡的數字定在說的那一刻（不然每秒都變一次）

    def text(self) -> str:
        if self._dark.on:
            return DARK_TEXT
        if self._slow.on:
            return slow_text(self._slow_fps)
        return ""
