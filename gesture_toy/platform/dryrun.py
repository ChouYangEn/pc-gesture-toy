"""Dry-run 平台：什麼都不真的做，只記下「本來會做什麼」。

用在 Linux／macOS、測試、以及 ``--dry-run``。``calls`` 可以拿來在測試裡斷言。
"""

from __future__ import annotations

import logging
import os
import threading
from typing import Callable, Sequence

from . import browsers
from . import keys as keymod
from .base import COMMAND_MODES, FULLSCREEN_STATES, SESSION_EVENTS, CommandResult, Foreground, Platform

# dry-run 不去找真的執行檔：argv 的第一格放這個名字，其他格跟 Windows 上一模一樣
FAKE_EXE = {"chrome": "chrome.exe", "edge": "msedge.exe", "firefox": "firefox.exe"}

log = logging.getLogger(__name__)

# 「請結束」訊號（listen_for_stop）：真的平台是作業系統裡的具名物件，跨行程看得到；dry-run 只在這個行程裡，
# 所以放在模組層（測試裡「在跑的那一份」與「--stop」用兩個 DryRunPlatform 也找得到彼此）
_STOP_LOCK = threading.Lock()
_STOP_SIGNALS: dict[str, threading.Event] = {}


class DryRunPlatform(Platform):
    name = "dry-run"
    dry_run = True
    supports_windows = False

    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.window_visible = True
        self.cursor: tuple[int, int] | None = None  # 測試可以改它（假的滑鼠）
        self.screen = (browsers.Rect(0, 0, 1920, 1080), browsers.Rect(0, 0, 1920, 1040), 96)
        self.rects: dict[str, browsers.Rect] = {}
        self.windows: set[str] = set()  # 假的「開著的視窗」標題（has_window）：測試可以放東西進去
        # v0.4.0 的系統與前景（P3）：測試可以改這些；dry-run 的示範是「記事本在最前面」
        self.foreground: Foreground | None = Foreground("notepad.exe", "未命名 - 記事本")
        self.elevated: bool | None = False
        self.fullscreen: str | None = "none"
        self.secure: bool | None = False
        self.desktops: int | None = None
        self._session_listeners: list[Callable[[str], None]] = []

    def _record(self, *call) -> None:
        self.calls.append(call)
        log.info("[dry-run] %s", call)

    def send_hotkey(self, keys: Sequence[str]) -> None:
        for k in keys:
            if keymod.lookup(k) is None:
                raise ValueError(f"不認得的按鍵：{k}")
        self._record("hotkey", tuple(keymod.canonical(k) for k in keys))

    def open_url(self, url: str, *, browser: str = "default", profile: str = "", private: bool = False) -> None:
        if browser == "default":
            self._record("url", url)
            return
        argv = browsers.url_argv(FAKE_EXE[browser], browser, url, profile=profile, private=private)
        self._record("browser", tuple(argv))

    def open_path(self, path: str) -> None:
        self._record("open", path)

    def run_command(
        self,
        argv: Sequence[str],
        *,
        cwd: str | None = None,
        mode: str = "capture",
        timeout: float = 15.0,
        encoding: str = "utf-8",
    ) -> CommandResult:
        if isinstance(argv, (str, bytes)):
            raise TypeError("argv 必須是 list")
        if mode not in COMMAND_MODES:
            return CommandResult(False, message=f"不認得的 mode：{mode}")
        args = [str(a) for a in argv]
        self._record("command", tuple(args), cwd, mode)
        shown = " ".join(args)
        where = f"\n（在 {cwd}）" if cwd else ""
        return CommandResult(
            True,
            exit_code=0 if mode == "capture" else None,
            output=f"(dry-run) 不會真的執行：\n$ {shown}{where}" if mode == "capture" else "",
            message="dry-run：只記錄、沒執行",
        )

    def focus_window(self, title: str) -> bool:
        self._record("focus", title)
        self.window_visible = True
        return False  # 沒有真的視窗可以聚焦

    def minimize_window(self, title: str) -> bool:
        self._record("minimize", title)
        self.window_visible = False
        return False

    def is_window_foreground(self, title: str) -> bool:
        return self.window_visible

    # ---- v0.4.0：系統與前景（假的；測試用 emit_session 模擬鎖定、睡眠）----
    def last_foreground(self) -> Foreground | None:
        return self.foreground

    def restore_foreground(self, fg: Foreground) -> bool:
        self._record("restore_foreground", fg.exe)
        self.foreground = fg
        return True

    def show_without_focus(self, title: str) -> bool:
        self._record("show_without_focus", title)
        self.window_visible = True
        return True

    def elevated_at(self, x: int, y: int) -> bool | None:
        return self.elevated

    def fullscreen_state(self) -> str | None:
        return self.fullscreen if self.fullscreen in FULLSCREEN_STATES else None

    def secure_desktop(self) -> bool | None:
        return self.secure

    def listen_session(self, callback: Callable[[str], None]) -> Callable[[], None] | None:
        # 聽不是「本來會做的事」：不記進 calls（每個 Runtime 一起來就聽，記了會干擾斷言 calls 的測試）；
        # 有誰在聽看 session_listeners
        self._session_listeners.append(callback)

        def stop() -> None:
            if callback in self._session_listeners:
                self._session_listeners.remove(callback)

        return stop

    @property
    def session_listeners(self) -> int:
        """現在有幾個在聽工作階段的通知（測試用）。"""
        return len(self._session_listeners)

    def emit_session(self, kind: str) -> None:
        """測試用：假裝 Windows 送來一個工作階段的通知。"""
        if kind not in SESSION_EVENTS:
            raise ValueError(f"不認得的工作階段通知：{kind}")
        for cb in list(self._session_listeners):
            cb(kind)

    def desktop_count(self) -> int | None:
        return self.desktops

    def has_window(self, titles: Sequence[str]) -> bool | None:
        return any(t in self.windows for t in titles)

    def launch_browser(self, url: str, *, browser: str, window: str, profile_dir: str,
                       sidebar_width: int = 440) -> str:
        # 不把 token 寫進 log
        self._record("launch_browser", browser, window, os.path.basename(profile_dir))
        return "dry-run"

    def dock_window(self, title: str, width: int) -> bool:
        self._record("dock", title, width)
        return True

    def cursor_pos(self) -> tuple[int, int] | None:
        return self.cursor

    def primary_screen(self):
        return self.screen

    def window_rect(self, title: str):
        return self.rects.get(title)

    def place_window(self, title: str, rect) -> bool:
        self._record("place", title, (rect.left, rect.top, rect.right, rect.bottom))
        self.rects[title] = rect
        return True

    def set_tool_window(self, title: str) -> bool:
        self._record("tool_window", title)
        return True

    def start_hotkey_listener(
        self, keys: Sequence[str], callback: Callable[[], None]
    ) -> Callable[[], None] | None:
        self._record("hotkey_listener", tuple(keys))
        return None

    # ---- 「請結束」 ----
    def listen_for_stop(self, name: str, on_stop: Callable[[], None]) -> Callable[[], None] | None:
        signal = threading.Event()
        closing = threading.Event()
        with _STOP_LOCK:
            _STOP_SIGNALS[name] = signal

        def wait() -> None:
            while not closing.is_set():
                if signal.wait(0.05):
                    if not closing.is_set():
                        on_stop()
                    return

        threading.Thread(target=wait, name="stop-signal", daemon=True).start()

        def close() -> None:  # 等於「這個行程結束了」：訊號跟著消失
            closing.set()
            with _STOP_LOCK:
                if _STOP_SIGNALS.get(name) is signal:
                    del _STOP_SIGNALS[name]

        return close

    def request_stop(self, name: str) -> bool:
        with _STOP_LOCK:
            signal = _STOP_SIGNALS.get(name)
        if signal is None:
            return False
        self._record("request_stop", name)
        signal.set()
        return True

    def is_listening(self, name: str) -> bool:
        with _STOP_LOCK:
            return name in _STOP_SIGNALS

    def kill_process(self, pid: int, exe: str) -> bool:
        self._record("kill_process", pid, exe)  # dry-run：不真的結束任何行程
        return False
