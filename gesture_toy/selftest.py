"""自我檢查：``python -m gesture_toy --selftest [REPORT]``（打包好的 exe：``GestureToy.exe --selftest out.txt``）。

doctor 檢查的是**這台電腦**（Python、.venv、pip、port）；selftest 檢查的是**這一份程式**：
該帶的東西都在、都載得起來。CI 在 Windows 上建完 exe 就跑它；擁有者懷疑 exe 壞了也可以跑。

- 不開鏡頭、不開視窗、不送鍵、不連網：手部模型用打包進 exe 的那一份（原始碼還沒下載過就跳過）。
- 東西放在哪裡照 ``paths.py``：exe 的使用者資料一定不在 exe 旁邊（%APPDATA%／%LOCALAPPDATA% 底下）。
- 手勢庫（``gestures/library``，純 Python）：目錄、舊名字、一小段合成的手（張開手掌停住→右滑、比讚）真的觸發，
  走跟鏡頭一樣的路（``HandTracker`` → ``gestures/link.py`` → ``GestureEngine``）；自己錄的手勢讀得起來。幾十毫秒。
- 本機 server 真的起一次（隨機 port、dry-run 平台、鏡頭關、不開視窗），用 http.client 打首頁、靜態檔、
  ``/api/state``，再關掉——uvicorn 有些模組是用字串載入的，打包漏掉只有真的起一次才看得到。
- 一行一個結果，格式跟 doctor 一樣（``[OK]``／``[!!]``／``[XX]``／``[--]``）。給了 REPORT 就也寫進那個檔
  （UTF-8）：exe 是視窗程式，沒有主控台可以印。
- 一項檢查出例外不會拖垮其他項：每一項各自 try，例外本身就是那一項的 ``[XX]``。
- 「請結束」訊號（安裝程式的 ``--stop`` 靠它）：用一個只給這次自我檢查的名字，建、發、收一次。
"""

from __future__ import annotations

import http.client
import importlib
import importlib.util
import json
import os
import pkgutil
import platform as pyplatform
import re
import socket
import sys
import tempfile
import threading
import time
import traceback
from dataclasses import replace
from importlib import metadata
from pathlib import Path
from typing import Callable

from . import __version__, paths
from .doctor import FAIL, INFO, OK, WARN, Report

SERVER_START_TIMEOUT = 15.0
REQUIRED_MODULES = ("fastapi", "uvicorn", "starlette", "pydantic")
CAMERA_MODULES = ("cv2", "mediapipe", "numpy")
OPTIONAL_MODULES = (("webview", "pywebview"), ("pystray", "pystray"))
# 手部模型的路徑有非 ASCII 的字（中文的使用者名稱）時，鏡頭那一行多寫這一句；冒煙測試（packaging/smoke_test.ps1）
# 把程式裝進有中文的資料夾，就是看裝好的 exe 的報告裡有沒有這一句的 [OK]（v0.3.0：MediaPipe 開不了中文路徑）
NON_ASCII_NOTE = "from a non-ASCII folder"


# ---------------------------------------------------------------- 個別檢查

def bundled_model_path(name: str) -> Path:
    """打包進 exe 的模型放的地方（packaging/gesture_toy.spec 放進 ``models/``）。"""
    return paths.bundle_root() / "models" / name


def check_locations(r: Report) -> None:
    kind = "packaged app (PyInstaller)" if paths.frozen() else "source checkout"
    r.add(INFO, f"Running from a {kind}: {paths.bundle_root()}")
    folders = {"settings": paths.config_dir(), "state": paths.state_dir()}
    r.add(INFO, "User data: " + "; ".join(f"{k} {paths.display(v)}" for k, v in folders.items()))
    if paths.frozen() and not os.environ.get("GESTURE_TOY_HOME"):
        exe_dir = Path(sys.executable).resolve().parent
        inside = [k for k, v in folders.items() if v.resolve().is_relative_to(exe_dir)]
        if inside:
            r.add(FAIL, f"User data ({', '.join(inside)}) would be written next to the exe ({exe_dir}).",
                  "It must live under %APPDATA% / %LOCALAPPDATA% (gesture_toy/paths.py).")
            return
    for name, folder in folders.items():
        try:
            folder.mkdir(parents=True, exist_ok=True)
            probe = folder / f".selftest-{os.getpid()}.tmp"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
        except OSError as exc:
            r.add(FAIL, f"Cannot write to the {name} folder: {exc}",
                  "Fix: check the folder's permissions, or set GESTURE_TOY_HOME to a writable folder.")
            return
    r.add(OK, "User data folders are writable")


