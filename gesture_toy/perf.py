"""效能量測：整條路（鏡頭 → 推論 → 手勢 → 動作 → 畫面）每一段花多久，給設定的「效能」頁、``--perf``、測試看。

只用標準庫、不碰鏡頭；鏡頭執行緒、推論執行緒、server 執行緒都會寫，所以一律在一把鎖裡（每次都只是加幾個數字）。

量的是什麼（時間一律 ``time.monotonic``；「拍到」＝讀到那一格的那一刻，鏡頭執行緒記的）：

- **鏡頭**：真的送來幾 fps（要 30 不一定拿到：便宜的鏡頭在暗的地方會自動曝光拉長、fps 掉一半）、讀一格多久、
  鏡頭真的給的大小、哪一個 backend、緩衝。
- **處理**：處理了幾 fps、跳過幾格（推論比鏡頭慢的時候只處理最新的一格，舊的丟掉）、畫面年紀（拍到 → 開始處理）、
  前處理（鏡像＋換色）、推論、手勢管線（Python）各幾 ms、拍到 → 手勢判完。
- **手勢**：武裝開始幾次、武裝好幾次、停住到武裝花多久、為什麼取消、滑了沒成的原因——「要試好幾次」先看這裡。
- **最近幾次觸發**：拍到 → 判完 → 動作做完各幾 ms。
- **CPU**：整個行程（含 MediaPipe 的執行緒）用了幾 %（``time.process_time``，很便宜）。

報告（:meth:`PerfMonitor.text`）**不放任何個人資料**：沒有路徑、使用者名稱、電腦名稱、設定檔內容，只有數字、
手勢 id、動作 id（動作 id 是自己取的英數短名；擁有者貼回來給我們看用）。
"""

from __future__ import annotations

import math
import os
import platform as pyplatform
import sys
import threading
import time
from collections import Counter, deque
from typing import Any, Callable, Iterable

from . import __version__

WINDOW = 300        # 每個量測留最近幾筆（30 fps 大約 10 秒）
RATE_SPAN = 3.0     # fps 用最近幾秒算
FIRES = 8           # 留最近幾次觸發


def summarize(xs: Iterable[float]) -> dict[str, float] | None:
    """一串數字 → {n, avg, p50, p95, max}；沒有就 None。"""
    v = sorted(float(x) for x in xs)
    if not v:
        return None
    n = len(v)

    def q(p: float) -> float:
        return v[min(n - 1, max(0, math.ceil(p * n) - 1))]

    return {"n": n, "avg": round(sum(v) / n, 3), "p50": round(q(0.5), 3), "p95": round(q(0.95), 3),
            "max": round(v[-1], 3)}


class Rate:
    """最近 ``span`` 秒內每秒幾次（給 fps）。"""

    def __init__(self, span: float = RATE_SPAN) -> None:
        self.span = span
        self._t: deque[float] = deque()

    def tick(self, t: float) -> None:
        self._t.append(t)
        while self._t and t - self._t[0] > self.span:
            self._t.popleft()

    def per_second(self, now: float) -> float:
        while self._t and now - self._t[0] > self.span:
            self._t.popleft()
        if len(self._t) < 2:
            return 0.0
        dt = self._t[-1] - self._t[0]
        return (len(self._t) - 1) / dt if dt > 0 else 0.0


class CpuMeter:
    """整個行程的 CPU%（所有執行緒加起來，100%＝一個核心滿載）。"""

    def __init__(self, clock: Callable[[], float] = time.monotonic,
                 cpu: Callable[[], float] = time.process_time) -> None:
        self.clock, self.cpu = clock, cpu
        self._last = (clock(), cpu())
        self.value: float | None = None

    def sample(self) -> float | None:
        now, used = self.clock(), self.cpu()
        t0, c0 = self._last
        if now - t0 >= 0.5:
            self.value = round(100.0 * (used - c0) / (now - t0), 1)
            self._last = (now, used)
        return self.value


