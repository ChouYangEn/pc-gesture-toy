"""按網頁自己的按鈕（只給媒體控制的「按 YouTube 的『略過』」用，``gesture_toy/media/skip.py``）：Windows UI Automation。

UI Automation（UIA）是螢幕報讀器用的無障礙 API：別的程式的按鈕、文字都看得到，按鈕可以用 ``InvokePattern.Invoke()``
按下去——跟人點一下一樣，由那個程式自己處理。這裡**只做兩件事**：

1. ``find``：在一個指定的視窗（handle）裡，找**名字完全等於**清單上其中一個（不分大小寫）、看得到、按得下去的 **Button**；
   先找影片播放器那一塊（名字是播放器清單上的），找到了只在那一塊裡找，找不到才找整個視窗。
2. ``press``：按之前**再確認一次**那個按鈕還在、名字還對、還按得下去、還看得到，才 ``Invoke()``。

不送鍵、不點座標、不注入任何腳本、不改網頁。Chromium（Chrome／Edge）在 UIA 用戶端第一次來問的時候才把網頁內容的
無障礙樹打開（``WM_GETOBJECT``／``UiaRootObjectId``），不需要 ``--force-renderer-accessibility``，也**不會**替你重開瀏覽器
（docs/media.md「按 YouTube 自己的『略過』」）。

- Windows：:class:`WindowsSkipFinder`，用 ``comtypes``（MIT，純 Python）呼叫 ``UIAutomationCore`` 的 ``IUIAutomation``。
  介面是手寫的（只宣告用到的方法，其他是佔位；順序照 Windows SDK 的 ``UIAutomationClient.idl``），**不用**
  ``comtypes.client.GetModule``——它會把產生的程式碼寫到硬碟（套件資料夾或 %TEMP%），exe 不准寫東西。
  所有 COM 呼叫在自己的一條執行緒（MTA）上，每次最多等 ``timeout`` 秒。
- 其他系統、測試、``--dry-run``：:class:`DryRunSkipFinder`，按鈕清單是假的，``calls`` 記下每一次。
- macOS：沒有（:class:`NoSkipFinder` 說為什麼）。

這支在 Linux 上也要 import 得起來：``comtypes`` 只在 Windows 的那條執行緒裡 import。
"""

from __future__ import annotations

import concurrent.futures
import logging
import sys
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

log = logging.getLogger(__name__)

PACKAGE = "comtypes"
TIMEOUT = 1.5  # 一次找／按最多等幾秒（YouTube 的網頁很大；找到播放器以後只在那一塊裡找，快很多）

# UIAutomationClient.idl
CLSID_CUIAUTOMATION = "{ff48dba4-60ef-4201-aa87-54103eef594e}"
IID_IUIAUTOMATION = "{30cbe57d-d9d0-452a-ab13-7ac5ac4825ee}"
IID_ELEMENT = "{d22108aa-8ac5-49a5-837b-37bbb3d7591e}"
IID_CONDITION = "{352ffba8-0973-437c-a61f-f64cafd81df9}"
IID_INVOKE = "{fb377fbe-8ea6-46d5-9c73-6499642d3059}"
UIA_INVOKE_PATTERN = 10000
UIA_CONTROL_TYPE = 30003
UIA_NAME = 30005
UIA_BUTTON = 50000
TREE_DESCENDANTS = 0x4
IGNORE_CASE = 0x1


@dataclass(frozen=True)
class SkipButton:
    window: int
    name: str
    token: Any = field(default=None, compare=False, repr=False)  # Windows：UIA 的元素；假的：按鈕本身


def name_ok(name: str, names: Sequence[str]) -> bool:
    """按鈕的名字是不是清單上的其中一個（整個相等、不分大小寫、前後空白不算）。"""
    n = (name or "").strip().casefold()
    return bool(n) and any(n == x.strip().casefold() for x in names)


