"""手勢引擎：執行時每一格呼叫一次 :meth:`GestureEngine.update`，拿回這一格的 :class:`GestureEvent`。

    engine = GestureEngine(EngineConfig(), custom_dir=".../gestures", enabled={"pose.thumbs_up", "motion.swipe_left"})
    for frame in frames:                      # Frame(t, hands=(Hand(...), ...), aspect)
        for ev in engine.update(frame):
            if ev.phase == "fire": 執行綁定的動作(ev.name, ev.hand)

一格的流程：分配左右手 → 每隻手算一次幾何（:class:`HandGeometry`）與姿勢 → 雙手偵測器 → 單手偵測器。
只有「有開的手勢」用到的偵測器會跑（``enabled``；None＝全部，練習模式用）。

觸發的規矩（避免一個動作觸發好幾個手勢）：
- 每個手勢自己的冷卻（參數 ``cooldown``，左右手分開算）；
- 同一隻手觸發後 ``refractory`` 秒內不再觸發別的，而且那隻手所有偵測器的進度歸零；
- 觸發過的靜態姿勢要放掉再做才會再觸發。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Iterable

from ..detector import DetectorConfig
from .catalog import BY_ID, catalog, params_for
from .custom import CustomError, CustomGesture, CustomStore, MotionModel, PoseModel, Segmenter, ext5, trajectory
from .finger_swipes import FingerSwipes, mask_of
from .frame import Frame, GestureEvent, Hand
from .geometry import HandGeometry
from .motions import Circle, ClutchMotions, PinchDrag, VSwipe, Wave
from .poses import POSES
from .recorder import Recorder
from .tracking import PoseHold, Slot
from .twohands import TWO_HOLDS, ZOOM, TwoHold, Zoom

_DET = DetectorConfig()


def _d(name: str, default):
    return getattr(_DET, name, default)


@dataclass(frozen=True)
class EngineConfig:
    mirrored: bool = True             # 畫面已經鏡像（自拍視角）：MediaPipe 的 Left／Right 就是使用者的左右手；沒鏡像就對調
    lost_grace: float = _d("lost_grace", 0.25)    # 手消失幾秒內不算離開（模糊掉格）
    flicker_grace: float = 0.15       # 姿勢短暫判不出來／判錯幾秒內不算放掉
    confirm: float = 0.1              # 姿勢要連續出現多久才送 start
    pose_still: float = 0.5           # 停住的姿勢容許晃多少（手掌單位）
    progress_interval: float = 0.1    # hold 進度事件最多多久送一次
    refractory: float = 0.5           # 同一隻手觸發後多久內不再觸發別的
    arm_hold: float = _d("arm_hold", 0.5)
    arm_window: float = _d("arm_window", 2.0)
    clutch_still: float = _d("still_tolerance", 0.25)
    clutch_cooldown: float = _d("cooldown", 0.8)
    smoothing: float = _d("smoothing", 0.6)
    require_thumb: bool = _d("require_thumb", True)
    teleport_speed: float = 8.0       # 畫面高度／秒：一格之間快過這個＝追蹤跳到別的東西上
    min_hand_score: float = 0.0       # 低於這個信心的手當作沒看到
    overrides: dict = field(default_factory=dict)  # {"pose.fist": {"hold": 1.0}}


class CustomMotions:
    """自訂動作：:class:`Segmenter` 切出一段 → 跟每個有開的自訂動作比 DTW → 最像而且在門檻內就觸發。"""

    def __init__(self, cfg: EngineConfig) -> None:
        self.seg = Segmenter(lost_grace=cfg.lost_grace)
        self.names: tuple[str, ...] = ()

    def reset(self) -> None:
        self.seg.reset()

    def consumed_by_fire(self, t: float, slot: Slot, ctx, own: bool) -> None:
        if not own:
            self.seg.reset()

    def update(self, t: float, slot: Slot, ctx) -> None:
        g = slot.geom
        if slot.teleport:
            self.seg.reset()
            return
        s = self.seg.update(t, g.center, g.palm, ext5(g), slot.label)
        if s is not None:
            self._match(t, s, slot, ctx)

    def missing(self, t: float, slot: Slot, ctx) -> None:
        s = self.seg.missing(t)
        if s is not None:
            self._match(t, s, slot, ctx)

    def _match(self, t: float, seg, slot: Slot, ctx) -> None:
        if seg.reason == "too_long" or len(seg.points) < 3:
            return
        traj = None
        best = None
        for m in ctx.motion_models:
            if not m.plausible(seg, ctx.cfg.arm_hold):
                continue
            if traj is None:
                traj = trajectory(seg)
            d = m.distance(traj)
            if d <= m.threshold and (best is None or d / m.threshold < best[1]):
                best = (m, d / m.threshold, d)
        if best is not None:
            m, rel, d = best
            ctx.fire(t, m.g.gesture_id, slot.name, max(0.5, 1.0 - 0.5 * rel), {"distance": round(d, 3)}, owner=self)


class GestureEngine:
    def __init__(self, config: EngineConfig | None = None, custom_dir: str | Path | None = None,
                 enabled: Iterable[str] | None = None) -> None:
        self.cfg = config or EngineConfig()
        self.store = CustomStore(custom_dir) if custom_dir is not None else None
        self.custom: dict[str, CustomGesture] = {}
        self.custom_errors: list[str] = []
        self.slots = {"left": Slot("left"), "right": Slot("right")}
        self._dets = {name: self._new_dets() for name in self.slots}
        self._two = [TwoHold("two.both_open"), TwoHold("two.both_fists"), Zoom()]
        self._enabled: frozenset[str] | None = None
        self._params: dict[str, dict] = {}
        self._cooldown: dict[tuple[str, str], float] = {}
        self._events: list[GestureEvent] = []
        self.recorder: Recorder | None = None
        self.last_fire: GestureEvent | None = None
        self.t = 0.0
        self.pose_models: list[PoseModel] = []
        self.motion_models: list[MotionModel] = []
        if self.store is not None:
            self._load_store()
        self.set_enabled(enabled)

    def _new_dets(self) -> dict:
        return {"hold": PoseHold(), "clutch": ClutchMotions(), "circle": Circle(), "wave": Wave(),
                "vswipe": VSwipe(), "fingers": FingerSwipes(), "pinch": PinchDrag(), "custom": CustomMotions(self.cfg)}

    # ------------------------------------------------------------ 設定

    def set_enabled(self, names: Iterable[str] | None) -> None:
        """只評估這些手勢（綁了動作的那些）；None＝全部。不認得的 id 會被忽略。"""
        self._enabled = None if names is None else frozenset(names)
        self._refresh()

    def set_overrides(self, overrides: dict) -> None:
        self.cfg = replace(self.cfg, overrides=dict(overrides))
        self._refresh()

    def set_config(self, config: EngineConfig) -> None:
        """整個換掉設定（設定檔重新載入時）；進行中的手勢不中斷。"""
        self.cfg = config
        self._refresh()

    @property
    def enabled(self) -> list[str]:
        return [g for g in self.all_ids() if self.on(g)]

    def all_ids(self) -> list[str]:
        return [*BY_ID, *self.custom]

    def on(self, gid: str) -> bool:
        if self._enabled is None:
            return gid in BY_ID or gid in self.custom
        return gid in self._enabled and (gid in BY_ID or gid in self.custom)

    def p(self, gid: str) -> dict:
        p = self._params.get(gid)
        if p is None:
            c = self.custom.get(gid)
            p = params_for(gid, self.cfg.overrides, c.params if c is not None else None)
            self._params[gid] = p
        return p

    def _refresh(self) -> None:
        self._params = {}
        self.pose_models = [PoseModel(g) for gid, g in self.custom.items() if g.kind == "pose" and self.on(gid)]
        self.motion_models = [MotionModel(g) for gid, g in self.custom.items() if g.kind == "motion" and self.on(gid)]
        motion_ids = tuple(m.g.gesture_id for m in self.motion_models)
        for dets in self._dets.values():
            dets["custom"].names = motion_ids
        any_pose = any(self.on(g) for g in POSES) or bool(self.pose_models)
        sample = self._dets["left"]
        self._active = [k for k, d in sample.items()
                        if (k == "hold" and any_pose) or (k != "hold" and any(self.on(n) for n in d.names))]
        self._two_active = [d for d in self._two if any(self.on(n) for n in d.names)]
        self._suppress = {pose: gid for gid, pose in TWO_HOLDS.items() if self.on(gid)}
        self._zoom_on = any(self.on(n) for n in ZOOM)

    # ------------------------------------------------------------ 自訂手勢

    def _load_store(self) -> None:
        items, errors = self.store.load_all()
        self.custom = {g.gesture_id: g for g in items}
        self.custom_errors = errors

    def reload_custom(self) -> list[str]:
        """重新讀自訂手勢資料夾；回傳讀不了的檔案的錯誤訊息。"""
        if self.store is not None:
            self._load_store()
            self._refresh()
        return self.custom_errors

    def add_custom(self, g: CustomGesture, save: bool = True) -> None:
        if save and self.store is not None:
            self.store.save(g)
        self.custom[g.gesture_id] = g
        self._refresh()

    def rename_custom(self, gid: str, name: str) -> CustomGesture:
        """改自訂手勢的名字（只改顯示的名字；id、檔名、綁定都不變）。"""
        key = gid if gid.startswith("custom.") else f"custom.{gid}"
        g = self.custom.get(key)
        if g is None:
            raise CustomError(f"沒有這個自訂手勢：{gid!r}")
        name = (name or "").strip()
        if not name:
            raise CustomError("要給這個手勢一個名字")
        old = g.name
        g.name = name
        if self.store is not None:
            try:
                self.store.save(g)
            except OSError:
                g.name = old
                raise
        return g

    def delete_custom(self, gid: str) -> bool:
        key = gid if gid.startswith("custom.") else f"custom.{gid}"
        g = self.custom.pop(key, None)
        if g is None:
            return False
        if self.store is not None:
            self.store.delete(g.id)
        self._refresh()
        return True

    def start_recording(self, kind: str, name: str, **kw) -> Recorder:
        """開始錄一個自訂手勢。錄的期間 :meth:`update` 不送任何手勢事件（不會誤觸動作）。"""
        self.recorder = Recorder(kind, name, existing=list(self.custom.values()), mirrored=self.cfg.mirrored, **kw)
        self.reset()
        return self.recorder

    def cancel_recording(self) -> None:
        self.recorder = None
        self.reset()

    def finish_recording(self, save: bool = True) -> CustomGesture:
        """完成錄製：做出定義、存檔、立刻可以用（``enabled`` 是 None 時）。衝突時丟 RecordingError、繼續錄。"""
        if self.recorder is None:
            raise CustomError("現在沒有在錄")
        g = self.recorder.finish()
        self.recorder = None
        self.add_custom(g, save=save)
        self.reset()
        return g

    def catalog(self) -> list[dict]:
        return catalog(self.custom.values())

    # ------------------------------------------------------------ 每一格

    def reset(self) -> None:
        for name, slot in self.slots.items():
            slot.reset()
            for d in self._dets[name].values():
                d.reset()
        for d in self._two:
            d.reset()
        self._cooldown.clear()

    def interrupt(self, hand: str, t: float) -> None:
        """這隻手在做別的事（例如捏住操作工具列，``gestures/navigator.py``）：它進行中的武裝、停住、準備全部作廢，
        就像別的手勢剛觸發了一樣（``consumed_by_fire``），但不觸發任何東西、不進冷卻。
        不然「張開手舉起來（武裝了）→ 捏住選一個 → 放開 → 把手移開」的最後那一下會被當成滑動，一個動作做了兩件事。"""
        slot = self.slots.get(hand)
        if slot is None:
            return
        for d in self._dets[hand].values():
            d.consumed_by_fire(t, slot, self, False)

    def emit(self, name: str, hand: str, conf: float, phase: str, data: dict, t: float) -> None:
        self._events.append(GestureEvent(name, hand, conf, phase, data, t))

    def fire(self, t: float, name: str, hand: str, conf: float, data: dict, owner=None,
             hands: tuple[str, ...] | None = None) -> bool:
        # 冷卻是「這個手勢 × 這隻手」：左手剛握拳，不會擋到右手握拳
        key = (name, hand)
        if not self.on(name) or t < self._cooldown.get(key, -math.inf):
            return False
        slots = [self.slots[h] for h in (hands or (hand,))]
        if any(t < s.refractory_until for s in slots):
            return False
        self._cooldown[key] = t + float(self.p(name).get("cooldown", 0.8))
        ev = GestureEvent(name, hand, conf, "fire", data, t)
        self._events.append(ev)
        self.last_fire = ev
        for s in slots:
            s.refractory_until = t + self.cfg.refractory
            for d in self._dets[s.name].values():
                d.consumed_by_fire(t, s, self, d is owner)
        for d in self._two:
            d.consumed_by_fire(t, self, d is owner)
        return True

    def _side(self, h: Hand) -> str:
        s = "left" if h.handedness.lower().startswith("l") else "right"
        if not self.cfg.mirrored:
            s = "right" if s == "left" else "left"
        return s

    def _assign(self, frame: Frame) -> dict[str, Hand | None]:
        out: dict[str, Hand | None] = {"left": None, "right": None}
        hands = [h for h in frame.hands if h.score >= self.cfg.min_hand_score][:2]
        if len(hands) == 1:
            out[self._side(hands[0])] = hands[0]
        elif len(hands) == 2:
            s0, s1 = self._side(hands[0]), self._side(hands[1])
            if s0 != s1:
                out[s0], out[s1] = hands[0], hands[1]
            else:
                # 兩隻手被標成同一邊（MediaPipe 偶爾會）：照上一格的位置分；沒有上一格就照畫面左右
                xs = [h.landmarks[9][0] * frame.aspect for h in hands]
                ys = [h.landmarks[9][1] for h in hands]
                lc, rc = self.slots["left"].last_center, self.slots["right"].last_center
                if lc is not None and rc is not None:
                    keep = (math.hypot(xs[0] - lc[0], ys[0] - lc[1]) + math.hypot(xs[1] - rc[0], ys[1] - rc[1])
                            <= math.hypot(xs[0] - rc[0], ys[0] - rc[1]) + math.hypot(xs[1] - lc[0], ys[1] - lc[1]))
                else:
                    keep = (xs[0] <= xs[1]) == self.cfg.mirrored
                out["left"], out["right"] = (hands[0], hands[1]) if keep else (hands[1], hands[0])
        return out

    def _present(self, t: float, slot: Slot, hand: Hand, aspect: float) -> None:
        cfg = self.cfg
        g = HandGeometry(hand, aspect)
        gap = slot.gap(t)
        slot.gap_before = gap
        if gap > cfg.lost_grace:
            slot.classifier.reset()
            slot.prev_raw = None
        c = g.center
        slot.teleport = False
        if slot.prev_raw is not None:
            pt, px, py = slot.prev_raw
            dt = t - pt
            if dt > 0 and math.hypot(c[0] - px, c[1] - py) / dt > cfg.teleport_speed:
                slot.teleport = True
        slot.prev_raw = (t, c[0], c[1])
        slot.geom = g
        slot.present = True
        slot.last_seen = t
        slot.missing_since = None
        slot.last_center = c
        slot.score = hand.score
        # 姿勢一律分類（約 20 µs）：沒綁任何手勢時，手勢盒／練習模式的快照也看得到現在比的是什麼
        label, conf = slot.classifier.classify(g)
        slot.rule_label = label
        if label is None and self.pose_models:
            left = slot.name == "left"
            v = g.canonical(left)
            best = None
            for m in self.pose_models:
                d = m.distance(v)
                if d <= m.threshold and (best is None or d / m.threshold < best[1]):
                    best = (m, d / m.threshold)
            if best is not None:
                label, conf = best[0].g.gesture_id, max(0.5, 1.0 - 0.5 * best[1])
        slot.label, slot.conf = label, conf
        slot.pinched = slot.classifier.pinched

    def _missing(self, t: float, slot: Slot) -> None:
        slot.present = False
        if slot.missing_since is None:
            slot.missing_since = t
        if slot.gap(t) > self.cfg.lost_grace:
            slot.label = None
            slot.rule_label = None
            slot.pinched = False
            slot.geom = None
            slot.classifier.reset()

    def update(self, frame: Frame) -> list[GestureEvent]:
        """餵一格畫面，回傳這一格的事件（通常是空的）。``frame.t`` 要單調遞增。"""
        t = frame.t
        if t < self.t - 1e-6:
            self.reset()  # 時間倒退＝換了一個來源（鏡頭重開）：所有進行中的手勢作廢
        self.t = t
        self._events = []
        assigned = self._assign(frame)
        for name, slot in self.slots.items():
            h = assigned[name]
            if h is None:
                self._missing(t, slot)
            else:
                self._present(t, slot, h, frame.aspect)
        if self.recorder is not None:
            self.recorder.feed(frame)
            return []
        left, right = self.slots["left"], self.slots["right"]
        for d in self._two_active:
            d.update(t, left, right, self)
        zoom = self._two[2]
        for name, slot in self.slots.items():
            dets = self._dets[name]
            other = right if slot is left else left
            if not slot.present:
                for k in self._active:
                    dets[k].missing(t, slot, self)
                continue
            for k in self._active:
                d = dets[k]
                if k == "hold":
                    sup = slot.label in self._suppress and other.present and other.label == slot.label
                    if slot.label == "pose.pinch" and self._zoom_on and other.present and other.pinched:
                        sup = True
                    d.update(t, slot, self, suppressed=sup)
                elif k == "pinch":
                    blocked = self._zoom_on and (zoom.active or (other.present and other.pinched))
                    d.update(t, slot, self, blocked=blocked)
                else:
                    d.update(t, slot, self)
        return self._events

    # ------------------------------------------------------------ 給 UI

    def snapshot(self) -> dict:
        """現在的樣子（給手勢盒、練習模式畫）：每隻手的姿勢、停住進度、武裝狀態、拖曳、縮放、錄製進度。"""
        t = self.t
        hands = []
        for name, s in self.slots.items():
            d: dict = {"hand": name, "present": bool(s.present and s.geom is not None)}
            if d["present"]:
                g = s.geom
                d.update(pose=s.label, confidence=round(s.conf, 3),
                         center=[round(v, 4) for v in g.center_norm], palm=round(g.palm, 4),
                         fingers={f: round(v, 3) for f, v in g.ext.items()}, pinched=s.pinched,
                         mask=mask_of(s.classifier.states))  # 四根手指的組合（"1100"）；有一根不確定＝None
            dets = self._dets[name]
            hold = dets["hold"]
            if "hold" in self._active and hold.cur is not None and hold.started:
                hp = float(self.p(hold.cur).get("hold", 0.6))
                d["hold"] = {"name": hold.cur, "progress": round(min(1.0, (t - hold.start) / hp), 3),
                             "fired": hold.fired}
            if "clutch" in self._active:
                d["clutch"] = dets["clutch"].snapshot(t, self)
            if "fingers" in self._active:
                fs = dets["fingers"].snapshot(t, self)
                if fs is not None:
                    d["finger_swipe"] = fs  # 手指組合：停住中（progress）或準備好了（可以滑）
            pd = dets["pinch"]
            if "pinch" in self._active and pd.state == "active":
                d["drag"] = pd.data()
            hands.append(d)
        out: dict = {"t": round(t, 4), "hands": hands,
                     "last": self.last_fire.to_dict() if self.last_fire else None}
        zoom = self._two[2]
        if zoom.active:
            out["zoom"] = {"ratio": round(zoom.ratio, 3)}
        for d in self._two_active:
            if isinstance(d, TwoHold) and d.active and d.started:
                out.setdefault("two", []).append(
                    {"name": d.gid, "progress": round(min(1.0, (t - d.start) / self.p(d.gid)["hold"]), 3)})
        if self.recorder is not None:
            out["recording"] = self.recorder.status()
        return out
