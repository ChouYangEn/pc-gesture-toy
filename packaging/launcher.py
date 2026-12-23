"""GestureToy.exe 的入口（PyInstaller 的 entry script）。從原始碼跑請用 ``python -m gesture_toy``。

exe 是視窗程式（``console=False``）：沒有主控台，``sys.stdout``／``sys.stderr`` 是 None，印出來的字都會消失。
這裡補兩件事，免得出事時什麼都看不到：

1. 印出來的字留最後一段（有上限的緩衝，跑再久也不會變大）；程式非 0 結束（例如設定檔有錯、port 被佔）時
   跳一個訊息框，也寫進 ``%LOCALAPPDATA%\\GestureToy\\logs\\last-exit.txt``（paths.state_dir()）。已經在跑（結束碼 4）不算錯。
2. 沒接住的例外：寫進 ``logs\\crash.txt``，跳訊息框，結束碼 1。

``--selftest`` 與 ``--stop`` 時**不跳任何框**：CI 沒有人按「確定」，框會卡住整個 job；
``--stop`` 是安裝程式在背景跑的（升級、解除安裝前），框會卡住安裝。
當機的話改把 traceback 寫進 selftest 的報告檔。
"""

from __future__ import annotations

import collections
import io
import os
import sys
import traceback
from pathlib import Path

EXIT_ALREADY_RUNNING = 4  # 跟 gesture_toy.__main__.EXIT_ALREADY_RUNNING 一樣；這裡不能先 import 它（import 本身可能就是壞的）


class _Tail(io.TextIOBase):
    """只留最後 ``limit`` 個字的假主控台。"""

    def __init__(self, limit: int = 8000) -> None:
        self.parts: collections.deque[str] = collections.deque()
        self.size = 0
        self.limit = limit

    def writable(self) -> bool:
        return True

    def write(self, s: str) -> int:
        self.parts.append(s)
        self.size += len(s)
        while self.size > self.limit and len(self.parts) > 1:
            self.size -= len(self.parts.popleft())
        return len(s)

    def text(self) -> str:
        return "".join(self.parts)[-self.limit:]


QUIET_FLAGS = ("--selftest", "--stop")


def _quiet(argv: list[str]) -> bool:
    return any(flag in argv for flag in QUIET_FLAGS)


def _selftest_report(argv: list[str]) -> Path | None:
    """``--selftest FILE`` 的 FILE（沒給就 None）。"""
    if "--selftest" not in argv:
        return None
    i = argv.index("--selftest")
    nxt = argv[i + 1] if i + 1 < len(argv) else ""
    return Path(nxt) if nxt and not nxt.startswith("-") else None


def _logs_dir() -> Path:
    try:
        from gesture_toy import paths

        return paths.state_dir() / "logs"  # 跟 gesture-toy.log 同一個資料夾
    except Exception:  # noqa: BLE001 — 連 paths 都載不起來時，至少寫到 %LOCALAPPDATA%
        return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "GestureToy" / "logs"


def _write_log(name: str, text: str) -> Path | None:
    try:
        d = _logs_dir()
        d.mkdir(parents=True, exist_ok=True)
        p = d / name
        p.write_text(text, encoding="utf-8")
        return p
    except OSError:
        return None


def _box(text: str) -> None:
    if os.name != "nt":
        return
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, "GestureToy", 0x10)  # MB_ICONERROR
    except Exception:  # noqa: BLE001
        pass


def main() -> int:
    argv = sys.argv[1:]
    quiet = _quiet(argv)
    tail = None
    if sys.stdout is None or sys.stderr is None:
        tail = _Tail()
        sys.stdout = sys.stdout or tail
        sys.stderr = sys.stderr or tail
    try:
        from gesture_toy.__main__ import main as app_main

        code = app_main()
    except SystemExit as exc:  # argparse：--help、--version、參數打錯
        code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 2)
    except BaseException:  # noqa: BLE001 — 什麼都要接住，不然使用者只看到 PyInstaller 的錯誤框
        text = traceback.format_exc()
        where = _write_log("crash.txt", text)
        report = _selftest_report(argv)
        if report is not None:
            try:
                report.write_text("[XX] GestureToy crashed before the selftest could finish:\n" + text,
                                  encoding="utf-8")
            except OSError:
                pass
        if not quiet:
            _box("GestureToy crashed.\n\n" + text[-1500:] + (f"\n\nFull text: {where}" if where else ""))
        return 1
    if tail is not None and code not in (0, EXIT_ALREADY_RUNNING) and not quiet:
        said = tail.text()
        where = _write_log("last-exit.txt", said)
        _box(f"GestureToy stopped (exit code {code}).\n\n{said[-1500:]}" + (f"\n\nSaved to: {where}" if where else ""))
    return code if isinstance(code, int) else 1


if __name__ == "__main__":
    sys.exit(main())
