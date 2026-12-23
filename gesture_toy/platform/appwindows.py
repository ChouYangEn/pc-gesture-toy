"""別的程式的視窗（只給媒體控制的「退回快捷鍵」用，``gesture_toy/media/controller.py``）：
現在前景是誰、找某個程式的視窗、把它叫到前景、送快捷鍵、再把原本的叫回來。

- Windows：``EnumWindows`` ＋ 視窗所屬行程的執行檔名（``QueryFullProcessImageNameW``）找視窗；
  叫到前景跟啟動器視窗同一套（``SetForegroundWindow``，搶不到就用 Alt 解鎖、``AttachThreadInput``）。
  **一定要真的在前景才送鍵**：搶不到就不送（不然字會打進別的程式）。
- 其他系統、測試、``--dry-run``：:class:`DryRunAppWindows` 只記下來（``calls``），視窗清單是假的。
- macOS：:class:`MacAppWindows` 還沒做（TODO：``NSWorkspace``／AppleScript），找不到任何視窗。

這支在 Linux 上也要 import 得起來：Windows 的東西只在 :class:`WindowsAppWindows` 裡、真的要用時才碰。
"""

from __future__ import annotations

import ctypes
import logging
import os
import sys
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Sequence

log = logging.getLogger(__name__)

SW_RESTORE = 9
SW_SHOWMINNOACTIVE = 7
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
VK_MENU = 0x12
VK_MASK = 0xE8
KEYEVENTF_KEYUP = 0x0002


@dataclass(frozen=True)
class AppWindow:
    handle: int
    exe: str          # 執行檔名（小寫，例如 chrome.exe）
    title: str
    minimized: bool = False


def title_matches(title: str, needles: Sequence[str]) -> bool:
    low = title.lower()
    return not needles or any(n.lower() in low for n in needles)


class AppWindows(ABC):
    name = "abstract"
    dry_run = False

    @abstractmethod
    def foreground(self) -> int | None:
        """現在在前景的視窗（handle）；不知道回 None。"""

    @abstractmethod
    def find(self, exes: Sequence[str], title_has: Sequence[str] = ()) -> AppWindow | None:
        """執行檔是 ``exes`` 之一、標題含有 ``title_has`` 之一的第一個看得到的視窗（最上層的先）。"""

    @abstractmethod
    def focus(self, handle: int) -> bool:
        """叫到前景（縮小的會先還原）。**真的在前景**才回 True。"""

    @abstractmethod
    def minimize(self, handle: int) -> None:
        """縮回去、不搶焦點（原本是縮小的，送完鍵還它原樣）。"""

    @abstractmethod
    def send_keys(self, keys: Sequence[str]) -> None:
        """送一組快捷鍵給前景視窗（名字照 platform/keys.py）。"""


class DryRunAppWindows(AppWindows):
    """只記錄。``windows`` 是假的視窗清單（最上層的先）；``fg`` 是現在前景的 handle；``refuse`` 裡的搶不到前景。"""

    name = "dry-run"
    dry_run = True

    def __init__(self, windows: Sequence[AppWindow] = (), foreground: int | None = None) -> None:
        self.windows = list(windows)
        self.fg = foreground
        self.refuse: set[int] = set()
        self.calls: list[tuple] = []

    def foreground(self) -> int | None:
        return self.fg

    def find(self, exes: Sequence[str], title_has: Sequence[str] = ()) -> AppWindow | None:
        want = {e.lower() for e in exes}
        for w in self.windows:
            if w.exe.lower() in want and title_matches(w.title, title_has):
                return w
        return None

    def focus(self, handle: int) -> bool:
        self.calls.append(("focus", handle))
        if handle in self.refuse:
            return False
        self.fg = handle
        self.windows = [replace_min(w, False) if w.handle == handle else w for w in self.windows]
        return True

    def minimize(self, handle: int) -> None:
        self.calls.append(("minimize", handle))
        self.windows = [replace_min(w, True) if w.handle == handle else w for w in self.windows]

    def send_keys(self, keys: Sequence[str]) -> None:
        from . import keys as keymod

        for k in keys:
            if keymod.lookup(k) is None:
                raise ValueError(f"不認得的按鍵：{k}")
        self.calls.append(("keys", self.fg, tuple(keymod.canonical(k) for k in keys)))


