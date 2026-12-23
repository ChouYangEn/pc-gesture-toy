"""量整條路哪裡花時間（可以重跑、決定性的部分不需要鏡頭）：

    python tools/perf_report.py                      # Python 管線、手勢要幾秒、鏡頭的「排隊」模型
    python tools/perf_report.py --infer               # 再加上 MediaPipe 推論（要裝鏡頭套件、模型在本機）
    python tools/perf_report.py --infer --image hand.jpg   # 用一張有手的照片（只在記憶體裡讀，不寫任何檔）

擁有者的電腦上要量真的鏡頭：``python -m gesture_toy --perf 20``，或設定的「效能」頁 →「複製效能報告」。
這支是給開發的人比較改動前後用的（數字寫在 docs/research.md「效能」）。
"""

from __future__ import annotations

import argparse
import itertools
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gesture_toy import config as configmod  # noqa: E402
from gesture_toy.gestures import swipelab  # noqa: E402
from gesture_toy.gestures.detector import DetectorConfig  # noqa: E402
from gesture_toy.gestures.synthetic import demo_loop  # noqa: E402
from gesture_toy.perf import summarize  # noqa: E402
from gesture_toy.platform import DryRunPlatform  # noqa: E402


def say(text: str = "") -> None:
    sys.stdout.write(text + "\n")


# ---------------------------------------------------------------- 1) Python 管線

def pipeline(seconds: float = 40.0, panel: str = "none") -> dict:
    """``--fake-camera`` 的示範手（30 fps）餵進 dry-run 的 Runtime：每一格 ``_on_frame`` 幾 ms。"""
    from gesture_toy.runtime import Runtime

    with tempfile.TemporaryDirectory() as home:
        cfg = configmod.load(configmod.CONFIG_DIR / "actions.example.toml")
        rt = Runtime(cfg, DryRunPlatform(), token="perf", port=0, home=Path(home), gestures_dir=Path(home) / "g")
        rt.set_panel(panel)
        frames = list(itertools.islice(demo_loop(30.0), int(seconds * 30)))
        ms = []
        for t, hands in frames:
            a = time.perf_counter()
            rt._on_frame(t, hands)
            ms.append((time.perf_counter() - a) * 1000)
        rt.shutdown()
    return summarize(ms)


# ---------------------------------------------------------------- 2) 手勢要幾秒（照時間，不照格數）

def decisions(n: int) -> list[swipelab.Timing]:
    det = DetectorConfig.preset("easy")
    return [swipelab.timed(det, fps=fps, jitter=j, n=n) for fps, j in
            ((30, 0.0), (30, 0.008), (20, 0.008), (15, 0.0), (15, 0.012), (10, 0.012))]


def constants() -> list[str]:
    """設計上就要等的時間（不是延遲，是規則）：給「多快才算快」一個底。"""
    from gesture_toy.gestures.library.engine import EngineConfig
    from gesture_toy.gestures.navigator import NavConfig

    d, e, nav = DetectorConfig.preset("easy"), EngineConfig(), NavConfig()
    return [
        f"張開手掌停住 → 武裝 {d.arm_hold} s；武裝後 {d.arm_window} s 內要滑；觸發後冷卻 {d.cooldown} s",
        f"手掉格 {d.lost_grace} s 內不算離開；姿勢判錯 {e.flicker_grace} s 內不算放掉；靜態姿勢要先穩 {e.confirm} s",
        f"同一隻手觸發後 {e.refractory} s 內不觸發別的；雙手張開停住 {d.both_hold} s",
        f"工具列：捏住 {nav.confirm} s 才算開始；快速捏一下 ≤ {nav.tap_max} s；手先在畫面裡 {nav.settle} s；"
        f"收起時捏住不動 {nav.summon_hold} s 展開",
    ]


# ---------------------------------------------------------------- 3) 鏡頭排隊的模型

