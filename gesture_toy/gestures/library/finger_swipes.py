"""手指組合滑動：食指、中指、無名指、小指任一種「伸出／收起」的組合（大拇指不管），停住一下，快速往上、左、右滑。

**名字** ``fingers.<組合>.swipe_<方向>``：``<組合>`` 是四個 0／1，依序是食指、中指、無名指、小指（1＝伸直），
例如 ``fingers.1100.swipe_up``＝食指＋中指（比 V）往上滑；方向是畫面上的 ``up``／``left``／``right``。
15 種組合（扣掉四根都收起的 0000）× 3 個方向＝45 種，其中 5 種本來就有（:data:`ALIASES`，名字照樣能寫）：

- ``1111``（四指全開＝張開手掌）往上／左／右＝ ``motion.swipe_up``／``_left``／``_right``
  （先張開手掌停 0.5 秒武裝的那一套；四指全開本來就是武裝的手勢，兩個偵測器看同一下會觸發兩次）；
- ``1100`` 往左／右＝ ``motion.v_swipe_left``／``_right``（V 手勢左右滑）。

所以同一下動作只有一個偵測器在看、只觸發一次；設定檔寫哪個名字都可以（讀檔時換成正式名稱）。

**往下滑不做**：比完任何手勢把手放下、往上滑完把手收回來，都是「停住的手型往下快速移動」，跟真的往下滑分不開
（舊的「V 手勢上下滑」也是因為這樣沒做）。往下的動作只用來「用掉」這次準備：放下手再舉起來不會被當成往上滑。

怎麼判斷（:class:`FingerSwipes`，一隻手一個）：

1. 每根手指用手勢庫同一套有遲滯的三態（``PoseClassifier.states``：伸直／彎起／不確定）；四根都確定才有組合，
   有一根不確定＝不知道。大拇指不看；捏著（大拇指碰食指）不算，那是捏、拖曳、縮放的事。
2. **停住就是離合器**：同一個組合、手大致不動（晃動 < :data:`STILL` 個手掌）停 ``hold`` 秒（預設 0.2）＝準備好。
   停的時候換成別的組合就重新計時；短暫判不出來（< ``flicker_grace``）不算。所以不必先張開手掌武裝。
3. 準備好之後，從停住的那一點滑出去。距離、時間、方向要多直**直接讀主滑動的參數**（``motion.swipe_<方向>``：
   ``[gestures]`` 的 ``swipe_distance``、``swipe_time``、``sensitivity``…，``[gestures.params]`` 調了主滑動也一起變），
   算不算也是**同一個裁判**（``motions.judge_for`` → :class:`~gesture_toy.gestures.strokes.SwipeJudge`）：快的一下、
   完整的一筆（慢一點、短一點也行）、滑出畫面、動態模糊，跟武裝滑動一樣好滑。滑了但沒成（太慢、太短、斜掉）＝這次準備用掉。
   滑的途中手指短暫看錯
   （動態模糊最常把無名指、小指看錯）不算：別的組合 < :data:`GRACE_OTHER` 秒、不知道 < :data:`GRACE_NONE` 秒；
   手在高速移動中消失也照主滑動的模糊規則算。準備好了、手還停著就換了組合（> ``flicker_grace``）＝真的換了，
   改算新的組合（從它出現的那一格開始停住）。
4. 離開停住的地方超過 ``time`` 秒還沒滑成＝這次準備作廢（要再停一次）：慢慢移動、繞一圈不會變成滑動。
   比食指（``1000``）而且開著畫圈時，滑到了再多看 :data:`CONFIRM` 秒：路線一直轉彎＝在畫圈，不算（留給畫圈）。
5. 觸發之後同一隻手的反方向 :data:`RETURN_BLOCK` 秒內不算（把手收回來不會變成另一個手勢）；
   別的手勢觸發了（例如比 V 停太久變成 ``pose.v_sign``）就要先換個手型再比。
"""

from __future__ import annotations

import math
import re
import statistics
from collections import deque

from .motions import hand_margins, judge_for
from .tracking import Slot, dist2

PREFIX = "fingers."
FINGERS = ("index", "middle", "ring", "pinky")
FINGER_LABELS = {"index": "食指", "middle": "中指", "ring": "無名指", "pinky": "小指"}
DIRECTIONS = ("up", "left", "right")
DIRECTION_LABELS = {"up": "上滑", "left": "左滑", "right": "右滑"}
_DIRECTION_HOW = {"up": "往上", "left": "往左（畫面上的左）", "right": "往右（畫面上的右）"}
_LOOK_OF = {"up": ("arrow-up", "⬆️"), "left": ("arrow-left", "⬅️"), "right": ("arrow-right", "➡️")}
_USES = {"up": "叫出選單、音量加、上一個", "left": "上一首、上一頁", "right": "下一首、下一頁"}

