"""v0.4.0 的掛載點（P0）：每一包從**自己的檔案**接進 runtime 與 server，不改大家共用的 ``runtime.py``／``server.py``。

約定寫在 ``docs/plans/v040-contract.md``；這支只有三樣東西：

- :class:`Extension`：一包接進來的樣子。每一個方法都是可選的、預設什麼都不做；只覆寫要用的。
- :data:`EXTENSIONS`：哪幾包、模組在哪、路由前綴、誰負責。**P0 先把每一包的那一行寫好了**（模組先是空殼），
  各包只改自己的模組，不用再碰這張表；要加新的一包＝在這裡加一行（契約也要改）。
- :class:`Registry`：runtime 用它呼叫每一包。一包壞掉（丟例外）不能拖垮鏡頭執行緒或 server：記一次 log、照常往下。

規矩（跟整個專案一樣）：

- 路由只用 id、固定的欄位執行東西；**沒有任何收指令、網址、路徑來執行的端點**。每一條路由都要寫在那一包的 ``ROUTES``
  （``tests/test_server.py`` 收集、比對真的掛上去的路由），並在 ``docs/security.md`` 那一包的一節寫一行。
- 事件名只用 :data:`gesture_toy.events.EVENTS` 裡登記的。
- 平台相關的東西只在 ``gesture_toy/platform/``；這裡的模組只叫平台層的方法。
"""

from __future__ import annotations

import importlib
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:  # 只給型別看：這支不 import runtime（runtime import 這支）
    from .actions import ActionResult
    from .config import Action, Config

log = logging.getLogger(__name__)


class AskAgain(str):
    """``before_action`` 回這個（而不是一般的一句話）＝沒送出、要人在 ``seconds`` 秒內**再按一次**（計畫 1.9 有後果的項目）。

    結果多帶 ``ActionResult.confirm``＝秒數：網頁把「再按一次確認」＋倒數寫在**那一列上**（``layout.confirm``），不跳提示——
    提示在球那一排會蓋住最下面那一列，偏偏那就是要再按的那一列。"""

    seconds: float

    def __new__(cls, text: str, seconds: float) -> "AskAgain":
        obj = super().__new__(cls, text)
        obj.seconds = float(seconds)
        return obj


class Extension:
    """一包 v0.4.0 的功能接進 runtime 的地方。``make(rt)`` 回傳一個這個的子類別。

    呼叫的地方（全部在 ``runtime.py``、``server.py``，P0 已經接好）：

    | 方法 | 什麼時候 | 哪條執行緒 |
    |---|---|---|
    | ``start()`` | ``Runtime.start``（server 起來之後） | server |
    | ``shutdown()`` | ``Runtime.shutdown`` 一開始（鏡頭關之前） | server |
    | ``on_config(new, old)`` | 設定套用完、推 ``config`` 事件之前 | 任何（拿著設定的鎖） |
    | ``poll(now)`` | server 的監看迴圈，每秒一次（自己控制頻率） | threadpool |
    | ``public()`` | ``/api/state``、SSE 的 ``hello``：回 None＝不放；放在最上層、key＝``name`` | 任何 |
    | ``routes(router, kit)`` | ``create_app``：路由掛在 ``/api/<prefix>/…``、一定要 token | — |
    | ``on_frame(t, hands, visible)`` | 鏡頭每一格（手勢庫與畫面都算完、**不**拿著 ``_det_lock``） | 鏡頭 |
    | ``filter_samples(t, samples)`` | 用手選、空中滑鼠拿到每隻手之前：回傳要給它們的（拿掉手在忙／暫停的手） | 鏡頭 |
    | ``skip_reason(action_id, source, hand)`` | 手勢觸發、要執行之前：回一個 code＝不執行（``SKIP_WHY`` 寫人話） | 鏡頭／server |
    | ``before_action(action, source)`` | 動作執行之前：回一句話＝**沒送出**（``ActionResult.skipped``，黃色、不是錯誤）；回 :class:`AskAgain`＝要再按一次 | action |
    | ``after_action(result, source)`` | 動作做完（成功、失敗、沒送出都會） | action |
    | ``on_ui(op, source)`` | 啟動器 ``show``／``hide`` 的一開始（還沒搶焦點、還沒收起） | 任何 |
    """

    name: str = ""                      # public_state 的 key（＝EXTENSIONS 的第一欄）
    prefix: str = ""                    # 路由前綴：/api/<prefix>/…；空的＝沒有路由
    ROUTES: tuple[tuple[tuple[str, ...], str, str], ...] = ()  # ((方法,), 相對路徑, 為什麼安全)
    SKIP_WHY: dict[str, str] = {}       # skip_reason 的 code → 人話（記一行 INFO、網頁的紀錄看得到）

    def __init__(self, rt: Any) -> None:
        self.rt = rt

    # ---- 生命週期
    def start(self) -> None:
        pass

    def shutdown(self) -> None:
        pass

    def on_config(self, new: "Config", old: "Config") -> None:
        pass

    def poll(self, now: float) -> None:
        pass

    # ---- 給網頁
    def public(self) -> dict[str, Any] | None:
        return None

    def routes(self, router: Any, kit: "RouteKit") -> None:
        pass

    # ---- 鏡頭執行緒
    def on_frame(self, t: float, hands: dict, visible: bool) -> None:
        pass

    def filter_samples(self, t: float, samples: dict) -> dict:
        return samples

    # ---- 手勢與動作
    def skip_reason(self, action_id: str | None, source: str, hand: str | None) -> str | None:
        return None

    def before_action(self, action: "Action", source: str) -> str | None:
        return None

    def after_action(self, result: "ActionResult", source: str) -> None:
        pass

    def on_ui(self, op: str, source: str) -> None:
        pass


