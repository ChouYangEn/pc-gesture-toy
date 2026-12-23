"""實驗室：空中滑鼠——食指尖移動電腦的游標、捏一下＝左鍵。**測試中、預設關**（``[air_mouse] enabled``）。

純 Python 的狀態機（tests/test_air_mouse.py 用合成的軌跡與 :class:`~gesture_toy.platform.mouse.DryRunMouse` 測）；
真的動游標的只有 ``platform/mouse.py``。runtime 每一格呼叫 :meth:`AirMouse.update`。

三個狀態（:attr:`AirMouse.status`）：
- ``off``：關著。只有明確的「停」會回到這裡（下面「安全」）。
- ``active``：手在畫面裡、穩住了，游標跟著食指走、捏會點。
- ``paused``：還開著，但不動、不點——手不見了（或指尖出了畫面）、或手剛回來還在等它穩住。剛開始也是 paused（等手）。
  **手不見不會關掉**：放下手休息、換個位置，手回來就接著用（``idle_off`` 分鐘可以選擇很久沒手就關，預設 0＝不關）。

怎麼對應：
- **範圍**：鏡頭畫面中間那一塊（四周各扣 ``margin_x``／``margin_y``）＝整個主螢幕的大小；1€ 濾波（``min_cutoff``、``beta``）去抖。
- ``mapping = "relative"``（預設，像滑鼠）：看手的**位移**。手回來（每一次暫停之後）先等 ``SETTLE`` 秒，再從**游標現在的位置**
  接著走（從平台層讀游標在哪：暫停時用真的滑鼠移過也接得上），不會跳到「指的地方」。指尖走到範圍的邊、游標還沒到螢幕邊＝
  「到邊了」：放下手再回來接著移（像滑鼠移到滑鼠墊的邊，拿起來放回中間）。``acceleration`` low／high：慢的時候更準、快的時候走更遠。
- ``mapping = "absolute"``：手指在哪、游標就在哪（不加速）；手回來穩住之後跳到指的地方。
- **捏一下**（大拇指碰食指，很快放開、幾乎沒動）＝左鍵點一下；**捏住**（超過 ``CLICK_MAX`` 秒或捏著移動）＝按住拖曳，放開＝放開。
  捏的時候食指會往大拇指靠：一開始靠近，游標就先定住，點的位置才不會被拖走。
- ``right_click``：大拇指碰**中指**（食指沒碰）＝右鍵點一下（不能拖）。
- ``scroll``：比**食指＋中指**（其他收起）上下移動＝捲動（不穩，預設關）。

安全（這些數字刻意不給調）：
- 停下來（``off``）的方法：全域快捷鍵（預設 Ctrl+Alt+M，開著的時候 **Esc** 也是）、**雙手張開停住**、網頁上的按鈕、
  手勢鎖鎖上、設定裡關掉、錄手勢、結束、滑鼠送不出去（runtime 另外：鏡頭關了）。停的時候一定先放開按著的鍵。
- 手不見的那一格：**馬上**放開按著的鍵（拖曳到一半＝放開）、取消還沒送出的點擊；游標留在原地。
  不見超過 ``BLIP`` 秒才算暫停（追蹤閃一下不用重新等穩住）；回來的那一格如果還捏著，那一次捏不算。
- 手剛進畫面或剛回來（< ``SETTLE`` 秒）：不動、不點；帶著捏回來的那一次捏不算，放開再捏才算。
  手在畫面邊上（``EDGE_BAND``：正在進來或離開）的捏一律不點，畫面上同時提醒「快出畫面了」（提醒的地方＝不點的地方）。
  點擊會等 ``COMMIT`` 秒才真的送出，這段時間手不見了就取消。
- 點擊頻率上限：一「組」點擊之間至少 ``CLICK_GAP`` 秒（拖曳的按下也算一次）。一組＝一下，或**連點兩下**：
  第二下在系統的「連按兩下」時間內（``Mouse.double_click_time``，Windows 的 ``GetDoubleClickTime``）送在**跟第一下同一個點**，
  Windows 才認得是雙擊；第三下一定是新的一組、要等 ``CLICK_GAP``。
- 點太快了：``BURST_WINDOW`` 秒內最多按下 ``BURST_DOWNS`` 次，再多的那一下不送、自動暫停一下（``BURST_PAUSE``＋``SETTLE``），
  畫面上說「點太快了，先暫停一下」。
"""

