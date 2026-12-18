"""事件匯流排：鏡頭執行緒／動作執行緒 → 網頁（Server-Sent Events）。

``publish()`` 從哪條執行緒呼叫都可以；真正放進佇列一定在 asyncio 的 loop 上做。
"""

from __future__ import annotations

import asyncio
import threading
import time
from typing import Any

CLOSE = object()  # 關機時塞給每個訂閱者，讓 SSE 串流結束

# 這幾種事件會記住最後一筆，新連上的網頁一進來就拿得到
STICKY = ("camera", "detector", "gesture", "action")


class EventHub:
    def __init__(self, max_queue: int = 256) -> None:
        self._subs: set[asyncio.Queue] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock = threading.Lock()
        self._max_queue = max_queue
        self.latest: dict[str, dict[str, Any]] = {}

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    @property
    def client_count(self) -> int:
        return len(self._subs)

    def publish(self, event: dict[str, Any]) -> None:
        event = {**event, "ts": round(time.time(), 3)}
        with self._lock:
            if event.get("type") in STICKY:
                self.latest[event["type"]] = event
        self._send(event)

    def close(self) -> None:
        self._send(CLOSE)

    def close_from_signal(self) -> None:
        """在訊號處理函式裡用：一律排進 loop，不在中斷的當下碰佇列。"""
        loop = self._loop
        if loop is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(self._deliver, CLOSE)
            except RuntimeError:
                pass

    def _send(self, item: Any) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            self._deliver(item)
        else:
            try:
                loop.call_soon_threadsafe(self._deliver, item)
            except RuntimeError:  # loop 已經關了
                pass

    def _deliver(self, item: Any) -> None:
        for q in list(self._subs):
            if q.full():
                try:
                    q.get_nowait()  # 網頁跟不上：丟最舊的（大多是骨架座標）
                except asyncio.QueueEmpty:
                    pass
            q.put_nowait(item)

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=self._max_queue)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)