def _version(mod, package: str = "") -> str:
    v = getattr(mod, "__version__", "")
    if not v and package:
        try:
            v = metadata.version(package)
        except metadata.PackageNotFoundError:
            pass
    return str(v or "?")


def check_imports(r: Report) -> None:
    import gesture_toy

    got = []
    for name in REQUIRED_MODULES:
        mod = importlib.import_module(name)
        got.append(f"{name} {_version(mod)}")
    missing_optional: list[str] = []
    broken: list[str] = []
    count = 0

    def onerror(name: str) -> None:
        broken.append(f"{name}: {sys.exc_info()[1]!r}")

    for info in pkgutil.walk_packages(gesture_toy.__path__, "gesture_toy.", onerror=onerror):
        try:
            importlib.import_module(info.name)
            count += 1
        except ModuleNotFoundError as exc:
            # 選配的第三方套件沒裝（例如原始碼沒裝 pywebview）不是這一份程式壞了；自己的模組不見才是
            if exc.name and not exc.name.startswith("gesture_toy"):
                missing_optional.append(f"{info.name} (needs {exc.name})")
            else:
                broken.append(f"{info.name}: {exc!r}")
        except Exception as exc:  # noqa: BLE001 — import 時出任何事都要看得到
            broken.append(f"{info.name}: {exc!r}")
    if broken:
        r.add(FAIL, f"{len(broken)} GestureToy module(s) fail to import:", *[f"  - {b}" for b in broken])
    else:
        r.add(OK, f"Python modules: {count} GestureToy modules import ({', '.join(got)})")
    if missing_optional:
        level = WARN if paths.frozen() else INFO
        r.add(level, "Some modules need a package that is not installed:",
              *[f"  - {m}" for m in missing_optional])


def check_web(r: Report) -> None:
    from .runtime import WINDOW_TITLE
    from .server import WEB_DIR

    index = WEB_DIR / "index.html"
    if not index.is_file():
        r.add(FAIL, f"Web page is missing: {index}")
        return
    html = index.read_text(encoding="utf-8")
    refs = sorted(set(re.findall(r'["\']/static/([^"\'?#]+)', html)))
    missing = [x for x in refs if not (WEB_DIR / x).is_file()]
    if missing:
        r.add(FAIL, f"Web assets referenced by index.html are missing in {WEB_DIR}:", *[f"  - {m}" for m in missing])
        return
    if f"<title>{WINDOW_TITLE}</title>" not in html:
        r.add(FAIL, "index.html's <title> does not match runtime.WINDOW_TITLE (finding the window depends on it).")
        return
    r.add(OK, f"Web assets: index.html and {len(refs)} files it loads ({WEB_DIR})")


def check_gestures(r: Report) -> None:
    """手勢庫：目錄＝能綁的名字、舊名字對得上、合成的手照真的那條路跑一次會觸發（不開鏡頭、不碰設定）。"""
    from .gestures import link, registry
    from .gestures.hands import HandTracker
    from .gestures.library import BUILTIN_IDS, CustomStore, GestureEngine, catalog
    from .gestures.library.synth import Script, move, still
    from .gestures.synthetic import library_frames

    t0 = time.monotonic()
    cat = catalog()
    missing = [e["id"] for e in cat if registry.get(e["id"]) is None]
    if len(cat) != len(BUILTIN_IDS) or missing:
        r.add(FAIL, f"The gesture catalog and the binding names disagree: {missing or len(cat)}")
        return
    wrong = {old: new for old, new in registry.ALIASES.items() if registry.get(new) is None}
    if wrong:
        r.add(FAIL, f"Old gesture names point nowhere: {wrong}")
        return
    want = ["motion.swipe_right", "pose.thumbs_up"]
    s = Script(seed=1, noise=0.01, variation=0.0)
    s.add(0.8, still("open_palm", (0.35, 0.5))).add(0.2, move("open_palm", (0.35, 0.5), (0.75, 0.5)))
    s.add(0.3, still("open_palm", (0.75, 0.5))).gone(0.6).add(1.2, still("thumbs_up", (0.5, 0.5))).gone(0.3)
    engine = GestureEngine(link.engine_config(HandTracker().cfg), enabled=set(want))
    tracker = HandTracker()
    fired = []
    for t, hands in library_frames(s.build()):
        tracker.update(t, hands)
        fired += [e.name for e in engine.update(link.to_frame(t, tracker.last)) if e.phase == "fire"]
    ms = (time.monotonic() - t0) * 1000
    if fired != want:
        r.add(FAIL, f"The gesture library did not fire as expected on synthetic hands: got {fired}, want {want}")
        return
    r.add(OK, f"Gesture library: {len(cat)} gestures; a synthetic swipe and thumbs-up fire once each ({ms:.0f} ms)")
    folder = paths.gestures_dir()
    items, errors = CustomStore(folder).load_all()
    if errors:
        r.add(WARN, f"Some recorded gestures in {paths.display(folder)} cannot be read (they are skipped):",
              *[f"  - {e}" for e in errors[:8]])
    elif items:
        r.add(INFO, f"Recorded gestures: {len(items)} in {paths.display(folder)}")


