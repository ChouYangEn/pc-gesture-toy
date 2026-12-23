"""鏡頭的兩條執行緒怎麼交接（純 Python，不 import OpenCV／MediaPipe；測試用假的鏡頭）。

    鏡頭執行緒（camera.py）：cap.read() → 記下「拍到」的時間 → FrameSlot.put()   一直讀，跟著鏡頭的速度
    推論執行緒（Processor）：FrameSlot.take() → 鏡像＋換色 → MediaPipe → 手勢     只拿最新的那一格

為什麼分兩條（2026-12 擁有者：「反應很慢……開了很多次以後才辨識出來」，量測在 docs/research.md「效能」）：

- **只處理最新的一格**（grab-latest）：推論比鏡頭慢的時候，以前是讀一格、做一格，鏡頭驅動程式（尤其 MSMF）會把畫面
  排在緩衝裡，越排越舊——手已經滑完了，程式還在看半秒前的畫面。現在讀到的每一格都先放進只有一格的信箱，
  推論做完拿的永遠是最新的，舊的直接丟（報告裡的「跳過舊的」）。
- **時間戳是拍到的那一刻**：以前是「開始推論」的時間，推論慢的時候每一格的間隔被拉長，同一個滑動在手勢庫看起來
  變慢、變短（量過：推論 60 ms、畫面排隊時，比較像真人的滑動的成功率從 89% 掉到 73%）。
- **沒看到手的時候省一點**（:class:`Pacer`）：連續 ``idle_after`` 秒沒看到手就降到 ``idle_fps``（還是會馬上看到手伸進來，
  最多晚一格）；看到手立刻回到每一格都做。沒有任何東西要用手（沒綁手勢、沒開工具列導覽、沒開畫面、沒開空中滑鼠）
  時更省（``rest_fps``）。MediaPipe 沒看到手的時候每一格都要在整張畫面找手掌（約 12 ms），是鏡頭開著時最大的固定成本。

隱私：畫面只在這個信箱裡待到被處理或被下一格換掉，關鏡頭時清空（:meth:`FrameSlot.close`）。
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
                 perf=None, clock: Callable[[], float] = time.monotonic, name: str = "camera-infer") -> None:
        super().__init__(name=name, daemon=True)
        self.slot = slot
        self.process = process
        self.pacer = pacer
        self.perf = perf
        self.clock = clock
        self.error: BaseException | None = None
        self.mode = ""
        self.processed = 0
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
            if self.pacer is not None:
                wait = last_start + self.pacer.interval(mode) - self.clock()
                if wait > 0 and self._stop_event.wait(wait):  # 中間進來的格子只留最新的一格
                    break
            item = self.slot.take(timeout=0.5)
            if item is None:
                if self.slot.closed:
                    break
                continue
            frame, t = item
            last_start = self.clock()
            seen = self.process(frame, t)
            del frame, item
            self.processed += 1
            if seen:
                last_hand = self.clock()