from __future__ import annotations

import logging
import math
import threading
from collections import deque
from dataclasses import dataclass
from typing import Mapping

from ..gestures.library.tracking import OneEuro
from ..gestures.navigator import HandSample

log = logging.getLogger(__name__)

HAND_CHOICES = ("any", "left", "right")
ACCELERATIONS = ("off", "low", "high")
MAPPINGS = ("relative", "absolute")

SETTLE = 0.4        # 手（重新）進畫面後先等這麼久：不動、不點（之後才接著移、捏才會點）
EDGE_BAND = 0.04    # 指尖或手掌中心離畫面邊這麼近（比例）＝正在進來或離開：不點、提醒「快出畫面了」
HINT_HOLD = 0.4     # 提醒出現後至少留這麼久（秒）：在邊上晃不要一直閃
SCREEN_EDGE = 0.002  # 游標離螢幕邊這麼近＝已經在邊上（不用提醒「到邊了」）
CLICK_MAX = 0.35    # 捏住這麼短之內放開＝點一下；更久＝拖曳
DRAG_MOVE = 0.3     # 捏著移動超過這麼多個手掌＝拖曳
CLICK_GAP = 0.35    # 兩組點擊之間至少隔這麼久（秒）；一組＝一下，或連點兩下的兩下
DOUBLE_DEFAULT = 0.5  # 系統的「連按兩下」時間讀不到時用這個（秒；Windows 預設 500 ms）
DOUBLE_MIN, DOUBLE_MAX = 0.1, 1.0  # 讀到的時間夾在這之間（怪數字也不會變成連點機）
BURST_DOWNS = 6     # BURST_WINDOW 秒內最多按下這麼多次（點擊、拖曳的按下都算）
BURST_WINDOW = 3.0
BURST_PAUSE = 1.0   # 點太快了：先停這麼久，之後跟手剛回來一樣再等 SETTLE 秒
COMMIT = 0.1        # 點擊等這麼久才送出（手不見了就取消）
SCROLL_STEP = 0.25  # 捲動：手移動幾個手掌＝滾一格
MAX_SCROLL = 3      # 一格畫面最多滾幾格
OWNER_GRACE = 0.5   # 「任何一隻手」：原本那隻手消失這麼久才換另一隻
BLIP = 0.15         # 手不見超過這麼久才算暫停（追蹤閃一下：鍵照樣馬上放開、點擊照樣取消，但不用重新等穩住）
MOVE_EPS = 1e-4     # 游標變這麼少就不送（累積起來，夠了再送）

# 加速：速度（主螢幕寬度／秒）從 A_V_LO 到 A_V_HI，倍率從 lo 平滑變到 hi
AIR_ACCEL = {"low": (0.6, 1.8), "high": (0.5, 2.8)}
A_V_LO, A_V_HI = 0.05, 1.2


@dataclass(frozen=True)
class AirMouseConfig:
    enabled: bool = False          # 實驗室功能要先打開，快捷鍵、按鈕才會啟動它
    hand: str = "any"              # any｜left｜right
    mapping: str = "relative"      # relative＝接著移（像滑鼠，手回來從游標現在的位置走）｜absolute＝指哪到哪
    margin_x: float = 0.15         # 鏡頭畫面左右各扣多少（比例）不用
    margin_y: float = 0.15         # 上下各扣多少
    min_cutoff: float = 1.0        # 1€：越小越穩（但越黏）
    beta: float = 2.0              # 1€：越大，快的時候越跟手
    acceleration: str = "off"      # off｜low｜high（只在 relative 有用）
    right_click: bool = True       # 大拇指碰中指＝右鍵
    scroll: bool = False           # 食指＋中指上下＝捲動（不穩，預設關）
    idle_off: float = 0.0          # 手不見幾「分鐘」就關掉；0＝不關（手不見只是暫停）
    hotkey: tuple[str, ...] = ("ctrl", "alt", "m")  # 開／關；[] 不註冊


