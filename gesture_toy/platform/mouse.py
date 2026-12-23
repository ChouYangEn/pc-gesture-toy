"""滑鼠（只給實驗室的「空中滑鼠」用，``gesture_toy/lab/air_mouse.py``）：移動游標、按鍵、捲動（可以小於一格、水平）、
讀游標在哪、主螢幕多大、系統的「連按兩下」時間與範圍、游標底下是不是系統管理員的視窗（按下之前問）。

座標一律是**主螢幕**上的 0～1（左上 (0, 0)、右下 (1, 1)）；換成像素是這一層的事。

- Windows：``SendInput`` 送 ``MOUSEINPUT``。移動用絕對座標（``MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK``，
  0～65535 對到整個虛擬桌面），主螢幕在虛擬桌面裡的位置用 per-monitor DPI 讀（150% 縮放也對得上）。
- 其他系統、測試、``--dry-run``：:class:`DryRunMouse` 只記下來（``calls``），什麼都不動。
- macOS：:class:`MacMouse` 還沒做（TODO：Quartz 的 ``CGEventCreateMouseEvent``／``CGEventPost``，
  要「輔助使用」權限），現在呼叫就丟 ``NotImplementedError``。

這支在 Linux 上也要 import 得起來：Windows 的東西只在 :class:`WindowsMouse` 裡、真的要用時才碰（結構大小在 Linux 上測）。
"""

from __future__ import annotations

import logging
import sys
from abc import ABC, abstractmethod
from typing import Sequence

from .base import PlatformError

log = logging.getLogger(__name__)

# v0.4.0（P0 的契約）：中鍵（S-B 的「更多」環）、側鍵 x1／x2（瀏覽器組的上一頁／下一頁，P6；送到游標底下的視窗）
BUTTONS = ("left", "right", "middle", "x1", "x2")
WHEEL_DELTA = 120  # 一格滾輪
DOUBLE_CLICK = 0.5  # 系統的「連按兩下」時間（秒）：讀不到時用這個（Windows 的預設是 500 ms）

INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_XDOWN = 0x0080
MOUSEEVENTF_XUP = 0x0100
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
XBUTTON1 = 0x0001  # 側鍵：上一頁
XBUTTON2 = 0x0002  # 側鍵：下一頁
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000

SM_CXSCREEN = 0
SM_CYSCREEN = 1
SM_CXDOUBLECLK = 36
SM_CYDOUBLECLK = 37
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

DOWN_FLAG = {"left": MOUSEEVENTF_LEFTDOWN, "right": MOUSEEVENTF_RIGHTDOWN, "middle": MOUSEEVENTF_MIDDLEDOWN,
             "x1": MOUSEEVENTF_XDOWN, "x2": MOUSEEVENTF_XDOWN}
UP_FLAG = {"left": MOUSEEVENTF_LEFTUP, "right": MOUSEEVENTF_RIGHTUP, "middle": MOUSEEVENTF_MIDDLEUP,
           "x1": MOUSEEVENTF_XUP, "x2": MOUSEEVENTF_XUP}
X_DATA = {"x1": XBUTTON1, "x2": XBUTTON2}  # 側鍵是哪一顆寫在 mouseData


DOUBLE_RANGE = (4, 4)  # 系統的「連按兩下」範圍（像素）：讀不到時用這個（Windows 的預設）
SCREEN = (1920, 1080)  # 主螢幕多大（像素）：讀不到時用這個