@dataclass(frozen=True)
class RouteKit:
    """``routes(router, kit)`` 拿到的工具（跟 server.py 自己用的同一份，不用 import server）。"""

    json: Callable[..., Any]          # async：請求內容 → dict（不是 JSON 物件就 400）
    threadpool: Callable[..., Any]    # async：run_in_threadpool
    HTTPException: type
    JSONResponse: type


# ---------------------------------------------------------------- 設定畫面的寫入（settings.apply_ops 的掛載點）
# 核心的修改（put_action、set_bindings、set_section…）寫在 settings.py；v0.4.0 各包的修改（工具組的 hide／extra、精靈、
# 我的東西…）從自己的模組登記到這裡：fn(doc, op) 只改 tomlkit 文件，**不寫檔、不執行**——寫檔前照樣過同一個驗證器、
# 要版本、先備份（settings.Store.apply）。名字不能跟核心的撞。
SETTINGS_OPS: dict[str, Callable[[Any, dict], None]] = {}


def settings_op(name: str) -> Callable[[Callable[[Any, dict], None]], Callable[[Any, dict], None]]:
    """``@settings_op("kits_hide")``：登記一種設定的修改。同一個名字登記兩次＝程式寫錯了。"""
    def register(fn: Callable[[Any, dict], None]) -> Callable[[Any, dict], None]:
        if name in SETTINGS_OPS and SETTINGS_OPS[name] is not fn:
            raise ValueError(f"設定的修改 {name!r} 已經有人登記了")
        SETTINGS_OPS[name] = fn
        return fn
    return register


# 每一包一行：(名字＝public_state 的 key, 模組（裡面要有 make(rt) -> Extension）, 路由前綴, 負責的包)。
# 名字、前綴不能撞到核心已經用的（CORE_KEYS、CORE_PREFIXES）；tests/test_contract.py 釘住這張表。
EXTENSIONS: tuple[tuple[str, str, str, str], ...] = (
    ("presence", "gesture_toy.gestures.presence", "presence", "P1"),   # 手的狀態：關／暫停／對位／接手中、手在忙
    ("system", "gesture_toy.system", "system", "P3"),                  # 鎖定、睡眠、全螢幕遊戲、系統管理員的視窗、光圈
    ("kits", "gesture_toy.kits", "kits", "P5"),                        # 內建工具組、執行之後（after_run）
    ("controls", "gesture_toy.controls", "controls", "P10"),           # 操作與按鍵、[hotkeys]、小抄
    ("myfiles", "gesture_toy.myfiles", "myfiles", "P9"),               # 我的東西：連結與檔案（@files、票）
    ("history", "gesture_toy.history", "history", "P11"),              # 紀錄與隱私、導覽、[lock] 的位置
    ("calibrate", "gesture_toy.lab.calibrate", "calibrate", "P12"),    # 校正與空中滑鼠的教學
    ("wizard", "gesture_toy.wizard", "wizard", "P8"),                  # 新增工具的精靈：範本、推薦的手勢（只算、不寫）
)

