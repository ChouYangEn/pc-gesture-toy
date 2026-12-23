"""cursorlab：空中滑鼠的合成實驗室（docs/plans/camera-controller.md 7.1、7.3）。

合成的「人」（手掌大小、左右手、角度、骨頭長短都不一樣）用空中滑鼠：伸手指目標（minimum-jerk）、停一下、捏（點、雙擊、三擊、拖）、
拇指碰中指（右鍵、捲動）。每一點都有 MediaPipe 那樣的雜訊（:data:`NOISE`）。軌跡走**跟鏡頭一樣的路**（:class:`Rig`：
runtime 的 ``_on_frame`` → HandTracker → presence → 空中滑鼠），平台是 ``DryRunPlatform``、滑鼠是 ``DryRunMouse``：
不碰真的游標、不送真的按鍵。

``tests/test_cursor_realism.py``（研究 7.2 的 12 條門檻）與 ``tests/test_mouse_buttons.py``（v040-experience.md 9.10）用它；
``python -m gesture_toy.lab.cursorlab`` 印每一組速度的成功率、點的偏移、誤點（拿來選預設、調參數；測試只釘下限）。

**合成的手不是 MediaPipe**：被擋住、反光、真的抖動與真的拇指碰中指長什麼樣子，都要在真鏡頭上量（docs/trial-week.md）。
"""

from __future__ import annotations

import argparse
import math
import os
import random
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

from ..gestures.landmarks import HandFrame
from ..gestures.library.frame import Hand
from ..gestures.library.synth import ASPECT, Pose, blend, make_hand, persona
from ..gestures.synthetic import from_library

FPS = 30.0
NOISE = 0.02   # 每一點的雜訊：手掌單位的標準差（手掌 0.15 個畫面高時≈畫面的 0.3%，研究 7.1 的起始值）
SCREEN = (1920, 1080)
READY = blend("relaxed", "open_palm", 0.4)  # 要捏之前的手：半張開（跟 realistic.READY 一樣）
# 拇指碰中指的手型：中指彎下來、食指與無名指還伸著（拇指尖接到中指尖上：:func:`_middle_contact`）
MIDDLE = Pose({"index": (5.0, 8.0, 5.0), "middle": (50.0, 60.0, 35.0), "ring": (5.0, 8.0, 5.0),
               "pinky": (10.0, 12.0, 8.0)}, (40.0, 35.0, 15.0, 10.0, 45.0))
# 拇指剛好落在食指與中指中間（兩根都差不多近：「沒認出是哪根手指」）
BETWEEN = Pose({"index": (40.0, 50.0, 30.0), "middle": (45.0, 55.0, 30.0), "ring": (40.0, 55.0, 32.0),
                "pinky": (45.0, 55.0, 32.0)}, (35.0, 40.0, 20.0, 15.0, 45.0))


def min_jerk(k: float) -> float:
    k = 0.0 if k < 0 else 1.0 if k > 1 else k
    return k * k * k * (10 - 15 * k + 6 * k * k)


@dataclass(frozen=True)
class Person:
    """一個人的手：手掌大小（畫面高度）、左右手、手的角度（弧度）、骨頭長短的種子。"""

    size: float = 0.16
    hand: str = "Right"
    roll: float = 0.0
    yaw: float = 0.0
    seed: int = 0


def people(n: int, seed: int = 0) -> list[Person]:
    out = []
    for i in range(n):
        rng = random.Random(f"cursorlab:{seed}:{i}")
        out.append(Person(size=rng.uniform(0.12, 0.22), hand=rng.choice(["Right", "Left"]),
                          roll=rng.uniform(-0.3, 0.3), yaw=rng.uniform(-0.3, 0.3), seed=rng.randrange(1 << 30)))
    return out


def _middle_contact(h: Hand, k: float, size: float) -> Hand:
    """拇指尖往中指尖靠（``k`` = 0～1；1＝碰到）：拇指的最後兩節跟著過去。"""
    if k <= 0:
        return h
    pts = list(h.landmarks)
    m = pts[12]
    tip = (m[0] - 0.03 * size / ASPECT, m[1] + 0.03 * size, m[2] + 0.01)
    t4 = tuple(a + (b - a) * k for a, b in zip(pts[4], tip))
    half = tuple((a + b) / 2 for a, b in zip(pts[2], t4))
    pts[3] = tuple(a + (b - a) * k for a, b in zip(pts[3], half))
    pts[4] = t4
    return Hand(tuple(pts), h.handedness, h.score)


