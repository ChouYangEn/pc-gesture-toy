"""環境檢查：``python -m gesture_toy --doctor [--fix] [--camera on]``。start.bat 每次啟動前都跑它。

一行一個結果，開頭是 ``[OK]``（沒問題）、``[!!]``（可以用，但你該知道）、``[XX]``（不修不能用）、
``[--]``（資訊）、``[..]``（正在做），有問題的那行下面一定接一句「怎麼修」。

- **只用標準函式庫**：還沒裝 fastapi 的時候也要跑得起來（它就是要告訴你該裝了）。
- ``--fix``：只在 ``.venv`` 裡、而且**需要的時候**才 ``pip install``——requirements 的內容變了（記在
  ``.venv/gesture-toy-installed.json`` 的雜湊對不上）或套件不見了。不在 venv 裡就不裝（不碰系統的 Python）。
- 輸出用英文：start.bat 只能是 ASCII（Windows 用 cp950 讀 .bat），同一個視窗裡的字一致比較好讀。
  設定檔的錯誤訊息照原樣（中文）印出來。
- 不開鏡頭（檢查不需要看到你）。
"""

from __future__ import annotations

import hashlib
import http.client
import importlib
import importlib.util
import json
import os
import socket
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from . import config as configmod

OK, WARN, FAIL, INFO, BUSY = "OK", "!!", "XX", "--", ".."

BASE_REQ = "requirements.txt"
CAMERA_REQ = "requirements-camera.txt"
BASE_MODULES = ("fastapi", "uvicorn", "tomlkit")
CAMERA_MODULES = ("mediapipe", "cv2")
STAMP_NAME = "gesture-toy-installed.json"

# 哪些 Python 能用（start.bat 的 :try_python 寫的是同一組數字，tests/test_doctor.py 對過）：
# - 3.11 以上：config.py 要 tomllib。
# - 鏡頭套件（mediapipe、opencv、numpy、matplotlib）在 Windows（win_amd64）有現成 wheel 的是 3.11～3.15
#   （2026-12 查 PyPI：3.16 的 numpy／matplotlib／pydantic-core 還沒有 wheel，連 fastapi 都要自己編譯）。
# - 3.12 最穩：start.bat 第一個找它，Windows 上的建置也用它。
PY_MIN = (3, 11)
CAMERA_PY_MAX = (3, 15)
PY_PREFERRED = (3, 12)
WINGET_PYTHON = "winget install -e --id Python.Python.3.12 --scope user"


def python_fits_camera(version: tuple[int, ...] | None = None) -> bool:
    """這個 Python 有沒有鏡頭套件的 wheel（3.11～3.15）。"""
    v = tuple((version or sys.version_info)[:2])
    return PY_MIN <= v <= CAMERA_PY_MAX


def camera_python_problem(version: tuple[int, ...] | None = None) -> str:
    """鏡頭套件裝不起來的原因（版本不合）；合的話回空字串。"""
    v = tuple((version or sys.version_info)[:2])
    if python_fits_camera(v):
        return ""
    shown = ".".join(map(str, v))
    lo, hi = ".".join(map(str, PY_MIN)), ".".join(map(str, CAMERA_PY_MAX))
    return (f"Python {shown} has no camera packages (mediapipe and opencv publish Windows wheels for "
            f"{lo} to {hi}). Install Python 3.12 ({WINGET_PYTHON}), delete .venv and run start.bat again.")


def frozen() -> bool:
    """PyInstaller 打包的 exe：套件都包在裡面，不用（也不能）pip install。"""
    return bool(getattr(sys, "frozen", False))


@dataclass
class Report:
    say: Callable[[str], None] = print
    counts: dict[str, int] = field(default_factory=lambda: {OK: 0, WARN: 0, FAIL: 0, INFO: 0, BUSY: 0})

    def add(self, level: str, title: str, *more: str) -> None:
        self.counts[level] += 1
        self.say(f"[{level}] {title}")
        for line in more:
            if line:
                self.say(f"     {line}")

    @property
    def failed(self) -> bool:
        return self.counts[FAIL] > 0


# ---------------------------------------------------------------- 個別檢查

def check_os(r: Report, *, system: str = os.name, winver=None) -> None:
    """只在「不是你預期的狀況」時講話：start.bat 已經印過 Windows 的版本。"""
    if system != "nt":
        r.add(WARN, f"Not Windows ({sys.platform}): GestureToy runs in dry-run mode here.",
              "Nothing is really executed; actions are only logged. That is fine for trying the UI.")
        return
    v = winver or sys.getwindowsversion()  # type: ignore[attr-defined]
    if v.major < 10:
        r.add(WARN, f"Windows {v.major}.{v.minor} is older than Windows 10; it is not tested.")


