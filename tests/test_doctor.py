"""start.bat 與它呼叫的 ``--doctor``。

這裡（Linux）沒有 cmd.exe，所以 .bat 只做靜態檢查：ASCII、CRLF、.gitattributes、每個 goto 都有標籤、
沒有多行的 ( ) 區塊、echo 裡沒有沒跳脫的 & | < >、它用到的 python 參數都存在。真正的檢查邏輯在 Python 這邊測。
"""

from __future__ import annotations

import http.server
import re
import socket
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from gesture_toy import __main__ as cli
from gesture_toy import doctor
from gesture_toy.config import parse
from gesture_toy.runtime import WINDOW_TITLE

ROOT = Path(__file__).resolve().parent.parent
BATS = sorted(ROOT.glob("*.bat"))


# ---------------------------------------------------------------- .bat：靜態檢查

def test_there_are_bat_launchers():
    assert {b.name for b in BATS} >= {"start.bat", "start-camera.bat"}


@pytest.mark.parametrize("bat", BATS, ids=lambda p: p.name)
def test_bat_is_ascii_with_crlf(bat):
    raw = bat.read_bytes()
    raw.decode("ascii")  # cp950 的 cmd.exe 遇到非 ASCII 會出錯
    assert raw.endswith(b"\r\n")
    assert b"\n" not in raw.replace(b"\r\n", b""), "有 LF-only 的行（cmd.exe 會解析錯）"
    assert b"\r" not in raw.replace(b"\r\n", b"")


