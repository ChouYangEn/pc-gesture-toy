"""手勢名稱的登記處：可以綁動作的手勢**只在這裡**列。

- 設定檔的 ``[gestures.bindings]`` 驗證、設定畫面的綁定清單（``GET /api/gestures``）、模擬按鈕都讀這一份。
- 名字可以帶點（``pose.thumbs_up``、``motion.circle_cw``、``custom.<id>``）：別的偵測器（例如之後的手勢庫）
  用 :func:`register` 登記自己的名字，畫面與驗證就自動認得，不用改這裡以外的程式。
- 單手的手勢可以加 ``left.``／``right.`` 前綴，只綁那一隻手；沒有前綴＝哪隻手都可以。
  查綁定的規則只在 ``config.Config.resolve_binding``。
"""

from __future__ import annotations

import re
import threading
from dataclasses import asdict, dataclass

HANDS = ("left", "right")
NAME_RE = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z0-9_-]+)*$")


@dataclass(frozen=True)
class GestureInfo:
    name: str          # 綁定用的名字（swipe_up、both_palms、pose.thumbs_up…）
    label: str         # 給人看的名字
    group: str         # 畫面上分組：滑動、雙手、靜態手勢…
    hint: str = ""     # 怎麼比
    icon: str = "hand"
    two_hands: bool = False  # 雙手手勢不能加 left./right.
    source: str = "core"     # 誰登記的（core＝detector.py；別的偵測器寫自己的名字）


_lock = threading.Lock()
_registry: dict[str, GestureInfo] = {}


def register(info: GestureInfo) -> None:
    """登記一個手勢名稱（同名的會被取代）。"""
    if not NAME_RE.match(info.name) or info.name.split(".", 1)[0] in HANDS:
        raise ValueError(f"不合格的手勢名稱：{info.name!r}")
    with _lock:
        _registry[info.name] = info


def all_gestures() -> list[GestureInfo]:
    with _lock:
        return list(_registry.values())


def get(name: str) -> GestureInfo | None:
    with _lock:
        return _registry.get(name)


def split(key: str) -> tuple[str | None, str]:
    """``right.swipe_left`` → ("right", "swipe_left")；``swipe_up`` → (None, "swipe_up")。"""
    head, _, rest = key.partition(".")
    if head in HANDS and rest:
        return head, rest
    return None, key


def valid_binding_key(key: str) -> bool:
    hand, name = split(key)
    info = get(name)
    if info is None:
        return False
    return not (hand and info.two_hands)


def binding_keys() -> list[str]:
    """所有能寫進 [gestures.bindings] 的名字（含 left./right. 的變化）。"""
    out = []
    for info in all_gestures():
        out.append(info.name)
        if not info.two_hands:
            out += [f"{h}.{info.name}" for h in HANDS]
    return out


def public() -> list[dict]:
    return [asdict(i) for i in all_gestures()]


# ---------------------------------------------------------------- detector.py 認得的
for _info in (
    GestureInfo("swipe_up", "上滑", "滑動", "張開手掌停住 → 往上滑", "arrow-up"),
    GestureInfo("swipe_down", "下滑", "滑動", "張開手掌停住 → 往下滑（放下手也很像，預設不綁）", "arrow-down"),
    GestureInfo("swipe_left", "左揮", "滑動", "張開手掌停住 → 往左揮", "arrow-left"),
    GestureInfo("swipe_right", "右揮", "滑動", "張開手掌停住 → 往右揮", "arrow-right"),
    GestureInfo("both_palms", "雙手張開停住", "雙手", "兩隻手都張開、停住 1 秒（預設：手勢鎖，暫停／繼續）", "hands",
                two_hands=True),
):
    register(_info)
