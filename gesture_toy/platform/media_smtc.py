"""Windows 的媒體控制：WinRT 的 ``GlobalSystemMediaTransportControlsSessionManager``（SMTC），用 PyWinRT 呼叫。

工作列音量旁邊那個「正在播放」的小卡片就是它：每個註冊了的播放器（Chrome、Edge、Spotify、媒體播放器…）一個
session，看得到標題、歌手、縮圖、播放狀態、時間軸，可以播放／暫停、上下一首、跳到某個位置、改速度——
**前提是那個播放器說它可以**（``PlaybackControls`` 的 ``Is…Enabled``；docs/media.md 有每個播放器的表）。

- 套件：``winrt-Windows.Media.Control``（PyWinRT 4.x，MIT；requirements.txt 只在 Windows 裝）。它會帶
  ``winrt-runtime``、``winrt-Windows.Foundation``、``…Foundation.Collections``、``…Storage.Streams``（縮圖）。
  沒裝、或 import 失敗：:meth:`WinRTBackend.available` 說為什麼，媒體鍵照樣能用。
- 執行緒：全部的 WinRT 呼叫在自己的一條 asyncio loop 上（``media/runner.py``），每次最多等 ``timeout`` 秒。
  WinRT 的事件從它自己的執行緒池進來，只做「交回 loop、標記哪個變了、通知 controller」。
- 縮圖只讀進記憶體（最多 2 MB），不寫檔。

這支在 Linux 上也要 import 得起來：``winrt`` 只在函式裡 import。
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Callable

from ..media.common import MAX_THUMBNAIL, Caps, MediaBackend, MediaError, SessionInfo
from ..media.runner import AsyncRunner

log = logging.getLogger(__name__)

PACKAGE = "winrt-Windows.Media.Control"
MODULE = "winrt.windows.media.control"
TIMEOUT = 2.5          # 一次呼叫最多等幾秒
PROPS_TIMEOUT = 1.5    # 標題、歌手（TryGetMediaPropertiesAsync）最多等幾秒；等不到先用舊的
TICKS = 10_000_000     # WinRT 的時間單位是 100 奈秒
# GlobalSystemMediaTransportControlsSessionPlaybackStatus 的值
STATUS = {0: "closed", 1: "opened", 2: "changing", 3: "stopped", 4: "playing", 5: "paused"}


def import_problem() -> str:
    """載不起來的原因（空字串＝可以用）。只 import，不碰系統服務。"""
    try:
        import importlib

        importlib.import_module(MODULE)
    except ModuleNotFoundError as exc:
        return f"少了 {PACKAGE} 套件（{exc.name}）：重新跑 start.bat，或 pip install -r requirements.txt"
    except Exception as exc:  # noqa: BLE001 — 套件壞了、表格沒打包進來（ImportError）、DLL 載不起來（OSError）
        return f"Windows 的媒體控制載不起來：{exc!r}"
    return ""


def _seconds(td: Any) -> float:
    try:
        return float(td.total_seconds())
    except AttributeError:  # 舊版的 PyWinRT 給 100 奈秒的整數
        return float(td) / TICKS


def timeline(tl: Any, status: str, rate: float | None, now: datetime | None = None) -> tuple[float | None, float | None, float]:
    """時間軸 → （現在播到第幾秒、總長、起點）。播放中的話補上「上次更新到現在」播過的時間。"""
    try:
        start = _seconds(tl.start_time)
        end = _seconds(tl.end_time)
        pos = _seconds(tl.position) - start
    except Exception:  # noqa: BLE001 — 有的播放器沒有時間軸
        return None, None, 0.0
    duration = end - start if end > start else None
    if duration is None and pos <= 0:
        return None, None, start
    if status == "playing":
        try:
            updated = tl.last_updated_time
            if updated.tzinfo is None:
                updated = updated.replace(tzinfo=timezone.utc)
            if updated.year > 1970:
                pos += max(0.0, ((now or datetime.now(timezone.utc)) - updated).total_seconds()) * (rate or 1.0)
        except Exception:  # noqa: BLE001
            pass
    pos = max(0.0, pos)
    if duration is not None:
        pos = min(pos, duration)
    return round(pos, 2), (round(duration, 2) if duration is not None else None), start


async def _wait(op: Any, timeout: float) -> Any:
    async def run():
        return await op

    return await asyncio.wait_for(run(), timeout)


class WinRTBackend(MediaBackend):
    name = "winrt"

    def __init__(self, timeout: float = TIMEOUT, runner: AsyncRunner | None = None) -> None:
        self.timeout = timeout
        self.runner = runner or AsyncRunner("media-winrt")
        self._problem: str | None = None
        self._manager: Any = None
        self._sessions: dict[str, Any] = {}          # app id → session（同一個 app id 只留第一個）
        self._starts: dict[str, float] = {}          # app id → 時間軸的起點（跳到第幾秒要加回去）
        self._props: dict[str, tuple[str, str, str, Any]] = {}  # app id → （標題、歌手、專輯、縮圖的參照）
        self._dirty: set[str] = set()                # 標題、縮圖要重讀的
        self._resync = True                          # 播放器清單要重新整理
        self._manager_tokens: list[tuple[Callable, Any]] = []
        self._session_tokens: list[tuple[Callable, Any]] = []
        self._thumbs: dict[str, tuple[str, bytes, str]] = {}   # app id → （標題, 內容, 種類）
        self._listener: Callable[[], None] | None = None

    # ---------------------------------------------------------------- 介面（任何執行緒）
    def available(self) -> tuple[bool, str]:
        if self._problem is None:
            self._problem = import_problem()
        return (not self._problem, self._problem)

    def _call(self, fn, *args):
        ok, why = self.available()
        if not ok:
            raise MediaError(why)
        try:
            return self.runner.call(fn, *args, timeout=self.timeout)
        except MediaError:
            raise
        except OSError as exc:  # WinRT 的錯誤（HRESULT）
            raise MediaError(f"Windows 的媒體控制出錯：{exc}") from exc

    def sessions(self) -> list[SessionInfo]:
        return self._call(self._collect)

    def command(self, app_id: str, op: str, value: float | None = None) -> bool:
        return bool(self._call(self._command, app_id, op, value))

    def thumbnail(self, app_id: str) -> tuple[bytes, str] | None:
        return self._call(self._thumbnail, app_id)

    def set_listener(self, fn: Callable[[], None] | None) -> None:
        self._listener = fn

    def close(self) -> None:
        if self.runner.loop is not None:
            try:
                self.runner.call(self._unsubscribe_all, timeout=1.0)
            except Exception:  # noqa: BLE001 — 關的時候能拿掉多少算多少
                log.debug("拿掉 WinRT 事件失敗", exc_info=True)
        self.runner.close()

    # ---------------------------------------------------------------- 以下都在 loop 的執行緒上
    async def _ensure(self) -> Any:
        if self._manager is None:
            from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager

            self._manager = await _wait(Manager.request_async(), self.timeout)
            m = self._manager
            self._manager_tokens = [
                (m.remove_sessions_changed, m.add_sessions_changed(lambda s, a: self._from_winrt(None, True))),
                (m.remove_current_session_changed,
                 m.add_current_session_changed(lambda s, a: self._from_winrt(None, False))),
            ]
            self._resync = True
        if self._resync:
            self._sync()
        return self._manager

    def _from_winrt(self, app_id: str | None, resync: bool, props: bool = False) -> None:
        """WinRT 的事件（在 WinRT 的執行緒上）：交回 loop。"""
        self.runner.soon(self._changed, app_id, resync, props)

    def _changed(self, app_id: str | None, resync: bool, props: bool) -> None:
        if resync:
            self._resync = True
        if props and app_id:
            self._dirty.add(app_id)
        fn = self._listener
        if fn is not None:
            try:
                fn()
            except Exception:  # noqa: BLE001
                log.exception("媒體控制的通知失敗")

    def _sync(self) -> None:
        """重新整理播放器清單，並重新掛上每個播放器的三個事件（清單很少變，全部重掛最簡單）。"""
        self._unsubscribe_sessions()
        found: dict[str, Any] = {}
        for s in self._manager.get_sessions():
            aid = s.source_app_user_model_id or ""
            if aid and aid not in found:
                found[aid] = s
        self._sessions = found
        for gone in set(self._props) - set(found):
            self._props.pop(gone, None)
            self._thumbs.pop(gone, None)
        for aid, s in found.items():
            def changed(prop: bool, aid: str = aid):
                return lambda sender, args: self._from_winrt(aid, False, prop)

            self._session_tokens += [
                (s.remove_playback_info_changed, s.add_playback_info_changed(changed(False))),
                (s.remove_timeline_properties_changed, s.add_timeline_properties_changed(changed(False))),
                (s.remove_media_properties_changed, s.add_media_properties_changed(changed(True))),
            ]
        self._resync = False

    def _unsubscribe_sessions(self) -> None:
        for remove, token in self._session_tokens:
            try:
                remove(token)
            except Exception:  # noqa: BLE001 — 播放器已經關了
                pass
        self._session_tokens = []

    async def _unsubscribe_all(self) -> None:
        self._unsubscribe_sessions()
        for remove, token in self._manager_tokens:
            try:
                remove(token)
            except Exception:  # noqa: BLE001
                pass
        self._manager_tokens = []
        self._manager = None

    async def _properties(self, aid: str, s: Any) -> tuple[str, str, str, Any]:
        cached = self._props.get(aid)
        if cached is not None and aid not in self._dirty:
            return cached
        try:
            p = await _wait(s.try_get_media_properties_async(), PROPS_TIMEOUT)
        except Exception as exc:  # noqa: BLE001 — 讀不到標題不影響控制
            log.debug("讀不到 %s 的標題：%r", aid, exc)
            return cached or ("", "", "", None)
        if p is None:
            value = ("", "", "", None)
        else:
            value = (p.title or "", p.artist or "", p.album_title or "", p.thumbnail)
        self._props[aid] = value
        self._dirty.discard(aid)
        return value

    async def _collect(self) -> list[SessionInfo]:
        m = await self._ensure()
        cur = m.get_current_session()
        cur_id = (cur.source_app_user_model_id or "") if cur is not None else ""
        out = []
        for aid, s in list(self._sessions.items()):
            try:
                info = s.get_playback_info()
                c = info.controls
                caps = Caps(play=bool(c.is_play_enabled), pause=bool(c.is_pause_enabled),
                            toggle=bool(c.is_play_pause_toggle_enabled), next=bool(c.is_next_enabled),
                            prev=bool(c.is_previous_enabled), seek=bool(c.is_playback_position_enabled),
                            rate=bool(c.is_playback_rate_enabled), stop=bool(c.is_stop_enabled))
                status = STATUS.get(int(info.playback_status), "unknown")
                rate = info.playback_rate
                rate = float(rate) if rate is not None else None
                pos, duration, start = timeline(s.get_timeline_properties(), status, rate)
                self._starts[aid] = start
            except OSError as exc:  # 播放器剛好關掉
                log.debug("%s 讀不到：%r", aid, exc)
                self._resync = True
                continue
            title, artist, album, thumb = await self._properties(aid, s)
            out.append(SessionInfo(app_id=aid, status=status, title=title, artist=artist, album=album,
                                   position=pos, duration=duration, rate=rate, caps=caps,
                                   current=aid == cur_id, has_thumbnail=thumb is not None))
        return out

    async def _command(self, app_id: str, op: str, value: float | None) -> bool:
        await self._ensure()
        s = self._sessions.get(app_id)
        if s is None:
            raise MediaError("那個播放器已經不在了")
        if op == "toggle":
            call = s.try_toggle_play_pause_async()
        elif op == "play":
            call = s.try_play_async()
        elif op == "pause":
            call = s.try_pause_async()
        elif op == "next":
            call = s.try_skip_next_async()
        elif op == "prev":
            call = s.try_skip_previous_async()
        elif op == "seek_to" and value is not None:
            ticks = int(round((float(value) + self._starts.get(app_id, 0.0)) * TICKS))
            call = s.try_change_playback_position_async(max(0, ticks))
        elif op == "rate" and value is not None:
            call = s.try_change_playback_rate_async(float(value))
        else:
            raise MediaError(f"不認得的指令 {op}")
        return bool(await _wait(call, self.timeout))

    async def _thumbnail(self, app_id: str) -> tuple[bytes, str] | None:
        await self._ensure()
        s = self._sessions.get(app_id)
        if s is None:
            return None
        title, _, _, ref = await self._properties(app_id, s)
        if ref is None:
            return None
        cached = self._thumbs.get(app_id)
        if cached is not None and cached[0] == title:
            return cached[1], cached[2]
        from winrt.windows.storage.streams import Buffer, InputStreamOptions

        stream = await _wait(ref.open_read_async(), self.timeout)
        try:
            size = int(stream.size)
            if size <= 0 or size > MAX_THUMBNAIL:
                return None
            buf = Buffer(size)
            await _wait(stream.read_async(buf, size, InputStreamOptions.READ_AHEAD), self.timeout)
            data = bytes(memoryview(buf)[: int(buf.length)])
            kind = str(getattr(stream, "content_type", "") or "")
        finally:
            try:
                stream.close()
            except Exception:  # noqa: BLE001
                pass
        self._thumbs[app_id] = (title, data, kind)
        return data, kind
