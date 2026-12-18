"""Windows 平台：SendInput 送快捷鍵、os.startfile 開東西、找／聚焦／最小化啟動器視窗、全域快捷鍵。

只用 ctypes，不用 pywin32。

這支檔案在 Linux 上也要能 import（測試會檢查結構大小）：所有 ``ctypes.WinDLL`` 都延後到真的要用時才碰。
結構一律用固定寬度的型別（``c_uint32``…），不用 ``wintypes.DWORD``——那個在 Linux 上是 8 bytes，
會讓 Linux 上量到的 ``sizeof(INPUT)`` 跟 Windows 對不上。
"""

from __future__ import annotations

import ctypes
import logging
import os
import shutil
import subprocess
import threading
import time
from ctypes import POINTER, Structure, Union, c_int32, c_size_t, c_uint16, c_uint32, sizeof
from typing import Callable, Sequence

from . import keys as keymod
from .base import Platform, PlatformError

log = logging.getLogger(__name__)

ULONG_PTR = c_size_t

INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002

VK_MENU = 0x12
VK_MASK = 0xE8  # 沒有指派的 VK：夾在 Alt 中間，避免單按 Alt 把前景程式的選單列叫出來

SW_SHOW = 5
SW_MINIMIZE = 6
SW_RESTORE = 9

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012


