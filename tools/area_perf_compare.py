"""偵測範圍與效能：同一份輸入，跑過每一個 commit 自己的整條管線，比較「哪裡做得出手勢、每一格花多少」。

    python tools/area_perf_compare.py                                    # 只量這一份（目前的 checkout）
    python tools/area_perf_compare.py --repo /tmp/v030 --repo .          # 比較幾份 checkout（各用自己的 gesture_toy）
    python tools/area_perf_compare.py --repo /tmp/v030 --repo . --infer  # 再加上真的 MediaPipe（要鏡頭套件、模型在本機）
    python tools/area_perf_compare.py --quick                            # 小一點的格子（幾秒）
    python tools/area_perf_compare.py --repo A --repo B --md docs/perf/area-perf.md   # 表＋熱圖寫成 markdown

為什麼有這支（2026-12 擁有者在 Windows 上用真的鏡頭試 v0.4.0：「螢幕偵測的範圍越改越小，然後效能越改越差」）：
每加一條「手在不在、能不能接手」的規則，就有一塊畫面悄悄地不能用了；每加一個掛在每一格上的東西，就多花一點。
每一包的測試都只量自己，抓不到。這支用**同一份輸入**（這一份 checkout 的合成手產生、存成數字）
餵給每一份 checkout 自己的 ``Runtime._on_frame``（HandTracker → 手勢庫 → presence（有的話）→ 工具列／空中滑鼠 →
要不要執行），量出：

1. **有效範圍**：畫面上一格一格（位置 × 手的大小 × 左右手 × 鏡像開關）三件事做不做得出來——
   往上滑叫出啟動器（``motion.swipe_up``）、快速捏一下（工具列的「進入」）、空中滑鼠動得了游標；
   做不出來的那一格是哪一條規則擋的（presence 的邊緣帶、對位、碰臉、遠的手、在忙；navgate；手勢庫自己…）。
2. **每一格的 Python 花多少**：整格與每一段（偵測器、手勢庫、每一包的 on_frame／filter_samples、推給網頁的事件），
   與「每一格都在做、其實不必」的呼叫（游標位置、系統管理員的視窗、全螢幕…：每秒幾次）。
3. **比較像真人的往上滑**（``library/realistic.py``）走整個 runtime：第一次就成功的比例。
4. ``--infer``：真的 MediaPipe——每一份 checkout 自己的前處理＋推論（鏡頭真的給的 1280×720），有手／沒手各幾 ms、
   MediaPipe 真的拿到多大的畫面、壓力下的 fps、閒置後第一隻手多久被看到（pacer）、程式畫的手（不是照片）
   在每個位置、每個大小找不找得到、往邊上走多遠還追得到。

規矩：畫面只在記憶體裡（畫出來的手也是），不寫影像檔；``--image`` 只在記憶體裡讀一張照片（給開發的人自己比較，
不進版控）。熱圖是文字。數字與怎麼讀：docs/research.md「偵測範圍與效能不准退步」；守門的測試：tests/test_area_perf.py。
"""

from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

W, H = 1280, 720            # 鏡頭真的給的（自動 16:9）
ASPECT = W / H
SCENARIOS = ("swipe", "snap", "mouse")
SCENARIO_LABEL = {"swipe": "往上滑叫出啟動器", "snap": "快速捏一下（工具列：進入）", "mouse": "空中滑鼠動游標"}
# 手掌大小（手腕到中指根部，畫面高度的倍數）：筆電鏡頭、16:9、垂直視角約 43°
SIZES = {"far": 0.09,      # 往後靠、離鏡頭 1 公尺多
         "normal": 0.15,   # 一般坐姿（70～80 公分）
         "near": 0.22}     # 手往鏡頭伸（50 公分）
GAP = 2.5                   # 兩段之間沒有手的秒數（presence、手勢庫、工具列都忘掉上一段）


# ================================================================ 輸入（只在這一份 checkout 產生；存成數字給每一份用）

# tests/test_area_perf.py 守的那一份（小、決定性、幾秒）：鏡像開、遠＋一般的手、左右手、三種動作＋20 次真人的往上滑
GUARD_GRID = ([0.08, 0.3, 0.5, 0.7, 0.92], [0.15, 0.5, 0.85])


def grid(quick: bool, guard: bool = False) -> tuple[list[float], list[float]]:
    if guard:
        return GUARD_GRID
    if quick:
        return [0.05, 0.2, 0.35, 0.5, 0.65, 0.8, 0.95], [0.1, 0.3, 0.5, 0.7, 0.9]
    return [round(0.04 + 0.92 / 10 * i, 3) for i in range(11)], [round(0.08 + 0.84 / 6 * j, 3) for j in range(7)]


def _numbers(frames) -> list:
    """synth 的 Frame → 純數字：[(t, [(21 個 (x, y, z), "Left"/"Right", score), …]), …]。"""
    return [[round(f.t, 4), [([[round(x, 5), round(y, 5), round(z, 5)] for x, y, z in h.landmarks], h.handedness,
                               h.score) for h in f.hands]] for f in frames]


def clip(kind: str, at: tuple[float, float], size: float, hand: str, seed: int, *,
         hold: float = 0.8, other: tuple | None = None, before: tuple | None = None) -> list:
    """一段：手從畫面下面舉起來 → 停在 ``at`` → 做這一種動作 → 收尾。``other``＝另一隻手一直放在哪
    （位置、大小、手型）；``before``＝先在同一個地方以別的大小出現一下又離開（(大小, 離開幾秒)：往後靠之前的手）。"""
    from gesture_toy.gestures.library.synth import Script, Track, blend, still

    sc = Script(aspect=ASPECT, seed=seed, noise=0.01)
    x, y = at
    kw = dict(size=size, hand=hand)
    extra: tuple = ()
    if other is not None:
        o_at, o_size, o_pose = other
        extra = (still(o_pose, o_at, size=o_size, hand="Left" if hand == "Right" else "Right"),)
    sc.gone(0.3)
    if before is not None:
        b_size, away = before
        sc.add(1.2, still("open_palm", at, size=b_size, hand=hand), *extra)
        if extra:
            sc.add(away, *extra)
        else:
            sc.gone(away)
    rest_y = min(1.0 + 0.6 * size, y + 2.0 * size)
    pose_in = {"swipe": "open_palm", "snap": "relaxed", "mouse": "open_palm"}[kind]
    sc.add(0.4, Track(pose=lambda k: blend("relaxed", pose_in, min(1.0, 1.4 * k)),
                      pos=lambda k: (x, rest_y + (y - rest_y) * k), **kw), *extra)
    if kind == "swipe":
        sc.add(hold, still("open_palm", at, **kw), *extra)
        d = 1.8 * size
        sc.add(0.35, Track(pose="open_palm", pos=lambda k: (x, y - d * (k * k * (3 - 2 * k))), **kw), *extra)
        sc.add(0.5, still("relaxed", (x, y - d), **kw), *extra)
    elif kind == "snap":
        sc.add(hold, still("relaxed", at, **kw), *extra)
        sc.add(0.1, Track(pose=lambda k: blend("relaxed", "pinch", k), pos=lambda k: at, **kw), *extra)
        sc.add(0.15, still("pinch", at, **kw), *extra)
        sc.add(0.1, Track(pose=lambda k: blend("pinch", "relaxed", k), pos=lambda k: at, **kw), *extra)
        sc.add(0.5, still("relaxed", at, **kw), *extra)
    else:  # mouse：張開的手（食指尖帶游標；比「食指」時收起來的拇指常常碰到中指＝右鍵）、繞一個小圈（半個手掌）
        sc.add(hold, still("open_palm", at, **kw), *extra)
        r = 0.5 * size
        sc.add(1.0, Track(pose="open_palm", pos=lambda k: (x + r * math.sin(2 * math.pi * k) / ASPECT,
                                                         y - r * (1 - math.cos(2 * math.pi * k))), **kw), *extra)
    sc.gone(0.3)
    return _numbers(sc.build())


