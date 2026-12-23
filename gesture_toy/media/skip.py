"""按 YouTube 自己的「略過」按鈕（只在 YouTube 已經讓你略過的時候）。

廣告照樣在背景播；**YouTube 自己出現「略過」按鈕之後**，用手勢／按鈕（``media.press_skip``）幫你按一下，
或打開 ``[media] auto_press_skip``（預設關）讓它出現時自動按一次。這裡**不**提早跳過廣告：不跳到結尾、不改速度、
不靜音、不擋、不注入腳本、不模擬人類的亂數延遲——唯一做的事是透過無障礙 API 按那顆 YouTube 自己的按鈕
（``platform/uia.py``：找到名字完全是 ``skip_names`` 其中一個的 Button，再 ``Invoke()``）。

一定不會按到別的：
- 只找 Chrome／Edge（等瀏覽器）裡**目前分頁是 YouTube**、而且 Windows 的媒體控制裡有它的那個視窗；
  先找播放器那一塊，只在裡面找；名字要**整個相等**（「Skip navigation」不會被當成「Skip」）。
- 按之前再確認一次：按鈕還在、名字對、按得下去、看得到；Windows 媒體控制裡那一個 session 的標題、長度
  跟找到按鈕的那一刻一樣（換成別的影片了就不按）。
- 自動按：只在 YouTube 在播的時候每秒看一次；同一個廣告只按一次（標題＋長度一樣的，``PER_AD`` 秒內不再按）；
  按過之後 ``COOLDOWN`` 秒內不再按。
"""

from __future__ import annotations

import logging
import threading
import time
from typing import TYPE_CHECKING, Any, Callable, Sequence

from . import apps
from .common import SessionInfo

if TYPE_CHECKING:  # pragma: no cover
    from .controller import MediaController, MediaResult

log = logging.getLogger(__name__)

# YouTube 的「略過」按鈕在常見介面語言的名字（無障礙名稱＝按鈕上的字）。設定檔 [media] skip_names 可以整組換掉
SKIP_NAMES: tuple[str, ...] = (
    "略過", "略過廣告", "跳過", "跳過廣告", "跳过", "跳过广告",
    "Skip", "Skip ad", "Skip ads",
    "スキップ", "広告をスキップ", "건너뛰기", "광고 건너뛰기",
    "Saltar", "Saltar anuncio", "Saltar anuncios", "Ignorer", "Ignorer l'annonce", "Überspringen", "Werbung überspringen",
)
# 影片播放器那一塊（有找到就只在裡面找按鈕）
PLAYER_NAMES: tuple[str, ...] = (
    "YouTube Video Player", "YouTube 影片播放器", "YouTube 视频播放器", "YouTube 動画プレーヤー", "YouTube 동영상 플레이어",
)
AUTO_NOTICE = ("只會按 YouTube 自己出現的『略過』按鈕；廣告一定先播到 YouTube 允許略過為止。"
               "自動按可能不符合 YouTube 的使用條款，預設關閉。")
NOTHING = "目前沒有可以略過的廣告"
INTERVAL = 1.0      # 自動按：YouTube 在播時多久看一次（秒）
IDLE = 2.5          # 沒有 YouTube 在播時多久看一次「有沒有 YouTube 在播」（只問 Windows 的媒體控制，不碰網頁）
COOLDOWN = 3.0      # 按過之後幾秒內不再按
PER_AD = 15.0       # 同一個廣告（標題＋長度一樣）幾秒內只按一次
MAX_NAMES = 32
MAX_NAME_LEN = 40


def fingerprint(s: SessionInfo) -> tuple:
    """「是不是同一段在播的東西」：app、標題、歌手、長度（換了影片、廣告播完就會變）。"""
    return (s.app_id, s.title, s.artist, round(s.duration or 0.0, 1))