class Mouse(ABC):
    name = "abstract"
    dry_run = False
    platform = None  # 有的話：問「游標底下是不是系統管理員的視窗」（``platform.elevated_at``，P3）

    @abstractmethod
    def move(self, u: float, v: float) -> None:
        """游標移到主螢幕上的 (u, v)（0～1）。"""

    @abstractmethod
    def button(self, which: str, down: bool) -> None:
        """``which``：:data:`BUTTONS` 之一（left｜right｜middle｜x1｜x2）。"""

    @abstractmethod
    def scroll(self, notches: int) -> None:
        """滾輪：正的往上（離開你）、負的往下。"""

    def hscroll(self, notches: int) -> None:
        """水平滾輪：正的往右（v0.4.0，P2 的捲動）。還沒做的平台丟 ``NotImplementedError``。"""
        raise NotImplementedError("這個平台還沒有水平捲動")

    def wheel(self, delta: int, horizontal: bool = False) -> None:
        """滾輪的原始單位（:data:`WHEEL_DELTA`＝120 是一格；**可以小於一格**：支援平滑捲動的程式照比例捲，其他的累積到一格才動）。
        正的＝往上（``horizontal``：往右）。預設只送整格（沒做小於一格的平台）。"""
        notches = int(delta / WHEEL_DELTA)
        if notches:
            (self.hscroll if horizontal else self.scroll)(notches)

    def screen_size(self) -> tuple[int, int] | None:
        """主螢幕多大（實體像素）。不知道回 None（空中滑鼠用 1920×1080 算）。"""
        return None

    def double_click_range(self) -> tuple[int, int]:
        """系統的「連按兩下」範圍（像素，``SM_CXDOUBLECLK``／``SM_CYDOUBLECLK``）。"""
        return DOUBLE_RANGE

    def elevated_at(self, u: float, v: float) -> bool | None:
        """主螢幕 (u, v)（0～1）底下的視窗權限比我們高嗎（UIPI 會默默丟掉送給它的點擊）。問平台（P3 的 ``elevated_at``，
        實體像素）；不知道回 None（照送：0.3.0 的行為）。"""
        fn = getattr(self.platform, "elevated_at", None)
        if fn is None:
            return None
        w, h = self.screen_size() or SCREEN
        px, py = primary_pixel(u, v, (w, h))
        try:
            got = fn(px, py)
        except Exception:  # noqa: BLE001 — 讀不到＝不知道
            log.debug("讀不到游標底下的視窗權限", exc_info=True)
            return None
        return None if got is None else bool(got)

    def click(self, which: str = "left") -> None:
        self.button(which, True)
        self.button(which, False)

    def position(self) -> tuple[float, float] | None:
        """游標現在在主螢幕的哪裡（0～1；在別的螢幕上會超出 0～1）。不知道回 None。
        空中滑鼠暫停後「接著移」用它：暫停時用真的滑鼠移過，也從游標現在的位置接著走。"""
        return None

    def double_click_time(self) -> float:
        """兩次按下之間多久以內算「連按兩下」（秒）。空中滑鼠的連點兩下在這個時間內、同一個點送出。"""
        return DOUBLE_CLICK


def _check_button(which: str) -> None:
    if which not in BUTTONS:
        raise PlatformError(f"不認得的滑鼠鍵：{which}")


def _clamp01(x: float) -> float:
    return 0.0 if x < 0 else 1.0 if x > 1 else float(x)


class DryRunMouse(Mouse):
    """只記錄（Linux、測試、--dry-run）。``calls`` 最多留最近 ``keep`` 筆。"""

    name = "dry-run"
    dry_run = True

    def __init__(self, keep: int = 500, platform=None) -> None:
        self.calls: list[tuple] = []
        self.keep = keep
        self.pos = (0.5, 0.5)
        self.down: set[str] = set()
        self.platform = platform  # DryRunPlatform：elevated_at 問它（測試改 platform.elevated）

    def _log(self, *call) -> None:
        self.calls.append(call)
        if len(self.calls) > self.keep:
            del self.calls[: len(self.calls) - self.keep]

    def move(self, u: float, v: float) -> None:
        self.pos = (_clamp01(u), _clamp01(v))
        self._log("move", round(self.pos[0], 4), round(self.pos[1], 4))

    def button(self, which: str, down: bool) -> None:
        _check_button(which)
        (self.down.add if down else self.down.discard)(which)
        self._log("down" if down else "up", which)
        log.info("[dry-run] 滑鼠 %s %s", which, "按下" if down else "放開")

    def scroll(self, notches: int) -> None:
        self._log("scroll", int(notches))

    def hscroll(self, notches: int) -> None:
        self._log("hscroll", int(notches))

    def wheel(self, delta: int, horizontal: bool = False) -> None:
        self._log("hwheel" if horizontal else "wheel", int(delta))

    def position(self) -> tuple[float, float] | None:
        return self.pos

    def screen_size(self) -> tuple[int, int] | None:
        get = getattr(self.platform, "primary_screen", None)
        try:
            full = get()[0] if get is not None else None
        except Exception:  # noqa: BLE001
            full = None
        if full is None:
            return SCREEN
        return (int(full.right - full.left), int(full.bottom - full.top))


