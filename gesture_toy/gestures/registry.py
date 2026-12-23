"""手勢名稱的登記處：可以綁動作的手勢**只在這裡**決定。

- **正式名稱＝手勢庫目錄的 id**（``gestures/library/catalog.py``）：70 個內建手勢（``pose.*``、``motion.*``、``fingers.*``、``two.*``）
  ＋使用者自己錄的 ``custom.<id>``。設定檔的 ``[gestures.bindings]`` 驗證、設定畫面的綁定清單（``GET /api/gestures``）、
  模擬按鈕、鏡頭觸發的事件都用正式名稱。
- **舊名字繼續能用**（:data:`ALIASES`）：第一版只有一隻手的滑動與雙手張開，寫成 ``swipe_up``、``both_palms``。
  讀設定檔時一律換成正式名稱（``swipe_up`` → ``motion.swipe_up``、``right.swipe_left`` → ``right.motion.swipe_left``、
  ``both_palms`` → ``two.both_open``），所以舊的設定檔不用改；同一個手勢新舊名字都寫了＝設定檔錯誤（不知道聽哪一個）。
- **手指組合滑動**（``fingers.<組合>.swipe_<方向>``，``library/finger_swipes.py``）也是目錄的 id；
  其中跟原本的手勢是同一下動作的 5 個是別名（``fingers.1111.swipe_up`` → ``motion.swipe_up``、
  ``fingers.1100.swipe_left`` → ``motion.v_swipe_left``…），寫錯的組合（``0000``、不是四位、不是 0／1、往下）有自己的錯誤訊息。
- 單手的手勢可以加 ``left.``／``right.`` 前綴，只綁那一隻手；沒有前綴＝哪隻手都可以。雙手手勢不能加。
  查綁定的規則只在 ``config.Config.resolve_binding``。
- **只有會「觸發」的手勢能綁**：``two.zoom``、``motion.pinch_drag`` 是連續的（只送進度、沒有 fire），不能綁動作。
- 自訂手勢的檔案在 ``paths.gestures_dir()``；讀設定檔的時候還不知道有哪些，所以 ``custom.<id>`` 只檢查格式
  （檔案被刪掉了，設定檔照樣讀得起來，那個綁定只是不會觸發；設定畫面會標「找不到」）。
- 別的偵測器要加名字：:func:`register`（畫面與驗證就自動認得）。
"""

from __future__ import annotations

import re
import threading
from dataclasses import asdict, dataclass, field
from typing import Iterable

from .library import finger_swipes
from .library.catalog import CATEGORIES, PARAM_LIMITS, SPECS
from .library.custom import ID_RE as CUSTOM_ID_RE

HANDS = ("left", "right")
NAME_RE = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z0-9_-]+)*$")
CUSTOM_PREFIX = "custom."

# 第一版的名字 → 正式名稱（讀設定檔、模擬、舊的網頁都認得）
ALIASES: dict[str, str] = {
    "swipe_up": "motion.swipe_up",
    "swipe_down": "motion.swipe_down",
    "swipe_left": "motion.swipe_left",
    "swipe_right": "motion.swipe_right",
    "both_palms": "two.both_open",
    # 手指組合裡跟原本的手勢是同一下動作的（fingers.1111.swipe_up＝motion.swipe_up、fingers.1100.swipe_left＝V 手勢左滑）
    **finger_swipes.ALIASES,
}

# 畫面上用的圖示（icons.js 的名字）與一個 emoji；沒寫的用 hand
_LOOK: dict[str, tuple[str, str]] = {
    "pose.open_palm": ("hand", "✋"), "pose.fist": ("hand", "✊"), "pose.point": ("hand", "☝️"),
    "pose.v_sign": ("hand", "✌️"), "pose.three": ("hand", "🤟"), "pose.four": ("hand", "🖐️"),
    "pose.thumbs_up": ("hand", "👍"), "pose.thumbs_down": ("hand", "👎"), "pose.ok": ("hand", "👌"),
    "pose.pinch": ("pinch", "🤏"), "pose.rock": ("hand", "🤘"), "pose.call_me": ("hand", "🤙"),
    "pose.l_shape": ("hand", "👆"),
    "motion.swipe_up": ("arrow-up", "⬆️"), "motion.swipe_down": ("arrow-down", "⬇️"),
    "motion.swipe_left": ("arrow-left", "⬅️"), "motion.swipe_right": ("arrow-right", "➡️"),
    "motion.push": ("target", "🫸"), "motion.pull": ("back", "🫷"),
    "motion.circle_cw": ("refresh", "🔃"), "motion.circle_ccw": ("refresh", "🔄"),
    "motion.wave": ("hand", "👋"), "motion.v_swipe_left": ("arrow-left", "✌️"),
    "motion.v_swipe_right": ("arrow-right", "✌️"), "motion.pinch_drag": ("drag", "🤏"),
    "two.zoom": ("search", "🔍"), "two.spread": ("plus", "↔️"), "two.together": ("minus", "🤲"),
    "two.both_open": ("hands", "🙌"), "two.both_fists": ("hands", "✊"),
    **finger_swipes.LOOK,
}


