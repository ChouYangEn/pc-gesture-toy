"""Windows 平台：SendInput 送快捷鍵、os.startfile 開東西、找／聚焦／最小化啟動器視窗、全域快捷鍵。

只用 ctypes，不用 pywin32。

這支檔案在 Linux 上也要能 import（測試會檢查結構大小）：所有 ``ctypes.WinDLL`` 都延後到真的要用時才碰。
結構一律用固定寬度的型別（``c_uint32``…），不用 ``wintypes.DWORD``——那個在 Linux 上是 8 bytes，
會讓 Linux 上量到的 ``sizeof(INPUT)`` 跟 Windows 對不上。
"""

from __future__ import annotations

import contextlib
import ctypes
import logging
import os
import subprocess
import threading
import time
from ctypes import POINTER, Structure, Union, c_int32, c_size_t, c_uint16, c_uint32, sizeof
from typing import Callable, Sequence

from . import browsers
from . import keys as keymod
from .base import Platform, PlatformError, run_subprocess, same_path
from .browsers import find_browser  # noqa: F401 — 舊的匯入位置（tests、其他模組）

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

SPI_GETWORKAREA = 0x0030
SM_CXSCREEN = 0
SM_CYSCREEN = 1
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
SWP_NOMOVE = 0x0002
SWP_FRAMECHANGED = 0x0020
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
MONITOR_DEFAULTTOPRIMARY = 1
MDT_EFFECTIVE_DPI = 0
DWMWA_EXTENDED_FRAME_BOUNDS = 9
SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
HWND_TOPMOST = -1      # SetWindowPos 的 hWndInsertAfter：放到「永遠在最上層」那一層的最上面
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012

# 「請結束」訊號（listen_for_stop）與 --stop 的最後手段（kill_process）
EVENT_MODIFY_STATE = 0x0002
SYNCHRONIZE = 0x00100000
PROCESS_TERMINATE = 0x0001
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
WAIT_OBJECT_0 = 0x00000000
WAIT_TIMEOUT = 0x00000102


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
        # 具名事件（「請結束」）與行程：HANDLE 是指標大小，restype 一定要設，不然 64 位元會被截成 int
        k.CreateEventW.argtypes = (ctypes.c_void_p, w.BOOL, w.BOOL, w.LPCWSTR)
        k.CreateEventW.restype = w.HANDLE
        k.OpenEventW.argtypes = (w.DWORD, w.BOOL, w.LPCWSTR)
        k.OpenEventW.restype = w.HANDLE
        k.SetEvent.argtypes = (w.HANDLE,)
        k.SetEvent.restype = w.BOOL
        k.WaitForSingleObject.argtypes = (w.HANDLE, w.DWORD)
        k.WaitForSingleObject.restype = w.DWORD
        k.CloseHandle.argtypes = (w.HANDLE,)
        k.CloseHandle.restype = w.BOOL
        k.OpenProcess.argtypes = (w.DWORD, w.BOOL, w.DWORD)
        k.OpenProcess.restype = w.HANDLE
        k.QueryFullProcessImageNameW.argtypes = (w.HANDLE, w.DWORD, w.LPWSTR, POINTER(w.DWORD))
        k.QueryFullProcessImageNameW.restype = w.BOOL
        k.TerminateProcess.argtypes = (w.HANDLE, w.UINT)
        k.TerminateProcess.restype = w.BOOL

        # 側邊欄：工作區、DPI、移動視窗。舊版 Windows 沒有的函式是 None（退回「當成 96 dpi」）。
        u.SystemParametersInfoW.argtypes = (w.UINT, w.UINT, ctypes.c_void_p, w.UINT)
        u.SystemParametersInfoW.restype = w.BOOL
        u.GetWindowRect.argtypes = (w.HWND, POINTER(w.RECT))
        u.GetWindowRect.restype = w.BOOL
        u.SetWindowPos.argtypes = (w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.UINT)
        u.SetWindowPos.restype = w.BOOL
        u.IsZoomed.argtypes = (w.HWND,)
        u.IsZoomed.restype = w.BOOL
        u.MonitorFromPoint.argtypes = (w.POINT, w.DWORD)
        u.MonitorFromPoint.restype = w.HMONITOR
        u.GetCursorPos.argtypes = (POINTER(w.POINT),)
        u.GetCursorPos.restype = w.BOOL
        u.GetSystemMetrics.argtypes = (ctypes.c_int,)
        u.GetSystemMetrics.restype = ctypes.c_int
        u.GetDoubleClickTime.argtypes = ()
        u.GetDoubleClickTime.restype = w.UINT  # 空中滑鼠：連按兩下的時間（毫秒）
        # 64 位元是 GetWindowLongPtrW；32 位元的 user32 沒有這個名字，只有 GetWindowLongW
        self.get_window_long = (_optional(u, "GetWindowLongPtrW", ctypes.c_ssize_t, (w.HWND, ctypes.c_int))
                                or _optional(u, "GetWindowLongW", ctypes.c_long, (w.HWND, ctypes.c_int)))
        self.set_window_long = (_optional(u, "SetWindowLongPtrW", ctypes.c_ssize_t, (w.HWND, ctypes.c_int, ctypes.c_ssize_t))
                                or _optional(u, "SetWindowLongW", ctypes.c_long, (w.HWND, ctypes.c_int, ctypes.c_long)))
        self.set_thread_dpi_context = _optional(u, "SetThreadDpiAwarenessContext",  # Windows 10 1607+
                                                ctypes.c_void_p, (ctypes.c_void_p,))
        self.get_dpi_for_monitor = None
        self.dwm_get_window_attribute = None
        try:
            self.get_dpi_for_monitor = _optional(ctypes.WinDLL("shcore"), "GetDpiForMonitor", ctypes.c_long,
                                                 (w.HMONITOR, ctypes.c_int, POINTER(w.UINT), POINTER(w.UINT)))
        except OSError:
            pass
        try:
            self.dwm_get_window_attribute = _optional(ctypes.WinDLL("dwmapi"), "DwmGetWindowAttribute",
                                                      ctypes.c_long, (w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD))
        except OSError:
            pass
        self.user32 = u
        self.kernel32 = k