def in_venv() -> bool:
    return sys.prefix != getattr(sys, "base_prefix", sys.prefix)


def check_python(r: Report, version: tuple[int, ...] | None = None) -> None:
    v = tuple(version or sys.version_info[:3])
    ver = ".".join(map(str, v[:3]))
    if v[:2] < PY_MIN:  # 走不到這裡（config.py 要 tomllib），但寫清楚
        r.add(FAIL, f"Python {ver} is too old; GestureToy needs 3.11 or newer.",
              f"Fix: {WINGET_PYTHON}, then delete .venv and run start.bat again.")
        return
    if frozen():
        r.add(OK, f"Python {ver} (bundled in GestureToy.exe)")
        return
    if not python_fits_camera(v):
        r.add(WARN, f"Python {ver} is newer than the camera packages support (3.11 to 3.15).",
              "Mouse and keyboard work; the camera stays off. For the camera:",
              f"{WINGET_PYTHON}, delete .venv, then run start.bat again.")
        return
    if in_venv():
        where = ".venv" if Path(sys.prefix).name == ".venv" else sys.prefix
        r.add(OK, f"Python {ver} ({where})")
    else:
        r.add(WARN, f"Python {ver} is not running from a virtual environment.",
              "start.bat creates .venv next to it and installs packages only there.")


def requirement_digest(path: Path, _seen: set[Path] | None = None) -> str:
    """requirements 檔的雜湊（連 ``-r`` 引用的檔一起），內容一變就要重裝。"""
    seen = _seen if _seen is not None else set()
    path = path.resolve()
    if path in seen:
        return ""
    seen.add(path)
    raw = path.read_bytes()
    h = hashlib.sha256(raw)
    for line in raw.decode("utf-8", errors="replace").splitlines():
        parts = line.split("#", 1)[0].split()
        if len(parts) == 2 and parts[0] in ("-r", "--requirement"):
            h.update(requirement_digest(path.parent / parts[1], seen).encode("ascii"))
    return h.hexdigest()


def stamp_path() -> Path:
    return Path(sys.prefix) / STAMP_NAME