@dataclass(frozen=True)
class GestureInfo:
    name: str          # 正式名稱（pose.thumbs_up、motion.swipe_up、two.both_open…）
    label: str         # 給人看的名字
    group: str         # 畫面上分組：靜態手勢、動態手勢、雙手…
    hint: str = ""     # 怎麼比
    icon: str = "hand"
    two_hands: bool = False  # 雙手手勢不能加 left./right.
    source: str = "library"  # 誰登記的（library＝手勢庫目錄；別的偵測器寫自己的名字）
    category: str = "static"
    glyph: str = ""
    bindable: bool = True    # 連續的手勢（沒有 fire）不能綁動作
    aliases: tuple[str, ...] = field(default=())


_lock = threading.Lock()
_registry: dict[str, GestureInfo] = {}


def register(info: GestureInfo) -> None:
    """登記一個手勢名稱（同名的會被取代）。"""
    if not NAME_RE.match(info.name) or info.name.split(".", 1)[0] in HANDS or info.name in ALIASES:
        raise ValueError(f"不合格的手勢名稱：{info.name!r}")
    with _lock:
        _registry[info.name] = info


def all_gestures() -> list[GestureInfo]:
    with _lock:
        return list(_registry.values())


def canonical(name: str) -> str:
    """舊名字 → 正式名稱（``swipe_up`` → ``motion.swipe_up``）；其他照原樣。"""
    return ALIASES.get(name, name)


def get(name: str) -> GestureInfo | None:
    with _lock:
        return _registry.get(canonical(name))


def split(key: str) -> tuple[str | None, str]:
    """``right.swipe_left`` → ("right", "swipe_left")；``swipe_up`` → (None, "swipe_up")。"""
    head, _, rest = key.partition(".")
    if head in HANDS and rest:
        return head, rest
    return None, key


def canonical_key(key: str) -> str:
    """綁定的 key 換成正式名稱：``right.swipe_left`` → ``right.motion.swipe_left``。"""
    hand, name = split(key)
    name = canonical(name)
    return f"{hand}.{name}" if hand else name


def is_custom(name: str) -> bool:
    return name.startswith(CUSTOM_PREFIX) and bool(CUSTOM_ID_RE.match(name[len(CUSTOM_PREFIX):]))


def why_not(key: str) -> str:
    """綁定的 key 為什麼不能用（給設定檔的錯誤訊息）；能用回空字串。"""
    hand, name = split(key)
    name = canonical(name)
    if is_custom(name):
        return ""
    if name.startswith(CUSTOM_PREFIX):
        return "自訂手勢的 id 只能用小寫英數字、- 和 _（custom.<id>，1～32 字）"
    info = get(name)
    if info is None and name.startswith(finger_swipes.PREFIX):
        return finger_swipes.why_not(name) or "不認得這個手勢"
    if info is None:
        return "不認得這個手勢"
    if not info.bindable:
        return f"「{info.label}」是連續的手勢（只送位置、比例，沒有「觸發」的那一下），不能綁動作"
    if hand and info.two_hands:
        return f"「{info.label}」要兩隻手一起比，前面不能加 {hand}."
    return ""


def valid_binding_key(key: str) -> bool:
    return not why_not(key)


def binding_keys() -> list[str]:
    """所有能寫進 [gestures.bindings] 的名字（含 left./right. 的變化；給「是不是打錯字」用）。"""
    out = []
    for info in all_gestures():
        if not info.bindable:
            continue
        out.append(info.name)
        if not info.two_hands:
            out += [f"{h}.{info.name}" for h in HANDS]
    return out + list(ALIASES)


def gestures_of(keys: Iterable[str]) -> set[str]:
    """一串綁定的 key → 用到的手勢（正式名稱、不含手）。給手勢庫的 ``enabled``。"""
    return {canonical(split(k)[1]) for k in keys}