@dataclass
class Take:
    """一個人的一段操作：一格一格產生 ``(t, [HandFrame])``，順便記下每一下的時間（``marks``）。

    ``marks`` 的每一筆：``{"kind": "click"|"drag"|"right"|"scroll"|…, "start": 手指開始靠近, "touch": 碰到,
    "release": 開始放開, "end": 放開完}``。"""

    who: Person = field(default_factory=Person)
    t: float = 0.0
    noise: float = NOISE
    fps: float = FPS
    frames: list = field(default_factory=list)
    marks: list = field(default_factory=list)

    def __post_init__(self) -> None:
        self.rng = random.Random(self.who.seed * 7 + 1)
        self.persona = persona(random.Random(self.who.seed), 1.0)

    def _frame(self, pose, at: tuple[float, float], middle: float = 0.0) -> HandFrame:
        w = self.who
        h = make_hand(pose, center=at, size=w.size, roll=w.roll, yaw=w.yaw, hand=w.hand, noise=self.noise,
                      rng=self.rng, who=self.persona)
        return from_library(_middle_contact(h, middle, w.size))

    def _add(self, dur: float, fn) -> None:
        n = max(1, round(dur * self.fps))
        for i in range(n):
            k = (i + 1) / n
            self.frames.append((self.t, [fn(k)]))
            self.t += 1.0 / self.fps

    def gone(self, dur: float) -> "Take":
        n = max(1, round(dur * self.fps))
        for _ in range(n):
            self.frames.append((self.t, []))
            self.t += 1.0 / self.fps
        return self

    def still(self, dur: float, at: tuple[float, float], pose=READY) -> "Take":
        self._add(dur, lambda k: self._frame(pose, at))
        return self

    def reach(self, a: tuple[float, float], b: tuple[float, float], dur: float, pose=READY) -> "Take":
        """minimum-jerk 從 a 到 b（手掌中心，正規化座標）。"""
        def fn(k: float) -> HandFrame:
            e = min_jerk(k)
            return self._frame(pose, (a[0] + (b[0] - a[0]) * e, a[1] + (b[1] - a[1]) * e))
        self._add(dur, fn)
        return self

    def enter(self, at: tuple[float, float], settle: float = 0.8) -> "Take":
        """手從畫面下面舉起來、停住（presence 對位 0.4 秒）。"""
        self.reach((at[0], 1.1), at, 0.45, pose=READY)
        return self.still(settle, at)

    def pinch(self, at: tuple[float, float], *, finger: str = "index", close: float = 0.08, held: float = 0.12,
              release: float = 0.1, drift: float = 0.03, to: tuple[float, float] | None = None, move: float = 0.0,
              hold_before: float = 0.0, after=READY, kind: str = "") -> dict:
        """一次捏：手指合起來（``close`` 秒；捏的那一下手掌會被帶動 ``drift`` 個手掌）→ 捏著 ``held`` 秒（``to``：捏著移到那裡，
        花 ``move`` 秒，之前先停 ``hold_before`` 秒）→ 放開。``finger``：index｜middle｜between。回傳這一下的 mark。"""
        w = self.who
        rng = random.Random(self.rng.random())
        ang = rng.uniform(0, 2 * math.pi)
        d = (math.cos(ang) * drift * w.size / ASPECT, math.sin(ang) * drift * w.size)
        shut = {"index": "pinch", "middle": MIDDLE, "between": BETWEEN}[finger]
        mid = 1.0 if finger == "middle" else 0.0
        mark = {"kind": kind or ("right" if finger == "middle" else "click"), "finger": finger, "start": self.t,
                "at": at}
        self._add(close, lambda k: self._frame(blend(READY, shut, k), (at[0] + d[0] * k, at[1] + d[1] * k), mid * k))
        here = (at[0] + d[0], at[1] + d[1])
        mark["touch"] = self.t - 1.0 / self.fps
        if hold_before > 0:
            self._add(hold_before, lambda k: self._frame(shut, here, mid))
        if to is not None and move > 0:
            mark["move_start"] = self.t
            a = here

            def fn(k: float) -> HandFrame:
                e = min_jerk(k)
                return self._frame(shut, (a[0] + (to[0] - a[0]) * e, a[1] + (to[1] - a[1]) * e), mid)
            self._add(move, fn)
            here = to
        rest = held - hold_before - (move if to is not None else 0.0)
        if rest > 0:
            self._add(rest, lambda k: self._frame(shut, here, mid))
        mark["release"] = self.t
        self._add(release, lambda k: self._frame(blend(shut, after, k), here, mid * (1 - k)))
        mark["end"] = self.t
        mark["to"] = here
        self.marks.append(mark)
        return mark

    def leave(self) -> "Take":
        last = self.frames[-1][1][0] if self.frames and self.frames[-1][1] else None
        if last is not None:
            cx, cy = last.palm_center
            self.reach((cx / last.aspect, cy), (cx / last.aspect, 1.15), 0.4)
        return self.gone(0.4)


