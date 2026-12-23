"""MediaPipe Hand Landmarker 的模型檔：第一次開鏡頭時下載一次、驗 SHA-256、之後都讀本機快取。

- 來源：Google 官方的 MediaPipe 模型儲存區（固定在版本 1，不跟 latest）。
- 授權：MediaPipe 與它的模型以 Apache-2.0 釋出（→ docs/research.md）。
- 這是整個程式**唯一**會連網的地方；鏡頭影像從來不上網（→ docs/security.md）。
- 不想讓它連網：自己把檔案放到 ``var/models/hand_landmarker.task``，或在設定檔寫 ``[camera].model_path``。
"""

from __future__ import annotations

import hashlib
import logging
import os
import sys
import urllib.request
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
    "hand_landmarker/float16/1/hand_landmarker.task"
)
MODEL_SHA256 = "fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1"
MODEL_NAME = "hand_landmarker.task"


class ModelError(RuntimeError):
    """拿不到能用的手部模型（下載失敗、SHA-256 對不上、``[camera] model_path`` 指的檔不在）：訊息是給人看的中文、要人處理——
    鏡頭執行緒不自動重試（不為它一直連網）。**別的例外不是這種**：``camera.CameraWorker`` 當成意料之外的錯（人話＋重試，A11）。"""


class ModelFileMissing(ModelError, FileNotFoundError):
    """``[camera] model_path`` 指的檔不在（也是 ``FileNotFoundError``）。"""


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def bundled_model() -> Path | None:
    """打包成 exe 時一起包進去的模型（驗過 SHA-256 才算）。"""
    base = getattr(sys, "_MEIPASS", None)
    if not base:
        return None
    p = Path(base) / "models" / MODEL_NAME
    return p if p.is_file() and sha256_of(p) == MODEL_SHA256 else None


def ensure_model(cache_dir: Path, custom_path: str = "",
                 progress: Callable[[int, int], None] | None = None) -> Path:
    """回傳模型檔路徑；沒有就下載。有寫 ``custom_path`` 就只用它（不驗、不下載）。

    ``progress(已下載, 總共)``：下載時回報進度（給網頁的進度條）。
    """
    if custom_path:
        p = Path(os.path.expandvars(os.path.expanduser(custom_path)))
        if not p.is_file():
            raise ModelFileMissing(f"[camera].model_path 指的檔案不存在：{p}")
        return p
    target = cache_dir / MODEL_NAME
    if target.is_file() and sha256_of(target) == MODEL_SHA256:
        return target
    bundled = bundled_model()
    if bundled is not None:
        return bundled
    cache_dir.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".part")
    log.info("下載手部模型（約 7.8 MB，只有第一次）：%s", MODEL_URL)
    try:
        with urllib.request.urlopen(MODEL_URL, timeout=60) as resp, open(tmp, "wb") as out:
            headers = getattr(resp, "headers", None)
            total = int((headers.get("Content-Length") if headers else 0) or 0)
            got = 0
            while chunk := resp.read(1 << 16):
                out.write(chunk)
                got += len(chunk)
                if progress:
                    progress(got, total)
        got = sha256_of(tmp)
        if got != MODEL_SHA256:
            raise ModelError(f"模型檔的 SHA-256 對不上（拿到 {got}），不使用")
        os.replace(tmp, target)
    except Exception as exc:
        tmp.unlink(missing_ok=True)
        raise ModelError(
            f"手部模型下載失敗：{exc}\n"
            f"可以手動下載 {MODEL_URL}\n放到 {target}"
        ) from exc
    return target


def model_ready(cache_dir: Path, custom_path: str = "") -> bool:
    """不用連網就有模型嗎（``[camera] model_path`` 指的檔、驗過的快取、包在 exe 裡的）。啟動時決定要不要直接開鏡頭用。"""
    if custom_path:
        return Path(os.path.expandvars(os.path.expanduser(custom_path))).is_file()
    target = cache_dir / MODEL_NAME
    if target.is_file() and sha256_of(target) == MODEL_SHA256:
        return True
    return bundled_model() is not None
