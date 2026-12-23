"""從網頁一鍵安裝鏡頭套件：``POST /api/camera/install``（沒有參數）。

流程：``pip install -r requirements-camera.txt`` 裝進**這個** .venv → 下載手部模型（固定版本＋SHA-256）
→ 不用重開，直接開鏡頭。每一步的進度用事件 ``{"type": "camera_install", ...}`` 推給網頁。

安全（→ docs/security.md）：
- argv 是寫死的 ``[sys.executable, "-m", "pip", "install", ..., "-r", <repo>/requirements-camera.txt]``，
  請求內容一個字都不看、也不能指定套件或網址；``shell=False``。
- 只在 .venv 裡裝（``sys.prefix != sys.base_prefix``），絕不碰系統的 Python；打包成 exe 時套件本來就包在裡面，
  這條路整個不提供。
- Python 版本不在鏡頭套件有 wheel 的範圍（doctor.CAMERA_PY_MAX）時也不提供，直接說原因。
- 同一時間只跑一個。
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
from collections import deque
from pathlib import Path
from typing import Any, Callable

from . import doctor
from .gestures.camera import missing_camera_modules

log = logging.getLogger(__name__)

# 下載大小（2026-12 在 PyPI 量的 win_amd64／cp312：mediapipe 33 MB、opencv-contrib 58 MB、numpy 12 MB、
# matplotlib 9 MB、pillow 7 MB…合計約 127 MB）＋手部模型 7.8 MB。只是給人看的大概數字。
ESTIMATE_MB = 130
MODEL_MB = 8
MANUAL = r".venv\Scripts\python -m pip install -r requirements-camera.txt"
TAIL = 14  # 失敗時給人看最後幾行 pip 的輸出


def pip_argv(req: Path) -> list[str]:
    """固定的 argv：只有 requirements 檔的路徑是變數，而它是寫死在程式裡的 repo 檔案。"""
    return [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--progress-bar", "off",
            "-r", str(req)]


def _no_window() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


def _step_of(line: str) -> str | None:
    """pip 的一行輸出 → 給人看的一句話（沒有對應就 None，只進紀錄）。"""
    s = line.strip()
    if s.startswith("Collecting "):
        return "找套件：" + s.split()[1]
    if s.startswith("Downloading "):
        return "下載：" + s.split()[1].rsplit("/", 1)[-1]
    if s.startswith("Installing collected packages"):
        return "安裝中（解壓縮、寫進 .venv，要一兩分鐘）…"
    if s.startswith("Successfully installed"):
        return "套件裝好了"
    return None


class CameraInstaller:
    def __init__(self, *, publish: Callable[[dict], None], model_dir: Path, model_path: Callable[[], str],
                 on_done: Callable[[], Any], root: Path | None = None,
                 popen: Callable[..., Any] = subprocess.Popen,
                 ensure_model: Callable[..., Path] | None = None) -> None:
        from .config import REPO_ROOT
        from .gestures.model import ensure_model as real_ensure

        self.publish = publish
        self.model_dir = model_dir
        self.model_path = model_path
        self.on_done = on_done
        self.root = root or REPO_ROOT
        self.popen = popen
        self.ensure_model = ensure_model or real_ensure
        self._lock = threading.Lock()
        self.running = False
        self.last: dict[str, Any] = {}

    @property
    def requirements(self) -> Path:
        return self.root / doctor.CAMERA_REQ

    def availability(self) -> tuple[bool, str]:
        """能不能從網頁裝；不能的話給人看的原因。"""
        if doctor.frozen():
            return False, "這個版本（exe）已經包好鏡頭套件了。"
        if not missing_camera_modules():
            return False, "鏡頭套件已經裝好了。"
        why = doctor.camera_python_problem()
        if why:
            return False, why
        if not doctor.in_venv():
            return False, ("GestureToy 不是在它自己的 .venv 裡跑，不會替系統的 Python 裝東西。"
                           "請用 start-camera.bat 啟動（它會建 .venv 並安裝）。")
        if not self.requirements.is_file():
            return False, f"找不到 {doctor.CAMERA_REQ}。"
        return True, ""

    def public(self) -> dict[str, Any]:
        ok, why = self.availability()
        return {"available": ok, "reason": why, "running": self.running, "estimate_mb": ESTIMATE_MB,
                "model_mb": MODEL_MB, "manual": MANUAL, "last": self.last}

    def start(self) -> tuple[bool, str]:
        ok, why = self.availability()
        if not ok:
            return False, why
        with self._lock:
            if self.running:
                return False, "已經在安裝了"
            self.running = True
        threading.Thread(target=self._run, name="camera-install", daemon=True).start()
        return True, ""

    # ------------------------------------------------------------ 執行緒

    def _emit(self, phase: str, **kw: Any) -> None:
        ev = {"type": "camera_install", "phase": phase, **kw}
        if phase in ("done", "failed"):
            self.last = {k: v for k, v in ev.items() if k != "type"}
        self.publish(ev)

    def _run(self) -> None:
        try:
            if not self._pip():
                return
            self._model()
        except Exception as exc:  # noqa: BLE001 — 任何錯都要回報到網頁，不能默默死掉
            log.exception("安裝鏡頭套件失敗")
            self._emit("failed", step="", message=str(exc), tail=[], manual=MANUAL)
        finally:
            with self._lock:
                self.running = False

    def _pip(self) -> bool:
        argv = pip_argv(self.requirements)
        log.info("安裝鏡頭套件：%s", " ".join(argv))
        self._emit("pip", step="準備安裝 MediaPipe 和 OpenCV…", line="", done=0)
        tail: deque[str] = deque(maxlen=TAIL)
        steps = 0
        proc = self.popen(argv, cwd=str(self.root), shell=False, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                          errors="replace", creationflags=_no_window(), env={**os.environ, "PYTHONUTF8": "1"})
        for raw in proc.stdout:
            line = raw.rstrip()
            if not line:
                continue
            tail.append(line)
            step = _step_of(line)
            if step:
                steps += 1
                self._emit("pip", step=step, line=line[-300:], done=steps)
        code = proc.wait()
        still = missing_camera_modules()
        if code != 0 or still:
            why = f"pip 結束碼 {code}" if code != 0 else "裝完了但還是找不到 " + "、".join(still)
            self._emit("failed", step="安裝套件", message=why, tail=list(tail), manual=MANUAL)
            return False
        # 跟 start.bat 的 --doctor --fix 記在同一個地方：下次 start-camera.bat 就不會再裝一次
        try:
            stamp = doctor.stamp_path()
            data = doctor.read_stamp(stamp)
            data[doctor.CAMERA_REQ] = doctor.requirement_digest(self.requirements)
            doctor.write_stamp(stamp, data)
        except OSError as exc:
            log.warning("寫不了安裝紀錄（不影響使用）：%s", exc)
        return True

    def _model(self) -> None:
        self._emit("model", step="下載手部模型（約 7.8 MB，只有這一次）…", pct=0)
        last = [-1]

        def progress(got: int, total: int) -> None:
            pct = int(got * 100 / total) if total else 0
            if pct - last[0] >= 4 or (pct == 100 and last[0] != 100):  # 每 4% 推一次就夠
                last[0] = pct
                self._emit("model", step="下載手部模型…", pct=pct)

        try:
            self.ensure_model(self.model_dir, self.model_path(), progress=progress)
        except Exception as exc:  # noqa: BLE001
            self._emit("failed", step="下載手部模型", message=str(exc), tail=[], manual=MANUAL)
            return
        self._emit("starting", step="打開鏡頭…")
        self.on_done()
        self._emit("done", step="鏡頭開好了")
