"""動作分派（用 dry-run 平台）與真的子行程（argv list、shell=False、明寫 UTF-8）。"""

from __future__ import annotations

import os
import subprocess
import sys
import threading

import pytest

from gesture_toy.actions import Dispatcher, UnknownAction
from gesture_toy.config import expand_path, parse
from gesture_toy.platform import DryRunPlatform, PlatformError
from gesture_toy.platform import base as platform_base
from gesture_toy.platform.base import run_subprocess


class FakeUi:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def ui_show(self, menu=None, source="ui"):
        self.calls.append(("show", menu, source))

    def ui_hide(self, source="ui"):
        self.calls.append(("hide", source))

    def ui_toggle(self, source="ui"):
        self.calls.append(("toggle", source))


@pytest.fixture
def setup(example_config):
    plat = DryRunPlatform()
    ui = FakeUi()
    order: list[str] = []
    real_hide, real_hotkey = ui.ui_hide, plat.send_hotkey
    ui.ui_hide = lambda source="ui": (order.append("hide"), real_hide(source))[1]
    plat.send_hotkey = lambda keys: (order.append("hotkey"), real_hotkey(keys))[1]
    d = Dispatcher(plat, ui, lambda: example_config, hide_delay=0)
    return d, plat, ui, order


def test_hotkey_sends_canonical_keys(setup):
    d, plat, _, _ = setup
    r = d.run("desktop-next", "gesture")
    assert r.ok and r.action_type == "hotkey"
    assert plat.calls[-1] == ("hotkey", ("ctrl", "win", "right"))
    assert "Ctrl + Win + →" in r.message


def test_hide_first_hides_before_sending_keys_only_from_ui(setup):
    d, _, ui, order = setup
    d.run("snip", "ui")
    assert order == ["hide", "hotkey"]
    order.clear()
    d.run("snip", "gesture")  # 手勢觸發時選單本來就不在前面
    assert order == ["hotkey"]


def test_command_passes_argv_list_and_expanded_cwd(setup):
    d, plat, _, _ = setup
    r = d.run("repo-status")
    kind, argv, cwd, mode = plat.calls[-1]
    assert kind == "command"
    assert argv == ("git", "status", "--short", "--branch")
    assert cwd == expand_path("C:/work/sandbox-app")
    assert mode == "capture"
    assert r.output and "git status" in r.output


def test_url_and_open(setup):
    d, plat, _, _ = setup
    d.run("wiki")
    assert plat.calls[-1] == ("url", "https://zh.wikipedia.org/")
    d.run("explorer")
    assert plat.calls[-1] == ("open", os.path.expanduser("~"))


def test_menu_from_gesture_summons_ui_with_that_menu(setup):
    d, _, ui, _ = setup
    r = d.run("media", "gesture")
    assert ui.calls == [("show", "media", "gesture")]
    assert r.ui == {"open_menu": "media"}
    ui.calls.clear()
    d.run("media", "ui")  # 從網頁點的：網頁自己開子選單
    assert ui.calls == []


def test_builtin_ui_actions(setup):
    d, _, ui, _ = setup
    d.run("ui.show", "gesture")
    d.run("ui.hide", "gesture")
    d.run("ui.toggle", "hotkey")
    assert [c[0] for c in ui.calls] == ["show", "hide", "toggle"]


def test_unknown_id_raises(setup):
    d, *_ = setup
    with pytest.raises(UnknownAction):
        d.run("rm-rf")


def test_platform_errors_become_failed_results(setup):
    d, plat, _, _ = setup

    def boom(keys):
        raise PlatformError("SendInput 被擋下")

    plat.send_hotkey = boom
    r = d.run("desktop-prev")
    assert not r.ok and "SendInput" in r.message


def test_same_action_does_not_run_twice_at_once(example_config):
    started, release = threading.Event(), threading.Event()

    class SlowPlatform(DryRunPlatform):
        def run_command(self, argv, **kw):
            started.set()
            release.wait(2)
            return super().run_command(argv, **kw)

    d = Dispatcher(SlowPlatform(), FakeUi(), lambda: example_config)
    first = []
    t = threading.Thread(target=lambda: first.append(d.run("repo-status")))
    t.start()
    assert started.wait(2)
    second = d.run("repo-status")
    release.set()
    t.join(2)
    assert not second.ok and "還在執行" in second.message
    assert first[0].ok


