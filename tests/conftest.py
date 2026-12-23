"""共用的 fixture：範例設定、dry-run 平台、Runtime、HTTP client。

測試不碰真的鏡頭、不送真的按鍵、不開真的程式：平台一律是 DryRunPlatform。
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from gesture_toy import config as configmod
from gesture_toy.platform import DryRunPlatform

PORT = 8765
TOKEN = "test-token-123"
BASE = f"http://127.0.0.1:{PORT}"
# v0.3.0 出貨的種子（原樣）：大部分的測試拿它當「一份平常的設定」（有選單、子選單、各種動作、左右滑綁桌面）。
# v0.4.0 的種子（config/actions.example.toml：內建工具組、只綁三個手勢）由 tests/test_kits.py 測；
# 全部測試都跑在 0.3.0 的設定上，也順便證明「0.3.0 的設定檔不改一個字照樣能用」（A12）。
V030 = Path(__file__).resolve().parent / "fixtures" / "actions-v030.toml"


@pytest.fixture(autouse=True)
def isolated_home(tmp_path_factory, monkeypatch):
    """每個測試都有自己的 GESTURE_TOY_HOME：設定、備份、圖示、模型都寫在 tmp，不碰真的 %APPDATA% 或 ~/.config。"""
    from gesture_toy import paths

    home = tmp_path_factory.mktemp("gt-home")
    monkeypatch.setenv("GESTURE_TOY_HOME", str(home))
    # 開發者自己 repo 裡的 config/actions.toml 絕對不能被測試「搬走」
    monkeypatch.setattr(paths, "legacy_config", lambda: home / "no-legacy" / "actions.toml")
    return home


@pytest.fixture(autouse=True)
def restore_logging():
    """``main()`` 會在 root logger 上加 handler（主控台＝capsys 的串流、log 檔）：測完拿掉、關掉，
    免得之後的測試寫到已經關掉的串流（pytest 會印一堆「--- Logging error ---」）。"""
    import logging

    root = logging.getLogger()
    before, level = list(root.handlers), root.level
    yield
    for h in [h for h in root.handlers if h not in before]:
        root.removeHandler(h)
        h.close()
    root.setLevel(level)


@pytest.fixture
def example_config(tmp_path_factory):
    """v0.3.0 的種子（V030），複製一份到 tmp 再讀：設定畫面的寫入只會寫到那一份，絕不改到 repo 裡的檔。"""
    path = tmp_path_factory.mktemp("v030") / "actions.toml"
    path.write_bytes(V030.read_bytes())
    return configmod.load(path)


@pytest.fixture
def platform():
    return DryRunPlatform()


@pytest.fixture
def runtime(example_config, platform, tmp_path):
    from gesture_toy.runtime import Runtime

    rt = Runtime(example_config, platform, token=TOKEN, port=PORT, home=tmp_path)
    yield rt
    rt.shutdown()


@pytest.fixture
def client(runtime):
    from fastapi.testclient import TestClient

    from gesture_toy.server import create_app

    app = create_app(runtime, reload_interval=0)
    with TestClient(app, base_url=BASE) as c:
        yield c


def auth(extra: dict | None = None) -> dict:
    h = {"X-GestureToy-Token": TOKEN, "Content-Type": "application/json"}
    if extra:
        h.update(extra)
    return h


def wait_for(cond, timeout: float = 3.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


def write_config(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path
