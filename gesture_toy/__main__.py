"""``python -m gesture_toy``：讀設定 → 起本機 server → 開啟動器視窗。

    python -m gesture_toy                 # 照設定檔
    python -m gesture_toy --check         # 只檢查設定檔
    python -m gesture_toy --camera on     # 這次開鏡頭（不改設定檔）
    python -m gesture_toy --dry-run       # 什麼都不真的做（Linux 上一律是這樣）
    python -m gesture_toy --fake-camera   # 合成的手（示範用，隱含 --dry-run）
    python -m gesture_toy --perf 20       # 開鏡頭 20 秒、印效能報告（dry-run；跟設定「效能」頁同一份）
    GestureToy.exe --selftest out.txt     # 打包好的 exe 自己檢查一遍（CI 跑它；exe 沒有主控台，結果寫進檔案）
    GestureToy.exe --stop                 # 請同一個資料夾在跑的那一份結束（安裝程式升級、解除安裝前用；instance.py）
"""

from __future__ import annotations

import argparse
import logging
import logging.handlers
import os
import secrets
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path

from . import __version__
from . import config as configmod
from .config import ConfigError

log = logging.getLogger("gesture_toy")


def home_dir() -> Path:
    """本機狀態（模型、瀏覽器設定檔、log）。你的設定檔在 paths.config_dir()。"""
    from . import paths

    return paths.state_dir()


def _utf8_stdio() -> None:
    # Windows 的系統編碼是 cp950；導到檔案或管線時一律用 UTF-8，emoji、中文才不會炸
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass


