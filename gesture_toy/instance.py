"""一份在跑的 GestureToy，以及 ``--stop``：安裝程式升級、解除安裝之前，請在跑的那一份自己結束。

照擁有者另外兩個專案（KaraStrum、MuSheefacT）安裝程式的做法：安裝與解除安裝前先執行程式自己的
``--stop``（``GestureToy.exe --stop``，packaging/gesture_toy.iss），而不是讓安裝程式去猜要關哪個行程。

- **跑起來時**（:func:`announce`）：平台層建一個具名的「請結束」訊號（Windows：``Local\\GestureToy-stop-<雜湊>``，
  雜湊是程式資料夾的路徑，所以只認**同一個資料夾**的那一份），並寫 ``<狀態資料夾>/run/instance.json``
  （pid、執行檔路徑、版本；**沒有 token、沒有任何秘密**）。結束時兩個都收掉。
- **--stop**（:func:`stop`）：發訊號 → 那一份照正常的路收尾（跟系統匣的「結束」一樣：視窗、系統匣、server、鏡頭）→
  等它真的結束。時間到還在：照 run 檔的 pid 強制結束，而且只結束執行檔確實是同一個檔的行程（pid 會被重用）。
  沒有在跑也算成功（結束碼 0），安裝程式照常往下做。
- 沒有新的 HTTP 端點、不碰 token：本機 server 的規則（docs/security.md）一條都沒變。
  訊號是作業系統的具名物件，只有同一個 Windows 使用者、同一個登入工作階段的程式打得開。
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import __version__

log = logging.getLogger(__name__)

RUN_DIR = "run"
RUN_NAME = "instance.json"
STOP_TIMEOUT = 15.0   # 等它自己收尾的時間（秒）；之後才強制結束
KILL_WAIT = 5.0
EXIT_STOPPED = 0      # 結束了，或本來就沒在跑
EXIT_STILL_RUNNING = 1


def program_dir() -> Path:
    """這一份程式在哪個資料夾：exe 是 GestureToy.exe 所在的資料夾（安裝的位置），原始碼是 .venv 的 python 所在。"""
    return Path(sys.executable).resolve().parent


def signal_name(folder: Path | None = None) -> str:
    """「請結束」訊號的名字：同一個資料夾的程式算出來一樣，別的資料夾（另一份安裝、原始碼）不一樣。"""
    key = os.path.normcase(str(folder or program_dir()))
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]
    return f"Local\\GestureToy-stop-{digest}"


def run_file(home: Path) -> Path:
    return home / RUN_DIR / RUN_NAME


@dataclass
class RunInfo:
    pid: int
    exe: str
    version: str = ""


def read_run(home: Path) -> RunInfo | None:
    try:
        data = json.loads(run_file(home).read_text(encoding="utf-8"))
        return RunInfo(int(data["pid"]), str(data["exe"]), str(data.get("version", "")))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _write_run(home: Path) -> None:
    path = run_file(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"pid": os.getpid(), "exe": sys.executable, "version": __version__}),
                   encoding="utf-8")
    os.replace(tmp, path)


def _forget_run(home: Path, pid: int | None = None) -> None:
    """刪 run 檔（只刪那個 pid 的；沒給就不管是誰的）；run 資料夾空了也刪掉。"""
    path = run_file(home)
    info = read_run(home)
    try:
        if path.exists() and (pid is None or info is None or info.pid == pid):
            path.unlink()
        path.parent.rmdir()  # 不是空的（例如別人的檔）就留著
    except OSError:
        pass


def announce(platform, home: Path, on_stop: Callable[[], None]) -> Callable[[], None]:
    """這一份開始在跑：聽「請結束」、寫 run 檔。回傳結束時要呼叫的收尾函式。"""
    name = signal_name()
    close = platform.listen_for_stop(name, on_stop)
    try:
        _write_run(home)
    except OSError as exc:
        log.warning("寫不了 %s：%s（--stop 還是能請它結束，只是時間到不能強制結束）", run_file(home), exc)

    def done() -> None:
        if close is not None:
            close()
        _forget_run(home, os.getpid())

    return done


def stop(platform, home: Path, *, say: Callable[[str], None] = print, timeout: float = STOP_TIMEOUT,
         clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep) -> int:
    """``--stop``：請同一個資料夾的那一份結束，等到它真的結束。結束碼 0＝結束了或本來就沒在跑。"""
    name = signal_name()
    info = read_run(home)
    if info is not None and not os.path.normcase(info.exe) == os.path.normcase(sys.executable):
        info = None  # 別的資料夾的那一份寫的（例如原始碼版與 exe 共用 GESTURE_TOY_HOME）：不是我們該關的

    def alive() -> bool:
        return platform.is_listening(name) or (info is not None and platform.process_alive(info.pid, info.exe))

    if not platform.request_stop(name):
        if info is not None and platform.process_alive(info.pid, info.exe):
            # 在跑、卻沒有在聽（例如建不起訊號）：只能強制結束
            return _kill(platform, home, info, say, "GestureToy is running but does not listen for --stop")
        _forget_run(home)
        say(f"GestureToy is not running from {program_dir()}.")
        return EXIT_STOPPED
    say(f"Asked GestureToy (from {program_dir()}) to quit; waiting up to {timeout:.0f} s ...")
    end = clock() + timeout
    while alive() and clock() < end:
        sleep(0.2)
    if not alive():
        _forget_run(home)
        say("GestureToy has quit.")
        return EXIT_STOPPED
    if info is None:
        say(f"GestureToy did not quit within {timeout:.0f} s, and without its run file it cannot be ended here.")
        return EXIT_STILL_RUNNING
    return _kill(platform, home, info, say, f"GestureToy did not quit within {timeout:.0f} s")


def _kill(platform, home: Path, info: RunInfo, say: Callable[[str], None], why: str) -> int:
    if platform.kill_process(info.pid, info.exe) or not platform.process_alive(info.pid, info.exe):
        _forget_run(home)
        say(f"{why}; ended process {info.pid}.")
        return EXIT_STOPPED
    say(f"{why}, and process {info.pid} could not be ended.")
    return EXIT_STILL_RUNNING
