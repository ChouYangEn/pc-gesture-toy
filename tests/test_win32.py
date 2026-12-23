"""Windows 層裡能在 Linux 上驗的部分：結構大小、按鍵序列、快捷鍵解析；v0.4.0（P3）用假的 user32／kernel32／advapi32／
shell32／wtsapi32 驗前景視窗、權限等級、全螢幕、安全桌面、工作階段的通知與光圈的視窗。真的 SendInput、真的視窗只能在 Windows 上試。"""

from __future__ import annotations

import ctypes
import os
import queue
import threading
import time
from ctypes import wintypes
from types import SimpleNamespace

import pytest

from gesture_toy.platform import keys as keymod
from gesture_toy.platform import win32
from gesture_toy.platform.base import Foreground, PlatformError


def test_input_struct_matches_windows_layout():
    # 64 位元 Windows：sizeof(INPUT) == 40；32 位元：28。SendInput 的 cbSize 錯了會整批不送
    expected = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
    assert ctypes.sizeof(win32.INPUT) == expected
    assert ctypes.sizeof(win32.KEYBDINPUT) == (24 if expected == 40 else 16)


def test_key_events_press_in_order_release_in_reverse():
    ev = win32.key_events(["ctrl", "win", "right"])
    E, U = win32.KEYEVENTF_EXTENDEDKEY, win32.KEYEVENTF_KEYUP
    assert ev == [
        (0x11, 0), (0x5B, E), (0x27, E),
        (0x27, E | U), (0x5B, E | U), (0x11, U),
    ]


def test_media_keys_are_extended():
    (vk, flags), _ = win32.key_events(["playpause"])
    assert vk == 0xB3 and flags & win32.KEYEVENTF_EXTENDEDKEY


def test_make_inputs_fills_keyboard_inputs():
    arr = win32.make_inputs(win32.key_events(["alt", "tab"]), scan=lambda vk: vk + 1)
    assert len(arr) == 4
    assert all(i.type == win32.INPUT_KEYBOARD for i in arr)
    assert arr[0].ki.wVk == 0x12 and arr[0].ki.wScan == 0x13
    assert arr[3].ki.dwFlags & win32.KEYEVENTF_KEYUP


def test_unknown_or_empty_keys_raise():
    with pytest.raises(PlatformError):
        win32.key_events(["ctrl", "nope"])
    with pytest.raises(PlatformError):
        win32.key_events([])


def test_hotkey_modifiers():
    mods, vk = win32.hotkey_modifiers(["ctrl", "alt", "space"])
    assert mods == win32.MOD_CONTROL | win32.MOD_ALT and vk == 0x20
    with pytest.raises(PlatformError):
        win32.hotkey_modifiers(["ctrl", "alt"])
    with pytest.raises(PlatformError):
        win32.hotkey_modifiers(["ctrl", "a", "b"])


def test_key_table_aliases():
    assert keymod.lookup("Control").vk == keymod.lookup("ctrl").vk
    assert keymod.canonical("Windows") == "win"
    assert keymod.display("right") == "→"
    assert keymod.lookup("f12").vk == 0x7B


def test_default_browser_choice_means_no_app_window():
    assert win32.find_browser("default") is None


@pytest.mark.skipif(os.name == "nt", reason="在 Windows 上會真的建出來")
def test_windows_platform_refuses_to_start_elsewhere():
    with pytest.raises(PlatformError):
        win32.WindowsPlatform()


# ================================================================ v0.4.0（P3）：假的 user32／kernel32／advapi32／shell32／wtsapi32
# 真的 Win32 只能在 Windows 上試；這裡驗 win32.py 的邏輯：叫了哪些 API、參數、每個 handle 都關掉、執行緒會結束。


OWN = os.getpid()
NOTEPAD, ADMIN, SHELL, HALO, LAUNCHER, FRAME, UWP_CHILD = 101, 102, 103, 104, 105, 106, 107


