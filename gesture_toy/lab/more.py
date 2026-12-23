"""空中滑鼠的「更多」環、中鍵、黏鍵、兩手縮放（**S-B**；docs/plans/v040-experience.md 9.3～9.6、9.9、9.10）。

純 Python（不碰平台）：:class:`~gesture_toy.lab.air_mouse.AirMouse` 在每一格叫這裡的小狀態機，真的按鍵還是只有
``platform/mouse.py``。建在 P2 的**延後按下**上：捏住不動的時候什麼鍵都還沒按，所以「捏住不動滿 ``more_hold`` 秒」可以安全地叫環。

**「更多」環**（拇指碰食指捏住不動 0.6 秒 → 環長在游標旁；P3 的光圈畫，``platform/overlay.py`` 的八格）::

                 中鍵
     加 Shift     ↑     中鍵拖
   下一下加 Ctrl ← ● → 右鍵
                  ↓
                 取消

- 往一個方向移 ≥ :data:`PICK`（0.5 個手掌）＝選那一格（亮起來），放開＝**在凍住的那一點**送那個鍵；回到中間（< :data:`DROP`）＝不選。
- 原地放開＝取消（什麼都不送）。:data:`TIMEOUT`（3 秒）沒換格＝取消。也可以用鍵盤：環開著的那幾秒 ↑ ↓ ← → 選、Enter 送
  （:class:`RingKeys`，只在環開著時註冊；Esc 照舊是「停」）。
- 「下一下加 Ctrl／Shift」（:class:`Sticky`）：**只管下一下**（點、或拖），送完自己放開；:data:`ONCE` 秒沒點也放開。
  同一格再選一次＝鎖住（光圈「Ctrl 鎖住」），再選一次或 :data:`LOCKED` 秒沒點＝放開；任何暫停、離開、停都放開。
  修飾鍵**不是一直按著**：點的時候跟點擊一起送（``Mouse.click(which, mods)``），拖的時候跟拖曳一起按、一起放。
- 「中鍵拖」：下一次捏住移動＝按著中鍵拖（自動捲動、平移畫布）；下一次是點一下＝什麼都不送（寧可漏），用掉。

**兩手縮放**（:class:`Zoom`）：兩隻手都捏住（拇指碰食指、碰實），拉開＝放大、靠近＝縮小——每 10% 送一格 Ctrl＋滾輪
（游標底下的視窗），最多每 :data:`ZOOM_GAP` 秒一格。兩隻手都要過 presence 的規則（不在忙、不在講話、不是遠的手、對好位了），
捏之前手要先慢下來、捏住先停 :data:`ZOOM_CONFIRM` 秒（講話時捏著強調的手一直在動，不會變成縮放）。

**無名指＝中鍵**（進階、預設關）：``[air_mouse] middle_click = "ring_pinch"``，**而且**校正量過（``ring_pinch_ok``，P12 寫）
才有作用；沒量過照樣讀得進來，但還是走環（:func:`ring_pinch_on`）。

數字寫死、不給調（安全；docs/security.md「實驗室：空中滑鼠」）。
"""

from __future__ import annotations

import logging
import math
import threading
from dataclasses import dataclass, field
from typing import Any, Mapping

log = logging.getLogger(__name__)

MIDDLE_CLICKS = ("menu", "ring_pinch", "off")   # 中鍵：「更多」環（預設）｜拇指碰無名指（校正量過才有作用）｜沒有中鍵
ZOOMS = ("two_hands", "off")                    # 兩手縮放

