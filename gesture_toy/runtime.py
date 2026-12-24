"""把設定、平台、動作、鏡頭、偵測器、手勢庫、事件綁在一起的那一個物件。

網頁（server.py）、鏡頭執行緒、全域快捷鍵都只跟這裡講話。

手勢的分工（→ ``gestures/link.py``）：鏡頭每一格先給 ``HandTracker``（兩隻手的武裝動畫、沒滑成的原因、捏、指標、骨架），
再給手勢庫 ``GestureEngine``；**只有手勢庫的 fire 會去執行動作**，所以一個動作只會觸發一次。
兩者都不是執行緒安全的：鏡頭執行緒（每格）與 server 執行緒（錄自訂手勢、改設定）共用 ``_det_lock``。
"""

from __future__ import annotations

import logging
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any

from . import __version__, hooks, paths
from . import handoff as handoffmod
from . import config as configmod
from . import packs as packmod
from .actions import ActionResult, Dispatcher
from .config import Config, ConfigError
from .events import EventHub
from .gestures.camera import CameraWorker, FakeCameraWorker, camera_support, needs_restart
from .gestures.capture import Pacer
from .gestures import link, registry
from .gestures.hands import HANDS, HandTracker
from .gestures.landmarks import HandFrame
from .gestures.library import CustomError, GestureEngine, RecordingError
from .gestures.library.custom import ID_RE as CUSTOM_ID_RE
from .gestures.navgate import PinchGate
from .gestures.navigator import Navigator, is_snap, samples_from
from .lab import air_mouse as airmod
from .lab import more as airmore
from .lab.air_mouse import AirMouse
from .perf import PerfMonitor
from .platform import Platform, PlatformError
from .platform import mouse as mousemod

log = logging.getLogger(__name__)

WINDOW_TITLE = "GestureToy ✦ Launcher"  # 跟 web/index.html 的 <title> 一致；找視窗靠它
DOCK_WAIT = 20.0               # 開瀏覽器之後最多等幾秒，等視窗出現再把它貼到右邊
DETECTOR_PUSH_INTERVAL = 0.1   # 偵測器狀態最多 10 次／秒推給網頁
LANDMARK_PUSH_INTERVAL = 1 / 15  # 骨架最多 15 次／秒
PUSH_SLACK = 0.004             # 比上面早這麼多也算到了：30 fps 的兩格是 0.0666…，差一點點就要等第三格（骨架只剩 10 次／秒）
CUSTOM_NAME_MAX = 24             # 自訂手勢的名字最多幾個字
CAMERA_JOIN_TIMEOUT = 3.0        # 關／重開鏡頭時等舊的執行緒放開裝置多久（卡在驅動裡的話，新的會在 DEVICE_GATE 前等它）
# 工具列導覽的這幾個動作＝那隻手真的在操作工具列（還沒動過的捏讓給手勢庫，所以 start 不算）：它進行中的武裝作廢
NAV_TAKES_HAND = ("move", "page", "activate", "summon")
# 一次捏結束（end）的這幾種原因也算操作過工具列：選過、換過頁、進入了、展開了、捏住一陣子、捏著動了一點才放開（放開不進入）——
# 放開之後把手移開不能變成滑動。收起來時捏一下又放開（hidden）、手剛伸進畫面（settle）、手出了畫面（lost）、
# 讓給手勢庫（gesture）、被關掉的（off）不算：那不是在操作，不能吃掉接著的上滑（tests/test_summon.py）
NAV_END_TAKES = ("move", "page", "done", "summoned", "held", "drag")
# 手勢觸發了、綁的動作卻沒執行：為什麼（記一行 INFO、網頁的紀錄看得到；比 code 不比字）
SKIP_WHY = {
    "practice": "練習場開著：只練習、不執行",
    "settings": "設定開著：手勢只顯示、不執行",
    "lock": "暫停手勢中：只有「繼續」的那個手勢會執行",
    "nav": "這隻手正在操作工具列",
    "cooldown": "剛觸發過，還在冷卻",
    # S-A：執行完讓開之後，選球的最後一下、收手不會又把啟動器叫出來（handoff.SUMMON_QUIET）
    "just_hid": "剛執行完、啟動器剛收起：先不叫出來（免得選球的最後一下又把它叫回來）",
}
PACK_POLL = 2.0                  # 擴充組的程式開著嗎：最多每幾秒問一次（只問視窗標題）
MISS_FIELDS = ("direction", "distance", "palms", "need", "seconds", "limit", "max_time", "short_cm", "held")  # miss 事件帶給網頁的數字


def _stroke_tried(ev) -> bool:
    """手勢庫的事件：這隻手剛滑完一筆（觸發了、沒滑成、或武裝時間到時正在試）。"""
    if ev.name != "clutch" or ev.phase != "end":
        return False
    reason = ev.data.get("reason")
    return reason in ("fired", "missed", "spent") or (reason in ("timeout", "lost") and "miss" in ev.data)


class GestureError(Exception):
    """錄自訂手勢、改自訂手勢時給網頁的錯誤（server 換成 HTTP 狀態碼）。"""

    def __init__(self, message: str, status: int = 409, **extra: Any) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.extra = extra


class _Sink:
    """一個鏡頭執行緒專用的入口；舊的執行緒（已經被換掉的）講話一律忽略。"""

    def __init__(self, rt: "Runtime", gen: int) -> None:
        self.rt, self.gen = rt, gen

    def on_frame(self, t: float, hands) -> None:
        if self.gen == self.rt._camera_gen:
            self.rt._on_frame(t, hands)

    def on_status(self, state: str, message: str = "") -> None:
        if self.gen == self.rt._camera_gen:
            self.rt._set_camera_state(state, message)


