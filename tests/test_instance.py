"""``--stop``：安裝程式升級、解除安裝前請在跑的那一份結束（gesture_toy/instance.py）。

dry-run 平台的「請結束」訊號只在這個行程裡，所以「在跑的那一份」與「--stop」可以在同一個測試裡對話；
真的 Win32 具名事件只能在 Windows 上試（CI 的安裝冒煙測試：packaging/smoke_test.ps1）。
這裡另外用假的 kernel32 驗 win32.py 的邏輯：比對執行檔、每個 handle 都關掉。
"""

from __future__ import annotations

import json
import os
import socket
import sys
import threading
import time
from pathlib import Path

import pytest

from gesture_toy import __main__ as cli
from gesture_toy import instance
from gesture_toy.platform import DryRunPlatform, win32
from gesture_toy.platform.base import same_path

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def home(tmp_path):
    return tmp_path / "state"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ---------------------------------------------------------------- 名字、run 檔

def test_the_signal_name_belongs_to_one_program_folder(tmp_path):
    a = instance.signal_name(tmp_path / "Programs" / "GestureToy")
    assert a == instance.signal_name(tmp_path / "Programs" / "GestureToy")
    assert a != instance.signal_name(tmp_path / "work" / "pc-gesture-toy" / ".venv" / "Scripts")
    assert a.startswith("Local\\GestureToy-stop-") and a.count("\\") == 1  # Win32 的名字只准一個反斜線（命名空間）
    assert instance.signal_name() == instance.signal_name(Path(sys.executable).resolve().parent)


def test_announce_writes_a_run_file_without_secrets_and_cleans_up(home):
    platform = DryRunPlatform()
    leave = instance.announce(platform, home, lambda: None)
    try:
        data = json.loads(instance.run_file(home).read_text(encoding="utf-8"))
        assert data == {"pid": os.getpid(), "exe": sys.executable, "version": instance.__version__}
        assert platform.is_listening(instance.signal_name())
    finally:
        leave()
    assert not instance.run_file(home).exists() and not (home / "run").exists()
    assert not platform.is_listening(instance.signal_name())


# ---------------------------------------------------------------- --stop

def test_stop_when_nothing_runs_is_fine_and_removes_a_stale_run_file(home):
    instance.run_file(home).parent.mkdir(parents=True)
    instance.run_file(home).write_text(json.dumps({"pid": 999999, "exe": sys.executable}), encoding="utf-8")
    said: list[str] = []
    assert instance.stop(DryRunPlatform(), home, say=said.append) == instance.EXIT_STOPPED
    assert "not running" in said[-1] and not instance.run_file(home).exists()


def test_stop_asks_the_running_copy_to_quit_and_waits_until_it_is_gone(home):
    quitting = threading.Event()
    leave = instance.announce(DryRunPlatform(), home, quitting.set)

    def app_shuts_down():  # 收到訊號之後，正常收尾要一點時間
        quitting.wait(5)
        time.sleep(0.3)
        leave()

    t = threading.Thread(target=app_shuts_down)
    t.start()
    said: list[str] = []
    t0 = time.monotonic()
    assert instance.stop(DryRunPlatform(), home, say=said.append, timeout=5) == instance.EXIT_STOPPED
    t.join()
    assert quitting.is_set() and time.monotonic() - t0 >= 0.3
    assert said[-1] == "GestureToy has quit." and not instance.run_file(home).exists()


class _Stubborn(DryRunPlatform):
    """一份收到訊號也不結束的（例如卡住了）：時間到才強制結束。"""

    def __init__(self, killable: bool = True) -> None:
        super().__init__()
        self.killable = killable
        self.alive = True

    def process_alive(self, pid, exe):
        return self.alive

    def kill_process(self, pid, exe):
        self._record("kill_process", pid, exe)
        if self.killable:
            self.alive = False
        return self.killable


def _fake_clock():
    now = [0.0]
    return (lambda: now[0]), (lambda s: now.__setitem__(0, now[0] + s))


def test_stop_ends_a_stuck_copy_by_pid_after_the_timeout(home):
    leave = instance.announce(DryRunPlatform(), home, lambda: None)  # 聽到了，但不收尾
    try:
        p = _Stubborn()
        clock, sleep = _fake_clock()
        said: list[str] = []
        assert instance.stop(p, home, say=said.append, timeout=15, clock=clock, sleep=sleep) == 0
        assert ("kill_process", os.getpid(), sys.executable) in p.calls
        assert "did not quit within 15 s; ended process" in said[-1]
    finally:
        leave()


def test_stop_reports_failure_when_the_stuck_copy_cannot_be_ended(home):
    leave = instance.announce(DryRunPlatform(), home, lambda: None)
    try:
        clock, sleep = _fake_clock()
        said: list[str] = []
        code = instance.stop(_Stubborn(killable=False), home, say=said.append, timeout=3, clock=clock, sleep=sleep)
        assert code == instance.EXIT_STILL_RUNNING and "could not be ended" in said[-1]
    finally:
        leave()


def test_stop_never_kills_a_process_recorded_by_another_program_folder(home):
    leave = instance.announce(DryRunPlatform(), home, lambda: None)
    try:
        data = json.loads(instance.run_file(home).read_text(encoding="utf-8"))
        data["exe"] = str(Path(sys.executable).parent / "other" / "GestureToy.exe")
        instance.run_file(home).write_text(json.dumps(data), encoding="utf-8")
        p = _Stubborn()
        clock, sleep = _fake_clock()
        assert instance.stop(p, home, say=lambda s: None, timeout=3, clock=clock, sleep=sleep) == 1
        assert not [c for c in p.calls if c[0] == "kill_process"]
    finally:
        leave()