# ---------------------------------------------------------------- 寫死的數字
PICK = 0.5          # 手掌：環開著，往一個方向移這麼多＝選那一格
DROP = 0.35         # 手掌：回到離中間這麼近＝不選（放開＝取消）
SWITCH = math.radians(12)  # 換格：新的那一格要比現在選的近這麼多度（在兩格中間抖不會一直換）
TIMEOUT = 3.0       # 秒：環開著這麼久沒換格＝取消
STILL_CM = 4.0      # 公分／秒：捏住滿 more_hold 秒時手（濾過的錨點）比這個快＝正要拖，不開環（停住了才開）
ONCE = 5.0          # 秒：「下一下加 Ctrl」這麼久沒點＝放開
LOCKED = 30.0       # 秒：鎖住的 Ctrl 這麼久沒點＝放開
ZOOM_STEP = 1.1     # 兩手的距離每變 10%＝一格 Ctrl＋滾輪
ZOOM_CONFIRM = 0.25  # 秒：兩隻手都捏住、停著這麼久才開始縮放
ZOOM_SYNC = 0.6     # 秒：兩隻手的捏要差不多同時開始（另一隻手一直捏著東西時，這隻手照樣可以點）
ZOOM_STILL = 0.06   # 確認的那段時間，兩手的距離變超過這麼多（比例）＝在動，重新算
ZOOM_GAP = 0.1      # 秒：兩格縮放之間至少隔這麼久（甩得再快也最多 10 格／秒）
ZOOM_FAST = 1.5     # 手掌／秒：另一隻手捏下去的時候快過這個＝不是要縮放（講話、拿東西）
ZOOM_RELEASE = 2    # 連續這麼多格有一隻手分開＝結束（一格的抖動不算）
RING_ON = 0.35      # 無名指：拇指尖到無名指尖 ÷ 手掌 < 這個＝碰到（跟 pinch_on 一樣）
RING_CLEAR = 0.55   # 無名指捏：食指、中指都要 > 這個（而且 > 1.5 倍），不然是「不確定」（9.4：中指常常一起彎過來）
RING_DISTINCT = 1.5

# 八格的方向（畫面座標：x 往右、y 往下）；環上放哪幾格看設定（:func:`slots_for`）
DIRS: dict[str, tuple[float, float]] = {
    "up": (0.0, -1.0), "right": (1.0, 0.0), "down": (0.0, 1.0), "left": (-1.0, 0.0),
    "up_left": (-math.sqrt(0.5), -math.sqrt(0.5)), "up_right": (math.sqrt(0.5), -math.sqrt(0.5)),
    "down_left": (-math.sqrt(0.5), math.sqrt(0.5)), "down_right": (math.sqrt(0.5), math.sqrt(0.5)),
}
# 一格＝(做什麼, 光圈上的字（≤ 6 個字：overlay.RING_TEXT）, 完整的名字)
CHOICES: dict[str, tuple[str, str]] = {
    "middle": ("中鍵", "中鍵"),
    "right": ("右鍵", "右鍵"),
    "ctrl": ("+Ctrl", "下一下加 Ctrl"),
    "shift": ("+Shift", "下一下加 Shift"),
    "middle_drag": ("中鍵拖", "下一下拖用中鍵"),
    "cancel": ("取消", "取消"),
}
KEY_DIRS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}  # 鍵盤選格


def ring_pinch_on(cfg: Any) -> bool:
    """拇指碰無名指＝中鍵：設定要選了，**而且**校正量過（9.4：沒量過的人中指與無名指會互相認錯＝關掉分頁）。"""
    return getattr(cfg, "middle_click", "menu") == "ring_pinch" and bool(getattr(cfg, "ring_pinch_ok", False))


def slots_for(cfg: Any) -> dict[str, str]:
    """環上的格子：{方向: 做什麼}。``more_hold = 0``＝沒有環（空的）。"""
    if getattr(cfg, "more_hold", 0.6) <= 0:
        return {}
    out = {"right": "right", "down": "cancel"}
    if getattr(cfg, "middle_click", "menu") != "off":
        out["up"] = "middle"
        out["up_right"] = "middle_drag"
    if getattr(cfg, "sticky_keys", True):
        out["left"] = "ctrl"
        out["up_left"] = "shift"
    return out


def ring_finger_of(s: Any, on: float = RING_ON, clear: float = RING_CLEAR) -> bool:
    """拇指碰的是無名指嗎（而且贏得明顯）：無名指 < ``on``、食指與中指都 > 它的 1.5 倍也 > ``clear``、
    tracker 沒說食指或中指在捏。分不清楚＝不是（寧可漏）。``on``／``clear``＝``[gestures] pinch_on``／``pinch_off``（校正寫的）。"""
    r = getattr(s, "fingers", None)
    if r is None or s.pinching or s.middle_pinch:
        return False
    near = r[2]
    return near < on and all(o > max(RING_DISTINCT * near, clear) for o in (r[0], r[1]))


def ring_held(s: Any, clear: float = RING_CLEAR) -> bool:
    r = getattr(s, "fingers", None)
    return r is not None and r[2] < clear and not s.pinching and not s.middle_pinch


# ---------------------------------------------------------------- 「更多」環

