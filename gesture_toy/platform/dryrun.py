"""Dry-run 平台：什麼都不真的做，只記下「本來會做什麼」。

用在 Linux／macOS、測試、以及 ``--dry-run``。``calls`` 可以拿來在測試裡斷言。
"""

from __future__ import annotations

import logging
import os
from typing import Callable, Sequence

from .base import COMMAND_MODES, CommandResult, Platform
from . import keys as keymod

log = logging.getLogger(__name__)


class DryRunPlatform(Platform):
    name = "dry-run"
    dry_run = True
    supports_windows = False

    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.window_visible = True

    def _record(self, *call) -> None:
        self.calls.append(call)
        log.info("[dry-run] %s", call)

    def send_hotkey(self, keys: Sequence[str]) -> None:
        for k in keys:
            if keymod.lookup(k) is None:
                raise ValueError(f"不認得的按鍵：{k}")
        self._record("hotkey", tuple(keymod.canonical(k) for k in keys))

    def open_url(self, url: str) -> None:
        self._record("url", url)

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

    def launch_browser(self, url: str, *, browser: str, window: str, profile_dir: str) -> str:
        # 不把 token 寫進 log
        self._record("launch_browser", browser, window, os.path.basename(profile_dir))
        return "dry-run"

    def start_hotkey_listener(
        self, keys: Sequence[str], callback: Callable[[], None]
    ) -> Callable[[], None] | None:
        self._record("hotkey_listener", tuple(keys))
        return None