def _label(level: int):
    """GetTokenInformation(TokenIntegrityLevel) 會填的樣子：{PSID, Attributes}＋SID 本身（同一塊緩衝區裡）。"""
    def fill(buf):
        base = ctypes.addressof(buf)
        sid = base + 16
        payload = (sid.to_bytes(ctypes.sizeof(ctypes.c_void_p), "little").ljust(8, b"\0") + (0x20).to_bytes(4, "little")
                   + b"\0" * 4 + bytes([1, 1, 0, 0, 0, 0, 0, 16]) + level.to_bytes(4, "little"))
        ctypes.memmove(base, payload, len(payload))
    return fill


def _h(h):
    """ctypes 的 handle 物件（真的 DLL 會照 argtypes 轉成整數）→ 整數。"""
    return getattr(h, "value", h)


class FakeKernel32:
    def __init__(self, procs: dict[int, tuple[str, int | None]]) -> None:
        self.procs = procs          # pid → (完整路徑, 權限等級；None＝讀不到 token)
        self.open: dict[int, int] = {}
        self.closed: list[int] = []
        self._next = 1000

    def GetCurrentThreadId(self):
        return threading.get_ident() & 0xFFFFFFFF

    def GetModuleHandleW(self, name):
        return 1

    def GetCurrentProcess(self):
        return -1

    def OpenProcess(self, access, inherit, pid):
        if pid not in self.procs:
            return None
        self._next += 1
        self.open[self._next] = pid
        return self._next

    def QueryFullProcessImageNameW(self, h, flags, buf, size):
        buf.value = self.procs[self.open[h]][0]
        return 1

    def CloseHandle(self, h):
        h = _h(h)
        self.closed.append(h)
        self.open.pop(h, None)
        return 1


class FakeAdvapi32:
    def __init__(self, k32: FakeKernel32, own: int = win32.INTEGRITY_MEDIUM) -> None:
        self.k32, self.own = k32, own
        self.tokens: dict[int, int | None] = {}

    def OpenProcessToken(self, h, access, ref):
        assert access == win32.TOKEN_QUERY  # 只讀、不改
        level = self.own if h == -1 else self.k32.procs[self.k32.open[h]][1]
        if level is None:
            return 0  # 讀不到（像是更高權限的行程）
        self.k32._next += 1
        self.k32.open[self.k32._next] = -2
        self.tokens[self.k32._next] = level
        ref._obj.value = self.k32._next
        return 1

    def GetTokenInformation(self, token, cls, buf, size, need):
        assert cls == win32.TOKEN_INTEGRITY_LEVEL and size >= 28
        _label(self.tokens[_h(token)])(buf)
        return 1


