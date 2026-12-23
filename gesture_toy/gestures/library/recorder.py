"""錄自訂手勢：UI 一格一格餵畫面，每一格拿到進度與「現在該怎麼做」的提示。

    rec = engine.start_recording("pose", "我的手勢")       # 或直接 Recorder("pose", "我的手勢")
    ...每一格 engine.update(frame)（或 rec.feed(frame)）... → rec.status()
    gesture = engine.finish_recording()                  # 有衝突會丟 RecordingError（.conflicts 說跟誰太像）

靜態姿勢：停住 0.4 秒 → 錄 ``sample_seconds`` 秒 → 「第 3/5 次 OK」→ 放鬆一下、換個角度 → 下一次。
動態動作：停住 → 做動作 → 停住（跟執行時同一個 :class:`~.custom.Segmenter` 切段）→ 「第 3/5 次 OK」。
"""

from __future__ import annotations

import math
from typing import Iterable

from .custom import (CustomError, CustomGesture, Segment, Segmenter, build_motion, build_pose, dtw, ext5,
                     motion_conflicts, pose_conflicts, trajectory, vec_distance, mean_vec)
from .frame import Frame, Hand
from .geometry import HandGeometry
from .poses import PoseClassifier

MAX_POSE_SPREAD = 0.2      # 一次錄製裡各格離平均的 RMS 上限（太大＝姿勢在變）
MIN_MOTION_TIME = 0.12     # 秒；快速的滑動扣掉起步那一點只剩 0.2 秒左右
MIN_MOTION_PATH = 0.8      # 手掌單位


class RecordingError(CustomError):
    def __init__(self, message: str, conflicts: Iterable = ()) -> None:
        super().__init__(message)
        self.conflicts = list(conflicts)

    def to_dict(self) -> dict:
        return {"message": str(self), "conflicts": [c.to_dict() for c in self.conflicts]}


