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
