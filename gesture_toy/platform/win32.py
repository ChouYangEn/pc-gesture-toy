"""Windows 平台：SendInput 送快捷鍵、os.startfile 開東西、找／聚焦／最小化啟動器視窗、全域快捷鍵。

v0.4.0（P3）：前景視窗（``last_foreground``、``restore_foreground``、``show_without_focus``）、系統管理員的視窗
（``elevated_at``：權限等級，UIPI）、全螢幕（``SHQueryUserNotificationState``）、安全桌面（``OpenInputDesktop``）、
鎖定／睡眠的通知（``WTSRegisterSessionNotification``、``WM_POWERBROADCAST``，在 :class:`MessageWindow` 自己的執行緒上）、
虛擬桌面有幾個。字串一律走 ``…W``（路徑、標題可能有中文；契約 1.2）。這些的邏輯用假的 DLL 測（tests/test_win32.py）。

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
import queue
import subprocess
import threading
import time
from ctypes import POINTER, Structure, Union, c_int32, c_size_t, c_uint16, c_uint32, sizeof
from typing import Callable, Sequence

from . import browsers
from . import keys as keymod
from .base import Foreground, Platform, PlatformError, run_subprocess, same_path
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

# ---- v0.4.0（P3）：前景視窗、系統管理員（UIPI）、全螢幕、安全桌面、工作階段、自己的小視窗 ----
GA_ROOT = 2
GW_HWNDNEXT = 2
WS_POPUP = 0x80000000
WS_EX_TOPMOST = 0x00000008
WS_EX_TRANSPARENT = 0x00000020
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
SWP_SHOWWINDOW = 0x0040
ASFW_ANY = 0xFFFFFFFF            # AllowSetForegroundWindow：任何行程（我們開的網址、檔案的那個程式）都可以搶前景
TOKEN_QUERY = 0x0008
TOKEN_INTEGRITY_LEVEL = 25       # TOKEN_INFORMATION_CLASS 的 TokenIntegrityLevel
# 權限等級（mandatory integrity level 的 RID）：UIPI 不讓低的送輸入給高的
INTEGRITY_LOW, INTEGRITY_MEDIUM, INTEGRITY_HIGH, INTEGRITY_SYSTEM = 0x1000, 0x2000, 0x3000, 0x4000
# SHQueryUserNotificationState
QUNS_NOT_PRESENT = 1             # 螢幕保護、鎖定、切換使用者
QUNS_BUSY = 2                    # 一般的全螢幕視窗（影片、F11 的瀏覽器）
QUNS_RUNNING_D3D_FULL_SCREEN = 3  # 獨佔全螢幕的 Direct3D（遊戲）
QUNS_PRESENTATION_MODE = 4       # 簡報模式
QUNS_ACCEPTS_NOTIFICATIONS = 5
QUNS_QUIET_TIME = 6
QUNS_APP = 7                     # Windows 市集的 app 在跑（要再看前景視窗是不是蓋滿螢幕）
DESKTOP_READOBJECTS = 0x0001
UOI_NAME = 2
ERROR_ACCESS_DENIED = 5
MONITOR_DEFAULTTONEAREST = 2
SHELL_CLASSES = frozenset({"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"})  # 桌面、工作列：蓋滿螢幕也不是全螢幕
# 工作階段（listen_session）
WM_WTSSESSION_CHANGE = 0x02B1
WTS_SESSION_LOCK = 0x7
WTS_SESSION_UNLOCK = 0x8
NOTIFY_FOR_THIS_SESSION = 0
WM_POWERBROADCAST = 0x0218
PBT_APMSUSPEND = 0x4
PBT_APMRESUMESUSPEND = 0x7
PBT_APMRESUMEAUTOMATIC = 0x12
LEVEL_TTL = 5.0                  # 一個行程的權限等級記幾秒（pid 會被重用，所以不永久記）


class RECT32(Structure):
    """固定寬度的 RECT（``wintypes.RECT`` 在 Linux 上是 8 bytes 的 long，量到的大小跟 Windows 對不上）。"""
    _fields_ = [("left", c_int32), ("top", c_int32), ("right", c_int32), ("bottom", c_int32)]


class MONITORINFO(Structure):
    _fields_ = [("cbSize", c_uint32), ("rcMonitor", RECT32), ("rcWork", RECT32), ("dwFlags", c_uint32)]


class WNDCLASSEXW(Structure):
    """自己的小視窗（工作階段的通知、游標旁的光圈）。WNDPROC 放成指標，Windows 上用 ``ctypes.cast`` 填。"""
    _fields_ = [
        ("cbSize", c_uint32), ("style", c_uint32), ("lpfnWndProc", ctypes.c_void_p),
        ("cbClsExtra", c_int32), ("cbWndExtra", c_int32), ("hInstance", ctypes.c_void_p),
        ("hIcon", ctypes.c_void_p), ("hCursor", ctypes.c_void_p), ("hbrBackground", ctypes.c_void_p),
        ("lpszMenuName", ctypes.c_wchar_p), ("lpszClassName", ctypes.c_wchar_p), ("hIconSm", ctypes.c_void_p),
    ]


def session_kind(msg: int, wparam: int) -> str | None:
    """視窗收到的訊息 → ``listen_session`` 的 callback 收到的（:data:`base.SESSION_EVENTS`）；不相干的回 None。

    只認鎖定／解鎖（切換使用者時 Windows 也是先鎖定）與睡眠／喚醒；喚醒有兩種（自動、使用者）都算 ``resume``，
    重複的由收的人當成同一件事（``system.py`` 的狀態是冪等的）。"""
    if msg == WM_WTSSESSION_CHANGE:
        return {WTS_SESSION_LOCK: "lock", WTS_SESSION_UNLOCK: "unlock"}.get(int(wparam))
    if msg == WM_POWERBROADCAST:
        return {PBT_APMSUSPEND: "sleep", PBT_APMRESUMESUSPEND: "resume", PBT_APMRESUMEAUTOMATIC: "resume"}.get(int(wparam))
    return None


def fullscreen_from_quns(state: int | None) -> str | None:
    """``SHQueryUserNotificationState`` → ``none``｜``video``｜``game``；None＝這個值說不準，要看前景視窗蓋不蓋滿螢幕。

    「遊戲」只認**獨佔全螢幕的 Direct3D**（v040-experience.md 4.10）；無邊框視窗的遊戲 Windows 回報成一般的全螢幕，
    這裡分不出來，當成「影片」（手勢照常）——要在 Windows 上驗。"""
    if state == QUNS_RUNNING_D3D_FULL_SCREEN:
        return "game"
    if state in (QUNS_BUSY, QUNS_PRESENTATION_MODE):
        return "video"
    if state in (QUNS_NOT_PRESENT, QUNS_ACCEPTS_NOTIFICATIONS, QUNS_QUIET_TIME):
        return "none"
    return None


def integrity_from_label(buf) -> int | None:
    """``GetTokenInformation(TokenIntegrityLevel)`` 填好的緩衝區 → 權限等級的 RID（``INTEGRITY_*``）。

    TOKEN_MANDATORY_LABEL＝{ PSID Sid; DWORD Attributes }，SID 本身也在同一塊緩衝區裡：只讀**這塊緩衝區之內**的位元組
    （指標指到外面＝讀不到，回 None），不呼叫 GetSidSubAuthority（不碰任意的指標）。SID＝版本(1)、幾個子授權(1)、
    授權(6)、子授權 4 bytes 一個；最後一個就是等級。"""
    size = ctypes.sizeof(buf)
    base = ctypes.addressof(buf)
    if size < ctypes.sizeof(ctypes.c_void_p):
        return None
    sid = ctypes.c_void_p.from_buffer(buf).value
    if not sid or not base <= sid < base + size - 8:
        return None
    raw = bytes(memoryview(buf).cast("B"))
    off = sid - base
    count = raw[off + 1]
    end = off + 8 + 4 * count
    if count == 0 or end > size:
        return None
    return int.from_bytes(raw[end - 4:end], "little")


def last_error() -> int:
    """``GetLastError``（``use_last_error=True`` 的那一份）；Linux 上沒有 ``ctypes.get_last_error``＝0（測試用假的 DLL）。"""
    fn = getattr(ctypes, "get_last_error", None)
    return fn() if fn else 0


def desktops_from_ids(blob) -> int | None:
    """``VirtualDesktopIDs``（每個虛擬桌面一個 16 bytes 的 GUID）→ 有幾個；不是這個形狀＝不知道。"""
    if not isinstance(blob, (bytes, bytearray)) or not blob or len(blob) % 16:
        return None
    return len(blob) // 16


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
        self._p3(u, k, w)

    def _p3(self, u, k, w) -> None:
        """v0.4.0（P3）：前景視窗、權限等級、全螢幕、安全桌面、工作階段的通知、自己的小視窗。
        字串一律 ``…W``（路徑、標題可能有中文；契約 1.2）。少了哪個 DLL（不該發生）＝那一項回「不知道」。"""
        LRESULT = ctypes.c_ssize_t
        self.WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
        u.GetAncestor.argtypes = (w.HWND, w.UINT)
        u.GetAncestor.restype = w.HWND
        u.WindowFromPoint.argtypes = (w.POINT,)
        u.WindowFromPoint.restype = w.HWND
        u.GetWindow.argtypes = (w.HWND, w.UINT)
        u.GetWindow.restype = w.HWND
        u.IsWindow.argtypes = (w.HWND,)
        u.IsWindow.restype = w.BOOL
        u.GetClassNameW.argtypes = (w.HWND, w.LPWSTR, ctypes.c_int)
        u.GetClassNameW.restype = ctypes.c_int
        u.MonitorFromWindow.argtypes = (w.HWND, w.DWORD)
        u.MonitorFromWindow.restype = w.HMONITOR
        u.GetMonitorInfoW.argtypes = (w.HMONITOR, POINTER(MONITORINFO))
        u.GetMonitorInfoW.restype = w.BOOL
        u.AllowSetForegroundWindow.argtypes = (w.DWORD,)
        u.AllowSetForegroundWindow.restype = w.BOOL
        u.OpenInputDesktop.argtypes = (w.DWORD, w.BOOL, w.DWORD)
        u.OpenInputDesktop.restype = w.HANDLE
        u.CloseDesktop.argtypes = (w.HANDLE,)
        u.CloseDesktop.restype = w.BOOL
        u.GetUserObjectInformationW.argtypes = (w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD, POINTER(w.DWORD))
        u.GetUserObjectInformationW.restype = w.BOOL
        u.RegisterClassExW.argtypes = (POINTER(WNDCLASSEXW),)
        u.RegisterClassExW.restype = w.ATOM
        u.UnregisterClassW.argtypes = (w.LPCWSTR, w.HINSTANCE)
        u.UnregisterClassW.restype = w.BOOL
        u.CreateWindowExW.argtypes = (w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int,
                                      ctypes.c_int, ctypes.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID)
        u.CreateWindowExW.restype = w.HWND
        u.DestroyWindow.argtypes = (w.HWND,)
        u.DestroyWindow.restype = w.BOOL
        u.DefWindowProcW.argtypes = (w.HWND, w.UINT, w.WPARAM, w.LPARAM)
        u.DefWindowProcW.restype = LRESULT
        u.EnumChildWindows.argtypes = (w.HWND, self.WNDENUMPROC, w.LPARAM)
        u.EnumChildWindows.restype = w.BOOL
        u.TranslateMessage.argtypes = (POINTER(w.MSG),)
        u.TranslateMessage.restype = w.BOOL
        u.DispatchMessageW.argtypes = (POINTER(w.MSG),)
        u.DispatchMessageW.restype = LRESULT
        k.GetModuleHandleW.argtypes = (w.LPCWSTR,)
        k.GetModuleHandleW.restype = w.HMODULE
        k.GetCurrentProcess.argtypes = ()
        k.GetCurrentProcess.restype = w.HANDLE
        self.advapi32 = self.shell32 = self.wtsapi32 = None
        try:
            a = ctypes.WinDLL("advapi32", use_last_error=True)
            a.OpenProcessToken.argtypes = (w.HANDLE, w.DWORD, POINTER(w.HANDLE))
            a.OpenProcessToken.restype = w.BOOL
            a.GetTokenInformation.argtypes = (w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD, POINTER(w.DWORD))
            a.GetTokenInformation.restype = w.BOOL
            self.advapi32 = a
        except OSError:
            log.warning("讀不到 advapi32：系統管理員的視窗偵測不了")
        try:
            s = ctypes.WinDLL("shell32", use_last_error=True)
            s.SHQueryUserNotificationState.argtypes = (POINTER(ctypes.c_int),)
            s.SHQueryUserNotificationState.restype = ctypes.c_long
            self.shell32 = s
        except (OSError, AttributeError):
            log.warning("讀不到 SHQueryUserNotificationState：全螢幕只看前景視窗的大小")
        try:
            t = ctypes.WinDLL("wtsapi32", use_last_error=True)
            t.WTSRegisterSessionNotification.argtypes = (w.HWND, w.DWORD)
            t.WTSRegisterSessionNotification.restype = w.BOOL
            t.WTSUnRegisterSessionNotification.argtypes = (w.HWND,)
            t.WTSUnRegisterSessionNotification.restype = w.BOOL
            self.wtsapi32 = t
        except (OSError, AttributeError):
            log.warning("讀不到 wtsapi32：鎖定、解鎖的通知收不到（睡眠、喚醒照樣收得到）")


def _optional(dll, name: str, restype, argtypes):
    try:
        fn = getattr(dll, name)
    except AttributeError:
        return None
    fn.restype = restype
    fn.argtypes = argtypes
    return fn


class MessageWindow:
    """一條自己的執行緒＋一個自己的小視窗＋訊息迴圈（工作階段的通知、游標旁的光圈）。

    視窗在這條執行緒建、在這條執行緒拆（Win32 的規矩）。不顯示的最上層視窗（不是 message-only：
    ``WM_POWERBROADCAST`` 只送給最上層視窗）。

    - ``handle(hwnd, msg, wparam, lparam)``：自己處理的訊息回傳結果；回 None＝交給 ``DefWindowProcW``。
    - ``on_thread(msg, wparam, lparam)``：別的執行緒用 :meth:`post` 送來的（光圈用它叫醒畫圖）。
    - ``setup(hwnd)``／``teardown(hwnd)``：視窗建好之後、拆之前（在這條執行緒上）。
    - ``dpi_aware``：這條執行緒（與它建的視窗）用每個螢幕各自的 DPI，座標一律是實體像素。
    """

    def __init__(self, api, name: str, *, ex_style: int = WS_EX_TOOLWINDOW, style: int = WS_POPUP,
                 handle: Callable | None = None, on_thread: Callable | None = None,
                 setup: Callable | None = None, teardown: Callable | None = None, dpi_aware: bool = False) -> None:
        self.api = api
        self.name = name
        self.ex_style, self.style = ex_style, style
        self.handle, self.on_thread, self.setup, self.teardown = handle, on_thread, setup, teardown
        self.dpi_aware = dpi_aware
        self.hwnd = 0
        self.tid = 0
        self.error = ""
        self._ready = threading.Event()
        self._closing = threading.Event()
        self._thread: threading.Thread | None = None
        self._proc = None  # WNDPROC 一定要留著參照，不然被回收後 Windows 叫到的是空的

    def start(self, timeout: float = 2.0) -> bool:
        self._thread = threading.Thread(target=self._run, name=f"win32-{self.name}", daemon=True)
        self._thread.start()
        self._ready.wait(timeout)
        return bool(self.hwnd)

    def post(self, msg: int, wparam: int = 0, lparam: int = 0) -> bool:
        """從別的執行緒叫它（不會等）。"""
        return bool(self.tid) and bool(self.api.user32.PostThreadMessageW(self.tid, msg, wparam, lparam))

    def close(self, timeout: float = 2.0) -> None:
        self._closing.set()  # 還在建視窗的話：建好就直接拆，不進訊息迴圈
        if self.tid:
            self.api.user32.PostThreadMessageW(self.tid, WM_QUIT, 0, 0)
        t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(timeout)

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if self.handle is not None:
            try:
                got = self.handle(hwnd, msg, wparam, lparam)
            except Exception:  # noqa: BLE001 — 例外不能穿過 Windows 的回呼
                log.exception("視窗 %s 處理訊息 0x%04x 失敗", self.name, msg)
                got = None
            if got is not None:
                return got
        return self.api.user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _run(self) -> None:
        api, u, k, w = self.api, self.api.user32, self.api.kernel32, self.api.w
        cls = f"GestureToy.{self.name}.{id(self):x}"
        hinst = k.GetModuleHandleW(None)
        registered = False
        try:
            if self.dpi_aware and getattr(api, "set_thread_dpi_context", None):
                api.set_thread_dpi_context(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)  # 這條執行緒一直用它
            self._proc = api.WNDPROC(self._wndproc)
            wc = WNDCLASSEXW()
            wc.cbSize = sizeof(WNDCLASSEXW)
            wc.lpfnWndProc = ctypes.cast(self._proc, ctypes.c_void_p)
            wc.hInstance = hinst
            wc.lpszClassName = cls
            if not u.RegisterClassExW(ctypes.byref(wc)):
                self.error = f"RegisterClassExW 失敗（錯誤碼 {last_error()}）"
                return
            registered = True
            self.hwnd = u.CreateWindowExW(self.ex_style, cls, "GestureToy " + self.name, self.style,
                                          0, 0, 0, 0, None, None, hinst, None) or 0
            if not self.hwnd:
                self.error = f"CreateWindowExW 失敗（錯誤碼 {last_error()}）"
                return
            # 視窗建好了＝這條執行緒的訊息佇列也在了：從這一刻起 post 才送得到
            self.tid = k.GetCurrentThreadId()
            if self.setup is not None:
                self.setup(self.hwnd)
            self._ready.set()
            msg = w.MSG()
            while not self._closing.is_set() and u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if not msg.hWnd and self.on_thread is not None:
                    try:
                        self.on_thread(msg.message, msg.wParam, msg.lParam)
                    except Exception:  # noqa: BLE001 — 這條執行緒不能死
                        log.exception("視窗 %s 處理叫醒失敗", self.name)
                    continue
                u.TranslateMessage(ctypes.byref(msg))
                u.DispatchMessageW(ctypes.byref(msg))
        except Exception as exc:  # noqa: BLE001
            self.error = str(exc)
            log.exception("視窗 %s 的執行緒出錯", self.name)
        finally:
            self._ready.set()
            hwnd, self.hwnd = self.hwnd, 0
            self.tid = 0
            try:
                if hwnd and self.teardown is not None:
                    self.teardown(hwnd)
            except Exception:  # noqa: BLE001
                log.exception("視窗 %s 收尾失敗", self.name)
            if hwnd:
                u.DestroyWindow(hwnd)
            if registered:
                u.UnregisterClassW(cls, hinst)
            if self.error:
                log.warning("視窗 %s 開不起來：%s", self.name, self.error)


class WindowsPlatform(Platform):
    name = "windows"
    dry_run = False
    supports_windows = True

    def __init__(self) -> None:
        if os.name != "nt":
            raise PlatformError("WindowsPlatform 只能在 Windows 上用")
        self.api = _Win32Api()
        self._init_system()

    def _init_system(self) -> None:
        """v0.4.0（P3）只放在記憶體裡的東西：最後一個不是我們的前景視窗、行程的權限等級（記幾秒）。不寫檔、不進 log。"""
        self._last_fg = None
        self._levels: dict[int, tuple[float, int | None]] = {}
        self._own_level: int | None = None
        self._levels_lock = threading.Lock()

    # ---- 鍵盤 ----
    def _send(self, events: Sequence[tuple[int, int]]) -> None:
        u = self.api.user32
        arr = make_inputs(events, scan=lambda vk: u.MapVirtualKeyW(vk, 0))
        sent = u.SendInput(len(arr), arr, sizeof(INPUT))
        if sent != len(arr):
            err = last_error()
            raise PlatformError(
                f"SendInput 只送出 {sent}/{len(arr)} 個事件（錯誤碼 {err}）。"
                "前景是系統管理員權限的視窗時會被 UIPI 擋下。"
            )

    def send_hotkey(self, keys: Sequence[str]) -> None:
        self._send(key_events(keys))

    # ---- 開東西 ----
    def open_url(self, url: str, *, browser: str = "default", profile: str = "", private: bool = False) -> None:
        self._let_it_come_forward()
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
        self._let_it_come_forward()
        try:
            os.startfile(path)  # type: ignore[attr-defined]
        except OSError as exc:
            raise PlatformError(f"開不了：{exc}") from exc

    def _let_it_come_forward(self) -> None:
        """開網址、檔案之前：讓接手的那個程式可以搶前景（v040-experience.md 3.3：開了什麼，焦點就在那個新視窗）。

        瀏覽器常常是「已經開著的那一份」接手，不是我們開的行程，Windows 的前景鎖會讓它只在工作列閃。
        我們自己在前景時（用快捷鍵叫出、點了啟動器）才有這個權利可以給；不在前景時這一下什麼都不做。"""
        try:
            self.api.user32.AllowSetForegroundWindow(ASFW_ANY)
        except Exception:  # noqa: BLE001 — 給不了只是焦點留在原地，不能擋住開東西
            log.debug("AllowSetForegroundWindow 失敗", exc_info=True)

    # ---- 視窗 ----
    def find_window(self, title: str, visible: bool = True) -> int | None:
        """標題是 ``title``（或「``title`` - …」）的最上層視窗。``visible=False`` 連藏起來的也找（系統匣模式收起來的外殼）。"""
        u = self.api.user32
        found: list[int] = []

        def visit(hwnd, _lparam):
            if visible and not u.IsWindowVisible(hwnd):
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
        if not self._force_foreground(hwnd):
            log.warning("視窗找到了但搶不到前景（Windows 的前景鎖）；它會在工作列閃爍")
        return True

    def _force_foreground(self, hwnd: int) -> bool:
        """把 ``hwnd`` 叫到前景（啟動器自己、還焦點給原本的視窗）；真的到前景了回 True。"""
        u = self.api.user32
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
        return u.GetForegroundWindow() == hwnd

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
            raise PlatformError(f"SystemParametersInfo 失敗（錯誤碼 {last_error()}）")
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

    # ---- v0.4.0（P3）：前景視窗、系統管理員（UIPI）、全螢幕、安全桌面、工作階段 ----
    # 標題、路徑是隱私：只在被問的時候讀、只放在記憶體（_last_fg），不寫 log、不寫檔（docs/security.md「P3」）。

    def _window_pid(self, hwnd) -> int:
        pid = self.api.w.DWORD(0)
        self.api.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return int(pid.value or 0)

    def _window_text(self, hwnd) -> str:
        u = self.api.user32
        n = u.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(hwnd, buf, n + 1)
        return buf.value

    def _class_name(self, hwnd) -> str:
        buf = ctypes.create_unicode_buffer(256)
        self.api.user32.GetClassNameW(hwnd, buf, 256)
        return buf.value

    def _token_level(self, process) -> int | None:
        """行程 handle → 權限等級（``INTEGRITY_*``）；讀不到回 None。"""
        a, k, w = self.api.advapi32, self.api.kernel32, self.api.w
        if a is None:
            return None
        token = w.HANDLE()
        if not a.OpenProcessToken(process, TOKEN_QUERY, ctypes.byref(token)):
            return None
        try:
            need = w.DWORD(0)
            buf = ctypes.create_string_buffer(64)  # TOKEN_MANDATORY_LABEL＋一個 SID：64 位元上 28 bytes
            if not a.GetTokenInformation(token, TOKEN_INTEGRITY_LEVEL, buf, sizeof(buf), ctypes.byref(need)):
                if not 64 < need.value <= 4096:
                    return None
                buf = ctypes.create_string_buffer(need.value)
                if not a.GetTokenInformation(token, TOKEN_INTEGRITY_LEVEL, buf, sizeof(buf), ctypes.byref(need)):
                    return None
            return integrity_from_label(buf)
        finally:
            k.CloseHandle(token)

    def _process(self, pid: int) -> tuple[str, int | None]:
        """（執行檔的完整路徑, 權限等級）；打不開＝("", None)。只開「查有限資訊」的權利，不碰那個程式。"""
        k, w = self.api.kernel32, self.api.w
        handle = k.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return "", None
        try:
            buf = ctypes.create_unicode_buffer(32768)
            size = w.DWORD(len(buf))
            path = buf.value if k.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)) else ""
            return path, self._token_level(handle)
        finally:
            k.CloseHandle(handle)

    def _my_level(self) -> int | None:
        if self._own_level is None:
            self._own_level = self._token_level(self.api.kernel32.GetCurrentProcess())  # 假的 handle，不用關
        return self._own_level

    def _level_of(self, pid: int) -> int | None:
        """``pid`` 的權限等級，記 :data:`LEVEL_TTL` 秒（空中滑鼠每次按下前都會問；pid 會被重用，所以不永久記）。"""
        now = time.monotonic()
        with self._levels_lock:
            got = self._levels.get(pid)
            if got is not None and got[0] > now:
                return got[1]
        _path, level = self._process(pid)
        with self._levels_lock:
            if len(self._levels) > 64:
                self._levels.clear()
            self._levels[pid] = (now + LEVEL_TTL, level)
        return level

    def _higher_than_me(self, pid: int, level: int | None) -> bool | None:
        """UIPI：權限比 GestureToy 高的視窗收不到我們送的鍵與滑鼠，而且 SendInput 不會說（研究 4.10 第 7 條）。
        打不開、讀不到它的權限＝當成較高；連自己的都讀不到＝不知道（None）。"""
        if pid == os.getpid():
            return False
        mine = self._my_level()
        if mine is None:
            return None
        if level is None:
            return True
        return level > mine

    def _uwp_inner_pid(self, frame, frame_pid: int) -> int:
        """市集 app 的外框（ApplicationFrameHost.exe）：真的程式是裡面不同行程的子視窗。找不到回 0。"""
        u = self.api.user32
        found: list[int] = []

        def visit(child, _lparam):
            pid = self._window_pid(child)
            if pid and pid != frame_pid:
                found.append(pid)
                return False
            return True

        u.EnumChildWindows(frame, self.api.WNDENUMPROC(visit), 0)
        return found[0] if found else 0

    def _describe(self, hwnd, pid: int) -> Foreground:
        path, level = self._process(pid)
        exe = os.path.basename(path).lower() if path else ""
        if exe == "applicationframehost.exe":
            inner = self._uwp_inner_pid(hwnd, pid)
            if inner:
                pid = inner
                path, level = self._process(inner)
                exe = os.path.basename(path).lower() if path else ""
        return Foreground(exe, self._window_text(hwnd), path, self._higher_than_me(pid, level), int(hwnd))

    def last_foreground(self) -> Foreground | None:
        """現在的前景視窗；是 GestureToy 自己的（外殼的視窗在這個行程裡）就回最後一個不是我們的。"""
        u = self.api.user32
        hwnd = u.GetForegroundWindow()
        if hwnd:
            pid = self._window_pid(hwnd)
            if pid and pid != os.getpid():
                fg = self._describe(hwnd, pid)
                self._last_fg = fg
                return fg
        last = self._last_fg
        if last is not None and u.IsWindow(last.handle):
            return last
        return None

    def restore_foreground(self, fg: Foreground) -> bool:
        """把原本的視窗叫回前景（送快捷鍵給它之前；3.3）。handle 已經不在、或換成別的程式的視窗＝不叫，回 False。"""
        u = self.api.user32
        hwnd = int(fg.handle or 0)
        if not hwnd or not u.IsWindow(hwnd):
            return False
        pid = self._window_pid(hwnd)
        if not pid or pid == os.getpid():
            return False
        if fg.exe and self._describe(hwnd, pid).exe != fg.exe:
            return False
        if u.IsIconic(hwnd):
            u.ShowWindow(hwnd, SW_RESTORE)
        return self._force_foreground(hwnd)

    def show_without_focus(self, title: str) -> bool:
        """顯示（藏起來、縮到工作列的也叫回來）、放到最上層，**不**搶焦點：手勢、滑鼠碰邊叫出時（3.3）。"""
        hwnd = self.find_window(title, visible=False)
        if hwnd is None:
            return False
        u = self.api.user32
        with self._per_monitor_dpi():
            u.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
            u.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                           SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)
        return bool(u.IsWindowVisible(hwnd))

    def _click_through(self, hwnd) -> bool:
        """分層＋穿透的視窗（游標旁的光圈）：點擊會穿過它，要看它下面那一個。"""
        get = self.api.get_window_long
        if not get:
            return False
        both = WS_EX_LAYERED | WS_EX_TRANSPARENT
        return (int(get(hwnd, GWL_EXSTYLE)) & both) == both

    def _next_below(self, hwnd, x: int, y: int):
        u, w = self.api.user32, self.api.w
        h = u.GetWindow(hwnd, GW_HWNDNEXT)
        for _ in range(1024):
            if not h:
                return None
            if u.IsWindowVisible(h):
                r = w.RECT()
                if u.GetWindowRect(h, ctypes.byref(r)) and r.left <= x < r.right and r.top <= y < r.bottom:
                    return h
            h = u.GetWindow(h, GW_HWNDNEXT)
        return None

    def elevated_at(self, x: int, y: int) -> bool | None:
        """實體像素 (x, y) 底下的視窗權限比我們高嗎（空中滑鼠按下前問；研究 4.10 第 7 條）。不知道回 None。"""
        u, w = self.api.user32, self.api.w
        x, y = int(x), int(y)
        with self._per_monitor_dpi():
            hwnd = u.WindowFromPoint(w.POINT(x, y))
            if not hwnd:
                return None
            root = u.GetAncestor(hwnd, GA_ROOT) or hwnd
            for _ in range(32):
                if not self._click_through(root):
                    break
                root = self._next_below(root, x, y)
                if not root:
                    return None
        pid = self._window_pid(root)
        if not pid:
            return None
        if pid == os.getpid():
            return False
        return self._higher_than_me(pid, self._level_of(pid))

    def _fills_its_monitor(self) -> str:
        """前景視窗蓋滿它所在的整個螢幕（連工作列）＝一般的全螢幕；桌面、工作列、我們自己的不算。"""
        u, w = self.api.user32, self.api.w
        hwnd = u.GetForegroundWindow()
        if not hwnd or self._window_pid(hwnd) == os.getpid() or self._class_name(hwnd) in SHELL_CLASSES:
            return "none"
        with self._per_monitor_dpi():
            r = w.RECT()
            if not u.GetWindowRect(hwnd, ctypes.byref(r)):
                return "none"
            mon = u.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
            info = MONITORINFO()
            info.cbSize = sizeof(MONITORINFO)
            if not mon or not u.GetMonitorInfoW(mon, ctypes.byref(info)):
                return "none"
        m = info.rcMonitor
        full = r.left <= m.left and r.top <= m.top and r.right >= m.right and r.bottom >= m.bottom
        return "video" if full else "none"

    def fullscreen_state(self) -> str | None:
        sh = self.api.shell32
        quns = None
        if sh is not None:
            state = ctypes.c_int(0)
            if sh.SHQueryUserNotificationState(ctypes.byref(state)) == 0:
                quns = state.value
        kind = fullscreen_from_quns(quns)
        if kind is not None:
            return kind
        try:
            return self._fills_its_monitor()
        except Exception:  # noqa: BLE001 — 讀不到就是不知道
            log.debug("前景視窗的大小讀不到", exc_info=True)
            return None

    def secure_desktop(self) -> bool | None:
        """輸入的桌面不是 ``Default``＝安全桌面（UAC 的確認、Ctrl+Alt+Del、鎖定畫面）：送不進去，空中滑鼠要暫停。"""
        u, w = self.api.user32, self.api.w
        desk = u.OpenInputDesktop(0, False, DESKTOP_READOBJECTS)
        if not desk:
            # 安全桌面（Winlogon）連開都不讓開；其他錯誤＝不知道
            return True if last_error() in (ERROR_ACCESS_DENIED, 0) else None
        try:
            buf = ctypes.create_unicode_buffer(256)
            need = w.DWORD(0)
            if not u.GetUserObjectInformationW(desk, UOI_NAME, buf, ctypes.sizeof(buf), ctypes.byref(need)):
                return None
            return buf.value.lower() != "default"
        finally:
            u.CloseDesktop(desk)

    def listen_session(self, callback: Callable[[str], None]) -> Callable[[], None] | None:
        """鎖定／解鎖（``WTSRegisterSessionNotification``）、睡眠／喚醒（``WM_POWERBROADCAST``）。

        一個不顯示的小視窗收通知；callback 在**另一條**執行緒、照順序叫（關鏡頭要等鏡頭放開，不能卡住視窗的訊息）。"""
        api = self.api
        events: queue.Queue = queue.Queue()

        def deliver() -> None:
            while True:
                kind = events.get()
                if kind is None:
                    return
                try:
                    callback(kind)
                except Exception:  # noqa: BLE001 — 這條執行緒不能死
                    log.exception("工作階段的通知（%s）處理失敗", kind)

        def handle(hwnd, msg, wparam, lparam):
            kind = session_kind(msg, wparam)
            if kind is not None:
                events.put(kind)
            return 1 if msg == WM_POWERBROADCAST else None

        def setup(hwnd) -> None:
            t = api.wtsapi32
            if t is None or not t.WTSRegisterSessionNotification(hwnd, NOTIFY_FOR_THIS_SESSION):
                log.warning("收不到鎖定、解鎖的通知（錯誤碼 %s）：鎖定時鏡頭不會自己關", last_error())

        def teardown(hwnd) -> None:
            if api.wtsapi32 is not None:
                api.wtsapi32.WTSUnRegisterSessionNotification(hwnd)

        win = MessageWindow(api, "session", handle=handle, setup=setup, teardown=teardown)
        if not win.start():
            log.warning("工作階段的通知收不到：%s", win.error or "視窗建不起來")
            return None
        threading.Thread(target=deliver, name="session-events", daemon=True).start()

        def stop() -> None:
            win.close()
            events.put(None)

        return stop

    def desktop_count(self) -> int | None:
        """有幾個虛擬桌面：Windows 沒有公開的 API，讀 Explorer 記在登錄的清單（每個桌面一個 GUID）。讀不到＝不知道。"""
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Explorer\VirtualDesktops") as key:
                blob, _kind = winreg.QueryValueEx(key, "VirtualDesktopIDs")
        except (ImportError, OSError):
            return None
        return desktops_from_ids(blob)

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