def look(name: str) -> tuple[str, str]:
    """(icons.js 的圖示名稱, emoji)。"""
    if name.startswith(CUSTOM_PREFIX):
        return ("star", "⭐")
    return _LOOK.get(canonical(name), ("hand", "🖐️"))


def public() -> list[dict]:
    return [asdict(i) for i in all_gestures()]


def describe(entries: Iterable[dict]) -> list[dict]:
    """手勢庫的目錄（``engine.catalog()``，含自訂）加上畫面要的：圖示、能不能綁、能不能分左右手、舊名字、參數範圍。"""
    back: dict[str, list[str]] = {}
    for old, new in ALIASES.items():
        back.setdefault(new, []).append(old)
    out = []
    for e in entries:
        gid = e["id"]
        icon, glyph = look(gid)
        d = dict(e)
        d.update(icon=icon, glyph=glyph, bindable=bool(e.get("fires", True)), two_hands=e.get("hands", 1) == 2,
                 aliases=back.get(gid, []),
                 limits={k: list(PARAM_LIMITS[k]) for k in e.get("params", {}) if k in PARAM_LIMITS})
        out.append(d)
    return out


def categories() -> list[dict]:
    return [{"id": k, "label": v} for k, v in CATEGORIES.items()]


# ---------------------------------------------------------------- 手勢庫的目錄（單一真理）登記成能綁的名字
for _s in SPECS:
    _icon, _glyph = _LOOK.get(_s.id, ("hand", "🖐️"))
    register(GestureInfo(
        _s.id, _s.name, CATEGORIES[_s.category], _s.how, _icon, two_hands=_s.hands == 2, source="library",
        category=_s.category, glyph=_glyph, bindable=_s.fires,
        aliases=tuple(k for k, v in ALIASES.items() if v == _s.id),
    ))


# ---------------------------------------------------------------- 新增工具的精靈：推薦哪幾個手勢（P8）
# v040-experience 2.2 第 3 步、settings-redesign 9.2／9.3。**純函式**：只讀設定與手勢庫的目錄，不寫、不執行、不碰網路。
# 衝突的規則**不在這裡**：一律問 controls.binding_conflicts（P10 那一張表：SYSTEM_SHAPES、LOOKALIKE、FINGER_POSES…）；
# 這裡只決定：哪幾種衝突算「不推薦」、有後果的動作只配哪種手勢、沒有紀錄時照什麼順序。

PREP_HOLD = 0.8   # 停多久以上才算「要準備」：有後果的動作只配要先準備（張開手掌武裝）或要停這麼久的手勢（1.9、§9.3）
# 沒有紀錄時的固定順序（2.2 第 3 步：OK、搖滾、打電話、L 形、倒讚、讚、比 V；再來是好比又不容易誤觸的動作、手指組合、雙手）
PREFERRED = (
    "pose.ok", "pose.rock", "pose.call_me", "pose.l_shape", "pose.thumbs_down", "pose.thumbs_up", "pose.v_sign",
    "motion.circle_cw", "motion.circle_ccw", "fingers.1001.swipe_up", "fingers.1001.swipe_left",
    "fingers.1001.swipe_right", "fingers.1100.swipe_up", "motion.v_swipe_left", "motion.v_swipe_right",
    "motion.swipe_left", "motion.swipe_right", "two.both_fists", "two.spread", "two.together",
)
# 有後果的動作先推薦這些（要先準備、風險不高）；靜態手勢要調成停 1 秒（PREP_HOLD 以上）才排在後面
PREFERRED_CAREFUL = ("motion.swipe_left", "motion.swipe_right", "two.both_fists", "motion.swipe_down",
                     "motion.push", "motion.pull", "two.both_open", "motion.swipe_up")
# controls.binding_conflicts 回這幾種的，不推薦（2.2 第 3 步的第 2 點：系統在用的、一個是另一個的開頭、容易看錯、誤觸風險高、
# 危險的鍵配不用準備的手勢）；「hand」（另一隻手綁了別的）只是提示，那個手勢本來就算「已經在用」
NOT_RECOMMENDED = frozenset({"system", "prefix", "lookalike", "risk", "danger"})
# 送出去收不回來的鍵在 controls.DANGEROUS_KEYS（Alt+F4、Ctrl+W、Delete、Enter、Win+L…）；精靈另外把「貼上、復原、剪下」
# 也當成有後果（2.2 第 3 步的第 4 點：比錯一次就貼到別的地方、復原掉剛打的字）
CAREFUL_KEYS: dict[frozenset, str] = {frozenset(k.split("+")): v for k, v in {
    "ctrl+v": "貼上", "ctrl+z": "復原", "ctrl+x": "剪下", "ctrl+y": "重做", "ctrl+shift+z": "重做",
    "ctrl+shift+v": "貼上純文字", "shift+insert": "貼上",
}.items()}
RECOMMEND_LIMIT = 4


