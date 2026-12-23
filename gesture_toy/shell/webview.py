"""原生視窗的外殼（Windows）：pywebview（WebView2）開一個無邊框、永遠在最上層的視窗，載入同一個本機網頁。

- **展開**：貼在主螢幕工作區的右邊、整個高度（``[app] sidebar_width``）；練習場開著時變寬。
- **收起**（``[app] dock``）：``edge``＝縮成右邊中間的一小條光（還在最上層，點它或滑鼠碰右邊就展開）；
  ``tray``＝整個藏起來，只剩系統匣圖示；``minimize``＝縮到工作列。
  **整個藏起來**（``after_run = "hide"``，S-A）：不管 ``dock``，這一次連那一條光也不留，直到下次叫出（手勢、快捷鍵、系統匣、滑鼠碰邊）。
- **滑鼠碰右邊**：一條執行緒每 50 ms 讀一次游標（GetCursorPos，很便宜），交給 :class:`edge.EdgeWatcher`
  決定展開或收起；``[app] edge_dwell``、``collapse_delay`` 可以調。
- **系統匣**（pystray）：顯示／設定／鏡頭開關／結束。
- 不出現在工作列與 Alt+Tab（WS_EX_TOOLWINDOW）：叫它靠快捷鍵、手勢、滑鼠碰邊、系統匣。
- **焦點**（v040-experience.md 3.3）：只有要用鍵盤的叫法（快捷鍵、系統匣、點那一條）才搶焦點；手勢、滑鼠碰邊、
  空中滑鼠開始時**顯示但不拿焦點**（``platform.show_without_focus``），你原本的視窗還是前景（送鍵、打字都照常到它）。
- **全螢幕**（``system.py`` 每秒看一次，叫 :meth:`WebviewShell.set_fullscreen`）：遊戲而且手勢暫停中＝那一條藏起來、
  碰右邊不展開，離開遊戲自己回來；影片、簡報＝那一條變細。

視窗的位置一律用 Win32 的實體像素擺（``platform.place_window``），不靠 pywebview 的 move／resize
（它們在不同縮放比例下的單位不一致）。這支在 Linux 上 import 得起來，但 ``run`` 只在 Windows 上跑；
展開／收起的順序用假的平台測（tests/test_shell.py），真的視窗要在 Windows 上看。
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

from ..platform.browsers import Rect, scale, sidebar_rect
from .edge import EdgeConfig, EdgeWatcher

log = logging.getLogger(__name__)

STRIP_W = 12        # 收起來那一條的寬（DIP）
STRIP_W_VIDEO = 4   # 全螢幕影片、簡報時那一條的寬：細一點，不擋畫面
STRIP_H = 168       # 高
PRACTICE_W = 980    # 練習場開著時的寬
TICK = 0.05         # 讀游標的間隔（秒）
SINK = 0.28         # 收起時等網頁的「沉下去」動畫播完再縮視窗
# 叫出來時要搶焦點的來源：要用鍵盤的（快捷鍵＝方向鍵、系統匣、點那一條＝滑鼠本來就點下去了）。
# 其他（手勢、滑鼠碰邊、空中滑鼠開始、手勢執行的選單）＝顯示但不拿焦點：手在選球不需要鍵盤（3.3）
FOCUS_SOURCES = frozenset({"hotkey", "tray", "ui"})


class WebviewShell:
    name = "webview"

    def __init__(self, rt, url: str, clock=time.monotonic) -> None:
        self.rt = rt
        self.platform = rt.platform
        self.url = url
        self.clock = clock
        self.window: Any = None
        self.tray: Any = None
        self.mode = "expanded"     # expanded｜strip｜hidden
        self.full_hide = False     # 這一次收起＝整個藏起來（after_run = "hide"，S-A）：下次叫出之前那一條光都不回來
        self.panel = "none"
        self.fullscreen = "none"   # none｜video｜game（system.py 給的；game＝手勢暫停中的全螢幕遊戲）
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self.watcher = EdgeWatcher(self.edge_config(), expanded=True)

    # ------------------------------------------------------------ 設定與位置

    @property
    def app(self):
        return self.rt.config.app

    def edge_config(self) -> EdgeConfig:
        a = self.app
        return EdgeConfig(dwell=a.edge_dwell, collapse_delay=a.collapse_delay, reveal=a.edge_reveal,
                          auto_collapse=a.dock == "edge")

    def config_changed(self) -> None:
        self.watcher.cfg = self.edge_config()

    def _screen(self):
        got = self.platform.primary_screen()
        if got is None:
            return Rect(0, 0, 1920, 1080), Rect(0, 0, 1920, 1040), 96
        return got

    def full_rect(self) -> Rect:
        _screen, work, dpi = self._screen()
        width = PRACTICE_W if self.panel == "practice" else self.app.sidebar_width
        return sidebar_rect(work, scale(width, dpi))

    def strip_rect(self) -> Rect:
        _screen, work, dpi = self._screen()
        width = STRIP_W_VIDEO if self.fullscreen == "video" else STRIP_W
        w, h = scale(width, dpi), min(scale(STRIP_H, dpi), work.height)
        top = work.top + (work.height - h) // 2
        return Rect(work.right - w, top, work.right, top + h)

    def current_rect(self) -> Rect | None:
        if self.mode == "expanded":
            return self.full_rect()
        if self.mode == "strip":
            return self.strip_rect()
        return None

    # ------------------------------------------------------------ 展開／收起（runtime 的 ui_show／ui_hide 叫這裡）

    def is_visible(self) -> bool:
        return self.mode == "expanded"

    @staticmethod
    def takes_focus(source: str) -> bool:
        """這樣叫出來要不要搶焦點（:data:`FOCUS_SOURCES`）。"""
        return source in FOCUS_SOURCES

    def expand(self, source: str = "ui", focus: bool = True) -> None:
        """把視窗擺回右邊、整個高度。快捷鍵、系統匣、點那一條叫出來的要焦點（鍵盤才能用）；手勢、滑鼠碰邊、
        空中滑鼠叫出來的**不**搶焦點（藏起來的也用「顯示但不啟用」叫回來；3.3）。

        ``focus=False``：只擺視窗，焦點等一下再搶（:meth:`focus`）——runtime 先讓網頁開始播「升起來」，
        搶焦點（Windows 的前景鎖，20～60 ms）不擋在「看得到」前面。
        """
        from ..runtime import WINDOW_TITLE

        with self._lock:
            if source == "edge":
                self.watcher.state = "expanded"
            else:
                self.watcher.summon()
            was = self.mode
            self.mode = "expanded"
            self.full_hide = False
            if was == "hidden" and self.window is not None:
                # pywebview 的 show() 一定會 Activate()：只有要焦點的才用它
                if self.takes_focus(source) or not self.platform.show_without_focus(WINDOW_TITLE):
                    self.window.show()
            self.platform.place_window(WINDOW_TITLE, self.full_rect())
        if focus:
            self.focus(source)

    def focus(self, source: str = "ui") -> None:
        """叫出來之後搶焦點（鍵盤才能用）；手勢、滑鼠碰邊、空中滑鼠叫出來的不搶（:meth:`takes_focus`）。"""
        from ..runtime import WINDOW_TITLE

        if self.takes_focus(source) and self.mode == "expanded":
            self.platform.focus_window(WINDOW_TITLE)

    def collapse(self, source: str = "ui", full: bool = False) -> None:
        """網頁先播「沉下去」，再把視窗縮成一條（或藏起來、縮到工作列）。``full``＝整個藏起來（連那一條光也不留，
        直到下次叫出；``after_run = "hide"``，S-A）。"""
        with self._lock:
            if self.mode != "expanded":
                if full and self.mode == "strip":  # 已經縮成一條了（先收再送的鍵）：那一條也拿掉
                    self.full_hide = True
                    self._hide_window()
                    self.mode = "hidden"
                    self.rt.hub.publish({"type": "ui", "op": "hidden"})
                return
            self.full_hide = full
            # 游標還停在右邊（空中滑鼠推到邊上叫出、選完一個工具）：要先離開一次才會再碰邊展開，不然一收又展開（S-A）
            self.watcher.collapse(rearm=self._cursor_at_edge())
        timer = threading.Timer(SINK, self._shrink)
        timer.daemon = True
        timer.start()

    def _cursor_at_edge(self) -> bool:
        try:
            cursor = self.platform.cursor_pos()
        except Exception:  # noqa: BLE001 — 讀不到游標：當作不在邊上（照常）
            return False
        return cursor is not None and self.watcher.at_edge(cursor, self._screen()[0])

    def _shrink(self) -> None:
        from ..runtime import WINDOW_TITLE

        with self._lock:
            if self.watcher.state != "collapsed":  # 這 0.28 秒裡又被叫出來了
                return
            dock = self.app.dock
            if self.full_hide:
                self._hide_window()  # 整個藏起來（S-A）：叫出時照樣「顯示但不拿焦點」回來
                self.mode = "hidden"
            elif dock == "edge" and self.fullscreen == "game":
                self._hide_window()  # 遊戲中：連那一條也不留（離開遊戲 set_fullscreen 會放回來）
                self.mode = "hidden"
            elif dock == "edge":
                self.platform.place_window(WINDOW_TITLE, self.strip_rect())
                self.mode = "strip"
            elif dock == "tray" and self.window is not None:
                self.window.hide()
                self.mode = "hidden"
            else:
                self.platform.minimize_window(WINDOW_TITLE)
                self.mode = "hidden"
        self.rt.hub.publish({"type": "ui", "op": "strip" if self.mode == "strip" else "hidden"})

    def _hide_window(self) -> None:
        from ..runtime import WINDOW_TITLE

        if self.window is not None:
            self.window.hide()
        else:
            self.platform.minimize_window(WINDOW_TITLE)

    def set_fullscreen(self, state: str) -> None:
        """``system.py`` 說前景是不是全螢幕（``none``｜``video``｜``game``）。收起來的時候才有差：
        遊戲＝那一條藏起來（碰右邊也不展開）；影片＝那一條變細；回到一般＝放回原本的那一條。**不搶焦點**。"""
        from ..runtime import WINDOW_TITLE

        with self._lock:
            old, self.fullscreen = self.fullscreen, state
            if old == state or self.mode == "expanded" or self.app.dock != "edge" or self.full_hide:
                return  # 整個藏起來的（S-A）：下次叫出之前那一條都不回來
            if state == "game":
                if self.mode != "strip":
                    return
                self._hide_window()
                self.mode = "hidden"
            else:
                if self.mode == "hidden" and not self.platform.show_without_focus(WINDOW_TITLE):
                    log.info("離開全螢幕：那一條叫不回來（不搶焦點的話），等下次展開")
                    return
                self.platform.place_window(WINDOW_TITLE, self.strip_rect())
                self.mode = "strip"
        self.rt.hub.publish({"type": "ui", "op": "strip" if self.mode == "strip" else "hidden"})

    def set_panel(self, panel: str) -> None:
        """開著設定、練習場時不自動收起；練習場要寬一點。"""
        from ..runtime import WINDOW_TITLE

        with self._lock:
            changed = (panel == "practice") != (self.panel == "practice")
            self.panel = panel
            if changed and self.mode == "expanded":
                self.platform.place_window(WINDOW_TITLE, self.full_rect())

    def public(self) -> dict:
        return {"name": self.name, "mode": self.mode, "dock": self.app.dock}

    # ------------------------------------------------------------ 滑鼠碰邊

    def tick(self) -> str | None:
        """讀一次游標、問 EdgeWatcher；要展開或收起就走 runtime 的那一條路（跟快捷鍵一樣）。"""
        screen, _work, _dpi = self._screen()
        hold = self.panel != "none"
        action = self.watcher.tick(self.clock(), self.platform.cursor_pos(), screen, self.current_rect(), hold=hold,
                                   blocked=self.fullscreen == "game")
        if action == "expand":
            self.rt.ui_show(source="edge")
        elif action == "collapse":
            self.rt.ui_hide(source="edge")
        return action

    def _watch(self) -> None:
        while not self._stop.wait(TICK):
            try:
                self.tick()
            except Exception:  # noqa: BLE001 — 讀不到游標（鎖定畫面）之類的，下一圈再說
                log.debug("邊緣偵測這一圈失敗", exc_info=True)

    # ------------------------------------------------------------ 原生的選檔視窗（設定畫面的「瀏覽…」）

    def pick(self, kind: str) -> str | None:
        import webview

        if self.window is None:
            return None
        ft = getattr(webview, "FileDialog", None)
        folder = getattr(ft, "FOLDER", None) if ft else getattr(webview, "FOLDER_DIALOG", 20)
        opener = getattr(ft, "OPEN", None) if ft else getattr(webview, "OPEN_DIALOG", 10)
        types = {"program": ("程式 (*.exe;*.cmd;*.bat;*.ps1;*.lnk)", "全部 (*.*)"),
                 "audio": ("音樂 (*.mp3;*.m4a;*.flac;*.wav;*.ogg;*.m3u;*.m3u8)", "全部 (*.*)")}.get(kind, ())
        got = self.window.create_file_dialog(folder if kind == "folder" else opener, allow_multiple=False,
                                             file_types=types)
        if not got:
            return None
        return got[0] if isinstance(got, (list, tuple)) else str(got)

    # ------------------------------------------------------------ 系統匣

    def _start_tray(self) -> None:
        try:
            import pystray

            from .art import tray_image
        except Exception as exc:  # noqa: BLE001 — 沒有系統匣也要能用
            log.warning("系統匣圖示開不起來：%s", exc)
            return

        def camera_on(_item=None) -> bool:
            return self.rt.camera_state.get("state") not in ("off", "error", "unavailable")

        menu = pystray.Menu(
            pystray.MenuItem("顯示 GestureToy", lambda: self.rt.ui_show(source="tray"), default=True),
            pystray.MenuItem("設定", self._open_settings),
            pystray.MenuItem("鏡頭", lambda: (self.rt.camera_off if camera_on() else self.rt.camera_on)(),
                             checked=camera_on),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("結束", self.quit),
        )
        self.tray = pystray.Icon("GestureToy", tray_image(), "GestureToy", menu)
        self.tray.run_detached()

    def _open_settings(self) -> None:
        self.rt.ui_show(source="tray")
        self.rt.hub.publish({"type": "ui", "op": "settings"})

    def quit(self) -> None:
        self._stop.set()
        if self.tray is not None:
            try:
                self.tray.stop()
            except Exception:  # noqa: BLE001
                pass
        if self.window is not None:
            try:
                self.window.destroy()
            except Exception:  # noqa: BLE001 — 已經關掉了
                pass

    # ------------------------------------------------------------ 主迴圈

    def _after_start(self) -> None:
        """GUI 迴圈起來之後（pywebview 在另一條執行緒呼叫）：擺好位置、拿掉工作列按鈕、開始看滑鼠。"""
        from ..runtime import WINDOW_TITLE

        for _ in range(100):  # 等視窗真的出現（標題是頁面的 <title>）
            if self.platform.window_rect(WINDOW_TITLE) is not None:
                break
            time.sleep(0.05)
        self.platform.place_window(WINDOW_TITLE, self.full_rect())
        self.platform.set_tool_window(WINDOW_TITLE)
        self.rt.pick_path = self.pick
        threading.Thread(target=self._watch, name="edge-watch", daemon=True).start()

    def run(self, server) -> int:
        """server 在背景執行緒跑；主執行緒給 pywebview（Windows 的 GUI 一定要在主執行緒）。"""
        import webview

        from ..runtime import WINDOW_TITLE

        serving = threading.Thread(target=server.run, name="server", daemon=True)
        serving.start()
        for _ in range(200):
            if server.started:
                break
            time.sleep(0.05)
        _screen, work, dpi = self._screen()
        r = self.full_rect()
        k = 96 / (dpi or 96)  # create_window 用的是 DIP；之後 _after_start 會用實體像素精確擺好
        self.window = webview.create_window(
            WINDOW_TITLE, self.url, x=round(r.left * k), y=round(r.top * k),
            width=round(r.width * k), height=round(r.height * k),
            frameless=True, on_top=True, resizable=False, easy_drag=False, background_color="#05060C", text_select=True,
        )
        self.window.events.closed += lambda: self._stop.set()
        try:
            webview.settings["ALLOW_DOWNLOADS"] = True  # 設定畫面的「匯出」
        except Exception:  # noqa: BLE001 — 舊版沒有這個設定
            pass
        if self.app.tray:
            self._start_tray()
        try:
            webview.start(self._after_start, private_mode=True)
        except Exception:  # noqa: BLE001 — 例如這台電腦沒有 WebView2：退回瀏覽器視窗，GestureToy 照常可以用
            log.exception("原生視窗開不起來，改用瀏覽器視窗（[app] shell = \"browser\" 可以直接用它）")
            self.rt.shell = None
            self.rt.open_window()
            try:
                while serving.is_alive():
                    serving.join(0.5)
            except KeyboardInterrupt:
                pass
        finally:
            self.quit()
            server.should_exit = True
            serving.join(timeout=5)
        return 0
