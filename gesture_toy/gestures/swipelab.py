"""量滑動好不好滑、會不會誤觸：比較像真人的滑動（``library/realistic.py``）走跟鏡頭一模一樣的路
（``HandTracker`` 分左右手 → ``link.to_frame`` → 手勢庫），數「只觸發了該觸發的那一個」的比例。

    python -m gesture_toy.gestures.swipelab              # 三種靈敏度：成功率、每一種「難」的成功率、日常動作的誤觸
    python -m gesture_toy.gestures.swipelab --n 100 --negatives 40

``tests/test_swipe_realism.py`` 用同一份程式守著預設靈敏度的成功率下限與誤觸上限。純 Python、決定性。
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable, Sequence

from . import link
from .detector import PRESETS, DetectorConfig
from .hands import HandTracker
from .library import GestureEngine
from .library.frame import Frame
from .library.realistic import negative_set, swipe_set
from .synthetic import library_frames

# 預設設定檔綁的滑動（往下滑預設不綁：放下手太像下滑）
DEFAULT_BOUND = frozenset({"motion.swipe_up", "motion.swipe_left", "motion.swipe_right"})
ALL_SWIPES = DEFAULT_BOUND | {"motion.swipe_down"}


def play(frames: Sequence[Frame], det: DetectorConfig, enabled: Iterable[str] | None = DEFAULT_BOUND
         ) -> tuple[list[tuple[str, str]], list[str]]:
    """一段畫面照鏡頭的路餵進去：回 (觸發的 [(手勢, 手)]、偵測器報的沒滑成原因)。"""
    tracker = HandTracker(det)
    engine = GestureEngine(link.engine_config(det), enabled=enabled)
    fired: list[tuple[str, str]] = []
    misses: list[str] = []
    for t, hands in library_frames(frames):
        misses += [e.reason for e in tracker.update(t, hands) if e.kind == "miss"]
        fired += [(e.name, e.hand) for e in engine.update(link.to_frame(t, tracker.last)) if e.phase == "fire"]
    return fired, misses


@dataclass
class Report:
    total: Counter = field(default_factory=Counter)      # 方向 → 幾次
    ok: Counter = field(default_factory=Counter)         # 方向 → 成功幾次
    tag_total: Counter = field(default_factory=Counter)  # (方向, 難在哪) → 幾次
    tag_ok: Counter = field(default_factory=Counter)
    misses: Counter = field(default_factory=Counter)     # 沒成的：(方向, 原因)

    def rate(self, direction: str) -> float:
        return self.ok[direction] / self.total[direction] if self.total[direction] else 0.0

    def tag_rate(self, direction: str, tag: str) -> float:
        n = self.tag_total[(direction, tag)]
        return self.tag_ok[(direction, tag)] / n if n else 1.0


def success(det: DetectorConfig, directions: Sequence[str] = ("up", "left", "right"), n: int = 60, seed: int = 0,
            enabled: Iterable[str] | None = DEFAULT_BOUND) -> Report:
    """每個方向 ``n`` 次隨機的人的滑動：成功＝只觸發了那一個方向、而且是那隻手。"""
    r = Report()
    for d in directions:
        for s, frames in swipe_set(d, n, seed):
            fired, misses = play(frames, det, enabled)
            hand = "left" if s.hand.lower().startswith("l") else "right"
            good = fired == [(f"motion.swipe_{d}", hand)]
            r.total[d] += 1
            r.ok[d] += good
            for tag in s.tags():
                r.tag_total[(d, tag)] += 1
                r.tag_ok[(d, tag)] += good
            if not good:
                why = fired[0][0] if fired else (misses[0] if misses else "nothing")
                r.misses[(d, why)] += 1
    return r


def false_triggers(det: DetectorConfig, n_each: int = 30, seed: int = 0,
                   enabled: Iterable[str] | None = DEFAULT_BOUND) -> tuple[Counter, Counter]:
    """日常動作（抓頭、拿杯子、揮手、放下手、武裝了又不滑、比手畫腳）：(每一種幾次, 每一種誤觸幾次)。"""
    total: Counter = Counter()
    bad: Counter = Counter()
    for name, frames in negative_set(n_each, seed):
        fired, _ = play(frames, det, enabled)
        total[name] += 1
        bad[name] += bool(fired)
    return total, bad


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m gesture_toy.gestures.swipelab", description=__doc__.split("\n")[0])
    ap.add_argument("--n", type=int, default=60, help="每個方向幾次滑動（預設 60）")
    ap.add_argument("--negatives", type=int, default=30, help="每一種日常動作幾次（預設 30）")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--sensitivity", choices=list(PRESETS), action="append", help="只量這幾種（預設全部）")
    args = ap.parse_args(argv)
    out = sys.stdout
    for level in args.sensitivity or list(PRESETS):
        det = DetectorConfig.preset(level)
        r = success(det, n=args.n, seed=args.seed)
        tot, bad = false_triggers(det, args.negatives, args.seed)
        tot4, bad4 = false_triggers(det, args.negatives, args.seed, enabled=ALL_SWIPES)
        rates = "  ".join(f"{d} {r.rate(d):.0%}" for d in ("up", "left", "right"))
        out.write(f"[{level}] 成功率：{rates}\n")
        tags = sorted({t for (_, t) in r.tag_total})
        out.write("  往上，難在哪：" + "  ".join(f"{t} {r.tag_ok[('up', t)]}/{r.tag_total[('up', t)]}" for t in tags) + "\n")
        out.write(f"  誤觸（綁了上／左／右）：{sum(bad.values())}/{sum(tot.values())} {dict(+bad)}\n")
        out.write(f"  誤觸（四個方向都綁）：{sum(bad4.values())}/{sum(tot4.values())} {dict(+bad4)}\n")
        top = ", ".join(f"{d}:{why} ×{k}" for (d, why), k in r.misses.most_common(6))
        out.write(f"  沒成的原因：{top}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