class SkipFinder(ABC):
    name = "abstract"
    dry_run = False

    def available(self) -> tuple[bool, str]:
        return True, ""

    @abstractmethod
    def find(self, window: int, names: Sequence[str], scope: Sequence[str] = ()) -> SkipButton | None:
        """在 ``window`` 裡找一個名字在 ``names`` 裡、看得到、按得下去的按鈕；``scope`` 是播放器那一塊的名字。"""

    @abstractmethod
    def press(self, button: SkipButton, names: Sequence[str]) -> bool:
        """再確認一次（還在、名字對、按得下去、看得到）才按。按了回 True。"""

    def close(self) -> None:
        pass


# ---------------------------------------------------------------- 假的（測試、dry-run）

@dataclass
class FakeButton:
    name: str
    enabled: bool = True
    offscreen: bool = False
    in_player: bool = True
    pressed: int = 0


class DryRunSkipFinder(SkipFinder):
    """``buttons``：視窗 handle → 那個視窗裡的按鈕。``on_find`` 在找到之後、回傳之前呼叫（測「按之前變了」）。"""

    name = "dry-run"
    dry_run = True

    def __init__(self, buttons: dict[int, list[FakeButton]] | None = None, *, remove_on_press: bool = True) -> None:
        self.buttons = buttons or {}
        self.remove_on_press = remove_on_press
        self.calls: list[tuple] = []
        self.on_find: Callable[[SkipButton], None] | None = None
        self.reason = ""

    def available(self) -> tuple[bool, str]:
        return (False, self.reason) if self.reason else (True, "")

    def find(self, window: int, names: Sequence[str], scope: Sequence[str] = ()) -> SkipButton | None:
        self.calls.append(("find", window))
        for b in self.buttons.get(window, []):
            if name_ok(b.name, names) and b.enabled and not b.offscreen:
                found = SkipButton(window, b.name, b)
                if self.on_find is not None:
                    self.on_find(found)
                return found
        return None

    def press(self, button: SkipButton, names: Sequence[str]) -> bool:
        b: FakeButton = button.token
        if b not in self.buttons.get(button.window, []) or not name_ok(b.name, names) or not b.enabled or b.offscreen:
            self.calls.append(("refused", button.window, b.name))
            return False
        b.pressed += 1
        self.calls.append(("invoke", button.window, b.name))
        if self.remove_on_press:
            self.buttons[button.window].remove(b)  # 按了：YouTube 跳到影片，按鈕不見
        return True


class NoSkipFinder(SkipFinder):
    name = "none"

    def __init__(self, reason: str) -> None:
        self.reason = reason

    def available(self) -> tuple[bool, str]:
        return False, self.reason

    def find(self, window: int, names: Sequence[str], scope: Sequence[str] = ()) -> SkipButton | None:
        return None

    def press(self, button: SkipButton, names: Sequence[str]) -> bool:
        return False


# ---------------------------------------------------------------- Windows：UI Automation（comtypes）

