"""打包成 GestureToy.exe 的那一套（說明：docs/build.md）。

- exe 的使用者資料一定不在 exe 旁邊（``gesture_toy/paths.py``：設定在 %APPDATA%、狀態在 %LOCALAPPDATA%）。
- ``--selftest``：exe 建好之後的自我檢查（CI 靠它判斷 exe 能不能用）。
- ``packaging/``：spec、exe 的入口 launcher.py、圖示、釘死版本的 requirements-build.txt、授權清單、CI 用的 ci_report.py。
- ``tools/build-exe.bat``、``.github/workflows/windows.yml``：靜態檢查（ASCII、CRLF、goto、版本一致）。

真的建 exe、真的跑 exe 只在 Windows CI 或 tools\\build-exe.bat；這裡驗邏輯與規矩，不連網、不開鏡頭。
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
BUILD_BAT = ROOT / "tools" / "build-exe.bat"
WORKFLOW = ROOT / ".github" / "workflows" / "windows.yml"
CI_PYTHON = "3.12"  # CI 與 exe 用的 Python（docs/build.md「Python 版本」）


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


# ---------------------------------------------------------------- --selftest

def test_selftest_passes_from_the_source_checkout(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("GESTURE_TOY_HOME", str(tmp_path / "home"))
    report = tmp_path / "out" / "selftest.txt"
    assert cli.main(["--selftest", str(report)]) == 0
    text = report.read_text(encoding="utf-8")
    assert "[XX]" not in text, text
    for want in ("[OK] Python modules", "[OK] Web assets", "[OK] Gesture library: 30 gestures", "[OK] Config loads",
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


# ---------------------------------------------------------------- tools/build-exe.bat：跟 start.bat 一樣的規矩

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
        assert not s.endswith("("), f"build-exe.bat:{n} 多行 ( ) 區塊"
        used |= {m.lower() for m in re.findall(r"\bgoto\s+:?([\w-]+)", s, re.I)}
        used |= {m.lower() for m in re.findall(r"\bcall\s+:([\w-]+)", s, re.I)}
        m = re.match(r"(?i)(?:if .*? )?echo[ .](.*)$", s)
        if m:
            bare = re.sub(r'"[^"]*"', "", m.group(1)).replace("^", "")
            assert not re.search(r"[&|<>]", bare), f"build-exe.bat:{n} echo 裡有沒跳脫的特殊字元：{s}"
    used.discard("eof")
    assert used <= labels, used - labels


def test_build_bat_does_what_ci_does():
    text = BUILD_BAT.read_bytes().decode("ascii")
    assert f"call :try_python py -{CI_PYTHON}" in text.split("call :try_python py -3.11")[0]  # 3.12 先找
    for want in (r"packaging\gesture_toy.spec", r"packaging\requirements-build.txt", "requirements*.txt",
                 "--selftest", 'start "" /wait', r"dist\GestureToy-windows-x64.zip", ".venv-build"):
        assert want in text, want
    fail = text[text.index("\r\n:fail\r\n"):]
    assert "pause" in fail.split(":end")[0]  # 出錯一定 pause，視窗才不會一閃就不見


# ---------------------------------------------------------------- .github/workflows/windows.yml

def test_workflow_runs_tests_start_bat_and_the_exe_on_windows():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "runs-on: windows-latest" in text
    assert f'python-version: "{CI_PYTHON}"' in text
    assert "claude/peaceful-heisenberg-vxnfbc" in text and "workflow_dispatch" in text
    assert 'cmd /d /c "start.bat check < nul"' in text  # stdin 接 nul：pause 不會卡住
    assert 'GESTURE_TOY_NONINTERACTIVE: "1"' in text  # start.bat 不問、不 pause
    assert "packaging/gesture_toy.spec" in text and "--selftest" in text
    assert "GestureToy-windows-x64.zip" in text and "archive: false" in text
    assert "PYTHONUTF8" not in text.split("# 刻意不設 PYTHONUTF8")[-1]  # 要讓漏寫 encoding= 的地方在 cp1252 上炸
    assert re.search(r"^\s+if: !", text, re.M) is None, "YAML 的 ! 是 tag：要寫成 ${{ !cancelled() }}"


def test_workflow_verdict_reads_every_area():
    yaml = pytest.importorskip("yaml")
    wf = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps = wf["jobs"]["windows"]["steps"]
    ids = {s["id"] for s in steps if "id" in s}
    verdict = next(s for s in steps if s["name"] == "Verdict")
    referenced = set(re.findall(r"steps\.(\w+)\.", " ".join(verdict["env"].values())))
    assert referenced <= ids, referenced - ids
    ci_report = _load(PACKAGING / "ci_report.py", "ci_report_for_yaml")
    assert {f"OUTCOME_{k}" for k, _ in ci_report.AREAS} <= set(verdict["env"])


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


def test_bundle_zips_the_folder_with_its_name_on_top(ci, tmp_path):
    folder = tmp_path / "dist" / "GestureToy"
    (folder / "_internal").mkdir(parents=True)
    (folder / "GestureToy.exe").write_bytes(b"MZ")
    (folder / "_internal" / "x.dll").write_bytes(b"\0" * 1000)
    zpath = tmp_path / "dist" / "GestureToy-windows-x64.zip"
    assert ci.bundle(folder, zpath) == 0
    names = set(zipfile.ZipFile(zpath).namelist())
    assert {"GestureToy/GestureToy.exe", "GestureToy/_internal/x.dll"} <= names
    assert ci.bundle(tmp_path / "nothing", zpath) == 1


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


def test_userdata_lists_where_the_exe_wrote(ci, tmp_path, capsys):
    cfg = tmp_path / "appdata" / "GestureToy"
    cfg.mkdir(parents=True)
    (cfg / "actions.toml").write_text("", encoding="utf-8")
    assert ci.userdata([cfg, tmp_path / "localappdata" / "GestureToy"], "user data") == 0
    assert "appdata/GestureToy/actions.toml" in capsys.readouterr().out


def test_verdict_is_green_only_when_every_area_succeeded(ci, capsys):
    ok = {f"OUTCOME_{k}": "success" for k, _ in ci.AREAS}
    assert ci.verdict(ok) == 0
    assert ci.verdict({**ok, "OUTCOME_LIVE": "skipped"}) == 1  # 被跳過＝沒驗到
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
                 "matplotlib/tests/LICENSE", "foo/testdata/NOTICE.txt"):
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


# ---------------------------------------------------------------- GitHub Release（同一個 run 的最後一步）

def test_version_lives_in_pyproject_and_matches_the_package(ci):
    import gesture_toy

    assert ci.read_version() == gesture_toy.__version__


def test_release_notes_template_covers_what_a_downloader_needs():
    text = (PACKAGING / "release-notes.md").read_text(encoding="utf-8")
    for want in ("{version}", "預覽版", "GestureToy-windows-x64.zip", "GestureToy.exe", "SmartScreen",
                 "其他資訊", "仍要執行", "%APPDATA%\\GestureToy", "%LOCALAPPDATA%\\GestureToy", "webcam",
                 "THIRD-PARTY-LICENSES.txt"):
        assert want in text, want


def test_release_notes_get_the_version_and_the_zip_hash(ci, tmp_path):
    zpath = tmp_path / "GestureToy-windows-x64.zip"
    zpath.write_bytes(b"PK\x05\x06" + b"\0" * 18)
    out = tmp_path / "notes.md"
    env = {"GITHUB_SHA": "0123456789abcdef", "GITHUB_RUN_ID": "7", "GITHUB_REPOSITORY": "owner/repo"}
    assert ci.notes(PACKAGING / "release-notes.md", zpath, out, "9.9.9", env) == 0
    text = out.read_text(encoding="utf-8")
    assert "v9.9.9" in text and "{version}" not in text
    assert f"`{hashlib.sha256(zpath.read_bytes()).hexdigest()}`" in text
    assert "commit `0123456789ab`" in text and "/owner/repo/actions/runs/7" in text
    assert ci.outputs()["sha256"] == hashlib.sha256(zpath.read_bytes()).hexdigest()


def test_workflow_publishes_a_prerelease_only_when_everything_passed():
    text = WORKFLOW.read_text(encoding="utf-8")
    release = text[text.index("- name: Publish the GitHub prerelease"):]
    assert text.index("- name: Verdict") < text.index("- name: Publish the GitHub prerelease")
    assert "contents: write" in text and "GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}" in release
    for area in ("tests", "startbat", "build", "selftest", "live", "bundle"):
        assert f"steps.{area}.outcome == 'success'" in release, area
    assert "git/ref/tags/$tag" in release  # tag 已經在＝跳過，不重複發
    for want in ("gh release create $tag dist/GestureToy-windows-x64.zip", "--target $env:GITHUB_SHA",
                 '--title "GestureToy $tag (Windows x64)"', "--notes-file reports/release-notes.md", "--prerelease",
                 "ci_report.py version", "ci_report.py notes packaging/release-notes.md"):
        assert want in release, want
    assert "uses:" not in release  # 不用第三方的 release action
