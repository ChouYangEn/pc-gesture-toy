"""動作分派：給一個 id，照設定檔裡那個動作的 type 去做。

這是 HTTP、手勢、全域快捷鍵三個入口共用的唯一一條路。它只認 id，
指令、網址、路徑永遠從設定檔來，不從呼叫端來。

v0.4.0（P5）：結果多一種「沒送出」（``ActionResult.skipped``；執行路上丟 :class:`NotSent`）；送給別的視窗的快捷鍵
照「執行之後」（``kits.after_run``）先收起啟動器再送。做完要不要收起不在這裡：``kits.KitsExt.after_action``。
S-A：留著的（``stay``）快捷鍵從啟動器按、啟動器又拿著焦點時，先把焦點還給原本的視窗再送、不收（``kitsend.stay_back``）；
``hide``＝整個藏起來（不是縮成一條）。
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


class NotSent(Exception):
    """「沒送出」（v0.4.0）：執行的路上發現這次**故意不送**（不支援、不是那個程式、要先確認…）——不是錯誤。

    在一個動作的執行路上任何地方丟它（平台層、媒體控制、之後的工具組），:meth:`Dispatcher.run` 就回
    ``ActionResult(ok=False, skipped=True, message=原因)``：網頁畫成黃色、啟動器不收、空中滑鼠不接手（契約 4.3）。
    執行**之前**就知道不送的，用 ``hooks.Extension.before_action`` 回一句話（runtime 建同一種結果）。"""


class UiController(Protocol):
    def ui_show(self, menu: str | None = None, source: str = "ui") -> None: ...
    def ui_hide(self, source: str = "ui", how: str = "collapse") -> None: ...  # how＝collapse｜hide（S-A）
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
    # 沒送出、在等人再按一次（``hooks.AskAgain``）：幾秒內再按才算（0＝不是這種）。網頁寫在那一列上、不跳提示
    confirm: float = 0.0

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
        self._hid: set[str] = set()  # 這一次送鍵之前先收起了啟動器的動作 id（沒做成要叫回來：S-A，3.6）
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
        except NotSent as exc:
            self._unhide(action, source)
            return self._result(action, source, False, str(exc), skipped=True)
        except PlatformError as exc:
            self._unhide(action, source)
            return self._result(action, source, False, str(exc))
        except Exception as exc:  # noqa: BLE001 — 一個動作壞掉不能拖垮整個程式
            log.exception("動作 %s 失敗", action_id)
            self._unhide(action, source)
            return self._result(action, source, False, f"失敗：{exc}")
        finally:
            with self._lock:
                self._running.discard(action_id)
                self._hid.discard(action_id)

    def _unhide(self, a: Action, source: str) -> None:
        """送鍵之前先收起了、結果沒送出或出錯：叫回來（顯示但不拿焦點），那一列才看得到原因、手還在選球（S-A，3.6）。"""
        if a.id not in self._hid:
            return
        try:
            self.ui.ui_show(source="after_run")
        except Exception:  # noqa: BLE001 — 叫不回來：原因照樣在紀錄與 toast
            log.exception("沒送出之後叫回啟動器失敗")

    def _hide_first(self, a: Action) -> str:
        """送鍵之前要不要先收起啟動器（3.2），要的話怎麼收（``collapse``｜``hide``；不收＝空字串）：舊的
        ``hide_first = true`` 照舊一定先收；其他的照「執行之後」——會收起的快捷鍵（送給別的視窗的）先收再送，
        前提是啟動器真的看得到、沒開著設定（kits.launcher_showing）。"""
        from . import kits

        how = kits.after_run(a, self.get_config())
        if a.hide_first:
            return "hide" if how == "hide" else "collapse"
        return how if how in ("collapse", "hide") and kits.launcher_showing(self.ui) else ""

    def _result(self, a: Action, source: str, ok: bool, message: str = "", **kw: Any) -> ActionResult:
        return ActionResult(ok=ok, action_id=a.id, label=a.label, action_type=a.type, source=source,
                            message=message, dry_run=self.platform.dry_run, **kw)

    def _run(self, a: Action, source: str) -> ActionResult:
        log.info("動作 %s（%s，來源 %s）", a.id, a.type, source)
        if a.type == "hotkey":
            from . import kitsend  # P6：讓開、還焦點、只有一個桌面（gesture_toy/kitsend.py）

            how = self._hide_first(a) if source == "ui" else ""
            if how:
                # 從選單按的：先把選單收起來、等它真的不見、把焦點還給你原本的視窗，快捷鍵才會送到那裡
                self._hid.add(a.id)
                kitsend.hide(self.ui, source, how)
                time.sleep(self.hide_delay)
                kitsend.hand_back(self.ui, self.platform, keys=a.keys)
            elif source == "ui":
                # 留著的（換分頁、捲頁、上一頁…）：啟動器不收；它拿著焦點的話（快捷鍵叫出的、用滑鼠點過它）先把焦點還回去（S-A）
                kitsend.stay_back(self.ui, self.platform, a.keys)
            self.platform.send_hotkey(list(a.keys))
            shown = " + ".join(keymod.display(k) for k in a.keys)
            return self._result(a, source, True, f"已送出 {shown}" + kitsend.note(self.platform, a.keys))

        if a.type == "mouse":
            # 內建的 mouse.*（P6）：滑鼠的側鍵，送到游標底下的視窗（gesture_toy/kitsend.py）
            from . import kitsend

            return self._result(a, source, True, kitsend.click(self, a, source))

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
            # 播放器不支援之類的「沒送出」（媒體控制的結果有 skipped 就照搬；沒有＝一般的成功／失敗）
            return self._result(a, source, r.ok, r.message, skipped=bool(getattr(r, "skipped", False)) and not r.ok)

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