def check_config(r: Report):
    from . import config as configmod

    seed = paths.bundle_root() / "config" / "actions.example.toml"  # 第一次啟動時複製給使用者的那一份
    try:
        configmod.load(seed)
    except configmod.ConfigError as exc:
        r.add(FAIL, f"The bundled example config has {len(exc.problems)} problem(s):",
              *[f"  - {p}" for p in exc.problems[:12]])
        return None
    check_packs(r)
    check_kits(r)
    try:
        cfg = configmod.load(None)
    except configmod.ConfigError as exc:
        r.add(FAIL, f"Config {paths.display(exc.source) if exc.source else '?'} has {len(exc.problems)} problem(s):",
              *[f"  - {p}" for p in exc.problems[:12]],
              "GestureToy refuses to start with these. Fix the file (it must be UTF-8).")
        return None
    n = sum(1 for a in cfg.actions.values() if not a.builtin)
    where = paths.display(cfg.source) if cfg.source else "?"
    r.add(OK, f"Config loads: {where} ({n} actions, {len(cfg.bindings)} gestures bound)")
    return cfg


def check_packs(r: Report) -> None:
    """擴充組（config/packs/*.toml，spec 帶進 exe）：每一個都要讀得起來（設定那一段過同一個驗證器）。"""
    from . import packs as packmod

    folder = paths.packs_dir()
    files = sorted(folder.glob("*.toml")) if folder.is_dir() else []
    bad = []
    for f in files:
        try:
            packmod.parse(f.read_text(encoding="utf-8-sig"), source=f, expect_id=f.stem)
        except (OSError, UnicodeDecodeError, packmod.PackError) as exc:
            bad.append(f"  - {f.name}: {exc}")
    if bad:
        r.add(FAIL, f"{len(bad)} bundled pack(s) do not load:", *bad)
    else:
        r.add(INFO, f"Packs: {len(files)} ({', '.join(f.stem for f in files) or 'none'})")