# 15 種組合：一根、兩根、三根、四根（畫面上也照這個順序排）
MASKS = ("1000", "0100", "0010", "0001",
         "1100", "1010", "1001", "0110", "0101", "0011",
         "1110", "1101", "1011", "0111",
         "1111")

# 跟原本的手勢是同一下動作：寫這些名字＝寫右邊的正式名稱（registry.ALIASES 會收進去）
ALIASES: dict[str, str] = {
    **{f"fingers.1111.swipe_{d}": f"motion.swipe_{d}" for d in DIRECTIONS},
    "fingers.1100.swipe_left": "motion.v_swipe_left",
    "fingers.1100.swipe_right": "motion.v_swipe_right",
}

HOLD = 0.2            # 預設：組合要停住幾秒才準備好
STILL = 0.35          # 停住時容許晃多少（手掌）；也是「停住的地方」的半徑
GRACE_OTHER = 0.3     # 滑的途中看成別的組合多久還算數（秒）
GRACE_NONE = 0.5      # 滑的途中手指判不出來多久還算數（秒）
RETURN_BLOCK = 1.0    # 觸發後同一隻手的反方向幾秒內不算
CURVE_MAX = math.radians(25)   # 比食指又開著畫圈時：前半段跟後半段的方向差超過這個＝弧線
CONFIRM = 0.12        # 比食指又開著畫圈時：滑到了再看這麼久，路線還是直的才算（畫圈會一直轉彎）

# 每個組合的誤觸風險與說明：這一族要先停住再滑，很少無意間做出來；「高」主要是**很難比穩**（認不準、時靈時不靈）
_RISK: dict[str, tuple[str, str]] = {
    "1000": ("medium", "指東西時很自然；也是畫圈的起手式：開著畫圈時要滑得直一點（走弧線＝在畫圈），而且晚 0.1 秒才觸發"),
    "0100": ("medium", "只伸中指是罵人的手勢：視訊、直播時小心"),
    "0010": ("high", "很難比：多數人的無名指沒辦法單獨伸直，鏡頭也常把它跟中指、小指看錯"),
    "0001": ("medium", "無名指常會跟著小指一起伸出來，要刻意壓住"),
    "1100": ("low", ""),
    "1010": ("high", "很難比：中指要壓住、無名指要伸直，鏡頭常看錯"),
    "1001": ("low", "跟「搖滾」同一個手型"),
    "0110": ("high", "很難比：食指與小指壓住、中間兩根伸直，鏡頭常看錯"),
    "0101": ("high", "很難比：無名指要單獨壓住，鏡頭常看錯"),
    "0011": ("high", "很難比：食指、中指壓住，只伸無名指與小指，鏡頭常看錯"),
    "1110": ("medium", "無名指很難伸直、小指很難單獨壓住（跟「三」同一個手型）"),
    "1101": ("high", "很難比：無名指要單獨壓住，鏡頭常看錯"),
    "1011": ("high", "很難比：中指要單獨壓住，鏡頭常看錯"),
    "0111": ("medium", "食指壓住、其他三根伸直；大拇指碰到食指（OK）時算捏，不算這個"),
}

NAME_RE = re.compile(r"^fingers\.([01]{4})\.swipe_(up|left|right)$")
_LOOSE_RE = re.compile(r"^fingers\.([^.]*)\.(.*)$")


def gesture_id(mask: str, direction: str) -> str:
    """組合＋方向 → 名字（可能是別名，例如 ``fingers.1111.swipe_up``；正式名稱用 :func:`resolve`）。"""
    return f"{PREFIX}{mask}.swipe_{direction}"


def resolve(mask: str, direction: str) -> str:
    """組合＋方向 → 正式名稱（``1111``／``1100`` 左右是原本的手勢）。"""
    gid = gesture_id(mask, direction)
    return ALIASES.get(gid, gid)


def parse(name: str) -> tuple[str, str] | None:
    """``fingers.1100.swipe_up`` → ("1100", "up")；格式不對或 0000 → None。"""
    m = NAME_RE.match(name)
    if not m or m.group(1) == "0000":
        return None
    return m.group(1), m.group(2)