def test_cli_stop_touches_no_settings_and_no_log(monkeypatch, tmp_path, capsys):
    home = tmp_path / "home"
    monkeypatch.setenv("GESTURE_TOY_HOME", str(home))
    assert cli.main(["--stop"]) == 0
    assert "not running" in capsys.readouterr().out
    assert not home.exists()  # 沒建設定檔、沒開 log


@pytest.fixture
def restore_logging():
    """main() 會在 root logger 上加 handler（主控台、log 檔）：測完拿掉、關掉，免得之後的測試寫到關掉的串流。"""
    import logging

    root = logging.getLogger()
    before, level = list(root.handlers), root.level
    yield
    for h in [h for h in root.handlers if h not in before]:
        root.removeHandler(h)
        h.close()
    root.setLevel(level)


def test_a_running_gesturetoy_quits_on_stop(monkeypatch, tmp_path, restore_logging):
    """整條路：python -m gesture_toy 真的起 server（dry-run、不開視窗），--stop 請它結束，main() 正常回傳。"""
    monkeypatch.setenv("GESTURE_TOY_HOME", str(tmp_path / "home"))
    port = _free_port()
    result: dict[str, int] = {}
    t = threading.Thread(target=lambda: result.setdefault("code", cli.main(
        ["--no-browser", "--dry-run", "--port", str(port)])))
    t.start()
    run = instance.run_file(tmp_path / "home")
    for _ in range(200):
        if run.exists():
            break
        time.sleep(0.05)
    assert run.exists(), "GestureToy did not announce itself"
    said: list[str] = []
    assert instance.stop(DryRunPlatform(), tmp_path / "home", say=said.append, timeout=10) == 0
    t.join(10)
    assert not t.is_alive() and result["code"] == 0
    assert said[-1] == "GestureToy has quit." and not run.exists()


def test_the_exe_launcher_never_shows_a_box_for_stop():
    import importlib.util

    spec = importlib.util.spec_from_file_location("gt_launcher_stop", ROOT / "packaging" / "launcher.py")
    launcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(launcher)
    assert launcher._quiet(["--stop"]) and launcher._quiet(["--selftest", "x.txt"]) and not launcher._quiet([])


# ---------------------------------------------------------------- win32.py：假的 kernel32

class _FakeKernel32:
    def __init__(self, image: str = "", alive: bool = True, events: set[str] | None = None) -> None:
        self.image, self.alive, self.events = image, alive, set(events or ())
        self.open_handles: set[int] = set()
        self.calls: list[tuple] = []
        self._next = 100

    def _handle(self) -> int:
        self._next += 1
        self.open_handles.add(self._next)
        return self._next

    def OpenEventW(self, access, inherit, name):
        return self._handle() if name in self.events else None

    def SetEvent(self, h):
        self.calls.append(("SetEvent", h))
        return 1

    def OpenProcess(self, access, inherit, pid):
        return self._handle() if self.image else None

    def QueryFullProcessImageNameW(self, h, flags, buf, size):
        buf.value = self.image
        return 1

    def WaitForSingleObject(self, h, ms):
        return win32.WAIT_TIMEOUT if self.alive else win32.WAIT_OBJECT_0

    def TerminateProcess(self, h, code):
        self.calls.append(("TerminateProcess", h))
        self.alive = False
        return 1

    def CloseHandle(self, h):
        self.open_handles.discard(h)
        return 1


def _win(k32: _FakeKernel32):
    import ctypes.wintypes as w
    from types import SimpleNamespace

    p = object.__new__(win32.WindowsPlatform)  # 不跑 __init__（它只在 Windows 上載得到 kernel32）
    p.api = SimpleNamespace(kernel32=k32, w=w)
    return p


def test_win32_stop_signal_calls_close_every_handle():
    k = _FakeKernel32(events={"Local\\GestureToy-stop-x"})
    p = _win(k)
    assert p.request_stop("Local\\GestureToy-stop-x") and p.is_listening("Local\\GestureToy-stop-x")
    assert not p.request_stop("Local\\GestureToy-stop-y") and not p.is_listening("Local\\GestureToy-stop-y")
    assert [c[0] for c in k.calls] == ["SetEvent"] and not k.open_handles


def test_win32_kill_only_ends_the_same_program(tmp_path):
    exe = str(tmp_path / "GestureToy" / "GestureToy.exe")
    other = _FakeKernel32(image=str(tmp_path / "Other" / "notepad.exe"))  # pid 被別的程式重用了
    assert not _win(other).process_alive(42, exe) and not _win(other).kill_process(42, exe)
    assert not other.calls and not other.open_handles
    same = _FakeKernel32(image=exe.upper() if os.name == "nt" else exe)
    p = _win(same)
    assert p.process_alive(42, exe)
    assert p.kill_process(42, exe) and ("TerminateProcess", 102) in same.calls
    assert not p.process_alive(42, exe) and not same.open_handles


def test_same_path_ignores_case_and_slashes_only_on_windows(tmp_path):
    a = str(tmp_path / "Dir" / "GestureToy.exe")
    assert same_path(a, a) and not same_path(a, "") and not same_path(a, str(tmp_path / "x.exe"))
    if os.name == "nt":
        assert same_path(a, a.upper().replace("\\", "/"))
