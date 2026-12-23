"""工作階段與系統：鎖定、睡眠、安全桌面、全螢幕遊戲、系統管理員的視窗、前景視窗、游標旁的光圈（**P3**）。

設計：docs/plans/v040-experience.md 4.10、3.3、第 10 節第 2、18 條；camera-controller.md 4.1「指示」、4.10 第 7、8 條。
約定：docs/plans/v040-contract.md「P3」。平台相關的全部在 ``platform/``（``win32.py``、``overlay.py``）；這裡只決定「怎麼辦」。

| 情況 | 怎麼知道 | 怎麼辦 |
|---|---|---|
| 鎖定、切換使用者、睡眠 | ``platform.listen_session``（Windows：``WTSRegisterSessionNotification``、``WM_POWERBROADCAST``） | **關鏡頭**、停空中滑鼠（先放開按著的鍵）、藏光圈；手勢不執行（``session``）。不給關 |
| 解鎖、喚醒（兩個都回來了） | 同上 | 鏡頭回到鎖定前的樣子（開著、或還在安靜重試的＝開回來：:func:`camera_wanted`）；空中滑鼠**不**自己重開，``system`` 事件說「歡迎回來：鏡頭開了，手控電腦要再按一次」 |
| 安全桌面（UAC 的確認、Ctrl+Alt+Del） | ``platform.secure_desktop()``，每秒問一次 | 手勢不執行（``secure``）、用手選與空中滑鼠拿不到手（空中滑鼠自己暫停、放開按著的鍵）、藏光圈 |
| 全螢幕遊戲（獨佔的 D3D） | ``platform.fullscreen_state()``，每秒問一次 | ``[presence] pause_in_games``（預設開）：同上（``game``）、外殼的那一條藏起來、碰右邊不展開；離開後自己恢復 |
| 全螢幕影片、簡報 | 同上 | 手勢照常；外殼的那一條變細；手勢叫出不搶焦點（外殼本來就這樣，3.3） |
| 系統管理員的視窗在最前面 | ``platform.last_foreground().elevated``（權限等級比我們高、或打不開） | 送給它的快捷鍵＝**沒送出**（``ActionResult.skipped``＋人話），不假裝成功；媒體鍵、音量鍵不擋 |
| 游標底下是系統管理員的視窗 | ``platform.elevated_at(x, y)``（最多每 0.25 秒問一次） | 光圈變紅、旁邊寫「系統管理員：點不到」。**真的不按**是空中滑鼠（P2）在按下前問同一個方法 |

光圈：``overlay``（``platform/overlay.py`` 的 ``for_platform``）只有一個，別的包要畫就用 ``rt.ext["system"].overlay``。
:class:`Halo` 是最後一關：跟上一次一樣（位置、樣子）就不叫 overlay——**只有游標動了或樣子變了才畫**（鏡頭執行緒每格叫，CPU 要低）。
現在畫的是空中滑鼠（``rt.air``）的狀態；空中滑鼠（P2）加一個 ``halo_state() -> (state, label) | None`` 就換成它說的。

前景視窗（``foreground()``、``give_back_focus()``）：叫出啟動器之前記下來（``on_ui``），給 S-A「執行完把焦點還回去」、
P5／P6「最前面是不是瀏覽器」用。**標題、路徑只在記憶體**：不進 log、不寫檔、不放進 ``/api/state``。
"""

from __future__ import annotations

import logging
import math
import threading
import time
from types import SimpleNamespace
from typing import Any

from .hooks import Extension
from .platform import keys as keymod
from .platform import overlay as overlaymod

log = logging.getLogger(__name__)

SESSION = ("active", "locked", "asleep")                # 這個 Windows 工作階段現在
SESSION_EVENTS = ("lock", "unlock", "sleep", "resume")  # platform.listen_session 的 callback 收到的
FULLSCREEN = ("none", "video", "game")                  # platform.fullscreen_state()；不知道＝None（當成 none）