def mask_label(mask: str) -> str:
    """``1100`` → 「食指＋中指」；``1111`` → 「四指全開」；``0000`` → 「四指收起」。"""
    if mask == "1111":
        return "四指全開"
    on = [FINGER_LABELS[f] for f, c in zip(FINGERS, mask) if c == "1"]
    return "＋".join(on) if on else "四指收起"


def label(mask: str, direction: str) -> str:
    return f"{mask_label(mask)} {DIRECTION_LABELS[direction]}"


def why_not(name: str) -> str:
    """``fingers.`` 開頭、但不是能綁的名字 → 為什麼（給設定檔的錯誤訊息）。"""
    if parse(name) is not None:
        return ""
    m = _LOOSE_RE.match(name)
    shape = ("手指組合寫成 fingers.<四個 0 或 1>.swipe_<up|left|right>：0／1 依序是食指、中指、無名指、小指"
             "（1＝伸直），例如 fingers.1100.swipe_up")
    if not m:
        return shape
    code, rest = m.group(1), m.group(2)
    if not re.fullmatch(r"[01]{4}", code):
        return f"{shape}；{code!r} 不是四個 0 或 1"
    if code == "0000":
        return "0000 是四根手指都收起來（握拳）：至少要伸出一根"
    if rest == "swipe_down":
        return "手指組合沒有往下滑（跟「比完手勢把手放下」分不開）；只有 swipe_up、swipe_left、swipe_right"
    return f"{shape}；方向只有 swipe_up、swipe_left、swipe_right"


def mask_of(states: dict) -> str | None:
    """每根手指的三態（``PoseClassifier.states``）→ 組合（``"1100"``）；有一根「不確定」＝None。"""
    out = ""
    for f in FINGERS:
        s = states.get(f)
        if s == "ext":
            out += "1"
        elif s == "curl":
            out += "0"
        else:
            return None
    return out


# 這個偵測器自己負責的（扣掉別名）：(組合, 方向) → 正式名稱
_OWN: dict[tuple[str, str], str] = {
    (m, d): gesture_id(m, d) for m in MASKS for d in DIRECTIONS if gesture_id(m, d) not in ALIASES
}
IDS: tuple[str, ...] = tuple(_OWN.values())
LOOK: dict[str, tuple[str, str]] = {gid: _LOOK_OF[d] for (m, d), gid in _OWN.items()}


def entries(cooldown: float) -> list[dict]:
    """目錄（``catalog.py``）用的資料：每個手勢的 id、名字、怎麼做、參數、誤觸風險、建議用途。"""
    out = []
    for (mask, d), gid in _OWN.items():
        risk, note = _RISK[mask]
        out.append({
            "id": gid, "name": label(mask, d),
            "how": f"伸出{mask_label(mask)}（其他手指收起，大拇指隨意），停住 {HOLD:g} 秒，快速{_DIRECTION_HOW[d]}滑",
            "params": {"hold": HOLD, "cooldown": cooldown}, "risk": risk, "risk_note": note, "uses": _USES[d],
        })
    return out


# ---------------------------------------------------------------- 偵測器

_SWIPE_OF = {d: f"motion.swipe_{d}" for d in ("up", "down", "left", "right")}
_OPPOSITE = {"up": "down", "down": "up", "left": "right", "right": "left"}
_CIRCLES = ("motion.circle_cw", "motion.circle_ccw")