@dataclass
class Ring:
    """開著的環：中間在哪（濾過的錨點，畫面高度單位）、有哪幾格、選了哪一格。"""

    t0: float
    center: tuple[float, float]
    slots: dict[str, str]                 # 方向 → 做什麼
    selected: str | None = None
    changed: float = 0.0                  # 最後一次換格（或打開）的時間
    keyed: tuple[int, int] | None = None  # 鍵盤選格：方向鍵累積的 (x, y)

    def __post_init__(self) -> None:
        self.changed = self.t0

    def point(self, t: float, d: tuple[float, float]) -> bool:
        """手的位移（手掌）→ 選哪一格。回傳有沒有換。"""
        n = math.hypot(*d)
        want = self.selected
        if n < DROP:
            want = None
        elif n >= PICK or self.selected is not None:
            want = _nearest(d, self.slots, self.selected)
        return self._set(t, want)

    def key(self, t: float, name: str) -> bool:
        """方向鍵：像指南針一樣累積（↑ 再 ← ＝左上），沒有那一格就停在最近的。回傳有沒有換。"""
        dx, dy = KEY_DIRS[name]
        x, y = self.keyed or (0, 0)
        x, y = max(-1, min(1, x + dx)), max(-1, min(1, y + dy))
        self.keyed = (x, y)
        if (x, y) == (0, 0):
            return self._set(t, None)
        return self._set(t, _nearest((float(x), float(y)), self.slots, None))

    def _set(self, t: float, want: str | None) -> bool:
        if want == self.selected:
            return False
        self.selected, self.changed = want, t
        return True

    def expired(self, t: float) -> bool:
        return t - self.changed > TIMEOUT

    @property
    def choice(self) -> str | None:
        return self.slots.get(self.selected) if self.selected else None

    def words(self, sticky: "Sticky") -> dict[str, str]:
        """光圈上每一格的字（≤ 6 個字）；已經加了 Ctrl 的那一格寫「鎖 Ctrl」、鎖住的寫「放 Ctrl」。"""
        out = {}
        for slot, what in self.slots.items():
            word = CHOICES[what][0]
            if what in ("ctrl", "shift"):
                state = sticky.mods.get(what)
                name = "Ctrl" if what == "ctrl" else "Shift"
                word = f"鎖{name}" if state == "once" else f"放{name}" if state == "lock" else word
            out[slot] = word
        return out

    def label(self, sticky: "Sticky") -> str:
        what = self.choice
        if what is None:
            return "移向一格，原地放開＝取消"
        if what in ("ctrl", "shift"):
            name = "Ctrl" if what == "ctrl" else "Shift"
            state = sticky.mods.get(what)
            return f"放開＝鎖住 {name}" if state == "once" else f"放開＝放掉 {name}" if state == "lock" else f"放開＝{CHOICES[what][1]}"
        return f"放開＝{CHOICES[what][1]}"

    def public(self, sticky: "Sticky") -> dict:
        words = self.words(sticky)
        return {"slots": {k: {"do": v, "word": words[k], "name": CHOICES[v][1]} for k, v in self.slots.items()},
                "selected": self.selected, "label": self.label(sticky)}


def _nearest(d: tuple[float, float], slots: Mapping[str, str], keep: str | None) -> str | None:
    """離 ``d`` 方向最近的那一格；現在選的那一格要被明顯比下去（:data:`SWITCH`）才換。"""
    if not slots:
        return None
    ang = math.atan2(d[1], d[0])

    def off(slot: str) -> float:
        a = math.atan2(DIRS[slot][1], DIRS[slot][0])
        return abs((ang - a + math.pi) % (2 * math.pi) - math.pi)

    best = min(slots, key=off)
    if keep in slots and best != keep and off(keep) - off(best) < SWITCH:
        return keep
    return best


# ---------------------------------------------------------------- 黏鍵：下一下加 Ctrl／Shift、下一下拖用中鍵