class PerfMonitor:
    def __init__(self, clock: Callable[[], float] = time.monotonic, window: int = WINDOW) -> None:
        self.clock = clock
        self._lock = threading.Lock()
        self._window = window
        self.cpu = CpuMeter(clock)
        self.reset()

    def _w(self) -> deque:
        return deque(maxlen=self._window)

    def reset(self) -> None:
        """全部歸零（「效能」頁的「重新量」）。鏡頭的設定（backend、大小）留著。"""
        with getattr(self, "_lock", threading.Lock()):
            self.started = self.clock()
            self.camera: dict[str, Any] = getattr(self, "camera", {}) or {}
            self.mode = getattr(self, "mode", "off")
            self.captured_rate = Rate()
            self.processed_rate = Rate()
            self.read_ms = self._w()
            self.age_ms = self._w()       # 拍到 → 開始處理
            self.prep_ms = self._w()      # 鏡像＋換色
            self.infer_ms = self._w()     # MediaPipe
            self.pipeline_ms = self._w()  # runtime._on_frame（Python：偵測器、手勢庫、工具列、推給網頁）
            self.decide_ms = self._w()    # 拍到 → 手勢判完（整格做完）
            self.frames_captured = 0
            self.frames_processed = 0
            self.frames_dropped = 0
            self.frames_with_hand = 0
            self.arm_s = self._w()        # 武裝開始 → 武裝好（秒）
            self.funnel: Counter = Counter()
            self.reasons: Counter = Counter()
            self._arming: dict[str, float] = {}
            self.fires: deque[dict] = deque(maxlen=FIRES)
            self._fire_seq = 0

    # ------------------------------------------------------------ 鏡頭（鏡頭執行緒、推論執行緒）

    def camera_opened(self, **info: Any) -> None:
        """backend、requested（寬, 高, fps）、size（真的拿到的寬高）、driver_fps、buffer、threads…"""
        with self._lock:
            self.camera = {**self.camera, **info}

    def camera_closed(self) -> None:
        with self._lock:
            self.mode = "off"

    def set_mode(self, mode: str) -> None:
        with self._lock:
            self.mode = mode

    def captured(self, t: float, read_ms: float) -> None:
        with self._lock:
            self.frames_captured += 1
            self.captured_rate.tick(t)
            self.read_ms.append(read_ms)

    def dropped(self, n: int = 1) -> None:
        with self._lock:
            self.frames_dropped += n

    def processed(self, t_capture: float, t_start: float, prep_ms: float, infer_ms: float, t_done: float,
                  hands: int) -> None:
        with self._lock:
            self.frames_processed += 1
            self.frames_with_hand += hands > 0
            self.processed_rate.tick(t_start)
            self.age_ms.append(max(0.0, (t_start - t_capture) * 1000))
            self.prep_ms.append(prep_ms)
            self.infer_ms.append(infer_ms)
            self.decide_ms.append(max(0.0, (t_done - t_capture) * 1000))

    # ------------------------------------------------------------ 手勢管線（鏡頭執行緒裡的 runtime._on_frame）

    def pipeline(self, ms: float) -> None:
        with self._lock:
            self.pipeline_ms.append(ms)

    def gesture_events(self, events: Iterable[Any]) -> None:
        """手勢庫的事件（``GestureEvent``）：數武裝的漏斗與沒滑成的原因。"""
        with self._lock:
            for e in events:
                if e.name != "clutch":
                    continue
                hand = e.hand
                if e.phase == "start":
                    self.funnel["arming"] += 1
                    self._arming[hand] = e.t
                elif e.phase == "hold" and (e.data or {}).get("state") == "armed":
                    self.funnel["armed"] += 1
                    t0 = self._arming.pop(hand, None)
                    if t0 is not None:
                        self.arm_s.append(e.t - t0)
                elif e.phase == "end":
                    d = e.data or {}
                    reason = d.get("reason", "")
                    if d.get("was") == "arming":
                        self.funnel["arming_cancelled"] += 1
                        self.reasons["arming:" + reason] += 1
                        self._arming.pop(hand, None)
                    elif reason == "fired":
                        self.funnel["swiped"] += 1
                    else:
                        key = "missed" if reason == "missed" else reason
                        self.funnel["armed_" + key] += 1
                        if reason == "missed" and d.get("miss"):
                            self.reasons["miss:" + str(d["miss"])] += 1

    def fired(self, gesture: str, hand: str | None, action: str | None, t_frame: float, data: dict | None = None
              ) -> int:
        """手勢庫觸發了一個手勢（鏡頭執行緒）：回一個編號，動作做完時用它記時間（:meth:`action_done`）。"""
        now = self.clock()
        d = data or {}
        with self._lock:
            self._fire_seq += 1
            rec = {"id": self._fire_seq, "gesture": gesture, "hand": hand or "", "action": action or "",
                   "decide_ms": round(max(0.0, (now - t_frame) * 1000), 1), "act_ms": None,
                   "rule": d.get("rule", ""), "stroke_s": d.get("seconds"), "_t": t_frame, "_now": now}
            self.fires.append(rec)
            return self._fire_seq

    def action_done(self, fire_id: int) -> None:
        now = self.clock()
        with self._lock:
            for rec in self.fires:
                if rec["id"] == fire_id:
                    rec["act_ms"] = round(max(0.0, (now - rec["_now"]) * 1000), 1)
                    return

    # ------------------------------------------------------------ 報告

    def snapshot(self) -> dict[str, Any]:
        now = self.clock()
        cpu = self.cpu.sample()
        with self._lock:
            n = self.frames_processed
            return {
                "seconds": round(now - self.started, 1),
                "mode": self.mode,
                "camera": dict(self.camera),
                "fps": {"captured": round(self.captured_rate.per_second(now), 1),
                        "processed": round(self.processed_rate.per_second(now), 1),
                        "requested": (self.camera.get("requested") or (0, 0, 0))[2]},
                "frames": {"captured": self.frames_captured, "processed": n, "dropped": self.frames_dropped,
                           "with_hand": self.frames_with_hand},
                "hand_ratio": round(self.frames_with_hand / n, 3) if n else None,
                "ms": {"read": summarize(self.read_ms), "age": summarize(self.age_ms), "prep": summarize(self.prep_ms),
                       "infer": summarize(self.infer_ms), "pipeline": summarize(self.pipeline_ms),
                       "decide": summarize(self.decide_ms)},
                "arm_s": summarize(self.arm_s),
                "funnel": dict(self.funnel),
                "reasons": dict(self.reasons),
                "fires": [{k: v for k, v in r.items() if not k.startswith("_")} for r in self.fires],
                "cpu_percent": cpu,
                "cores": os.cpu_count() or 0,
            }

    def text(self, snap: dict[str, Any] | None = None, extra: Iterable[str] = ()) -> str:
        return report_text(snap or self.snapshot(), extra)


