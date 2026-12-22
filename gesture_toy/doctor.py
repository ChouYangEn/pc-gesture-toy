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
from .runtime import WINDOW_TITLE  # runtime 只用標準庫；認「port 上是不是我們自己」靠首頁的標題

OK, WARN, FAIL, INFO, BUSY = "OK", "!!", "XX", "--", ".."

BASE_REQ = "requirements.txt"
CAMERA_REQ = "requirements-camera.txt"
BASE_MODULES = ("fastapi", "uvicorn")
CAMERA_MODULES = ("mediapipe", "cv2")
STAMP_NAME = "gesture-toy-installed.json"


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


def check_python(r: Report) -> None:
    ver = ".".join(map(str, sys.version_info[:3]))
    if sys.version_info < (3, 11):  # 走不到這裡（config.py 要 tomllib），但寫清楚
        r.add(FAIL, f"Python {ver} is too old; GestureToy needs 3.11 or newer.",
              "Fix: winget install Python.Python.3.12, then delete .venv and run start.bat again.")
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
    req = root / req_name
    stamp = stamp or stamp_path()
    label = "Camera packages" if req_name == CAMERA_REQ else "Packages"
    names = ", ".join("opencv" if m == "cv2" else m for m in modules)
    missing = missing_modules(modules)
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
        if req_name == CAMERA_REQ and sys.version_info >= (3, 13):
            hint.append("mediapipe may not support this Python yet: install Python 3.12 "
                        "(winget install Python.Python.3.12), delete .venv and try again.")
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
              f"Fix: edit config\\{shown} and run start.bat again (the file must be saved as UTF-8).")
        return None
    n = sum(1 for a in cfg.actions.values() if not a.builtin)
    name = cfg.source.name if cfg.source else "?"
    r.add(OK, f"Config {name}: {n} actions, {len(cfg.launcher)} on the home screen, {len(cfg.bindings)} gestures bound")
    if name == "actions.example.toml":
        r.add(INFO, "Using the example config. To make it yours: copy config\\actions.example.toml "
                    "to config\\actions.toml and edit that.")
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


def probe_port(port: int, timeout: float = 1.0) -> str:
    """這個 port：``free``（沒人在聽）、``gesturetoy``（是我們自己）、``other``（別的程式）。

    用首頁的 ``<title>`` 認自己（首頁不需要 token、沒有秘密）。直接用 http.client，不經過系統的 proxy 設定。
    """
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
              f"Fix: set  port = {port + 1}  under [app] in config\\actions.toml (or start with --port {port + 1}).")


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
        check_browser(r, cfg)
    check_port(r, port or (cfg.app.port if cfg else configmod.AppSettings.port))
    say("")
    if r.failed:
        say(f"{r.counts[FAIL]} problem(s) found. Fix the [XX] lines above, then run start.bat again.")
        return 1
    warn = r.counts[WARN]
    say("All checks passed." if not warn else f"Ready, with {warn} warning(s) above.")
    return 0