def _optional(dll, name: str, restype, argtypes):
    try:
        fn = getattr(dll, name)
    except AttributeError:
        return None
    fn.restype = restype
    fn.argtypes = argtypes
    return fn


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
    def open_url(self, url: str, *, browser: str = "default", profile: str = "", private: bool = False) -> None:
        if browser == "default":
            try:
                os.startfile(url)  # type: ignore[attr-defined]  # 交給預設瀏覽器／協定處理程式
            except OSError as exc:
                raise PlatformError(f"開不了網址：{exc}") from exc
            return
        name = browsers.DISPLAY.get(browser, browser)
        exe = browsers.find_browser(browser)
        if exe is None:
            raise PlatformError(f"找不到 {name}（沒有安裝？）。改這個動作的 browser，或拿掉它改用預設瀏覽器")
        if profile and browsers.profile_exists(browser, profile) is False:
            # Chrome／Edge 對不存在的資料夾名會默默建一個新的空白帳號，所以這裡先擋
            raise PlatformError(
                f"{name} 沒有叫 {profile!r} 的帳號。執行 python -m gesture_toy --list-profiles 看正確的名字"
                "（Chrome／Edge 要寫資料夾名，例如 \"Profile 1\"，不是顯示名稱或信箱）"
            )
        argv = browsers.url_argv(exe, browser, url, profile=profile, private=private)
        r = run_subprocess(argv, cwd=None, mode="detach", timeout=15.0, encoding="utf-8")
        if not r.ok:
            raise PlatformError(f"開不了 {name}：{r.message}")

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

    def has_window(self, titles: Sequence[str]) -> bool | None:
        """擴充組的偵測：有沒有標題完全是其中一個的最上層視窗（縮小、藏起來的也算：程式還開著）。"""
        u = self.api.user32
        want = set(titles)
        longest = max((len(t) for t in want), default=0)
        found: list[bool] = []

        def visit(hwnd, _lparam):
            n = u.GetWindowTextLengthW(hwnd)
            if n <= 0 or n > longest:
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(hwnd, buf, n + 1)
            if buf.value in want:
                found.append(True)
                return False
            return True

        u.EnumWindows(self.api.WNDENUMPROC(visit), 0)
        return bool(found)

    def launch_browser(self, url: str, *, browser: str, window: str, profile_dir: str,
                       sidebar_width: int = 440) -> str:
        exe = browsers.find_browser(browser)
        if exe is None:
            os.startfile(url)  # type: ignore[attr-defined]  # 沒有 Edge／Chrome：用預設瀏覽器開一般分頁
            return "default"
        os.makedirs(profile_dir, exist_ok=True)
        sidebar = None
        if window == "sidebar":
            # 先用參數告訴瀏覽器大概的位置（DIP），視窗出現後 runtime 會再用 dock_window 精確貼齊
            try:
                with self._per_monitor_dpi() as aware:
                    work, dpi = self._work_area(aware)
                sidebar = browsers.to_dips(browsers.sidebar_rect(work, browsers.scale(sidebar_width, dpi)), dpi)
            except (OSError, PlatformError) as exc:
                log.warning("讀不到螢幕的工作區，側邊欄先用預設大小：%s", exc)
        argv = browsers.launcher_argv(exe, url, profile_dir=profile_dir, window=window, sidebar=sidebar)
        subprocess.Popen(
            argv,
            shell=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )
        return os.path.basename(exe)

    # ---- 側邊欄 ----
    @contextlib.contextmanager
    def _per_monitor_dpi(self):
        """這條執行緒暫時用「每個螢幕各自的 DPI」：座標一律是實體像素，跟瀏覽器（也是 per-monitor）一致。

        python.exe 預設是 DPI-unaware，Windows 會把座標換算成 96 dpi 的假像素；沒有這個 API 的舊 Windows
        就照那樣算（yield False，呼叫端把 DPI 當 96）。
        """
        fn = self.api.set_thread_dpi_context
        old = fn(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2) if fn else None
        try:
            yield bool(old)
        finally:
            if old:
                fn(old)

    def _work_area(self, aware: bool) -> tuple[browsers.Rect, int]:
        """主螢幕的工作區（扣掉工作列）與它的 DPI。"""
        w, u = self.api.w, self.api.user32
        r = w.RECT()
        if not u.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(r), 0):
            raise PlatformError(f"SystemParametersInfo 失敗（錯誤碼 {ctypes.get_last_error()}）")
        dpi = 96
        if aware and self.api.get_dpi_for_monitor:
            hmon = u.MonitorFromPoint(w.POINT(0, 0), MONITOR_DEFAULTTOPRIMARY)
            x, y = w.UINT(), w.UINT()
            if self.api.get_dpi_for_monitor(hmon, MDT_EFFECTIVE_DPI, ctypes.byref(x), ctypes.byref(y)) == 0:
                dpi = x.value or 96
        return browsers.Rect(r.left, r.top, r.right, r.bottom), dpi

    def _rects(self, hwnd: int, aware: bool) -> tuple[browsers.Rect, browsers.Rect]:
        """（GetWindowRect，看得見的那塊）。DWM 的值永遠是實體像素，所以只在 per-monitor 時才拿來扣隱形邊框。"""
        w = self.api.w
        r = w.RECT()
        self.api.user32.GetWindowRect(hwnd, ctypes.byref(r))
        outer = browsers.Rect(r.left, r.top, r.right, r.bottom)
        fn = self.api.dwm_get_window_attribute
        if aware and fn:
            v = w.RECT()
            if fn(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(v), ctypes.sizeof(v)) == 0:
                return outer, browsers.Rect(v.left, v.top, v.right, v.bottom)
        return outer, outer

    def dock_window(self, title: str, width: int) -> bool:
        hwnd = self.find_window(title)
        if hwnd is None:
            return False
        u = self.api.user32
        flags = SWP_NOZORDER | SWP_NOACTIVATE
        with self._per_monitor_dpi() as aware:
            work, dpi = self._work_area(aware)
            target = browsers.sidebar_rect(work, browsers.scale(width, dpi))
            if u.IsZoomed(hwnd):
                u.ShowWindow(hwnd, SW_RESTORE)
            outer, visible = self._rects(hwnd, aware)
            r = browsers.with_invisible_frame(target, outer, visible)
            u.SetWindowPos(hwnd, None, r.left, r.top, r.width, r.height, flags)
            # 瀏覽器視窗有最小寬度：比要的寬的話，保持寬度、整個往左挪，右邊貼齊螢幕
            outer, visible = self._rects(hwnd, aware)
            if abs(visible.right - work.right) > 1:
                r = browsers.with_invisible_frame(browsers.flush_right(visible, work), outer, visible)
                u.SetWindowPos(hwnd, None, r.left, r.top, 0, 0, flags | SWP_NOSIZE)
        return True

    # ---- 收在右邊的外殼 ----
    def cursor_pos(self) -> tuple[int, int] | None:
        pt = self.api.w.POINT()
        with self._per_monitor_dpi():
            if not self.api.user32.GetCursorPos(ctypes.byref(pt)):
                return None  # 鎖定畫面、UAC 的安全桌面時拿不到
        return (pt.x, pt.y)

    def primary_screen(self):
        u = self.api.user32
        with self._per_monitor_dpi() as aware:
            work, dpi = self._work_area(aware)
            screen = browsers.Rect(0, 0, u.GetSystemMetrics(SM_CXSCREEN), u.GetSystemMetrics(SM_CYSCREEN))
        return screen, work, dpi

    def window_rect(self, title: str):
        hwnd = self.find_window(title)
        if hwnd is None:
            return None
        with self._per_monitor_dpi() as aware:
            _outer, visible = self._rects(hwnd, aware)
        return visible

    def place_window(self, title: str, rect) -> bool:
        """擺到 ``rect``、不搶焦點。縮到工作列的（``dock = "minimize"``、Win+D）先放回來，
        而且放到最上層那一層的最上面：別的「永遠在最上層」的視窗蓋著時，叫出來也看得到。"""
        hwnd = self.find_window(title)
        if hwnd is None:
            return False
        u = self.api.user32
        with self._per_monitor_dpi():
            if u.IsIconic(hwnd):
                u.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
            u.SetWindowPos(hwnd, HWND_TOPMOST, rect.left, rect.top, rect.width, rect.height, SWP_NOACTIVATE)
        return True

    def set_tool_window(self, title: str) -> bool:
        hwnd = self.find_window(title)
        api = self.api
        if hwnd is None or not api.get_window_long or not api.set_window_long:
            return False
        ex = api.get_window_long(hwnd, GWL_EXSTYLE)
        api.set_window_long(hwnd, GWL_EXSTYLE, (ex | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW)
        # 換了樣式要藏起來再顯示，工作列才會把按鈕拿掉
        api.user32.ShowWindow(hwnd, SW_HIDE)
        api.user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
        api.user32.SetWindowPos(hwnd, None, 0, 0, 0, 0,
                                SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)
        return True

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

    # ---- 「請結束」：安裝程式的 --stop（gesture_toy/instance.py）----
    def listen_for_stop(self, name: str, on_stop: Callable[[], None]) -> Callable[[], None] | None:
        """具名的 manual-reset 事件。handle 一直開著到這個行程結束（或呼叫回傳的函式）：
        ``is_listening`` 看得到它＝這一份還在。等待用 0.5 秒一圈，關 handle 的永遠是等待的那條執行緒。"""
        k = self.api.kernel32
        handle = k.CreateEventW(None, True, False, name)
        if not handle:
            log.warning("建不起「請結束」訊號 %s（錯誤碼 %s）：安裝程式只能等時間到再強制結束", name,
                        ctypes.get_last_error())
            return None
        closing = threading.Event()

        def wait() -> None:
            fired = False
            try:
                while not closing.is_set():
                    if fired:
                        closing.wait(0.5)
                    elif k.WaitForSingleObject(handle, 500) == WAIT_OBJECT_0:
                        fired = True
                        try:
                            on_stop()
                        except Exception:  # noqa: BLE001
                            log.exception("收到「請結束」之後收尾失敗")
            finally:
                k.CloseHandle(handle)

        thread = threading.Thread(target=wait, name="stop-signal", daemon=True)
        thread.start()

        def close() -> None:
            closing.set()
            thread.join(2.0)

        return close

    def request_stop(self, name: str) -> bool:
        k = self.api.kernel32
        handle = k.OpenEventW(EVENT_MODIFY_STATE, False, name)
        if not handle:
            return False
        try:
            return bool(k.SetEvent(handle))
        finally:
            k.CloseHandle(handle)

    def is_listening(self, name: str) -> bool:
        k = self.api.kernel32
        handle = k.OpenEventW(SYNCHRONIZE, False, name)
        if not handle:
            return False
        k.CloseHandle(handle)
        return True

    def _open_process(self, pid: int, exe: str, access: int):
        """開 ``pid``——只在它的執行檔就是 ``exe`` 時（pid 會被重用）；不是或不在了回 None。"""
        k, w = self.api.kernel32, self.api.w
        handle = k.OpenProcess(access | PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return None
        buf = ctypes.create_unicode_buffer(32768)
        size = w.DWORD(len(buf))
        if not k.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)) or not same_path(buf.value, exe):
            k.CloseHandle(handle)
            return None
        return handle

    def process_alive(self, pid: int, exe: str) -> bool:
        k = self.api.kernel32
        handle = self._open_process(pid, exe, SYNCHRONIZE)
        if not handle:
            return False
        try:
            return k.WaitForSingleObject(handle, 0) == WAIT_TIMEOUT
        finally:
            k.CloseHandle(handle)

    def kill_process(self, pid: int, exe: str) -> bool:
        k = self.api.kernel32
        handle = self._open_process(pid, exe, PROCESS_TERMINATE | SYNCHRONIZE)
        if not handle:
            return False
        try:
            if not k.TerminateProcess(handle, 1):
                return False
            return k.WaitForSingleObject(handle, 5000) == WAIT_OBJECT_0
        finally:
            k.CloseHandle(handle)
