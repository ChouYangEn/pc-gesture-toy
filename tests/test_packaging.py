"""打包成 GestureToy.exe 的那一套（說明：docs/build.md）。

- exe 的使用者資料一定不在 exe 旁邊（``gesture_toy/paths.py``：設定在 %APPDATA%、狀態在 %LOCALAPPDATA%）。
- ``--selftest``：exe 建好之後的自我檢查（CI 靠它判斷 exe 能不能用）。
- ``packaging/``：spec、exe 的入口 launcher.py、圖示、釘死版本的 requirements-build.txt、授權清單、瘦身規則、
  CI 用的 ci_report.py、安裝程式（gesture_toy.iss、build.ps1、smoke_test.ps1）。
- ``tools/build-installer.bat``、``.github/workflows/windows.yml``：靜態檢查（ASCII、CRLF、goto、版本與檔名一致）。

真的建 exe、包安裝程式、真的裝只在 Windows CI 或 tools\\build-installer.bat；這裡驗邏輯與規矩，不連網、不開鏡頭。
Inno Setup 在 Linux 上跑不起來，所以 .iss 用讀的驗：AppId 不准變、版本只從一個地方來、檔名跟 CI 上傳的一樣、
[Code] 只呼叫有定義的函式、要刪的資料夾名稱跟程式真的寫的一樣。
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import re
import struct
import sys
import time
import zipfile
from pathlib import Path

import pytest

from gesture_toy import __main__ as cli
from gesture_toy import paths, selftest
from gesture_toy.doctor import WARN, Report
from gesture_toy.gestures import model as modelmod

ROOT = Path(__file__).resolve().parent.parent
PACKAGING = ROOT / "packaging"
SPEC = PACKAGING / "gesture_toy.spec"
BUILD_BAT = ROOT / "tools" / "build-installer.bat"
WORKFLOW = ROOT / ".github" / "workflows" / "windows.yml"
ISS = PACKAGING / "gesture_toy.iss"
BUILD_PS1 = PACKAGING / "build.ps1"
SMOKE_PS1 = PACKAGING / "smoke_test.ps1"
CI_PYTHON = "3.12"  # CI 與 exe 用的 Python（docs/build.md「Python 版本」）
# 安裝程式的 AppId：Windows 靠它認出已經裝了 GestureToy（就地升級、解除安裝）。**永遠不准改**。
APP_ID = "C868061E-5726-4985-B589-44AC90215323"
# 跟 KaraStrum、MuSheefacT 一樣的固定版本（packaging/build.ps1 下載後核對）
INNO_SHA = "a549929319f9120716677c685535ca4671e4b937b5fdc87e2585f32d8eb30e8c"
ISL_SHA = "ab22b0ebf82969d1c9a7208e0e9f60e5119c0c95b9dacc00eb8e5582c7d3c604"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def frozen(monkeypatch, tmp_path):
    """假裝是 PyInstaller 建出來的 exe：sys.frozen、sys._MEIPASS（唯讀資源）、APPDATA／LOCALAPPDATA。"""
    bundle = tmp_path / "bundle"
    (bundle / "config").mkdir(parents=True)
    (bundle / "config" / "actions.example.toml").write_bytes((ROOT / "config" / "actions.example.toml").read_bytes())
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle), raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "dist" / "GestureToy" / "GestureToy.exe"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    monkeypatch.delenv("GESTURE_TOY_HOME", raising=False)
    return bundle


# ---------------------------------------------------------------- exe 的使用者資料：不在 exe 旁邊

def test_frozen_app_keeps_user_data_out_of_its_folder(frozen, tmp_path):
    assert paths.frozen() and paths.bundle_root() == frozen
    exe_dir = Path(sys.executable).parent
    for system in ("nt", "posix"):
        for folder in (paths.config_dir(system=system), paths.state_dir(system=system)):
            assert not folder.resolve().is_relative_to(exe_dir.resolve()), folder
    assert paths.config_dir(system="nt") == tmp_path / "appdata" / "GestureToy"
    assert paths.state_dir(system="nt") == tmp_path / "localappdata" / "GestureToy"
    assert cli.home_dir() == paths.state_dir()  # log、模型快取、瀏覽器設定檔


def test_the_seed_and_the_model_sit_where_the_spec_puts_them(frozen):
    # packaging/gesture_toy.spec：(example, "config")、(model, "models")
    assert paths.seed_config() == frozen / "config" / "actions.example.toml"
    assert selftest.bundled_model_path(modelmod.MODEL_NAME) == frozen / "models" / modelmod.MODEL_NAME
    spec = SPEC.read_text(encoding="utf-8")
    assert '"actions.example.toml"), "config")' in spec and '(str(model), "models")' in spec
    # 擴充組（config/packs/*.toml）整個資料夾帶進去，放在 paths.packs_dir() 找得到的地方
    assert paths.packs_dir() == frozen / "config" / "packs"
    assert '(str(ROOT / "config" / "packs"), "config/packs")' in spec


# ---------------------------------------------------------------- --selftest

def test_selftest_passes_from_the_source_checkout(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("GESTURE_TOY_HOME", str(tmp_path / "home"))
    report = tmp_path / "out" / "selftest.txt"
    assert cli.main(["--selftest", str(report)]) == 0
    text = report.read_text(encoding="utf-8")
    assert "[XX]" not in text, text
    for want in ("[OK] Python modules", "[OK] Web assets", "[OK] Gesture library: 70 gestures", "[OK] Config loads",
                 "[OK] Local server", "Selftest passed"):
        assert want in text, text
    assert text.strip() in capsys.readouterr().out.replace("\r\n", "\n")


def test_a_crashing_check_fails_the_selftest_but_the_others_still_run(monkeypatch, tmp_path):
    def boom(r):
        raise RuntimeError("kaboom")

    monkeypatch.setattr(selftest, "CHECKS", (("boom", boom), ("web", selftest.check_web)))
    report = tmp_path / "selftest.txt"
    assert selftest.run(report=report, say=lambda s: None, home=tmp_path) == 1
    text = report.read_text(encoding="utf-8")
    assert "[XX] Check 'boom' crashed: RuntimeError('kaboom')" in text
    assert "[OK] Web assets" in text and "Selftest FAILED" in text


def test_selftest_runs_the_gesture_library_on_synthetic_hands(monkeypatch, tmp_path):
    lines: list[str] = []
    r = Report(lines.append)
    t0 = time.monotonic()
    selftest.check_gestures(r)
    assert not r.failed and "fire once each" in "\n".join(lines)
    assert time.monotonic() - t0 < 5  # 很快（沒有鏡頭、沒有網路）
    # 引擎壞了（什麼都不觸發）＝[XX]
    from gesture_toy.gestures.library import GestureEngine

    monkeypatch.setattr(GestureEngine, "update", lambda self, frame: [])
    r2 = Report(lines.append)
    selftest.check_gestures(r2)
    assert r2.failed and "did not fire" in lines[-1]


def test_selftest_reports_recorded_gestures_that_cannot_be_read(monkeypatch, tmp_path):
    from gesture_toy import paths

    monkeypatch.setenv("GESTURE_TOY_HOME", str(tmp_path))
    paths.gestures_dir().mkdir(parents=True)
    (paths.gestures_dir() / "bad.json").write_text("{", encoding="utf-8")
    lines: list[str] = []
    r = Report(lines.append)
    selftest.check_gestures(r)
    assert not r.failed and r.counts[WARN] == 1 and "bad.json" in "\n".join(lines)


def test_frozen_selftest_insists_on_the_bundled_camera_parts(frozen, tmp_path):
    lines: list[str] = []
    r = Report(lines.append)
    selftest.check_camera(r, tmp_path)  # 這個假 bundle 沒有模型（也可能沒裝鏡頭套件）：exe 裡兩個都是必要的
    assert r.failed, lines


def _fake_camera_packages(monkeypatch) -> dict:
    """假的 OpenCV／numpy／MediaPipe（``importlib.util.find_spec`` 找得到）；回傳的 dict 記下交給 MediaPipe 的 ``BaseOptions``。"""
    import importlib.machinery
    import types
    from dataclasses import dataclass

    seen: dict = {}

    @dataclass
    class BaseOptions:  # mediapipe 1.x 的欄位
        model_asset_path: str | None = None
        model_asset_buffer: bytes | None = None
        cpu_num_threads: int | None = None

    class Landmarker:
        def detect_for_video(self, image, ts):
            return types.SimpleNamespace(hand_landmarks=[])

        def close(self):
            seen["closed"] = True

    def create(options):
        seen["base_options"] = options["base_options"]
        return Landmarker()

    def module(name: str, **attrs) -> None:
        mod = types.ModuleType(name)
        mod.__spec__ = importlib.machinery.ModuleSpec(name, None)
        mod.__dict__.update(attrs)
        monkeypatch.setitem(sys.modules, name, mod)

    module("cv2", __version__="0-fake", COLOR_BGR2RGB=4, flip=lambda f, code: f, cvtColor=lambda f, code: f)
    module("numpy", __version__="0-fake", uint8="uint8", zeros=lambda shape, dtype=None: shape)
    module("mediapipe", __version__="0-fake", Image=lambda image_format, data: data,
           ImageFormat=types.SimpleNamespace(SRGB=1))
    module("mediapipe.tasks")
    module("mediapipe.tasks.python", BaseOptions=BaseOptions, vision=types.SimpleNamespace(
        HandLandmarkerOptions=lambda **kw: kw, RunningMode=types.SimpleNamespace(VIDEO="VIDEO"),
        HandLandmarker=types.SimpleNamespace(create_from_options=create)))
    return seen


def test_selftest_hands_the_model_to_mediapipe_as_bytes_from_a_chinese_folder(frozen, monkeypatch, tmp_path):
    """v0.3.0 第一次在 Windows CI 裝進「測試 使用者\\GestureToy 程式」：裝好的 exe ``--selftest`` 的鏡頭那一項
    ``FileNotFoundError('Unable to open file at …\\_internal\\models\\hand_landmarker.task')``——MediaPipe 的原生程式
    在 Windows 上用 ANSI 開檔。模型改由 Python 讀、``model_asset_buffer`` 給（``camera.base_options``）。
    Linux 的 MediaPipe 開得了 UTF-8 的路徑，所以這裡看的是**給了什麼**（bytes、沒有路徑），不是等它壞。"""
    seen = _fake_camera_packages(monkeypatch)
    internal = tmp_path / "測試 使用者" / "GestureToy 程式" / "_internal"
    (internal / "models").mkdir(parents=True)
    model = internal / "models" / modelmod.MODEL_NAME
    model.write_bytes(b"\x00fake hand model\xff")
    monkeypatch.setattr(sys, "_MEIPASS", str(internal))
    monkeypatch.setattr(modelmod, "MODEL_SHA256", hashlib.sha256(model.read_bytes()).hexdigest())
    lines: list[str] = []
    r = Report(lines.append)
    selftest.check_camera(r, tmp_path)
    text = "\n".join(lines)
    want = f"[OK] Hand model (bundled, SHA-256 ok, {selftest.NON_ASCII_NOTE}) loads and runs"
    assert not r.failed and want in text, text
    assert seen["base_options"].model_asset_path is None
    assert seen["base_options"].model_asset_buffer == model.read_bytes() and seen["closed"]
    # 冒煙測試把 exe 裝進中文資料夾，找的就是這一行（兩邊的字要一樣）
    assert f'$modelLine = "{want}"' in SMOKE_PS1.read_text(encoding="utf-8")


# ---------------------------------------------------------------- packaging/launcher.py：exe 的入口

@pytest.fixture
def launcher():
    return _load(PACKAGING / "launcher.py", "gesture_toy_launcher")


def test_launcher_finds_the_selftest_report_argument(launcher):
    assert launcher._selftest_report(["--selftest", "out.txt"]) == Path("out.txt")
    assert launcher._selftest_report(["--selftest"]) is None
    assert launcher._selftest_report(["--selftest", "--verbose"]) is None
    assert launcher._selftest_report(["--camera", "on"]) is None


def test_launcher_tail_stays_small(launcher):
    t = launcher._Tail(limit=100)
    for i in range(1000):
        t.write(f"line {i}\n")
    assert len(t.text()) <= 100 and t.text().endswith("line 999\n")


def test_launcher_turns_a_crash_into_a_log_and_a_report_without_a_message_box(launcher, monkeypatch, tmp_path):
    def crash(argv=None):
        raise RuntimeError("import went wrong")

    boxes = []
    monkeypatch.setattr(cli, "main", crash)
    monkeypatch.setattr(launcher, "_box", boxes.append)
    monkeypatch.setenv("GESTURE_TOY_HOME", str(tmp_path))
    report = tmp_path / "selftest.txt"
    monkeypatch.setattr(sys, "argv", ["GestureToy.exe", "--selftest", str(report)])
    assert launcher.main() == 1
    assert "import went wrong" in (tmp_path / "logs" / "crash.txt").read_text(encoding="utf-8")
    assert "crashed" in report.read_text(encoding="utf-8")
    assert boxes == []  # --selftest：CI 沒有人按「確定」


def test_launcher_shows_why_a_windowed_app_stopped(launcher, monkeypatch, tmp_path):
    def config_error(argv=None):
        print("設定檔有 1 個問題：[app].port 要在 1024～65535 之間")
        return 2

    boxes = []
    monkeypatch.setattr(cli, "main", config_error)
    monkeypatch.setattr(launcher, "_box", boxes.append)
    monkeypatch.setenv("GESTURE_TOY_HOME", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["GestureToy.exe"])
    monkeypatch.setattr(sys, "stdout", None)  # 視窗程式沒有主控台
    assert launcher.main() == 2
    assert len(boxes) == 1 and "[app].port" in boxes[0]
    assert "[app].port" in (tmp_path / "logs" / "last-exit.txt").read_text(encoding="utf-8")


def test_launcher_is_quiet_when_gesturetoy_is_already_running(launcher, monkeypatch, tmp_path):
    boxes = []
    monkeypatch.setattr(cli, "main", lambda argv=None: cli.EXIT_ALREADY_RUNNING)
    monkeypatch.setattr(launcher, "_box", boxes.append)
    monkeypatch.setenv("GESTURE_TOY_HOME", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["GestureToy.exe"])
    monkeypatch.setattr(sys, "stdout", None)
    assert launcher.main() == cli.EXIT_ALREADY_RUNNING == launcher.EXIT_ALREADY_RUNNING
    assert boxes == []


# ---------------------------------------------------------------- spec、圖示、建置用的 requirements

def test_spec_builds_a_one_folder_windowed_exe_with_everything_it_needs():
    text = SPEC.read_text(encoding="utf-8")
    ast.parse(text)
    for want in ("console=False", "exclude_binaries=True", "COLLECT(", "upx=False",
                 'collect_submodules("gesture_toy")', 'collect_data_files("gesture_toy")',
                 '"gesture_toy.gestures.library.synth"',
                 'collect_dynamic_libs("mediapipe")', "ensure_model(", '"models"', "actions.example.toml"):
        assert want in text, want
    for rel in ("packaging/launcher.py", "packaging/gesture_toy.ico", "config/actions.example.toml"):
        assert (ROOT / rel).is_file(), rel
    # pywebview／pystray 是選配：沒裝也要建得起來
    assert '_have("mediapipe")' in text and '"webview"' in text and '"pystray"' in text


def test_icon_is_a_real_multi_size_ico():
    raw = (PACKAGING / "gesture_toy.ico").read_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", raw, 0)
    assert (reserved, kind) == (0, 1) and count >= 4
    sizes = {raw[6 + 16 * i] or 256 for i in range(count)}
    assert {16, 32, 48, 256} <= sizes


def test_build_requirements_are_pinned():
    lines = [ln.split("#", 1)[0].strip() for ln in
             (PACKAGING / "requirements-build.txt").read_text(encoding="utf-8").splitlines()]
    pins = [ln for ln in lines if ln]
    assert any(p.startswith("pyinstaller==") for p in pins)
    assert all("==" in p for p in pins), pins


# ---------------------------------------------------------------- tools/build-installer.bat：跟 start.bat 一樣的規矩

def _bat_lines() -> list[str]:
    return BUILD_BAT.read_bytes().decode("ascii").split("\r\n")


def test_build_bat_is_ascii_crlf_and_goto_only():
    raw = BUILD_BAT.read_bytes()
    raw.decode("ascii")
    assert raw.endswith(b"\r\n") and b"\n" not in raw.replace(b"\r\n", b"")
    lines = _bat_lines()
    labels = {ln.strip()[1:].lower() for ln in lines if ln.strip().startswith(":")}
    used = set()
    for n, ln in enumerate(lines, 1):
        s = ln.strip()
        if not s or s.lower().startswith("rem"):
            continue
        assert not s.endswith("("), f"build-installer.bat:{n} 多行 ( ) 區塊"
        used |= {m.lower() for m in re.findall(r"\bgoto\s+:?([\w-]+)", s, re.I)}
        used |= {m.lower() for m in re.findall(r"\bcall\s+:([\w-]+)", s, re.I)}
        m = re.match(r"(?i)(?:if .*? )?echo[ .](.*)$", s)
        if m:
            bare = re.sub(r'"[^"]*"', "", m.group(1)).replace("^", "")
            assert not re.search(r"[&|<>]", bare), f"build-installer.bat:{n} echo 裡有沒跳脫的特殊字元：{s}"
    used.discard("eof")
    assert used <= labels, used - labels


def test_build_bat_does_what_ci_does():
    text = BUILD_BAT.read_bytes().decode("ascii")
    assert f"call :try_python py -{CI_PYTHON}" in text.split("call :try_python py -3.11")[0]  # 3.12 先找
    for want in (r"packaging\gesture_toy.spec", r"packaging\requirements-build.txt", "requirements*.txt",
                 "--selftest", 'start "" /wait', ".venv-build", r"packaging\build.ps1 -FindIscc",
                 r"packaging\build.ps1 -AppDir dist\GestureToy -OutDir dist", r"packaging\smoke_test.ps1",
                 "powershell -NoProfile -ExecutionPolicy Bypass -File"):
        assert want in text, want
    # 先自我檢查、再包安裝程式；沒有可攜 zip（參考專案也沒有）
    assert text.index("--selftest") < text.index(r"packaging\build.ps1 -AppDir")
    assert ".zip" not in text and not (ROOT / "tools" / "build-exe.bat").exists()
    fail = text[text.index("\r\n:fail\r\n"):]
    assert "pause" in fail.split(":end")[0]  # 出錯一定 pause，視窗才不會一閃就不見


# ---------------------------------------------------------------- .github/workflows/windows.yml

def test_workflow_runs_tests_start_bat_the_exe_and_the_installer_on_windows():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "runs-on: windows-latest" in text
    assert f'python-version: "{CI_PYTHON}"' in text
    assert "workflow_dispatch" in text
    assert 'cmd /d /c "start.bat check < nul"' in text  # stdin 接 nul：pause 不會卡住
    assert 'GESTURE_TOY_NONINTERACTIVE: "1"' in text  # start.bat 不問、不 pause
    assert "packaging/gesture_toy.spec" in text and "--selftest" in text
    # 安裝程式：跟本機同一支 build.ps1（Windows PowerShell 5.1）、固定版本的 Inno Setup；再用 smoke_test.ps1 真的裝一次
    assert r"powershell -NoProfile -ExecutionPolicy Bypass -File packaging\build.ps1 -PinnedInno" in text
    assert r"-File packaging\smoke_test.ps1" in text and "-WithShortcuts" in text and "-Report reports\\smoke.txt" in text
    assert '"setup=$setup" | Out-File -Append -Encoding utf8 $env:GITHUB_OUTPUT' in text
    assert "path: ${{ steps.installer.outputs.setup }}" in text and "archive: false" in text
    assert "GestureToy-windows-x64.zip" not in text  # 沒有可攜 zip（參考專案也沒有）
    assert text.index("id: selftest") < text.index("id: installer") < text.index("id: smoke")
    assert "PYTHONUTF8" not in text.split("# 刻意不設 PYTHONUTF8")[-1]  # 要讓漏寫 encoding= 的地方在 cp1252 上炸
    assert re.search(r"^\s+if: !", text, re.M) is None, "YAML 的 ! 是 tag：要寫成 ${{ !cancelled() }}"


def _verdict_env() -> dict[str, str]:
    text = WORKFLOW.read_text(encoding="utf-8")
    block = text[text.index("- name: Verdict"):text.index("run: python packaging/ci_report.py verdict")]
    return dict(re.findall(r"^\s+((?:OUTCOME|SUMMARY)_\w+): (.+)$", block, re.M))


def test_workflow_verdict_reads_every_area():
    text = WORKFLOW.read_text(encoding="utf-8")
    ids = set(re.findall(r"^\s+id: (\w+)$", text, re.M))
    env = _verdict_env()
    referenced = set(re.findall(r"steps\.(\w+)\.", " ".join(env.values())))
    assert referenced <= ids, referenced - ids
    ci_report = _load(PACKAGING / "ci_report.py", "ci_report_for_yaml")
    assert {f"OUTCOME_{k}" for k, _ in ci_report.AREAS} == {k for k in env if k.startswith("OUTCOME_")}


def test_docs_name_the_same_python_version():
    doc = (ROOT / "docs" / "build.md").read_text(encoding="utf-8")
    assert f"Python {CI_PYTHON}" in doc


# ---------------------------------------------------------------- packaging/ci_report.py

@pytest.fixture
def ci(monkeypatch, tmp_path):
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output.txt"))
    mod = _load(PACKAGING / "ci_report.py", "ci_report")
    mod.outputs = lambda: dict(ln.split("=", 1) for ln in
                               (tmp_path / "output.txt").read_text(encoding="utf-8").splitlines())
    return mod


def test_annotations_escape_what_github_would_misread(ci, capsys):
    ci.annotate("error", "100% broken\nsecond line", title="a:b,c")
    assert capsys.readouterr().out.strip() == "::error title=a%3Ab%2Cc::100%25 broken%0Asecond line"


def test_junit_failures_become_annotations(ci, tmp_path, capsys):
    xml = tmp_path / "junit.xml"
    xml.write_text(
        '<testsuites><testsuite tests="3" skipped="1" failures="1" errors="0">'
        '<testcase classname="tests.test_x" name="test_ok"/>'
        '<testcase classname="tests.test_x" name="test_skip"><skipped/></testcase>'
        '<testcase classname="tests.test_x" name="test_bad"><failure message="assert 1 == 2">trace</failure></testcase>'
        "</testsuite></testsuites>", encoding="utf-8")
    assert ci.junit(xml) == 0
    out = capsys.readouterr().out
    assert "::error title=pytest failure,file=tests/test_x.py::tests.test_x::test_bad: assert 1 == 2" in out
    assert ci.outputs()["summary"] == "1 passed, 1 failed, 0 errors, 1 skipped (of 3)"


def test_text_reports_turn_xx_and_warnings_into_annotations(ci, tmp_path, capsys):
    f = tmp_path / "selftest.txt"
    f.write_text("[OK] fine\n[XX] Web page is missing\n     Fix: rebuild\n[!!] slow\n[--] info\n", encoding="utf-8")
    assert ci.text(f, "selftest") == 0
    out = capsys.readouterr().out
    assert "::error title=selftest::Web page is missing%0AFix: rebuild" in out
    assert "::warning title=selftest::slow" in out
    assert ci.outputs()["failures"] == "1"


def test_installer_report_measures_the_app_and_the_setup(ci, tmp_path, capsys):
    folder = tmp_path / "dist" / "GestureToy"
    (folder / "_internal").mkdir(parents=True)
    (folder / "GestureToy.exe").write_bytes(b"MZ")
    (folder / "_internal" / "x.dll").write_bytes(b"\0" * 1000)
    setup = tmp_path / "dist" / "GestureToy-Setup-9.9.9.exe"
    setup.write_bytes(b"MZ" * 100)
    pruned = tmp_path / "pruned.txt"
    pruned.write_text("3 files, 1.0 MB left out (packaging/prune.py)\n", encoding="utf-8")
    assert ci.installer(folder, setup, pruned) == 0
    out = ci.outputs()
    assert out["summary"] == "app 0 MB in 2 files, GestureToy-Setup-9.9.9.exe 0 MB" and out["files"] == "2"
    assert out["sha256"] == hashlib.sha256(setup.read_bytes()).hexdigest()
    summary_md = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert "3 files, 1.0 MB left out" in summary_md and "`x.dll`" in summary_md
    assert "::notice title=installer::app 0 MB in 2 files" in capsys.readouterr().out
    setup.unlink()
    assert ci.installer(folder, setup) == 1  # 沒建出安裝檔＝失敗
    assert ci.installer(tmp_path / "nothing", setup) == 1


def test_new_files_next_to_the_exe_fail_the_check(ci, tmp_path, capsys):
    folder = tmp_path / "dist" / "GestureToy"
    (folder / "_internal").mkdir(parents=True)
    (folder / "GestureToy.exe").write_bytes(b"MZ")
    listing = tmp_path / "dist-files.txt"
    assert ci.files(folder, listing) == 0
    assert ci.newfiles(folder, listing, "selftest") == 0
    (folder / "_internal" / "var" / "logs").mkdir(parents=True)
    (folder / "_internal" / "var" / "logs" / "gesture-toy.log").write_text("x", encoding="utf-8")
    assert ci.newfiles(folder, listing, "selftest") == 1
    assert "GestureToy/_internal/var/logs/gesture-toy.log next to itself" in capsys.readouterr().out


def test_verdict_is_green_only_when_every_area_succeeded(ci, capsys):
    ok = {f"OUTCOME_{k}": "success" for k, _ in ci.AREAS}
    assert ci.verdict(ok) == 0
    assert ci.verdict({**ok, "OUTCOME_SMOKE": "skipped"}) == 1  # 被跳過＝沒驗到
    assert ci.verdict({**ok, "OUTCOME_TESTS": "failure", "SUMMARY_TESTS": "3 failed"}) == 1
    out = capsys.readouterr().out
    assert "::error title=verdict::pytest on Windows: failure - 3 failed" in out


# ---------------------------------------------------------------- packaging/prune.py：拿掉永遠不會載入的檔

@pytest.fixture
def prune():
    return _load(PACKAGING / "prune.py", "gt_prune")


# v0.2.0 的 Windows 版 zip 裡真的有的檔名（PyInstaller 在 Windows 上給反斜線、大小寫照原樣）
WIN_DROPPED = (
    "cv2\\opencv_videoio_ffmpeg510_64.dll", "mediapipe\\tasks\\c\\dxcompiler.dll", "PIL\\_avif.cp312-win_amd64.pyd",
    "PIL\\_webp.cp312-win_amd64.pyd", "api-ms-win-crt-heap-l1-1-0.dll", "api-ms-win-core-file-l1-1-0.dll",
    "ucrtbase.dll", "tzdata\\zoneinfo\\Asia\\Taipei", "_sounddevice_data\\portaudio-binaries\\libportaudio64bit.dll",
    "matplotlib\\mpl-data\\fonts\\ttf\\STIXGeneral.ttf", "matplotlib\\mpl-data\\sample_data\\goog.npz",
    "matplotlib\\mpl-data\\images\\home.png", "webview\\lib\\runtimes\\win-arm64\\native\\WebView2Loader.dll",
    "webview\\lib\\runtimes\\win-x86\\native\\WebView2Loader.dll", "clr_loader\\ffi\\dlls\\x86\\ClrLoader.dll",
)
WIN_KEPT = (
    "cv2\\cv2.pyd", "mediapipe\\tasks\\c\\libmediapipe.dll", "VCRUNTIME140.dll", "VCRUNTIME140_1.dll", "python312.dll",
    "PIL\\_imaging.cp312-win_amd64.pyd", "PIL\\_imagingft.cp312-win_amd64.pyd",
    "matplotlib\\mpl-data\\matplotlibrc", "matplotlib\\mpl-data\\stylelib\\classic.mplstyle",
    "matplotlib\\mpl-data\\fonts\\ttf\\DejaVuSans.ttf", "matplotlib\\mpl-data\\fonts\\ttf\\LICENSE_STIX",
    "webview\\lib\\runtimes\\win-x64\\native\\WebView2Loader.dll", "webview\\lib\\Microsoft.Web.WebView2.Core.dll",
    "webview\\js\\api.js", "clr_loader\\ffi\\dlls\\amd64\\ClrLoader.dll", "pythonnet\\runtime\\Python.Runtime.dll",
    "numpy.libs\\msvcp140-a4c2229bdc2a2a630acdc095b4d86008.dll", "numpy-2.5.5.dist-info\\LICENSE.txt",
    # 這些永遠不准拿掉：GestureToy 自己、手部模型、範例設定、授權
    "gesture_toy\\web\\index.html", "models\\hand_landmarker.task", "config\\actions.example.toml",
    "THIRD-PARTY-LICENSES.txt", "LICENSE.txt",
)


def test_prune_leaves_out_what_gesturetoy_never_loads(prune):
    for name in WIN_DROPPED:
        assert prune.rule_for(name), name
        assert prune.rule_for(name.replace("\\", "/")), name  # Linux／macOS 的 PyInstaller 給 /
    for name in WIN_KEPT:
        assert prune.rule_for(name) is None, name
    assert all(why.strip() for _p, why in prune.RULES)  # 每一條都要寫理由


def test_prune_never_touches_gesturetoy_the_model_or_licenses(prune):
    for name in ("gesture_toy/web/tests/x.js", "models/__pycache__/x", "config/tests/x.toml",
                 "matplotlib/tests/LICENSE", "foo/testdata/NOTICE.txt", "foo/tests/COPYING.LGPL"):
        assert prune.rule_for(name) is None, name


def test_prune_splits_a_pyinstaller_toc_and_reports_why(prune, tmp_path):
    dll = tmp_path / "ffmpeg.dll"
    dll.write_bytes(b"\0" * 2_000_000)
    toc = [("cv2\\opencv_videoio_ffmpeg510_64.dll", str(dll), "BINARY"), ("cv2\\cv2.pyd", str(dll), "EXTENSION")]
    kept, dropped = prune.split(toc)
    assert [e[0] for e in kept] == ["cv2\\cv2.pyd"] and len(dropped) == 1
    line = prune.report(dropped, tmp_path / "pruned.txt")
    assert line == "pruned 1 files (2.0 MB) by 1 rules"
    text = (tmp_path / "pruned.txt").read_text(encoding="utf-8")
    assert "FFmpeg" in text and "cv2/opencv_videoio_ffmpeg510_64.dll" in text


def test_prune_measures_a_built_folder_or_zip(prune, tmp_path):
    folder = tmp_path / "GestureToy"
    (folder / "_internal" / "cv2").mkdir(parents=True)
    (folder / "GestureToy.exe").write_bytes(b"MZ" * 10)
    (folder / "_internal" / "cv2" / "cv2.pyd").write_bytes(b"x" * 30)
    (folder / "_internal" / "ucrtbase.dll").write_bytes(b"x" * 50)
    assert prune.measure(folder, say=lambda s: None) == (3, 100, 2, 50)
    zpath = tmp_path / "GestureToy-windows-x64.zip"
    with zipfile.ZipFile(zpath, "w") as z:
        z.writestr("GestureToy/GestureToy.exe", b"MZ" * 10)
        z.writestr("GestureToy/_internal/api-ms-win-crt-heap-l1-1-0.dll", b"x" * 40)
    assert prune.measure(zpath, say=lambda s: None) == (2, 60, 1, 20)


def test_spec_prunes_before_it_lists_licenses():
    text = SPEC.read_text(encoding="utf-8")
    assert text.index("prune.split(a.binaries)") < text.index("notices.write(")  # 授權清單只列真的帶了的
    assert "prune.split(a.datas)" in text and '"sounddevice"' in text and 'build" / "pruned.txt"' in text


# ---------------------------------------------------------------- packaging/notices.py：exe 帶了誰的程式、授權全文

def test_module_roots_from_pyinstaller_names():
    notices = _load(PACKAGING / "notices.py", "notices")
    roots = notices.module_roots(["fastapi.routing", "numpy/_core/_multiarray_umath.pyd", "numpy\\fft\\x.pyd",
                                  "_cffi_backend.cp312-win_amd64.pyd", "python312.dll", ""])
    assert roots == {"fastapi", "numpy", "_cffi_backend", "python312"}


def test_license_file_lists_bundled_packages_with_their_texts(tmp_path):
    notices = _load(PACKAGING / "notices.py", "notices")
    out = tmp_path / "THIRD-PARTY-LICENSES.txt"
    listed = notices.write(out, ["fastapi.routing", "uvicorn.main", "gesture_toy.config"], skip=("gesture-toy",))
    names = {x.split()[0].lower() for x in listed}
    assert {"fastapi", "uvicorn"} <= names and "gesture-toy" not in names
    text = out.read_text(encoding="utf-8")
    assert text.startswith("GestureToy.exe bundles") and "\nPython 3." in text
    assert "License: " in text and "pytest" not in names  # 只列真的被打包的
    assert "Microsoft Edge WebView2" not in text and "hand_landmarker" not in text  # 沒打包就不寫


def test_license_file_keeps_lgpl_texts_the_model_and_the_webview2_sdk(tmp_path):
    """pystray 的 COPYING.LGPL（副檔名 .lgpl 以前被濾掉）、手部模型（Apache-2.0，官方 model card）、
    pywebview 帶的 WebView2 SDK（授權不在 pywebview 的 metadata 裡：放在 packaging/third_party/）。"""
    import importlib.util

    from gesture_toy.gestures.model import MODEL_NAME, MODEL_SHA256, MODEL_URL

    notices = _load(PACKAGING / "notices.py", "notices")
    names = ["fastapi.routing", "webview/lib/Microsoft.Web.WebView2.Core.dll",
             "webview\\lib\\Microsoft.Web.WebView2.WinForms.dll", "webview/lib/runtimes/win-x64/native/WebView2Loader.dll",
             "webview/lib/runtimes/win-arm64/native/WebView2Loader.dll"]
    have_pystray = importlib.util.find_spec("pystray") is not None
    if have_pystray:
        names.append("pystray._win32")
    out = tmp_path / "THIRD-PARTY-LICENSES.txt"
    listed = notices.write(out, names, skip=("gesture-toy",), model=(MODEL_NAME, MODEL_URL, MODEL_SHA256))
    text = out.read_text(encoding="utf-8")
    # 手部模型：名稱、來源、SHA-256、授權與 model card
    assert f"hand model {MODEL_NAME}" in listed
    assert f"Source: {MODEL_URL}" in text and f"SHA-256: {MODEL_SHA256}" in text
    assert "MediaPipe Hand Landmarker model" in text and "Apache License, Version 2.0" in text
    assert notices.HAND_MODEL_CARD.startswith("https://storage.googleapis.com/mediapipe-assets/Model%20Card%20Hand")
    # WebView2 SDK：三種檔都列出來、授權與 NOTICE 原文都在
    assert "Microsoft Edge WebView2 SDK" in listed
    assert notices.webview2_files(names) == ["Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll",
                                             "WebView2Loader.dll"]
    lic = (PACKAGING / "third_party" / "webview2-LICENSE.txt").read_text(encoding="utf-8")
    assert lic.startswith("Copyright (C) Microsoft Corporation. All rights reserved.") and "Redistribution" in lic
    assert lic.strip() in text and "Antlr3.Runtime" in text
    if have_pystray:
        assert "GNU LESSER GENERAL PUBLIC LICENSE" in text and "COPYING.LGPL" in text
        assert "GNU GENERAL PUBLIC LICENSE" in text  # COPYING（LGPL 是 GPL 加上額外的許可）
        assert "plain Python source files in _internal\\pystray\\" in text


def test_license_suffix_filter_takes_license_named_extensions_but_not_code():
    notices = _load(PACKAGING / "notices.py", "notices")
    for ok in (".lgpl", ".gpl", ".txt", ""):
        assert ok in notices.TEXT_SUFFIXES
    for bad in (".py", ".pyc", ".dll", ".pyd", ".so", ".json"):
        assert bad not in notices.TEXT_SUFFIXES


def test_spec_ships_pystray_as_replaceable_source_and_names_the_model():
    text = SPEC.read_text(encoding="utf-8")
    assert 'module_collection_mode={"pystray": "py"}' in text
    assert "model=(MODEL_NAME, MODEL_URL, MODEL_SHA256)" in text


# ---------------------------------------------------------------- GitHub Release（同一個 run 的最後一步）

def test_version_lives_in_pyproject_and_matches_the_package(ci):
    import gesture_toy

    assert ci.read_version() == gesture_toy.__version__


def test_release_notes_template_covers_what_a_downloader_needs():
    text = (PACKAGING / "release-notes.md").read_text(encoding="utf-8")
    for want in ("{version}", "測試版（Beta）", "預覽版", "GestureToy-Setup-{version}.exe", "SmartScreen", "其他資訊", "仍要執行",
                 "開始", "%LOCALAPPDATA%\\Programs\\GestureToy", "%APPDATA%\\GestureToy", "%LOCALAPPDATA%\\GestureToy",
                 "解除安裝", "webcam", "THIRD-PARTY-LICENSES.txt", ".sha256"):
        assert want in text, want
    assert "_internal" not in text and ".zip" not in text  # 使用者不用知道 _internal；沒有 zip 了


def test_release_notes_get_the_version_and_the_setup_hash(ci, tmp_path):
    setup = tmp_path / "GestureToy-Setup-9.9.9.exe"
    setup.write_bytes(b"MZ" + b"\0" * 18)
    out = tmp_path / "notes.md"
    env = {"GITHUB_SHA": "0123456789abcdef", "GITHUB_RUN_ID": "7", "GITHUB_REPOSITORY": "owner/repo"}
    assert ci.notes(PACKAGING / "release-notes.md", setup, out, "9.9.9", env) == 0
    text = out.read_text(encoding="utf-8")
    assert "v9.9.9" in text and "{version}" not in text and "GestureToy-Setup-9.9.9.exe" in text
    assert f"`{hashlib.sha256(setup.read_bytes()).hexdigest()}`" in text
    assert "GestureToy-Setup-9.9.9.exe.sha256" in text and "Get-FileHash .\\GestureToy-Setup-9.9.9.exe" in text
    assert "commit `0123456789ab`" in text and "/owner/repo/actions/runs/7" in text
    assert ci.outputs()["sha256"] == hashlib.sha256(setup.read_bytes()).hexdigest()


# ---------------------------------------------------------------- 擁有者：0.4.0 之前的版本不公開（draft）

@pytest.mark.parametrize("ver,public", [("0.3.0", False), ("0.3.9", False), ("0.3", False), ("v0.3.0", False),
                                        ("0.4.0rc1", False), ("0.4.0b2", False), ("0.4.0.dev3", False),
                                        ("0.4.0", True), ("v0.4.0", True), ("0.4", True), ("0.4.0.post1", True),
                                        ("0.4.1", True), ("0.10.0", True), ("1.0.0", True)])
def test_versions_before_0_4_0_are_never_public(ci, ver, public):
    assert ci.PUBLIC_FROM == (0, 4, 0)
    assert ci.is_public(ver) is public
    assert ci.main(["release-kind", ver]) == 0


def test_the_current_version_is_released_as_what_the_owner_decided(ci, capsys):
    ver = ci.read_version()
    ci.main(["release-kind", ver])
    assert capsys.readouterr().out.strip() == ("public" if ci.is_public(ver) else "draft")


def test_workflow_creates_drafts_below_0_4_0_and_never_duplicates_them():
    text = WORKFLOW.read_text(encoding="utf-8")
    release = text[text.index("- name: Publish the GitHub prerelease"):]
    run = release[release.index("run: |"):]
    # 同一個版本已經有 Release（含 draft：draft 沒有公開的 tag）→ 跳過；再看 tag
    assert run.index("gh release view $tag") < run.index("git/ref/tags/$tag") < run.index("gh release create")
    assert "python packaging/ci_report.py release-kind $version" in run
    assert "if ($kind -eq 'draft') { $flags += '--draft' }" in run and "$flags = @('--prerelease')" in run
    assert "@flags" in run[run.index("gh release create"):] and "--prerelease\n" not in run  # prerelease 一律、draft 照版本


@pytest.mark.parametrize("eol", [b"\n", b"\r\n"], ids=["lf", "crlf"])
def test_release_notes_say_internal_only_for_drafts(ci, tmp_path, eol):
    """CRLF：Windows 的 checkout（git 的 autocrlf）——v0.3.0 在 Windows CI 上公開版的說明留下了 <!-- internal --> 標記。"""
    setup = tmp_path / "GestureToy-Setup-0.3.0.exe"
    setup.write_bytes(b"MZ" + b"\0" * 18)
    template = tmp_path / "release-notes.md"
    template.write_bytes((PACKAGING / "release-notes.md").read_bytes().replace(b"\r\n", b"\n").replace(b"\n", eol))
    for ver, internal in (("0.3.0", True), ("0.4.0", False)):
        out = tmp_path / f"notes-{ver}.md"
        assert ci.notes(template, setup, out, ver, {}) == 0
        text = out.read_text(encoding="utf-8")
        assert ("內部測試版（不公開）" in text) is internal, ver
        assert "<!--" not in text and "測試版（Beta）" in text  # 標記一律拿掉；Beta 的說明一律在
        assert ("第一個公開的版本是 v0.4.0" in text) is internal
        assert "P13" not in text and "媒體控制" in text  # 給維護的人的位置註解拿掉，內容留著


def test_release_notes_template_has_a_slot_for_every_v040_package():
    """0.4.0 的說明一包一包補：每一包（P1～P13、S-A、S-B）在範本裡有自己的位置（註解，不進 Release）。"""
    text = (PACKAGING / "release-notes.md").read_text(encoding="utf-8")
    for pkg in [f"P{i}" for i in range(1, 14)] + ["S-A", "S-B"]:
        assert re.search(rf"^<!-- (.*[ ；])?{pkg} ", text, re.M), pkg


def test_workflow_publishes_a_prerelease_only_when_everything_passed():
    text = WORKFLOW.read_text(encoding="utf-8")
    release = text[text.index("- name: Publish the GitHub prerelease"):]
    assert text.index("- name: Verdict") < text.index("- name: Publish the GitHub prerelease")
    assert "contents: write" in text and "GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}" in release
    for area in ("tests", "startbat", "build", "selftest", "installer", "smoke"):
        assert f"steps.{area}.outcome == 'success'" in release, area
    assert "git/ref/tags/$tag" in release  # tag 已經在＝跳過，不重複發
    for want in ('$setup = "dist/GestureToy-Setup-$version.exe"', 'gh release create $tag $setup "$setup.sha256"',
                 "--target $env:GITHUB_SHA", '--title "GestureToy $tag Beta (Windows x64)"',
                 "--notes-file reports/release-notes.md", "--prerelease",
                 "ci_report.py version", "ci_report.py notes packaging/release-notes.md $setup"):
        assert want in release, want
    assert "uses:" not in release  # 不用第三方的 release action


def test_workflow_runs_on_main_prs_and_by_hand_but_releases_only_from_main():
    """公開 repo：push 到 main、PR、手動按都跑整套；只有 push 到 main 會發 prerelease；推工作分支不跑。"""
    text = WORKFLOW.read_text(encoding="utf-8")
    on = text[text.index("\non:\n"):text.index("\npermissions:")]
    assert re.search(r"^  push:\n    branches: \[main\]$", on, re.M), on
    assert re.search(r"^  pull_request:$", on, re.M) and re.search(r"^  workflow_dispatch:$", on, re.M)
    assert "claude/" not in on and "branches-ignore" not in on and "paths" not in on
    release = text[text.index("- name: Publish the GitHub prerelease"):]
    cond = release[:release.index("env:")]
    assert "github.event_name == 'push'" in cond and "github.ref == 'refs/heads/main'" in cond
    # PR 又推了就取消舊的；main 的每一次都跑完（Release 不會被砍在半路）
    assert "cancel-in-progress: ${{ github.event_name == 'pull_request' }}" in text


# ---------------------------------------------------------------- 安裝程式：packaging/gesture_toy.iss（Inno Setup）

def _iss() -> str:
    return ISS.read_text(encoding="utf-8")


def _section(name: str) -> str:
    text = _iss()
    start = text.index(f"\n[{name}]\n") + len(name) + 3
    nxt = re.search(r"^\[\w+\]$", text[start:], re.M)
    return text[start:start + nxt.start()] if nxt else text[start:]


def _setup() -> dict[str, str]:
    return dict(re.findall(r"^(\w+)=(.*)$", _section("Setup"), re.M))


def test_iss_app_id_never_changes_and_the_smoke_test_uses_the_same():
    setup = _setup()
    assert setup["AppId"] == "{{" + APP_ID + "}"  # {{ ＝ Inno 裡一個字面的 {
    smoke = SMOKE_PS1.read_text(encoding="utf-8")
    assert f'$AppId = "{{{APP_ID}}}"' in smoke and "${AppId}_is1" in smoke


def test_iss_installs_per_user_like_karastrum_and_musheefact():
    setup = _setup()
    expected = {
        "AppName": "GestureToy", "PrivilegesRequired": "lowest", "DefaultDirName": "{autopf}\\GestureToy",
        "UsePreviousAppDir": "yes", "DisableProgramGroupPage": "yes", "ArchitecturesAllowed": "x64compatible",
        "ArchitecturesInstallIn64BitMode": "x64compatible", "MinVersion": "10.0", "WizardStyle": "modern",
        "Compression": "lzma2/ultra64", "SolidCompression": "yes", "ShowLanguageDialog": "no",
        "CloseApplications": "no", "RestartApplications": "no", "SetupIconFile": "{#IconFile}",
        "UninstallDisplayIcon": "{app}\\GestureToy.exe",
    }
    for key, value in expected.items():
        assert setup.get(key) == value, (key, setup.get(key))
    assert 'Name: "zhtw"; MessagesFile: "{#IslDir}\\ChineseTraditional.isl"' in _section("Languages")
    # MinVersion 10 是 prune.py 拿掉 UCRT 的前提（Windows 10 起內建）
    assert "Windows 10" in dict(_load(PACKAGING / "prune.py", "gt_prune_iss").RULES)["ucrtbase.dll"]


def test_iss_version_and_file_name_come_from_one_place():
    setup = _setup()
    assert setup["AppVersion"] == "{#AppVersion}" and setup["VersionInfoVersion"] == "{#NumVersion}"
    assert setup["OutputBaseFilename"] == "GestureToy-Setup-{#AppVersion}"
    assert not re.search(r"\d+\.\d+\.\d+", "\n".join(v for k, v in setup.items() if k != "MinVersion"))
    # build.ps1 讀 pyproject.toml（要等於 __init__.py）、傳給 ISCC、算出來的檔名＝CI 上傳的
    ps1 = BUILD_PS1.read_text(encoding="utf-8")
    m = re.search(r"\(\$pyproject, '(.+?)'\)", ps1)
    n = re.search(r"\(\$init, '(.+?)'\)", ps1)
    py = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    init = (ROOT / "gesture_toy" / "__init__.py").read_text(encoding="utf-8")
    ci = _load(PACKAGING / "ci_report.py", "ci_report_version")
    assert re.search(m.group(1), py).group(1) == re.search(n.group(1), init).group(1) == ci.read_version()
    for want in ('"/DAppVersion=$Version"', '"/DNumVersion=$NumVersion"', '"/DAppDir=$AppDir"', '"/DOutDir=$OutDir"',
                 '"/DIslDir=$IslDir"', '$AppName  = "GestureToy"', '"$AppName-Setup-$Version.exe"',
                 '"$sha *$name`n"', 'New-Object Text.UTF8Encoding $true', '-replace "`r?`n", "`r`n"'):
        assert want in ps1, want


def test_installer_version_is_0_4_1():
    """0.4.1：8 fps 與左右手的修正（docs/research.md「8 fps、左右手一直換、要等好幾秒」）。0.4.0 之後的都是公開的 prerelease
    （ci_report.release-kind）；版本只在 pyproject.toml＝__init__.py。"""
    import gesture_toy

    assert gesture_toy.__version__ == "0.4.1"


def test_build_ps1_derives_a_numeric_windows_version_from_pep440():
    """Windows 的版本資源只收數字：build.ps1 取開頭的 X.Y.Z，0.4.0.dev0、0.4.0rc1、0.3.0-beta.1 都要變成 X.Y.Z。"""
    ps1 = BUILD_PS1.read_text(encoding="utf-8")
    m = re.search(r"\$NumVersion = \[regex\]::Match\(\$Version, '([^']+)'\)\.Value", ps1)
    assert m, "build.ps1 must take the leading X.Y.Z with a regex"
    pat = re.compile(m.group(1))
    for ver, num in (("0.4.0.dev0", "0.4.0"), ("0.4.0rc1", "0.4.0"), ("0.3.0-beta.1", "0.3.0"), ("0.4.0", "0.4.0"),
                     ("1.2.3.4", "1.2.3.4"), ("0.4.0+local", "0.4.0")):
        got = pat.match(ver)
        assert got and got.group(0) == num, (ver, got and got.group(0))


def test_build_ps1_pins_inno_setup_like_the_reference_projects():
    ps1 = BUILD_PS1.read_text(encoding="utf-8")
    assert '$InnoVer  = "6.7.4"' in ps1 and f'"{INNO_SHA}"' in ps1 and f'"{ISL_SHA}"' in ps1
    assert "Get-AuthenticodeSignature" in ps1 and "/PORTABLE=1" in ps1 and "[switch]$PinnedInno" in ps1
    assert "winget install -e --id JRSoftware.InnoSetup" in ps1  # -FindIscc 給的安裝提示
    assert "[int]$MaxMB = " in ps1


def test_iss_files_icons_and_tasks():
    files = _section("Files")
    assert 'Source: "{#AppDir}\\*"; DestDir: "{app}"' in files and "recursesubdirs createallsubdirs" in files
    for f in ("LICENSE.txt", "THIRD-PARTY-LICENSES.txt"):  # 授權放在最上層，_internal 裡不重複
        assert f'Source: "{{#AppDir}}\\_internal\\{f}"; DestDir: "{{app}}"' in files
        assert f"\\_internal\\{f}" in files.split("Excludes:")[1].split(";")[0]
    assert 'Type: filesandordirs; Name: "{app}\\_internal"' in _section("InstallDelete")  # 升級時整個換掉
    icons = _section("Icons")
    for where in ("{autoprograms}", "{autodesktop}", "{userstartup}"):
        assert f'Name: "{where}\\GestureToy"; Filename: "{{app}}\\GestureToy.exe"' in icons, where
    assert icons.count("Check: WantShortcuts") == 3
    assert "Tasks: desktopicon" in icons and "Tasks: autostart" in icons
    tasks = _section("Tasks")
    assert 'Name: "autostart"' in tasks and "Flags: unchecked" in tasks.split('Name: "autostart"')[1]
    # 開機啟動：跟 tools/autostart.ps1 同一個資料夾、同一個檔名 → 永遠只有一個
    autostart = (ROOT / "tools" / "autostart.ps1").read_text(encoding="utf-8")
    assert '[Environment]::GetFolderPath("Startup")' in autostart and '"GestureToy.lnk"' in autostart
    assert "{userstartup}\\GestureToy.lnk" in _section("Code")
    assert "postinstall nowait skipifsilent" in _section("Run")


def test_iss_stops_a_running_gesturetoy_with_its_own_stop_flag():
    code = _section("Code")
    assert "Exec(Exe, '--stop', AppDir, SW_HIDE, ewWaitUntilTerminated, Code)" in code
    for fn in ("PrepareToInstall", "InitializeUninstall"):
        body = code[code.index(f"function {fn}"):]
        body = body[:body.index("\nend;")]
        assert "StopGestureToy(ExpandConstant('{app}'))" in body, fn
    assert "--stop" in cli.build_parser().format_help()
    launcher = _load(PACKAGING / "launcher.py", "gt_launcher_iss")
    assert launcher._quiet(["--stop"])  # exe 跑 --stop 不會跳框卡住安裝


def test_iss_deletes_only_what_gesturetoy_writes():
    from gesture_toy import instance

    code = _section("Code")
    settings = code[code.index("procedure DeleteSettings"):code.index("procedure DeleteLocalData")]
    local = code[code.index("procedure DeleteLocalData"):code.index("procedure CurUninstallStepChanged")]
    got_settings = set(re.findall(r"D \+ '\\([^']+)'", settings))
    got_local = set(re.findall(r"D \+ '\\([^']+)'", local))
    assert got_settings == {paths.CONFIG_NAME, paths.CONFIG_NAME + ".tmp", "actions.tmp", "backups", "icons",
                            paths.GESTURES_NAME, paths.PACKS_NAME, paths.FILES_NAME}
    v040_state = {paths.USAGE_NAME, paths.HISTORY_NAME, paths.ONBOARDING_NAME}  # v0.4.0 的本機狀態（寫入時先寫 .tmp 再換）
    assert got_local == {"logs", "browser-profile", "models", instance.RUN_DIR} | v040_state | {
        n + ".tmp" for n in v040_state}
    assert "IsOurFolder(D)" in settings and "IsOurFolder(D)" in local  # 只刪叫 GestureToy 的資料夾
    assert "'GestureToy'" in code[code.index("function IsOurFolder"):]
    # 跟 paths.py 同一條規則：GESTURE_TOY_HOME → APPDATA／LOCALAPPDATA 環境變數 → 已知資料夾
    assert "GetEnv('GESTURE_TOY_HOME')" in code and "DataDir('APPDATA', '{userappdata}')" in code
    assert "DataDir('LOCALAPPDATA', '{localappdata}')" in code
    # 預設保留：問的時候預設「否」，靜默解除安裝不刪，除非 /DELETEUSERDATA
    assert "MB_YESNO or MB_DEFBUTTON2, IDNO" in code and "UninstallSilent()" in code
    assert "HasSwitch('/DELETEUSERDATA')" in code and "HasSwitch('/NOSHORTCUTS')" in code
    smoke = SMOKE_PS1.read_text(encoding="utf-8")
    assert '"/DELETEUSERDATA"' in smoke and '"/NOSHORTCUTS"' in smoke


# Inno Setup 的 Pascal Script：這裡只用到這些內建函式（多一個沒看過的名字＝打錯字，CI 上 ISCC 才會發現就太晚了）
INNO_BUILTINS = {
    "ParamCount", "ParamStr", "CompareText", "Trim", "GetEnv", "ExpandConstant", "AddBackslash",
    "RemoveBackslashUnlessRoot", "FileExists", "GetVersionNumbers", "Log", "Exec", "IntToStr", "SysErrorMessage",
    "CreateOleObject", "GetExceptionMessage", "WizardIsTaskSelected", "DeleteFile", "DirExists", "DelTree",
    "ExtractFileName", "ExtractFileDir", "RemoveDir", "UninstallSilent", "SuppressibleMsgBox", "FmtMessage", "CustomMessage", "MsgBox",
}


def _pascal_code() -> str:
    """[Code] 去掉字串與 { } 註解。"""
    code = re.sub(r"'[^']*'", "''", _section("Code"))
    return re.sub(r"\{[^}]*\}", " ", code)


def test_iss_code_calls_only_known_functions_and_balances_its_blocks():
    code = _pascal_code()
    defined = set(re.findall(r"^(?:function|procedure) (\w+)", code, re.M))
    called = set(re.findall(r"(?<![.\w])([A-Za-z_]\w*)\s*\(", code))  # 不算 COM 物件的方法（.CreateShortcut(）
    keywords = {"if", "and", "or", "not", "function", "procedure", "array", "of", "Boolean", "String", "Integer"}
    unknown = called - defined - INNO_BUILTINS - keywords
    assert not unknown, unknown
    assert {"PrepareToInstall", "InitializeUninstall", "CurStepChanged", "CurUninstallStepChanged"} <= defined
    words = re.findall(r"\b(begin|try|end)\b", code)
    assert words.count("begin") + words.count("try") == words.count("end")
    assert _section("Code").count("{") == _section("Code").count("}")  # 註解沒有提早結束


def test_iss_messages_have_no_stray_percent_signs():
    for sec in ("Messages", "CustomMessages"):
        for line in _section(sec).splitlines():
            if line.startswith(";") or "=" not in line:
                continue
            value = line.split("=", 1)[1]
            assert not re.search(r"%(?![n1-9%])", value), line  # 只有 %n、%1…%9


def test_iss_is_utf8_without_bom_and_the_scripts_are_ascii():
    raw = ISS.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")  # build.ps1 編譯前才加 BOM
    raw.decode("utf-8")
    for f in (BUILD_PS1, SMOKE_PS1):
        f.read_bytes().decode("ascii")  # Windows PowerShell 5.1 用 cp950 讀沒有 BOM 的 .ps1


def test_smoke_test_covers_install_upgrade_and_both_uninstall_choices():
    smoke = SMOKE_PS1.read_text(encoding="utf-8")
    for want in ("--selftest", '"--no-browser", "--port"', "run\\instance.json", "install-2.log",
                 "GestureToy.exe --stop: exit code 0", "uninstall-1.log", "uninstall-2.log",
                 "your settings are kept (default)", "settings removed (/DELETEUSERDATA)",
                 "nothing written into the program folder", "[switch]$WithShortcuts", "exit $fails.Count",
                 "upgrade without autostart removed the Startup shortcut", "Start menu shortcut starts the installed exe"):
        assert want in smoke, want
    # 捷徑的目標一律用 Unicode 的 API 讀：WScript.Shell 把中文讀成「??」（v0.3.0 的 CI）
    assert "IShellLinkW" in smoke and "-ComObject Shell.Application" in smoke and "-ComObject WScript.Shell" not in smoke
    assert "CreateOleObject('Shell.Application')" in _section("Code") and "CreateOleObject('WScript.Shell')" not in _section("Code")
    assert "StopGestureToy" in _section("Code") and "GestureToy.exe --stop: exit code" in _section("Code")