def check_kits(r: Report) -> None:
    """內建工具組（config/kits/*.toml，spec 帶進 exe；v0.4.0 P5）：種子的首頁就是它們，少了一組或讀不起來＝失敗。"""
    from . import kits as kitmod

    cat = kitmod.load_catalog(paths.kits_dir())
    seed = paths.bundle_root() / "config" / "actions.example.toml"
    from . import config as configmod

    missing = [k for k in configmod.load(seed).kits.enabled if k not in cat.kits]
    if cat.problems or missing or not cat.kits:
        r.add(FAIL, f"Bundled kits are broken ({paths.display(paths.kits_dir())}):",
              *[f"  - {p}" for p in cat.problems[:12]], *[f"  - the seed enables {k!r} but it is not there" for k in missing])
    else:
        r.add(INFO, f"Kits: {len(cat.kits)} ({', '.join(cat.kits)})")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _get(port: int, path: str, headers: dict | None = None) -> tuple[int, bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET", path, headers={"Host": f"127.0.0.1:{port}", **(headers or {})})
        resp = conn.getresponse()
        return resp.status, resp.read()
    finally:
        conn.close()


def check_server(r: Report, cfg) -> None:
    """跟 __main__ 一樣的方式起 uvicorn，但：隨機 port、dry-run、鏡頭關、不開視窗、狀態寫在暫存資料夾。"""
    import uvicorn

    from .platform import DryRunPlatform
    from .runtime import WINDOW_TITLE, Runtime
    from .server import TOKEN_HEADER, create_app

    cfg = replace(cfg, camera=replace(cfg.camera, enabled=False),
                  app=replace(cfg.app, browser="none", open_on_start=False))
    port = _free_port()
    token = "selftest-" + os.urandom(8).hex()
    with tempfile.TemporaryDirectory(prefix="gesturetoy-selftest-") as tmp:
        rt = Runtime(cfg, DryRunPlatform(), token=token, port=port, home=Path(tmp))
        server = uvicorn.Server(uvicorn.Config(
            create_app(rt, reload_interval=0), host="127.0.0.1", port=port, log_level="warning",
            access_log=False, timeout_graceful_shutdown=1, lifespan="on", log_config=None,
        ))
        errors: list[BaseException] = []

        def serve() -> None:
            try:
                server.run()
            except BaseException as exc:  # noqa: BLE001 — 包括 SystemExit（uvicorn 綁不到 port 會 exit）
                errors.append(exc)

        thread = threading.Thread(target=serve, name="selftest-server", daemon=True)
        t0 = time.monotonic()
        thread.start()
        while not server.started and thread.is_alive() and time.monotonic() - t0 < SERVER_START_TIMEOUT:
            time.sleep(0.05)
        try:
            if not server.started:
                why = repr(errors[0]) if errors else f"not up after {SERVER_START_TIMEOUT:.0f} s"
                r.add(FAIL, f"The local server did not start: {why}")
                return
            started_ms = (time.monotonic() - t0) * 1000
            status, body = _get(port, "/")
            if status != 200 or WINDOW_TITLE.encode("utf-8") not in body:
                r.add(FAIL, f"GET / answered {status} without the launcher page.")
                return
            status, _ = _get(port, "/static/app.js")
            if status != 200:
                r.add(FAIL, f"GET /static/app.js answered {status}.")
                return
            status, body = _get(port, "/api/state", {TOKEN_HEADER: token})
            state = json.loads(body.decode("utf-8")) if status == 200 else {}
            if status != 200 or state.get("version") != __version__:
                r.add(FAIL, f"GET /api/state answered {status}: {body[:200]!r}")
                return
            status, _ = _get(port, "/api/state")
            if status != 403:
                r.add(FAIL, f"GET /api/state without the token answered {status}, expected 403.")
                return
            r.add(OK, f"Local server: started in {started_ms:.0f} ms; page, static files and API answer "
                      f"(uvicorn {_version(uvicorn)})")
        finally:
            server.should_exit = True
            thread.join(timeout=10)


def check_camera(r: Report, home: Path) -> None:
    """鏡頭那條路需要的東西（不開鏡頭）：OpenCV、MediaPipe 的原生程式庫、手部模型真的載得起來。"""
    missing = [m for m in CAMERA_MODULES if importlib.util.find_spec(m) is None]
    if missing:
        if paths.frozen():
            r.add(FAIL, f"Camera packages are missing from the app: {', '.join(missing)}",
                  "The build must install requirements-camera.txt before running PyInstaller.")
        else:
            r.add(INFO, f"Camera packages not installed ({', '.join(missing)}): hand gestures are off. "
                        "start-camera.bat installs them.")
        return
    import cv2
    import mediapipe as mp
    import numpy as np
    from mediapipe.tasks.python import BaseOptions, vision

    from .gestures.camera import base_options
    from .gestures.model import MODEL_NAME, MODEL_SHA256, sha256_of

    frame = np.zeros((48, 64, 3), dtype=np.uint8)
    rgb = cv2.cvtColor(cv2.flip(frame, 1), cv2.COLOR_BGR2RGB)  # 跟 camera.py 同樣的兩步
    r.add(OK, f"Camera packages: opencv {cv2.__version__}, mediapipe {_version(mp)}, numpy {np.__version__}")

    model = bundled_model_path(MODEL_NAME)
    where = "bundled"
    if not model.is_file():
        if paths.frozen():
            r.add(FAIL, f"The hand model is not bundled (expected {model}).")
            return
        model = home / "models" / MODEL_NAME
        where = "cached"
        if not model.is_file():
            r.add(INFO, "Hand model not downloaded yet (first camera start does it); skipped loading it.")
            return
    digest = sha256_of(model)
    if digest != MODEL_SHA256:
        r.add(FAIL, f"The {where} hand model has the wrong SHA-256 ({digest}): {model}")
        return
    t0 = time.monotonic()
    options = vision.HandLandmarkerOptions(
        base_options=base_options(model, BaseOptions),  # 跟鏡頭同一條路：讀成 bytes 給 MediaPipe（路徑有中文也開得了）
        running_mode=vision.RunningMode.VIDEO, num_hands=1,
    )
    landmarker = vision.HandLandmarker.create_from_options(options)
    try:
        result = landmarker.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), 0)
    finally:
        landmarker.close()
    ms = (time.monotonic() - t0) * 1000
    folder = "" if str(model).isascii() else f", {NON_ASCII_NOTE}"
    r.add(OK, f"Hand model ({where}, SHA-256 ok{folder}) loads and runs: {len(result.hand_landmarks)} hands "
              f"on a blank frame, {ms:.0f} ms")