def _spec_of(gid: str, catalog: dict | None) -> dict:
    if catalog and gid in catalog:
        return catalog[gid]
    from .library.catalog import BY_ID

    s = BY_ID.get(gid)
    return s.to_dict() if s is not None else {}


def _action_facts(action, cfg) -> dict:
    """精靈要知道的：id（已經有的動作；草稿是空字串）、類型、按鍵、是哪一組內建工具的、那一組建議的手勢、有沒有後果。

    ``action``：動作 id（字串）、``config.Action``、或網頁的草稿（``dict(type="hotkey", keys=[...])``）。"""
    from .. import kits as kitsmod

    if isinstance(action, str):
        aid, a = action, cfg.actions.get(action)
    elif isinstance(action, dict):
        aid, a = "", None
        if isinstance(action.get("id"), str) and action["id"] in cfg.actions:
            aid, a = action["id"], cfg.actions[action["id"]]
    else:
        aid, a = getattr(action, "id", ""), action
    if a is not None:
        atype, keys, label = a.type, tuple(a.keys), a.label
    else:
        d = action if isinstance(action, dict) else {}
        atype = str(d.get("type", ""))
        keys = tuple(str(k).strip().lower() for k in d.get("keys", ()) if isinstance(k, str)) \
            if isinstance(d.get("keys"), (list, tuple)) else ()
        label = str(d.get("label", ""))
    kc = getattr(cfg, "kits", None)
    view = getattr(kc, "view", None)
    cat = view.catalog if view is not None else kitsmod.catalog()
    kid = cat.owner.get(aid) if aid else None
    kit = cat.kits.get(kid) if kid else None
    suggested = [g for g, x in (kit.suggested.items() if kit else ()) if x == aid]
    danger = bool(aid) and ((kc is not None and kc.danger(aid)) or bool(kit and aid in kit.danger))
    return {"id": aid, "type": atype, "keys": keys, "label": label, "kit": kid, "kit_name": kit.name if kit else "",
            "suggested": suggested, "danger": danger}


def careful_reason(action, cfg) -> str:
    """這個動作有沒有後果（只配要準備的手勢）：有＝一句為什麼；沒有＝空字串。

    內建工具組標了 ``danger`` 的（P5：關分頁、關視窗、鎖定…）、會送「送出去收不回來」的鍵的（``controls.DANGEROUS_KEYS``）、
    貼上／復原／剪下（:data:`CAREFUL_KEYS`）。"""
    from .. import controls

    f = _action_facts(action, cfg)
    if f["danger"]:
        return f"「{f['label'] or f['id']}」有後果（{f['kit_name'] or '內建工具組'}標的）"
    if f["type"] == "hotkey" and f["keys"]:
        s = controls._set(f["keys"])
        if s in controls.DANGEROUS_KEYS:
            return f"會送 {controls.shown(f['keys'])}：送出去收不回來"
        if s in CAREFUL_KEYS:
            return f"會送 {controls.shown(f['keys'])}（{CAREFUL_KEYS[s]}）：比錯一次就做在不對的地方"
    return ""


def effective_hold(gid: str, spec: dict, cfg) -> float | None:
    """這個手勢現在要停幾秒（設定檔的 ``[gestures.params]`` 優先）；沒有「停住」這一段的＝None。"""
    over = (getattr(cfg, "gesture_params", {}) or {}).get(gid) or {}
    hold = over.get("hold", (spec.get("params") or {}).get("hold"))
    return float(hold) if isinstance(hold, (int, float)) and not isinstance(hold, bool) else None


def prep_problem(gid: str, spec: dict, hold: float | None) -> str:
    """有後果的動作能不能配這個手勢：能＝空字串；不能＝為什麼（給畫面、測試）。

    規則（P5 留給這一包的，2.2 第 3 步的第 4 點、settings-redesign 9.3）：**要先準備**（張開手掌武裝的 ``clutch``，
    或要停 :data:`PREP_HOLD` 秒以上），而且**誤觸風險不是高**。"""
    if spec.get("risk") == "high":
        return "誤觸風險高：有後果的動作不配它"
    if spec.get("clutch") or (hold is not None and hold >= PREP_HOLD - 1e-9):
        return ""
    how = f"停 {hold:g} 秒就觸發" if hold is not None else "不用先準備就會觸發"
    return f"{how}：有後果的動作只配要先準備、或要停 {PREP_HOLD:g} 秒以上的手勢"