def build_inputs(quick: bool = False, guard: bool = False) -> dict:
    """全部的輸入（純數字）。同一份給每一個 commit。``guard``＝測試守的那一份（:data:`GUARD_GRID`）。"""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from gesture_toy.gestures.library import realistic

    xs, ys = grid(quick, guard)
    sizes = {k: SIZES[k] for k in ("far", "normal")} if quick or guard else SIZES
    area = []
    i = 0
    for kind in SCENARIOS:
        for sname, size in sizes.items():
            for hand in ("Right", "Left"):
                for y in ys:
                    for x in xs:
                        i += 1
                        area.append({"kind": kind, "x": x, "y": y, "size": sname, "hand": hand,
                                     "frames": clip(kind, (x, y), size, hand, seed=i)})
    # 情況：另一隻手靠近鏡頭放著（鍵盤上、桌上）、往後靠（剛剛手很大、離開一下、回來變小）、只停一下就做
    cond = []
    n = SIZES["normal"]
    for kind in SCENARIOS if not guard else ():
        for j, at in enumerate(((0.35, 0.5), (0.5, 0.62), (0.65, 0.42))):
            for name, kw in (("alone", {}),
                             ("other_hand_near_camera", {"other": ((0.2, 0.88), 1.8 * n, "relaxed")}),
                             ("lean_back", {"before": (0.21, 0.5)}),
                             ("quick_hold", {"hold": 0.45})):
                size = 0.11 if name == "lean_back" else n
                cond.append({"kind": kind, "cond": name, "x": at[0], "y": at[1], "hand": "Right",
                             "frames": clip(kind, at, size, "Right", seed=900 + len(cond), **kw)})
    real = [{"hand": s.hand, "aspect": frames[0].aspect if frames else 4 / 3, "frames": _numbers(frames)}
            for s, frames in realistic.swipe_set("up", 20 if guard else 30 if quick else 60, seed=0)]
    return {"area": area, "cond": cond, "realistic": real, "quick": quick, "guard": guard,
            "mirrors": [True] if guard else [True, False]}


# ================================================================ worker：在一份 checkout 裡跑（sys.path 第一個是那一份）

PRESENCE_CODES = {"face", "hand_size", "unsure", "keyboard", "far_hand", "talk"}
SYSTEM_CODES = {"game", "elevated", "session", "secure"}


def _result(hands: list, w: int, h: int, mirror: bool):
    """純數字的手 → 這一份 checkout 的 ``camera.hands_from_result``（跟鏡頭同一條路）。"""
    from types import SimpleNamespace

    from gesture_toy.gestures import camera

    hs = []
    for pts, label, score in hands:
        if not mirror:  # 鏡像關：鏡頭看到的是沒翻的畫面（x 左右相反，MediaPipe 說的左右手也相反）
            pts = [(1.0 - x, y, z) for x, y, z in pts]
            label = "Left" if label == "Right" else "Right"
        hs.append(([SimpleNamespace(x=x, y=y, z=z) for x, y, z in pts], label, score))
    res = SimpleNamespace(hand_landmarks=[p for p, _, _ in hs],
                          handedness=[[SimpleNamespace(category_name=lab, score=s)] for _, lab, s in hs])
    return camera.hands_from_result(res, w, h, mirror)