POLL_EVERY = 1.0          # 全螢幕、安全桌面多久問一次（server 的監看迴圈每秒叫一次 poll）
ELEVATED_EVERY = 0.25     # 光圈：游標底下是不是系統管理員的視窗，最多多久問一次
CAMERA_ON = ("starting", "watching")


def camera_wanted(state: dict) -> bool:
    """鏡頭「想開著」：開著、正在開，或**關著但有原因**——那是 P13 的安靜重試（開不到、被別的程式用著，每 30 秒再試；
    鏡頭的執行緒還在）。人自己關掉的是「關」而且沒有原因。鎖定前記下這個，解鎖時才知道要不要開回來。"""
    st = state.get("state")
    return st in CAMERA_ON or (st == "off" and bool(state.get("message")))
# 不是「送給最前面那個視窗」的鍵（系統處理的媒體鍵、音量鍵）：最前面是系統管理員的視窗也照送（要在 Windows 上驗）
GLOBAL_KEYS = frozenset({"mute", "volumedown", "volumeup", "nexttrack", "prevtrack", "mediastop", "playpause"})

WELCOME_AIR = "歡迎回來：鏡頭開了，手控電腦要再按一次"
WELCOME = "歡迎回來：鏡頭開了"
NOT_SENT_ELEVATED = "沒送出：最前面的視窗是系統管理員權限，Windows 不讓 GestureToy 送鍵給它"
HALO_ELEVATED = "系統管理員：點不到"
HALO_HINT = {"frame": "快出畫面了", "region": "到邊了", "burst": "點太快了"}


class Halo:
    """光圈要畫什麼的最後一關：位置、樣子跟上一次一樣就不叫 overlay。任何執行緒都可以叫（拿著自己的鎖叫 overlay：它不會等）。"""

    def __init__(self, overlay: overlaymod.Overlay) -> None:
        self.overlay = overlay
        self._lock = threading.Lock()
        self.shown: tuple[int, int, str, str] | None = None
        self.ringed: tuple | None = None  # S-B：畫著的「更多」環（(格子與字, 選了哪一格)）；None＝沒有

    def show(self, pos: tuple[int, int], state: str, label: str = "") -> None:
        key = (int(pos[0]), int(pos[1]), state, label)
        with self._lock:
            if key == self.shown:
                return
            self.overlay.show(*key)
            self.shown = key

    def ring(self, slots: dict[str, str] | None, selected: str | None = None) -> None:
        """「更多」環（S-B）：跟上一次一樣就不叫 overlay；None＝收起環（光圈照舊）。"""
        key = None if not slots else (tuple(sorted(slots.items())), selected)
        with self._lock:
            if key == self.ringed:
                return
            self.overlay.ring(dict(slots) if slots else None, selected)
            self.ringed = key

    def hide(self) -> None:
        with self._lock:
            if self.shown is None and self.ringed is None:
                return
            self.shown = self.ringed = None
            self.overlay.hide()

    def close(self) -> None:
        with self._lock:
            self.shown = self.ringed = None
            self.overlay.close()