class FakeUser32:
    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.foreground = NOTEPAD
        self.can_take_foreground = True
        self.windows = {
            NOTEPAD: dict(pid=200, title="未命名 - 記事本", cls="Notepad", rect=(100, 100, 900, 700)),
            ADMIN: dict(pid=300, title="系統管理員：命令提示字元", cls="ConsoleWindowClass", rect=(0, 0, 800, 600)),
            SHELL: dict(pid=400, title="", cls="Progman", rect=(0, 0, 1920, 1080)),
            HALO: dict(pid=OWN, title="GestureToy halo", cls="GestureToy.halo", rect=(380, 380, 420, 420),
                       ex=win32.WS_EX_LAYERED | win32.WS_EX_TRANSPARENT | win32.WS_EX_TOPMOST),
            LAUNCHER: dict(pid=OWN, title="GestureToy", cls="WindowsForms", rect=(1480, 0, 1920, 1040), visible=False),
            FRAME: dict(pid=500, title="計算機", cls="ApplicationFrameWindow", rect=(10, 10, 300, 500)),
            UWP_CHILD: dict(pid=501, title="", cls="Windows.UI.Core.CoreWindow", rect=(10, 10, 300, 500)),
        }
        self.zorder = [HALO, NOTEPAD, ADMIN, SHELL]
        self.at_point = HALO
        self.desk = 77
        self.desk_name = "Default"
        self.messages: queue.Queue = queue.Queue()
        self.classes: dict[str, object] = {}
        self.api = None  # 建好之後由 _api() 接上（DispatchMessage 要叫回 WNDPROC）

    def _w(self, h):
        return self.windows.get(int(h or 0))

    # 前景、視窗的資料
    def GetForegroundWindow(self):
        return self.foreground

    def GetWindowThreadProcessId(self, h, ref):
        if ref is not None:
            ref._obj.value = self._w(h)["pid"] if self._w(h) else 0
        return 1

    def GetWindowTextLengthW(self, h):
        return len(self._w(h)["title"]) if self._w(h) else 0

    def GetWindowTextW(self, h, buf, n):
        buf.value = self._w(h)["title"][: n - 1]
        return len(buf.value)

    def GetClassNameW(self, h, buf, n):
        buf.value = self._w(h)["cls"]
        return len(buf.value)

    def IsWindow(self, h):
        return int(h or 0) in self.windows

    def IsWindowVisible(self, h):
        return self._w(h).get("visible", True)

    def IsIconic(self, h):
        return self._w(h).get("iconic", False)

    def EnumWindows(self, proc, lparam):
        for h in list(self.windows):
            if h != UWP_CHILD and not proc(h, lparam):
                break
        return 1

    def EnumChildWindows(self, parent, proc, lparam):
        if parent == FRAME:
            proc(UWP_CHILD, lparam)
        return 1

    def GetWindowRect(self, h, ref):
        r = ref._obj
        r.left, r.top, r.right, r.bottom = self._w(h)["rect"]
        return 1

    def WindowFromPoint(self, pt):
        self.calls.append(("WindowFromPoint", pt.x, pt.y))
        return self.at_point

    def GetAncestor(self, h, flags):
        assert flags == win32.GA_ROOT
        return h

    def GetWindow(self, h, cmd):
        assert cmd == win32.GW_HWNDNEXT
        i = self.zorder.index(h) + 1 if h in self.zorder else len(self.zorder)
        return self.zorder[i] if i < len(self.zorder) else 0

    def MonitorFromWindow(self, h, flags):
        return 9

    def GetMonitorInfoW(self, mon, ref):
        ref._obj.rcMonitor.right, ref._obj.rcMonitor.bottom = 1920, 1080
        return 1

    # 顯示、前景
    def ShowWindow(self, h, cmd):
        self.calls.append(("ShowWindow", h, cmd))
        if cmd == win32.SW_SHOWNOACTIVATE:
            self._w(h)["visible"] = True
        return 1

    def SetWindowPos(self, h, after, x, y, cx, cy, flags):
        self.calls.append(("SetWindowPos", h, after, flags))
        return 1

    def SetForegroundWindow(self, h):
        self.calls.append(("SetForegroundWindow", h))
        if self.can_take_foreground:
            self.foreground = h
        return 1

    def BringWindowToTop(self, h):
        return 1

    def AllowSetForegroundWindow(self, who):
        self.calls.append(("AllowSetForegroundWindow", who))
        return 1

    def MapVirtualKeyW(self, vk, kind):
        return 0

    def SendInput(self, n, arr, size):
        self.calls.append(("SendInput", n))
        return n

    def AttachThreadInput(self, a, b, attach):
        return 1

    # 安全桌面
    def OpenInputDesktop(self, flags, inherit, access):
        assert access == win32.DESKTOP_READOBJECTS
        if not self.desk:
            # 真的 Windows 在安全桌面上開不了的時候，GetLastError 是 ERROR_ACCESS_DENIED；
            # 不設的話，Windows 上 ctypes.get_last_error() 會讀到前面別的呼叫留下的錯誤碼（Linux 上沒有這個函式＝0）
            setter = getattr(ctypes, "set_last_error", None)
            if setter:
                setter(win32.ERROR_ACCESS_DENIED)
        return self.desk

    def GetUserObjectInformationW(self, h, index, buf, size, need):
        assert index == win32.UOI_NAME
        buf.value = self.desk_name
        return 1

    def CloseDesktop(self, h):
        self.calls.append(("CloseDesktop", h))
        return 1

    # 自己的小視窗＋訊息迴圈（真的跑一條執行緒）
    def RegisterClassExW(self, ref):
        wc = ref._obj
        assert wc.cbSize == ctypes.sizeof(win32.WNDCLASSEXW) and wc.lpfnWndProc
        self.classes[wc.lpszClassName] = ctypes.cast(wc.lpfnWndProc, self.api.WNDPROC)
        return 1

    def CreateWindowExW(self, ex, cls, title, style, x, y, w, h, parent, menu, inst, param):
        self.calls.append(("CreateWindowExW", ex, cls, style))
        hwnd = 900 + len([c for c in self.calls if c[0] == "CreateWindowExW"])
        self.windows[hwnd] = dict(pid=OWN, title=title, cls=cls, rect=(0, 0, 0, 0), proc=self.classes[cls])
        return hwnd

    def DefWindowProcW(self, h, msg, wparam, lparam):
        return 0

    def DestroyWindow(self, h):
        self.calls.append(("DestroyWindow", h))
        self.windows.pop(h, None)
        return 1

    def UnregisterClassW(self, cls, inst):
        self.calls.append(("UnregisterClassW", cls))
        return 1

    def PostThreadMessageW(self, tid, msg, wparam, lparam):
        self.messages.put((0, msg, wparam, lparam))
        return 1

    def send(self, hwnd, msg, wparam=0, lparam=0):
        """測試用：Windows 送一個訊息給視窗（例如鎖定的通知）。"""
        self.messages.put((hwnd, msg, wparam, lparam))

    def GetMessageW(self, ref, hwnd, lo, hi):
        h, msg, wparam, lparam = self.messages.get(timeout=5)
        m = ref._obj
        m.hWnd, m.message, m.wParam, m.lParam = h, msg, wparam, lparam
        return 0 if msg == win32.WM_QUIT else 1

    def TranslateMessage(self, ref):
        return 0

    def DispatchMessageW(self, ref):
        m = ref._obj
        win = self._w(m.hWnd)
        got = win["proc"](m.hWnd, m.message, m.wParam, m.lParam) if win else 0
        self.calls.append(("dispatch", m.message, m.wParam, got))
        return got


