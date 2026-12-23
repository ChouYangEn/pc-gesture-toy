"""``python -m gesture_toy.gestures.library``：不用鏡頭看手勢庫在做什麼。

    python -m gesture_toy.gestures.library --demo            # 合成的手做一串動作，印出觸發的手勢
    python -m gesture_toy.gestures.library --demo --phases   # 連 start／hold／end 也印
    python -m gesture_toy.gestures.library --catalog         # 目錄（JSON）
    python -m gesture_toy.gestures.library --bench           # 量每一格花多少時間
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from .catalog import BY_ID, catalog
from .engine import GestureEngine
from .frame import Frame
from .synth import ASPECT, Script, circle, morph, move, still, wave, zoom

_SC = 0.15 / ASPECT  # 一個手掌在 x 方向是多少正規化座標


def demo_frames(seed: int = 3) -> tuple[list[Frame], list[tuple[float, str]]]:
    """一串示範動作：(畫面, [(開始時間, 說明)])。"""
    s = Script(seed=seed, noise=0.015)
    notes: list[tuple[float, str]] = []

    def note(text: str) -> None:
        notes.append((s.t, text))

    L, R = {"hand": "Left"}, {"hand": "Right"}
    note("比讚停住")
    s.add(1.0, still("thumbs_up", (0.5, 0.5)))
    s.gone(0.4)
    note("比 V 停住")
    s.add(1.0, still("v_sign", (0.5, 0.5)))
    s.gone(0.4)
    note("張開手掌停 0.5 秒（武裝）→ 右滑")
    s.add(0.8, still("open_palm", (0.3, 0.5))).add(0.2, move("open_palm", (0.3, 0.5), (0.75, 0.5)))
    s.add(0.3, still("open_palm", (0.75, 0.5)))
    s.gone(0.5)
    note("比食指畫一圈（順時針）")
    s.add(0.3, still("point", (0.5 + 1.2 * _SC, 0.5))).add(1.0, circle("point", (0.5, 0.5), 1.2, cw=True))
    s.gone(0.4)
    note("揮手")
    s.add(1.6, wave("open_palm", (0.5, 0.5), 1.0, 2.5))
    s.gone(0.4)
    note("V 停一下 → 往左滑")
    s.add(0.35, still("v_sign", (0.7, 0.5))).add(0.22, move("v_sign", (0.7, 0.5), (0.7 - 2.2 * _SC, 0.5)))
    s.gone(0.5)
    note("武裝 → 往前推")
    s.add(0.8, still("open_palm")).add(0.3, zoom("open_palm", (0.5, 0.5), 0.15, 0.22))
    s.gone(0.5)
    note("捏住拖曳")
    s.add(0.3, still("pinch", (0.45, 0.5))).add(0.5, move("pinch", (0.45, 0.5), (0.6, 0.45)))
    s.add(0.3, morph("pinch", "open_palm", (0.6, 0.45)))
    s.gone(0.5)
    note("雙手張開停住（停止一切）")
    s.add(1.2, still("open_palm", (0.3, 0.5), **L), still("open_palm", (0.7, 0.5), **R))
    s.gone(0.5)
    note("雙手捏住往外拉（放大）")
    s.add(0.4, still("pinch", (0.4, 0.5), **L), still("pinch", (0.6, 0.5), **R))
    s.add(0.5, move("pinch", (0.4, 0.5), (0.2, 0.5), **L), move("pinch", (0.6, 0.5), (0.8, 0.5), **R))
    s.gone(0.5)
    note("握拳慢慢晃（不該觸發）")
    s.add(2.0, move("fist", (0.3, 0.55), (0.6, 0.45)))
    s.gone(0.3)
    note("手放鬆、隨便動（不該觸發）")
    s.add(1.5, move("relaxed", (0.4, 0.6), (0.55, 0.5)))
    return s.build(), notes


def _utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass


def run_demo(phases: bool = False) -> list:
    frames, notes = demo_frames()
    eng = GestureEngine()
    out = []
    ni = 0
    for f in frames:
        while ni < len(notes) and notes[ni][0] <= f.t:
            print(f"\n[{notes[ni][0]:5.2f}s] ── {notes[ni][1]}")
            ni += 1
        for ev in eng.update(f):
            spec = BY_ID.get(ev.name)
            if ev.phase == "fire" or phases or (spec is not None and spec.continuous and ev.phase in ("start", "end")):
                name = spec.name if spec is not None else ev.name
                data = json.dumps(ev.data, ensure_ascii=False) if ev.data else ""
                mark = "★" if ev.phase == "fire" else " "
                print(f"  {mark} {ev.t:5.2f}s {ev.phase:5s} {ev.name:22s} {name:8s} {ev.hand:5s} {data}")
            out.append(ev)
    return out


def bench(repeat: int = 3) -> dict:
    frames, _ = demo_frames()
    times: list[float] = []
    for _ in range(repeat):
        eng = GestureEngine()
        for f in frames:
            t0 = time.perf_counter()
            eng.update(f)
            times.append(time.perf_counter() - t0)
    times.sort()
    n = len(times)
    return {"frames": n, "mean_us": round(sum(times) / n * 1e6, 1), "p50_us": round(times[n // 2] * 1e6, 1),
            "p99_us": round(times[int(n * 0.99)] * 1e6, 1), "max_us": round(times[-1] * 1e6, 1)}


def main(argv: list[str] | None = None) -> int:
    _utf8_stdio()
    ap = argparse.ArgumentParser(prog="python -m gesture_toy.gestures.library", description="手勢庫示範")
    ap.add_argument("--demo", action="store_true", help="合成的手做一串動作，印出觸發的手勢")
    ap.add_argument("--phases", action="store_true", help="連 start／hold／end 都印")
    ap.add_argument("--catalog", action="store_true", help="印出手勢目錄（JSON）")
    ap.add_argument("--bench", action="store_true", help="量每一格的時間")
    a = ap.parse_args(argv)
    if a.catalog:
        print(json.dumps(catalog(), ensure_ascii=False, indent=1))
    elif a.bench:
        print(json.dumps(bench(), ensure_ascii=False))
    else:
        run_demo(a.phases)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