@dataclass
class Sticky:
    """``mods``：{"ctrl"|"shift": "once"|"lock"}；``middle``：下一下拖用中鍵（選的時間）。"""

    mods: dict[str, str] = field(default_factory=dict)
    since: dict[str, float] = field(default_factory=dict)  # 每一個修飾鍵：選的（或鎖住的最後一次用的）時間，到期從這裡算
    middle: float | None = None

    def arm(self, t: float, what: str) -> str:
        """環上選了一格：Ctrl／Shift 沒有 → 一次、一次 → 鎖住、鎖住 → 放掉；中鍵拖 → 下一下。回傳新的狀態（給畫面）。"""
        if what == "middle_drag":
            self.middle = t
            return "middle"
        self.expire(t)
        now = {None: "once", "once": "lock", "lock": None}[self.mods.get(what)]
        if now is None:
            self.mods.pop(what, None)
            self.since.pop(what, None)
        else:
            self.mods[what], self.since[what] = now, t
        return now or "off"

    def take(self, t: float) -> tuple[str, ...]:
        """這一下（點、拖）要帶的修飾鍵；一次的用掉，鎖住的留著（重新計時）。"""
        self.expire(t)
        got = tuple(m for m in ("ctrl", "shift") if m in self.mods)
        for m in got:
            if self.mods[m] == "once":
                del self.mods[m]
                self.since.pop(m, None)
            else:
                self.since[m] = t
        return got

    def take_middle(self, t: float) -> bool:
        self.expire(t)
        armed, self.middle = self.middle is not None, None
        return armed

    def expire(self, t: float) -> bool:
        """到期的放掉；回傳有沒有變。"""
        changed = False
        for m in list(self.mods):
            if t - self.since.get(m, t) > (LOCKED if self.mods[m] == "lock" else ONCE):
                del self.mods[m]
                self.since.pop(m, None)
                changed = True
        if self.middle is not None and t - self.middle > ONCE:
            self.middle = None
            changed = True
        return changed

    def clear(self) -> bool:
        had = bool(self.mods) or self.middle is not None
        self.mods.clear()
        self.since.clear()
        self.middle = None
        return had

    @property
    def active(self) -> bool:
        return bool(self.mods) or self.middle is not None

    def label(self) -> str:
        """光圈旁的小字：「Ctrl」「Ctrl＋Shift」「Ctrl 鎖住」「中鍵拖」。"""
        parts = []
        mods = [m for m in ("ctrl", "shift") if m in self.mods]
        if mods:
            word = "＋".join("Ctrl" if m == "ctrl" else "Shift" for m in mods)
            parts.append(word + (" 鎖住" if "lock" in (self.mods[m] for m in mods) else ""))
        if self.middle is not None:
            parts.append("中鍵拖")
        return "・".join(parts)

    def public(self) -> dict:
        return {"ctrl": self.mods.get("ctrl", ""), "shift": self.mods.get("shift", ""), "middle_drag": self.middle is not None,
                "label": self.label()}


# ---------------------------------------------------------------- 兩手縮放

@dataclass
class Zoom:
    """兩手縮放的狀態：``idle`` → ``pending``（兩隻手都捏住，停著確認）→ ``active``（每 10% 一格）→ 放開＝``idle``。"""

    state: str = "idle"
    since: float = 0.0
    d0: float = 0.0          # 確認那段的起點距離／開始縮放後上一格送出時的距離（10% 從這裡算）
    last_sent: float = -math.inf
    open: int = 0            # 連續幾格有一隻手分開了
    sent: int = 0            # 這一次送了幾格（正＝放大）
    other_since: float | None = None  # 另一隻手這一次捏是從什麼時候開始
    other_ok: bool = False   # 另一隻手捏下去的時候是慢的（不是講話、拿東西）
    prev: tuple[float, tuple[float, float]] | None = None  # 另一隻手上一格的 (t, 手掌中心)：量速度
    speed: float = 0.0       # 另一隻手的手掌速度（手掌／秒）

    @property
    def engaged(self) -> bool:
        return self.state != "idle"

    def reset(self) -> None:
        self.state, self.open, self.sent = "idle", 0, 0

    def track_other(self, t: float, s: Any | None, pinched: bool) -> None:
        """另一隻手：量它的速度、記下這一次捏是從什麼時候開始、開始的時候是不是慢的。"""
        if s is None:
            self.prev, self.speed = None, 0.0
            self.other_since, self.other_ok = None, False
            return
        where = s.palm_at if getattr(s, "palm_at", None) is not None else s.point
        palm = max(getattr(s, "palm", 0.15), 1e-4)
        if self.prev is not None and 0 < t - self.prev[0] <= 0.2:
            raw = math.hypot(where[0] - self.prev[1][0], where[1] - self.prev[1][1]) / (t - self.prev[0]) / palm
            k = 1.0 - math.exp(-(t - self.prev[0]) / 0.06)
            self.speed = k * raw + (1 - k) * self.speed
        else:
            self.speed = 0.0
        self.prev = (t, where)
        if pinched:
            if self.other_since is None:
                self.other_since, self.other_ok = t, self.speed <= ZOOM_FAST
        else:
            self.other_since, self.other_ok = None, False


