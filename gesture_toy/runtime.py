"""把設定、平台、動作、鏡頭、偵測器、手勢庫、事件綁在一起的那一個物件。

網頁（server.py）、鏡頭執行緒、全域快捷鍵都只跟這裡講話。

手勢的分工（→ ``gestures/link.py``）：鏡頭每一格先給 ``HandTracker``（兩隻手的武裝動畫、沒滑成的原因、捏、指標、骨架），
再給手勢庫 ``GestureEngine``；**只有手勢庫的 fire 會去執行動作**，所以一個動作只會觸發一次。
兩者都不是執行緒安全的：鏡頭執行緒（每格）與 server 執行緒（錄自訂手勢、改設定）共用 ``_det_lock``。
"""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from . import __version__, paths
from . import config as configmod
from .actions import ActionResult, Dispatcher
from .config import Config, ConfigError
from .events import EventHub
from .gestures.camera import CameraWorker, FakeCameraWorker, camera_support, needs_restart
from .gestures import link, registry
from .gestures.hands import HANDS, HandTracker
from .gestures.landmarks import HandFrame
from .gestures.library import CustomError, GestureEngine, RecordingError
from .gestures.library.custom import ID_RE as CUSTOM_ID_RE
from .gestures.navigator import Navigator, is_snap, samples_from
from .lab.air_mouse import AirMouse
from .platform import Platform, PlatformError
from .platform import mouse as mousemod

log = logging.getLogger(__name__)