class FakeShell32:
    def __init__(self) -> None:
        self.quns: int | None = win32.QUNS_ACCEPTS_NOTIFICATIONS

    def SHQueryUserNotificationState(self, ref):
        if self.quns is None:
            return -2147467259  # E_FAIL
        ref._obj.value = self.quns
        return 0


class FakeWts:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def WTSRegisterSessionNotification(self, hwnd, flags):
        self.calls.append(("register", hwnd, flags))
        return 1

    def WTSUnRegisterSessionNotification(self, hwnd):
        self.calls.append(("unregister", hwnd))
        return 1


PROCS = {
    200: ("C:/Windows/notepad.exe", win32.INTEGRITY_MEDIUM),
    300: ("C:/Windows/cmd.exe", win32.INTEGRITY_HIGH),
    400: ("C:/Windows/explorer.exe", win32.INTEGRITY_MEDIUM),
    500: ("C:/Windows/ApplicationFrameHost.exe", win32.INTEGRITY_MEDIUM),
    501: ("C:/Program Files/WindowsApps/Calc/CalculatorApp.exe", win32.INTEGRITY_LOW),
    OWN: ("C:/Users/me/AppData/Local/Programs/GestureToy/GestureToy.exe", win32.INTEGRITY_MEDIUM),
}


def _fake_platform(procs=None, own=win32.INTEGRITY_MEDIUM):
    k32 = FakeKernel32(dict(PROCS if procs is None else procs))
    u32 = FakeUser32()
    api = SimpleNamespace(
        user32=u32, kernel32=k32, advapi32=FakeAdvapi32(k32, own), shell32=FakeShell32(), wtsapi32=FakeWts(),
        w=wintypes, WNDENUMPROC=lambda f: f,
        WNDPROC=ctypes.CFUNCTYPE(ctypes.c_ssize_t, ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t),
        get_window_long=lambda h, idx: u32.windows[int(h)].get("ex", 0), set_window_long=None,
        set_thread_dpi_context=None, get_dpi_for_monitor=None, dwm_get_window_attribute=None,
    )
    u32.api = api
    p = object.__new__(win32.WindowsPlatform)  # 不跑 __init__（它只在 Windows 上載得到 DLL）
    p.api = api
    p._init_system()
    return p, u32, k32