# ---------------------------------------------------------------- 真的子行程

def test_run_subprocess_uses_argv_list_and_no_shell(monkeypatch, tmp_path):
    seen = {}

    def fake_run(args, **kw):
        seen["args"], seen["kw"] = args, kw
        return subprocess.CompletedProcess(args, 0, stdout="好\n", stderr="")

    monkeypatch.setattr(platform_base.subprocess, "run", fake_run)
    r = run_subprocess([sys.executable, "-c", "pass"], cwd=str(tmp_path), mode="capture", timeout=5,
                       encoding="utf-8")
    assert r.ok and r.output == "好\n"
    assert isinstance(seen["args"], list)
    assert seen["kw"]["shell"] is False
    assert seen["kw"]["encoding"] == "utf-8"
    assert seen["kw"]["errors"] == "replace"
    assert seen["kw"]["text"] is True


def test_detach_uses_popen_without_shell(monkeypatch):
    seen = {}

    class FakePopen:
        def __init__(self, args, **kw):
            seen["args"], seen["kw"] = args, kw

    monkeypatch.setattr(platform_base.subprocess, "Popen", FakePopen)
    r = run_subprocess([sys.executable, "-c", "pass"], cwd=None, mode="detach", timeout=5, encoding="utf-8")
    assert r.ok
    assert isinstance(seen["args"], list) and seen["kw"]["shell"] is False


def test_real_subprocess_output_is_decoded_as_utf8():
    code = "import sys; sys.stdout.buffer.write('中文輸出 ✓\\n'.encode('utf-8'))"
    r = run_subprocess([sys.executable, "-c", code], cwd=None, mode="capture", timeout=10, encoding="utf-8")
    assert r.ok and r.exit_code == 0
    assert r.output == "中文輸出 ✓\n"


def test_cp950_tool_output_with_explicit_encoding():
    code = "import sys; sys.stdout.buffer.write('繁體'.encode('cp950'))"
    r = run_subprocess([sys.executable, "-c", code], cwd=None, mode="capture", timeout=10, encoding="cp950")
    assert r.output == "繁體"


def test_nonzero_exit_and_timeout():
    r = run_subprocess([sys.executable, "-c", "import sys; sys.exit(3)"], cwd=None, mode="capture",
                       timeout=10, encoding="utf-8")
    assert not r.ok and r.exit_code == 3
    r = run_subprocess([sys.executable, "-c", "import time; time.sleep(5)"], cwd=None, mode="capture",
                       timeout=1, encoding="utf-8")
    assert not r.ok and r.timed_out


def test_string_argv_is_refused():
    with pytest.raises(TypeError):
        run_subprocess("echo hi", cwd=None, mode="capture", timeout=5, encoding="utf-8")


def test_missing_program_and_missing_cwd(tmp_path):
    r = run_subprocess(["definitely-not-a-real-program-xyz"], cwd=None, mode="capture", timeout=5,
                       encoding="utf-8")
    assert not r.ok and "找不到程式" in r.message
    r = run_subprocess([sys.executable], cwd=str(tmp_path / "nope"), mode="capture", timeout=5,
                       encoding="utf-8")
    assert not r.ok and "資料夾不存在" in r.message


def test_dry_run_never_executes(tmp_path):
    marker = tmp_path / "touched"
    plat = DryRunPlatform()
    r = plat.run_command([sys.executable, "-c", f"open({str(marker)!r}, 'w')"], mode="capture")
    assert r.ok and not marker.exists()


def test_dispatcher_with_config_parsed_from_text():
    cfg = parse("""
[[actions]]
id = "py"
type = "command"
label = "Python 版本"
argv = ["python", "--version"]
mode = "detach"
""")
    plat = DryRunPlatform()
    r = Dispatcher(plat, FakeUi(), lambda: cfg).run("py")
    assert r.ok and r.output is None  # detach 不回輸出
    assert plat.calls[-1][1] == ("python", "--version")