# ---------------------------------------------------------------- 跑過真的管線

class Rig:
    """一份 dry-run 的 GestureToy（只開空中滑鼠，沒有任何綁定）：餵合成的畫面、記下滑鼠的每一件事（帶時間與游標位置）。"""

    def __init__(self, extra: str = "", home: Path | None = None, start: bool = True) -> None:
        from .. import config as configmod
        from ..platform.dryrun import DryRunPlatform
        from ..runtime import Runtime

        home = home or Path(tempfile.mkdtemp(prefix="cursorlab-"))
        os.environ.setdefault("GESTURE_TOY_HOME", str(home))
        cfg = configmod.parse("[air_mouse]\nenabled = true\n" + extra)
        self.platform = DryRunPlatform()
        self.rt = Runtime(cfg, self.platform, token="cursorlab", port=0, home=home, gestures_dir=home / "gestures")
        self.rt.camera_state = {"state": "watching", "message": ""}  # 假裝鏡頭開著
        self.rt.executor.submit = lambda fn, *a, **k: fn(*a, **k)
        self.rt.run_action = lambda *a, **k: None
        self.t = 0.0
        self.log: list[tuple[float, str, object, tuple[float, float]]] = []  # (t, 事件, 鍵／量, 游標)
        self.moves: list[tuple[float, tuple[float, float]]] = []
        self.air_events: list[tuple[float, dict]] = []
        if start:
            self.rt.air_mouse_set(True)
        self._wrap()

    @property
    def air(self):
        return self.rt.air

    @property
    def mouse(self):
        return self.rt.air.mouse

    def _wrap(self) -> None:
        m = self.mouse
        press, move, wheel = m.button, m.move, m.wheel

        def button(which: str, down: bool) -> None:
            self.log.append((self.t, "down" if down else "up", which, tuple(m.pos)))
            press(which, down)

        def moved(u: float, v: float) -> None:
            move(u, v)
            self.moves.append((self.t, tuple(m.pos)))

        def wheeled(delta: int, horizontal: bool = False) -> None:
            self.log.append((self.t, "hwheel" if horizontal else "wheel", int(delta), tuple(m.pos)))
            wheel(delta, horizontal=horizontal)

        m.button, m.move, m.wheel = button, moved, wheeled
        update = self.rt.air.update

        def upd(t, samples, *a, **k):
            out = update(t, samples, *a, **k)
            self.air_events.extend((t, e) for e in out)
            return out
        self.rt.air.update = upd

    def feed(self, frames: Iterable[tuple[float, Sequence[HandFrame]]]) -> None:
        for t, hands in frames:
            self.t = t
            self.rt._on_frame(t, list(hands))

    def downs(self, which: str | None = None) -> list[tuple]:
        return [e for e in self.log if e[1] == "down" and (which is None or e[2] == which)]

    def ups(self) -> list[tuple]:
        return [e for e in self.log if e[1] == "up"]

    def wheel(self, horizontal: bool = False) -> int:
        kind = "hwheel" if horizontal else "wheel"
        return sum(e[2] for e in self.log if e[1] == kind)

    def cursor_at(self, t: float) -> tuple[float, float] | None:
        """游標在 ``t`` 那時候在哪（照送出去的移動重播；之前沒動過＝DryRunMouse 一開始的位置）。"""
        pos = None
        for when, p in self.moves:
            if when > t + 1e-9:
                break
            pos = p
        return pos if pos is not None else (0.5, 0.5)

    def ops(self, *names: str) -> list[dict]:
        return [e for _, e in self.air_events if e["op"] in names]

    def close(self) -> None:
        self.rt.shutdown()


def px(a: tuple[float, float], b: tuple[float, float], screen: tuple[int, int] = SCREEN) -> float:
    """兩個游標位置（主螢幕 0～1）差幾個像素。"""
    return math.hypot((a[0] - b[0]) * screen[0], (a[1] - b[1]) * screen[1])


# ---------------------------------------------------------------- 一個人指 N 個目標、點下去