def test_new_structures_match_the_windows_layout():
    ptr = ctypes.sizeof(ctypes.c_void_p)
    assert ctypes.sizeof(win32.WNDCLASSEXW) == (80 if ptr == 8 else 48)
    assert ctypes.sizeof(win32.MONITORINFO) == 40 and ctypes.sizeof(win32.RECT32) == 16


def test_session_messages_map_to_the_contract_names():
    from gesture_toy.platform.base import SESSION_EVENTS

    m = win32.session_kind
    assert m(win32.WM_WTSSESSION_CHANGE, win32.WTS_SESSION_LOCK) == "lock"
    assert m(win32.WM_WTSSESSION_CHANGE, win32.WTS_SESSION_UNLOCK) == "unlock"
    assert m(win32.WM_POWERBROADCAST, win32.PBT_APMSUSPEND) == "sleep"
    assert m(win32.WM_POWERBROADCAST, win32.PBT_APMRESUMESUSPEND) == "resume"
    assert m(win32.WM_POWERBROADCAST, win32.PBT_APMRESUMEAUTOMATIC) == "resume"
    assert m(win32.WM_WTSSESSION_CHANGE, 0x1) is None and m(win32.WM_POWERBROADCAST, 0xA) is None  # 連上主控台、電量變化
    assert m(win32.WM_HOTKEY, 0) is None
    assert {m(win32.WM_WTSSESSION_CHANGE, w) for w in (7, 8)} | {"sleep", "resume"} == set(SESSION_EVENTS)


def test_fullscreen_states_from_the_shell():
    f = win32.fullscreen_from_quns
    assert f(win32.QUNS_RUNNING_D3D_FULL_SCREEN) == "game"
    assert f(win32.QUNS_BUSY) == "video" and f(win32.QUNS_PRESENTATION_MODE) == "video"
    assert f(win32.QUNS_ACCEPTS_NOTIFICATIONS) == "none" and f(win32.QUNS_NOT_PRESENT) == "none"
    assert f(win32.QUNS_APP) is None and f(None) is None  # 說不準：再看前景視窗蓋不蓋滿螢幕


def test_integrity_is_read_only_from_inside_the_token_buffer():
    buf = ctypes.create_string_buffer(64)
    _label(win32.INTEGRITY_HIGH)(buf)
    assert win32.integrity_from_label(buf) == win32.INTEGRITY_HIGH
    outside = ctypes.create_string_buffer(64)
    ctypes.memmove(ctypes.addressof(outside), (ctypes.addressof(buf) + 16).to_bytes(8, "little"), 8)
    assert win32.integrity_from_label(outside) is None  # 指標指到別的地方：不讀
    assert win32.integrity_from_label(ctypes.create_string_buffer(64)) is None  # 空的
    broken = ctypes.create_string_buffer(28)
    _label(win32.INTEGRITY_HIGH)(broken)
    ctypes.memset(ctypes.addressof(broken) + 17, 9, 1)  # 說有 9 個子授權，但緩衝區放不下
    assert win32.integrity_from_label(broken) is None