def pinch_distance(a: Any, b: Any) -> float:
    """兩隻手捏的那一點的距離（畫面高度單位：``point`` 本來就是）。"""
    return math.hypot(a.point[0] - b.point[0], a.point[1] - b.point[1])


# ---------------------------------------------------------------- 給 runtime：另一隻手、鍵盤

def zoom_partner(rt: Any, raw: Mapping[str, Any]) -> Any | None:
    """兩手縮放的另一隻手（runtime 每一格、``filter_samples`` 之前的那一份）：兩隻手都要過 presence 的規則——
    對好位了、不在忙（臉、大小、看不清楚）、不是握拳／鍵盤帶／遠的手、**不在講話**（一隻手、兩隻手都算）。
    沒有 presence（測試的殼）＝不縮放（寧可漏）。"""
    air = getattr(rt, "air", None)
    if air is None or not air.active or getattr(rt.config.air_mouse, "zoom", "off") != "two_hands":
        return None
    owner = getattr(air, "owner", None)
    if owner not in ("left", "right") or len(raw) < 2:
        return None
    other = "left" if owner == "right" else "right"
    smp = raw.get(other)
    if smp is None or getattr(smp, "paused", ""):
        return None
    exts = getattr(rt, "ext", None)
    pe = exts["presence"] if exts is not None and "presence" in exts else None
    core = getattr(pe, "core", None)
    if core is None:
        return None
    lock = getattr(pe, "_lock", None) or threading.RLock()
    with lock:
        try:
            if core.not_ready(other) or core.not_ready(owner) or core.skip(other) or core.skip(owner) or core.talking(None):
                return None
        except Exception:  # noqa: BLE001 — presence 的問題不能讓縮放亂送
            log.debug("兩手縮放：問 presence 失敗", exc_info=True)
            return None
    return smp


class RingKeys:
    """環開著的那幾秒，↑ ↓ ← → Enter 是全域快捷鍵（游標在別的程式上，鍵盤本來送不到我們）。環收起來就放掉，鍵回到原本的用途。
    Esc 不在這裡：它照舊是「停」（空中滑鼠開著就註冊）。註冊、放掉都在 executor 的執行緒（RegisterHotKey 要等一下）。"""

    KEYS = ("up", "down", "left", "right", "enter")

    def __init__(self, rt: Any) -> None:
        self.rt = rt
        self._lock = threading.Lock()
        self._want = False
        self._stops: list = []
        self._on = False

    def want(self, on: bool) -> None:
        with self._lock:
            if self._want == on:
                return
            self._want = on
        try:
            self.rt.executor.submit(self._apply)
        except RuntimeError:  # executor 已經關了（結束中）
            self._apply()

    def _apply(self) -> None:
        with self._lock:
            want = self._want
            if want == self._on:
                return
            self._on = want
            stops, self._stops = self._stops, []
        for stop in stops:
            try:
                stop()
            except Exception:  # noqa: BLE001
                log.debug("放掉環的方向鍵失敗", exc_info=True)
        if not want:
            return
        got = []
        for key in self.KEYS:
            try:
                stop = self.rt.platform.start_hotkey_listener([key], lambda k=key: self._pressed(k))
            except Exception as exc:  # noqa: BLE001 — 別的程式佔著：這個鍵就不能選，手照樣可以
                log.info("「更多」環的 %s 註冊不了（用手選就好）：%s", key, exc)
                continue
            if stop is not None:
                got.append(stop)
        with self._lock:
            if self._on:
                self._stops = got
                return
        for stop in got:  # 註冊的途中環已經收起來了
            try:
                stop()
            except Exception:  # noqa: BLE001
                pass

    def _pressed(self, key: str) -> None:
        try:
            self.rt.executor.submit(self.rt.air_ring_key, key)
        except RuntimeError:
            pass

    def close(self) -> None:
        with self._lock:
            self._want = False
        self._apply()
