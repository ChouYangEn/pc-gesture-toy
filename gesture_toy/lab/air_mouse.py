"""實驗室：空中滑鼠——食指尖移動電腦的游標、捏一下＝左鍵。**測試中、預設關**（``[air_mouse] enabled``）。

純 Python 的狀態機（tests/test_air_mouse.py 用合成的軌跡與 :class:`~gesture_toy.platform.mouse.DryRunMouse` 測）；
真的動游標的只有 ``platform/mouse.py``。runtime 每一格呼叫 :meth:`AirMouse.update`。

怎麼對應：
- **位置**：鏡頭畫面中間那一塊（四周各扣 ``margin_x``／``margin_y``）對到整個主螢幕；1€ 濾波（``min_cutoff``、``beta``）去抖。
  ``acceleration`` 是 off 時「手指在哪、游標就在哪」；low／high 改成像滑鼠那樣看位移，慢的時候更準、快的時候走更遠。
- **捏一下**（大拇指碰食指，很快放開、幾乎沒動）＝左鍵點一下；**捏住**（超過 ``CLICK_MAX`` 秒或捏著移動）＝按住拖曳，放開＝放開。
  捏的時候食指會往大拇指靠：一開始靠近，游標就先定住，點的位置才不會被拖走。
- ``right_click``：大拇指碰**中指**（食指沒碰）＝右鍵點一下（不能拖）。
- ``scroll``：比**食指＋中指**（其他收起）上下移動＝捲動（不穩，預設關）。

安全（這些數字刻意不給調）：
- 停下來的方法：全域快捷鍵（預設 Ctrl+Alt+M，開著的時候 **Esc** 也是）、**雙手張開停住**、網頁上的按鈕、
  手不見 ``lost_stop`` 秒自動停、手勢鎖鎖上時停。停的時候一定先放開按著的鍵。
- 手剛進畫面（< ``SETTLE`` 秒）、手在畫面邊上（``EDGE_BAND``：正在進來或離開）的捏一律不點；
  點擊會等 ``COMMIT`` 秒才真的送出，這段時間手不見了就取消。
- 點擊頻率上限：兩次之間至少 ``CLICK_GAP`` 秒（拖曳的按下也算一次）。
"""

from __future__ import annotations

import logging
import math
import threading
from dataclasses import dataclass
from typing import Mapping

from ..gestures.library.tracking import OneEuro
from ..gestures.navigator import HandSample

log = logging.getLogger(__name__)

HAND_CHOICES = ("any", "left", "right")
ACCELERATIONS = ("off", "low", "high")

SETTLE = 0.4        # 手要先在畫面裡這麼久，捏才會點
EDGE_BAND = 0.04    # 指尖或手掌中心離畫面邊這麼近（比例）＝正在進來或離開：不點
CLICK_MAX = 0.35    # 捏住這麼短之內放開＝點一下；更久＝拖曳
DRAG_MOVE = 0.3     # 捏著移動超過這麼多個手掌＝拖曳
CLICK_GAP = 0.35    # 兩次點擊之間至少隔這麼久（秒）
COMMIT = 0.1        # 點擊等這麼久才送出（手不見了就取消）
SCROLL_STEP = 0.25  # 捲動：手移動幾個手掌＝滾一格
MAX_SCROLL = 3      # 一格畫面最多滾幾格
OWNER_GRACE = 0.5   # 「任何一隻手」：原本那隻手消失這麼久才換另一隻
MOVE_EPS = 1e-4     # 游標變這麼少就不送

# 加速：速度（主螢幕寬度／秒）從 A_V_LO 到 A_V_HI，倍率從 lo 平滑變到 hi
AIR_ACCEL = {"low": (0.6, 1.8), "high": (0.5, 2.8)}
A_V_LO, A_V_HI = 0.05, 1.2


@dataclass(frozen=True)
class AirMouseConfig:
    enabled: bool = False          # 實驗室功能要先打開，快捷鍵、按鈕才會啟動它
    hand: str = "any"              # any｜left｜right
    margin_x: float = 0.15         # 鏡頭畫面左右各扣多少（比例）不用
    margin_y: float = 0.15         # 上下各扣多少
    min_cutoff: float = 1.0        # 1€：越小越穩（但越黏）
    beta: float = 2.0              # 1€：越大，快的時候越跟手
    acceleration: str = "off"      # off｜low｜high
    right_click: bool = True       # 大拇指碰中指＝右鍵
    scroll: bool = False           # 食指＋中指上下＝捲動（不穩，預設關）
    lost_stop: float = 3.0         # 手不見幾秒自動停
    hotkey: tuple[str, ...] = ("ctrl", "alt", "m")  # 開／關；[] 不註冊


def region_map(tip: tuple[float, float], margin_x: float, margin_y: float) -> tuple[float, float]:
    """鏡頭畫面上的正規化座標 → 主螢幕上的 0～1（中間那一塊對到整個螢幕，外面的夾在邊上）。"""
    u = (tip[0] - margin_x) / max(1e-6, 1 - 2 * margin_x)
    v = (tip[1] - margin_y) / max(1e-6, 1 - 2 * margin_y)
    return min(1.0, max(0.0, u)), min(1.0, max(0.0, v))