def queue_model(proc_ms: float, cam_fps: float = 30.0, fifo: int = 4, seconds: float = 10.0) -> dict:
    """推論比鏡頭慢的時候，處理到的那一格有多舊、時間戳錯多少（離散模擬，決定性）。

    - 舊（一條執行緒）：讀一格、做一格；驅動程式的緩衝最多排 ``fifo`` 格（滿了丟新的），時間戳是開始處理的時間。
    - 新（capture.py）：鏡頭執行緒一直讀、只留最新的一格；時間戳是拍到的時間。
    """
    T = 1.0 / cam_fps
    P = proc_ms / 1000.0
    frames = [i * T for i in range(int(seconds * cam_fps))]
    # 舊：FIFO
    t, queue, ages, stamp_err, k = 0.0, [], [], [], 0
    while True:
        while k < len(frames) and frames[k] <= t:
            if len(queue) < fifo:
                queue.append(frames[k])
            k += 1
        if not queue:
            if k >= len(frames):
                break
            t = frames[k]
            continue
        cap = queue.pop(0)
        ages.append((t - cap) * 1000)
        stamp_err.append((t - cap) * 1000)
        t += P
    old = {"age": summarize(ages[len(ages) // 3:]), "stamp_err": summarize(stamp_err[len(stamp_err) // 3:])}
    # 新：只留最新的
    t, ages2, k, newest = 0.0, [], 0, None
    while k < len(frames):
        while k < len(frames) and frames[k] <= t:
            newest = frames[k]
            k += 1
        if newest is None:
            t = frames[k]
            continue
        ages2.append((t - newest) * 1000)
        newest = None
        t += P
    return {"old": old, "new": {"age": summarize(ages2[len(ages2) // 3:]), "stamp_err": {"avg": 0.0, "p95": 0.0}}}


# ---------------------------------------------------------------- 4) MediaPipe 推論（選配）

def inference(image: Path | None, model: Path | None, frames: int = 40) -> list[str]:
    try:
        import cv2
        import mediapipe as mp
        import numpy as np
        from mediapipe.tasks.python import BaseOptions, vision
    except ImportError as exc:
        return [f"（沒有鏡頭套件：{exc}）"]
    from gesture_toy import paths
    from gesture_toy.gestures.camera import landmarker_options
    from gesture_toy.gestures.model import MODEL_NAME

    model = model or paths.state_dir() / "models" / MODEL_NAME
    if not model.is_file():
        return [f"（找不到手部模型：用 --model 指定，或先開過一次鏡頭）"]
    patch = None
    if image is not None:
        data = np.frombuffer(image.read_bytes(), np.uint8)  # 只在記憶體裡解開，不寫任何檔
        patch = cv2.imdecode(data, cv2.IMREAD_COLOR)
    out = []
    has_threads = "cpu_num_threads" in getattr(BaseOptions, "__dataclass_fields__", {})
    for (w, h), threads in itertools.product(((640, 480), (1280, 720)), (1, 2) if has_threads else (0,)):
        opts = landmarker_options(configmod.CameraSettings())
        kw = {"cpu_num_threads": threads} if threads else {}
        lm = vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(model), **kw),
            running_mode=vision.RunningMode[opts.pop("running_mode")], **opts))
        ms, seen = [], []
        for i in range(frames):
            img = np.full((h, w, 3), 90, np.uint8)
            if patch is not None:  # 照片縮成畫面高度的一半，左右移動（像手在動）
                ph = h // 2
                pw = min(w - 2, int(patch.shape[1] * ph / patch.shape[0]))
                small = cv2.resize(patch, (pw, ph))
                x = int((w - pw) * (0.2 + 0.6 * (i % 20) / 20))
                img[(h - ph) // 2:(h - ph) // 2 + ph, x:x + pw] = small
            rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            a = time.perf_counter()
            r = lm.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), 33 * (i + 1))
            ms.append((time.perf_counter() - a) * 1000)
            seen.append(len(r.hand_landmarks))
        lm.close()
        s = summarize(ms[5:])
        out.append(f"  {w}×{h} · 執行緒 {threads or '預設'} · 看到手 {statistics.mean(seen):.1f} 隻：平均 {s['avg']:.1f} · p95 {s['p95']:.1f} ms")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--n", type=int, default=30, help="每個方向幾次滑動（預設 30）")
    ap.add_argument("--infer", action="store_true", help="也量 MediaPipe 推論")
    ap.add_argument("--image", type=Path, help="一張有手的照片（只讀進記憶體）")
    ap.add_argument("--model", type=Path, help="hand_landmarker.task 的位置")
    args = ap.parse_args(argv)

    say("== Python 管線（每一格 runtime._on_frame，30 fps 示範的手）==")
    for panel, label in (("none", "預設的綁定"), ("practice", "練習場：70 個手勢全部評估")):
        s = pipeline(panel=panel)
        say(f"  {label}：平均 {s['avg']:.3f} · p95 {s['p95']:.3f} · 最慢 {s['max']:.2f} ms")

    say("\n== 手勢要幾秒（比較像真人的滑動，預設 easy；fps 掉一半不該差很多）==")
    for r in decisions(args.n):
        say(f"  {r.fps:4.0f} fps ±{r.jitter * 1000:2.0f} ms：成功 {r.rate:.0%} · 開始滑→觸發 p50 "
            f"{r.pct(r.onset_to_fire, .5) * 1000:.0f} / p90 {r.pct(r.onset_to_fire, .9) * 1000:.0f} ms · "
            f"張開停住→武裝 p50 {r.pct(r.hold_to_armed, .5) * 1000:.0f} ms")
    say("  規則本身要等的：")
    for line in constants():
        say("    " + line)

    say("\n== 推論比鏡頭慢的時候（30 fps 鏡頭、驅動排 4 格；舊＝讀一格做一格，新＝只拿最新的）==")
    for p in (25, 40, 60):
        q = queue_model(p)
        say(f"  推論 {p} ms：處理到的那一格多舊 舊 {q['old']['age']['avg']:.0f} ms → 新 {q['new']['age']['avg']:.0f} ms；"
            f"時間戳錯 舊 {q['old']['stamp_err']['avg']:.0f} ms → 新 0 ms")

    if args.infer:
        say("\n== MediaPipe 推論（這台電腦；num_hands=2）==")
        for line in inference(args.image, args.model):
            say(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
