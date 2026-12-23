"""假的媒體控制：測試與 dry-run 用（Linux、``--dry-run``、``--fake-camera``）。

跟 Windows 的那一個（``platform/media_smtc.py``）同一個介面：播放器清單、下指令、縮圖、有變化就通知。
指令會真的改變假播放器的狀態（暫停、跳到第幾秒、速度），所以畫面與測試看得到結果；``calls`` 記下每一次。
``demo()`` 是 dry-run 畫面用的兩個示範播放器（畫面會寫「示範」，不是你電腦上真的在播的東西）。
"""

from __future__ import annotations

import struct
import threading
import time
import zlib
from dataclasses import dataclass, field, replace
from typing import Callable

from .common import Caps, MediaBackend, MediaError, MediaTimeout, SessionInfo

FULL = Caps(play=True, pause=True, toggle=True, next=True, prev=True, seek=True, rate=True, stop=True)


@dataclass
class FakeSession:
    app_id: str
    title: str = ""
    artist: str = ""
    album: str = ""
    status: str = "paused"
    position: float | None = 0.0
    duration: float | None = None
    rate: float | None = 1.0
    caps: Caps = field(default_factory=lambda: FULL)
    thumbnail: tuple[bytes, str] | None = None
    accept: bool = True  # Try…Async 回 True（播放器接受）；False＝播放器說不要


class FakeBackend(MediaBackend):
    name = "fake"

    def __init__(self, sessions: list[FakeSession] | None = None, current: str = "", *,
                 delay: float = 0.0, demo: bool = False, reason: str = "") -> None:
        self._lock = threading.Lock()
        self._sessions: dict[str, FakeSession] = {}
        for s in sessions or []:
            self._sessions.setdefault(s.app_id, s)
        self.current = current
        self.delay = delay            # 每次呼叫先睡這麼久（測逾時、不卡住別人）
        self.demo = demo
        self.reason = reason          # 不是空的＝假裝用不了
        self.fail_with: Exception | None = None  # 設了就每次呼叫都丟它（測錯誤處理）
        self.calls: list[tuple] = []
        self._listener: Callable[[], None] | None = None

    # ---- 測試用的操作 ----
    def add(self, s: FakeSession) -> None:
        with self._lock:
            self._sessions[s.app_id] = s
        self._notify()

    def remove(self, app_id: str) -> None:
        with self._lock:
            self._sessions.pop(app_id, None)
            if self.current == app_id:
                self.current = ""
        self._notify()

    def set_current(self, app_id: str) -> None:
        self.current = app_id
        self._notify()

    def session(self, app_id: str) -> FakeSession:
        return self._sessions[app_id]

    def update(self, app_id: str, **changes) -> None:
        with self._lock:
            s = self._sessions[app_id]
            for k, v in changes.items():
                setattr(s, k, v)
        self._notify()

    def _notify(self) -> None:
        fn = self._listener
        if fn is not None:
            fn()

    def _wait(self) -> None:
        if self.fail_with is not None:
            raise self.fail_with
        if self.delay:
            time.sleep(self.delay)

    # ---- 介面 ----
    def available(self) -> tuple[bool, str]:
        return (False, self.reason) if self.reason else (True, "")

    def sessions(self) -> list[SessionInfo]:
        self.calls.append(("sessions",))
        self._wait()
        with self._lock:
            return [SessionInfo(app_id=s.app_id, status=s.status, title=s.title, artist=s.artist, album=s.album,
                                position=s.position, duration=s.duration, rate=s.rate, caps=s.caps,
                                current=s.app_id == self.current, has_thumbnail=s.thumbnail is not None)
                    for s in self._sessions.values()]

    def command(self, app_id: str, op: str, value: float | None = None) -> bool:
        self.calls.append(("command", app_id, op, value))
        self._wait()
        with self._lock:
            s = self._sessions.get(app_id)
            if s is None:
                raise MediaError(f"{app_id} 已經不在了")
            if not s.accept:
                return False
            if op == "toggle":
                s.status = "paused" if s.status == "playing" else "playing"
            elif op == "play":
                s.status = "playing"
            elif op == "pause":
                s.status = "paused"
            elif op in ("next", "prev"):
                s.position = 0.0
            elif op == "seek_to" and value is not None:
                s.position = float(value)
            elif op == "rate" and value is not None:
                s.rate = float(value)
            else:
                raise MediaError(f"不認得的指令 {op}")
        self._notify()
        return True

    def thumbnail(self, app_id: str) -> tuple[bytes, str] | None:
        self.calls.append(("thumbnail", app_id))
        self._wait()
        with self._lock:
            s = self._sessions.get(app_id)
            return s.thumbnail if s is not None else None

    def set_listener(self, fn: Callable[[], None] | None) -> None:
        self._listener = fn

    @classmethod
    def demo_backend(cls) -> "FakeBackend":
        """dry-run 畫面用：一個在播的 Chrome（YouTube）、一個暫停的 Spotify。"""
        yt = FakeSession("Chrome", title="Lo-fi 讀書音樂（示範）", artist="範例頻道", status="playing",
                         position=83.0, duration=3600.0, rate=1.0,
                         caps=replace(FULL, rate=False, stop=True),  # Chrome 不接受改速度（docs/media.md）
                         thumbnail=(solid_png(0xEF, 0x44, 0x44), "image/png"))
        sp = FakeSession("Spotify.exe", title="示範歌曲", artist="範例歌手", album="範例專輯", status="paused",
                         position=42.0, duration=215.0, rate=1.0, caps=replace(FULL, rate=False),
                         thumbnail=(solid_png(0x1D, 0xB9, 0x54), "image/png"))
        return cls([yt, sp], current="Chrome", demo=True)


def solid_png(r: int, g: int, b: int, size: int = 8) -> bytes:
    """一張單色的小 PNG（只在記憶體裡；示範與測試的縮圖）。"""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + bytes((r, g, b)) * size for _ in range(size))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


__all__ = ["FakeBackend", "FakeSession", "FULL", "MediaTimeout", "solid_png"]