class MOUSEINPUT(Structure):
    _fields_ = [
        ("dx", c_int32),
        ("dy", c_int32),
        ("mouseData", c_uint32),
        ("dwFlags", c_uint32),
        ("time", c_uint32),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(Structure):
    _fields_ = [
        ("wVk", c_uint16),
        ("wScan", c_uint16),
        ("dwFlags", c_uint32),
        ("time", c_uint32),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(Structure):
    _fields_ = [("uMsg", c_uint32), ("wParamL", c_uint16), ("wParamH", c_uint16)]


class _INPUTUNION(Union):
    # MOUSEINPUT 一定要在：union 的大小要等於最大的那個，SendInput 會檢查 cbSize
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", c_uint32), ("u", _INPUTUNION)]


def key_events(names: Sequence[str]) -> list[tuple[int, int]]:
    """``["ctrl","win","right"]`` → ``[(vk, flags), …]``：依序按下、反序放開。純函式，可在 Linux 測。"""
    resolved = []
    for n in names:
        k = keymod.lookup(n)
        if k is None:
            raise PlatformError(f"不認得的按鍵：{n}")
        resolved.append(k)
    if not resolved:
        raise PlatformError("快捷鍵是空的")
    downs = [(k.vk, KEYEVENTF_EXTENDEDKEY if k.extended else 0) for k in resolved]
    ups = [(vk, flags | KEYEVENTF_KEYUP) for vk, flags in reversed(downs)]
    return downs + ups


def make_inputs(events: Sequence[tuple[int, int]], scan: Callable[[int], int] = lambda vk: 0):
    arr = (INPUT * len(events))()
    for i, (vk, flags) in enumerate(events):
        arr[i].type = INPUT_KEYBOARD
        arr[i].ki = KEYBDINPUT(vk, scan(vk) & 0xFFFF, flags, 0, 0)
    return arr


def hotkey_modifiers(names: Sequence[str]) -> tuple[int, int]:
    """全域快捷鍵：``["ctrl","alt","space"]`` → ``(modifiers, vk)``。只能有一個非修飾鍵。"""
    mods = 0
    main: list[keymod.Key] = []
    flag = {"ctrl": MOD_CONTROL, "alt": MOD_ALT, "shift": MOD_SHIFT, "win": MOD_WIN}
    for n in names:
        k = keymod.lookup(n)
        if k is None:
            raise PlatformError(f"不認得的按鍵：{n}")
        if k.name in flag:
            mods |= flag[k.name]
        else:
            main.append(k)
    if len(main) != 1:
        raise PlatformError("全域快捷鍵要剛好一個主鍵，例如 ['ctrl','alt','space']")
    return mods, main[0].vk


class _Win32Api:
    """延後載入的 user32／kernel32，順便把 argtypes 設好（64 位元的 HWND 是指標大小）。"""

    def __init__(self) -> None:
        from ctypes import wintypes as w

        self.w = w
        u = ctypes.WinDLL("user32", use_last_error=True)
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        self.WNDENUMPROC = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)

        u.SendInput.argtypes = (w.UINT, POINTER(INPUT), ctypes.c_int)
        u.SendInput.restype = w.UINT
        u.MapVirtualKeyW.argtypes = (w.UINT, w.UINT)
        u.MapVirtualKeyW.restype = w.UINT
        u.EnumWindows.argtypes = (self.WNDENUMPROC, w.LPARAM)
        u.EnumWindows.restype = w.BOOL
        u.GetWindowTextLengthW.argtypes = (w.HWND,)
        u.GetWindowTextLengthW.restype = ctypes.c_int
        u.GetWindowTextW.argtypes = (w.HWND, w.LPWSTR, ctypes.c_int)
        u.GetWindowTextW.restype = ctypes.c_int
        u.IsWindowVisible.argtypes = (w.HWND,)
        u.IsWindowVisible.restype = w.BOOL
        u.IsIconic.argtypes = (w.HWND,)
        u.IsIconic.restype = w.BOOL
        u.ShowWindow.argtypes = (w.HWND, ctypes.c_int)
        u.ShowWindow.restype = w.BOOL
        u.SetForegroundWindow.argtypes = (w.HWND,)
        u.SetForegroundWindow.restype = w.BOOL
        u.BringWindowToTop.argtypes = (w.HWND,)
        u.BringWindowToTop.restype = w.BOOL
        u.GetForegroundWindow.argtypes = ()
        u.GetForegroundWindow.restype = w.HWND
        u.GetWindowThreadProcessId.argtypes = (w.HWND, POINTER(w.DWORD))
        u.GetWindowThreadProcessId.restype = w.DWORD
        u.AttachThreadInput.argtypes = (w.DWORD, w.DWORD, w.BOOL)
        u.AttachThreadInput.restype = w.BOOL
        u.RegisterHotKey.argtypes = (w.HWND, ctypes.c_int, w.UINT, w.UINT)
        u.RegisterHotKey.restype = w.BOOL
        u.UnregisterHotKey.argtypes = (w.HWND, ctypes.c_int)
        u.UnregisterHotKey.restype = w.BOOL
        u.GetMessageW.argtypes = (POINTER(w.MSG), w.HWND, w.UINT, w.UINT)
        u.GetMessageW.restype = w.BOOL
        u.PostThreadMessageW.argtypes = (w.DWORD, w.UINT, w.WPARAM, w.LPARAM)
        u.PostThreadMessageW.restype = w.BOOL
        k.GetCurrentThreadId.argtypes = ()
        k.GetCurrentThreadId.restype = w.DWORD
        self.user32 = u
        self.kernel32 = k


class WindowsPlatform(Platform):
    name = "windows"
    dry_run = False
    supports_windows = True

    def __init__(self) -> None:
        if os.name != "nt":
            raise PlatformError("WindowsPlatform 只能在 Windows 上用")
        self.api = _Win32Api()

    # ---- 鍵盤 ----
    def _send(self, events: Sequence[tuple[int, int]]) -> None:
        u = self.api.user32
        arr = make_inputs(events, scan=lambda vk: u.MapVirtualKeyW(vk, 0))
        sent = u.SendInput(len(arr), arr, sizeof(INPUT))
        if sent != len(arr):
            err = ctypes.get_last_error()
            raise PlatformError(
                f"SendInput 只送出 {sent}/{len(arr)} 個事件（錯誤碼 {err}）。"
                "前景是系統管理員權限的視窗時會被 UIPI 擋下。"
            )

    def send_hotkey(self, keys: Sequence[str]) -> None:
        self._send(key_events(keys))

    # ---- 開東西 ----
    def open_url(self, url: str) -> None:
        try:
            os.startfile(url)  # type: ignore[attr-defined]  # 交給預設瀏覽器／協定處理程式
        except OSError as exc:
            raise PlatformError(f"開不了網址：{exc}") from exc

    def open_path(self, path: str) -> None:
        if not os.path.exists(path):
            raise PlatformError(f"找不到：{path}")
        try:
            os.startfile(path)  # type: ignore[attr-defined]
        except OSError as exc:
            raise PlatformError(f"開不了：{exc}") from exc

    # ---- 視窗 ----
    def find_window(self, title: str) -> int | None:
        u = self.api.user32
        found: list[int] = []

        def visit(hwnd, _lparam):
            if not u.IsWindowVisible(hwnd):
                return True
            n = u.GetWindowTextLengthW(hwnd)
            if n <= 0:
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(hwnd, buf, n + 1)
            text = buf.value
            # app 模式的視窗標題就是頁面標題；一般分頁會是「標題 - 設定檔 - Microsoft Edge」
            if text == title or text.startswith(title + " - "):
                found.append(hwnd)
                return False
            return True

        u.EnumWindows(self.api.WNDENUMPROC(visit), 0)
        return found[0] if found else None

    def focus_window(self, title: str) -> bool:
        u = self.api.user32
        hwnd = self.find_window(title)
        if hwnd is None:
            return False
        u.ShowWindow(hwnd, SW_RESTORE if u.IsIconic(hwnd) else SW_SHOW)
        if self._try_foreground(hwnd):
            return True
        # Windows 只讓「剛收到使用者輸入」的行程搶前景；按一下 Alt 會解鎖（LockSetForegroundWindow 文件）。
        # Alt 中間夾一個沒指派的鍵，免得前景程式把單按 Alt 當成「打開選單列」。
        try:
            self._send([(VK_MENU, 0), (VK_MASK, 0), (VK_MASK, KEYEVENTF_KEYUP), (VK_MENU, KEYEVENTF_KEYUP)])
        except PlatformError as exc:
            log.warning("Alt 解鎖失敗：%s", exc)
        if self._try_foreground(hwnd):
            return True
        # 最後一招：把自己的輸入佇列接到前景視窗的執行緒上
        fg = u.GetForegroundWindow()
        if fg:
            mine = self.api.kernel32.GetCurrentThreadId()
            theirs = u.GetWindowThreadProcessId(fg, None)
            if theirs and theirs != mine and u.AttachThreadInput(mine, theirs, True):
                try:
                    self._try_foreground(hwnd)
                finally:
                    u.AttachThreadInput(mine, theirs, False)
        ok = u.GetForegroundWindow() == hwnd
        if not ok:
            log.warning("視窗找到了但搶不到前景（Windows 的前景鎖）；它會在工作列閃爍")
        return True

    def _try_foreground(self, hwnd: int) -> bool:
        u = self.api.user32
        u.SetForegroundWindow(hwnd)
        u.BringWindowToTop(hwnd)
        time.sleep(0.02)
        return u.GetForegroundWindow() == hwnd

    def minimize_window(self, title: str) -> bool:
        hwnd = self.find_window(title)
        if hwnd is None:
            return False
        self.api.user32.ShowWindow(hwnd, SW_MINIMIZE)
        return True

    def is_window_foreground(self, title: str) -> bool:
        hwnd = self.find_window(title)
        return hwnd is not None and self.api.user32.GetForegroundWindow() == hwnd

    def launch_browser(self, url: str, *, browser: str, window: str, profile_dir: str) -> str:
        exe = find_browser(browser)
        if exe is None:
            os.startfile(url)  # type: ignore[attr-defined]  # 沒有 Edge／Chrome：用預設瀏覽器開一般分頁
            return "default"
        os.makedirs(profile_dir, exist_ok=True)
        argv = [
            exe,
            f"--app={url}",
            # 自己一個設定檔＝自己一個瀏覽器行程，--app 等參數才會生效、也不會混進你平常的分頁
            f"--user-data-dir={profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            "--window-size=1280,820",
        ]
        if window == "fullscreen":
            argv.append("--start-fullscreen")
        subprocess.Popen(
            argv,
            shell=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )
        return os.path.basename(exe)

    # ---- 全域快捷鍵 ----
    def start_hotkey_listener(
        self, keys: Sequence[str], callback: Callable[[], None]
    ) -> Callable[[], None] | None:
        mods, vk = hotkey_modifiers(keys)
        u, k, w = self.api.user32, self.api.kernel32, self.api.w
        ready = threading.Event()
        state: dict[str, int] = {}

        def loop() -> None:
            # RegisterHotKey 與 GetMessage 一定要在同一條執行緒
            state["tid"] = k.GetCurrentThreadId()
            if not u.RegisterHotKey(None, 1, mods | MOD_NOREPEAT, vk):
                state["error"] = ctypes.get_last_error()
                ready.set()
                return
            ready.set()
            msg = w.MSG()
            try:
                while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                    if msg.message == WM_HOTKEY:
                        try:
                            callback()
                        except Exception:  # noqa: BLE001 — 快捷鍵執行緒不能死
                            log.exception("快捷鍵處理失敗")
            finally:
                u.UnregisterHotKey(None, 1)

        t = threading.Thread(target=loop, name="summon-hotkey", daemon=True)
        t.start()
        ready.wait(2.0)
        if "error" in state or "tid" not in state:
            raise PlatformError(
                f"全域快捷鍵 {'+'.join(keys)} 註冊失敗（錯誤碼 {state.get('error')}），可能被別的程式佔用了"
            )

        def stop() -> None:
            u.PostThreadMessageW(state["tid"], WM_QUIT, 0, 0)

        return stop


def find_browser(browser: str) -> str | None:
    """找 Edge／Chrome 的執行檔。``browser``：auto｜edge｜chrome｜default。"""
    if browser == "default":
        return None
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    local = os.environ.get("LOCALAPPDATA", "")
    edge = [
        os.path.join(pf86, "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(pf, "Microsoft", "Edge", "Application", "msedge.exe"),
        shutil.which("msedge"),
    ]
    chrome = [
        os.path.join(pf, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(pf86, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(local, "Google", "Chrome", "Application", "chrome.exe") if local else None,
        shutil.which("chrome"),
    ]
    order = {"edge": edge, "chrome": chrome}.get(browser, edge + chrome)
    for c in order:
        if c and os.path.isfile(c):
            return c
    return None