def prep_fix(gid: str, spec: dict, cfg) -> dict | None:
    """不夠「要準備」的靜態手勢，調鈍一段（``controls.sensitivity`` 的「鈍」，0.6 → 1.0 秒）就夠的話：要改的參數；不行＝None。"""
    from .. import controls

    if spec.get("risk") == "high" or spec.get("clutch") or "hold" not in (spec.get("params") or {}):
        return None
    info = controls.sensitivity(gid, spec.get("params") or {}, (getattr(cfg, "gesture_params", {}) or {}).get(gid),
                                cfg.detector.sensitivity)
    if not info or info.get("global") or info.get("param") != "hold":
        return None
    dull = info["values"]["dull"]
    return {"hold": dull} if dull >= PREP_HOLD - 1e-9 else None


def _bound_overlap(cfg, gid: str, hand: str | None) -> list[tuple[str, str]]:
    """``gid`` 已經綁的、跟 ``hand`` 會撞的：[(綁定的 key, 動作 id)]。不分手＝每一個都撞；分手＝同一隻手或不分手的那個。"""
    out = []
    for k, aid in cfg.bindings.items():
        h2, g2 = split(k)
        if canonical(g2) != gid:
            continue
        if hand is None or h2 is None or h2 == hand:
            out.append((k, aid))
    return out


def _alabel(cfg, aid: str) -> str:
    a = cfg.actions.get(aid)
    return a.label if a is not None else aid


