"""事件匯流排：鏡頭執行緒／動作執行緒 → 網頁（Server-Sent Events）。

``publish()`` 從哪條執行緒呼叫都可以；真正放進佇列一定在 asyncio 的 loop 上做。
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from typing import Any, Callable

log = logging.getLogger(__name__)

CLOSE = object()  # 關機時塞給每個訂閱者，讓 SSE 串流結束

# 這幾種事件會記住最後一筆，新連上的網頁一進來就拿得到
STICKY = ("camera", "detector", "gesture", "action")

# SSE 的事件名（``{"type": …}``）：**只有這張表裡的**（tests/test_contract.py 掃 gesture_toy 裡每一個 publish 的字面值、
# app.js 的 handle()）。v0.4.0 的新事件由 P0 先登記（docs/plans/v040-contract.md「事件」），欄位由負責的那一包定、寫在契約裡。
EVENTS: dict[str, str] = {
    # ---- 0.3.0 就有的
    "hello": "連上時的整份狀態（/api/state 同一份）",
    "camera": "鏡頭的狀態（off｜starting｜watching…、message）",
    "camera_install": "一鍵安裝鏡頭套件的進度",
    "detector": "偵測器的快照（武裝動畫、哪隻手、最多 10 次／秒）",
    "landmarks": "骨架（只有座標，最多 15 次／秒）",
    "pinch": "捏下、放開（snap＝快速捏一下）",
    "miss": "沒滑成的原因與差多少",
    "gesture": "手勢觸發了（綁到什麼、執行了沒、為什麼沒）",
    "action": "動作做完了（ok、message、skipped＝沒送出）",
    "lock": "手勢鎖（暫停全部手勢）鎖上／解開",
    "nav": "用手操作工具列（move、page、activate、end…）",
    "air_mouse": "實驗室的空中滑鼠（start、pause、resume、hint、stop）",
    "recording": "錄自訂手勢的進度",
    "ui": "叫出、收起、打開某個畫面",
    "config": "設定重新載入了（整份 public 設定）",
    "config_error": "設定檔有錯、先用舊的",
    "media": "媒體控制：正在播什麼、球上的「正在播放」",
    "packs": "擴充組的程式開了／關了（只給畫面）",
    # ---- v0.4.0（P0 登記；欄位見 docs/plans/v040-contract.md）
    "presence": "P1：手的狀態 off｜engaged｜paused（mode＝nav｜mouse｜scroll、occupied、edge、hand）",
    "system": "P3：工作階段鎖定／解鎖、睡眠／喚醒、全螢幕遊戲、系統管理員的視窗",
    "history": "P11：事件紀錄多一筆、刪一筆、清掉（op＝add｜remove｜clear）",
    "myfiles": "P9：我的東西的複製進度（op＝progress｜done｜error）",
    "quick": "Should：快選環（op＝open｜dir｜close）",
}


class EventHub:
    def __init__(self, max_queue: int = 256) -> None:
        self._subs: set[asyncio.Queue] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock = threading.Lock()
        self._max_queue = max_queue
        self.latest: dict[str, dict[str, Any]] = {}
        self._listeners: list[Callable[[dict[str, Any]], None]] = []
        self._broken: list[Callable[[dict[str, Any]], None]] = []

    def listen(self, fn: Callable[[dict[str, Any]], None]) -> None:
        """同一個行程裡也要看每一個事件的（v0.4.0 P11 的紀錄：手勢、沒滑成；契約 3）。``publish`` 送出之後在**呼叫的那條執行緒**上
        同步叫（鏡頭執行緒也會 publish）：要快、不准做 I/O；丟例外只記一行 log，不影響別人。"""
        self._listeners.append(fn)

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
        for fn in self._listeners:
            try:
                fn(event)
            except Exception:  # noqa: BLE001 — 聽的人壞掉不能拖垮送事件的那條執行緒（鏡頭）
                if fn not in self._broken:  # 同一個聽眾只記一次完整的錯（鏡頭每秒好幾個事件）
                    self._broken.append(fn)
                    log.exception("事件的聽眾出錯（之後同樣的錯不再記）")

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
        if not self._subs and item is not CLOSE:
            return  # 網頁沒連上：不叫醒 server 的 loop（骨架、偵測器的快照每秒二十幾次；連上時拿 latest＋下一筆）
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
