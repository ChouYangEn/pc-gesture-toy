"""一條自己的執行緒＋asyncio loop：WinRT 的非同步呼叫全部在這裡跑，呼叫的人最多等 ``timeout`` 秒。

為什麼要自己一條：
- 畫面（webview）的主執行緒是 STA，WinRT 的阻塞式 ``get()`` 在那裡會直接丟錯；鏡頭執行緒每一格都不能等。
- 動作是在 runtime 的 executor 或 server 的 threadpool 裡呼叫的：它們最多被擋 ``timeout``，不會更久。
- WinRT 的事件從 WinRT 自己的執行緒池呼叫進來，``loop.call_soon_threadsafe`` 交回這條 loop 處理。

loop 在第一次用到時才起（沒用媒體控制就沒有這條執行緒）；``close()`` 停掉它。
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import logging
import threading
from typing import Any, Awaitable, Callable

from .common import MediaError, MediaTimeout

log = logging.getLogger(__name__)


class AsyncRunner:
    def __init__(self, name: str = "media", on_start: Callable[[], None] | None = None) -> None:
        self.name = name
        self.on_start = on_start  # 在 loop 的執行緒上、loop 開始前跑一次（例如設定 COM apartment）
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._closed = False

    @property
    def loop(self) -> asyncio.AbstractEventLoop | None:
        return self._loop

    def in_loop(self) -> bool:
        return self._thread is not None and threading.current_thread() is self._thread

    def _ensure(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._closed:
                raise MediaError("媒體控制已經關了")
            if self._loop is not None and self._thread is not None and self._thread.is_alive():
                return self._loop
            ready = threading.Event()
            box: dict[str, Any] = {}

            def main() -> None:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                box["loop"] = loop
                try:
                    if self.on_start is not None:
                        self.on_start()
                except Exception as exc:  # noqa: BLE001 — 起不來也要讓等的人知道
                    log.warning("媒體控制的執行緒初始化失敗：%r", exc)
                ready.set()
                try:
                    loop.run_forever()
                finally:
                    try:
                        pending = [t for t in asyncio.all_tasks(loop) if not t.done()]
                        for t in pending:
                            t.cancel()
                        if pending:
                            loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                    finally:
                        loop.close()

            t = threading.Thread(target=main, name=f"{self.name}-loop", daemon=True)
            t.start()
            ready.wait(5.0)
            if "loop" not in box:
                raise MediaError("媒體控制的執行緒起不來")
            self._loop, self._thread = box["loop"], t
            return self._loop

    def call(self, fn: Callable[..., Awaitable[Any]], *args: Any, timeout: float) -> Any:
        """在 loop 上跑 ``fn(*args)``（一個 coroutine 函式），最多等 ``timeout`` 秒；逾時就取消、丟 :class:`MediaTimeout`。"""
        if self.in_loop():
            raise RuntimeError("不能在媒體控制自己的執行緒裡等它（會卡死）")
        loop = self._ensure()
        fut = asyncio.run_coroutine_threadsafe(fn(*args), loop)
        try:
            return fut.result(timeout)
        except concurrent.futures.TimeoutError:
            fut.cancel()
            raise MediaTimeout(f"Windows 的媒體控制超過 {timeout:g} 秒沒有回應") from None
        except concurrent.futures.CancelledError:
            raise MediaTimeout("媒體控制的呼叫被取消了") from None

    def soon(self, fn: Callable[..., Any], *args: Any) -> None:
        """從任何執行緒（包括 WinRT 的事件）把一件小事交給 loop 做；loop 不在了就算了。"""
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(fn, *args)
        except RuntimeError:
            pass

    def close(self, timeout: float = 2.0) -> None:
        with self._lock:
            self._closed = True
            loop, thread = self._loop, self._thread
            self._loop = self._thread = None
        if loop is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(loop.stop)
            except RuntimeError:
                pass
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout)