def read_stamp(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_stamp(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def missing_modules(names: Iterable[str]) -> list[str]:
    importlib.invalidate_caches()
    return [m for m in names if importlib.util.find_spec(m) is None]


def pip_install(req: Path) -> int:
    """在**這個** Python（.venv）裡裝。輸出直接印在視窗上（pip 自己的進度條），不經過我們。"""
    argv = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "-r", str(req)]
    return subprocess.run(argv, cwd=str(req.parent), shell=False, check=False).returncode


def check_packages(r: Report, *, req_name: str, modules: tuple[str, ...], fix: bool, needed: bool,
                   root: Path = configmod.REPO_ROOT, stamp: Path | None = None,
                   installer: Callable[[Path], int] = pip_install) -> None:
    """裝了沒、要不要（重）裝。``needed=False``＝這次用不到（例如沒開鏡頭），只報告。"""
    label = "Camera packages" if req_name == CAMERA_REQ else "Packages"
    names = ", ".join("opencv" if m == "cv2" else m for m in modules)
    missing = missing_modules(modules)
    if frozen():  # exe：套件是包進去的，沒有 pip 可以用
        if missing:
            r.add(FAIL if needed else INFO, f"{label} are missing from this build ({', '.join(missing)}).",
                  "Download the latest GestureToy build again.")
        else:
            r.add(OK, f"{label} bundled ({names})")
        return
    if req_name == CAMERA_REQ and missing and not python_fits_camera():
        r.add(FAIL if needed else INFO, f"{label} cannot be installed on this Python.",
              camera_python_problem())
        return
    req = root / req_name
    stamp = stamp or stamp_path()
    data = read_stamp(stamp)
    digest = requirement_digest(req)
    changed = data.get(req_name) != digest

    if not needed:
        if missing:
            r.add(INFO, f"{label} not installed ({names}): only needed for hand gestures.",
                  "start-camera.bat (or: start.bat camera) installs them once and turns the camera on.")
        else:
            r.add(OK, f"{label} installed ({names})")
        return
    if not missing and not changed:
        r.add(OK, f"{label} installed ({names})")
        return
    why = "first run" if not data else ("missing: " + ", ".join(missing) if missing else f"{req_name} changed")
    if not fix or not in_venv():
        level = FAIL if missing else WARN
        r.add(level, f"{label} need installing ({why}).",
              "Fix: double-click start.bat (it installs into .venv), or run:",
              f".venv\\Scripts\\python -m pip install -r {req_name}")
        return
    r.add(BUSY, f"Installing {req_name} ({why}). This can take a minute ...")
    code = installer(req)
    still = missing_modules(modules)
    if code != 0 or still:
        hint = ["Read the pip messages above. Check your internet connection or proxy, then run start.bat again."]
        if req_name == CAMERA_REQ and sys.version_info[:2] != PY_PREFERRED:
            hint.append(f"Python 3.12 is the safest for the camera packages: {WINGET_PYTHON}, "
                        "delete .venv and try again.")
        r.add(FAIL, f"pip install -r {req_name} failed (exit code {code}).", *hint)
        return
    data[req_name] = digest
    write_stamp(stamp, data)
    r.add(OK, f"Installed {req_name} ({names})")


def check_model(r: Report, cfg: configmod.Config | None, home: Path) -> None:
    from .gestures.model import MODEL_NAME

    custom = cfg.camera.model_path if cfg else ""
    path = Path(configmod.expand_path(custom)) if custom else home / "models" / MODEL_NAME
    if path.is_file():
        r.add(OK, "Hand model is cached; the camera works offline.")
    elif custom:
        r.add(FAIL, f"[camera] model_path does not exist: {custom}", "Fix: correct the path or remove the line.")
    else:
        r.add(INFO, "The hand model (7.8 MB) is downloaded once, the first time the camera starts.")


def check_config(r: Report, path: Path | None) -> configmod.Config | None:
    try:
        cfg = configmod.load(path)
    except configmod.ConfigError as exc:
        shown = exc.source.name if exc.source else "the config file"
        r.add(FAIL, f"Config file {shown} has {len(exc.problems)} problem(s):",
              *[f"  - {p}" for p in exc.problems[:12]],
              "  ..." if len(exc.problems) > 12 else "",
              f"Fix: edit {shown} and run start.bat again (the file must be saved as UTF-8; "
              "the last good copies are in the backups folder next to it).")
        return None
    n = sum(1 for a in cfg.actions.values() if not a.builtin)
    name = cfg.source.name if cfg.source else "?"
    r.add(OK, f"Config {name}: {n} actions, {len(cfg.launcher)} on the home screen, {len(cfg.bindings)} gestures bound")
    from . import paths

    if cfg.source and cfg.source.resolve() == paths.seed_config().resolve():
        r.add(INFO, "Using the example config read-only. Start without --config to get your own copy.")
    elif cfg.source:
        r.add(INFO, f"Your settings live in {paths.display(cfg.source)} (edit them in GestureToy: Settings).")
    return cfg


def check_browser(r: Report, cfg: configmod.Config, *, system: str = os.name, env=None) -> None:
    from .platform import browsers

    if system != "nt":
        r.add(INFO, "Browser checks skipped (not Windows).")
        return
    choice = cfg.app.browser
    if choice == "none":
        r.add(INFO, "[app] browser = \"none\": no launcher window is opened automatically.")
    elif choice == "default":
        r.add(INFO, "[app] browser = \"default\": the launcher opens as a normal tab.")
    else:
        exe = browsers.find_browser(choice, env)
        if exe:
            r.add(OK, f"Launcher window: {os.path.basename(exe)} (app mode)")
        else:
            want = {"auto": "Microsoft Edge or Google Chrome", "edge": "Microsoft Edge", "chrome": "Google Chrome"}[choice]
            r.add(WARN, f"{want} was not found: the launcher opens as a normal tab in your default browser.",
                  f"Fix: install {want}, or set [app] browser in the config.")
    for a in cfg.actions.values():
        if a.type != "url" or a.browser == "default":
            continue
        name = browsers.DISPLAY[a.browser]
        if browsers.find_browser(a.browser, env) is None:
            r.add(WARN, f"Action '{a.id}' wants {name}, which was not found.",
                  "Fix: install it, or change that action's browser.")
        elif a.profile and browsers.profile_exists(a.browser, a.profile, env) is False:
            r.add(WARN, f"Action '{a.id}': {name} has no profile named \"{a.profile}\".",
                  "Fix: run  .venv\\Scripts\\python -m gesture_toy --list-profiles  and use a name from the left column.")


WEBVIEW2_CLIENT = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"


def webview2_version() -> str | None:
    """WebView2 Runtime 的版本（Windows 11 內建；Windows 10 通常跟 Edge 一起裝了）。找不到回 None。"""
    try:
        import winreg
    except ImportError:
        return None
    places = [(winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\" + WEBVIEW2_CLIENT),
              (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\" + WEBVIEW2_CLIENT),
              (winreg.HKEY_CURRENT_USER, "Software\\" + WEBVIEW2_CLIENT)]
    for hive, key in places:
        try:
            with winreg.OpenKey(hive, key) as k:
                v, _ = winreg.QueryValueEx(k, "pv")
        except OSError:
            continue
        if v and v != "0.0.0.0":
            return str(v)
    return None


def check_shell(r: Report, cfg: configmod.Config, *, system: str = os.name,
                has_webview: Callable[[], bool] | None = None,
                runtime_version: Callable[[], str | None] = webview2_version) -> None:
    """原生視窗（永遠在最上層、收成右邊一條、系統匣）能不能用；不能就說會退回瀏覽器視窗。"""
    if system != "nt":
        return
    if cfg.app.shell_mode == "browser":
        r.add(INFO, "[app] shell = \"browser\": the launcher uses an Edge/Chrome app window.")
        return
    found = has_webview() if has_webview else importlib.util.find_spec("webview") is not None
    if not found:
        r.add(WARN, "pywebview is not installed: the launcher falls back to a browser window "
                    "(no always-on-top strip, no tray icon).", "Fix: run start.bat again (it installs requirements.txt).")
        return
    ver = runtime_version()
    if ver is None:
        r.add(WARN, "The WebView2 Runtime was not found: the launcher falls back to a browser window.",
              "Fix: install the Evergreen WebView2 Runtime from Microsoft (it ships with Windows 11).")
        return
    dock = {"edge": "collapses to a glowing strip at the right edge", "tray": "hides to the tray",
            "minimize": "minimizes to the taskbar"}[cfg.app.dock]
    r.add(OK, f"Launcher window: native (WebView2 {ver}), always on top, {dock}")


def probe_port(port: int, timeout: float = 1.0) -> str:
    """這個 port：``free``（沒人在聽）、``gesturetoy``（是我們自己）、``other``（別的程式）。

    用首頁的 ``<title>`` 認自己（首頁不需要 token、沒有秘密）。直接用 http.client，不經過系統的 proxy 設定。
    """
    from .runtime import WINDOW_TITLE  # 放在這裡：runtime → camera_install → doctor，模組層 import 會繞圈
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        if s.connect_ex(("127.0.0.1", port)) != 0:
            return "free"
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request("GET", "/", headers={"Host": f"127.0.0.1:{port}"})
        body = conn.getresponse().read(65536)
    except (OSError, http.client.HTTPException):
        return "other"
    finally:
        conn.close()
    return "gesturetoy" if WINDOW_TITLE.encode("utf-8") in body else "other"


def check_port(r: Report, port: int) -> None:
    state = probe_port(port)
    if state == "free":
        r.add(OK, f"Port {port} is free")
    elif state == "gesturetoy":
        r.add(OK, f"GestureToy is already running on port {port}.",
              "Starting it again only brings the running one to the front.")
    else:
        r.add(FAIL, f"Port {port} is used by another program.",
              f"Fix: set  port = {port + 1}  under [app] in your actions.toml (or start with --port {port + 1}).")


# ---------------------------------------------------------------- 全部

def run(*, config_path: Path | None = None, camera: bool = False, fix: bool = False, port: int | None = None,
        home: Path | None = None, say: Callable[[str], None] = print) -> int:
    r = Report(say)
    say("")
    say("GestureToy doctor" + (" (camera mode)" if camera else ""))
    check_os(r)
    check_python(r)
    check_packages(r, req_name=BASE_REQ, modules=BASE_MODULES, fix=fix, needed=True)
    check_packages(r, req_name=CAMERA_REQ, modules=CAMERA_MODULES, fix=fix, needed=camera)
    cfg = check_config(r, config_path)
    if camera or (cfg and cfg.camera.enabled):
        from .__main__ import home_dir

        check_model(r, cfg, home or home_dir())
    if cfg:
        check_shell(r, cfg)
        check_browser(r, cfg)
    check_port(r, port or (cfg.app.port if cfg else configmod.AppSettings.port))
    say("")
    if r.failed:
        say(f"{r.counts[FAIL]} problem(s) found. Fix the [XX] lines above, then run start.bat again.")
        return 1
    warn = r.counts[WARN]
    say("All checks passed." if not warn else f"Ready, with {warn} warning(s) above.")
    return 0