def test_desktop_count_comes_from_the_guid_list():
    assert win32.desktops_from_ids(b"\1" * 48) == 3
    assert win32.desktops_from_ids(b"") is None and win32.desktops_from_ids(b"\1" * 20) is None
    assert win32.desktops_from_ids(None) is None


def test_last_foreground_reads_exe_title_path_and_elevation_and_closes_every_handle():
    p, u, k = _fake_platform()
    fg = p.last_foreground()
    assert fg == Foreground("notepad.exe", "未命名 - 記事本", "C:/Windows/notepad.exe", False, NOTEPAD)
    u.foreground = ADMIN
    assert p.last_foreground().elevated is True and p.last_foreground().exe == "cmd.exe"
    assert not k.open  # 行程、token 的 handle 全部關了


def test_last_foreground_skips_our_own_windows_and_remembers_the_last_other_one():
    p, u, _k = _fake_platform()
    assert p.last_foreground().exe == "notepad.exe"
    u.foreground = LAUNCHER  # 我們自己的外殼在前面（快捷鍵叫出來的）
    assert p.last_foreground().handle == NOTEPAD
    del u.windows[NOTEPAD]   # 原本那一個已經關了
    assert p.last_foreground() is None
    u.foreground = 0         # 切換中，沒有前景
    assert p.last_foreground() is None


def test_unreadable_processes_count_as_elevated():
    """打不開、讀不到權限＝當成比我們高（研究 4.10 第 7 條）：寧可說「沒送出」，不要假裝成功。"""
    procs = dict(PROCS)
    procs[300] = ("C:/Windows/cmd.exe", None)  # token 讀不到
    p, u, _k = _fake_platform(procs)
    u.foreground = ADMIN
    assert p.last_foreground().elevated is True
    del procs[300]
    p2, u2, _k2 = _fake_platform(procs)                   # 連行程都打不開
    u2.foreground = ADMIN
    fg = p2.last_foreground()
    assert fg.elevated is True and fg.exe == "" and fg.path == "" and fg.title == "系統管理員：命令提示字元"


def test_running_as_admin_ourselves_means_nothing_is_higher():
    p, u, _k = _fake_platform(own=win32.INTEGRITY_HIGH)
    u.foreground = ADMIN
    assert p.last_foreground().elevated is False


def test_store_apps_are_named_by_the_program_inside_the_frame():
    p, u, _k = _fake_platform()
    u.foreground = FRAME
    fg = p.last_foreground()
    assert fg.exe == "calculatorapp.exe" and fg.title == "計算機" and fg.handle == FRAME and fg.elevated is False


def test_elevated_at_looks_through_the_click_through_halo_and_caches_levels():
    p, u, k = _fake_platform()
    u.at_point = HALO  # 光圈在游標正下方：點擊會穿過它，要看下面那一個
    u.windows[NOTEPAD]["rect"] = (0, 0, 10, 10)  # 記事本不在這一點
    u.windows[ADMIN]["rect"] = (300, 300, 500, 500)
    assert p.elevated_at(400, 400) is True
    opened = len(k.closed)
    assert p.elevated_at(401, 400) is True and len(k.closed) == opened  # 同一個行程：幾秒內不重新讀
    u.at_point = NOTEPAD
    assert p.elevated_at(5, 5) is False
    u.at_point = LAUNCHER
    assert p.elevated_at(1600, 10) is False  # 我們自己的啟動器
    u.at_point = 0
    assert p.elevated_at(-5, -5) is None     # 什麼都沒有：不知道