class Recorder:
    def __init__(self, kind: str, name: str, *, samples: int = 5, sample_seconds: float = 1.0,
                 gid: str | None = None, hold: float | None = None, start: str = "still",
                 existing: Iterable[CustomGesture] = (), mirrored: bool = True, min_samples: int = 3,
                 rest_seconds: float = 0.8, steady_seconds: float = 0.4) -> None:
        if kind not in ("pose", "motion"):
            raise CustomError(f"只能錄 pose 或 motion，不是 {kind!r}")
        if start not in ("still", "clutch"):
            raise CustomError("start 只能是 still（先停住）或 clutch（張開手掌武裝）")
        name = (name or "").strip()
        if not name:
            raise CustomError("要給這個手勢一個名字")
        self.kind, self.name = kind, name
        self.total = max(1, int(samples))
        self.min_samples = min(min_samples, self.total)
        self.sample_seconds = sample_seconds
        self.gid, self.hold, self.start = gid, hold, start
        self.existing = list(existing)
        self.mirrored = mirrored
        self.rest_seconds, self.steady_seconds = rest_seconds, steady_seconds
        self.state = "waiting"      # waiting | steady | capturing | rest | done（動作：waiting | ready | moving | rest | done）
        self.message = "把手放到鏡頭前"
        self.log: list[str] = []
        self.progress = 0.0
        self.last_seen: float | None = None
        self.hand_label: str | None = None
        # pose
        self.pose_samples: list[list[list[float]]] = []
        self.pose_labels: list[list[str | None]] = []
        self._frames: list[list[float]] = []
        self._labels: list[str | None] = []
        self._anchor: tuple[float, float] | None = None
        self._since = 0.0
        self._classifier = PoseClassifier()
        # motion
        self.segments: list[Segment] = []
        # 錄製時要停久一點才算「準備好」：做完一次馬上移回起點的那一下不會被當成下一次示範
        self._seg = Segmenter(rest_time=0.8)
        self._rest_since = 0.0

    # ------------------------------------------------------------ 對外

    @property
    def count(self) -> int:
        return len(self.pose_samples) if self.kind == "pose" else len(self.segments)

    @property
    def done(self) -> bool:
        return self.count >= self.total

    def status(self) -> dict:
        return {"kind": self.kind, "name": self.name, "state": self.state, "sample": self.count,
                "total": self.total, "progress": round(self.progress, 3), "message": self.message,
                "log": self.log[-5:], "done": self.done, "can_finish": self.count >= self.min_samples}

    def discard_last(self) -> None:
        """把上一次錄的丟掉（UI 的「這次不算」）。"""
        if self.kind == "pose" and self.pose_samples:
            self.pose_samples.pop()
            self.pose_labels.pop()
        elif self.kind == "motion" and self.segments:
            self.segments.pop()
        self.state = "waiting"
        self._say(f"丟掉了，現在有 {self.count}/{self.total} 次")

    def feed(self, frame: Frame) -> dict:
        hand = self._pick(frame)
        if self.done:
            self.state = "done"
            return self.status()
        if self.kind == "pose":
            self._feed_pose(frame.t, hand, frame.aspect)
        else:
            self._feed_motion(frame.t, hand, frame.aspect)
        return self.status()

    def finish(self) -> CustomGesture:
        """用錄到的樣本做出定義；太少、跟別的手勢太像都會丟 :class:`RecordingError`（錄的東西不會丟）。"""
        if self.count < self.min_samples:
            raise RecordingError(f"至少要錄 {self.min_samples} 次（現在 {self.count} 次）")
        if self.kind == "pose":
            g = build_pose(self.name, self.pose_samples, gid=self.gid, hold=self.hold)
            labels = [lab for ls in self.pose_labels for lab in ls]
            conflicts = pose_conflicts(g, labels, self.existing)
        else:
            segs = self._drop_outliers(self.segments)
            g = build_motion(self.name, segs, gid=self.gid, start=self.start)
            conflicts = motion_conflicts(g, self.existing)
        if conflicts:
            names = "、".join(f"「{c.name}」" for c in conflicts)
            raise RecordingError(f"跟 {names} 太像，換一個比較不一樣的手勢", conflicts)
        return g

    # ------------------------------------------------------------ 內部

    def _say(self, msg: str, log: bool = True) -> None:
        self.message = msg
        if log and (not self.log or self.log[-1] != msg):
            self.log.append(msg)

    def _side(self, h: Hand) -> str:
        s = "left" if h.handedness.lower().startswith("l") else "right"
        if not self.mirrored:
            s = "right" if s == "left" else "left"
        return s

    def _pick(self, frame: Frame) -> Hand | None:
        if not frame.hands:
            return None
        if self.hand_label is not None:
            for h in frame.hands:
                if self._side(h) == self.hand_label:
                    return h
        return max(frame.hands, key=lambda h: h.score)

    def _feed_pose(self, t: float, hand: Hand | None, aspect: float) -> None:
        if hand is None:
            gap = t - self.last_seen if self.last_seen is not None else math.inf
            if self.state in ("steady", "capturing") and gap > 0.3:
                again = self.state == "capturing"
                self.state = "waiting"
                self.progress = 0.0
                self._say("手不在畫面中" + ("，這一次重來" if again else ""))
            elif self.state == "waiting":
                self._say("手不在畫面中", log=False)
            return
        self.last_seen = t
        g = HandGeometry(hand, aspect)
        if self.state == "rest":
            if t - self._since < self.rest_seconds:
                return
            self.state = "waiting"
        if self.state == "waiting":
            self.state, self._anchor, self._since = "steady", g.center, t
            self._say("停住…", log=False)
            return
        moved = math.hypot(g.center[0] - self._anchor[0], g.center[1] - self._anchor[1]) / g.palm
        if self.state == "steady":
            if moved > 0.5:
                self._anchor, self._since = g.center, t
                self._say("請停住", log=False)
            elif t - self._since >= self.steady_seconds:
                self.state, self._since = "capturing", t
                self._frames, self._labels = [], []
                self._classifier.reset()
                self._say(f"錄製第 {self.count + 1}/{self.total} 次…", log=False)
            return
        # capturing
        if moved > 0.8:
            self.state, self._anchor, self._since = "steady", g.center, t
            self.progress = 0.0
            self._say("手在動，請停住再錄一次")
            return
        self._frames.append(g.canonical(left=self._side(hand) == "left"))
        self._labels.append(self._classifier.classify(g)[0])
        self.progress = min(1.0, (t - self._since) / self.sample_seconds)
        if self.progress < 1.0:
            return
        self.progress = 0.0
        if len(self._frames) < 5:
            self.state, self._since = "steady", t
            self._say("畫面太少（鏡頭太慢？），這一次重來")
            return
        m = mean_vec(self._frames)
        spread = math.sqrt(sum(vec_distance(f, m) ** 2 for f in self._frames) / len(self._frames))
        if spread > MAX_POSE_SPREAD:
            self.state, self._since = "steady", t
            self._say("姿勢不穩定（手指在動），這一次重來")
            return
        self.pose_samples.append(self._frames)
        self.pose_labels.append(self._labels)
        if self.hand_label is None:
            self.hand_label = self._side(hand)
        self._accepted(t, self._hint(self._labels))

    def _hint(self, labels: list[str | None]) -> str:
        from .catalog import BY_ID

        counts: dict[str, int] = {}
        for lab in labels:
            if lab is not None:
                counts[lab] = counts.get(lab, 0) + 1
        if counts:
            lab, c = max(counts.items(), key=lambda kv: kv[1])
            if c * 2 >= len(labels):
                return f"（看起來像內建的「{BY_ID[lab].name}」，完成時可能會被拒絕）"
        return ""

    def _accepted(self, t: float, extra: str = "") -> None:
        n = self.count
        if n >= self.total:
            self.state = "done"
            self._say(f"第 {n}/{self.total} 次 OK：錄好了，按「完成」存檔{extra}")
        else:
            self.state, self._since = "rest", t
            tip = "換個角度或距離，再做一次" if self.kind == "pose" else "停住，準備下一次"
            self._say(f"第 {n}/{self.total} 次 OK，{tip}{extra}")

    def _feed_motion(self, t: float, hand: Hand | None, aspect: float) -> None:
        if hand is None:
            seg = self._seg.missing(t)
            if seg is not None:
                self._take(t, seg)
            elif self._seg.state != "moving":
                self.state = "waiting"
                self._say("手不在畫面中", log=False)
            return
        g = HandGeometry(hand, aspect)
        label = self._classifier.classify(g)[0]
        seg = self._seg.update(t, g.center, g.palm, ext5(g), label)
        if seg is not None:
            if self.hand_label is None:
                self.hand_label = self._side(hand)
            self._take(t, seg)
            return
        if self.state == "rest" and t - self._since < self.rest_seconds:
            return
        st = self._seg.state
        self.state = {"idle": "waiting", "ready": "ready", "moving": "moving"}[st]
        if st == "idle":
            if self.start == "clutch":
                self._say("張開手掌、停住…", log=False)
            else:
                self._say("停住…", log=False)
        elif st == "ready":
            self._say(f"準備好了：做第 {self.count + 1}/{self.total} 次動作", log=False)
        else:
            self._say("錄製中…（做完停住）", log=False)

    def _take(self, t: float, seg: Segment) -> None:
        if seg.reason == "too_long":
            self.state = "waiting"
            self._say(f"動作太長（超過 {self._seg.max_dur:.0f} 秒），再做一次")
            return
        if len(seg.points) < 3 or seg.duration < MIN_MOTION_TIME or seg.path < MIN_MOTION_PATH:
            self.state = "waiting"
            self._say("動作太快／太短，再做一次（動作大一點）")
            return
        if self.start == "clutch" and not (seg.rest_label == "pose.open_palm" and seg.rest_label_dur >= 0.5):
            self.state = "waiting"
            self._say("開始前要先張開手掌停住 0.5 秒")
            return
        self.segments.append(seg)
        self._accepted(t, "（手離開畫面就算結束）" if seg.reason == "lost" else "")

    @staticmethod
    def _drop_outliers(segs: list[Segment]) -> list[Segment]:
        """跟其他示範都差很遠的那一次丟掉（至少留 3 次）。"""
        if len(segs) <= 3:
            return list(segs)
        trajs = [trajectory(s) for s in segs]
        med = []
        for i, a in enumerate(trajs):
            ds = sorted(dtw(a, b) for j, b in enumerate(trajs) if j != i)
            med.append(ds[len(ds) // 2])
        overall = sorted(med)[len(med) // 2]
        keep = [s for s, m in zip(segs, med) if m <= 2.5 * overall + 1e-9]
        return keep if len(keep) >= 3 else list(segs)