def check_optional(r: Report) -> None:
    """選配的視窗套件（懸浮視窗、系統匣）：有裝就要載得起來；沒裝只是資訊。"""
    for module, package in OPTIONAL_MODULES:
        if importlib.util.find_spec(module) is None:
            r.add(INFO, f"{package} is not included (optional).")
            continue
        try:
            mod = importlib.import_module(module)
        except Exception as exc:  # noqa: BLE001
            if os.name != "nt" and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
                # Linux／容器沒有桌面：pystray 這類 GUI 套件一 import 就要連顯示器，失敗是預期的，不算這一份程式壞掉
                r.add(INFO, f"{package} needs a desktop session to import; none here ({exc!r}).")
                continue
            r.add(FAIL, f"{package} is included but does not import: {exc!r}")
            continue
        r.add(OK, f"{package} {_version(mod, package)} imports")
        if module == "webview":
            check_webview_runtime(r, mod)


def check_media(r: Report, *, system: str = os.name) -> None:
    """媒體控制（PyWinRT，Windows 才有）：只 import（載入 projection 的表格），不連系統的媒體服務。
    exe 裡載不起來＝打包漏了表格（packaging/gesture_toy.spec、docs/media.md「打包」）。"""
    from .platform.media_smtc import PACKAGE, import_problem

    if system != "nt":
        r.add(INFO, f"Media control ({PACKAGE}) is Windows-only; here the media keys are the only way.")
        return
    check_uia(r)
    problem = import_problem()
    if not problem:
        try:
            version = metadata.version(PACKAGE)
        except metadata.PackageNotFoundError:
            version = "?"
        r.add(OK, f"Media control: {PACKAGE} {version} loads its projection tables")
    elif paths.frozen():
        r.add(FAIL, f"Media control does not load in the app: {problem}",
              "The build must install requirements.txt (winrt-Windows.Media.Control) before running PyInstaller.")
    else:
        r.add(WARN, f"Media control is not available: {problem}", "The media keys still work.")


def check_uia(r: Report) -> None:
    """UI Automation（按 YouTube 自己的「略過」）：comtypes 在一條丟掉的執行緒裡 import（它一 import 就初始化那條執行緒的 COM），
    不建任何 COM 物件。"""
    box: dict = {}

    def load() -> None:
        try:
            import comtypes

            box["version"] = getattr(comtypes, "__version__", "?")
        except Exception as exc:  # noqa: BLE001
            box["error"] = exc

    t = threading.Thread(target=load, name="selftest-uia", daemon=True)
    t.start()
    t.join(10)
    if "version" in box:
        r.add(OK, f"UI Automation: comtypes {box['version']} imports (pressing YouTube's own Skip button)")
    elif paths.frozen():
        r.add(FAIL, f"UI Automation does not load in the app: {box.get('error', 'timed out')!r}")
    else:
        r.add(WARN, f"UI Automation is not available: {box.get('error', 'timed out')!r}",
              "Only pressing YouTube's Skip button needs it; run start.bat to install comtypes.")