def test_fullscreen_state_asks_the_shell_then_falls_back_to_the_window_size():
    p, u, _k = _fake_platform()
    p.api.shell32.quns = win32.QUNS_RUNNING_D3D_FULL_SCREEN
    assert p.fullscreen_state() == "game"
    p.api.shell32.quns = win32.QUNS_BUSY
    assert p.fullscreen_state() == "video"
    p.api.shell32.quns = None  # 問不到：看前景視窗是不是蓋滿它的螢幕
    assert p.fullscreen_state() == "none"
    u.windows[NOTEPAD]["rect"] = (0, 0, 1920, 1080)
    assert p.fullscreen_state() == "video"
    u.foreground = SHELL  # 桌面也蓋滿螢幕，但不是全螢幕
    assert p.fullscreen_state() == "none"
    u.foreground = LAUNCHER
    assert p.fullscreen_state() == "none"


def test_secure_desktop_is_any_input_desktop_but_default():
    p, u, _k = _fake_platform()
    assert p.secure_desktop() is False and ("CloseDesktop", 77) in u.calls
    u.desk_name = "Winlogon"
    assert p.secure_desktop() is True
    u.desk = 0  # 連開都不讓開（UAC 的確認、Ctrl+Alt+Del）
    assert p.secure_desktop() is True


def test_show_without_focus_never_activates():
    p, u, _k = _fake_platform()
    assert p.show_without_focus("GestureToy") is True
    assert ("ShowWindow", LAUNCHER, win32.SW_SHOWNOACTIVATE) in u.calls
    (pos,) = [c for c in u.calls if c[0] == "SetWindowPos"]
    assert pos[3] & win32.SWP_NOACTIVATE and pos[3] & win32.SWP_SHOWWINDOW
    assert not [c for c in u.calls if c[0] == "SetForegroundWindow"] and u.foreground == NOTEPAD
    assert p.show_without_focus("沒有這個視窗") is False


def test_restore_foreground_only_brings_back_the_same_program():
    p, u, _k = _fake_platform()
    fg = p.last_foreground()
    u.foreground = LAUNCHER
    assert p.restore_foreground(fg) is True and u.foreground == NOTEPAD
    u.foreground = LAUNCHER
    assert p.restore_foreground(Foreground("chrome.exe", handle=NOTEPAD)) is False  # handle 換成別的程式了
    assert p.restore_foreground(Foreground("notepad.exe", handle=999)) is False      # 已經關了
    assert p.restore_foreground(Foreground("gesturetoy.exe", handle=LAUNCHER)) is False  # 我們自己
    assert u.foreground == LAUNCHER
    u.can_take_foreground = False  # Windows 的前景鎖：Alt 解鎖也搶不到 → 說做不到
    assert p.restore_foreground(fg) is False and ("SendInput", 4) in u.calls


def test_opening_things_lets_the_new_window_come_forward(monkeypatch, tmp_path):
    p, u, _k = _fake_platform()
    opened = []
    monkeypatch.setattr(win32.os, "startfile", opened.append, raising=False)
    p.open_url("https://example.com")
    f = tmp_path / "報告.txt"
    f.write_text("x", encoding="utf-8")
    p.open_path(str(f))
    assert opened == ["https://example.com", str(f)]
    assert [c for c in u.calls if c[0] == "AllowSetForegroundWindow"] == [("AllowSetForegroundWindow", win32.ASFW_ANY)] * 2