def targets_take(who: Person, n: int, rng: random.Random, t0: float = 0.0) -> Take:
    """一個人點 ``n`` 下：每一下伸手到一個新的地方（minimum-jerk，0.25～0.6 秒）、停一下（0.25～0.6 秒）、捏一下（快快放開）。"""
    take = Take(who, t=t0)
    at = (rng.uniform(0.4, 0.6), rng.uniform(0.45, 0.65))
    take.enter(at)
    for _ in range(n):
        b = (min(0.75, max(0.25, at[0] + rng.uniform(-0.12, 0.12))), min(0.78, max(0.32, at[1] + rng.uniform(-0.1, 0.1))))
        take.reach(at, b, rng.uniform(0.25, 0.6))
        take.still(rng.uniform(0.25, 0.6), b)
        take.pinch(b, close=rng.uniform(0.06, 0.1), held=rng.uniform(0.06, 0.2), release=rng.uniform(0.06, 0.12),
                   drift=rng.uniform(0.0, 0.05))
        take.still(rng.uniform(0.35, 0.6), b)
        at = b
    return take.leave()


def click_offsets(rig: Rig, take: Take) -> list[float]:
    """每一下送出的左鍵在哪 vs. 手指開始靠近之前 100 ms 游標在哪（像素；研究 7.2 第 1 條）。沒送出的不算。"""
    downs = rig.downs("left")
    out = []
    for m in take.marks:
        if m["kind"] != "click":
            continue
        sent = [d for d in downs if m["start"] <= d[0] <= m["end"] + 0.4]
        if sent:
            out.append(px(sent[0][3], rig.cursor_at(m["start"] - 0.1)))
    return out


def measure(n_people: int = 10, clicks: int = 30, speed: str = "normal", seed: int = 0,
            everyday: float = 60.0) -> dict:
    """``n_people`` 個人各點 ``clicks`` 下＋日常動作 ``everyday`` 秒：成功率、點的偏移（p50／p95 像素）、誤點。"""
    from ..gestures.library import realistic
    from ..gestures.synthetic import library_frames

    offsets: list[float] = []
    sent = wanted = wrong = 0
    for who in people(n_people, seed):
        rig = Rig(f'speed = "{speed}"\n')
        try:
            take = targets_take(who, clicks, random.Random(who.seed))
            rig.feed(take.frames)
            got = click_offsets(rig, take)
            offsets += got
            sent += len(got)
            wanted += clicks
            wrong += len(rig.downs("right")) + len(rig.downs("middle"))
        finally:
            rig.close()
    false = 0
    minutes = 0.0
    if everyday > 0:
        for kind, frames in realistic.everyday_session(seconds_each=everyday / len(realistic.EVERYDAY), seed=seed + 7):
            rig = Rig(f'speed = "{speed}"\n')
            try:
                rig.feed(library_frames(frames))
                false += len(rig.downs())
                minutes += realistic.minutes(frames)
            finally:
                rig.close()
    offsets.sort()

    def pct(p: float) -> float:
        return offsets[min(len(offsets) - 1, max(0, math.ceil(p * len(offsets)) - 1))] if offsets else math.nan

    return {"speed": speed, "people": n_people, "clicks": wanted, "sent": sent, "wrong_button": wrong,
            "offset_p50_px": round(pct(0.5), 2), "offset_p95_px": round(pct(0.95), 2),
            "everyday_minutes": round(minutes, 1), "everyday_clicks": false}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m gesture_toy.lab.cursorlab",
                                 description="空中滑鼠的合成實驗室：每一組速度的成功率、點的偏移、誤點（合成的手，不是真鏡頭）")
    ap.add_argument("--people", type=int, default=10)
    ap.add_argument("--clicks", type=int, default=30)
    ap.add_argument("--everyday", type=float, default=60.0, help="日常動作幾秒（0＝不量）")
    ap.add_argument("--speed", action="append", choices=("slow", "normal", "fast", "small"))
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args(argv)
    os.environ.setdefault("GESTURE_TOY_HOME", tempfile.mkdtemp(prefix="cursorlab-"))
    rows = [measure(args.people, args.clicks, s, args.seed, args.everyday) for s in (args.speed or ["normal"])]
    head = ("速度", "人", "點", "送出", "錯鍵", "偏移 p50", "偏移 p95", "日常（分鐘）", "誤點")
    out = sys.stdout
    out.write(" | ".join(head) + "\n")
    for r in rows:
        out.write(" | ".join(str(r[k]) for k in ("speed", "people", "clicks", "sent", "wrong_button", "offset_p50_px",
                                                  "offset_p95_px", "everyday_minutes", "everyday_clicks")) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