def air_gain(speed: float, mode: str) -> float:
    lohi = AIR_ACCEL.get(mode)
    if lohi is None:
        return 1.0
    lo, hi = lohi
    k = min(1.0, max(0.0, (speed - A_V_LO) / (A_V_HI - A_V_LO)))
    k = k * k * (3 - 2 * k)
    return lo + (hi - lo) * k


def near_edge(s: HandSample) -> bool:
    for x, y in (s.tip, s.center):
        if min(x, y, 1 - x, 1 - y) < EDGE_BAND:
            return True
    return False


class AirMouse:
    def __init__(self, cfg: AirMouseConfig | None = None, mouse=None) -> None:
        from ..platform.mouse import DryRunMouse

        self.cfg = cfg or AirMouseConfig()
        self.mouse = mouse or DryRunMouse()
        self.active = False
        self.reason = ""
        self._lock = threading.RLock()
        self._reset(0.0)

    def _reset(self, t: float | None) -> None:
        self.started_at = t  # None＝第一格進來時才開始算（鏡頭的時鐘不一定跟呼叫 start 的人一樣）
        self.owner: str | None = None
        self.seen_since: float | None = None
        self.last_seen: float | None = None
        self.filter = OneEuro(self.cfg.min_cutoff, self.cfg.beta)
        self.cursor: tuple[float, float] | None = None
        self.prev_uv: tuple[float, float] | None = None
        self.prev_t: float | None = None
        self.press: dict | None = None
        self.dragging = False
        self.pending: tuple[float, str] | None = None
        self.last_click = -math.inf
        self.scroll_ref: float | None = None

    # ------------------------------------------------------------ 開關

    def set_config(self, cfg: AirMouseConfig) -> None:
        with self._lock:
            self.cfg = cfg
            self.filter.min_cutoff, self.filter.beta = cfg.min_cutoff, cfg.beta

    def start(self, t: float | None = None) -> bool:
        with self._lock:
            if self.active:
                return False
            self._reset(t)
            self.active = True
            self.reason = ""
            return True

    def stop(self, t: float, reason: str) -> dict | None:
        """停下來：先放開按著的鍵。沒在跑回 None。"""
        with self._lock:
            if not self.active:
                return None
            self._release_all()
            self.active = False
            self.reason = reason
            self._reset(t)
            log.info("空中滑鼠停了（%s）", reason)
            return {"op": "stop", "reason": reason}

    def _release_all(self) -> None:
        if self.dragging:
            self.dragging = False
            try:
                self.mouse.button("left", False)
            except Exception:  # noqa: BLE001 — 放開失敗也要繼續停下來
                log.exception("放開滑鼠左鍵失敗")
        self.press = None
        self.pending = None

    def public(self) -> dict:
        return {"active": self.active, "reason": self.reason, "hand": self.owner,
                "cursor": [round(self.cursor[0], 4), round(self.cursor[1], 4)] if self.cursor else None,
                "dragging": self.dragging, "mouse": getattr(self.mouse, "name", "")}

    # ------------------------------------------------------------ 每一格

    def _pick(self, t: float, samples: Mapping[str, HandSample]) -> tuple[str | None, HandSample | None]:
        want = self.cfg.hand
        if want in ("left", "right"):
            return want, samples.get(want)
        if self.owner in samples:
            return self.owner, samples[self.owner]
        if self.owner is not None and self.last_seen is not None and t - self.last_seen <= OWNER_GRACE:
            return self.owner, None  # 原本那隻手剛掉格：先等它
        for h in ("right", "left"):
            if h in samples:
                return h, samples[h]
        return None, None

    def update(self, t: float, samples: Mapping[str, HandSample]) -> list[dict]:
        """一格：移動游標、點擊、拖曳、捲動。回傳給畫面的事件（移動不回）。滑鼠出錯就停下來。"""
        with self._lock:
            if not self.active:
                return []
            out: list[dict] = []
            try:
                self._update(t, samples, out)
            except Exception as exc:  # noqa: BLE001 — 動不了游標（例如 macOS 還沒做）：停下來、說為什麼
                log.exception("空中滑鼠出錯")
                stopped = self.stop(t, f"error: {exc}")
                if stopped:
                    out.append(stopped)
            return out

    def _update(self, t: float, samples: Mapping[str, HandSample], out: list[dict]) -> None:
        cfg = self.cfg
        if self.started_at is None:
            self.started_at = t
        hand, s = self._pick(t, samples)
        if s is None:
            if self.dragging:  # 手不見了：鍵絕對不能一直按著
                self.dragging = False
                self.mouse.button("left", False)
                out.append({"op": "up", "reason": "lost"})
            self.press = None
            if self.pending is not None:
                self.pending = None
                out.append({"op": "click_cancelled", "reason": "lost"})
            self.scroll_ref = None
            since = self.last_seen if self.last_seen is not None else self.started_at
            if t - since > cfg.lost_stop:
                stopped = self.stop(t, "lost")
                if stopped:
                    out.append(stopped)
            return
        if self.last_seen is None or t - self.last_seen > OWNER_GRACE or hand != self.owner:
            self.seen_since = t  # 剛進畫面（或換手）：重新等它穩住
            self.filter.reset()
            self.prev_uv = None
        self.owner = hand
        self.last_seen = t
        can_click = t - (self.seen_since if self.seen_since is not None else t) >= SETTLE and not near_edge(s)

        if self.pending is not None and t >= self.pending[0]:
            which = self.pending[1]
            self.pending = None
            if can_click and t - self.last_click >= CLICK_GAP:
                self.mouse.click(which)
                self.last_click = t
                out.append({"op": "click", "button": which})
            else:
                out.append({"op": "click_cancelled", "reason": "edge" if near_edge(s) else "rate"})

        uv = self.filter(t, region_map(s.tip, cfg.margin_x, cfg.margin_y))
        if self.press is not None:
            self._pressed(t, s, uv, can_click, out)
        elif s.pinching or (cfg.right_click and s.middle_pinch):
            which = "left" if s.pinching else "right"
            self.press = {"button": which, "t0": t, "tip0": s.tip, "palm": max(s.palm, 1e-3),
                          "blocked": not can_click, "cursor0": self.cursor}
            self.scroll_ref = None
        elif cfg.scroll and s.two_up:
            self._scroll(s, out)
        else:
            self.scroll_ref = None
            if not s.closing:  # 食指往大拇指靠的時候先定住：點的位置不會被拖走
                self._follow(t, uv)
        self.prev_uv, self.prev_t = uv, t

    def _follow(self, t: float, uv: tuple[float, float]) -> None:
        mode = self.cfg.acceleration
        if mode not in AIR_ACCEL or self.cursor is None or self.prev_uv is None or self.prev_t is None:
            target = uv
        else:
            dt = max(1e-3, t - self.prev_t)
            du, dv = uv[0] - self.prev_uv[0], uv[1] - self.prev_uv[1]
            g = air_gain(math.hypot(du, dv) / dt, mode)
            target = (min(1.0, max(0.0, self.cursor[0] + du * g)), min(1.0, max(0.0, self.cursor[1] + dv * g)))
        self._move(target)

    def _move(self, target: tuple[float, float]) -> None:
        if self.cursor is None or abs(target[0] - self.cursor[0]) > MOVE_EPS or abs(target[1] - self.cursor[1]) > MOVE_EPS:
            self.mouse.move(target[0], target[1])
            self.cursor = target

    def _pressed(self, t: float, s: HandSample, uv, can_click: bool, out: list[dict]) -> None:
        p = self.press
        which = p["button"]
        held = s.pinching if which == "left" else s.middle_pinch
        if held:
            if which != "left" or p["blocked"]:
                return
            moved = math.hypot((s.tip[0] - p["tip0"][0]) * 4 / 3, s.tip[1] - p["tip0"][1]) / p["palm"]
            if not self.dragging and (moved > DRAG_MOVE or t - p["t0"] > CLICK_MAX):
                if not can_click or t - self.last_click < CLICK_GAP:
                    p["blocked"] = True
                    return
                self.dragging = True
                self.last_click = t
                p["drag_tip"] = s.tip
                p["drag_cursor"] = self.cursor or region_map(s.tip, self.cfg.margin_x, self.cfg.margin_y)
                self.mouse.button("left", True)
                out.append({"op": "down", "button": "left"})
            if self.dragging:
                cfg = self.cfg
                du = (s.tip[0] - p["drag_tip"][0]) / max(1e-6, 1 - 2 * cfg.margin_x)
                dv = (s.tip[1] - p["drag_tip"][1]) / max(1e-6, 1 - 2 * cfg.margin_y)
                c0 = p["drag_cursor"]
                self._move((min(1.0, max(0.0, c0[0] + du)), min(1.0, max(0.0, c0[1] + dv))))
            return
        # 放開了
        self.press = None
        if self.dragging:
            self.dragging = False
            self.mouse.button("left", False)
            out.append({"op": "up", "button": "left"})
            return
        if not p["blocked"] and t - p["t0"] <= CLICK_MAX:
            self.pending = (t + COMMIT, which)

    def _scroll(self, s: HandSample, out: list[dict]) -> None:
        y = s.tips2[1]
        if self.scroll_ref is None:
            self.scroll_ref = y
            return
        step = SCROLL_STEP * max(s.palm, 1e-3)
        q = -(y - self.scroll_ref) / step  # 手往上（y 變小）＝往上捲
        n = int(q + math.copysign(1e-9, q))  # 剛好一整格的時候浮點數別少算一格
        if n:
            n = max(-MAX_SCROLL, min(MAX_SCROLL, n))
            self.mouse.scroll(n)
            self.scroll_ref -= n * step
            out.append({"op": "scroll", "notches": n})