class MacMouse(Mouse):
    """macOS：還沒做。TODO：Quartz（``CGEventCreateMouseEvent``＋``CGEventPost(kCGHIDEventTap, …)``、
    捲動用 ``CGEventCreateScrollWheelEvent``），座標是「點」（points），主螢幕用 ``CGDisplayBounds(CGMainDisplayID())``；
    第一次要使用者在「系統設定 → 隱私權與安全性 → 輔助使用」允許。"""

    name = "macos"

    def move(self, u: float, v: float) -> None:
        raise NotImplementedError("macOS 的空中滑鼠還沒做（TODO：Quartz CGEventPost）")

    def button(self, which: str, down: bool) -> None:
        raise NotImplementedError("macOS 的空中滑鼠還沒做（TODO：Quartz CGEventPost）")

    def scroll(self, notches: int) -> None:
        raise NotImplementedError("macOS 的空中滑鼠還沒做（TODO：Quartz CGEventPost）")


# ---------------------------------------------------------------- Windows（純函式的部分在 Linux 上測）

def absolute(px: float, py: float, virtual: tuple[int, int, int, int]) -> tuple[int, int]:
    """虛擬桌面上的像素 → SendInput 的絕對座標（0～65535 對到整個虛擬桌面；``virtual``＝(左, 上, 寬, 高)）。"""
    vx, vy, vw, vh = virtual
    dx = round((px - vx) * 65535 / max(1, vw - 1))
    dy = round((py - vy) * 65535 / max(1, vh - 1))
    return max(0, min(65535, dx)), max(0, min(65535, dy))


def primary_pixel(u: float, v: float, primary: tuple[int, int]) -> tuple[int, int]:
    """主螢幕上的 0～1 → 像素（主螢幕的左上角永遠是虛擬桌面的 (0, 0)）。"""
    w, h = primary
    return round(_clamp01(u) * (w - 1)), round(_clamp01(v) * (h - 1))


def mouse_inputs(events: Sequence[tuple[int, int, int, int]]):
    """``[(dx, dy, mouseData, flags), …]`` → ``INPUT`` 陣列（type＝INPUT_MOUSE）。"""
    from .win32 import INPUT, MOUSEINPUT

    arr = (INPUT * len(events))()
    for i, (dx, dy, data, flags) in enumerate(events):
        arr[i].type = INPUT_MOUSE
        arr[i].mi = MOUSEINPUT(int(dx), int(dy), int(data) & 0xFFFFFFFF, int(flags), 0, 0)
    return arr


def move_event(u: float, v: float, primary: tuple[int, int], virtual: tuple[int, int, int, int]):
    px, py = primary_pixel(u, v, primary)
    dx, dy = absolute(px, py, virtual)
    return (dx, dy, 0, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK)


def button_event(which: str, down: bool):
    _check_button(which)
    return (0, 0, X_DATA.get(which, 0), (DOWN_FLAG if down else UP_FLAG)[which])


def wheel_event(notches: int):
    return (0, 0, int(notches) * WHEEL_DELTA, MOUSEEVENTF_WHEEL)


def hwheel_event(notches: int):
    return (0, 0, int(notches) * WHEEL_DELTA, MOUSEEVENTF_HWHEEL)


def raw_wheel_event(delta: int, horizontal: bool = False):
    """滾輪的原始單位（120＝一格；可以小於一格）。"""
    return (0, 0, int(delta), MOUSEEVENTF_HWHEEL if horizontal else MOUSEEVENTF_WHEEL)