def _interfaces():
    """手寫的 IUIAutomation／IUIAutomationElement／InvokePattern：只宣告用到的方法，其他是佔位（不會呼叫）。

    vtable 的順序一定要跟 UIAutomationClient.idl 一樣：數字是那個方法在介面裡的位置（IUnknown 的三個之後）。"""
    from ctypes import POINTER, c_int, c_void_p

    from comtypes import BSTR, COMMETHOD, GUID, HRESULT, IUnknown
    from comtypes.automation import VARIANT
    from ctypes.wintypes import BOOL

    def slots(start: int, end: int, prefix: str) -> list:
        return [COMMETHOD([], HRESULT, f"_{prefix}{i}") for i in range(start, end)]

    class IUIAutomationCondition(IUnknown):
        _iid_ = GUID(IID_CONDITION)
        _methods_ = []

    class IUIAutomationInvokePattern(IUnknown):
        _iid_ = GUID(IID_INVOKE)
        _methods_ = [COMMETHOD([], HRESULT, "Invoke")]  # 0

    class IUIAutomationElement(IUnknown):
        _iid_ = GUID(IID_ELEMENT)

    Element = POINTER(IUIAutomationElement)
    Condition = POINTER(IUIAutomationCondition)
    IUIAutomationElement._methods_ = (
        slots(0, 2, "e")                                                       # SetFocus、GetRuntimeId
        + [COMMETHOD([], HRESULT, "FindFirst", (["in"], c_int, "scope"), (["in"], Condition, "condition"),
                     (["out", "retval"], POINTER(Element), "found"))]          # 2
        + slots(3, 13, "e")                                                    # FindAll … GetCachedPatternAs
        + [COMMETHOD([], HRESULT, "GetCurrentPattern", (["in"], c_int, "patternId"),
                     (["out", "retval"], POINTER(POINTER(IUnknown)), "pattern"))]  # 13
        + slots(14, 20, "e")                                                   # GetCachedPattern … CurrentLocalizedControlType
        + [COMMETHOD(["propget"], HRESULT, "CurrentName", (["out", "retval"], POINTER(BSTR), "value"))]  # 20
        + slots(21, 25, "e")                                                   # AcceleratorKey … IsKeyboardFocusable
        + [COMMETHOD(["propget"], HRESULT, "CurrentIsEnabled", (["out", "retval"], POINTER(BOOL), "value"))]  # 25
        + slots(26, 35, "e")                                                   # AutomationId … ItemType
        + [COMMETHOD(["propget"], HRESULT, "CurrentIsOffscreen", (["out", "retval"], POINTER(BOOL), "value"))]  # 35
    )

    class IUIAutomation(IUnknown):
        _iid_ = GUID(IID_IUIAUTOMATION)
        _methods_ = (
            slots(0, 3, "a")                                                   # CompareElements、CompareRuntimeIds、GetRootElement
            + [COMMETHOD([], HRESULT, "ElementFromHandle", (["in"], c_void_p, "hwnd"),
                         (["out", "retval"], POINTER(Element), "element"))]    # 3
            + slots(4, 21, "a")                                                # ElementFromPoint … CreatePropertyCondition
            + [COMMETHOD([], HRESULT, "CreatePropertyConditionEx", (["in"], c_int, "propertyId"),
                         (["in"], VARIANT, "value"), (["in"], c_int, "flags"),
                         (["out", "retval"], POINTER(Condition), "condition"))]  # 21
            + [COMMETHOD([], HRESULT, "CreateAndCondition", (["in"], Condition, "c1"), (["in"], Condition, "c2"),
                         (["out", "retval"], POINTER(Condition), "condition"))]  # 22
            + slots(23, 25, "a")                                               # CreateAndConditionFromArray、…NativeArray
            + [COMMETHOD([], HRESULT, "CreateOrCondition", (["in"], Condition, "c1"), (["in"], Condition, "c2"),
                         (["out", "retval"], POINTER(Condition), "condition"))]  # 25
        )

    return IUIAutomation, IUIAutomationElement, IUIAutomationInvokePattern, VARIANT


def init_mta() -> None:
    """這條執行緒進 MTA（UIA 的用戶端建議；``platform/audio.py`` 的 Core Audio 也用它）。
    comtypes 一 import 就初始化 COM：先把 sys.coinit_flags 設成 MTA 再 import。"""
    already = "comtypes" in sys.modules
    missing = object()
    old = getattr(sys, "coinit_flags", missing)
    sys.coinit_flags = 0  # COINIT_MULTITHREADED
    try:
        import comtypes

        if already:  # 別人先 import 了（在別的執行緒）：這條執行緒自己初始化
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
    finally:
        if old is missing:
            del sys.coinit_flags
        else:
            sys.coinit_flags = old