class FingerSwipes:
    """一隻手的手指組合滑動：停住一個組合（離合器）→ 從那一點快速滑出去。整族共用一個偵測器（每格只做幾個查表）。"""

    names = IDS

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._idle()
        self.blocked: str | None = None      # 別的手勢剛觸發：這個組合要先放掉
        self.blocked_last = 0.0
        self.return_block: tuple[str, float] | None = None   # (方向, 到幾點)：剛觸發的反方向
        self.first_missing = True
        self.seen: str | None = None

    def _idle(self) -> None:
        self.state = "idle"                   # idle｜holding（停住計時中）｜ready（可以滑了）
        self.mask: str | None = None
        self.since = 0.0
        self.last_match = 0.0
        self.anchor: tuple[float, float] = (0.0, 0.0)
        self.palms: list[float] = []
        self.palm_ref = 0.0
        self.track: deque = deque()           # (t, x, y)：準備好之後的軌跡（畫圈的弧線判斷用）
        self.judge = None                     # 準備好之後的滑動裁判（SwipeJudge，跟武裝滑動同一個）
        self.zone_last = 0.0                  # 最後一次在停住的地方（離開太久還沒滑成＝作廢）
        self.stroke_t0 = 0.0                  # 這一筆從什麼時候開始（畫圈的弧線判斷從這裡看起）
        self.pending: tuple[float, str, float, str] | None = None   # 比食指＋開著畫圈：(滑到的時間, 方向, 手掌數, 規則)
        self.other: tuple[str, float] | None = None  # 準備好之後看到別的組合：(組合, 從什麼時候)

    def consumed_by_fire(self, t: float, slot: Slot, ctx, own: bool) -> None:
        if not own and self.seen is not None:
            self.blocked, self.blocked_last = self.seen, t
        self._idle()

    def _dirs(self, ctx, mask: str) -> tuple[str, ...]:
        """這個組合有開的方向（別名不算：那些是武裝滑動、V 手勢的）。"""
        return tuple(d for d in DIRECTIONS if (mask, d) in _OWN and ctx.on(_OWN[(mask, d)]))

    def _hold(self, ctx, mask: str) -> float:
        return max((float(ctx.p(_OWN[(mask, d)]).get("hold", HOLD)) for d in self._dirs(ctx, mask)), default=HOLD)

    def snapshot(self, t: float, ctx) -> dict | None:
        if self.state == "idle" or self.mask is None:
            return None
        d: dict = {"state": self.state, "mask": self.mask}
        if self.state == "holding":
            d["progress"] = round(min(1.0, (t - self.since) / self._hold(ctx, self.mask)), 3)
        return d

    def update(self, t: float, slot: Slot, ctx) -> None:
        g = slot.geom
        self.first_missing = True
        m = None if slot.pinched else mask_of(slot.classifier.states)
        self.seen = m
        if self.blocked is not None:
            if m == self.blocked:
                self.blocked_last = t
            elif t - self.blocked_last > ctx.cfg.flicker_grace:
                self.blocked = None
        if slot.teleport:
            self._idle()
            return
        if self.state == "ready":
            # 滑的途中（離開停住的地方了）手指看錯比較常見，容許久一點；還停著就換了組合＝真的換了
            moving = bool(self.track) and self.zone_last < self.track[-1][0]
            if m == self.mask:
                self.last_match = t
                self.other = None
            elif m is not None and (self.other is None or self.other[0] != m):
                self.other = (m, t)
            if m != self.mask and t - self.last_match > (GRACE_NONE if m is None else GRACE_OTHER if moving
                                                         else ctx.cfg.flicker_grace):
                other = self.other
                self._idle()
                if other is not None and other[0] == m and not moving:
                    # 停著換了手型：新的組合從它出現的那一格開始算停住
                    self.state, self.mask, self.since, self.last_match = "holding", m, other[1], t
                    self.anchor = g.center
                    self.palms = [g.palm]
                    return
            if self.state == "ready":
                self._moving(t, slot, ctx, g)
                return
        self._holding(t, ctx, g, m)

    def _holding(self, t: float, ctx, g, m: str | None) -> None:
        if m is None:
            if self.state == "holding" and t - self.last_match <= ctx.cfg.flicker_grace:
                return  # 判不出來一兩格：不算放掉
            self._idle()
            return
        if m == self.blocked or not self._dirs(ctx, m):
            self._idle()
            return
        if self.state != "holding" or m != self.mask or dist2(g.center, self.anchor) > STILL * g.palm:
            # 新的組合，或手還在動：從這一格重新計時
            self._idle()
            self.state, self.mask, self.since, self.last_match = "holding", m, t, t
            self.anchor = g.center
            self.palms = [g.palm]
            return
        self.last_match = t
        self.palms.append(g.palm)
        if t - self.since >= self._hold(ctx, m):
            self.state = "ready"
            self.palm_ref = statistics.median(self.palms)
            x, y = g.center
            self.track = deque([(t, x, y)])
            self.zone_last = self.stroke_t0 = t
            # 主滑動的參數（四個方向；往下只拿來「用掉」這次準備）
            self.judge = judge_for(ctx, _SWIPE_OF, self.palm_ref, t, x, y)

    def _tmax(self) -> float:
        return max(max(p.time, p.stroke_time) for p in self.judge.params.values())

    def _moving(self, t: float, slot: Slot, ctx, g) -> None:
        x, y = g.center
        self.track.append((t, x, y))
        if self.pending is not None:
            self._confirm(t, slot, ctx)
            return
        tmax = self._tmax()
        while self.track and t - self.track[0][0] > tmax + 0.3:
            self.track.popleft()
        judge = self.judge
        was_moving = judge.mid_stroke
        v = judge.update(t, x, y, hand_margins(g))
        if judge.mid_stroke and not was_moving:
            self.stroke_t0 = judge.anchor[0]
        if dist2((x, y), self.anchor) <= STILL * self.palm_ref:
            self.zone_last = t
        if v is not None:
            self._verdict(t, slot, ctx, v)
            return
        if t - self.zone_last > tmax and not judge.mid_stroke:
            self._idle()  # 離開停住的地方太久還沒滑成：要再停一次（慢慢移動、繞一圈不會變成滑動）

    def _verdict(self, t: float, slot: Slot, ctx, v) -> None:
        if v.kind == "fire":
            self._swiped(t, slot, ctx, v.direction, float(v.data.get("distance", 0.0)), v.rule)
        else:
            # 有在試、沒滑成（太慢、太短、斜掉、太早出畫面）：這次準備用掉（收手不會變成反方向）
            self._idle()

    def _confirm(self, t: float, slot: Slot, ctx) -> None:
        """比食指又開著畫圈：滑到之後的這一小段路線一直轉彎＝在畫圈（不算、也不用掉）；夠久還是直的就算。"""
        t_hit, direction, palms, rule = self.pending
        if self._curved():
            self.pending = None
            self._idle()
        elif t - t_hit >= CONFIRM:
            self.pending = None
            self._fire(t, slot, ctx, direction, palms, rule)

    def _curved(self) -> bool:
        """從滑出去的那一點到現在：前半段與後半段的方向差太多＝走弧線（畫圈的一段）。"""
        t0 = self.stroke_t0
        pts = [(x, y) for (ti, x, y) in self.track if ti >= t0]
        if len(pts) < 3:
            return False
        segs = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:])]
        half = sum(segs) / 2
        acc, mid = 0.0, pts[-1]
        for p, s in zip(pts[1:], segs):
            acc += s
            if acc >= half:
                mid = p
                break
        a = math.atan2(mid[1] - pts[0][1], mid[0] - pts[0][0])
        b = math.atan2(pts[-1][1] - mid[1], pts[-1][0] - mid[0])
        return abs((b - a + math.pi) % (2 * math.pi) - math.pi) > CURVE_MAX

    def _swiped(self, t: float, slot: Slot, ctx, direction: str, palms: float, rule: str) -> None:
        mask = self.mask
        gid = _OWN.get((mask, direction))
        rb = self.return_block
        if rb is not None and rb[0] == direction and t < rb[1]:
            self._idle()  # 把手收回來：不算，也不再延長
            return
        if gid is not None and ctx.on(gid) and mask == "1000" and any(ctx.on(c) for c in _CIRCLES):
            self.pending = (t, direction, palms, rule)  # 先別急：可能是畫圈的一段
            return
        self._fire(t, slot, ctx, direction, palms, rule)

    def _fire(self, t: float, slot: Slot, ctx, direction: str, palms: float, rule: str) -> None:
        """``rule``：裁判用哪一條算的（fast｜stroke｜exit｜blur）。"""
        mask = self.mask
        gid = _OWN.get((mask, direction))
        if gid is not None and ctx.on(gid):
            data = {"mask": mask, "direction": direction, "blur": rule == "blur", "rule": rule,
                    "distance": round(palms, 2)}
            if ctx.fire(t, gid, slot.name, 0.85, data, owner=self):
                self.return_block = (_OPPOSITE[direction], t + RETURN_BLOCK)
                return
        # 沒開的方向（含往下、V 手勢與武裝滑動的別名）、冷卻中：這一下用掉這次準備
        if direction in DIRECTIONS:
            self.return_block = (_OPPOSITE[direction], t + RETURN_BLOCK)
        self._idle()

    def missing(self, t: float, slot: Slot, ctx) -> None:
        first = self.first_missing
        self.first_missing = False
        if self.state == "ready" and self.pending is not None:
            if t - self.pending[0] >= CONFIRM:  # 滑到了然後消失（模糊）：照算
                _t, direction, palms, _rule = self.pending
                self.pending = None
                self._fire(t, slot, ctx, direction, palms, "blur")
            return
        if self.state == "ready" and first and self.judge is not None:
            # 剛消失的第一格：滑出畫面、動態模糊（同一個裁判；沒成的不在這裡判，手可能馬上回來）
            v = self.judge.missing(t, first=True)
            if v is not None and v.kind == "fire":
                self._swiped(t, slot, ctx, v.direction, float(v.data.get("distance", 0.0)), v.rule)
                return
        if slot.gap(t) > ctx.cfg.lost_grace:
            self._idle()
            self.blocked = None  # 手離開畫面＝放掉了