class _Probe:
    """一個 Runtime（這一份 checkout 的預設設定，沒有校正）＋量測用的掛鉤（只包一層、不改行為）。"""

    def __init__(self, repo: Path, kind: str, mirror: bool, home: Path) -> None:
        from dataclasses import replace

        from gesture_toy import config as configmod
        from gesture_toy.platform import DryRunPlatform
        from gesture_toy.runtime import Runtime

        cfg = configmod.load(repo / "config" / "actions.example.toml")
        cfg = replace(cfg, camera=replace(cfg.camera, mirror=mirror))
        if kind == "mouse":
            cfg = replace(cfg, air_mouse=replace(cfg.air_mouse, enabled=True))
        self.platform = DryRunPlatform()
        self.rt = rt = Runtime(cfg, self.platform, token="probe", port=0, home=home, gestures_dir=home / "g")
        self.kind, self.mirror = kind, mirror
        self.events: list[dict] = []
        rt.hub.publish = self.events.append
        rt.executor.submit = lambda *a, **k: None   # 不真的執行動作（叫出啟動器會改 ui 的狀態）
        rt.camera_state = {"state": "watching", "message": ""}
        # 啟動器：快速捏一下要它展開（選球）；其他收著（空中滑鼠：S-A 之後「啟動器收起＝手是游標」）
        rt.ui_visible = kind == "snap"
        if kind == "mouse":
            rt.air.start()
        self.moves: list[tuple[float, float]] = []
        mouse = getattr(rt.air, "mouse", None)
        if mouse is not None:
            orig = mouse.move

            def move(u, v, _orig=orig):
                self.moves.append((u, v))
                return _orig(u, v)
            mouse.move = move
        self.interrupts: list[str] = []
        orig_int = rt.engine.interrupt

        def interrupt(hand, t, _orig=orig_int):
            self.interrupts.append(hand)
            return _orig(hand, t)
        rt.engine.interrupt = interrupt
        self.lib: list[tuple[str, str, str, str]] = []  # (name, phase, hand, reason)
        orig_upd = rt.engine.update

        def update(frame, _orig=orig_upd):
            evs = _orig(frame)
            for e in evs:
                self.lib.append((e.name, e.phase, e.hand, str((e.data or {}).get("reason", ""))))
            return evs
        rt.engine.update = update
        self.presence = None
        self.stripped: list[str] = []   # presence 把這一格的手（或手的捏）拿掉的原因
        ext = getattr(rt, "ext", None)
        if ext is not None and "presence" in ext:
            pe = ext["presence"]
            self.presence = pe.core
            orig_filter = pe.filter_samples

            def filt(t, samples, _orig=orig_filter):
                out = _orig(t, samples)
                for h, smp in samples.items():
                    got = out.get(h)
                    if got is None or (smp.pinching and not got.pinching) or getattr(got, "paused", ""):
                        self.stripped.append(self._why(h))
                    else:
                        self.stripped.append("")  # 這一格照原樣給了：擋住的不是 presence
                return out
            pe.filter_samples = filt  # 實例上的屬性：Registry.pipe 用 getattr 拿，拿到的是這個
        self.gate_spoiled: list[str] = []

    def _why(self, h: str) -> str:
        from gesture_toy.gestures import presence as pm

        p = self.presence
        if self.kind == "mouse":
            if p.owner is None:
                return "presence:no owner"
            h = p.owner
        tr = p.tracks.get(h)
        if tr is None:
            return "presence:no track"
        if tr.blocked:
            return f"presence:{tr.blocked}"
        if tr.occupied:
            return f"presence:busy({tr.occupied})"
        if tr.phase == "settling":
            if pm.edge_distance((tr.norm,)) < getattr(pm, "EDGE_WARN", 0.0):
                return "presence:settle (edge band)"
            return "presence:settle"
        if tr.need_release:
            return "presence:need_release"
        if getattr(p, "yielded", False):
            return "presence:yield"
        return f"presence:{tr.phase}"

    def feed(self, t: float, hands: list, w: int = W, h: int = H) -> None:
        self.rt._on_frame(t, _result(hands, w, h, self.mirror))
        spoiled = getattr(getattr(self.rt, "pinch_gate", None), "spoiled_now", None) or {}
        for _hand, why in spoiled.items():
            self.gate_spoiled.append(f"navgate:{why}")

    def mark(self) -> tuple[int, ...]:
        return (len(self.events), len(self.moves), len(self.interrupts), len(self.lib), len(self.stripped),
                len(self.gate_spoiled))

    def judge(self, m: tuple, hand: str) -> tuple[bool, str]:
        """這一段做得出來嗎；做不出來的話，擋住的是誰。"""
        ev = self.events[m[0]:]
        lib = self.lib[m[3]:]
        stripped = self.stripped[m[4]:]
        spoiled = self.gate_spoiled[m[5]:]
        if self.kind == "swipe":
            g = [e for e in ev if e.get("type") == "gesture" and e.get("gesture") == "motion.swipe_up"]
            if any(e.get("action") and not e.get("suppressed") for e in g):
                return True, ""
            if g:
                code = g[0].get("suppressed") or "unbound"
                src = "presence" if code in PRESENCE_CODES else "system" if code in SYSTEM_CODES else "runtime"
                return False, f"{src}:{code}"
            if self.interrupts[m[2]:]:
                return False, "presence:drop arming"
            other = [e.get("gesture") for e in ev if e.get("type") == "gesture"]
            if other:
                return False, f"engine:fired {other[0]}"
            armed = [x for x in lib if x[0] == "clutch" and x[1] in ("hold", "fire")]
            ends = [x[3] for x in lib if x[0] == "clutch" and x[1] == "end" and x[3]]
            if armed:
                return False, "engine:armed, no stroke" + (f" ({ends[0]})" if ends else "")
            return False, "engine:never armed"
        if self.kind == "snap":
            nav = [e for e in ev if e.get("type") == "nav"]
            if any(e.get("op") == "activate" for e in nav):
                return True, ""
            if any(stripped):
                return False, Counter(w for w in stripped if w).most_common(1)[0][0]
            if spoiled:
                return False, spoiled[0]
            ends = [e.get("reason") or (e.get("data") or {}).get("reason") for e in nav if e.get("op") == "end"]
            if ends:
                return False, f"navigator:end({ends[0]})"
            pinched = [e for e in ev if e.get("type") == "pinch" and e.get("down")]
            return False, "navigator:no session" if pinched else "tracker:no pinch"
        moves = self.moves[m[1]:]
        if len(moves) >= 2 and max(math.hypot(a[0] - moves[0][0], a[1] - moves[0][1]) for a in moves) > 0.002:
            return True, ""
        if stripped and Counter(stripped).most_common(1)[0][0]:  # 大部分的格子 presence 都沒給
            return False, Counter(stripped).most_common(1)[0][0]
        air = self.rt.air
        return False, f"air_mouse:{getattr(air, 'hint', '') or getattr(air, 'status', '?')}"

    def close(self) -> None:
        try:
            self.rt.shutdown()
        except Exception:  # noqa: BLE001
            pass


def _play(repo: Path, kind: str, mirror: bool, items: list, home: Path) -> list:
    """一串段落跑過同一個 Runtime：段與段之間 GAP 秒沒有手。"""
    probe = _Probe(repo, kind, mirror, home)
    res = []
    t_off = 100.0
    try:
        for c in items:
            m = probe.mark()
            frames = c["frames"]
            t0 = frames[0][0]
            seen = False
            for t, hands in frames:
                probe.feed(t_off + t - t0, hands)
                seen = seen or bool(probe.rt.detector.last)
            ok, why = probe.judge(m, c["hand"])
            res.append({"kind": kind, "x": c["x"], "y": c["y"], "size": c.get("size", "normal"), "hand": c["hand"],
                        "mirror": mirror, "tracked": seen, "ok": ok, "why": why, "cond": c.get("cond", "")})
            t_end = t_off + frames[-1][0] - t0
            for k in range(int(GAP * 30)):
                probe.feed(t_end + (k + 1) / 30, [])
            t_off = t_end + GAP + 1.0
    finally:
        probe.close()
    return res


def run_area(repo: Path, data: dict, home: Path) -> dict:
    out: dict = {"cells": [], "cond": []}
    for kind in SCENARIOS:
        items = [c for c in data["area"] if c["kind"] == kind]
        for mirror in data.get("mirrors", (True, False)):
            out["cells"] += _play(repo, kind, mirror, items, home)
        cond = [c for c in data["cond"] if c["kind"] == kind]
        if cond:
            out["cond"] += _play(repo, kind, True, cond, home)
    return out