class WindowsSkipFinder(SkipFinder):
    name = "windows"

    def __init__(self, timeout: float = TIMEOUT) -> None:
        self.timeout = timeout
        self._pool: concurrent.futures.ThreadPoolExecutor | None = None
        self._lock = threading.Lock()
        self._problem: str | None = None
        self._uia = None
        self._types = None
        self._players: dict[int, Any] = {}  # 視窗 → 播放器那一塊（找過一次就記著；頁面換了就重找）

    def available(self) -> tuple[bool, str]:
        if self._problem is None:
            import importlib.util

            self._problem = "" if importlib.util.find_spec("comtypes") else \
                f"少了 {PACKAGE} 套件：重新跑 start.bat，或 pip install -r requirements.txt"
        return (not self._problem, self._problem)

    def _call(self, fn, *args):
        ok, why = self.available()
        if not ok:
            return None
        with self._lock:
            if self._pool is None:
                self._pool = concurrent.futures.ThreadPoolExecutor(1, "media-uia", initializer=init_mta)
            pool = self._pool
        fut = pool.submit(fn, *args)
        try:
            return fut.result(self.timeout)
        except concurrent.futures.TimeoutError:
            log.warning("UI Automation 超過 %.1f 秒沒有回應（瀏覽器很忙？）", self.timeout)
            return None
        except Exception as exc:  # noqa: BLE001 — COMError、視窗關了：當成沒找到
            log.debug("UI Automation 失敗：%r", exc)
            return None

    # ---- 以下都在 media-uia 執行緒上
    def _client(self):
        if self._uia is None:
            import comtypes

            self._types = _interfaces()
            iface = self._types[0]
            self._uia = comtypes.CoCreateInstance(comtypes.GUID(CLSID_CUIAUTOMATION), interface=iface,
                                                  clsctx=comtypes.CLSCTX_INPROC_SERVER)
        return self._uia

    def _names_condition(self, names: Sequence[str], button: bool):
        uia = self._client()
        VARIANT = self._types[3]
        cond = None
        for n in names:
            c = uia.CreatePropertyConditionEx(UIA_NAME, VARIANT(str(n)), IGNORE_CASE)
            cond = c if cond is None else uia.CreateOrCondition(cond, c)
        if button:
            is_button = uia.CreatePropertyConditionEx(UIA_CONTROL_TYPE, VARIANT(UIA_BUTTON), 0)
            cond = uia.CreateAndCondition(is_button, cond)
        return cond

    def _find(self, window: int, names: tuple[str, ...], scope: tuple[str, ...]) -> SkipButton | None:
        uia = self._client()
        root = uia.ElementFromHandle(window)
        if not root:
            return None
        area = self._players.get(window)
        if area is None and scope:
            area = root.FindFirst(TREE_DESCENDANTS, self._names_condition(scope, button=False)) or None
            if area is not None:
                self._players[window] = area
        cond = self._names_condition(names, button=True)
        try:
            found = (area or root).FindFirst(TREE_DESCENDANTS, cond)
        except Exception:  # noqa: BLE001 — 記著的播放器已經不在了（換頁）：整個視窗再找一次
            self._players.pop(window, None)
            found = root.FindFirst(TREE_DESCENDANTS, cond)
        if not found:
            return None
        name = found.CurrentName or ""
        if not name_ok(name, names) or not found.CurrentIsEnabled or found.CurrentIsOffscreen:
            return None
        return SkipButton(window, name, found)

    def _press(self, button: SkipButton, names: tuple[str, ...]) -> bool:
        el = button.token
        # 按之前再確認一次：名字還是清單上的、按得下去、看得到（廣告結束了、換成別的東西就不按）
        if not name_ok(el.CurrentName or "", names) or not el.CurrentIsEnabled or el.CurrentIsOffscreen:
            return False
        invoke_iface = self._types[2]
        pattern = el.GetCurrentPattern(UIA_INVOKE_PATTERN)
        if not pattern:
            return False
        pattern.QueryInterface(invoke_iface).Invoke()
        return True

    def find(self, window: int, names: Sequence[str], scope: Sequence[str] = ()) -> SkipButton | None:
        if not window or not names:
            return None
        return self._call(self._find, int(window), tuple(names), tuple(scope))

    def press(self, button: SkipButton, names: Sequence[str]) -> bool:
        return bool(self._call(self._press, button, tuple(names)))

    def close(self) -> None:
        with self._lock:
            pool, self._pool = self._pool, None
        if pool is not None:
            pool.submit(self._release)
            pool.shutdown(wait=False)

    def _release(self) -> None:
        self._players.clear()
        self._uia = None


def for_platform(platform) -> SkipFinder:
    """Windows（不是 dry-run）＝UI Automation；dry-run＝假的；其他＝沒有。"""
    if getattr(platform, "dry_run", True):
        return DryRunSkipFinder()
    if getattr(platform, "name", "") == "windows":
        return WindowsSkipFinder()
    return NoSkipFinder("這個系統還不能按網頁裡的按鈕（只有 Windows 的 UI Automation）")
