"""把設定、平台、動作、鏡頭、偵測器、事件綁在一起的那一個物件。

網頁（server.py）、鏡頭執行緒、全域快捷鍵都只跟這裡講話。
"""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from . import __version__
from . import config as configmod
from .actions import ActionResult, Dispatcher
from .config import Config, ConfigError
from .events import EventHub
from .gestures.camera import CameraWorker, FakeCameraWorker, camera_support
from .gestures import registry
from .gestures.hands import HANDS, HandTracker
from .gestures.landmarks import HandFrame
from .platform import Platform, PlatformError

log = logging.getLogger(__name__)

WINDOW_TITLE = "GestureToy ✦ Launcher"  # 跟 web/index.html 的 <title> 一致；找視窗靠它
DOCK_WAIT = 20.0               # 開瀏覽器之後最多等幾秒，等視窗出現再把它貼到右邊
DETECTOR_PUSH_INTERVAL = 0.1   # 偵測器狀態最多 10 次／秒推給網頁
LANDMARK_PUSH_INTERVAL = 1 / 15  # 骨架最多 15 次／秒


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
                 fake_camera: bool = False) -> None:
        self.config = cfg
        self.platform = platform
        self.token = token
        self.port = port
        self.home = home
        self.fake_camera = fake_camera
        self.hub = EventHub()
        self.dispatcher = Dispatcher(platform, self, lambda: self.config)
        self.executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="action")

        self._cam_lock = threading.Lock()
        self._camera: CameraWorker | FakeCameraWorker | None = None
        self._camera_gen = 0
        self.camera_state: dict[str, Any] = {"state": "off", "message": ""}

        self._det_lock = threading.Lock()
        self.detector = HandTracker(cfg.detector, mirror=cfg.camera.mirror)  # 最多兩隻手，各自一個偵測器
        self.locked = False  # 手勢鎖：雙手張開停住（ui.lock）切換；鎖著時手勢不執行任何動作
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
            "gestures": [g.name for g in registry.all_gestures()],
            "gesture_registry": registry.public(),
            "notice": self.notice,
            "settings": {"writable": self.store.writable()[0] if self.store else False},
            "shell": self.shell.public() if self.shell else {"name": "browser", "mode": "expanded",
                                                              "dock": self.config.app.dock},
            "platform": {"name": self.platform.name, "dry_run": self.platform.dry_run},
            "hotkey_error": self.hotkey_error,
            "locked": self.locked,
            "panel": self.panel,
        }

    def start(self) -> None:
        self._register_hotkey()
        if self.config.camera.enabled or self.fake_camera:
            self.camera_on()

    def shutdown(self) -> None:
        self.camera_off()
        if self._hotkey_stop:
            self._hotkey_stop()
            self._hotkey_stop = None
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
        """一個手勢（不管是鏡頭看到的還是模擬的）→ 查綁定 → 執行。

        - 練習場開著時：只告訴網頁「看到了什麼」，**不執行**（練習的時候不該真的切桌面）。
        - 手勢鎖著時：只有綁到 ui.lock 的手勢（預設是雙手張開停住）會執行，其他都不做。
        """
        action_id = self.config.resolve_binding(gesture, hand)
        action = self.config.action(action_id) if action_id else None
        practice = self.panel == "practice"
        locked = self.locked and action_id != "ui.lock"
        self.hub.publish({
            "type": "gesture", "gesture": gesture, "hand": hand, "action": action_id,
            "label": action.label if action else "", "source": source, "blur": blur,
            "practice": practice, "locked": locked,
        })
        if action_id and not practice and not locked:
            self.executor.submit(self.run_action, action_id, source)
        return action_id

    def ui_lock(self, source: str = "ui") -> None:
        """手勢鎖：開／關。鎖著的時候鏡頭還開著（才看得到解鎖的手勢），但手勢不做任何事。"""
        self.locked = not self.locked
        log.info("手勢鎖：%s（來源 %s）", "鎖上" if self.locked else "解開", source)
        self.hub.publish({"type": "lock", "locked": self.locked, "source": source})

    def ui_panel(self, panel: str, source: str = "ui") -> None:
        """叫出啟動器並打開一個大畫面（練習場、手勢盒）。"""
        self.ui_show(source=source)
        self.hub.publish({"type": "ui", "op": "panel", "panel": panel, "source": source})

    # ------------------------------------------------------------ 鏡頭

    def camera_on(self) -> dict[str, Any]:
        with self._cam_lock:
            if self._camera is not None and self._camera.is_alive():
                return self.camera_state
            if not self.fake_camera:
                ok, why = camera_support()
                if not ok:
                    self._set_camera_state("unavailable", why)
                    return self.camera_state
            self._camera_gen += 1
            sink = _Sink(self, self._camera_gen)
            with self._det_lock:
                self.detector = HandTracker(self.config.detector, mirror=self.config.camera.mirror)
            if self.fake_camera:
                self._camera = FakeCameraWorker(sink)
            else:
                self._camera = CameraWorker(self.config.camera, self.home / "models", sink)
            self._set_camera_state("starting", "")
            self._camera.start()
            return self.camera_state

    def camera_off(self) -> dict[str, Any]:
        with self._cam_lock:
            cam = self._camera
            self._camera = None
            self._camera_gen += 1  # 舊執行緒之後講的話都不算
        if cam is not None:
            cam.stop()
        self._set_camera_state("off", "")
        self.hub.publish({"type": "landmarks", "points": None})
        return self.camera_state

    def _set_camera_state(self, state: str, message: str = "") -> None:
        self.camera_state = {"state": state, "message": message}
        self.hub.publish({"type": "camera", **self.camera_state})

    def _on_frame(self, t: float, hands) -> None:
        """鏡頭的一格：0～2 隻手（舊的寫法：一隻手或 None 也收）。"""
        if hands is None:
            hands = []
        elif isinstance(hands, HandFrame):
            hands = [hands]
        with self._det_lock:
            events = self.detector.update(t, hands)
            snap = self.detector.snapshot(t)
            info = self.detector.hand_info() if self.config.camera.preview or self.panel != "none" else []
        for ev in events:
            hand = ev.data.get("hand")
            if ev.kind == "gesture":
                self.handle_gesture(ev.gesture, "gesture", blur=bool(ev.data.get("blur")),
                                    hand=hand if hand in HANDS else None)
            elif ev.kind in ("pinch_start", "pinch_end"):
                self.hub.publish({"type": "pinch", "hand": hand, "down": ev.kind == "pinch_start"})
            elif ev.kind == "miss":
                self.hub.publish({"type": "miss", "hand": hand, "reason": ev.reason,
                                  "distance": ev.data.get("distance"), "seconds": ev.data.get("seconds")})
        if events or t - self._last_detector_push >= DETECTOR_PUSH_INTERVAL:
            self._last_detector_push = t
            self.hub.publish({"type": "detector", **snap, "locked": self.locked,
                              "events": [e.kind for e in events],
                              "hand_events": [{"kind": e.kind, "hand": e.data.get("hand")} for e in events]})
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
        self.apply_config(new)
        self._config_mtime = self._mtime()

    def apply_config(self, new: Config) -> None:
        old = self.config
        self.config = new
        if (new.app.port, new.app.browser, new.app.window) != (old.app.port, old.app.browser, old.app.window):
            log.info("[app] 的 port／browser／window 要重新啟動才會生效（layout、sidebar_width 馬上生效）")
        if new.app.summon_hotkey != old.app.summon_hotkey:
            self._register_hotkey()
        if self.shell is not None and hasattr(self.shell, "config_changed"):
            self.shell.config_changed()
        running = self._camera is not None
        if new.camera != old.camera or new.detector != old.detector:
            if new.camera.enabled != old.camera.enabled:
                (self.camera_on if new.camera.enabled else self.camera_off)()
            elif running:
                self.camera_off()
                self.camera_on()
        log.info("設定檔已重新載入（%d 個動作）", len(new.actions))
        self.hub.publish({"type": "config", "config": new.public()})