# ---------------------------------------------------------------- 給人看的報告（純文字，貼回來給我們）

REASONS = {  # 原因的代號 → 給人看的字（代號留在括號裡，給我們對程式）
    "miss:too_slow": "滑太慢", "miss:too_short": "滑太短", "miss:diagonal": "太斜", "miss:exited_early": "太早滑出畫面",
    "arming:not_open": "停住時手掌沒張開", "arming:lost": "停住時手不見了", "arming:consumed": "停住時被別的手勢用掉",
}

def _ms(s: dict | None) -> str:
    if not s:
        return "—"
    return f"平均 {s['avg']:.1f} · p95 {s['p95']:.1f} ms"


def _versions() -> str:
    """套件版本（有裝才寫）。只寫版本號，不寫路徑。"""
    from importlib import metadata

    out = []
    for name in ("mediapipe", "opencv-python", "opencv-contrib-python", "opencv-python-headless", "pywebview"):
        try:
            out.append(f"{name} {metadata.version(name)}")
        except metadata.PackageNotFoundError:
            continue
    return " · ".join(out) or "（沒有鏡頭套件）"


def report_text(s: dict[str, Any], extra: Iterable[str] = ()) -> str:
    cam = s.get("camera") or {}
    fps = s.get("fps") or {}
    fr = s.get("frames") or {}
    ms = s.get("ms") or {}
    lines = [
        f"GestureToy {__version__} 效能報告 · 量了 {s.get('seconds', 0):.0f} 秒 · 模式 {s.get('mode', '?')}",
        f"系統：{pyplatform.system()} {pyplatform.release()} · Python {sys.version.split()[0]} · "
        f"{s.get('cores', 0)} 核心 · {_versions()}",
    ]
    req = cam.get("requested") or (0, 0, 0)
    size = cam.get("size") or (0, 0)
    lines.append(
        f"鏡頭：{cam.get('backend') or '—'} · 要 {req[0]}×{req[1]}@{req[2]} · 拿到 {size[0]}×{size[1]} · "
        f"驅動說 {cam.get('driver_fps') or '—'} fps · 緩衝 {cam.get('buffer', '—')} · 推論執行緒 {cam.get('threads', '—')}"
        f" · 最多 {cam.get('hands', '—')} 隻手")
    lines.append(f"  送來的畫面 {fps.get('captured', 0):.1f} fps（等一格 {_ms(ms.get('read'))}）"
                 f" · 處理 {fps.get('processed', 0):.1f} fps · 推論跟不上丟掉的舊格 {fr.get('dropped', 0)}")
    lines.append(f"  畫面年紀（拍到→開始處理）{_ms(ms.get('age'))}")
    lines.append(f"  鏡像＋換色 {_ms(ms.get('prep'))} · 推論 {_ms(ms.get('infer'))}")
    lines.append(f"  手勢管線（Python）{_ms(ms.get('pipeline'))} · 拍到→判完 {_ms(ms.get('decide'))}")
    hr = s.get("hand_ratio")
    cpu = s.get("cpu_percent")
    seen = "—" if hr is None else f"{hr:.0%}"
    used = "—" if cpu is None else f"{cpu:.0f}%"
    lines.append(f"  看到手的畫面 {seen} · CPU（整個程式）{used}（100%＝一個核心）")
    f = s.get("funnel") or {}
    arm = s.get("arm_s")
    lines.append("手勢：")
    took = "—" if not arm else "p50 {:.2f} s · p95 {:.2f} s".format(arm["p50"], arm["p95"])
    lines.append(f"  武裝：開始 {f.get('arming', 0)} → 武裝好 {f.get('armed', 0)}（停住到武裝 {took}）"
                 f" · 沒武裝成 {f.get('arming_cancelled', 0)}")
    lines.append(f"  武裝之後：滑成 {f.get('swiped', 0)} · 沒滑成 {f.get('armed_missed', 0)} · "
                 f"時間到 {f.get('armed_timeout', 0)} · 被別的用掉 {f.get('armed_consumed', 0) + f.get('armed_spent', 0)}")
    reasons = s.get("reasons") or {}
    if reasons:
        lines.append("  原因：" + "、".join(f"{REASONS.get(k, k)}（{k}）×{v}"
                                          for k, v in sorted(reasons.items(), key=lambda kv: -kv[1])))
    fires = s.get("fires") or []
    if fires:
        lines.append("最近觸發（拍到→判完＋判完→動作做完）：")
        for r in fires:
            act = "—" if r.get("act_ms") is None else f"{r['act_ms']:.0f}"
            stroke = f" · 一筆 {r['stroke_s']:.2f} s" if isinstance(r.get("stroke_s"), (int, float)) else ""
            rule = f" · {r['rule']}" if r.get("rule") else ""
            side = {"left": "左手", "right": "右手"}.get(r.get("hand") or "", "")
            lines.append(f"  {r['gesture']} {side} → {r.get('action') or '（沒綁）'}："
                         f"{r['decide_ms']:.0f} ＋ {act} ms{rule}{stroke}")
    lines.extend(hints(s))
    lines.extend(extra)
    return "\n".join(lines)