def _clamp01(x: float) -> float:
    return 0.0 if x < 0 else 1.0 if x > 1 else x


def region_raw(tip: tuple[float, float], margin_x: float, margin_y: float) -> tuple[float, float]:
    """鏡頭畫面上的正規化座標 → 範圍裡的位置（0～1 是範圍裡面；扣掉的邊上會 < 0 或 > 1，不夾）。"""
    return ((tip[0] - margin_x) / max(1e-6, 1 - 2 * margin_x),
            (tip[1] - margin_y) / max(1e-6, 1 - 2 * margin_y))


def region_map(tip: tuple[float, float], margin_x: float, margin_y: float) -> tuple[float, float]:
    """鏡頭畫面上的正規化座標 → 主螢幕上的 0～1（中間那一塊對到整個螢幕，外面的夾在邊上）。"""
    u, v = region_raw(tip, margin_x, margin_y)
    return _clamp01(u), _clamp01(v)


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


def in_frame(p: tuple[float, float]) -> bool:
    """指尖還在鏡頭畫面裡（MediaPipe 手出去一半時會猜到畫面外面：那樣算離開了可以用的範圍）。"""
    return 0.0 <= p[0] <= 1.0 and 0.0 <= p[1] <= 1.0


class AirMouse:
    """``active``＝開著（``active`` 或 ``paused``）；``paused``＝開著但不動、不點。狀態的名字看 :attr:`status`。"""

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
        self.seen_since: float | None = None  # 這隻手這一次進畫面的時間；None＝現在沒有手（暫停中）
        self.last_seen: float | None = None
        self.gone_since: float | None = None  # 這一次手不見是從什麼時候開始；None＝手在
        self.paused = True                    # 開著的時候：還沒有手、手不見了、手剛回來還沒穩住
        self.hint = ""                        # frame＝快出畫面了；region＝到邊了（relative：指尖到範圍的邊、游標還沒到螢幕邊）
        self.hint_until = -math.inf
        self.filter = OneEuro(self.cfg.min_cutoff, self.cfg.beta)
        self.cursor: tuple[float, float] | None = None  # 游標該在哪（主螢幕 0～1）
        self.sent: tuple[float, float] | None = None    # 最後一次真的送出去的位置
        self.prev_uv: tuple[float, float] | None = None
        self.prev_t: float | None = None
        self.press: dict | None = None
        self.dragging = False
        self.pending: tuple[float, str] | None = None
        self.last_click = -math.inf
        self.group: dict | None = None        # 這一組點擊：{"t0", "n", "at", "button"}（連點兩下的第二下送在 at）
        self.downs: deque[float] = deque()    # 最近按下的時間（點太快了就暫停）
        self.burst = False                    # 點太快了、正在暫停一下
        self.scroll_ref: float | None = None

    @property
    def status(self) -> str:
        """``off``｜``active``｜``paused``。"""
        if not self.active:
            return "off"
        return "paused" if self.paused else "active"

    # ------------------------------------------------------------ 開關

    def set_config(self, cfg: AirMouseConfig) -> None:
        with self._lock:
            self.cfg = cfg
            self.filter.min_cutoff, self.filter.beta = cfg.min_cutoff, cfg.beta

    def start(self, t: float | None = None) -> bool:
        """開始：先是 ``paused``（等手），手進畫面穩住了才動。"""
        with self._lock:
            if self.active:
                return False
            self._reset(t)
            self.active = True
            self.reason = ""
            return True

    def stop(self, t: float, reason: str) -> dict | None:
        """停下來（``off``）：先放開按著的鍵。沒在跑回 None。"""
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
        # active＝開著（含暫停）；舊的網頁只看它也不會把暫停當成關掉
        return {"active": self.active, "paused": self.active and self.paused, "status": self.status,
                "hint": self.hint if self.active else "", "reason": self.reason, "hand": self.owner,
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
        """一格：移動游標、點擊、拖曳、捲動、暫停與接著移。回傳給畫面的事件（移動不回）。滑鼠出錯就停下來。"""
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
        if s is not None and self.seen_since is not None and hand != self.owner:
            self._lose(t, out, now=True)  # 直接換了一隻手（例如改了設定）：先放開、重新等它穩住
        if s is None or not in_frame(s.tip):
            self._lose(t, out)
            since = self.last_seen if self.last_seen is not None else self.started_at
            if cfg.idle_off > 0 and t - since >= cfg.idle_off * 60:
                stopped = self.stop(t, "idle")
                if stopped:
                    out.append(stopped)
            return
        back = self.gone_since is not None  # 剛剛不見過（閃一下或暫停）：這一格還捏著的不算
        self.gone_since = None
        if self.seen_since is None:
            self.seen_since = t  # 手（重新）進畫面：先等它穩住，不動、不點
            self.filter.reset()
            self.prev_uv = None
        self.owner = hand
        self.last_seen = t
        settled = t - self.seen_since >= SETTLE
        if settled and self.paused:
            self._resume(t, out)
        can_click = settled and not near_edge(s)

        if self.pending is not None and t >= self.pending[0]:
            self._commit(t, can_click, s, out)
        if self.burst:  # 這一格點太快了：剩下的當成還沒穩住（不動、不點）
            settled = can_click = False

        raw = region_raw(s.tip, cfg.margin_x, cfg.margin_y)
        uv = self.filter(t, (_clamp01(raw[0]), _clamp01(raw[1])))
        # 定住、但手的位移留著算（relative）：捏的時候指尖會被拖一下，放開回到原位，游標也還在原位（不會每點一下就飄走）。
        # 只有「可能是點擊」的時候這樣；不會點的（blocked）、拖曳、捲動、還沒穩住：位移直接丟掉，之後不會跳
        hold = False
        if self.press is not None:
            hold = settled and not self.press["blocked"] and not self.dragging
            self._pressed(t, s, uv, can_click, out)
        elif s.pinching or (cfg.right_click and s.middle_pinch):
            # 還沒穩住就捏的、帶著捏回來的：blocked，放開之前什麼都不做（放開再捏才算）
            which = "left" if s.pinching else "right"
            self.press = {"button": which, "t0": t, "tip0": s.tip, "palm": max(s.palm, 1e-3),
                          "blocked": back or not can_click, "cursor0": self.cursor}
            hold = settled and not self.press["blocked"]
            self.scroll_ref = None
        elif cfg.scroll and s.two_up:
            if settled:
                self._scroll(s, out)
            else:
                self.scroll_ref = None
        else:
            self.scroll_ref = None
            # 食指往大拇指靠的時候先定住、點擊送出去之前也定住：點的位置不會被拖走（連點兩下的第一下也在原位）
            frozen = s.closing or self.pending is not None
            if settled and not frozen:
                self._follow(t, uv)
            hold = settled and frozen
        self._set_hint(t, self._want_hint(s, raw, settled), out)
        if not hold or self.prev_uv is None:
            self.prev_uv, self.prev_t = uv, t

    # ------------------------------------------------------------ 暫停、接著移

    def _lose(self, t: float, out: list[dict], now: bool = False) -> None:
        """手不見了（或指尖出了畫面）：馬上放開按著的鍵、取消還沒送出的點擊；游標留在原地。
        不見超過 ``BLIP`` 秒（或 ``now``）＝暫停（不是關掉）：手回來要重新等它穩住、從游標現在的位置接著走。"""
        if self.gone_since is None:
            self.gone_since = t
        if self.dragging:  # 鍵絕對不能一直按著
            self.dragging = False
            self.mouse.button("left", False)
            out.append({"op": "up", "reason": "lost"})
        self.press = None
        if self.pending is not None:
            self.pending = None
            out.append({"op": "click_cancelled", "reason": "lost"})
        self.scroll_ref = None
        if not now and self.seen_since is not None and t - self.gone_since < BLIP:
            return  # 追蹤閃一下：還不算暫停
        self.seen_since = None
        self.burst = False
        self._set_hint(t, "", out, now=True)
        if not self.paused:
            self.paused = True
            log.debug("空中滑鼠暫停（手不見了）")
            out.append({"op": "pause", "reason": "lost"})

    def _resume(self, t: float, out: list[dict]) -> None:
        """手穩住了：relative 從游標**現在**的位置接著走（暫停時用真的滑鼠移過也接得上）；absolute 跳到指的地方。"""
        self.paused = False
        if self.burst:
            self.burst = False
            self._set_hint(t, "", out, now=True)
        if self.cfg.mapping == "relative":
            here = self._where()
            if here is not None:
                self.cursor = self.sent = here
        log.debug("空中滑鼠接著移（%s）", self.cfg.mapping)
        out.append({"op": "resume"})

    def _where(self) -> tuple[float, float] | None:
        """平台層說游標現在在哪（主螢幕 0～1）；不知道回 None（就用自己記得的）。"""
        get = getattr(self.mouse, "position", None)
        if get is None:
            return None
        try:
            pos = get()
        except Exception:  # noqa: BLE001 — 讀不到就用自己記得的位置
            log.debug("讀不到游標位置", exc_info=True)
            return None
        return None if pos is None else (_clamp01(float(pos[0])), _clamp01(float(pos[1])))

    def _want_hint(self, s: HandSample, raw: tuple[float, float], settled: bool) -> str:
        if self.burst:
            return "burst"  # 點太快了，先暫停一下
        if near_edge(s):
            return "frame"
        if settled and self.cfg.mapping == "relative" and self.cursor is not None and not self.dragging:
            (u, v), (cu, cv) = raw, self.cursor
            if ((u <= 0 and cu > SCREEN_EDGE) or (u >= 1 and cu < 1 - SCREEN_EDGE)
                    or (v <= 0 and cv > SCREEN_EDGE) or (v >= 1 and cv < 1 - SCREEN_EDGE)):
                return "region"
        return ""

    def _set_hint(self, t: float, want: str, out: list[dict], now: bool = False) -> None:
        if want:
            self.hint_until = t + HINT_HOLD
        elif not now and t < self.hint_until:
            return  # 剛離開邊上：提醒再留一下，不要閃
        if want != self.hint:
            self.hint = want
            out.append({"op": "hint", "hint": want})

    # ------------------------------------------------------------ 點擊：一組一組、連點兩下、點太快了

    def _commit(self, t: float, can_click: bool, s: HandSample, out: list[dict]) -> None:
        """等了 COMMIT 秒的點擊：真的送出去，或取消。連點兩下的第二下送在第一下的那一點、不受 CLICK_GAP 限制。"""
        which = self.pending[1]
        self.pending = None
        g = self.group
        second = (g is not None and g["n"] == 1 and g["button"] == which
                  and t - g["t0"] <= self._double_click_time())
        if not can_click or not (second or t - self.last_click >= CLICK_GAP):
            out.append({"op": "click_cancelled", "reason": "edge" if near_edge(s) else "rate"})
            return
        if not self._room_for_down(t, out):
            out.append({"op": "click_cancelled", "reason": "burst"})
            return
        if second and g["at"] is not None and g["at"] != self.sent:
            self.mouse.move(g["at"][0], g["at"][1])  # 同一個點：Windows 才認得是連按兩下
            self.cursor = self.sent = g["at"]
        self.mouse.click(which)
        self.last_click = t
        self.downs.append(t)
        if second:
            self.group = {**g, "n": 2}  # 這一組滿了：下一下是新的一組，要等 CLICK_GAP
            out.append({"op": "click", "button": which, "double": True})
        else:
            self.group = {"t0": t, "n": 1, "at": self.sent, "button": which}
            out.append({"op": "click", "button": which})

    def _double_click_time(self) -> float:
        get = getattr(self.mouse, "double_click_time", None)
        try:
            v = float(get()) if get is not None else DOUBLE_DEFAULT
        except Exception:  # noqa: BLE001 — 讀不到就用預設
            v = DOUBLE_DEFAULT
        return min(DOUBLE_MAX, max(DOUBLE_MIN, v))

    def _room_for_down(self, t: float, out: list[dict]) -> bool:
        """再按一下會不會太多（BURST_WINDOW 秒內超過 BURST_DOWNS 次）？太多＝不按、暫停一下。"""
        while self.downs and t - self.downs[0] > BURST_WINDOW:
            self.downs.popleft()
        if len(self.downs) < BURST_DOWNS:
            return True
        self._burst(t, out)
        return False

    def _burst(self, t: float, out: list[dict]) -> None:
        """點太快了（手在抖、或一直被當成捏）：放開、取消，暫停一下；之後跟手剛回來一樣，等穩住再接著用。"""
        if self.dragging:
            self.dragging = False
            self.mouse.button("left", False)
            out.append({"op": "up", "reason": "burst"})
        self.press = None
        self.pending = None
        self.scroll_ref = None
        self.group = None
        self.downs.clear()
        self.burst = True
        self.paused = True
        self.seen_since = t + BURST_PAUSE  # BURST_PAUSE＋SETTLE 之後才接著動、捏才會點
        self._set_hint(t, "burst", out)
        log.info("空中滑鼠：點太快了，先暫停一下")
        out.append({"op": "pause", "reason": "burst"})

    # ------------------------------------------------------------ 移動、點擊、捲動

    def _follow(self, t: float, uv: tuple[float, float]) -> None:
        cfg = self.cfg
        if cfg.mapping == "absolute" or self.cursor is None or self.prev_uv is None or self.prev_t is None:
            target = uv  # absolute；relative 只有在完全不知道游標在哪的第一次（平台讀不到位置）
        else:
            dt = max(1e-3, t - self.prev_t)
            du, dv = uv[0] - self.prev_uv[0], uv[1] - self.prev_uv[1]
            g = air_gain(math.hypot(du, dv) / dt, cfg.acceleration)  # off＝1
            target = (_clamp01(self.cursor[0] + du * g), _clamp01(self.cursor[1] + dv * g))
        self._move(target)

    def _move(self, target: tuple[float, float]) -> None:
        self.cursor = target
        if self.sent is None or abs(target[0] - self.sent[0]) > MOVE_EPS or abs(target[1] - self.sent[1]) > MOVE_EPS:
            self.mouse.move(target[0], target[1])
            self.sent = target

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
                if not self._room_for_down(t, out):
                    return  # 點太快了：已經暫停一下（這一次捏也作廢）
                self.dragging = True
                self.last_click = t
                self.downs.append(t)
                self.group = None
                p["drag_tip"] = s.tip
                p["drag_cursor"] = self.cursor or region_map(s.tip, self.cfg.margin_x, self.cfg.margin_y)
                self.mouse.button("left", True)
                out.append({"op": "down", "button": "left"})
            if self.dragging:
                cfg = self.cfg
                du = (s.tip[0] - p["drag_tip"][0]) / max(1e-6, 1 - 2 * cfg.margin_x)
                dv = (s.tip[1] - p["drag_tip"][1]) / max(1e-6, 1 - 2 * cfg.margin_y)
                c0 = p["drag_cursor"]
                self._move((_clamp01(c0[0] + du), _clamp01(c0[1] + dv)))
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