def check_webview_runtime(r: Report, webview) -> None:
    """pywebview 在 Windows 上靠 pythonnet（.NET）＋ WebView2 的組件開視窗：打包最容易漏的就是這兩樣。

    不開視窗：只確認檔案在、``clr`` 載得起來（會把 .NET 載進這個行程，沒有別的副作用）。
    ``webview/js/`` 是它注入每個網頁的腳本，每個系統都要有。
    """
    js = Path(webview.__file__).resolve().parent / "js"
    if not (js / "api.js").is_file():
        r.add(FAIL, f"pywebview's JavaScript files are missing (looked in {js}).",
              "The native window would open without its bridge; the build must collect webview/js.")
        return
    if os.name != "nt":
        return
    lib = Path(webview.__file__).resolve().parent / "lib"
    if not any(lib.rglob("Microsoft.Web.WebView2.Core.dll")):
        r.add(FAIL, f"pywebview's WebView2 assemblies are missing (looked in {lib}).",
              "The native window cannot open; the build must collect webview/lib (PyInstaller hook-webview).")
        return
    try:
        importlib.import_module("clr")
    except Exception as exc:  # noqa: BLE001
        r.add(FAIL, f"pythonnet (clr) does not load: {exc!r}", "The native window cannot open without it.")
        return
    r.add(OK, "pywebview's Windows runtime: WebView2 assemblies present, pythonnet loads")


def check_stop_signal(r: Report) -> None:
    """安裝程式升級、解除安裝前會跑 ``GestureToy.exe --stop``（gesture_toy/instance.py）：它靠的訊號在這台電腦上建得起來、
    發得出去、收得到。名字只給這次自我檢查用，不會碰到真的在跑的那一份。"""
    from . import instance
    from .platform import get_platform

    platform = get_platform(dry_run=os.name != "nt")
    name = f"{instance.signal_name()}-selftest-{os.getpid()}"
    got = threading.Event()
    close = platform.listen_for_stop(name, got.set)
    if close is None:
        r.add(FAIL, "The stop signal for --stop cannot be created on this computer.",
              "The installer could not ask a running GestureToy to quit before an upgrade or uninstall.")
        return
    try:
        sent = platform.request_stop(name)
        heard = got.wait(5.0)
    finally:
        close()
    gone = not platform.is_listening(name)
    if not (sent and heard and gone):
        r.add(FAIL, f"The stop signal for --stop does not work (sent {sent}, heard {heard}, released {gone}).")
        return
    r.add(OK, f"Stop signal for --stop works ({platform.name})")


# ---------------------------------------------------------------- 全部

CHECKS: tuple[tuple[str, Callable], ...] = (
    ("locations", check_locations),
    ("imports", check_imports),
    ("web", check_web),
    ("gestures", check_gestures),
    ("stop", check_stop_signal),
)


def run(*, report: Path | None = None, say: Callable[[str], None] = print, home: Path | None = None) -> int:
    lines: list[str] = []

    def out(text: str) -> None:
        lines.append(text)
        say(text)

    r = Report(out)
    home = home or paths.state_dir()
    t0 = time.monotonic()
    out("")
    out(f"GestureToy {__version__} selftest  ·  Python {pyplatform.python_version()} "
        f"({pyplatform.architecture()[0]})  ·  {pyplatform.platform()}")

    def guarded(name: str, fn: Callable, *args):
        try:
            return fn(r, *args)
        except Exception as exc:  # noqa: BLE001 — 一項壞了，其他項照跑
            tb = traceback.format_exception(exc)
            r.add(FAIL, f"Check '{name}' crashed: {exc!r}", *[ln.rstrip() for ln in "".join(tb[-6:]).splitlines()])
            return None

    try:
        for name, fn in CHECKS:
            guarded(name, fn)
        cfg = guarded("config", check_config)
        if cfg is not None:
            guarded("server", check_server, cfg)
        guarded("camera", check_camera, home)
        guarded("optional", check_optional)
        guarded("media", check_media)
        out("")
        took = time.monotonic() - t0
        if r.failed:
            out(f"Selftest FAILED: {r.counts[FAIL]} problem(s) above ({took:.1f} s).")
        else:
            warn = r.counts[WARN]
            out(f"Selftest passed ({took:.1f} s)." if not warn else f"Selftest passed with {warn} warning(s) ({took:.1f} s).")
    finally:
        if report is not None:
            report.parent.mkdir(parents=True, exist_ok=True)
            report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 1 if r.failed else 0