def hints(s: dict[str, Any]) -> list[str]:
    """看數字就知道的事（寫在報告最後；擁有者自己也看得懂要怎麼辦）。"""
    out = []
    fps = s.get("fps") or {}
    fr = s.get("frames") or {}
    want, got, done = fps.get("requested") or 0, fps.get("captured") or 0, fps.get("processed") or 0
    if want and fr.get("captured", 0) >= 30 and got < 0.75 * want:
        out.append(f"提示：鏡頭只送來 {got:.0f} fps（要 {want}）。最常見的原因是光線暗：鏡頭自動把曝光拉長，fps 就掉一半，"
                   "揮快的時候也比較糊。開燈、或在鏡頭的設定（Windows 設定 → 相機）關掉「低光源補償」之類的選項。")
    if s.get("mode") == "active" and got and done < 0.75 * got:
        out.append(f"提示：推論跟不上鏡頭（處理 {done:.0f}／送來 {got:.0f} fps）：電腦正忙或比較慢。"
                   "只處理最新的一格，所以不會越來越慢，但動作會比較跳。"
                   + ("比較慢的電腦可以在設定檔寫 [camera] num_hands = 1：只找一隻手，每一格的推論少三分之一左右（雙手手勢就不能用）。"
                      if (s.get("camera") or {}).get("hands", 2) != 1 else ""))
    return out