def test_listen_session_runs_a_window_thread_and_calls_back_in_order():
    p, u, _k = _fake_platform()
    got: list[str] = []
    done = threading.Event()

    def callback(kind):
        got.append(kind)
        if len(got) == 4:
            done.set()

    stop = p.listen_session(callback)
    assert stop is not None
    (create,) = [c for c in u.calls if c[0] == "CreateWindowExW"]
    hwnd = max(h for h in u.windows if h >= 900)
    assert ("register", hwnd, win32.NOTIFY_FOR_THIS_SESSION) in p.api.wtsapi32.calls
    assert create[1] & win32.WS_EX_TOOLWINDOW and create[3] == win32.WS_POPUP  # 不顯示的最上層視窗（收得到電源通知）
    for msg, wparam in ((win32.WM_WTSSESSION_CHANGE, win32.WTS_SESSION_LOCK), (win32.WM_POWERBROADCAST, win32.PBT_APMSUSPEND),
                        (win32.WM_POWERBROADCAST, 0xA), (win32.WM_POWERBROADCAST, win32.PBT_APMRESUMEAUTOMATIC),
                        (win32.WM_WTSSESSION_CHANGE, win32.WTS_SESSION_UNLOCK)):
        u.send(hwnd, msg, wparam)
    assert done.wait(5) and got == ["lock", "sleep", "resume", "unlock"]
    stop()
    deadline = time.monotonic() + 5
    while ("DestroyWindow", hwnd) not in u.calls and time.monotonic() < deadline:
        time.sleep(0.01)
    assert ("unregister", hwnd) in p.api.wtsapi32.calls and ("DestroyWindow", hwnd) in u.calls
    assert any(c[0] == "UnregisterClassW" for c in u.calls)


def test_a_broken_callback_does_not_kill_the_session_listener():
    p, u, _k = _fake_platform()
    got: list[str] = []

    def callback(kind):
        if kind == "lock":
            raise RuntimeError("boom")
        got.append(kind)

    stop = p.listen_session(callback)
    hwnd = max(h for h in u.windows if h >= 900)
    u.send(hwnd, win32.WM_WTSSESSION_CHANGE, win32.WTS_SESSION_LOCK)
    u.send(hwnd, win32.WM_WTSSESSION_CHANGE, win32.WTS_SESSION_UNLOCK)
    deadline = time.monotonic() + 5
    while not got and time.monotonic() < deadline:
        time.sleep(0.01)
    stop()
    assert got == ["unlock"]


def test_the_halo_window_lives_on_its_own_thread_and_never_takes_clicks_or_focus():
    from gesture_toy.platform import overlay as ov

    p, u, _k = _fake_platform()
    p.api.gdi32 = SimpleNamespace()  # 已經「載過」gdi32：這個測試不畫圖
    backend = ov.Win32Layered(p.api)
    ran: list[int] = []
    first = threading.Event()

    def draw():
        ran.append(threading.get_ident())
        first.set()

    backend.wake(draw)  # 第一次：開執行緒、不等；視窗建好的那一刻把等著的畫出來
    assert first.wait(5) and ran[0] != threading.get_ident()
    (create,) = [c for c in u.calls if c[0] == "CreateWindowExW"]
    want = win32.WS_EX_LAYERED | win32.WS_EX_TRANSPARENT | win32.WS_EX_TOPMOST | win32.WS_EX_TOOLWINDOW | win32.WS_EX_NOACTIVATE
    assert create[1] == want and create[3] == win32.WS_POPUP
    deadline = time.monotonic() + 5
    while len(ran) < 2 and time.monotonic() < deadline:
        backend.wake(draw)  # 之後：送一個叫醒的訊息
        time.sleep(0.02)
    assert len(ran) >= 2 and len(set(ran)) == 1  # 都在同一條（視窗的）執行緒上畫
    hwnd = backend._hwnd()
    u.send(hwnd, ov.WM_NCHITTEST)
    u.send(hwnd, ov.WM_MOUSEACTIVATE)
    deadline = time.monotonic() + 5
    while len([c for c in u.calls if c[0] == "dispatch"]) < 2 and time.monotonic() < deadline:
        time.sleep(0.01)
    results = {c[1]: c[3] for c in u.calls if c[0] == "dispatch"}
    assert results[ov.WM_NCHITTEST] == ov.HTTRANSPARENT and results[ov.WM_MOUSEACTIVATE] == ov.MA_NOACTIVATE
    backend.close()
    assert ("DestroyWindow", hwnd) in u.calls