def replace_min(w: AppWindow, minimized: bool) -> AppWindow:
    return AppWindow(w.handle, w.exe, w.title, minimized)


class MacAppWindows(AppWindows):
    """macOS：還沒做。找不到任何視窗，所以退回快捷鍵在 macOS 上一律說「做不到」。"""

    name = "macos"

    def foreground(self) -> int | None:
        return None

    def find(self, exes: Sequence[str], title_has: Sequence[str] = ()) -> AppWindow | None:
        return None

    def focus(self, handle: int) -> bool:
        raise NotImplementedError("macOS 還不能切換別的程式的視窗")

    def minimize(self, handle: int) -> None:
        raise NotImplementedError("macOS 還不能切換別的程式的視窗")

    def send_keys(self, keys: Sequence[str]) -> None:
        raise NotImplementedError("macOS 還不能送快捷鍵給別的程式")


class WindowsAppWindows(AppWindows):
    """用 ``WindowsPlatform`` 已經載好的 user32／kernel32（argtypes 在 ``win32._Win32Api``）。"""

    name = "windows"

    def __init__(self, platform) -> None:
        self.p = platform
        self.api = platform.api

    def foreground(self) -> int | None:
        h = self.api.user32.GetForegroundWindow()
        return int(h) if h else None

    def _exe_of(self, hwnd) -> str:
        u, k, w = self.api.user32, self.api.kernel32, self.api.w
        pid = w.DWORD(0)
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return ""
        handle = k.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not handle:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(32768)
            size = w.DWORD(len(buf))
            if not k.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                return ""
            return os.path.basename(buf.value).lower()
        finally:
            k.CloseHandle(handle)

    def find(self, exes: Sequence[str], title_has: Sequence[str] = ()) -> AppWindow | None:
        u = self.api.user32
        want = {e.lower() for e in exes}
        found: list[AppWindow] = []

        def visit(hwnd, _lparam):
            if not u.IsWindowVisible(hwnd):
                return True
            n = u.GetWindowTextLengthW(hwnd)
            if n <= 0:
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(hwnd, buf, n + 1)
            if not title_matches(buf.value, title_has):
                return True
            exe = self._exe_of(hwnd)
            if exe in want:
                found.append(AppWindow(int(hwnd), exe, buf.value, bool(u.IsIconic(hwnd))))
                return False
            return True

        u.EnumWindows(self.api.WNDENUMPROC(visit), 0)
        return found[0] if found else None

    def focus(self, handle: int) -> bool:
        u = self.api.user32
        if u.IsIconic(handle):
            u.ShowWindow(handle, SW_RESTORE)
        # 跟啟動器視窗同一套（win32.WindowsPlatform.focus_window）：先直接搶，搶不到按一下 Alt 解鎖，再不行接上輸入佇列
        if self.p._try_foreground(handle):
            return True
        try:
            self.p._send([(VK_MENU, 0), (VK_MASK, 0), (VK_MASK, KEYEVENTF_KEYUP), (VK_MENU, KEYEVENTF_KEYUP)])
        except Exception as exc:  # noqa: BLE001
            log.warning("Alt 解鎖失敗：%s", exc)
        if self.p._try_foreground(handle):
            return True
        fg = u.GetForegroundWindow()
        if fg:
            mine = self.api.kernel32.GetCurrentThreadId()
            theirs = u.GetWindowThreadProcessId(fg, None)
            if theirs and theirs != mine and u.AttachThreadInput(mine, theirs, True):
                try:
                    self.p._try_foreground(handle)
                finally:
                    u.AttachThreadInput(mine, theirs, False)
        time.sleep(0.02)
        return u.GetForegroundWindow() == handle

    def minimize(self, handle: int) -> None:
        self.api.user32.ShowWindow(handle, SW_SHOWMINNOACTIVE)

    def send_keys(self, keys: Sequence[str]) -> None:
        self.p.send_hotkey(list(keys))


def for_platform(platform) -> AppWindows:
    """Windows（不是 dry-run）＝真的；macOS（不是 dry-run）＝還沒做的 stub；其他一律只記錄。"""
    if not getattr(platform, "dry_run", True):
        if getattr(platform, "name", "") == "windows":
            return WindowsAppWindows(platform)
        if sys.platform == "darwin":
            return MacAppWindows()
    return DryRunAppWindows()