class SystemExt(Extension):
    SKIP_WHY = {
        "game": "全螢幕遊戲中：手勢先暫停",
        "elevated": "最前面是系統管理員的視窗：Windows 不讓 GestureToy 送鍵給它",
        "session": "電腦鎖定中",
        "secure": "Windows 的安全畫面（UAC 的確認、Ctrl+Alt+Del）：手勢先暫停",
    }

    def __init__(self, rt: Any) -> None:
        super().__init__(rt)
        self.platform = rt.platform
        self._lock = threading.RLock()  # 工作階段的通知一件一件做（鎖定 → 解鎖不能交錯）
        self.locked = False
        self.asleep = False
        self.fullscreen = "none"
        self.secure = False
        self._was: dict[str, bool] | None = None  # 鎖定／睡眠之前：鏡頭開著嗎、空中滑鼠開著嗎
        self._stop_session = None
        self._polled = -math.inf
        self._fg = None                            # 叫出啟動器之前的前景視窗（只在記憶體）
        self._elev: tuple[Any, float, bool | None] = (None, -math.inf, None)  # 光圈：(位置, 什麼時候問的, 答案)
        self.overlay = overlaymod.for_platform(rt.platform)
        self.halo = Halo(self.overlay)

    # ------------------------------------------------------------ 狀態

    @property
    def session(self) -> str:
        return "locked" if self.locked else "asleep" if self.asleep else "active"

    def pause_in_games(self) -> bool:
        presence = getattr(self.rt.config, "presence", None)
        return bool(getattr(presence, "pause_in_games", True))

    def paused_code(self) -> str | None:
        """手勢、用手選、空中滑鼠現在為什麼全部暫停（``SKIP_WHY`` 的 code）；None＝照常。"""
        if self.locked or self.asleep:
            return "session"
        if self.secure:
            return "secure"
        if self.fullscreen == "game" and self.pause_in_games():
            return "game"
        return None

    def public(self) -> dict[str, Any]:
        return {"session": self.session, "fullscreen": self.fullscreen}

    def _publish(self, reason: str = "") -> None:
        code = self.paused_code()
        self.rt.hub.publish({"type": "system", "session": self.session, "fullscreen": self.fullscreen,
                             "reason": reason or (self.SKIP_WHY.get(code, "") if code else ""),
                             "secure": self.secure, "paused": code is not None, "code": code or ""})

    def _shell_mode(self) -> str:
        """外殼的那一條：遊戲而且要暫停＝藏起來；全螢幕（影片、或不暫停的遊戲）＝變細；其他＝照常。"""
        if self.paused_code() == "game":
            return "game"
        return "video" if self.fullscreen in ("video", "game") else "none"

    def _tell_shell(self) -> None:
        shell = getattr(self.rt, "shell", None)
        fn = getattr(shell, "set_fullscreen", None)
        if fn is not None:
            try:
                fn(self._shell_mode())
            except Exception:  # noqa: BLE001 — 外殼擺不好只是不好看
                log.exception("外殼跟著全螢幕調整失敗")

    # ------------------------------------------------------------ 生命週期

    def start(self) -> None:
        self._stop_session = self.platform.listen_session(self.on_session)
        if self._stop_session is None:
            log.info("這個平台收不到鎖定、睡眠的通知：鎖定時鏡頭不會自己關")

    def shutdown(self) -> None:
        stop, self._stop_session = self._stop_session, None
        if stop is not None:
            try:
                stop()
            except Exception:  # noqa: BLE001
                log.exception("停止工作階段的通知失敗")
        self.halo.close()

    def on_config(self, new: Any, old: Any) -> None:
        was = getattr(getattr(old, "presence", None), "pause_in_games", True)
        now = getattr(getattr(new, "presence", None), "pause_in_games", True)
        if was != now and self.fullscreen == "game":
            self._tell_shell()
            self._publish()

    # ------------------------------------------------------------ 鎖定、睡眠（平台的執行緒；dry-run 是 emit_session 的那一條）

    def on_session(self, kind: str) -> None:
        if kind not in SESSION_EVENTS:
            log.warning("不認得的工作階段通知：%s", kind)
            return
        rt = self.rt
        with self._lock:
            before = self.session
            if kind in ("lock", "sleep"):
                if self._was is None:  # 第一次：記下鎖定前的樣子（睡眠時又鎖定、鎖定時又睡眠都不覆蓋）
                    self._was = {"camera": camera_wanted(rt.camera_state), "air": bool(rt.air.active)}
                if kind == "lock":
                    self.locked = True
                else:
                    self.asleep = True
                # 鎖著的電腦前面不該有鏡頭開著；按著的鍵一定放開（空中滑鼠停下來時先放開）
                self.halo.hide()
                rt.air_mouse_stop("session")
                # 重試中的（關＋原因）也要停：不然它 30 秒後會在鎖定畫面前面把鏡頭打開
                if rt.camera_state.get("state") != "off" or rt.camera_state.get("message"):
                    rt.camera_off()
                log.info("工作階段：%s（%s）：鏡頭關了、空中滑鼠停了", self.session, kind)
                self._publish()
                return
            if kind == "unlock":
                self.locked = False
            else:
                self.asleep = False
            if self.session != "active":
                if self.session != before:
                    self._publish()
                return
            was, self._was = self._was, None
            if before == "active" or was is None:
                return  # 重複的解鎖、沒睡就醒（例如兩種喚醒都來了）：沒有要還原的
            reason = ""
            if was["camera"]:
                rt.camera_on()  # 開不到（喚醒後裝置還沒好）：鏡頭自己的重試會接手
                reason = WELCOME_AIR if was["air"] else WELCOME
            self._polled = -math.inf  # 回來之後下一次 poll 馬上看全螢幕
            log.info("工作階段：回來了（%s）%s", kind, "，鏡頭重新開" if was["camera"] else "")
            self._publish(reason)

    # ------------------------------------------------------------ 全螢幕、安全桌面（server 的監看迴圈，每秒）

    def poll(self, now: float) -> None:
        if now - self._polled >= POLL_EVERY and self.session == "active":
            self._polled = now
            self.check()
        self._update_halo()  # 空中滑鼠停了、鏡頭沒有新的一格：光圈也要收

    def check(self) -> bool:
        """問一次平台：全螢幕、安全桌面。有變化就推 ``system`` 事件、跟外殼說；回傳有沒有變。"""
        fs = self.platform.fullscreen_state()
        sec = self.platform.secure_desktop()
        fs = fs if fs in FULLSCREEN else "none"  # 不知道＝照常（不能因為讀不到就把手勢全部停掉）
        sec = bool(sec)
        with self._lock:
            if (fs, sec) == (self.fullscreen, self.secure):
                return False
            self.fullscreen, self.secure = fs, sec
            code = self.paused_code()
        if code is not None:
            self.halo.hide()
        log.info("系統：全螢幕 %s、安全桌面 %s%s", fs, "是" if sec else "否", f"（手勢暫停：{code}）" if code else "")
        self._tell_shell()
        self._publish()
        return True

    # ------------------------------------------------------------ 手勢、用手選、空中滑鼠

    def skip_reason(self, action_id: str | None, source: str, hand: str | None) -> str | None:
        if source == "simulate":
            return None  # 設定畫面的「試試」：人就在電腦前面按的
        return self.paused_code()

    def filter_samples(self, t: float, samples: dict) -> dict:
        # 暫停時用手選、空中滑鼠拿不到手：空中滑鼠自己變成暫停、放開按著的鍵（不用碰它的程式）
        return {} if self.paused_code() else samples

    def on_frame(self, t: float, hands: dict, visible: bool) -> None:
        self._update_halo()

    # ------------------------------------------------------------ 動作

    def before_action(self, action: Any, source: str) -> str | None:
        """送給最前面那個視窗的快捷鍵：它是系統管理員的視窗＝沒送出（Windows 會默默丟掉，不能假裝成功）。
        不知道（``elevated`` 是 None、讀不到前景）＝照送（0.3.0 的行為）。"""
        if source == "simulate" or getattr(action, "type", "") != "hotkey":
            return None
        keys = [(keymod.lookup(k) or SimpleNamespace(name=k)).name for k in getattr(action, "keys", ())]
        if not keys or all(k in GLOBAL_KEYS for k in keys):
            return None
        fg = self.target()
        if fg is not None and fg.elevated:
            return NOT_SENT_ELEVATED
        return None

    def _is_own(self, fg: Any) -> bool:
        from .runtime import WINDOW_TITLE  # 這裡才 import：runtime 載入擴充時 system 還沒載完

        title = getattr(fg, "title", "") or ""
        return title == WINDOW_TITLE or title.startswith(WINDOW_TITLE + " - ")

    def _read_foreground(self) -> Any:
        try:
            fg = self.platform.last_foreground()
        except Exception:  # noqa: BLE001 — 讀不到＝不知道
            log.debug("讀不到前景視窗", exc_info=True)
            return None
        return None if fg is None or self._is_own(fg) else fg

    def target(self) -> Any:
        """快捷鍵會送到哪個視窗：現在最前面的（不是我們的）；我們在最前面＝叫出之前的那一個。
        ``kitsend.target``（P6：工具組的鍵送給誰）也問這裡——同一條規則只有一份。只在記憶體，不要寫進 log。"""
        return self._read_foreground() or self._fg

    def on_ui(self, op: str, source: str) -> None:
        if op == "show":
            self.remember()

    def remember(self) -> None:
        """叫出啟動器之前（還沒搶焦點）：記下現在最前面的視窗。"""
        fg = self._read_foreground()
        if fg is not None:
            self._fg = fg

    def foreground(self) -> Any:
        """叫出啟動器之前在最前面的視窗（``platform.base.Foreground``）；不知道＝None。只在記憶體，不要寫進 log。"""
        return self._fg

    def give_back_focus(self) -> bool:
        """把焦點還給叫出之前的視窗（S-A：送快捷鍵之前）。做到了回 True；不知道是哪一個、它不在了＝False。"""
        fg = self._fg
        if fg is None:
            return False
        try:
            return bool(self.platform.restore_foreground(fg))
        except Exception:  # noqa: BLE001
            log.exception("把焦點還回去失敗")
            return False

    # ------------------------------------------------------------ 光圈

    def halo_want(self) -> tuple[str, str] | None:
        """光圈現在該是什麼樣子（``overlay.STATES`` 之一＋小字）；None＝不畫。"""
        if self.paused_code():
            return None
        air = getattr(self.rt, "air", None)
        if air is None or not air.active:
            return None
        if getattr(self.rt.config.air_mouse, "overlay", True) is False:  # [air_mouse] overlay = false（P2 的設定）
            return None
        # S-A：啟動器展開、手在選球（游標定在原地）、剛收起：光圈跟一個指示說同一件事（接手中・選／滑鼠），
        # 不是空中滑鼠自己的「暫停」；「游標先停在這裡」「游標回來了」各寫兩次（handoff.Handoff.halo）
        handoff = getattr(self.rt, "handoff", None)
        said = handoff.halo() if handoff is not None else None
        if said is not None:
            return said
        custom = getattr(air, "halo_state", None)
        if callable(custom):
            return custom()
        hint = getattr(air, "hint", "")
        if air.paused:
            return ("blocked", HALO_HINT["burst"]) if hint == "burst" else ("paused", "")
        if hint in ("frame", "region"):
            return ("warn", HALO_HINT[hint])
        if getattr(air, "dragging", False):
            return ("dragging", "")
        return ("engaged", "")

    def _elevated_under(self, pos: tuple[int, int]) -> bool:
        now = time.monotonic()
        _at, when, answer = self._elev
        if now - when < ELEVATED_EVERY:
            return bool(answer)  # 問太快了：沿用上一次的（游標底下的視窗不會一格一格換）
        try:
            answer = self.platform.elevated_at(*pos)
        except Exception:  # noqa: BLE001
            answer = None
        self._elev = (pos, now, answer)
        return bool(answer)

    def _update_halo(self) -> None:
        want = self.halo_want()
        if want is None:
            self.halo.hide()
            return
        try:
            pos = self.platform.cursor_pos()
        except Exception:  # noqa: BLE001
            pos = None
        if pos is None:  # 讀不到游標（安全桌面、鎖定）
            self.halo.hide()
            return
        state, label = want
        if state in ("engaged", "dragging", "pressed") and self._elevated_under(pos):
            state, label = "blocked", HALO_ELEVATED
        self.halo.show(pos, state, label)
        ring = getattr(self.rt.air, "halo_ring", None)  # S-B：「更多」環的八格（空中滑鼠說開著才畫）
        got = ring() if callable(ring) and state == "ring" else None
        self.halo.ring(*(got or (None, None)))


def make(rt: Any) -> Extension:
    return SystemExt(rt)