WINDOW_TITLE = "GestureToy ✦ Launcher"  # 跟 web/index.html 的 <title> 一致；找視窗靠它
DOCK_WAIT = 20.0               # 開瀏覽器之後最多等幾秒，等視窗出現再把它貼到右邊
DETECTOR_PUSH_INTERVAL = 0.1   # 偵測器狀態最多 10 次／秒推給網頁
LANDMARK_PUSH_INTERVAL = 1 / 15  # 骨架最多 15 次／秒
CUSTOM_NAME_MAX = 24             # 自訂手勢的名字最多幾個字
CAMERA_JOIN_TIMEOUT = 3.0        # 關／重開鏡頭時等舊的執行緒放開裝置多久（卡在驅動裡的話，新的會在 DEVICE_GATE 前等它）
# 工具列導覽的這幾個動作＝那隻手真的在操作工具列（還沒動過的捏讓給手勢庫，所以 start 不算）：它進行中的武裝作廢。
# end＝一次導覽的捏結束了：選過、換過頁、捏住一陣子、捏著動了一點才放開（放開不進入），都是在操作工具列，
# 放開之後把手移開不能變成滑動（讓給手勢庫的那一次是 runtime 自己 abort 的，不經過這裡）
NAV_TAKES_HAND = ("move", "page", "activate", "summon", "end")
MISS_FIELDS = ("direction", "distance", "palms", "need", "seconds", "limit", "max_time", "short_cm", "held")  # miss 事件帶給網頁的數字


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
        # 實驗室：空中滑鼠（預設關；lab/air_mouse.py）。真的動游標的只有 platform/mouse.py
        self.air = AirMouse(cfg.air_mouse, mousemod.for_platform(platform))
        self._air_hotkey_stop = None
        self._air_esc_stop = None
        self.air_hotkey_error = ""
        self._air_both_until = -1.0  # 這之前看到的「雙手張開」是用來停空中滑鼠的：不要同時把手勢鎖上
        self.camera_forced = False   # --camera on：就算模型還沒下載也開（會下載一次）
        self._last_detector_push = 0.0
        self._last_landmark_push = 0.0
        self._hand_visible = False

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

        self.shell = None    # 原生視窗的外殼（shell/webview.py）；None＝瀏覽器視窗（下面的老路）
        self.panel = "none"  # 網頁現在開著哪個大畫面：none｜settings｜practice｜box（外殼看這個決定要不要自動收起）

        self.ui_visible = True
        self._own_window = False  # 我們自己開的 --app 視窗（不是一般分頁）：只有這種才可以貼到右邊
        self._hotkey_stop = None
        self.hotkey_error = ""
        self._config_mtime = self._mtime()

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
            "config": self.config.public(),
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
        }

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
        self.air_mouse_stop("shutdown")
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
        self.ui_visible = True
        if self.shell is not None:
            self.shell.expand(source)  # 先把視窗擺回來，網頁再播「升起來」
            self.hub.publish({"type": "ui", "op": "show", "menu": menu, "source": source})
            return
        self.hub.publish({"type": "ui", "op": "show", "menu": menu, "source": source})
        if self.platform.supports_windows:
            if not self.platform.focus_window(WINDOW_TITLE):
                self.open_window()
            elif self._own_window and self.config.app.window == "sidebar":
                # 每次叫出來都重新貼齊：換過解析度、接了螢幕、被拖走都會回到右邊
                try:
                    self.platform.dock_window(WINDOW_TITLE, self.config.app.sidebar_width)
                except Exception:  # noqa: BLE001
                    log.exception("側邊欄貼齊失敗")
        elif self.hub.client_count == 0:
            self.open_window()

    def ui_hide(self, source: str = "ui") -> None:
        self.ui_visible = False
        self.hub.publish({"type": "ui", "op": "hide", "source": source})
        if self.shell is not None:
            self.shell.collapse(source)  # 網頁先沉下去，外殼再縮成一條／藏到系統匣
            return
        self.platform.minimize_window(WINDOW_TITLE)

    def set_panel(self, panel: str) -> None:
        self.panel = panel
        self._sync_engine()  # 練習場：所有手勢都評估（但不執行）；離開就回到只評估有綁的
        shell = getattr(self, "shell", None)
        if shell is not None and hasattr(shell, "set_panel"):
            shell.set_panel(panel)

    def ui_toggle(self, source: str = "ui") -> None:
        if self.shell is not None:
            visible = self.shell.is_visible()
        elif self.platform.supports_windows:
            visible = self.platform.is_window_foreground(WINDOW_TITLE)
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

    def run_action(self, action_id: str, source: str = "ui") -> ActionResult:
        result = self.dispatcher.run(action_id, source)
        ev = result.public()
        if ev.get("output") and len(ev["output"]) > 4000:
            ev["output"] = ev["output"][:4000] + "\n…"
        self.hub.publish({"type": "action", **ev})
        return result

    def handle_gesture(self, gesture: str, source: str = "gesture", blur: bool = False,
                       hand: str | None = None) -> str | None:
        """一個手勢（不管是鏡頭看到的還是模擬的）→ 查綁定 → 執行。名字用正式名稱（舊名字 swipe_up 也收）。

        - 練習場開著時：只告訴網頁「看到了什麼」，**不執行**（練習的時候不該真的切桌面）。
        - 手勢鎖著時：只有綁到 ui.lock 的手勢（預設是雙手張開停住）會執行，其他都不做。
        """
        gesture = registry.canonical(gesture)
        action_id = self.config.resolve_binding(gesture, hand)
        action = self.config.action(action_id) if action_id else None
        practice = self.panel == "practice"
        locked = self.locked and action_id != "ui.lock"
        self.hub.publish({
            "type": "gesture", "gesture": gesture, "name": self.gesture_name(gesture), "hand": hand,
            "action": action_id, "label": action.label if action else "", "source": source, "blur": blur,
            "practice": practice, "locked": locked,
        })
        if action_id and not practice and not locked:
            self.executor.submit(self.run_action, action_id, source)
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
            self._camera = FakeCameraWorker(sink)
        else:
            self._camera = CameraWorker(self.config.camera, self.home / "models", sink)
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

    def _on_frame(self, t: float, hands) -> None:
        """鏡頭的一格：0～2 隻手（舊的寫法：一隻手或 None 也收）。"""
        if hands is None:
            hands = []
        elif isinstance(hands, HandFrame):
            hands = [hands]
        with self._det_lock:
            # 1) 畫面用：武裝動畫、沒滑成的原因、捏、指標（它看到的滑動、雙手張開不執行：交給手勢庫）
            events = self.detector.update(t, hands)
            snap = self.detector.snapshot(t)
            # 2) 手勢庫：唯一會觸發動作的地方（只評估有綁的手勢；練習場全部；錄自訂手勢時什麼都不觸發）
            fired = [e for e in self.engine.update(link.to_frame(t, self.detector.last)) if e.phase == "fire"]
            snap["lib"] = self.engine.snapshot()
            info = self.detector.hand_info() if self.config.camera.preview or self.panel != "none" else []
            # 3) 用手操作工具列、空中滑鼠要的每隻手的樣子（只有要用的時候才算）
            samples = samples_from(self.detector) if self.config.navigation.enabled or self.air.active else {}
            recording = self.engine.recorder is not None
        both = any(e.kind == "gesture" and e.gesture == "both_palms" for e in events)
        fired = self._hands_ui(t, samples, both, fired, recording)
        for ev in fired:
            self.handle_gesture(ev.name, "gesture", blur=bool(ev.data.get("blur")),
                                hand=ev.hand if ev.hand in HANDS else None)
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
        if events or fired or t - self._last_detector_push >= DETECTOR_PUSH_INTERVAL:
            self._last_detector_push = t
            self.hub.publish({"type": "detector", **snap, "locked": self.locked,
                              "events": [e.kind for e in events],
                              "hand_events": [{"kind": e.kind, "hand": e.data.get("hand")} for e in events],
                              "fired": [{"gesture": e.name, "hand": e.hand} for e in fired]})
        if not info:
            if self._hand_visible:
                self._hand_visible = False
                self.hub.publish({"type": "landmarks", "points": None, "hands": []})
            return
        if t - self._last_landmark_push >= LANDMARK_PUSH_INTERVAL or len(info) != getattr(self, "_n_hands", 0):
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

    def _hands_ui(self, t: float, samples: dict, both: bool, fired: list, recording: bool) -> list:
        """鏡頭執行緒每一格：空中滑鼠、工具列導覽；回傳還要執行的手勢（正在操作的那隻手的手勢拿掉）。"""
        # 1) 空中滑鼠（實驗室）：雙手張開停住＝停（那一下不要同時把手勢鎖上）
        if self.air.active:
            if both or any(e.name == "two.both_open" for e in fired):
                self._air_both_until = t + 1.5
                self.air_mouse_stop("both_palms")
            elif recording or self.locked:
                self.air_mouse_stop("recording" if recording else "lock")
            else:
                for ev in self.air.update(t, samples):
                    self._air_event(ev)
        if t < self._air_both_until:
            fired = [e for e in fired if e.name != "two.both_open"]
        # 2) 工具列：鎖著、開著別的畫面（設定、練習場、手勢盒）、錄手勢、空中滑鼠開著時都不導覽；
        #    --fake-camera 的合成手也不導覽（示範裡的捏會把焦點亂點、甚至把鏡頭關掉）
        nav_on = (self.config.navigation.enabled and not self.locked and not recording and self.panel == "none"
                  and not self.air.active and not self.fake_camera)
        nav = self.navigator.update(t, samples, self._ui_visible()) if nav_on else self.navigator.abort(t, "off")
        for ev in nav:
            if ev.op == "summon":
                self.executor.submit(self.ui_show, None, "gesture")
            if ev.op in NAV_TAKES_HAND and ev.hand in HANDS:
                # 這隻手真的在操作工具列了：它之前的武裝（張開手舉起來自然會武裝）、停住全部作廢，
                # 放開之後把手移開才不會變成滑動（engine.interrupt；tests/test_nav_runtime.py）
                with self._det_lock:
                    self.engine.interrupt(ev.hand, t)
            self.hub.publish(ev.public())
        # 3) 正在操作的那隻手：它的手勢不觸發（捏著上下移、指著、控制游標）。還沒動過的捏讓給手勢庫：
        #    綁了「OK」「捏」的停住照樣觸發，那一次捏就不算導覽（放開不會進入）
        owner = self.air.owner if self.air.active else None
        kept = []
        for e in fired:
            if owner and e.hand == owner:
                continue
            if self.navigator.yields(e.hand):
                for ev in self.navigator.abort(t, "gesture"):
                    self.hub.publish(ev.public())
                kept.append(e)
            elif not self.navigator.busy(e.hand, t):
                kept.append(e)
        return kept

    def air_public(self) -> dict[str, Any]:
        """空中滑鼠給網頁的狀態：``status``＝off｜active｜paused（``active``＝開著，含暫停）、``hint``＝frame｜region｜""。"""
        cfg = self.config.air_mouse
        return {**self.air.public(), "enabled": cfg.enabled, "mapping": cfg.mapping,
                "hotkey": " + ".join(cfg.hotkey), "hotkey_error": self.air_hotkey_error,
                "dry_run": bool(getattr(self.air.mouse, "dry_run", False))}

    def _air_event(self, ev: dict) -> None:
        if ev.get("op") == "stop":
            self._air_stopped(ev.get("reason", ""))
            return
        # pause／resume／hint 也走這裡：橫幅照 paused、hint 換字
        self.hub.publish({"type": "air_mouse", **ev, "active": self.air.active, "paused": self.air.active and self.air.paused,
                          "hint": self.air.hint})

    def air_mouse_set(self, on: bool, source: str = "ui") -> dict[str, Any]:
        """實驗室的空中滑鼠：開始／停止。要先在設定裡打開（``[air_mouse] enabled``）；開始時沒開鏡頭就開。"""
        if not on:
            self.air_mouse_stop(source)
            return self.air_public()
        if not self.config.air_mouse.enabled:
            raise GestureError("空中滑鼠是實驗室功能：先到「設定 → 實驗室」打開它", 409)
        if self.locked:
            raise GestureError("手勢鎖著：先解開（雙手張開停住，或狀態球裡的開關）", 409)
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
            self.ui_show(source="air_mouse")  # 一定看得到那條「空中滑鼠開啟中」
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
        old = self.config
        self.config = new
        self._sync_engine()  # 綁定改了＝要評估的手勢跟著改；參數改了＝引擎的門檻跟著改
        with self._det_lock:
            self.navigator.set_config(new.navigation)
        self.air.set_config(new.air_mouse)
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
        log.info("設定檔已重新載入（%d 個動作）", len(new.actions))
        self.hub.publish({"type": "config", "config": new.public()})

    # ------------------------------------------------------------ 手勢庫：綁定同步、目錄、自訂手勢

    def _sync_engine(self) -> None:
        """手勢庫跟著設定與畫面走：有綁的手勢＋參數；練習場全部評估。"""
        cfg = self.config
        with self._det_lock:
            self.engine.set_config(link.engine_config(cfg.detector, cfg.gesture_params))
            self.engine.set_enabled(link.enabled_for(cfg.bindings, self.panel))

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
