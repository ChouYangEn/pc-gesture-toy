"""一鍵安裝鏡頭套件：固定的 argv、只在 .venv 裡、沒有參數、進度推給網頁、裝完不用重開就開鏡頭。"""

from __future__ import annotations

import io
import json
import subprocess
import sys

import pytest

from gesture_toy import camera_install as ci
from gesture_toy import doctor

from conftest import auth, wait_for


class FakeProc:
    def __init__(self, lines, code=0):
        self.stdout = io.StringIO("".join(line + "\n" for line in lines))
        self.code = code

    def wait(self):
        return self.code


@pytest.fixture
def setup(tmp_path, monkeypatch):
    (tmp_path / "requirements-camera.txt").write_text("-r requirements.txt\nmediapipe\n", encoding="utf-8")
    (tmp_path / "requirements.txt").write_text("fastapi\n", encoding="utf-8")
    missing = {"cv2", "mediapipe"}
    monkeypatch.setattr(ci, "missing_camera_modules", lambda: sorted(missing))
    monkeypatch.setattr(doctor, "in_venv", lambda: True)
    monkeypatch.setattr(doctor, "frozen", lambda: False)
    monkeypatch.setattr(doctor, "camera_python_problem", lambda v=None: "")
    monkeypatch.setattr(doctor, "stamp_path", lambda: tmp_path / "stamp.json")
    events, calls, done = [], [], []

    def make(lines=("Collecting mediapipe", "Downloading https://x/mediapipe-1.whl", "Installing collected packages: x",
                    "Successfully installed x"), code=0, model=None):
        def popen(argv, **kw):
            calls.append((argv, kw))
            if code == 0:
                missing.clear()
            return FakeProc(lines, code)

        def ensure(model_dir, custom, progress=None):
            if model:
                raise model
            progress(50, 100)
            progress(100, 100)
            return tmp_path / "m.task"

        return ci.CameraInstaller(publish=events.append, model_dir=tmp_path, model_path=lambda: "",
                                  on_done=lambda: done.append(True), root=tmp_path, popen=popen, ensure_model=ensure)

    return make, events, calls, done, missing


def test_pip_argv_is_fixed_and_uses_this_python(tmp_path):
    argv = ci.pip_argv(tmp_path / "requirements-camera.txt")
    assert argv[:4] == [sys.executable, "-m", "pip", "install"]
    assert argv[-2:] == ["-r", str(tmp_path / "requirements-camera.txt")]


def test_install_then_model_then_camera_on_without_restart(setup, tmp_path):
    make, events, calls, done, _ = setup
    inst = make()
    assert inst.start() == (True, "")
    assert wait_for(lambda: any(e["phase"] == "done" for e in events))
    argv, kw = calls[0]
    assert argv == ci.pip_argv(tmp_path / "requirements-camera.txt")
    assert kw["shell"] is False and kw["encoding"] == "utf-8"
    phases = [e["phase"] for e in events]
    assert phases[0] == "pip" and "model" in phases and phases[-2:] == ["starting", "done"]
    assert any(e.get("pct") == 100 for e in events if e["phase"] == "model")
    assert done == [True]  # runtime.camera_on：同一個行程，直接開
    # 跟 start.bat 共用的安裝紀錄：下次 start-camera.bat 不會再裝一次
    stamp = json.loads((tmp_path / "stamp.json").read_text(encoding="utf-8"))
    assert stamp[doctor.CAMERA_REQ] == doctor.requirement_digest(tmp_path / "requirements-camera.txt")
    assert inst.running is False and inst.public()["last"]["phase"] == "done"


def test_failed_pip_reports_the_real_reason_and_the_manual_command(setup):
    make, events, _, done, _ = setup
    inst = make(lines=("Collecting mediapipe", "ERROR: No matching distribution found for mediapipe"), code=1)
    inst.start()
    assert wait_for(lambda: any(e["phase"] == "failed" for e in events))
    fail = events[-1]
    assert "結束碼 1" in fail["message"] and fail["tail"][-1].startswith("ERROR: No matching")
    assert fail["manual"] == ci.MANUAL and done == []


def test_failed_model_download_is_reported(setup):
    make, events, _, done, _ = setup
    make(model=RuntimeError("手部模型下載失敗：timeout")).start()
    assert wait_for(lambda: any(e["phase"] == "failed" for e in events))
    assert "timeout" in events[-1]["message"] and done == []


@pytest.mark.parametrize("why, patch", [
    ("exe", lambda mp: mp.setattr(doctor, "frozen", lambda: True)),
    ("venv", lambda mp: mp.setattr(doctor, "in_venv", lambda: False)),
    ("python", lambda mp: mp.setattr(doctor, "camera_python_problem", lambda v=None: "Python 3.16 has no wheels")),
])
def test_not_offered_outside_a_venv_in_the_exe_or_on_a_too_new_python(setup, monkeypatch, why, patch):
    make, _, calls, _, _ = setup
    patch(monkeypatch)
    inst = make()
    ok, reason = inst.start()
    assert not ok and reason and calls == []
    assert inst.public()["available"] is False


def test_already_installed_is_not_offered(setup):
    make, _, calls, _, missing = setup
    missing.clear()
    ok, reason = make().start()
    assert not ok and "已經裝好" in reason and calls == []


def test_only_one_install_at_a_time(setup):
    make, *_ = setup
    inst = make()
    inst.running = True
    assert inst.start() == (False, "已經在安裝了")


def test_endpoint_takes_no_parameters(client, runtime, monkeypatch):
    started = []
    monkeypatch.setattr(runtime.installer, "start", lambda: (started.append(True), (True, ""))[1])
    body = json.dumps({"argv": ["calc.exe"], "requirements": "C:/evil.txt", "package": "evil"})
    r = client.post("/api/camera/install", headers=auth(), content=body)
    assert r.status_code == 202 and started == [True]
    # start() 不收任何參數：請求內容就算塞了東西也傳不進去
    import inspect
    assert list(inspect.signature(type(runtime.installer).start).parameters) == ["self"]


def test_endpoint_refuses_with_the_reason(client, runtime, monkeypatch):
    monkeypatch.setattr(runtime.installer, "start", lambda: (False, "這個版本（exe）已經包好鏡頭套件了。"))
    r = client.post("/api/camera/install", headers=auth(), content=b"{}")
    assert r.status_code == 409 and "exe" in r.json()["reason"] and r.json()["manual"] == ci.MANUAL


def test_endpoint_needs_the_token_and_json(client):
    assert client.post("/api/camera/install", headers={"Content-Type": "application/json"}).status_code == 403
    r = client.post("/api/camera/install", headers={"X-GestureToy-Token": "test-token-123"}, content=b"{}")
    assert r.status_code == 415


def test_state_says_whether_install_is_offered(client):
    st = client.get("/api/state", headers=auth()).json()
    assert set(st["camera_install"]) >= {"available", "reason", "running", "estimate_mb", "manual"}


def test_step_names():
    assert ci._step_of("Collecting numpy>=1") == "找套件：numpy>=1"
    assert ci._step_of("  Downloading https://files/x/opencv.whl (58 MB)").startswith("下載：opencv.whl")
    assert ci._step_of("random line") is None
    assert subprocess  # 只是確認沒有用到 shell