class Runtime:
    def __init__(self, cfg: Config, platform: Platform, *, token: str, port: int, home: Path,
                 fake_camera: bool = False, gestures_dir: Path | None = None) -> None:
        self.config = cfg
        self.platform = platform
        self.token = token
        self.port = port
        self.home = home
        self.fake_camera = fake_camera
        self.hub = EventHub()
        self.dispatcher = Dispatcher(platform, self, lambda: self.config)
        self.executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="action")
        # 媒體控制（gesture_toy/media）：第一次用到才連 Windows 的媒體控制；有變化（換歌、暫停）推 media 事件
        from . import media as mediamod

        self.media = mediamod.make(platform, cfg.media, publish=self.hub.publish,
                                   listening=lambda: self.hub.client_count > 0,
                                   media_menus=lambda: mediamod.media_orbs(self.config))
        self.dispatcher.media = self.media

        self.perf = PerfMonitor()  # 每一段花多久（設定的「效能」頁、--perf；gesture_toy/perf.py）
        # 鏡頭一次只有一個：開、關、重開都拿著這把鎖做完（關＝叫停＋等它放開裝置），中間不會有別人插進來開第二個
        self._cam_lock = threading.Lock()
        self._camera: CameraWorker | FakeCameraWorker | None = None
        self._config_lock = threading.RLock()  # 套用設定一次一個（設定畫面存檔與檔案監看會同時看到同一次改動）
        self._camera_gen = 0
        self.camera_state: dict[str, Any] = {"state": "off", "message": ""}

        self._det_lock = threading.Lock()  # HandTracker 與手勢庫共用：鏡頭執行緒每格、server 執行緒錄製／改設定
        self.detector = HandTracker(cfg.detector, mirror=cfg.camera.mirror)  # 最多兩隻手：畫面用（武裝動畫、捏、指標）
        self.gestures_dir = gestures_dir or paths.gestures_dir()  # 自己錄的手勢（%APPDATA%\GestureToy\gestures）
        self.engine = GestureEngine(link.engine_config(cfg.detector, cfg.gesture_params), custom_dir=self.gestures_dir,
                                    enabled=link.enabled_for(cfg.bindings))
        if self.engine.custom_errors:
            log.warning("有自訂手勢讀不了：%s", "；".join(self.engine.custom_errors))
        self.locked = False  # 手勢鎖：雙手張開停住（ui.lock）切換；鎖著時手勢不執行任何動作
        # 用手操作工具列（捏住上下選、快速捏一下進入）：只送 nav 事件給網頁，不執行動作（gestures/navigator.py）
        self.navigator = Navigator(cfg.navigation)
        self.pinch_gate = PinchGate()   # 哪一次捏是故意的（滑動途中手指靠在一起的不算；gestures/navgate.py）
        self._nav_held: list = []       # 捏的試用期裡先扣著的導覽事件
        self._nav_took: dict[str, float] = {}  # 導覽真的拿走這隻手到什麼時候（inf＝還在這一次捏裡）
        # 實驗室：空中滑鼠（預設關；lab/air_mouse.py）。真的動游標的只有 platform/mouse.py
        self.air = AirMouse(cfg.air_mouse, mousemod.for_platform(platform))
        self.air.set_pinch(cfg.detector.pinch_on, cfg.detector.pinch_off)  # 校正寫的 [gestures] pinch_on／pinch_off 也管空中滑鼠
        # S-A：這隻手現在在選球還是當游標（啟動器展開＝選、收起＝游標）；每一格算一次，用手選、空中滑鼠、presence 都讀它
        self.handoff = handoffmod.Handoff()
        self._quiet_shown = False  # 瀏覽器視窗：手勢、滑鼠碰邊叫出的（顯示但不拿焦點）——不在前景也算看得到
        self._air_hotkey_stop = None
        self._air_esc_stop = None
        self.air_hotkey_error = ""
        self._air_both_until = -1.0  # 這之前看到的「雙手張開」是用來停空中滑鼠的：不要同時把手勢鎖上
        self.ring_keys = airmore.RingKeys(self)  # S-B：「更多」環開著的那幾秒，方向鍵與 Enter 是全域的（選格、送出）
        self.camera_forced = False   # --camera on：就算模型還沒下載也開（會下載一次）
        # --camera on｜off（這次開／關、不改設定檔）：(要的, 設定檔當時寫的)。設定重新載入（任何一次存檔、檔案監看）照樣算數，
        # 直到設定檔的 [camera] enabled 自己變了（人明確改了鏡頭的設定）——override_camera、_keep_camera_override
        self._camera_override: tuple[bool, bool] | None = None
        self._last_detector_push = 0.0
        self._detector_sent: dict | None = None  # 上一次推給網頁的 detector（不含時鐘）：一樣就不再推
        self._last_landmark_push = 0.0
        self._hand_visible = False
        self._n_hands = 0

        from .camera_install import CameraInstaller  # 放在這裡：它 import doctor，doctor 又會回頭找 runtime
        from .icons import IconStore
        from .settings import Store

        self.notice = ""  # 第一次啟動、設定檔搬家之類要告訴人的一句話（網頁顯示一次）
        self.store = Store(cfg.source) if cfg.source else None
        self.icons = IconStore((cfg.source.parent if cfg.source else home) / "icons")
        self.pick_path = None  # 原生的「選檔案」視窗（webview 外殼或 tkinter）；沒有就 None

        self.installer = CameraInstaller(
            publish=self.hub.publish, model_dir=home / "models",
            model_path=lambda: self.config.camera.model_path, on_done=self.camera_on,
        )

        # 擴充組（內建的 config/packs＋你匯入的 packs/；匯入、拿掉時 reload_packs）與偵測的結果（只給畫面用）
        self.packs = packmod.load_all()
        self.pack_status: dict[str, bool | None] = {}
        self._pack_polled = float("-inf")

        self.shell = None    # 原生視窗的外殼（shell/webview.py）；None＝瀏覽器視窗（下面的老路）
        self.panel = "none"  # 網頁現在開著哪個大畫面：none｜settings｜practice｜box（外殼看這個決定要不要自動收起）

        self.ui_visible = True
        self._own_window = False  # 我們自己開的 --app 視窗（不是一般分頁）：只有這種才可以貼到右邊
        self._hotkey_stop = None
        self.hotkey_error = ""
        self._config_mtime = self._mtime()

        # v0.4.0 的每一包（gesture_toy/hooks.py；docs/plans/v040-contract.md「掛載點」）：放在最後，它們拿得到上面的全部
        self.ext = hooks.load(self)

    # ------------------------------------------------------------ 基本

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/?token={self.token}"

    def public_state(self) -> dict[str, Any]:
        ok, why = (True, "") if self.fake_camera else camera_support()
        with self._det_lock:
            snap = self.detector.snapshot(time.monotonic())
            snap["lib"] = self.engine.snapshot()
            meta = self._gesture_meta()
        return {
            "version": __version__,
            "title": WINDOW_TITLE,
            "config": self.config_public(),
            "camera": self.camera_state,
            "camera_supported": ok,
            "camera_unsupported_reason": why,
            "camera_install": self.installer.public(),
            "fake_camera": self.fake_camera,
            "detector": snap,
            "gestures": [g.name for g in registry.all_gestures() if g.bindable],
            "gesture_meta": meta,
            "notice": self.notice,
            "settings": {"writable": self.store.writable()[0] if self.store else False},
            "shell": self.shell.public() if self.shell else {"name": "browser", "mode": "expanded",
                                                              "dock": self.config.app.dock},
            "platform": {"name": self.platform.name, "dry_run": self.platform.dry_run},
            "hotkey_error": self.hotkey_error,
            "locked": self.locked,
            "panel": self.panel,
            "air_mouse": self.air_public(),
            # v0.4.0：每一包自己的狀態放在最上層，key＝它的名字（presence、system…；hooks.CORE_KEYS 擋撞名）
            **self.ext.public(),
        }

    # ------------------------------------------------------------ 擴充組（gesture_toy/packs.py）

    def config_public(self) -> dict[str, Any]:
        """給網頁的設定＋擴充組偵測的結果（球的說明寫「執行中」、沒在跑時「開它」標亮）。設定本身不動。"""
        return packmod.decorate(self.config.public(), self.packs, self.pack_status)

    def poll_packs(self, now: float | None = None) -> bool:
        """server 的監看迴圈每秒叫一次；最多每 PACK_POLL 秒真的問一次平台。變了才推 ``packs`` 事件給網頁。"""
        now = time.monotonic() if now is None else now
        if now - self._pack_polled < PACK_POLL:
            return False
        self._pack_polled = now
        status = packmod.status_of(self.packs, self.config, self.platform)
        if status == self.pack_status:
            return False
        self.pack_status = status
        self.hub.publish({"type": "packs", "packs": status, "config": self.config_public()})
        return True

    def packs_public(self) -> list[dict[str, Any]]:
        return packmod.listing(self.packs, self.config, self.pack_status)

    def reload_packs(self) -> None:
        """匯入或拿掉一組之後：重讀內建＋你匯入的擴充組（偵測下一輪就跟上）。"""
        self.packs = packmod.load_all()
        self._pack_polled = float("-inf")

    def start(self) -> None:
        self._register_hotkey()
        self._register_air_hotkey()
        if self.fake_camera or self.camera_forced:
            self.camera_on()
        elif self.config.camera.enabled:
            ready, why = self.camera_ready()
            if ready:
                self.camera_on()
            else:  # 照常啟動：狀態球說「未安裝」，按鏡頭開關一鍵安裝（跟以前一樣）
                log.info("啟動時不開鏡頭：%s", why)
        self.ext.call("start")

    def override_camera(self, on: bool, file_enabled: bool) -> None:
        """``--camera on｜off``：這次開／關鏡頭、不改設定檔（``file_enabled``＝設定檔寫的 ``[camera] enabled``）。

        以前只管啟動那一刻：第一次存設定（第一次的工具組選擇、任何一次存檔）重新載入，設定檔的 ``enabled = true`` 又回來、鏡頭就開了。
        現在每次載入都照這個，直到設定檔的 ``[camera] enabled`` 跟當時不一樣（人明確改了）。"""
        self._camera_override = (bool(on), bool(file_enabled))
        self.config = replace(self.config, camera=replace(self.config.camera, enabled=bool(on)))

    def _keep_camera_override(self, new: Config) -> Config:
        """重新載入的設定：還在 ``--camera`` 的這一次裡就照它；設定檔的 ``[camera] enabled`` 變了＝人改了，以後照設定檔。"""
        if self._camera_override is None:
            return new
        on, file_enabled = self._camera_override
        if new.camera.enabled != file_enabled:
            log.info("設定檔的 [camera] enabled 改了：不再照 --camera %s", "on" if on else "off")
            self._camera_override = None
            return new
        return new if new.camera.enabled == on else replace(new, camera=replace(new.camera, enabled=on))

    def poll_extensions(self, now: float | None = None) -> None:
        """server 的監看迴圈每秒叫一次：每一包自己決定多久真的做一次（hooks.Extension.poll）。"""
        self.ext.call("poll", time.monotonic() if now is None else now)

    def camera_ready(self) -> tuple[bool, str]:
        """啟動就開鏡頭的條件：鏡頭套件裝好了、手部模型已經在本機（安裝版包在裡面）。啟動時不會為了它連網下載。"""
        ok, why = camera_support()
        if not ok:
            return False, why
        from .gestures.model import model_ready

        if not model_ready(self.home / "models", self.config.camera.model_path):
            return False, "手部模型還沒下載（第一次按鏡頭開關時下載，約 7.8 MB）"
        return True, ""

    def shutdown(self) -> None:
        self.ext.call("shutdown")  # 先讓每一包收尾（放開按著的鍵、停掉自己的執行緒），再關空中滑鼠、鏡頭
        self.air_mouse_stop("shutdown")
        self.ring_keys.close()
        self.media.close()
        self.camera_off()
        if self._hotkey_stop:
            self._hotkey_stop()
            self._hotkey_stop = None
        if self._air_hotkey_stop:
            self._air_hotkey_stop()
            self._air_hotkey_stop = None
        self.hub.close()
        self.executor.shutdown(wait=False, cancel_futures=True)

    # ------------------------------------------------------------ 視窗

    def open_window(self) -> str:
        app = self.config.app
        if self.shell is not None:
            return self.shell.name  # 原生視窗一開始就在了
        if app.browser == "none":
            return "none"
        used = self.platform.launch_browser(
            self.url, browser=app.browser, window=app.window,
            profile_dir=str(self.home / "browser-profile"), sidebar_width=app.sidebar_width,
        )
        log.info("開啟啟動器視窗（%s）", used)
        # 退回成預設瀏覽器的一般分頁時，那個視窗是你平常的瀏覽器：絕對不能去搬它、縮它
        self._own_window = used not in ("default", "none")
        if self._own_window and app.window == "sidebar" and self.platform.supports_windows:
            threading.Thread(target=self._dock_when_ready, name="dock-window", daemon=True).start()
        return used

    def _dock_when_ready(self, wait: float = DOCK_WAIT, step: float = 0.25) -> bool:
        """瀏覽器第一次開可能要好幾秒；等標題變成我們的（頁面載入了）再貼齊右邊。"""
        end = time.monotonic() + wait
        while True:
            try:
                if self.platform.dock_window(WINDOW_TITLE, self.config.app.sidebar_width):
                    return True
            except Exception:  # noqa: BLE001 — 貼不齊只是不好看，不能拖垮啟動
                log.exception("側邊欄貼齊失敗")
                return False
            if time.monotonic() >= end:
                log.warning("等不到啟動器視窗出現，側邊欄沒有貼齊")
                return False
            time.sleep(step)

    def ui_show(self, menu: str | None = None, source: str = "ui") -> None:
        self.ext.call("on_ui", "show", source)  # 還沒搶焦點：P3 在這裡記下 last_foreground
        # 手勢叫的、可是已經開著（例如上滑）：畫面不會變，網頁要另外給一個「收到了」（球閃一下、紀錄說「選單已經開著」）
        already = menu is None and source == "gesture" and self._showing()
        was = self.ui_visible
        self.ui_visible = True
        if not was:
            self._panel_visibility_changed()
        ev = {"type": "ui", "op": "show", "menu": menu, "source": source}
        if already:
            ev["already"] = True
            log.info("叫出選單（來源 %s）：選單已經開著", source)
        if self.shell is not None:
            # 先把視窗擺回來（SetWindowPos，很快；已經開著也再擺一次）、網頁馬上播「升起來」，最後才搶焦點：
            # 搶焦點要跟 Windows 的前景鎖周旋（20～60 ms），不擋在「看得到」前面（docs/research.md「效能」）
            self.shell.expand(source, focus=False)
            self.hub.publish(ev)
            self.shell.focus(source)
            return
        self.hub.publish(ev)
        if self.platform.supports_windows:
            if not self._raise_window(source):
                self.open_window()
            elif self._own_window and self.config.app.window == "sidebar":
                # 每次叫出來都重新貼齊：換過解析度、接了螢幕、被拖走都會回到右邊
                try:
                    self.platform.dock_window(WINDOW_TITLE, self.config.app.sidebar_width)
                except Exception:  # noqa: BLE001
                    log.exception("側邊欄貼齊失敗")
        elif self.hub.client_count == 0:
            self.open_window()

    def _raise_window(self, source: str) -> bool:
        """瀏覽器視窗（沒有原生外殼）叫出來：快捷鍵、系統匣、點的＝搶焦點（要用方向鍵）；手勢、滑鼠碰邊、空中滑鼠＝
        **顯示但不拿焦點**（3.3：你原本的視窗還是前景，送鍵、打字都照常到它；跟原生外殼同一張表 ``FOCUS_SOURCES``）。
        回傳視窗在不在（不在＝要重開一個）。"""
        from .shell.webview import FOCUS_SOURCES  # 這裡才 import：shell 用到 runtime 的 WINDOW_TITLE

        if source not in FOCUS_SOURCES:
            try:
                if self.platform.show_without_focus(WINDOW_TITLE):
                    self._quiet_shown = True
                    return True
            except Exception:  # noqa: BLE001 — 叫不回來（不拿焦點的話）：照 0.3.0 搶焦點
                log.debug("顯示但不拿焦點失敗", exc_info=True)
        self._quiet_shown = False
        return self.platform.focus_window(WINDOW_TITLE)

    def _showing(self) -> bool:
        """啟動器現在真的看得到（叫出來會不會有變化）。瀏覽器視窗：要在前景才算（縮小、被蓋住的叫出來會變）——
        手勢、滑鼠碰邊叫出的（顯示但不拿焦點，:meth:`_raise_window`）不在前景也算，直到收起。"""
        if self.shell is not None:
            return self.shell.is_visible()
        if self.platform.supports_windows:
            if self._quiet_shown and self.ui_visible:
                return True
            try:
                return self.platform.is_window_foreground(WINDOW_TITLE)
            except Exception:  # noqa: BLE001 — 問不到就當作看不到（照常叫出來）
                return False
        return self.ui_visible and self.hub.client_count > 0

    def _launcher_expanded(self) -> bool:
        """手要不要選球（S-A，鏡頭執行緒每一格問：只看記憶體、不問平台）：叫了收起（``ui_visible``）就算收起——
        原生外殼「沉下去」的 0.28 秒不用等；外殼自己收起來（滑鼠離開）也算。"""
        return self.ui_visible and self._ui_visible()

    def ui_hide(self, source: str = "ui", how: str = "collapse") -> None:
        """收起啟動器。``how``：``collapse``＝照 ``[app] dock`` 縮成一條／系統匣；``hide``＝**整個藏起來**（連那一條光也不留，
        直到下次叫出；``after_run = "hide"``，給簡報、全螢幕用；S-A）。"""
        self.ext.call("on_ui", "hide", source)
        was = self.ui_visible
        self.ui_visible = False
        self._quiet_shown = False
        if was:
            self._panel_visibility_changed()
        ev = {"type": "ui", "op": "hide", "source": source}
        if how == "hide":
            ev["how"] = "hide"
        self.hub.publish(ev)
        if self.shell is not None:
            # 網頁先沉下去，外殼再縮成一條／藏到系統匣（hide＝整個藏起來）
            if how == "hide":
                self.shell.collapse(source, full=True)
            else:
                self.shell.collapse(source)
            return
        self.platform.minimize_window(WINDOW_TITLE)

    def set_panel(self, panel: str) -> None:
        if panel != self.panel:
            log.info("畫面：%s → %s", self.panel, panel)
        self.panel = panel
        self._sync_engine()  # 練習場：所有手勢都評估（但不執行）；離開就回到只評估有綁的
        shell = getattr(self, "shell", None)
        if shell is not None and hasattr(shell, "set_panel"):
            shell.set_panel(panel)

    def panel_shown(self) -> str:
        """看得到的大畫面：開著但啟動器收起來了（快捷鍵收的）就不算——收起來的練習場、設定不該擋住叫出來的手勢。"""
        return self.panel if self.ui_visible else "none"

    def _panel_visibility_changed(self) -> None:
        if self.panel != "none":
            self._sync_engine()  # 練習場收起來了：回到只評估有綁的；叫出來：又是全部

    def _skip_reason(self, action_id: str | None, source: str = "gesture", hand: str | None = None) -> str | None:
        """這個綁定現在為什麼不執行（None＝照常執行）。設定畫面自己的「試試」（source＝simulate）照舊會執行。
        核心的原因先查；再問每一包（手在忙、遊戲中…；hooks.Extension.skip_reason）。"""
        panel = self.panel_shown()
        if panel == "practice" or (panel == "settings" and source != "simulate"):
            return panel
        if self.locked and action_id != "ui.lock":
            return "lock"
        if action_id:
            return self.ext.first("skip_reason", action_id, source, hand)
        return None

    def skip_text(self, code: str | None) -> str:
        """不執行的原因的人話：核心的 SKIP_WHY，再來是每一包自己的（比 code 不比字）。"""
        if not code:
            return ""
        return SKIP_WHY.get(code) or self.ext.skip_text(code)

    def ui_toggle(self, source: str = "ui") -> None:
        if self.shell is not None:
            visible = self.shell.is_visible()
        elif self.platform.supports_windows:
            visible = self._showing()
        else:
            visible = self.ui_visible
        if visible:
            self.ui_hide(source)
        else:
            self.ui_show(source=source)

    def _register_hotkey(self) -> None:
        if self._hotkey_stop:
            self._hotkey_stop()
            self._hotkey_stop = None
        keys = self.config.app.summon_hotkey
        self.hotkey_error = ""
        if not keys:
            return
        try:
            self._hotkey_stop = self.platform.start_hotkey_listener(
                keys, lambda: self.executor.submit(self.ui_toggle, "hotkey")
            )
        except PlatformError as exc:
            self.hotkey_error = str(exc)
            log.warning("%s", exc)

    # ------------------------------------------------------------ 動作

    def run_action(self, action_id: str, source: str = "ui", fire_id: int | None = None) -> ActionResult:
        action = self.config.action(action_id)
        # v0.4.0：每一包可以在執行之前說「這次不送」（最前面不是瀏覽器、系統管理員的視窗…）＝沒送出，不是錯誤
        why = self.ext.first("before_action", action, source) if action is not None else None
        if why:
            result = ActionResult(ok=False, action_id=action.id, label=action.label, action_type=action.type,
                                  source=source, message=str(why), dry_run=self.platform.dry_run, skipped=True,
                                  confirm=float(getattr(why, "seconds", 0.0)))  # hooks.AskAgain：要再按一次
        else:
            result = self.dispatcher.run(action_id, source)
        if fire_id is not None:
            self.perf.action_done(fire_id)  # 手勢觸發的：判完 → 動作做完花多久
        if not result.ok:
            log.info("動作 %s %s（來源 %s）：%s", action_id, "沒送出" if result.skipped else "沒做成", source,
                     result.message)
        ev = result.public()
        if ev.get("output") and len(ev["output"]) > 4000:
            ev["output"] = ev["output"][:4000] + "\n…"
        self.hub.publish({"type": "action", **ev})
        self.ext.call("after_action", result, source)
        return result

    def handle_gesture(self, gesture: str, source: str = "gesture", blur: bool = False,
                       hand: str | None = None, skip: str | None = None, fire_id: int | None = None) -> str | None:
        """一個手勢（不管是鏡頭看到的還是模擬的）→ 查綁定 → 執行。名字用正式名稱（舊名字 swipe_up 也收）。

        - 練習場、設定開著（而且看得到）時：只告訴網頁「看到了什麼」，**不執行**（練習、改綁定的時候不該真的切桌面）。
        - 手勢鎖著時：只有綁到 ui.lock 的手勢（預設是雙手張開停住）會執行，其他都不做。
        - ``skip``：鏡頭那一層已經決定不執行（這隻手正在操作工具列、空中滑鼠）。

        有綁動作卻沒執行的，記一行 INFO（「上滑被略過：這隻手正在操作工具列」），網頁的紀錄也寫原因（``why``）。
        """
        gesture = registry.canonical(gesture)
        action_id = self.config.resolve_binding(gesture, hand)
        action = self.config.action(action_id) if action_id else None
        why = skip or self._skip_reason(action_id, source, hand)
        practice = why == "practice"
        locked = self.locked and action_id != "ui.lock"
        name = self.gesture_name(gesture)
        self.hub.publish({
            "type": "gesture", "gesture": gesture, "name": name, "hand": hand,
            "action": action_id, "label": action.label if action else "", "source": source, "blur": blur,
            "practice": practice, "locked": locked, "suppressed": why, "why": self.skip_text(why),
        })
        if not action_id:
            return action_id
        if why:
            log.info("%s%s被略過：%s（綁的是 %s）", {"left": "左手", "right": "右手"}.get(hand or "", ""), name,
                     self.skip_text(why) or why, action_id)
        else:
            self.executor.submit(self.run_action, action_id, source, fire_id)
        return action_id

    def ui_lock(self, source: str = "ui") -> None:
        """手勢鎖：開／關。鎖著的時候鏡頭還開著（才看得到解鎖的手勢），但手勢不做任何事（空中滑鼠也停）。"""
        self.locked = not self.locked
        if self.locked:
            self.air_mouse_stop("lock")
        log.info("手勢鎖：%s（來源 %s）", "鎖上" if self.locked else "解開", source)
        self.hub.publish({"type": "lock", "locked": self.locked, "source": source})

    def ui_panel(self, panel: str, source: str = "ui") -> None:
        """叫出啟動器並打開一個大畫面（練習場、手勢盒）。"""
        self.ui_show(source=source)
        self.hub.publish({"type": "ui", "op": "panel", "panel": panel, "source": source})

    # ------------------------------------------------------------ 鏡頭

    def camera_on(self) -> dict[str, Any]:
        with self._cam_lock:
            return self._start_camera()

    def camera_off(self) -> dict[str, Any]:
        with self._cam_lock:
            self._stop_camera()
            self._drop_recording()
            self._set_camera_state("off", "")
            self.hub.publish({"type": "landmarks", "points": None})
        return self.camera_state

    def camera_restart(self) -> dict[str, Any]:
        """鏡頭的設定改了：舊的停下來、**等它放開裝置**，再開新的。同一把鎖裡做完，中間不會有第二個打開同一支鏡頭。

        鏡頭本來就沒開（沒按開、設定裡關著）就什麼都不做；出錯停下來的算「想開著」，用新設定再試一次。
        """
        with self._cam_lock:
            if self._camera is None:
                return self.camera_state
            self._stop_camera()
            self._drop_recording()
            self.hub.publish({"type": "landmarks", "points": None})
            return self._start_camera()

    def _start_camera(self) -> dict[str, Any]:
        """呼叫的人拿著 ``_cam_lock``。還活著（開著、重試中）就不開第二個。"""
        if self._camera is not None and self._camera.is_alive():
            # P13：在等「每 30 秒安靜地再試」的那一個（狀態是關＋原因）：按鏡頭開關＝現在就試（camera.CameraWorker.retry_now）
            getattr(self._camera, "retry_now", lambda: False)()
            return self.camera_state
        if not self.fake_camera:
            ok, why = camera_support()
            if not ok:
                self._set_camera_state("unavailable", why)
                return self.camera_state
        self._stop_camera()  # 出錯停下來的那個：確定結束了、舊的話不算
        self._camera_gen += 1
        sink = _Sink(self, self._camera_gen)
        with self._det_lock:
            self.detector = HandTracker(self.config.detector, mirror=self.config.camera.mirror)
            self.engine.reset()
        if self.fake_camera:
            self._camera = FakeCameraWorker(sink, perf=self.perf)
        else:
            self._camera = CameraWorker(self.config.camera, self.home / "models", sink, perf=self.perf,
                                        pacer=Pacer(needed=self.hands_needed))
        self._set_camera_state("starting", "")
        self._camera.start()
        return self.camera_state

    def _stop_camera(self) -> None:
        """叫停現在的鏡頭執行緒、等它結束（放開裝置）。呼叫的人拿著 ``_cam_lock``。"""
        cam, self._camera = self._camera, None
        self._camera_gen += 1  # 舊執行緒之後講的話都不算
        if cam is None:
            return
        cam.stop()
        if cam is threading.current_thread() or not cam.is_alive():
            return
        cam.join(CAMERA_JOIN_TIMEOUT)
        if cam.is_alive():
            log.warning("舊的鏡頭執行緒 %.0f 秒內沒有結束（卡在驅動裡？）；下一次打開會先等它放開鏡頭",
                        CAMERA_JOIN_TIMEOUT)

    def _drop_recording(self) -> None:
        with self._det_lock:
            recording = self.engine.recorder is not None
            if recording:
                self.engine.cancel_recording()  # 沒有鏡頭就錄不了：錄到一半的丟掉（設定畫面會說）
        if recording:
            self.hub.publish({"type": "recording", "state": "cancelled", "message": "鏡頭關了，這次錄製取消了"})

    def _set_camera_state(self, state: str, message: str = "") -> None:
        self.camera_state = {"state": state, "message": message}
        self.hub.publish({"type": "camera", **self.camera_state})
        if state in ("off", "error", "unavailable"):
            self.air_mouse_stop("camera")  # 空中滑鼠：沒有鏡頭就不會有手回來，「暫停」會騙人：停下來（先放開按著的鍵）

    def hands_needed(self) -> bool:
        """有沒有東西要用鏡頭裡的手（推論執行緒問：都沒有就降到每秒幾格，capture.Pacer）。"""
        cfg = self.config
        return bool(cfg.bindings or cfg.navigation.enabled or self.panel != "none" or self.air.active
                    or self.engine.recorder is not None)

    def _on_frame(self, t: float, hands) -> None:
        """鏡頭的一格：0～2 隻手（舊的寫法：一隻手或 None 也收）。``t``＝拍到的時間。量這一格的 Python 花多久。"""
        t_in = time.monotonic()
        try:
            self._frame(t, hands)
        finally:
            self.perf.pipeline((time.monotonic() - t_in) * 1000)

    def _frame(self, t: float, hands) -> None:
        if hands is None:
            hands = []
        elif isinstance(hands, HandFrame):
            hands = [hands]
        with self._det_lock:
            # 1) 畫面用：武裝動畫、沒滑成的原因、捏、指標（它看到的滑動、雙手張開不執行：交給手勢庫）
            events = self.detector.update(t, hands)
            # 2) 手勢庫：唯一會觸發動作的地方（只評估有綁的手勢；練習場全部；錄自訂手勢時什麼都不觸發）
            lib_events = self.engine.update(link.to_frame(t, self.detector.last))
            fired = [e for e in lib_events if e.phase == "fire"]
            tried = {e.hand for e in lib_events if _stroke_tried(e)}  # 剛滑完一筆（成或沒成）的手
            # 滑成了、可是這隻手剛觸發過（冷卻中）：手勢庫不 fire，這裡記下來說為什麼
            cooling = [e for e in lib_events if e.name == "clutch" and e.phase == "end" and e.data.get("reason") == "spent"
                       and e.data.get("cooling")]
            # 給網頁的快照最多 10 次／秒、骨架最多 15 次／秒：不推的那一格不算（鏡頭可能每秒 30 格）
            push = bool(events or fired) or t - self._last_detector_push >= DETECTOR_PUSH_INTERVAL - PUSH_SLACK
            n_hands = len(self.detector.last) if self.config.camera.preview or self.panel != "none" else 0
            draw = n_hands > 0 and (t - self._last_landmark_push >= LANDMARK_PUSH_INTERVAL - PUSH_SLACK
                                    or n_hands != self._n_hands)
            snap = self.detector.snapshot(t) if push or draw else {}
            if push:
                snap["lib"] = self.engine.snapshot()
            info = self.detector.hand_info() if draw else []
            # 3) 用手操作工具列、空中滑鼠要的每隻手的樣子（只有要用的時候才算）
            samples = samples_from(self.detector) if self.config.navigation.enabled or self.air.active else {}
            palms = {h: (f.palm_center, f.palm_size) for h, f in self.detector.last.items()} if samples else {}
            recording = self.engine.recorder is not None
            seen = dict(self.detector.last) if self.ext.wants("on_frame") else None
        self.perf.gesture_events(lib_events)  # 武裝的漏斗、沒滑成的原因（「要試好幾次」先看這裡）
        # S-A：這隻手現在在選球還是當游標（啟動器展開＝選、收起＝游標）。先算好：presence 的指示、下面的用手選與空中滑鼠都讀它
        self._hand_role(t, recording)
        # v0.4.0：每一包看這一格（手的狀態 P1…），再決定哪些手給用手選與空中滑鼠（手在忙、暫停的手拿掉）
        if seen is not None:
            self.ext.call("on_frame", t, seen, self._ui_visible())
        raw = samples  # S-B：兩手縮放的另一隻手從這裡拿（presence 給空中滑鼠的只有擁有者那一隻）
        if samples or self.air.active:  # 空中滑鼠開著時沒有手也問（P1：跟丟的那幾格補上凍住的手＝拖曳寬限）
            samples = self.ext.pipe("filter_samples", samples, t)
        both = any(e.kind == "gesture" and e.gesture == "both_palms" for e in events)
        fired, skipped = self._hands_ui(t, samples, both, fired, recording, palms, tried, raw)
        for ev in fired:
            hand = ev.hand if ev.hand in HANDS else None
            fid = self.perf.fired(ev.name, hand, self.config.resolve_binding(registry.canonical(ev.name), hand), t,
                                  ev.data)
            self.handle_gesture(ev.name, "gesture", blur=bool(ev.data.get("blur")), hand=hand, fire_id=fid)
        for ev, why in skipped:
            self.handle_gesture(ev.name, "gesture", blur=bool(ev.data.get("blur")),
                                hand=ev.hand if ev.hand in HANDS else None, skip=why)
        if self.panel_shown() != "practice":  # 練習場把每個 gesture 事件都算成一次 ✓：冷卻中的不送給它
            for ev in cooling:
                self.handle_gesture(ev.data["gesture"], "gesture", hand=ev.hand if ev.hand in HANDS else None,
                                    skip="cooldown")
        for ev in events:
            hand = ev.data.get("hand")
            if ev.kind == "pinch_start":
                self.hub.publish({"type": "pinch", "hand": hand, "down": True})
            elif ev.kind == "pinch_end":
                # snap＝快速捏一下（手勢盒只在這種放開時執行；跟工具列同一條規則 navigator.is_snap）
                d = ev.data
                quick = (d.get("reason") != "lost" and "held" in d
                         and is_snap(self.config.navigation, d["held"], d["moved"], d["settled"]))
                self.hub.publish({"type": "pinch", "hand": hand, "down": False, "snap": quick})
            elif ev.kind == "miss":
                # 練習場的提示：為什麼沒滑成、差多少（distance＝門檻的幾成、short_cm、seconds／limit…）
                self.hub.publish({"type": "miss", "hand": hand, "reason": ev.reason,
                                  **{k: v for k, v in ev.data.items() if k in MISS_FIELDS}})
        if push:
            self._last_detector_push = t
            # 跟上一次推的一模一樣（沒有手、沒在倒數：只有手勢庫的時鐘 lib.t 在走）就不推——鏡頭開著、沒有手是最常見的狀態，
            # 以前照樣每秒 10 筆，網頁就每秒重畫 10 次（tests/test_perf_budget.py）
            same = {**snap, "lib": {k: v for k, v in snap["lib"].items() if k != "t"}, "locked": self.locked}
            if events or fired or same != self._detector_sent:
                self._detector_sent = same
                self.hub.publish({"type": "detector", **snap, "locked": self.locked,
                                  "events": [e.kind for e in events],
                                  "hand_events": [{"kind": e.kind, "hand": e.data.get("hand")} for e in events],
                                  "fired": [{"gesture": e.name, "hand": e.hand} for e in fired]})
        if not n_hands:
            self._n_hands = 0
            if self._hand_visible:
                self._hand_visible = False
                self.hub.publish({"type": "landmarks", "points": None, "hands": []})
            return
        if draw:
            self._last_landmark_push = t
            self._hand_visible = True
            self._n_hands = len(info)
            lead = next((h for h in info if h["hand"] == snap.get("lead")), info[0])
            # 只送座標（每隻手 21 個點、指標、有沒有捏），從來不送影像
            self.hub.publish({"type": "landmarks", "points": lead["points"], "hands": info,
                              "aspect": round(hands[0].aspect, 4) if hands else 4 / 3})

    # ------------------------------------------------------------ 用手操作工具列、空中滑鼠

    def _ui_visible(self) -> bool:
        if self.shell is not None:
            return self.shell.is_visible()
        return self.ui_visible

    def nav_possible(self, recording: bool | None = None) -> bool:
        """這時候能不能用手選（捏住選球）：``[navigation] enabled``、沒暫停手勢、沒在錄手勢、沒有大畫面、不是 --fake-camera
        （合成的手的捏會把焦點亂點）。空中滑鼠開著也可以——啟動器展開時它讓位（S-A，:mod:`handoff`）。
        presence 的 ``_context`` 用同一個條件（指示說「選」還是「滑鼠」）。"""
        if recording is None:
            recording = self.engine.recorder is not None
        return bool(self.config.navigation.enabled and not self.locked and not recording and self.panel_shown() == "none"
                    and not self.fake_camera)

    def _hand_role(self, t: float, recording: bool) -> str:
        """鏡頭執行緒每一格：算 S-A 的 role（``handoff.ROLES``），換了就告訴網頁（橫幅「游標先停在這裡」「游標回來了」）。"""
        air = bool(self.air.active)
        role = self.handoff.step(t, air=air, expanded=self._launcher_expanded(), nav=self.nav_possible(recording))
        moved = self.handoff.switched
        if air and moved is not None and "nav" in moved:
            op = "yield" if role == "nav" else "back"
            log.info("手控電腦：%s", "啟動器展開，手在選球（游標先停在這裡）" if op == "yield" else "啟動器收起，手回到游標")
            self.hub.publish({"type": "air_mouse", "op": op, "active": True, "paused": self.air.paused,
                              "hint": self.air.hint, "yielded": self.handoff.yielded, "role": role})
        return role

    def _hands_ui(self, t: float, samples: dict, both: bool, fired: list, recording: bool,
                  palms: dict | None = None, tried: set | None = None, raw: dict | None = None) -> tuple[list, list]:
        """鏡頭執行緒每一格：空中滑鼠、工具列導覽。回傳 (還要執行的手勢, [(不執行的手勢, 原因)])：
        正在操作的那隻手的手勢不執行（原因記下來，網頁的紀錄看得到）。"""
        skipped: list = []
        role = self.handoff.role  # S-A：選（nav）／剛收起（guard）／游標（mouse）／都不是（""）
        # 1) 空中滑鼠（實驗室）：雙手張開停住＝停（那一下不要同時把手勢鎖上）
        if self.air.active:
            if both or any(e.name == "two.both_open" for e in fired):
                self._air_both_until = t + 1.5
                self.air_mouse_stop("both_palms")
            elif recording or self.locked:
                self.air_mouse_stop("recording" if recording else "lock")
            elif role == "mouse":
                # S-B：兩手縮放的另一隻手（過了 presence 的規則才有：不在忙、不在講話、不是遠的手）
                other = airmore.zoom_partner(self, raw) if samples and raw else None
                for ev in self.air.update(t, samples, other=other):
                    self._air_event(ev)
            else:
                # 啟動器展開（手在選球）、剛收起的 0.4 秒：讓位＝暫停，不是停止。不給它手：按著的鍵放開、待送的點取消、
                # 游標定在原地；回來時它從游標現在的位置相對接著走、還捏著的要先放開（lab/air_mouse.py「接著移」）
                for ev in self.air.update(t, {}):
                    self._air_event(ev)
                if samples and hasattr(self.air, "last_seen"):
                    self.air.last_seen = t  # 手在（在選球）：不是「很久沒看到手」（[air_mouse] idle_off 不算這一段）
        if t < self._air_both_until:
            fired = [e for e in fired if e.name != "two.both_open"]  # 那一下是「停空中滑鼠」（自己有 air_mouse stop 事件）
        # 2) 工具列：鎖著、看得到別的畫面（設定、練習場、手勢盒）、錄手勢時都不導覽；--fake-camera 的合成手也不導覽
        #    （示範裡的捏會把焦點亂點、甚至把鏡頭關掉）。空中滑鼠開著時只有啟動器展開才導覽（S-A：handoff 的 role）
        nav_on = role == "nav"
        # 剛從游標換成選球：這一刻還捏著的（例如正拿空中滑鼠點那一條光）不算導覽，放開再捏才算
        held = [h for h in HANDS if getattr(samples.get(h), "pinching", False)] if (
            nav_on and self.air.active and self.handoff.switched is not None) else []
        if nav_on:
            # 只有故意的捏才給導覽（滑動途中手指靠在一起的不算；gestures/navgate.py）。
            # 剛滑完一筆（成或沒成）的手：收手時手指放鬆的那一下不算捏
            for hand in tried or ():
                if self.pinch_gate.fired(hand, t):
                    self._drop_pinch(hand, "stroke")
            gated = self.pinch_gate.update(t, samples, palms or {})
            for hand in held:
                self.pinch_gate.spoil(hand, "handoff")
                if hand in gated:
                    gated[hand] = replace(gated[hand], pinching=False)
            for hand, why in self.pinch_gate.spoiled_now.items():
                self._drop_pinch(hand, why)
            nav = self._nav_pass(self.navigator.update(t, gated, self._ui_visible()))
        else:
            self.pinch_gate.reset()
            self._nav_held.clear()
            nav = self.navigator.abort(t, "off")
        for ev in nav:
            self._nav_event(t, ev)
        # 3) 正在操作的那隻手：它的手勢不觸發（捏著上下移、指著、控制游標）。還沒動過的捏讓給手勢庫：
        #    綁了「OK」「捏」的停住照樣觸發，那一次捏就不算導覽（放開不會進入）
        # 控制游標的那隻手（手控電腦開著、啟動器收起；S-A）：捏＝點、張開＝移動，它的手勢本來就不是手勢（不進紀錄）——
        # 只有叫出啟動器的（比 V 向上滑、準備後向上滑；3.5）照樣算，剛收起的 0.4 秒（guard）連它也不算
        cursor = self.air.owner if self.air.active and role in ("mouse", "guard") else None
        zooming = self.air.active and self.air.zoom.engaged  # S-B：兩手縮放中，兩隻手（與雙手）的手勢都不是手勢
        kept = []
        for e in fired:
            if zooming:
                continue
            if cursor and e.hand == cursor:
                if role == "mouse" and self._summons(e):
                    kept.append(e)
                continue
            if self.pinch_gate.pending(e.hand):
                # 還在試用期的捏碰上這隻手的手勢（多半是滑動途中手指靠在一起）：手勢贏，這次捏作廢
                self.pinch_gate.spoil(e.hand, "gesture")
                self._drop_pinch(e.hand, "gesture")
                kept.append(e)
            elif self.navigator.yields(e.hand):
                for ev in self.navigator.abort(t, "gesture"):
                    self._nav_event(t, ev)
                kept.append(e)
            elif self._nav_owns(e.hand, t):
                skipped.append((e, "nav"))
            else:
                kept.append(e)
        if kept and self.handoff.summon_quiet(t):
            # 執行完讓開之後一下子：叫出啟動器的手勢不執行（選球的最後一下、收手不會又把它叫回來；handoff.SUMMON_QUIET）
            quiet = [e for e in kept if self._summons(e)]
            kept = [e for e in kept if e not in quiet]
            skipped.extend((e, "just_hid") for e in quiet)
        for e in kept:
            if e.hand in HANDS and self.pinch_gate.fired(e.hand, t):  # 收手時手指放鬆的那一下不算捏
                self._drop_pinch(e.hand, "gesture")
        return kept, skipped

    def _summons(self, ev) -> bool:
        """手勢庫的這一下綁的是「叫出啟動器」嗎（``ui.show``、``ui.toggle``、一顆球；``handoff.is_summon``）。"""
        hand = ev.hand if ev.hand in HANDS else None
        aid = self.config.resolve_binding(registry.canonical(ev.name), hand)
        return bool(aid) and handoffmod.is_summon(self.config.action(aid))

    def _drop_pinch(self, hand: str, why: str) -> None:
        """這次捏不是故意的：導覽那一次靜靜作廢（不進入、不算「剛操作過」），扣著的事件丟掉。"""
        s = self.navigator.session
        if s is not None and s.hand == hand:
            self.navigator.reset()
        self._nav_held = [ev for ev in self._nav_held if ev.hand != hand]
        log.debug("這次捏不算導覽（%s 手，%s）", hand, why)

    def _nav_pass(self, events: list) -> list:
        """捏的試用期裡，那隻手的導覽事件先扣著；試用期過了（或停著放開＝捏一下）一起送出去。"""
        out = []
        if self._nav_held and not self.pinch_gate.pending(self._nav_held[0].hand):
            out, self._nav_held = self._nav_held, []
        for ev in events:
            if self.pinch_gate.pending(ev.hand):
                self._nav_held.append(ev)
            else:
                out.append(ev)
        return out

    def _nav_event(self, t: float, ev) -> None:
        """一個要送給網頁的導覽事件；真的在操作的（選、換頁、進入、展開、操作過才結束的那一次）把那隻手的武裝作廢。"""
        if ev.op == "summon":
            self.executor.submit(self.ui_show, None, "gesture")
        took = ev.op in NAV_TAKES_HAND or (ev.op == "end" and ev.data.get("reason") in NAV_END_TAKES)
        if took and ev.hand in HANDS:
            # 這隻手真的在操作工具列了：它之前的武裝（張開手舉起來自然會武裝）、停住全部作廢，
            # 放開之後把手移開才不會變成滑動（engine.interrupt；tests/test_nav_runtime.py）
            with self._det_lock:
                self.engine.interrupt(ev.hand, t)
        if ev.op in NAV_TAKES_HAND and ev.hand in HANDS:
            self._nav_took[ev.hand] = math.inf
        elif ev.op == "point" and ev.hand in HANDS:
            self._nav_took[ev.hand] = max(self._nav_took.get(ev.hand, -math.inf), t + self.navigator.cfg.after)
        elif ev.op == "end" and self._nav_took.get(ev.hand) == math.inf:
            self._nav_took[ev.hand] = t + self.navigator.cfg.after
        self.hub.publish(ev.public())

    def _nav_owns(self, hand: str | None, t: float) -> bool:
        """導覽真的拿走了這隻手：正在捏而且做過事、食指模式正指著、或剛做完事的 ``after`` 秒內。
        什麼都沒做的捏（收起時捏一下又放開）放開後不算：沒有東西要保護，不能吃掉接著的上滑。"""
        nv = self.navigator
        if hand not in HANDS or not nv.busy(hand, t):
            return False
        s = nv.session
        if s is not None and s.hand == hand:
            return True  # 正在捏，而且不讓給手勢庫（yields 是 False：選過、換過頁、展開了）
        if nv.point_hand == hand:
            return True
        return self._nav_took.get(hand, -math.inf) > t

    def air_public(self) -> dict[str, Any]:
        """空中滑鼠給網頁的狀態：``status``＝off｜active｜paused（``active``＝開著，含暫停）、``hint``＝frame｜region｜""；
        ``yielded``＝讓位中（啟動器展開、手在選球：游標先停在原地，S-A）。"""
        cfg = self.config.air_mouse
        return {**self.air.public(), "enabled": cfg.enabled, "mapping": cfg.mapping,
                "yielded": bool(self.air.active and self.handoff.yielded),
                "hotkey": " + ".join(cfg.hotkey), "hotkey_error": self.air_hotkey_error,
                "dry_run": bool(getattr(self.air.mouse, "dry_run", False)),
                # 不亂點的數字是寫死的（不給調；docs/security.md）：網頁的說明照這裡講，不自己抄一份
                "limits": {"click_gap": airmod.CLICK_GAP, "burst_downs": airmod.BURST_DOWNS,
                           "burst_window": airmod.BURST_WINDOW}}

    def _air_event(self, ev: dict) -> None:
        if ev.get("op") == "stop":
            self._air_stopped(ev.get("reason", ""))
            return
        # pause／resume／hint 也走這裡：橫幅照 paused、hint 換字；S-B：每一個都帶著環、黏鍵、縮放（橫幅照它畫）
        self.hub.publish({"type": "air_mouse", **ev, "active": self.air.active, "paused": self.air.active and self.air.paused,
                          "hint": self.air.hint, "yielded": bool(self.air.active and self.handoff.yielded),
                          **self.air.more_public()})
        self.ring_keys.want(self.air.ring is not None)

    def air_ring_key(self, key: str) -> None:
        """「更多」環開著時按了 ↑ ↓ ← → Enter（全域快捷鍵，:class:`lab.more.RingKeys`）。"""
        for ev in self.air.ring_key(key):
            self._air_event(ev)

    def air_mouse_set(self, on: bool, source: str = "ui") -> dict[str, Any]:
        """實驗室的空中滑鼠：開始／停止。要先在設定裡打開（``[air_mouse] enabled``）；開始時沒開鏡頭就開。"""
        if not on:
            self.air_mouse_stop(source)
            return self.air_public()
        if not self.config.air_mouse.enabled:
            raise GestureError("空中滑鼠是實驗室功能：先到「設定 → 實驗室」打開它", 409)
        if self.locked:
            raise GestureError("暫停手勢中：先繼續（雙手張開停住，或狀態球裡的開關）", 409)
        if self.camera_state.get("state") in ("off", "error", "unavailable"):
            state = self.camera_on()
            if state.get("state") in ("off", "error", "unavailable"):
                raise GestureError("空中滑鼠要用鏡頭：" + (state.get("message") or "鏡頭開不起來"), 409,
                                   camera=dict(state))
        if self.air.start():
            log.info("空中滑鼠開始（來源 %s）", source)
            self._register_air_esc()
            self.hub.publish({"type": "air_mouse", "op": "start", "active": True, "source": source,
                              "state": self.air_public()})
            # S-A：手控電腦＝手在控制電腦。啟動器展開著（手會在選球）就讓開，手馬上是游標；收著的不叫出來——
            # 狀態看那一條光與游標旁的光圈（一個指示）。設定、練習場開著時不收（那時候手本來就是游標，可以點設定）
            if self._launcher_expanded() and self.nav_possible():
                self.ui_hide("air_mouse")
        return self.air_public()

    def air_mouse_toggle(self, source: str = "hotkey") -> None:
        try:
            self.air_mouse_set(not self.air.active, source)
        except GestureError as exc:
            self.hub.publish({"type": "air_mouse", "op": "refused", "active": False, "message": exc.message})

    def air_mouse_stop(self, reason: str) -> None:
        if self.air.stop(time.monotonic(), reason) is not None:
            self._air_stopped(reason)

    def _air_stopped(self, reason: str) -> None:
        self.ring_keys.want(False)
        if self._air_esc_stop:
            try:
                self._air_esc_stop()
            except Exception:  # noqa: BLE001
                log.exception("放掉 Esc 快捷鍵失敗")
            self._air_esc_stop = None
        self.hub.publish({"type": "air_mouse", "op": "stop", "active": False, "reason": reason,
                          "state": self.air_public()})

    def _register_air_hotkey(self) -> None:
        """空中滑鼠的開關（預設 Ctrl+Alt+M）：只有在設定裡打開了才註冊。"""
        if self._air_hotkey_stop:
            self._air_hotkey_stop()
            self._air_hotkey_stop = None
        self.air_hotkey_error = ""
        cfg = self.config.air_mouse
        if not cfg.enabled or not cfg.hotkey:
            return
        try:
            self._air_hotkey_stop = self.platform.start_hotkey_listener(
                cfg.hotkey, lambda: self.executor.submit(self.air_mouse_toggle, "hotkey"))
        except PlatformError as exc:
            self.air_hotkey_error = str(exc)
            log.warning("%s", exc)

    def _register_air_esc(self) -> None:
        """空中滑鼠開著的時候，Esc 是全域的「停」（停了就放掉，Esc 回到原本的用途）。"""
        if self._air_esc_stop:
            return
        try:
            self._air_esc_stop = self.platform.start_hotkey_listener(
                ["esc"], lambda: self.executor.submit(self.air_mouse_stop, "esc"))
        except PlatformError as exc:
            log.warning("空中滑鼠的 Esc 註冊不了（還是可以用 %s、雙手張開停住停下來）：%s",
                        "+".join(self.config.air_mouse.hotkey) or "按鈕", exc)

    # ------------------------------------------------------------ 設定熱重載

    def _mtime(self) -> tuple[int, int]:
        """檔案的「版本」：修改時間（奈秒）＋大小。同一秒內寫兩次也分得出來。"""
        src = self.config.source
        try:
            st = src.stat() if src else None
        except OSError:
            return (0, 0)
        return (st.st_mtime_ns, st.st_size) if st else (0, 0)

    def reload_if_changed(self) -> bool:
        src = self.config.source
        if src is None:
            return False
        with self._config_lock:
            m = self._mtime()
            if m == self._config_mtime:
                return False
            self._config_mtime = m
            try:
                new = configmod.load(src)
            except ConfigError as exc:
                log.warning("設定檔有錯，繼續用舊的：\n%s", exc)
                self.hub.publish({"type": "config_error", "problems": exc.problems})
                return False
            self.apply_config(new)
            return True

    def settings_applied(self, new: Config) -> None:
        """設定畫面寫完檔：馬上套用（不等檔案監看），也記下新的 mtime，免得監看再套一次。"""
        with self._config_lock:
            self.apply_config(new)
            self._config_mtime = self._mtime()

    def apply_config(self, new: Config) -> None:
        with self._config_lock:
            self._apply_config(new)

    def _apply_config(self, new: Config) -> None:
        new = self._keep_camera_override(new)
        old = self.config
        self.config = new
        self._sync_engine()  # 綁定改了＝要評估的手勢跟著改；參數改了＝引擎的門檻跟著改
        with self._det_lock:
            self.navigator.set_config(new.navigation)
        self.air.set_config(new.air_mouse)
        self.air.set_pinch(new.detector.pinch_on, new.detector.pinch_off)
        self.media.set_config(new.media)
        if new.air_mouse != old.air_mouse:
            if not new.air_mouse.enabled:
                self.air_mouse_stop("disabled")
            if (new.air_mouse.enabled, new.air_mouse.hotkey) != (old.air_mouse.enabled, old.air_mouse.hotkey):
                self._register_air_hotkey()
        if (new.app.port, new.app.browser, new.app.window) != (old.app.port, old.app.browser, old.app.window):
            log.info("[app] 的 port／browser／window 要重新啟動才會生效（layout、sidebar_width 馬上生效）")
        if new.app.summon_hotkey != old.app.summon_hotkey:
            self._register_hotkey()
        if self.shell is not None and hasattr(self.shell, "config_changed"):
            self.shell.config_changed()
        if new.detector != old.detector or new.camera.mirror != old.camera.mirror:
            with self._det_lock:  # 偵測器的數字、左右手的換算改了：換一個新的就好，鏡頭不用為了它重開
                self.detector = HandTracker(new.detector, mirror=new.camera.mirror)
        if new.camera.enabled != old.camera.enabled:
            (self.camera_on if new.camera.enabled else self.camera_off)()
        elif needs_restart(old.camera, new.camera):
            self.camera_restart()  # 只有鏡頭真的會用到的欄位改了才重開（而且先等舊的放開）
        self.ext.call("on_config", new, old)  # v0.4.0：每一包跟著新的設定（全域快捷鍵、[presence]…）
        log.info("設定檔已重新載入（%d 個動作）", len(new.actions))
        self.hub.publish({"type": "config", "config": self.config_public()})

    # ------------------------------------------------------------ 手勢庫：綁定同步、目錄、自訂手勢

    def _sync_engine(self) -> None:
        """手勢庫跟著設定與畫面走：有綁的手勢＋參數；練習場全部評估。"""
        cfg = self.config
        with self._det_lock:
            self.engine.set_config(link.engine_config(cfg.detector, cfg.gesture_params))
            self.engine.set_enabled(link.enabled_for(cfg.bindings, self.panel_shown()))

    def _gesture_meta(self) -> dict[str, dict]:
        """每個手勢的名字、圖示（給網頁的紀錄、練習場）；呼叫的人要拿著 ``_det_lock``。"""
        out = {}
        for e in self.engine.catalog():
            icon, glyph = registry.look(e["id"])
            out[e["id"]] = {"name": e["name"], "icon": icon, "glyph": glyph, "category": e["category"],
                            "hands": e["hands"], "fires": e["fires"], "clutch": e["clutch"]}
        return out

    def gesture_name(self, gesture: str) -> str:
        info = registry.get(gesture)
        if info is not None:
            return info.label
        g = self.engine.custom.get(gesture)
        return g.name if g is not None else gesture

    def gestures_public(self) -> dict[str, Any]:
        """``GET /api/gestures``：全部手勢（內建＋自訂）、現在的綁定與參數、哪些正在評估、錄製狀態。"""
        with self._det_lock:
            entries = registry.describe(self.engine.catalog())
            enabled = set(self.engine.enabled)
            effective = {e["id"]: {k: v for k, v in self.engine.p(e["id"]).items()
                                   if isinstance(v, (int, float)) and not isinstance(v, bool)} for e in entries}
            custom = {gid: {"kind": g.kind, "samples": len(g.samples), "created": g.created}
                      for gid, g in self.engine.custom.items()}
            recording = self.engine.recorder.status() if self.engine.recorder is not None else None
            errors = list(self.engine.custom_errors)
        for e in entries:
            e["effective"] = effective[e["id"]]
            e["evaluated"] = e["id"] in enabled
            e["custom"] = custom.get(e["id"])
        return {
            "gestures": entries,
            "categories": registry.categories(),
            "hands": list(HANDS),
            "aliases": dict(registry.ALIASES),
            "bindings": dict(self.config.bindings),
            "params": {k: dict(v) for k, v in self.config.gesture_params.items()},
            "custom_errors": errors,
            "custom_folder": paths.display(self.gestures_dir),
            "recording": recording,
            "camera": dict(self.camera_state),
            "camera_supported": True if self.fake_camera else camera_support()[0],
        }

    def _check_name(self, name: Any, except_id: str | None = None) -> str:
        if not isinstance(name, str) or not name.strip():
            raise GestureError("要給這個手勢一個名字", 422)
        name = " ".join(name.split())
        if len(name) > CUSTOM_NAME_MAX or any(ord(c) < 32 for c in name):
            raise GestureError(f"名字最多 {CUSTOM_NAME_MAX} 個字", 422)
        taken = {i.label for i in registry.all_gestures()}
        taken |= {g.name for gid, g in self.engine.custom.items() if gid != except_id}
        if name in taken:
            raise GestureError(f"已經有一個叫「{name}」的手勢了，換個名字", 409)
        return name

    def record_start(self, kind: Any, name: Any, samples: Any = 5, start: Any = "still") -> dict:
        """開始錄一個自訂手勢。要開著鏡頭（錄的是你的手）；錄的期間手勢不會觸發任何動作。"""
        if kind not in ("pose", "motion"):
            raise GestureError("kind 只能是 pose（靜態姿勢）或 motion（動作）", 422)
        if isinstance(samples, bool) or not isinstance(samples, int) or not 3 <= samples <= 8:
            raise GestureError("samples 要是 3～8 次", 422)
        if start not in ("still", "clutch"):
            raise GestureError("start 只能是 still（先停住）或 clutch（先張開手掌武裝）", 422)
        if self.camera_state.get("state") != "watching":
            raise GestureError("鏡頭沒開：錄自訂手勢要看得到你的手。先打開鏡頭；"
                               "不開鏡頭也可以到「練習場」按「模擬一次」看手勢怎麼比。", 409, camera=dict(self.camera_state))
        with self._det_lock:
            name = self._check_name(name)
            if self.engine.recorder is not None:
                raise GestureError("已經在錄一個了：先完成或取消", 409)
            try:
                status = self.engine.start_recording(kind, name, samples=samples, start=start).status()
            except CustomError as exc:
                raise GestureError(str(exc), 422) from None
        log.info("開始錄自訂手勢（%s，%d 次）", kind, samples)
        self.hub.publish({"type": "recording", **status})
        return status

    def record_discard(self) -> dict:
        with self._det_lock:
            rec = self.engine.recorder
            if rec is None:
                raise GestureError("現在沒有在錄", 409)
            rec.discard_last()
            return rec.status()

    def record_cancel(self) -> dict:
        with self._det_lock:
            was = self.engine.recorder is not None
            self.engine.cancel_recording()
        if was:
            self.hub.publish({"type": "recording", "state": "cancelled", "message": "取消了"})
        return {"cancelled": was}

    def record_finish(self) -> dict:
        """錄完：做出定義、存進 gestures 資料夾。跟內建或之前錄的太像＝409，``conflicts`` 說跟誰；錄到的還在。"""
        with self._det_lock:
            rec = self.engine.recorder
            if rec is None:
                raise GestureError("現在沒有在錄", 409)
            try:
                g = self.engine.finish_recording()
            except RecordingError as exc:
                raise GestureError(str(exc), 409, conflicts=[c.to_dict() for c in exc.conflicts],
                                   recording=rec.status()) from None
            except (CustomError, OSError) as exc:
                raise GestureError(f"存不了：{exc}", 500, recording=rec.status()) from None
            entry = registry.describe([g.spec().to_dict()])[0]
        log.info("錄好了一個自訂手勢 %s（%s，%d 次）", g.gesture_id, g.kind, len(g.samples))
        self.hub.publish({"type": "recording", "state": "saved", "gesture": g.gesture_id, "name": g.name})
        return entry

    def _custom_key(self, gid: Any) -> str:
        if not isinstance(gid, str) or not CUSTOM_ID_RE.match(gid):
            raise GestureError("不合格的自訂手勢 id", 404)
        key = f"custom.{gid}"
        if key not in self.engine.custom:
            raise GestureError(f"沒有這個自訂手勢：{gid}", 404)
        return key

    def custom_rename(self, gid: Any, name: Any) -> dict:
        with self._det_lock:
            key = self._custom_key(gid)
            name = self._check_name(name, except_id=key)
            try:
                g = self.engine.rename_custom(key, name)
            except (CustomError, OSError) as exc:
                raise GestureError(f"改不了：{exc}", 500) from None
            return registry.describe([g.spec().to_dict()])[0]

    def custom_delete(self, gid: Any) -> dict:
        """刪掉一個自訂手勢的檔案。綁定由設定畫面另外拿掉（那是設定檔的事，走同一個驗證器）。"""
        with self._det_lock:
            key = self._custom_key(gid)
            try:
                self.engine.delete_custom(key)
            except OSError as exc:
                raise GestureError(f"刪不了：{exc}", 500) from None
        log.info("刪掉了自訂手勢 %s", key)
        return {"deleted": key, "bindings": [k for k in self.config.bindings if registry.split(k)[1] == key]}