def recommend(action, cfg, hand_pref: str | None = None, *, catalog: dict | None = None,
              stats: dict | None = None, limit: int = RECOMMEND_LIMIT) -> dict:
    """精靈第 3 步：給這個動作挑哪幾個手勢（v040-experience 2.2）。**純函式**（只讀 ``cfg`` 與手勢庫的目錄）。

    - ``action``：動作 id、``config.Action``、或網頁的草稿（還沒存的新動作）。
    - ``hand_pref``：``"left"``｜``"right"``｜None（兩手都可以）。分手的時候不推薦雙手手勢。
    - ``catalog``：手勢 id → 手勢庫目錄的那一項（``rt.gestures_public()``，含自訂）；沒給＝內建的 70 個。
    - ``stats``：``{手勢 id: {"seen": 試了幾次, "ok": 成了幾次}}``（``usage.json`` 的 ``gestures``）：成過的排前面。

    推薦的（``recommended``，最多 ``limit`` 個）＝還沒綁（這隻手）、能綁、不是系統在用的手型（捏、張開手掌、食指、握拳：
    ``controls.SYSTEM_SHAPES``）、``controls.binding_conflicts`` 沒有 :data:`NOT_RECOMMENDED` 的衝突、風險低
    （有後果的動作：要先準備、風險不是高；靜態手勢調鈍成停 1 秒也算，``params`` 寫要改的數字）。順序：內建工具組建議的
    （標「建議」）→ 你比成過的 → :data:`PREFERRED`（有後果的：:data:`PREFERRED_CAREFUL`）→ 其他。
    另外回：``used``（已經在用的：可以「換過來」）、``others``（其他每一個：能不能用、為什麼）、``record``（錄一個自己的）。"""
    from .. import controls

    hand = hand_pref if hand_pref in HANDS else None
    facts = _action_facts(action, cfg)
    careful = careful_reason(action, cfg)
    probe = facts["id"] or "__wizard_new__"   # 還沒存的動作：衝突照樣算得出來（它自己不在設定裡）
    entries: list[dict] = list(catalog.values()) if catalog else [_spec_of(s.name, None) for s in all_gestures()
                                                                  if s.source == "library"]
    stats = stats or {}
    rank_suggest = {g: i for i, g in enumerate(facts["suggested"])}
    order = PREFERRED_CAREFUL + PREFERRED if careful else PREFERRED
    rank_fixed = {g: i for i, g in enumerate(dict.fromkeys(order))}
    system = set(controls.SYSTEM_SHAPES)

    picks: list[tuple[tuple, dict]] = []
    used: list[dict] = []
    others: list[dict] = []
    for n, e in enumerate(entries):
        gid = e.get("id", "")
        info = get(gid)
        bindable = e.get("fires", True) if info is None else info.bindable
        if not gid or not bindable or (not is_custom(gid) and info is None):
            continue
        two = e.get("hands", 1) == 2
        if two and hand:
            continue  # 雙手手勢不能只綁一隻手
        key = f"{hand}.{gid}" if hand else gid
        _icon, glyph = look(gid)
        base = {"gesture": gid, "key": key, "name": e.get("name") or (info.label if info else gid), "glyph": glyph,
                "how": e.get("how", ""), "category": e.get("category", ""), "risk": e.get("risk", ""),
                "clutch": bool(e.get("clutch")), "two_hands": two}
        hold = effective_hold(gid, e, cfg)
        overlap = [(k, aid) for k, aid in _bound_overlap(cfg, gid, hand) if aid != facts["id"] or not facts["id"]]
        mine = facts["id"] and any(aid == facts["id"] for _k, aid in _bound_overlap(cfg, gid, hand))
        # 有後果的動作：要準備、風險不是高；不夠的靜態手勢調鈍就夠（只在沒有別的綁定會跟著變的時候）
        fix = None
        why_not = ""
        if careful:
            why_not = prep_problem(gid, e, hold)
            if why_not:
                others_left = [k for k, _a in _bound_overlap(cfg, gid, None) if k != key]
                fix = prep_fix(gid, e, cfg) if not others_left else None
                if fix:
                    why_not = ""
        if mine:
            continue  # 這個動作本來就綁著它
        if overlap:
            k0, a0 = overlap[0]
            used.append({**base, "action": a0, "label": _alabel(cfg, a0), "bound_key": k0, "basic": a0.startswith("ui."),
                         "allowed": not why_not, "why": why_not, **({"params": fix} if fix else {})})  # 你本來就在用它：換過來照樣可以
            continue
        conflicts = controls.binding_conflicts(cfg, key, probe, catalog)
        # 調鈍成停 1 秒就是在解「有後果配不用準備」：那一條（danger）不算
        worst = [c for c in conflicts if c.code in NOT_RECOMMENDED and not (fix and c.code == "danger")]
        if gid in system or worst or why_not or (not careful and e.get("risk") not in ("low", "")) \
                or (careful and e.get("risk") == "high"):
            text = why_not or (worst[0].text if worst else "")
            if not text and gid in system:
                text = "系統自己在用的手型"
            if not text and e.get("risk") not in ("low", ""):
                text = "誤觸風險" + {"medium": "中等", "high": "高"}.get(e.get("risk", ""), "") + "：" \
                       + (e.get("risk_note") or "比較容易無意間比出來")
            level = "block" if why_not else ("warn" if (worst or gid in system or e.get("risk") == "high") else "info")
            others.append({**base, "allowed": not why_not, "why": text, "level": level,
                           **({"params": fix} if fix else {})})
            continue
        s = stats.get(gid) or {}
        ok_n = int(s.get("ok", 0) or 0)
        seen_n = int(s.get("seen", 0) or 0)
        if gid in rank_suggest:
            tag, reason = "建議", f"{facts['kit_name'] or '內建工具'}建議的手勢"
        elif ok_n > 0:
            tag, reason = "做得成", f"你比成過 {ok_n} 次"
        elif careful and fix:
            tag, reason = "", f"會調成停 {fix['hold']:g} 秒才觸發（有後果的動作要停久一點）"
        elif careful:
            tag, reason = "", "要先準備：不會不小心送出去"
        else:
            tag, reason = "", "好比、不容易誤觸"
        rank = (0 if gid in rank_suggest else 1, rank_suggest.get(gid, 0),
                0 if ok_n > 0 else 1, -(ok_n / max(seen_n, ok_n, 1)), -ok_n,
                1 if fix else 0,  # 調鈍的靜態手勢排在本來就要準備的後面
                rank_fixed.get(gid, len(rank_fixed)), 1 if is_custom(gid) else 0, n)
        picks.append((rank, {**base, "tag": tag, "reason": reason, **({"params": fix} if fix else {})}))
    picks.sort(key=lambda x: x[0])
    recommended = [p for _r, p in picks[:limit]]
    others = [p for _r, p in picks[limit:]] + others
    for o in others:
        o.setdefault("allowed", True)
        o.setdefault("why", "")
    return {
        "careful": careful,
        "hand": hand,
        "recommended": recommended,
        "used": used,
        "others": others,
        "exhausted": not recommended,
        "record": {"label": "錄一個我自己的", "sub": "比 5 次，約 20 秒（要開鏡頭）"},
    }