def _setup_logging(home: Path, verbose: bool) -> list[logging.Handler]:
    """主控台＋``logs/gesture-toy.log``（輪替）。**每一個 handler 都先過 ``history.REDACTOR``**（v0.4.0 P11、8.1）：
    名字、網址、路徑、指令的參數在寫出去之前換成記號，只留 id；``[privacy]`` 說不寫做了什麼就連 id 都不寫。"""
    from . import history

    root = logging.getLogger()
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s", "%H:%M:%S")
    added: list[logging.Handler] = []
    if sys.stderr is not None:  # pythonw 沒有主控台
        h = logging.StreamHandler(sys.stderr)
        h.setFormatter(fmt)
        added.append(history.install(h))
    (home / history.LOG_DIR).mkdir(parents=True, exist_ok=True)
    fh = logging.handlers.RotatingFileHandler(
        home / history.LOG_DIR / history.LOG_NAME, maxBytes=1_000_000, backupCount=2, encoding="utf-8"
    )
    fh.setFormatter(fmt)
    added.append(history.install(fh))
    for h in added:
        root.addHandler(h)
    for noisy in ("uvicorn", "uvicorn.error", "uvicorn.access", "httpx"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return added


def _say(text: str) -> None:
    if sys.stdout is not None:
        print(text, flush=True)


EXIT_ALREADY_RUNNING = 4  # start.bat 看這個碼：已經在跑、叫到前面了，不是錯誤


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m gesture_toy", description="GestureToy 生活啟動器")
    p.add_argument("--config", type=Path,
                   help="設定檔（預設是你的 %%APPDATA%%\\GestureToy\\actions.toml；第一次從範例建立）")
    p.add_argument("--port", type=int, help="覆寫 [app].port")
    p.add_argument("--camera", choices=("on", "off"), help="這次開／關鏡頭（不改設定檔）")
    p.add_argument("--dry-run", action="store_true", help="不真的送鍵、不開程式（只記錄）")
    p.add_argument("--fake-camera", action="store_true", help="用合成的手示範手勢（隱含 --dry-run）")
    p.add_argument("--no-browser", action="store_true", help="啟動時不開視窗")
    p.add_argument("--check", action="store_true", help="只檢查設定檔就結束")
    p.add_argument("--perf", type=float, metavar="SECONDS",
                   help="開鏡頭這麼多秒、印效能報告就結束（dry-run：動作不會真的執行；GestureToy 開著的話先結束它）")
    p.add_argument("--doctor", action="store_true",
                   help="檢查環境（Python、套件、設定檔、瀏覽器、port）就結束；start.bat 每次都先跑它")
    p.add_argument("--fix", action="store_true",
                   help="跟 --doctor 一起用：需要的時候在 .venv 裡 pip install（requirements 變了或套件不見了）")
    p.add_argument("--list-profiles", action="store_true",
                   help="列出 Chrome／Edge／Firefox 的帳號（網址動作的 profile 要寫的名字）就結束")
    p.add_argument("--selftest", nargs="?", const="", metavar="REPORT",
                   help="檢查這一份程式本身（套件、網頁、設定、手部模型、本機 server）就結束；"
                        "給了檔名就把結果也寫進那個檔（打包好的 exe 沒有主控台）")
    p.add_argument("--stop", action="store_true",
                   help="請同一個資料夾在跑的那一份 GestureToy 結束、等它結束（安裝程式升級與解除安裝前用）")
    p.add_argument("--verbose", action="store_true")
    p.add_argument("--version", action="version", version=f"GestureToy {__version__}")
    return p


def list_profiles() -> int:
    """印出這台機器上的瀏覽器帳號。信箱只印在螢幕上：不 log、不寫檔（這個指令根本不開 log 檔）。"""
    from .platform import browsers

    _say("網址動作的 profile 要寫的名字（左邊那一欄）：")
    for listing in browsers.list_profiles():
        name = browsers.DISPLAY[listing.browser]
        _say("")
        _say(f"{name}  {listing.source}")
        if listing.problem:
            _say(f"  {listing.problem}")
            continue
        if not listing.profiles:
            _say("  （沒有帳號）")
        width = max((len(pr.profile) for pr in listing.profiles), default=0) + 2
        for pr in listing.profiles:
            quoted = f'"{pr.profile}"'
            shown = pr.name if pr.name != pr.profile else ""
            note = f"（{pr.note}）" if pr.note else ""
            extra = "  ".join(x for x in (shown, pr.account, note) if x)
            _say(f"  profile = {quoted:<{width}}  {extra}".rstrip())
    _say("")
    _say('例：browser = "chrome"、profile = "Profile 1"；加 private = true 會開那個帳號的無痕視窗（不會帶著登入）。')
    _say("信箱只顯示在這個視窗，GestureToy 不會把它寫進任何檔案；貼到網路上之前記得遮掉。")
    return 0


def main(argv: list[str] | None = None) -> int:
    _utf8_stdio()
    args = build_parser().parse_args(argv)
    if args.selftest is not None:
        from . import selftest

        return selftest.run(report=Path(args.selftest) if args.selftest else None, say=_say)
    if args.stop:
        from . import instance
        from .platform import get_platform

        # 不開 log、不建設定檔：安裝程式在升級、解除安裝前跑它，只做「請它結束、等它結束」
        return instance.stop(get_platform(dry_run=os.name != "nt"), home_dir(), say=_say)
    if args.list_profiles:
        return list_profiles()  # 在開 log 檔之前：信箱一個字都不會進 log
    if args.doctor:
        from . import doctor  # 只用標準庫：還沒裝 fastapi 時也跑得起來

        return doctor.run(config_path=args.config, camera=args.camera == "on", fix=args.fix, port=args.port,
                          say=_say)
    home = home_dir()
    _setup_logging(home, args.verbose)

    from . import paths

    notice = ""
    if args.config is None:
        setup = paths.ensure_user_config()  # 第一次：搬舊的 config/actions.toml 或從範例複製
        notice = setup.note
        if notice:
            _say(notice)
            log.info("%s", notice)
    try:
        cfg = configmod.load(args.config)
    except ConfigError as exc:
        _say(str(exc))
        return 2
    from . import history

    history.REDACTOR.update(cfg)  # runtime 起來之前的 log 也只寫 id（之後設定換了由 history.HistoryExt 更新）

    if args.check:
        n_user = sum(1 for a in cfg.actions.values() if not a.builtin)
        _say(f"OK：{cfg.source}")
        _say(f"  動作 {n_user} 個、選單首頁 {len(cfg.launcher)} 項、手勢綁定 {len(cfg.bindings)} 個")
        for g, aid in cfg.bindings.items():
            _say(f"  {g:12s} → {aid}（{cfg.actions[aid].label}）")
        return 0

    file_camera = cfg.camera.enabled  # 設定檔寫的：--camera 只管這一次，設定檔自己改了才換回照設定檔（runtime.override_camera）
    if args.camera:
        cfg = replace(cfg, camera=replace(cfg.camera, enabled=args.camera == "on"))

    if args.perf is not None:
        return _perf(args, cfg, home)

    from .platform import get_platform
    from .runtime import Runtime
    from .server import create_app
    import uvicorn

    from .doctor import probe_port
    from .runtime import WINDOW_TITLE

    dry = args.dry_run or args.fake_camera or os.name != "nt"
    platform = get_platform(dry_run=dry)
    port = args.port or cfg.app.port
    taken = probe_port(port)
    if taken == "gesturetoy":
        # 已經在跑了：不要開第二個（第二個也綁不到 port），把在跑的那個叫到前面就好
        if platform.supports_windows and platform.focus_window(WINDOW_TITLE):
            _say(f"GestureToy 已經在跑了（port {port}），把它的視窗叫到前面了。")
        else:
            keys = " + ".join(cfg.app.summon_hotkey) or "（沒有設定快捷鍵）"
            _say(f"GestureToy 已經在跑了（port {port}），但找不到它的視窗：按 {keys} 叫出來，"
                 "或關掉原本那個主控台再重開。")
        return EXIT_ALREADY_RUNNING
    if taken == "other":
        _say(f"127.0.0.1:{port} 被別的程式用了。換一個 port：設定檔 [app] port，或 --port {port + 1}。")
        return 3

    token = secrets.token_urlsafe(24)
    rt = Runtime(cfg, platform, token=token, port=port, home=home, fake_camera=args.fake_camera)
    rt.notice = notice
    rt.camera_forced = args.camera == "on"  # start-camera.bat：模型還沒下載也開（[camera] enabled 只在都裝好時才開）
    if args.camera:
        rt.override_camera(args.camera == "on", file_camera)  # 存設定（重新載入）之後也照它，直到設定檔的 enabled 自己變了
    app = create_app(rt)
    class _Server(uvicorn.Server):
        def handle_exit(self, sig, frame):  # Ctrl+C：先讓 SSE 串流結束，uvicorn 才不用等到逾時
            rt.hub.close_from_signal()
            super().handle_exit(sig, frame)

    server = _Server(uvicorn.Config(
        app, host="127.0.0.1", port=port, log_level="warning", access_log=False,
        timeout_graceful_shutdown=2, lifespan="on",
        log_config=None,  # 用我們自己的 logging：pythonw 沒有 stderr，uvicorn 預設的設定會寫到 None
    ))

    from . import instance

    def stop_requested() -> None:
        """安裝程式（或 --stop）請我們結束：跟系統匣的「結束」走同一條路。"""
        log.info("收到「請結束」（安裝程式或 --stop），正在結束")
        if rt.shell is not None:
            rt.shell.quit()
        rt.hub.close_from_signal()
        server.should_exit = True

    leave = instance.announce(platform, home, stop_requested)
    try:
        return _serve(args, cfg, rt, server, platform, dry)
    finally:
        leave()


def _perf(args, cfg, home: Path) -> int:
    """``--perf N``：開鏡頭 N 秒、印效能報告（gesture_toy/perf.py）。一律 dry-run、不起 server、不開視窗。"""
    from . import perf
    from .gestures.camera import camera_support
    from .platform import get_platform
    from .runtime import Runtime

    if not args.fake_camera:
        ok, why = camera_support()
        if not ok:
            _say(why)
            return 2
    rt = Runtime(cfg, get_platform(dry_run=True), token=secrets.token_urlsafe(8), port=0, home=home,
                 fake_camera=args.fake_camera)
    try:
        return perf.measure(rt, max(1.0, args.perf), _say)
    finally:
        rt.shutdown()


def _serve(args, cfg, rt, server, platform, dry: bool) -> int:
    """起 server、開視窗，直到結束（系統匣的「結束」、Ctrl+C、--stop）。"""
    _say(f"GestureToy {__version__}  ·  {'DRY-RUN（只記錄、不執行）' if dry else 'Windows'}  ·  設定檔 {cfg.source}")
    _say(f"啟動器網址（含這次的 token，只在這個視窗顯示）：\n  {rt.url}")
    if cfg.app.summon_hotkey:
        _say(f"全域快捷鍵：{' + '.join(cfg.app.summon_hotkey)}　｜　Ctrl+C 結束")

    from .shell import choose

    if choose(cfg.app.shell_mode, platform.supports_windows) == "webview" and not args.no_browser \
            and cfg.app.browser != "none":
        # 原生視窗：永遠在最上層、收成右邊一條、系統匣。主執行緒給 GUI，server 在背景
        from .shell.webview import WebviewShell

        shell = WebviewShell(rt, rt.url)
        rt.shell = shell
        _say("視窗：原生（WebView2）· 收起時" + {"edge": "縮成右邊一條", "tray": "藏到系統匣",
                                                 "minimize": "縮到工作列"}[cfg.app.dock] + " · 系統匣可以結束")
        try:
            return shell.run(server)
        finally:
            _say("GestureToy 已結束")

    if cfg.app.open_on_start and not args.no_browser:
        def open_when_ready() -> None:
            for _ in range(100):
                if server.started:
                    rt.open_window()
                    return
                time.sleep(0.05)
        threading.Thread(target=open_when_ready, name="open-window", daemon=True).start()

    try:
        server.run()
    except KeyboardInterrupt:  # uvicorn 收完尾會把 Ctrl+C 再丟一次
        pass
    _say("GestureToy 已結束")
    return 0


if __name__ == "__main__":
    sys.exit(main())