# public_state 已經用掉的 key、核心路由已經用掉的前綴：擴充的名字不能撞
CORE_KEYS = frozenset({
    "version", "title", "config", "camera", "camera_supported", "camera_unsupported_reason", "camera_install",
    "fake_camera", "detector", "gestures", "gesture_meta", "notice", "settings", "shell", "platform", "hotkey_error",
    "locked", "panel", "air_mouse",
})
CORE_PREFIXES = frozenset({"state", "actions", "gestures", "settings", "icons", "camera", "lab", "media", "ui",
                           "perf", "events"})


class Registry:
    """runtime 手上的那一組擴充。只呼叫真的覆寫了那個方法的（沒覆寫的空殼每一格不花時間）。"""

    def __init__(self, exts: dict[str, Extension]) -> None:
        self.exts = exts
        self._has: dict[str, list[Extension]] = {}
        self._broken: set[tuple[str, str]] = set()
        for hook in ("start", "shutdown", "on_config", "poll", "public", "on_frame", "filter_samples",
                     "skip_reason", "before_action", "after_action", "on_ui"):
            base = getattr(Extension, hook)
            self._has[hook] = [e for e in exts.values() if getattr(type(e), hook) is not base]

    def __getitem__(self, name: str) -> Extension:
        return self.exts[name]

    def __contains__(self, name: str) -> bool:
        return name in self.exts

    def values(self):
        return self.exts.values()

    def wants(self, hook: str) -> bool:
        return bool(self._has.get(hook))

    def _fail(self, ext: Extension, hook: str) -> None:
        key = (ext.name, hook)
        if key not in self._broken:  # 同一包同一個掛載點只記一次完整的錯（鏡頭每秒 30 格）
            self._broken.add(key)
            log.exception("擴充 %s 的 %s 出錯（之後同樣的錯不再記完整的 traceback）", ext.name, hook)
        else:
            log.debug("擴充 %s 的 %s 又出錯", ext.name, hook, exc_info=True)

    def call(self, hook: str, *args: Any) -> None:
        for e in self._has.get(hook, ()):
            try:
                getattr(e, hook)(*args)
            except Exception:  # noqa: BLE001 — 一包壞掉不能拖垮鏡頭或 server
                self._fail(e, hook)

    def first(self, hook: str, *args: Any) -> Any:
        """第一個回傳不是 None 的（skip_reason、before_action）。照 EXTENSIONS 的順序。"""
        for e in self._has.get(hook, ()):
            try:
                got = getattr(e, hook)(*args)
            except Exception:  # noqa: BLE001
                self._fail(e, hook)
                continue
            if got is not None:
                return got
        return None

    def pipe(self, hook: str, value: Any, *args: Any) -> Any:
        """一包一包往下傳（filter_samples）：出錯的那一包當作沒改。"""
        for e in self._has.get(hook, ()):
            try:
                value = getattr(e, hook)(*args, value)
            except Exception:  # noqa: BLE001
                self._fail(e, hook)
        return value

    def public(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for e in self._has.get("public", ()):
            try:
                got = e.public()
            except Exception:  # noqa: BLE001
                self._fail(e, "public")
                continue
            if got is not None:
                out[e.name] = got
        return out

    def skip_text(self, code: str) -> str:
        for e in self.exts.values():
            if code in e.SKIP_WHY:
                return e.SKIP_WHY[code]
        return ""


def load(rt: Any, table: tuple[tuple[str, str, str, str], ...] = EXTENSIONS) -> Registry:
    """照 :data:`EXTENSIONS` 建每一包。模組不見了、``make`` 丟例外＝程式寫錯了：直接丟（測試會抓到），不默默略過。"""
    exts: dict[str, Extension] = {}
    for name, module, prefix, _owner in table:
        if name in CORE_KEYS or name in exts:
            raise ValueError(f"擴充的名字 {name!r} 撞到了")
        ext = importlib.import_module(module).make(rt)
        if not isinstance(ext, Extension):
            raise TypeError(f"{module}.make() 要回傳 hooks.Extension")
        ext.name, ext.prefix = name, prefix
        exts[name] = ext
    return Registry(exts)