class SkipPresser:
    def __init__(self, controller: "MediaController", finder, *, names: Sequence[str] = SKIP_NAMES,
                 publish: Callable[[dict], None] | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.controller = controller
        self.finder = finder
        self.names = tuple(names)
        self.publish = publish
        self.clock = clock
        self.auto = False
        self._last_press = -1e9
        self._last_fp: tuple | None = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ---------------------------------------------------------------- 找
    def candidates(self, sessions: list[SessionInfo], playing_only: bool = False) -> list[tuple[SessionInfo, Any]]:
        """可能有「略過」的地方：瀏覽器（有 YouTube 的快捷鍵＝apps.py 標了 site）的 session，配上它那個目前分頁是 YouTube 的視窗。
        控制中的那一個優先。"""
        windows = self.controller.windows
        if windows is None:
            return []
        target = self.controller._resolve(sessions)
        first = target.session.app_id if target is not None and target.session is not None else ""
        out = []
        for s in sorted(sessions, key=lambda x: x.app_id != first):
            spec = apps.match(s.app_id)
            if spec is None or not spec.site or (playing_only and s.status != "playing"):
                continue
            w = None
            if s.title:
                w = windows.find(spec.exes, (s.title,))
                if w is not None and spec.site.lower() not in w.title.lower():
                    w = None
            if w is None:
                w = windows.find(spec.exes, (spec.site,))
            if w is not None:
                out.append((s, w))
        return out

    def supported(self, sessions: list[SessionInfo]) -> bool:
        ok, _ = self.finder.available()
        return ok and any(apps.match(s.app_id) is not None and apps.match(s.app_id).site for s in sessions)

    def probe(self) -> dict[str, Any]:
        """``GET /api/media/skip``：現在有沒有可以按的「略過」（只看，不按）。"""
        ok, why = self.finder.available()
        if not ok:
            return {"available": False, "name": "", "reason": why}
        for s, w in self.candidates(self.controller._refresh()):
            if self.finder.find(w.handle, self.names, PLAYER_NAMES) is not None:
                return {"available": True, "name": self.controller.name_of(s.app_id), "reason": ""}
        return {"available": False, "name": "", "reason": ""}

    # ---------------------------------------------------------------- 按
    def press(self, *, auto: bool = False) -> "MediaResult":
        from .controller import MediaResult

        # 沒有可以按的、剛按過、播的東西換了：都是「沒送出」（說為什麼，不是錯誤；契約 4.3）
        ok, why = self.finder.available()
        if not ok:
            return MediaResult(False, "press_skip", why or NOTHING, "uia", skipped=True)
        with self._lock:
            now = self.clock()
            if auto and now - self._last_press < COOLDOWN:
                return MediaResult(False, "press_skip", "剛按過，等一下", "uia", skipped=True)
            for s, w in self.candidates(self.controller._refresh(), playing_only=auto):
                fp = fingerprint(s)
                if auto and fp == self._last_fp and now - self._last_press < PER_AD:
                    continue  # 這一段已經按過了
                button = self.finder.find(w.handle, self.names, PLAYER_NAMES)
                if button is None:
                    continue
                # 按之前再看一次 Windows 的媒體控制：還是同一段（標題、長度沒變）才按
                again = next((x for x in self.controller._refresh() if x.app_id == s.app_id), None)
                if again is None or fingerprint(again) != fp:
                    return MediaResult(False, "press_skip", "播的東西剛好換了，沒有按", "uia", skipped=True)
                if not self.finder.press(button, self.names):
                    return MediaResult(False, "press_skip", NOTHING, "uia", skipped=True)
                self._last_press, self._last_fp = self.clock(), fp
                name = self.controller.name_of(s.app_id)
                log.info("按了 %s 的「%s」（%s）", name, button.name, "自動" if auto else "手動")
                return MediaResult(True, "press_skip", f"{name}：按了 YouTube 的「{button.name}」", "uia", name)
        return MediaResult(False, "press_skip", NOTHING, "uia", skipped=True)

    def configure(self, config) -> None:
        """跟著 [media]：「略過」叫什麼名字、要不要自動按。"""
        self.names = tuple(config.skip_names) or SKIP_NAMES
        self.set_auto(config.auto_press_skip)

    # ---------------------------------------------------------------- 自動按
    def set_auto(self, on: bool) -> None:
        self.auto = bool(on)
        if self.auto and (self._thread is None or not self._thread.is_alive()):
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, name="media-skip", daemon=True)
            self._thread.start()
        elif not self.auto:
            self._stop.set()

    def tick(self) -> "MediaResult | None":
        """自動按的一次：沒有 YouTube 在播回 None（不碰網頁）；有的話找、找到就按。"""
        if not self.auto:
            return None
        sessions = self.controller._refresh()
        if not any(s.status == "playing" and apps.match(s.app_id) is not None and apps.match(s.app_id).site
                   for s in sessions):
            return None
        r = self.press(auto=True)
        if r.ok and self.publish is not None:
            self.publish({"type": "action", "ok": True, "action_id": "media.press_skip", "label": "自動按略過",
                          "action_type": "media", "source": "auto", "message": r.message, "output": None,
                          "exit_code": None, "ui": None, "dry_run": bool(getattr(self.finder, "dry_run", False))})
        return r

    def _busy(self) -> bool:
        return any(s.status == "playing" and apps.match(s.app_id) is not None and apps.match(s.app_id).site
                   for s in self.controller._last)

    def _loop(self) -> None:
        while not self._stop.is_set() and self.auto:
            try:
                self.tick()
            except Exception:  # noqa: BLE001 — 自動按壞一次不能讓它停掉
                log.exception("自動按略過失敗")
            self._stop.wait(INTERVAL if self._busy() else IDLE)

    def close(self) -> None:
        self.auto = False
        self._stop.set()
        try:
            self.finder.close()
        except Exception:  # noqa: BLE001
            log.exception("UI Automation 關不掉")
