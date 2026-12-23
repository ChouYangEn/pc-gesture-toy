"""動作分派：給一個 id，照設定檔裡那個動作的 type 去做。

這是 HTTP、手勢、全域快捷鍵三個入口共用的唯一一條路。它只認 id，
指令、網址、路徑永遠從設定檔來，不從呼叫端來。
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import asdict, dataclass
from typing import Any, Callable, Protocol

from .config import Action, Config, expand_path
from .platform import Platform, PlatformError
from .platform import browsers as browsermod
from .platform import keys as keymod

log = logging.getLogger(__name__)

SOURCES = ("ui", "gesture", "hotkey")


class UnknownAction(KeyError):
    pass


class UiController(Protocol):
    def ui_show(self, menu: str | None = None, source: str = "ui") -> None: ...
    def ui_hide(self, source: str = "ui") -> None: ...
    def ui_toggle(self, source: str = "ui") -> None: ...
    def ui_lock(self, source: str = "ui") -> None: ...
    def ui_panel(self, panel: str, source: str = "ui") -> None: ...


@dataclass
class ActionResult:
    ok: bool
    action_id: str
    label: str
    action_type: str
    source: str
    message: str = ""
    output: str | None = None
    exit_code: int | None = None
    ui: dict[str, Any] | None = None
    dry_run: bool = False
    # v0.4.0（P0 的契約）：**沒送出**——不是錯誤，是故意不送（最前面不是瀏覽器、系統管理員的視窗、播放器不支援…；3.6）。
    # 一定跟 ok=False 一起；message 說為什麼。網頁畫成黃色（data-state="skipped"），啟動器不收、空中滑鼠不接手。
    skipped: bool = False

    def public(self) -> dict[str, Any]:
        return asdict(self)


class Dispatcher:
    def __init__(self, platform: Platform, ui: UiController, get_config: Callable[[], Config],
                 hide_delay: float = 0.25) -> None:
        self.platform = platform
        self.ui = ui
        self.get_config = get_config
        self.hide_delay = hide_delay
        self._lock = threading.Lock()
        self._running: set[str] = set()
        self.media = None  # 媒體控制（gesture_toy/media.MediaController）；runtime 接上，type = "media" 的內建動作用它

    def run(self, action_id: str, source: str = "ui") -> ActionResult:
        action = self.get_config().action(action_id)
        if action is None:
            raise UnknownAction(action_id)
        with self._lock:
            if action_id in self._running:
                return self._result(action, source, False, "上一次還在執行，等它跑完")
            self._running.add(action_id)
        try:
            return self._run(action, source)
        except PlatformError as exc:
            return self._result(action, source, False, str(exc))
        except Exception as exc:  # noqa: BLE001 — 一個動作壞掉不能拖垮整個程式
            log.exception("動作 %s 失敗", action_id)
            return self._result(action, source, False, f"失敗：{exc}")
        finally:
            with self._lock:
                self._running.discard(action_id)

    def _result(self, a: Action, source: str, ok: bool, message: str = "", **kw: Any) -> ActionResult:
        return ActionResult(ok=ok, action_id=a.id, label=a.label, action_type=a.type, source=source,
                            message=message, dry_run=self.platform.dry_run, **kw)

    def _run(self, a: Action, source: str) -> ActionResult:
        log.info("動作 %s（%s，來源 %s）", a.id, a.type, source)
        if a.type == "hotkey":
            if a.hide_first and source == "ui":
                # 從選單按的：先把選單收起來，快捷鍵才會送到你原本的視窗
                self.ui.ui_hide(source)
                time.sleep(self.hide_delay)
            self.platform.send_hotkey(list(a.keys))
            shown = " + ".join(keymod.display(k) for k in a.keys)
            return self._result(a, source, True, f"已送出 {shown}")

        if a.type == "command":
            cwd = expand_path(a.cwd) if a.cwd else None
            r = self.platform.run_command(list(a.argv), cwd=cwd, mode=a.mode, timeout=a.timeout,
                                          encoding=a.encoding)
            return self._result(a, source, r.ok, r.message,
                                output=r.output if a.mode == "capture" else None,
                                exit_code=r.exit_code)

        if a.type == "url":
            self.platform.open_url(a.url, browser=a.browser, profile=a.profile, private=a.private)
            if a.browser == "default":
                return self._result(a, source, True, "已開啟")
            return self._result(a, source, True, "已用 " + browsermod.describe(a.browser, a.profile, a.private) + " 開啟")

        if a.type == "open":
            self.platform.open_path(expand_path(a.path))
            return self._result(a, source, True, "已開啟")

        if a.type == "menu":
            if source != "ui":
                self.ui.ui_show(menu=a.id, source=source)
            return self._result(a, source, True, "", ui={"open_menu": a.id})

        if a.type == "media":
            # 內建的 media.*：控制正在播的 YouTube／Spotify…（先用 Windows 的媒體控制，做不到才退；→ media/controller.py）
            if self.media is None:
                return self._result(a, source, False, "媒體控制沒有接上")
            r = self.media.run(a.op, source=source)
            return self._result(a, source, r.ok, r.message)

        if a.type == "ui":
            if a.op == "show":
                self.ui.ui_show(source=source)
            elif a.op == "hide":
                self.ui.ui_hide(source=source)
            elif a.op == "lock":
                self.ui.ui_lock(source=source)
            elif a.op in ("box", "practice"):
                self.ui.ui_panel(a.op, source=source)
            else:
                self.ui.ui_toggle(source=source)
            return self._result(a, source, True, "", ui={"op": a.op})

        return self._result(a, source, False, f"不認得的動作類型：{a.type}")