def run_realistic(repo: Path, data: dict, home: Path) -> dict:
    """比較像真人的往上滑（含鏡頭模型，4:3），走整個 runtime：只觸發一次、是叫出啟動器、沒被擋＝第一次就成功。"""
    probe = _Probe(repo, "swipe", True, home)
    ok = 0
    why: Counter = Counter()
    t_off = 100.0
    try:
        for c in data["realistic"]:
            m = probe.mark()
            frames = c["frames"]
            t0 = frames[0][0]
            for t, hands in frames:
                probe.feed(t_off + t - t0, hands, 640, 480)
            g = [e for e in probe.events[m[0]:] if e.get("type") == "gesture"]
            good = [e for e in g if e.get("gesture") == "motion.swipe_up" and e.get("action") and not e.get("suppressed")]
            if len(good) == 1 and len(g) == 1:
                ok += 1
            else:
                _, w = probe.judge(m, c["hand"])
                why[w or ("extra:" + ",".join(str(e.get("gesture")) for e in g))] += 1
            t_end = t_off + frames[-1][0] - t0
            for k in range(int(GAP * 30)):
                probe.feed(t_end + (k + 1) / 30, [], 640, 480)
            t_off = t_end + GAP + 1.0
    finally:
        probe.close()
    n = len(data["realistic"])
    return {"n": n, "ok": ok, "rate": round(ok / n, 3) if n else 0.0, "why": dict(why)}


# ---------------------------------------------------------------- 每一格的 Python 花多少

def _timer(store: dict, key: str, fn):
    clock = time.perf_counter

    def wrapped(*a, **k):
        t0 = clock()
        try:
            return fn(*a, **k)
        finally:
            store[key].append((clock() - t0) * 1000)
    return wrapped


PLATFORM_PROBES = ("cursor_pos", "elevated_at", "fullscreen_state", "secure_desktop", "last_foreground",
                   "primary_screen", "has_window", "is_window_foreground", "window_rect")