class WindowsMouse(Mouse):
    """SendInput。螢幕大小每次移動前用 per-monitor DPI 重讀（換解析度、接螢幕都跟得上；GetSystemMetrics 很便宜）。"""

    name = "windows"

    def __init__(self, platform) -> None:
        self.platform = platform  # WindowsPlatform：用它的 user32 與 _per_monitor_dpi

    def _metrics(self) -> tuple[tuple[int, int], tuple[int, int, int, int]]:
        u = self.platform.api.user32
        with self.platform._per_monitor_dpi():
            primary = (u.GetSystemMetrics(SM_CXSCREEN), u.GetSystemMetrics(SM_CYSCREEN))
            virtual = (u.GetSystemMetrics(SM_XVIRTUALSCREEN), u.GetSystemMetrics(SM_YVIRTUALSCREEN),
                       u.GetSystemMetrics(SM_CXVIRTUALSCREEN), u.GetSystemMetrics(SM_CYVIRTUALSCREEN))
        return primary, virtual

    def _send(self, events) -> None:
        import ctypes
        from ctypes import sizeof

        from .win32 import INPUT

        arr = mouse_inputs(events)
        sent = self.platform.api.user32.SendInput(len(arr), arr, sizeof(INPUT))
        if sent != len(arr):
            err = getattr(ctypes, "get_last_error", lambda: 0)()  # 只有 Windows 的 ctypes 有
            raise PlatformError(f"SendInput（滑鼠）只送出 {sent}/{len(arr)} 個事件（錯誤碼 {err}）；"
                                "前景是系統管理員權限的視窗時 Windows 會擋掉（UIPI）")

    def move(self, u: float, v: float) -> None:
        primary, virtual = self._metrics()
        self._send([move_event(u, v, primary, virtual)])

    def double_click_time(self) -> float:
        get = getattr(self.platform.api.user32, "GetDoubleClickTime", None)  # 毫秒（控制台「滑鼠」裡調的那個）
        ms = get() if get is not None else 0
        return ms / 1000 if ms and ms > 0 else DOUBLE_CLICK

    def position(self) -> tuple[float, float] | None:
        pos = self.platform.cursor_pos()  # 實體像素；鎖定畫面、UAC 的安全桌面時拿不到
        if pos is None:
            return None
        (w, h), _virtual = self._metrics()
        return pos[0] / max(1, w - 1), pos[1] / max(1, h - 1)  # primary_pixel 反過來

    def button(self, which: str, down: bool) -> None:
        self._send([button_event(which, down)])

    def scroll(self, notches: int) -> None:
        if notches:
            self._send([wheel_event(notches)])

    def hscroll(self, notches: int) -> None:
        if notches:
            self._send([hwheel_event(notches)])

    def wheel(self, delta: int, horizontal: bool = False) -> None:
        if delta:
            self._send([raw_wheel_event(delta, horizontal)])

    def screen_size(self) -> tuple[int, int] | None:
        (w, h), _virtual = self._metrics()
        return (w, h) if w > 0 and h > 0 else None

    def double_click_range(self) -> tuple[int, int]:
        u = self.platform.api.user32
        with self.platform._per_monitor_dpi():
            w, h = u.GetSystemMetrics(SM_CXDOUBLECLK), u.GetSystemMetrics(SM_CYDOUBLECLK)
        return (w, h) if w > 0 and h > 0 else DOUBLE_RANGE


def for_platform(platform) -> Mouse:
    """這個平台的滑鼠：Windows（不是 dry-run）＝真的；macOS（不是 dry-run）＝還沒做的 stub；其他一律只記錄
    （dry-run 的也問平台「游標底下是不是系統管理員的視窗」：測試改 ``DryRunPlatform.elevated``）。"""
    if not getattr(platform, "dry_run", True):
        if getattr(platform, "name", "") == "windows":
            return WindowsMouse(platform)
        if sys.platform == "darwin":
            return MacMouse()
    return DryRunMouse(platform=platform)