def test_gitattributes_keeps_bat_files_crlf():
    text = (ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert re.search(r"^\*\.bat\s+text\s+eol=crlf\s*$", text, re.M)


def _lines(bat: Path) -> list[str]:
    return bat.read_bytes().decode("ascii").split("\r\n")


@pytest.mark.parametrize("bat", BATS, ids=lambda p: p.name)
def test_every_goto_and_call_has_a_label(bat):
    lines = _lines(bat)
    labels = {ln.strip()[1:].lower() for ln in lines if ln.strip().startswith(":") and not ln.strip().startswith("::")}
    used = set()
    for ln in lines:
        if ln.strip().lower().startswith("rem"):
            continue
        used |= {m.lower() for m in re.findall(r"\bgoto\s+:?([\w-]+)", ln, re.I)}
        used |= {m.lower() for m in re.findall(r"\bcall\s+:([\w-]+)", ln, re.I)}
    used.discard("eof")
    assert used <= labels, f"沒有這些標籤：{used - labels}"


@pytest.mark.parametrize("bat", BATS, ids=lambda p: p.name)
def test_no_multiline_blocks_and_no_unescaped_specials_in_echo(bat):
    for n, ln in enumerate(_lines(bat), 1):
        s = ln.strip()
        if not s or s.lower().startswith("rem"):
            continue
        # 一行結尾是 ( ＝多行區塊：區塊裡展開的路徑只要有 ) 就整段壞掉，所以整支只用 goto
        assert not s.endswith("("), f"{bat.name}:{n} 多行 ( ) 區塊"
        m = re.match(r"(?i)(?:if .*? )?echo[ .](.*)$", s)
        if m:
            text = re.sub(r'"[^"]*"', "", m.group(1)).replace("^", "")
            assert not re.search(r"[&|<>]", text), f"{bat.name}:{n} echo 裡有沒跳脫的特殊字元：{s}"


def test_start_bat_uses_flags_that_exist():
    text = (ROOT / "start.bat").read_bytes().decode("ascii")
    calls = re.findall(r'"%VPY%" -m gesture_toy ([^\r\n]*)', text)
    assert calls, "start.bat 應該用 .venv 的 python 跑 gesture_toy"
    parser = cli.build_parser()
    for c in calls:
        for camarg in ("", "--camera on"):
            parser.parse_args(c.replace("%CAMARG%", camarg).split())
    assert "--doctor --fix" in text
    assert doctor.WINGET_PYTHON in text
    assert 'requires-python = ">=3.11"' in (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    # 結束碼：已經在跑＝4（__main__.EXIT_ALREADY_RUNNING），不是錯誤
    assert f'"%RC%"=="{cli.EXIT_ALREADY_RUNNING}"' in text
    # 出錯一定 pause，視窗才不會一閃就不見
    fail = text[text.index("\r\n:fail\r\n"):]
    assert "pause" in fail.split(":end")[0]


def test_start_bat_python_range_matches_the_doctor():
    """start.bat 的版本範圍（3.11～3.15）跟 doctor.PY_MIN／CAMERA_PY_MAX 是同一組數字。"""
    text = (ROOT / "start.bat").read_bytes().decode("ascii")
    lo = ", ".join(map(str, doctor.PY_MIN))
    hi = ", ".join(map(str, doctor.CAMERA_PY_MAX))
    probes = re.findall(r'sys\.exit\(0 if \((\d+, \d+)\) <= v <= \((\d+, \d+)\)', text)
    assert len(probes) == 2 and set(probes) == {(lo, hi)}  # 找 Python 與檢查 .venv 各一次


def test_start_bat_prefers_python_312_and_asks_before_installing():
    text = (ROOT / "start.bat").read_bytes().decode("ascii")
    order = re.findall(r"call :try_python (py -3(?:\.\d+)?|python)\r\n", text)
    assert order[:6] == ["py -3.12", "py -3.11", "py -3.13", "py -3.14", "py -3.15", "py -3"]
    assert order[6] == "python"
    assert "Python312\\python.exe" in text  # winget 裝完、PATH 還舊的時候直接找
    # 只有回答 Y 才裝：choice 在 winget install 前面，N（errorlevel 2）就離開
    body = text[text.index("\r\n:offer_python\r\n"):]
    body = body[:body.index("goto :eof\r\n\r\n")]
    assert body.index("if not defined ASK goto :eof") < body.index("choice /c YN")
    assert body.index("choice /c YN") < body.index("if errorlevel 2 goto :eof") < body.index("\r\nwinget install -e")
    assert "--scope user" in body
    # 不互動模式（GESTURE_TOY_NONINTERACTIVE=1）不問、不等按鍵
    assert 'if "%GESTURE_TOY_NONINTERACTIVE%"=="1" set "ASK="' in text
    guarded = False  # 這一段（從上一個標籤開始）有沒有先 if not defined ASK goto …
    for ln in text.split("\r\n"):
        s = ln.strip().lower()
        if s.startswith(":"):
            guarded = False
        if s.startswith("if not defined ask goto"):
            guarded = True
        if re.match(r"(if defined ask )?(pause|timeout|choice)\b", s) and not (s.startswith("if defined ask") or guarded):
            pytest.fail(f"沒有先看 ASK 就停下來：{ln}")


def test_python_range_helpers():
    assert doctor.python_fits_camera((3, 12)) and doctor.python_fits_camera((3, 15))
    assert not doctor.python_fits_camera((3, 16)) and not doctor.python_fits_camera((3, 10))
    assert doctor.camera_python_problem((3, 12)) == ""
    why = doctor.camera_python_problem((3, 16))
    assert "3.16" in why and doctor.WINGET_PYTHON in why
    r, out = report()
    doctor.check_python(r, (3, 16, 0))
    assert out[0].startswith("[!!] Python 3.16.0 is newer") and not r.failed


def test_camera_packages_on_a_too_new_python(reqs, monkeypatch):
    monkeypatch.setattr(doctor, "python_fits_camera", lambda v=None: False)
    monkeypatch.setattr(doctor, "camera_python_problem", lambda v=None: "too new")
    kw = dict(req="requirements-camera.txt", modules=("mediapipe", "cv2"), missing=("mediapipe", "cv2"))
    r, out, calls = run_packages(reqs, monkeypatch, needed=True, **kw)
    assert calls == [] and r.failed and out[1].strip() == "too new"  # 不白白跑一次一定失敗的 pip


def test_start_camera_bat_delegates():
    text = (ROOT / "start-camera.bat").read_bytes().decode("ascii")
    assert 'call "%~dp0start.bat" camera' in text


# ---------------------------------------------------------------- doctor

class Lines(list):
    def __call__(self, text: str) -> None:
        self.append(text)

    @property
    def text(self) -> str:
        return "\n".join(self)


def report():
    out = Lines()
    return doctor.Report(out), out


def test_os_check_only_speaks_when_unexpected():
    r, out = report()
    doctor.check_os(r, system="nt", winver=SimpleNamespace(major=10, minor=0, build=22631))
    assert out == []
    doctor.check_os(r, system="nt", winver=SimpleNamespace(major=6, minor=1, build=7601))
    doctor.check_os(r, system="posix")
    assert out[0].startswith("[!!] Windows 6.1") and any("dry-run" in x for x in out)
    assert not r.failed


@pytest.fixture
def reqs(tmp_path):
    (tmp_path / "requirements.txt").write_text("fastapi>=0.110\nuvicorn>=0.29\n", encoding="utf-8")
    (tmp_path / "requirements-camera.txt").write_text("-r requirements.txt\nmediapipe>=0.10.14\n", encoding="utf-8")
    return tmp_path


def test_requirement_digest_follows_includes(reqs):
    cam = doctor.requirement_digest(reqs / "requirements-camera.txt")
    base = doctor.requirement_digest(reqs / "requirements.txt")
    (reqs / "requirements.txt").write_text("fastapi>=0.111\nuvicorn>=0.29\n", encoding="utf-8")
    assert doctor.requirement_digest(reqs / "requirements.txt") != base
    assert doctor.requirement_digest(reqs / "requirements-camera.txt") != cam  # 被引用的檔變了也算


def run_packages(reqs, monkeypatch, *, fix=True, venv=True, missing=(), installer=None, needed=True,
                 req="requirements.txt", modules=("fastapi", "uvicorn")):
    monkeypatch.setattr(doctor, "in_venv", lambda: venv)
    gone = set(missing)
    monkeypatch.setattr(doctor, "missing_modules", lambda names: [m for m in names if m in gone])
    calls = []

    def fake_installer(path):
        calls.append(path)
        gone.clear()
        return 0

    r, out = report()
    doctor.check_packages(r, req_name=req, modules=modules, fix=fix, needed=needed,
                          root=reqs, stamp=reqs / "stamp.json", installer=installer or fake_installer)
    return r, out, calls


def test_installs_on_first_run_then_not_again(reqs, monkeypatch):
    r, out, calls = run_packages(reqs, monkeypatch)
    assert calls == [reqs / "requirements.txt"]
    assert out[0].startswith("[..] Installing requirements.txt (first run)")
    assert out[-1].startswith("[OK] Installed requirements.txt")
    r, out, calls = run_packages(reqs, monkeypatch)
    assert calls == [] and out == ["[OK] Packages installed (fastapi, uvicorn)"]


def test_reinstalls_when_requirements_change_or_a_package_is_gone(reqs, monkeypatch):
    run_packages(reqs, monkeypatch)
    (reqs / "requirements.txt").write_text("fastapi>=0.120\nuvicorn>=0.29\n", encoding="utf-8")
    _, out, calls = run_packages(reqs, monkeypatch)
    assert calls and "requirements.txt changed" in out[0]
    _, out, calls = run_packages(reqs, monkeypatch, missing=("uvicorn",))
    assert calls and "missing: uvicorn" in out[0]


def test_never_installs_outside_a_venv_or_without_fix(reqs, monkeypatch):
    r, out, calls = run_packages(reqs, monkeypatch, venv=False, missing=("fastapi",))
    assert calls == [] and r.failed and "start.bat" in out[1]
    r, out, calls = run_packages(reqs, monkeypatch, fix=False)
    assert calls == [] and not r.failed and out[0].startswith("[!!]")


def test_failed_pip_is_fatal_with_a_hint(reqs, monkeypatch):
    r, out, _ = run_packages(reqs, monkeypatch, missing=("fastapi",), installer=lambda p: 1)
    assert r.failed and "failed (exit code 1)" in out[1] and "internet" in out[2]
    assert not (reqs / "stamp.json").exists()


def test_camera_packages_only_matter_in_camera_mode(reqs, monkeypatch):
    kw = dict(req="requirements-camera.txt", modules=("mediapipe", "cv2"), missing=("mediapipe", "cv2"))
    r, out, calls = run_packages(reqs, monkeypatch, needed=False, **kw)
    assert calls == [] and not r.failed and out[0].startswith("[--] Camera packages not installed")
    assert "start-camera.bat" in out[1]
    r, out, calls = run_packages(reqs, monkeypatch, needed=True, **kw)
    assert calls == [reqs / "requirements-camera.txt"] and out[-1].startswith("[OK] Installed")


def test_real_pip_command_is_an_argv_list_in_this_python(monkeypatch, tmp_path):
    seen = {}

    def fake_run(argv, **kw):
        seen.update(argv=argv, **kw)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(doctor.subprocess, "run", fake_run)
    assert doctor.pip_install(tmp_path / "requirements.txt") == 0
    assert seen["argv"][:4] == [sys.executable, "-m", "pip", "install"]
    assert seen["argv"][-2:] == ["-r", str(tmp_path / "requirements.txt")]
    assert seen["shell"] is False


def test_config_check_lists_problems(tmp_path):
    bad = tmp_path / "actions.toml"
    bad.write_text('[[actions]]\nid = "x"\ntype = "hotkey"\nlabel = "X"\nkeys = ["rigth"]\n', encoding="utf-8")
    r, out = report()
    assert doctor.check_config(r, bad) is None
    assert r.failed and "1 problem" in out[0] and "'right'" in out[1]
    r, out = report()
    cfg = doctor.check_config(r, None)
    assert cfg is not None and out[0].startswith("[OK] Config")


def test_browser_check(monkeypatch, example_config):
    from gesture_toy.platform import browsers

    monkeypatch.setattr(browsers, "find_browser", lambda b, env=None: None)
    r, out = report()
    doctor.check_browser(r, example_config, system="nt")
    assert out[0].startswith("[!!] Microsoft Edge or Google Chrome was not found")
    assert any("search-private" in x for x in out)  # 範例裡指定 Edge 的網址動作
    assert not r.failed
    monkeypatch.setattr(browsers, "find_browser", lambda b, env=None: "C:/x/msedge.exe")
    monkeypatch.setattr(browsers, "profile_exists", lambda b, p, env=None: False)
    r, out = report()
    doctor.check_browser(r, example_config, system="nt")
    assert out[0] == "[OK] Launcher window: msedge.exe (app mode)"
    assert any("no profile named \"Default\"" in x for x in out)
    r, out = report()
    doctor.check_browser(r, parse('[app]\nbrowser = "none"\n'), system="nt")
    assert out[0].startswith("[--]")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def fake_server():
    """一個在 127.0.0.1 上回固定頁面的小 server。"""
    servers = []

    def start(body: bytes) -> int:
        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        return srv.server_address[1]

    yield start
    for s in servers:
        s.shutdown()
        s.server_close()


def test_probe_port_tells_free_ours_and_other(fake_server):
    assert doctor.probe_port(_free_port()) == "free"
    ours = fake_server(f"<title>{WINDOW_TITLE}</title>".encode("utf-8"))
    other = fake_server(b"<title>Something else</title>")
    assert doctor.probe_port(ours) == "gesturetoy"
    assert doctor.probe_port(other) == "other"
    r, out = report()
    doctor.check_port(r, other)
    assert r.failed and f"port = {other + 1}" in out[1]
    r, out = report()
    doctor.check_port(r, ours)
    assert not r.failed and "already running" in out[0]


def test_second_start_brings_the_running_one_forward(fake_server, monkeypatch, tmp_path, capsys):
    port = fake_server(f"<title>{WINDOW_TITLE}</title>".encode("utf-8"))
    monkeypatch.setenv("GESTURE_TOY_HOME", str(tmp_path))
    assert cli.main(["--no-browser", "--dry-run", "--port", str(port)]) == cli.EXIT_ALREADY_RUNNING
    assert "已經在跑了" in capsys.readouterr().out
    other = fake_server(b"hello")
    assert cli.main(["--no-browser", "--dry-run", "--port", str(other)]) == 3


def test_doctor_end_to_end(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(doctor, "pip_install", lambda req: pytest.fail("不該真的 pip install"))
    monkeypatch.setattr(doctor, "stamp_path", lambda: tmp_path / "stamp.json")
    code = cli.main(["--doctor", "--port", str(_free_port())])
    out = capsys.readouterr().out
    assert code == 0, out
    assert "GestureToy doctor" in out and "[OK] Config" in out and "is free" in out
    assert re.findall(r"^\[(OK|!!|XX|--|\.\.)\] ", out, re.M)
    bad = tmp_path / "bad.toml"
    bad.write_text("[app]\nport = 1\n", encoding="utf-8")
    assert cli.main(["--doctor", "--config", str(bad)]) == 1
    assert "problem(s) found" in capsys.readouterr().out


def test_shell_check(example_config):
    from dataclasses import replace

    r, out = report()
    doctor.check_shell(r, example_config, system="posix")
    assert out == []
    r, out = report()
    doctor.check_shell(r, example_config, system="nt", has_webview=lambda: True, runtime_version=lambda: "131.0.1")
    assert out[0].startswith("[OK] Launcher window: native (WebView2 131.0.1)") and "strip" in out[0]
    r, out = report()
    doctor.check_shell(r, example_config, system="nt", has_webview=lambda: True, runtime_version=lambda: None)
    assert out[0].startswith("[!!] The WebView2 Runtime was not found") and not r.failed
    r, out = report()
    doctor.check_shell(r, example_config, system="nt", has_webview=lambda: False)
    assert out[0].startswith("[!!] pywebview is not installed")
    r, out = report()
    cfg = replace(example_config, app=replace(example_config.app, shell_mode="browser"))
    doctor.check_shell(r, cfg, system="nt")
    assert out[0].startswith("[--]")