def run_cost(repo: Path, data: dict, home: Path) -> dict:
    """同一串畫面（三種動作的段落、段落之間 1 秒沒有手）跑過預設的 runtime（空中滑鼠關、啟動器收著），
    再跑空中滑鼠開著、啟動器開著各一次：每一格的總時間、每一段、每秒呼叫幾次平台、推幾個事件。
    hub 跟真的 app 一樣綁在一個 asyncio loop 上（網頁沒連上）。"""
    import asyncio

    from gesture_toy.events import EventHub

    items = [c for c in data["area"] if c["size"] == "normal" and c["hand"] == "Right"]
    items = items[::max(1, len(items) // 45)]
    out = {}
    for mode, kind in (("default", "swipe"), ("air_mouse", "mouse"), ("launcher_open", "snap")):
        probe = _Probe(repo, kind, True, home)
        rt = probe.rt
        loop = asyncio.new_event_loop()
        th = threading.Thread(target=loop.run_forever, daemon=True)
        th.start()
        rt.hub.publish = EventHub.publish.__get__(rt.hub)
        rt.hub.bind(loop)
        stages: dict = defaultdict(list)
        rt.detector.update = _timer(stages, "detector", rt.detector.update)
        rt.engine.update = _timer(stages, "engine", rt.engine.update)
        rt._hands_ui = _timer(stages, "hands_ui", rt._hands_ui)
        ext = getattr(rt, "ext", None)
        if ext is not None:
            for hook in ("on_frame", "filter_samples"):
                for e in ext._has.get(hook, ()):
                    setattr(e, hook, _timer(stages, f"{e.name}.{hook}", getattr(e, hook)))
        calls: Counter = Counter()
        for name in PLATFORM_PROBES:
            fn = getattr(probe.platform, name, None)
            if fn is not None:
                def counted(*a, _fn=fn, _n=name, **k):
                    calls[_n] += 1
                    return _fn(*a, **k)
                setattr(probe.platform, name, counted)
        mouse = getattr(rt.air, "mouse", None)
        if mouse is not None and hasattr(mouse, "position"):
            pos = mouse.position

            def position(_p=pos):
                calls["mouse.position"] += 1
                return _p()
            mouse.position = position
        pub: Counter = Counter()
        timed_pub = _timer(stages, "publish", rt.hub.publish)

        def counting(ev, _p=timed_pub):
            pub[ev.get("type", "?")] += 1
            return _p(ev)
        rt.hub.publish = counting
        total: list[float] = []
        hands_ms: list[float] = []
        empty_ms: list[float] = []
        t_off = 100.0
        n_frames = 0
        clock = time.perf_counter
        for c in items:
            frames = c["frames"]
            t0 = frames[0][0]
            for t, hands in frames + [[frames[-1][0] + (k + 1) / 30, []] for k in range(30)]:
                hs = _result(hands, W, H, True)
                a = clock()
                rt._on_frame(t_off + t - t0, hs)
                ms = (clock() - a) * 1000
                total.append(ms)
                (hands_ms if hs else empty_ms).append(ms)
                n_frames += 1
            t_off += frames[-1][0] - t0 + 2.0
        seconds = n_frames / 30.0
        loop.call_soon_threadsafe(loop.stop)
        th.join(timeout=2)
        probe.close()
        out[mode] = {
            "frames": n_frames, "seconds": round(seconds, 1),
            "total": _summ(total), "hands": _summ(hands_ms), "empty": _summ(empty_ms),
            "stages": {k: {"per_frame": round(sum(v) / n_frames, 4), "calls_per_frame": round(len(v) / n_frames, 2)}
                       for k, v in sorted(stages.items())},
            "calls_per_second": {k: round(v / seconds, 2) for k, v in sorted(calls.items())},
            "events_per_second": {k: round(v / seconds, 2) for k, v in sorted(pub.items())},
        }
    return out


def _summ(xs: list[float]) -> dict:
    if not xs:
        return {"n": 0}
    v = sorted(xs)
    n = len(v)
    return {"n": n, "avg": round(sum(v) / n, 4), "p50": round(v[n // 2], 4),
            "p95": round(v[min(n - 1, int(math.ceil(0.95 * n)) - 1)], 4), "max": round(v[-1], 4)}


# ---------------------------------------------------------------- 真的 MediaPipe（--infer）

FINGERS_DRAW = ((1, 2, 3, 4), (5, 6, 7, 8), (9, 10, 11, 12), (13, 14, 15, 16), (17, 18, 19, 20))
FINGER_WIDTH = (1.0, 0.9, 0.95, 0.9, 0.75)


def render_hand(center: tuple[float, float], size: float, *, pose: str = "open_palm", hand: str = "Right",
                width: int = W, height: int = H):
    """程式畫的一隻手（BGR，``numpy``）：手掌、五根手指、前臂，在漸層的背景上。不是照片：MediaPipe 看得到它
    （手掌 ≥ 畫面高度的 0.07 左右），拿來量「這個位置、這個大小找不找得到手」。只在記憶體裡。
    手的形狀用這一份 checkout 的 ``library.synth.make_hand``（tests/test_area_perf.py 也用它）。"""
    import cv2
    import numpy as np

    from gesture_toy.gestures.library.synth import make_hand

    h = make_hand(pose, center=center, size=size, aspect=width / height, hand=hand)
    img = np.empty((height, width, 3), np.uint8)
    img[:] = np.linspace(50, 110, height, dtype=np.uint8)[:, None, None]
    P = np.array([(x * width, y * height) for x, y, _ in h.landmarks])
    px = size * height
    skin = np.array((115, 145, 200), float)
    dark = skin * 0.7
    palm = np.array([P[i] for i in (0, 1, 5, 9, 13, 17)], np.float32)
    cv2.fillPoly(img, [cv2.convexHull(palm.astype(np.int32))], tuple(skin.tolist()), cv2.LINE_AA)
    w0 = P[0]
    d = P[0] - P[9]
    d = d / (np.linalg.norm(d) + 1e-6)
    perp = np.array([-d[1], d[0]])
    arm = np.array([w0 + perp * px * 0.45, w0 - perp * px * 0.45, w0 - perp * px * 0.5 + d * px * 1.6,
                    w0 + perp * px * 0.5 + d * px * 1.6], np.int32)
    cv2.fillPoly(img, [arm], tuple((skin * 0.95).tolist()), cv2.LINE_AA)
    for f, wd in zip(FINGERS_DRAW, FINGER_WIDTH):
        for j in range(3):
            a, b = tuple(int(v) for v in P[f[j]]), tuple(int(v) for v in P[f[j + 1]])
            t = int(max(2, px * 0.20 * wd * (1 - 0.12 * j)))
            cv2.line(img, a, b, tuple(dark.tolist()), t + 2, cv2.LINE_AA)
            cv2.line(img, a, b, tuple(skin.tolist()), t, cv2.LINE_AA)
        cv2.circle(img, tuple(int(v) for v in P[f[3]]), int(max(1, px * 0.09 * wd)), tuple(skin.tolist()), -1,
                   cv2.LINE_AA)
    return cv2.GaussianBlur(img, (5, 5), 0)


def paste_photo(photo, center: tuple[float, float], size: float, width: int = W, height: int = H):
    """``--image`` 的照片（一隻手）縮到大約「手掌 ≈ size」貼在 ``center``。只在記憶體裡。"""
    import cv2
    import numpy as np

    img = np.empty((height, width, 3), np.uint8)
    img[:] = np.linspace(40, 90, height, dtype=np.uint8)[:, None, None]
    ph = int(size * height * 2.6)
    pw = max(2, int(photo.shape[1] * ph / photo.shape[0]))
    small = cv2.resize(photo, (pw, ph), interpolation=cv2.INTER_AREA)
    x0, y0 = int(center[0] * width - pw / 2), int(center[1] * height - ph * 0.45)
    xa, ya, xb, yb = max(0, x0), max(0, y0), min(width, x0 + pw), min(height, y0 + ph)
    if xb > xa and yb > ya:
        img[ya:yb, xa:xb] = small[ya - y0:yb - y0, xa - x0:xb - x0]
    return img


class _Sink:
    def __init__(self, rt=None) -> None:
        self.rt = rt
        self.frames: list = []

    def on_frame(self, t, hands) -> None:
        self.frames.append((t, hands))
        if self.rt is not None:
            self.rt._on_frame(t, hands)

    def on_status(self, state, message="") -> None:
        pass


def _camera_settings(repo: Path):
    from gesture_toy import config as configmod

    return configmod.load(repo / "config" / "actions.example.toml").camera


def _processor(repo: Path, model: Path, sink, s=None, perf=None):
    """這一份 checkout 的 ``CameraWorker._processor``（不打開鏡頭）＋真的 MediaPipe：每一格真的做的事。"""
    import cv2

    from gesture_toy.gestures import camera

    s = s or _camera_settings(repo)
    w = camera.CameraWorker(s, model.parent, sink, perf=perf, cv2=cv2)
    hands = camera._MediaPipeHands(model, s)
    return w._processor(hands), hands


def run_infer(repo: Path, model: Path, photo_path: str | None, quick: bool) -> dict:
    import cv2
    import numpy as np

    from gesture_toy.gestures import camera

    out: dict = {}
    s = _camera_settings(repo)
    out["landmarker"] = camera.landmarker_options(s)
    out["requested"] = list(camera.AUTO_MODES[0]) if camera.wanted_size(s) is None else [s.width, s.height]
    sink = _Sink()
    process, hands = _processor(repo, model, sink, s)
    sizes = []
    orig_detect = hands.detect

    def spy(rgb, ts):
        sizes.append(tuple(rgb.shape[:2]))
        return orig_detect(rgb, ts)
    hands.detect = spy
    clock = time.perf_counter
    moving = [render_hand((0.3 + 0.4 * i / 60, 0.55), 0.15) for i in range(60)]
    empty = render_hand((5.0, 5.0), 0.15)   # 手在畫面外：只有背景
    t = 0.0
    for img in moving[:5]:
        t += 1 / 30
        process(img, t)
    for label, imgs in (("hand", moving), ("empty", [empty] * 60)):
        ms = []
        for img in imgs:
            t += 1 / 30
            a = clock()
            process(img, t)
            ms.append((clock() - a) * 1000)
        out[f"process_{label}"] = _summ(ms[5:])
        found = [len(hs) for _, hs in sink.frames[-len(imgs):]]
        out[f"found_{label}"] = round(sum(found) / len(found), 2)
    hands.detect = orig_detect
    out["mediapipe_input"] = [sizes[0][1], sizes[0][0]] if sizes else None
    hands.close()
    # 找不找得到手：每個位置、每個大小，從頭找（新的 MediaPipe，三格）
    xs = [0.03, 0.1, 0.25, 0.5, 0.75, 0.9, 0.97]
    ys = [0.06, 0.2, 0.5, 0.8, 0.94]
    sizes_try = (0.06, 0.075, 0.09, 0.15, 0.22)
    if quick:
        xs, ys, sizes_try = [0.04, 0.5, 0.96], [0.08, 0.5, 0.92], (0.075, 0.15)
    det = {}
    for size in sizes_try:
        hit, rows = 0, []
        for y in ys:
            row = ""
            for x in xs:
                sk = _Sink()
                pr, hh = _processor(repo, model, sk, s)
                img = render_hand((x, y), size)
                for k in range(3):
                    pr(img, 1.0 + k / 30)
                hh.close()
                ok = bool(sk.frames[-1][1])
                hit += ok
                row += "█" if ok else "·"
            rows.append(row)
        det[str(size)] = {"hit": hit, "of": len(xs) * len(ys), "map": rows}
    out["detect"] = det
    # 追得多遠：從中間慢慢往四個邊走（追蹤中），最後一個還追得到的手掌中心離那個邊多遠（越小越好）
    reach = {}
    for name, (dx, dy) in {"left": (-1, 0), "right": (1, 0), "top": (0, -1), "bottom": (0, 1)}.items():
        sk = _Sink()
        pr, hh = _processor(repo, model, sk, s)
        last = None
        for k in range(60):
            f = k / 59
            pr(render_hand((0.5 + dx * f * 0.56, 0.55 + dy * f * 0.52), 0.15), (k + 1) / 30)
            if sk.frames[-1][1]:
                hf = sk.frames[-1][1][0]
                pc = hf.palm_center
                last = (pc[0] / hf.aspect, pc[1])
        hh.close()
        if last is not None and s.mirror:  # 鏡像：畫面上往左走的手，在翻過的座標裡往右
            last = (1.0 - last[0], last[1])
        reach[name] = None if last is None else round(
            {"left": last[0], "right": 1 - last[0], "top": last[1], "bottom": 1 - last[1]}[name], 3)
    out["edge_reach"] = reach
    if photo_path:
        photo = cv2.imdecode(np.frombuffer(Path(photo_path).read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        hit = n = 0
        for size in (0.09, 0.15):
            for y in ys:
                for x in xs:
                    sk = _Sink()
                    pr, hh = _processor(repo, model, sk, s)
                    img = paste_photo(photo, (x, y), size)
                    for k in range(3):
                        pr(img, 1.0 + k / 30)
                    hh.close()
                    hit += bool(sk.frames[-1][1])
                    n += 1
        out["photo_detect"] = {"hit": hit, "of": n}
    out["live"] = _live(repo, model, s, load=0)
    out["live_load"] = _live(repo, model, s, load=2)
    return out


def _burn(seconds: float) -> None:
    """另一個行程裡空轉（像網頁、別的程式在用 CPU；不搶這個行程的 GIL）。"""
    end = time.monotonic() + seconds
    x = 0
    while time.monotonic() < end:
        x = (x * 31 + 7) % 1000003


def _live(repo: Path, model: Path, s, load: int = 0) -> dict:
    """整條管線：假鏡頭 30 fps 送畫面，推論照這一份的 capture（只拿最新的、閒置降速），sink 是真的 Runtime；
    ``load`` 個忙碌的行程（像網頁、別的程式）。閒置 4 秒之後手出現：多久第一次被看到、多久回到每一格都做、處理幾 fps。"""
    import multiprocessing as mpc

    from gesture_toy import config as configmod
    from gesture_toy.gestures import capture
    from gesture_toy.perf import PerfMonitor
    from gesture_toy.platform import DryRunPlatform
    from gesture_toy.runtime import Runtime

    with tempfile.TemporaryDirectory() as home:
        cfg = configmod.load(repo / "config" / "actions.example.toml")
        rt = Runtime(cfg, DryRunPlatform(), token="live", port=0, home=Path(home), gestures_dir=Path(home) / "g")
        rt.executor.submit = lambda *a, **k: None
        perf = PerfMonitor()
        sink = _Sink(rt)
        process, hands = _processor(repo, model, sink, s, perf=perf)
        slot = capture.FrameSlot()
        from gesture_toy.gestures import camera

        kw = {"wake": camera.Stir()} if hasattr(camera, "Stir") else {}  # 跟這一份的 CameraWorker._watch 一樣
        proc = capture.Processor(slot, process, pacer=capture.Pacer(needed=rt.hands_needed), perf=perf, **kw)
        hand_imgs = [render_hand((0.5 + 0.2 * math.sin(i / 10), 0.55), 0.15) for i in range(60)]
        empty = render_hand((5.0, 5.0), 0.15)
        burners = [mpc.get_context("spawn").Process(target=_burn, args=(11.0,), daemon=True) for _ in range(load)]
        for b in burners:
            b.start()
        proc.start()
        t0 = time.monotonic()
        hand_from, end = 4.0, 9.0
        first_seen = active_at = None
        i = 0
        while True:
            now = time.monotonic() - t0
            if now > end:
                break
            slot.put(hand_imgs[i % 60] if now >= hand_from else empty, time.monotonic())
            i += 1
            if now >= hand_from:
                if first_seen is None and any(hs and ft - t0 >= hand_from for ft, hs in sink.frames[-3:]):
                    first_seen = now - hand_from
                if active_at is None and proc.mode == "active":
                    active_at = now - hand_from
            time.sleep(max(0.0, i / 30.0 - (time.monotonic() - t0)))
        proc.stop()
        proc.join(timeout=3)
        for b in burners:
            b.terminate()
        hands.close()
        rt.shutdown()
        done = [f for f in sink.frames if f[0] - t0 >= hand_from]
        summary = perf.snapshot()
        return {"first_hand_seen_s": None if first_seen is None else round(first_seen, 3),
                "active_after_s": None if active_at is None else round(active_at, 3),
                "fps_with_hand": round(len(done) / (end - hand_from), 1),
                "ms": (summary or {}).get("ms")}


# ================================================================ 主程式：產生輸入、叫每一份 checkout 的 worker、比較

def _git_head(repo: Path) -> str:
    """``abc1234``；工作目錄有沒提交的改動（gesture_toy/）就加一個 ``+``。"""
    try:
        head = subprocess.run(["git", "-C", str(repo), "rev-parse", "--short", "HEAD"], capture_output=True,
                              text=True, encoding="utf-8", check=True).stdout.strip()
        dirty = subprocess.run(["git", "-C", str(repo), "status", "--porcelain", "--", "gesture_toy"],
                               capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()
        return head + ("+" if dirty else "")
    except (OSError, subprocess.CalledProcessError):
        return "?"


def measure(repo: Path, data: dict, *, parts=("area", "realistic", "cost"), infer: bool = False,
            model: Path | None = None, image: str | None = None) -> dict:
    """這個行程裡量一份（``repo`` 一定要是 sys.path 上的那一份 gesture_toy）。"""
    before = os.environ.get("GESTURE_TOY_HOME")
    with tempfile.TemporaryDirectory() as home:
        os.environ["GESTURE_TOY_HOME"] = home
        try:
            h = Path(home)
            res = {"repo": str(repo), "head": _git_head(repo)}
            if "area" in parts:
                res["area"] = run_area(repo, data, h)
            if "realistic" in parts:
                res["realistic"] = run_realistic(repo, data, h)
            if "cost" in parts:
                res["cost"] = run_cost(repo, data, h)
            if infer and model is not None:
                res["infer"] = run_infer(repo, model, image, data.get("quick", False))
            return res
        finally:
            if before is None:
                os.environ.pop("GESTURE_TOY_HOME", None)
            else:
                os.environ["GESTURE_TOY_HOME"] = before


def _worker_main(argv: list[str]) -> int:
    repo, inp, outp = Path(argv[0]).resolve(), Path(argv[1]), Path(argv[2])
    opts = json.loads(argv[3]) if len(argv) > 3 else {}
    sys.path.insert(0, str(repo))
    import logging

    import gesture_toy

    if Path(gesture_toy.__file__).resolve().parent != repo / "gesture_toy":
        raise SystemExit(f"gesture_toy 是從 {gesture_toy.__file__} 載入的，不是 {repo}")
    logging.disable(logging.WARNING)
    data = json.loads(inp.read_text(encoding="utf-8"))
    parts = ("area", "realistic") if data.get("guard") else ("area", "realistic", "cost")
    res = measure(repo, data, parts=parts, infer=opts.get("infer", False),
                  model=Path(opts["model"]) if opts.get("model") else None, image=opts.get("image"))
    outp.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    return 0


def run_repo(repo: Path, inputs: Path, opts: dict) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "out.json"
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        env.pop("PYTHONPATH", None)
        subprocess.run([sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "--worker", str(repo),
                        str(inputs), str(out), json.dumps(opts)], check=True, env=env, cwd=str(repo))
        return json.loads(out.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- 報告

def area_summary(res: dict) -> dict:
    """每一種動作：做得出來的格子比例（全部＝位置 × 大小 × 手 × 鏡像）、各個大小、擋住的原因。"""
    out = {}
    for kind in SCENARIOS:
        cs = [c for c in res["area"]["cells"] if c["kind"] == kind]
        if not cs:
            continue
        by_size = {}
        for sname in SIZES:
            ss = [c for c in cs if c["size"] == sname]
            if ss:
                by_size[sname] = round(sum(c["ok"] for c in ss) / len(ss), 3)
        out[kind] = {"ok": round(sum(c["ok"] for c in cs) / len(cs), 3), "n": len(cs),
                     "tracked": round(sum(c["tracked"] for c in cs) / len(cs), 3), "by_size": by_size,
                     "why": dict(Counter(c["why"] for c in cs if not c["ok"]).most_common())}
    return out


def heatmap(res: dict, kind: str, size: str = "normal") -> list[str]:
    """一種動作的熱圖（文字）：每一格＝那個位置做得出來的比例（左右手 × 鏡像）。"""
    cells = [c for c in res["area"]["cells"] if c["kind"] == kind and c["size"] == size]
    xs = sorted({c["x"] for c in cells})
    rows = []
    for y in sorted({c["y"] for c in cells}):
        line = ""
        for x in xs:
            cs = [c for c in cells if c["x"] == x and c["y"] == y]
            k = sum(c["ok"] for c in cs) / len(cs) if cs else 0
            line += "█" if k >= 0.999 else "▓" if k >= 0.6 else "░" if k > 0 else "·"
        rows.append(f"y={y:.2f} {line}")
    return rows


def render_report(results: list[dict]) -> str:
    out: list[str] = []
    say = out.append
    names = [r["head"] for r in results]
    sums = [area_summary(r) for r in results]
    say("## 有效範圍（做得出來的格子 ÷ 全部；位置 × 手的大小 × 左右手 × 鏡像開關；預設設定、沒有校正）\n")
    say("| 動作 | " + " | ".join(names) + " |")
    say("|---|" + "---|" * len(names))
    for kind in SCENARIOS:
        cells = []
        for s in sums:
            if kind not in s:
                cells.append("—")
                continue
            b = s[kind]["by_size"]
            cells.append(f"{s[kind]['ok']:.0%}（" + "／".join(f"{k} {v:.0%}" for k, v in b.items()) + "）")
        say(f"| {SCENARIO_LABEL[kind]} | " + " | ".join(cells) + " |")
    say("\n## 擋住的原因（做不出來的格子數）\n")
    for kind in SCENARIOS:
        reasons = sorted({w for s in sums for w in s.get(kind, {}).get("why", {})})
        say(f"**{SCENARIO_LABEL[kind]}**" + ("：全部做得出來\n" if not reasons else "\n"))
        if not reasons:
            continue
        say("| 原因 | " + " | ".join(names) + " |")
        say("|---|" + "---|" * len(names))
        for w in reasons:
            say(f"| {w} | " + " | ".join(str(s.get(kind, {}).get("why", {}).get(w, 0)) for s in sums) + " |")
        say("")
    say("## 情況（三個位置）\n")
    conds = sorted({c["cond"] for r in results for c in r["area"]["cond"]})
    say("| 情況 | 動作 | " + " | ".join(names) + " |")
    say("|---|---|" + "---|" * len(names))
    for cond in conds:
        for kind in SCENARIOS:
            cells = []
            for r in results:
                cs = [c for c in r["area"]["cond"] if c["cond"] == cond and c["kind"] == kind]
                bad = Counter(c["why"] for c in cs if not c["ok"])
                cells.append(f"{sum(c['ok'] for c in cs)}/{len(cs)}" + (f"（{', '.join(bad)}）" if bad else ""))
            say(f"| {cond} | {kind} | " + " | ".join(cells) + " |")
    say("\n## 熱圖（一般距離；每一格＝左右手 × 鏡像做得出來的比例：█ 全部 ▓ 大部分 ░ 一些 · 都不行）\n")
    for kind in SCENARIOS:
        say(f"**{SCENARIO_LABEL[kind]}**\n\n```")
        maps = [heatmap(r, kind) for r in results]
        width = max((len(m[0]) for m in maps if m), default=10)
        say("   ".join(n.ljust(width) for n in names))
        for row in zip(*maps):
            say("   ".join(x.ljust(width) for x in row))
        say("```\n")
    say("## 比較像真人的往上滑（整個 runtime，第一次就成功）\n")
    say("| | " + " | ".join(names) + " |")
    say("|---|" + "---|" * len(names))
    say("| 成功 | " + " | ".join(f"{r['realistic']['ok']}/{r['realistic']['n']}（{r['realistic']['rate']:.0%}）"
                                 for r in results) + " |")
    say("| 沒成的原因 | " + " | ".join(", ".join(f"{k} ×{v}" for k, v in r["realistic"]["why"].items()) or "—"
                                   for r in results) + " |")
    say("\n## 每一格的 Python（ms；dry-run；hub 綁著 asyncio loop、網頁沒連上）\n")
    say("| | " + " | ".join(names) + " |")
    say("|---|" + "---|" * len(names))
    for mode in ("default", "air_mouse", "launcher_open"):
        say(f"| {mode}：平均／p95 | " + " | ".join(
            f"{r['cost'][mode]['total']['avg']:.3f} / {r['cost'][mode]['total']['p95']:.3f}" for r in results) + " |")
    for st in sorted({k for r in results for k in r["cost"]["default"]["stages"]}):
        say(f"| 　default 的 {st}（每格） | " + " | ".join(
            f"{r['cost']['default']['stages'].get(st, {}).get('per_frame', 0):.4f}" for r in results) + " |")
    say("\n**每秒呼叫幾次平台、推幾個事件（預設｜空中滑鼠開著）**\n")
    say("| | " + " | ".join(f"{n} 預設" for n in names) + " | " + " | ".join(f"{n} 空中滑鼠" for n in names) + " |")
    say("|---|" + "---|" * (2 * len(names)))
    for k in sorted({k for r in results for m in r["cost"].values() for k in m["calls_per_second"]}):
        say(f"| {k} | " + " | ".join(str(r["cost"]["default"]["calls_per_second"].get(k, 0)) for r in results)
            + " | " + " | ".join(str(r["cost"]["air_mouse"]["calls_per_second"].get(k, 0)) for r in results) + " |")
    for k in sorted({k for r in results for m in r["cost"].values() for k in m["events_per_second"]}):
        say(f"| 事件 {k} | " + " | ".join(str(r["cost"]["default"]["events_per_second"].get(k, 0)) for r in results)
            + " | " + " | ".join(str(r["cost"]["air_mouse"]["events_per_second"].get(k, 0)) for r in results) + " |")
    if any("infer" in r for r in results):
        say("\n## 真的 MediaPipe（這台電腦；程式畫的手）\n")
        say("| | " + " | ".join(names) + " |")
        say("|---|" + "---|" * len(names))
        rows = [
            ("鏡頭要的畫面", lambda i: "×".join(map(str, i["requested"]))),
            ("MediaPipe 拿到", lambda i: "×".join(map(str, i["mediapipe_input"] or []))),
            ("num_hands", lambda i: str(i["landmarker"]["num_hands"])),
            ("min_hand_presence_confidence", lambda i: str(i["landmarker"]["min_hand_presence_confidence"])),
            ("一格（有手）平均／p95 ms", lambda i: f"{i['process_hand']['avg']:.1f} / {i['process_hand']['p95']:.1f}"),
            ("一格（沒手）平均／p95 ms", lambda i: f"{i['process_empty']['avg']:.1f} / {i['process_empty']['p95']:.1f}"),
            ("有手時處理 fps（沒壓力／兩個忙碌的行程）",
             lambda i: f"{i['live']['fps_with_hand']} / {i['live_load']['fps_with_hand']}"),
            ("推論（MediaPipe）平均 ms（沒壓力／有壓力）",
             lambda i: f"{i['live']['ms']['infer']['avg']:.1f} / {i['live_load']['ms']['infer']['avg']:.1f}"),
            ("拍到→開始處理 平均 ms（沒壓力／有壓力）",
             lambda i: f"{i['live']['ms']['age']['avg']:.1f} / {i['live_load']['ms']['age']['avg']:.1f}"),
            ("閒置 4 秒後第一隻手被看到 s（沒壓力／有壓力）",
             lambda i: f"{i['live']['first_hand_seen_s']} / {i['live_load']['first_hand_seen_s']}"),
            ("找得到手的格子（各個大小）",
             lambda i: " ／ ".join(f"{k}: {v['hit']}/{v['of']}" for k, v in i["detect"].items())),
            ("往邊上走還追得到（手掌中心離邊：左／右／上／下）",
             lambda i: " ／ ".join(str(i["edge_reach"][k]) for k in ("left", "right", "top", "bottom"))),
        ]
        for label, fn in rows:
            cells = []
            for r in results:
                try:
                    cells.append(fn(r["infer"]) if "infer" in r else "—")
                except (KeyError, TypeError):
                    cells.append("—")
            say(f"| {label} | " + " | ".join(cells) + " |")
        if any("photo_detect" in r.get("infer", {}) for r in results):
            say("| 照片（--image）找得到手的格子 | " + " | ".join(
                f"{r['infer']['photo_detect']['hit']}/{r['infer']['photo_detect']['of']}"
                if "photo_detect" in r.get("infer", {}) else "—" for r in results) + " |")
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "--worker":
        return _worker_main(argv[1:])
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repo", action="append", type=Path, help="要量的 checkout（可以多個；預設這一份）")
    ap.add_argument("--quick", action="store_true", help="小一點的格子")
    ap.add_argument("--guard", action="store_true",
                    help="只量 tests/test_area_perf.py 守的那一份（印每一種動作做得出來的格子數，拿來釘數字）")
    ap.add_argument("--infer", action="store_true", help="也量真的 MediaPipe（要鏡頭套件、模型）")
    ap.add_argument("--model", type=Path, help="hand_landmarker.task（預設：狀態資料夾裡的）")
    ap.add_argument("--image", help="一張只有一隻手的照片（只讀進記憶體；給開發的人自己比較，不進版控）")
    ap.add_argument("--json", type=Path, help="每一份的完整結果寫成 JSON")
    ap.add_argument("--md", type=Path, help="報告寫成 markdown")
    args = ap.parse_args(argv)
    sys.path.insert(0, str(ROOT))
    repos = [p.resolve() for p in (args.repo or [ROOT])]
    model = args.model
    if args.infer and model is None:
        from gesture_toy import paths
        from gesture_toy.gestures.model import MODEL_NAME

        model = paths.state_dir() / "models" / MODEL_NAME
    if args.infer and not Path(model).is_file():
        raise SystemExit("找不到手部模型：用 --model 指定")
    t0 = time.perf_counter()
    data = build_inputs(args.quick, args.guard)
    sys.stderr.write(f"輸入：{len(data['area'])} 段＋{len(data['cond'])} 段情況＋{len(data['realistic'])} 次真人的往上滑"
                     f"（{time.perf_counter() - t0:.1f} 秒）\n")
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        inp = Path(tmp) / "inputs.json"
        inp.write_text(json.dumps(data), encoding="utf-8")
        opts = {"infer": args.infer, "model": str(model) if model else None, "image": args.image}
        for repo in repos:
            a = time.perf_counter()
            results.append(run_repo(repo, inp, opts))
            sys.stderr.write(f"  {results[-1]['head']}（{repo.name}）：{time.perf_counter() - a:.0f} 秒\n")
    if args.json:
        args.json.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    if args.guard:
        for r in results:
            ok = {k: sum(c["ok"] for c in r["area"]["cells"] if c["kind"] == k) for k in SCENARIOS}
            n = {k: sum(1 for c in r["area"]["cells"] if c["kind"] == k) for k in SCENARIOS}
            line = (f"{r['head']}: " + "  ".join(f"{k} {ok[k]}/{n[k]}" for k in SCENARIOS)
                    + f"  realistic {r['realistic']['ok']}/{r['realistic']['n']}\n")
            sys.stdout.buffer.write(line.encode("utf-8"))
        return 0
    text = render_report(results)
    if args.md:
        args.md.parent.mkdir(parents=True, exist_ok=True)
        args.md.write_text(text, encoding="utf-8")
    sys.stdout.buffer.write(text.encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