# ---------------------------------------------------------------- python -m gesture_toy --perf 20

def live_line(s: dict[str, Any]) -> str:
    """量的時候每兩秒印一行（看著它揮手）。"""
    fps = s.get("fps") or {}
    infer = (s.get("ms") or {}).get("infer")
    hr = s.get("hand_ratio")
    took = "—" if not infer else "{:.0f}".format(infer["avg"])
    seen = "—" if hr is None else f"{hr:.0%}"
    return (f"  {s.get('seconds', 0):4.0f} 秒：鏡頭 {fps.get('captured', 0):4.1f} fps · 處理 {fps.get('processed', 0):4.1f} fps"
            f" · 推論 {took} ms · 看到手 {seen} · {s.get('mode', '?')}")


def measure(rt, seconds: float, say: Callable[[str], None], sleep: Callable[[float], None] = time.sleep,
            clock: Callable[[], float] = time.monotonic, every: float = 2.0) -> int:
    """開鏡頭 ``seconds`` 秒、印報告（跟設定「效能」頁的「複製效能報告」同一份）。``rt``＝dry-run 的 Runtime。

    回傳結束碼：0＝量完；2＝鏡頭開不起來（原因印出來）。
    """
    state = rt.camera_on()
    end = clock() + 60.0
    while state.get("state") == "starting" and clock() < end:  # 載入模型、打開鏡頭
        sleep(0.1)
        state = rt.camera_state
    if state.get("state") in ("off", "error", "unavailable"):
        say(f"鏡頭開不起來：{state.get('message') or state.get('state')}")
        say("（鏡頭同時只能給一個程式用：GestureToy 開著的話先結束它，或直接在設定的「效能」頁看同一份報告）")
        rt.camera_off()
        return 2
    rt.perf.reset()
    say(f"量 {seconds:.0f} 秒：把手舉到鏡頭前、張開停住、滑一滑（動作不會真的執行）")
    t0 = clock()
    next_line = t0 + every
    try:
        while clock() - t0 < seconds:
            sleep(min(0.1, max(0.0, seconds - (clock() - t0))))
            if rt.camera_state.get("state") == "error":
                say(f"鏡頭出錯了：{rt.camera_state.get('message')}")
                break
            if clock() >= next_line:
                next_line += every
                say(live_line(rt.perf.snapshot()))
        snap = rt.perf.snapshot()
    finally:
        rt.camera_off()
    say("")
    say(report_text(snap, ["（--perf：dry-run，動作沒有真的執行）"]))
    return 0
