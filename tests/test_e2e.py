"""端到端（tests/e2e/e2e.cjs）：真的起 GestureToy（dry-run），用 Chromium 點真的網頁，主控台要零錯誤。

要 Node＋Playwright＋Chromium，跑一次要一兩分鐘，所以**預設不跑**（平常的 pytest 要幾秒內跑完）：

    GESTURE_TOY_E2E=1 python -m pytest tests/test_e2e.py     # 或直接 node tests/e2e/e2e.cjs

沒有 Node、Playwright 或 Chromium 時自動 skip（Windows CI 上就是這樣：那裡的重點是真的 Windows，不是瀏覽器）。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tests" / "e2e" / "e2e.cjs"
SKIP = 77  # e2e.cjs：這台沒有 Playwright／Chromium


@pytest.mark.skipif(os.environ.get("GESTURE_TOY_E2E") != "1", reason="端到端要 GESTURE_TOY_E2E=1（要一兩分鐘）")
def test_the_real_page_in_chromium_with_zero_console_errors():
    node = shutil.which("node")
    if node is None:
        pytest.skip("沒有 Node.js")
    r = subprocess.run([node, str(SCRIPT), sys.executable], cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=900)
    if r.returncode == SKIP:
        pytest.skip(r.stdout.strip().splitlines()[-1] if r.stdout.strip() else "Playwright／Chromium 不在")
    assert r.returncode == 0, r.stdout[-6000:] + r.stderr[-3000:]


def test_the_e2e_script_is_skippable_and_checks_console_errors():
    """不跑也要守住：沒有 Playwright 時回 77（pytest 才會 skip 而不是失敗）、主控台錯誤一定算失敗。"""
    text = SCRIPT.read_text(encoding="utf-8")
    assert "process.exit(77)" in text and "chromium.launch()" in text
    assert "m.type() !== 'error'" in text and "pageerror" in text
    assert "--dry-run" in text  # 絕不送真的按鍵、不開真的程式
