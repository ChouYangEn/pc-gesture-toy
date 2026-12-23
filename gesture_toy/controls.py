"""操作與按鍵：一張表、``[hotkeys]``、「現在可以做什麼」（小抄）、衝突（**P10**）。

設計：docs/plans/settings-redesign.md 第 2 節（一張表、衝突）、12.2（``[hotkeys]``）；docs/plans/v040-experience.md 5.3（小抄）、
6.3 E（打字搜尋：網頁那一邊，``web/controls.js``）、9.7（滑鼠的鍵）。約定：docs/plans/v040-contract.md「P10」。

這支有四樣東西：

- **``[hotkeys]``＝全域快捷鍵的唯一一張表**（:class:`HotkeysConfig`；config.py 的 ``_hotkeys`` 讀它、檢查它）。
  舊的 ``[app] summon_hotkey``、``[air_mouse] hotkey`` **照讀**：它們是這張表的 ``ui.toggle``、``lab.air_mouse`` 兩格
  （:data:`LEGACY`）；兩邊都寫而且不一樣＝設定檔錯誤（說留哪一個）。讀完之後那兩個舊欄位換成生效的那一組，所以 runtime
  照舊用它們註冊那兩格（:data:`RUNTIME_TARGETS`）；**其他格由這裡註冊**（:class:`ControlsExt` 的 ``start``／``on_config``：
  設定一改就重新註冊；``RegisterHotKey`` 失敗＝一句中文說是別的程式在用）。設定畫面改快捷鍵一律寫 ``[hotkeys]``、
  拿掉舊的那一行（``controls_set_hotkey``）。
- **一張表**（:func:`table`）：每一個基本操作（叫出、用手選、數字鍵、暫停、空中滑鼠…）的啟動器裡的鍵（固定、不給改，
  只列出來）、全域快捷鍵、滑鼠、手勢（哪隻手、三段敏感度）；「我的捷徑」（有手勢或全域快捷鍵的動作）；「沒在用的」。
  從設定檔算出來，不是第二份資料。
- **衝突**（:func:`binding_conflicts`、:func:`hotkey_conflicts`、:func:`check`）：規則是資料（:data:`SYSTEM_SHAPES`、
  :data:`LOOKALIKE`、:data:`FINGER_POSES`、:data:`SYSTEM_COMBOS`…）。存檔前網頁先問 ``POST /api/controls/check``（只算不寫）：
  同一組鍵、同一個手勢換過去要人按「換過去」，其他的說出來、人確定才存。驗證器（:func:`keys_problem`，config.py 叫）
  另外擋死不能用的（重複的全域快捷鍵、會吃掉打字的單鍵、Windows 保留的、動作送的就是自己的快捷鍵）。
- **小抄**（:func:`cheatsheet`）：從同一份設定算，**只列開著的**。

這裡不執行任何東西、不碰網路；唯一寫檔的是設定畫面的那一個修改（``controls_set_hotkey``：只改 tomlkit 文件，寫檔前照樣過
同一個驗證器、要版本、先備份）。全域快捷鍵按下去用 id 執行（``Runtime.run_action``，跟按一顆球一樣）。
模組層只 import 標準庫與套件裡的純 Python（config.py、doctor.py 會 import 這支）；tomlkit、fastapi 在用到的地方才 import。
"""

from __future__ import annotations

import logging
import threading
import time
import tomllib
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from .gestures import registry
from .gestures.library import finger_swipes
from .hooks import Extension, settings_op
from .platform import keys as keymod

log = logging.getLogger(__name__)

HOTKEY_TARGETS = ("lab.air_mouse",)  # 不是動作、但可以有全域快捷鍵的（[air_mouse] hotkey 的那一格）
# 舊的兩個鍵（settings-redesign 12.2）：讀檔時當成 [hotkeys] 的同一格；設定畫面改快捷鍵時寫到 [hotkeys]、拿掉舊的那一行
LEGACY: dict[str, tuple[str, str]] = {"ui.toggle": ("app", "summon_hotkey"), "lab.air_mouse": ("air_mouse", "hotkey")}
RUNTIME_TARGETS = frozenset(LEGACY)  # 這兩格由 runtime 註冊（[app]／[air_mouse] 的老路）；其他格由 ControlsExt 註冊
TARGET_LABELS = {"ui.toggle": "叫出／收起啟動器", "lab.air_mouse": "空中滑鼠 開始／停止", "ui.lock": "暫停全部手勢",
                 "ui.show": "叫出啟動器", "ui.hide": "收起啟動器", "ui.practice": "練習場", "ui.box": "手勢盒"}
MAX_KEYS = 6
MOD_ORDER = ("ctrl", "alt", "shift", "win")
# 沒有 Ctrl／Alt／Win 時一按就會吃掉別的程式裡打字、移動的鍵（F 鍵、媒體鍵、PrtSc 不算）：驗證器擋
TYPING = frozenset(
    list("abcdefghijklmnopqrstuvwxyz0123456789")
    + ["space", "enter", "esc", "tab", "backspace", "delete", "insert", "home", "end", "pageup", "pagedown",
       "left", "right", "up", "down", "capslock", "semicolon", "equal", "comma", "minus", "period", "slash",
       "backtick", "lbracket", "backslash", "rbracket", "quote"])
# Windows 自己保留、RegisterHotKey 一定拿不到的：驗證器擋
RESERVED = {frozenset({"ctrl", "alt", "delete"}): "Ctrl+Alt+Del 是 Windows 的安全畫面",
            frozenset({"win", "l"}): "Win+L 是 Windows 的鎖定"}
# 跟大家常用的鍵撞（settings-redesign 2.3）：註冊得到，但每個程式裡按它都會變成 GestureToy 的——警告
SYSTEM_COMBOS: dict[frozenset, str] = {frozenset(k.split("+")): v for k, v in {
    "alt+tab": "切換視窗", "alt+f4": "關閉視窗", "alt+space": "視窗選單", "alt+enter": "內容／全螢幕",
    "ctrl+c": "複製", "ctrl+v": "貼上", "ctrl+x": "剪下", "ctrl+z": "復原", "ctrl+y": "重做", "ctrl+a": "全選",
    "ctrl+s": "存檔", "ctrl+f": "尋找", "ctrl+p": "列印", "ctrl+n": "新視窗", "ctrl+t": "新分頁", "ctrl+w": "關分頁",
    "ctrl+r": "重新整理", "ctrl+l": "網址列", "ctrl+o": "開啟", "ctrl+tab": "下一個分頁",
    "ctrl+shift+tab": "上一個分頁", "ctrl+shift+t": "重新打開分頁", "ctrl+shift+esc": "工作管理員",
    "ctrl+esc": "開始功能表", "ctrl+shift+n": "無痕視窗",
}.items()}
# 送出去就收不回來的鍵（v040-experience 1.9、settings-redesign 9.3）：配上不用準備就會觸發的手勢＝警告
DANGEROUS_KEYS = {frozenset(k.split("+")) for k in (
    "alt+f4", "ctrl+w", "ctrl+f4", "ctrl+shift+w", "ctrl+q", "delete", "shift+delete", "enter", "win+l")}


def _ordered(keys: Iterable[str]) -> list[str]:
    ks = list(keys)
    return [m for m in MOD_ORDER if m in ks] + [k for k in ks if k not in MOD_ORDER]


def shown(keys: Iterable[str]) -> str:
    """``("alt","ctrl","space")`` → ``Ctrl+Alt+Space``（修飾鍵照 Ctrl Alt Shift Win 排）。"""
    return "+".join(keymod.display(k) for k in _ordered(keys))


def _set(keys: Iterable[str]) -> frozenset:
    return frozenset(keymod.canonical(k) if keymod.lookup(k) else k for k in keys)


def main_keys(keys: Iterable[str]) -> list[str]:
    return [k for k in keys if k not in keymod.MODIFIERS]


def keys_problem(keys: tuple[str, ...], action: Any = None) -> str:
    """一組**新寫的**全域快捷鍵（``[hotkeys]``）能不能用；能用回空字串（驗證器用）。舊的兩格不過這一關
    （0.3.0 的設定檔不改一個字就讀得進來）。``action``：那一格的動作（``config.Action``；``lab.air_mouse`` 沒有）。"""
    if not keys:
        return ""
    mains = main_keys(keys)
    if len(mains) != 1:
        return f"全域快捷鍵要剛好一個主鍵（再加 Ctrl／Alt／Shift／Win），現在是 {shown(keys)}"
    s = _set(keys)
    if s in RESERVED:
        return f"{RESERVED[s]}，註冊不了：換一組"
    if not s & {"ctrl", "alt", "win"} and mains[0] in TYPING:
        return f"{shown(keys)} 沒有 Ctrl／Alt／Win：每個程式裡打字、移動都會被 GestureToy 拿走。加上 Ctrl、Alt 或 Win"
    if action is not None and getattr(action, "type", "") == "hotkey" and _set(action.keys) == s:
        return f"「{action.label}」送的就是 {shown(keys)}：當它自己的全域快捷鍵，按一下就會一直觸發自己。換一組"
    return ""


@dataclass(frozen=True)
class HotkeysConfig:
    """``[hotkeys]``：``"ui.toggle" = ["ctrl", "alt", "space"]``；空的 list＝這一格不設。

    - ``keys``：``[hotkeys]`` 寫的（契約：沒寫就是空的）。
    - ``table``：**生效的**整張表＝``[hotkeys]``＋舊的兩格（``[app] summon_hotkey``、``[air_mouse] hotkey``）＋預設。
    - ``source``：每一格從哪裡來（``[hotkeys]``｜``[app] summon_hotkey``｜``[air_mouse] hotkey``｜``預設``）。
    """

    keys: dict[str, tuple[str, ...]] = field(default_factory=dict)
    table: dict[str, tuple[str, ...]] = field(default_factory=dict)
    source: dict[str, str] = field(default_factory=dict)

    def get(self, target: str) -> tuple[str, ...]:
        return self.table.get(target, self.keys.get(target, ()))


def effective(cfg: Any) -> dict[str, tuple[str, ...]]:
    """生效的全域快捷鍵（含沒設的空格）。舊的兩格以 ``cfg.app``／``cfg.air_mouse``（讀檔時已經換成生效的那一組）為準。"""
    out = {"ui.toggle": tuple(cfg.app.summon_hotkey), "lab.air_mouse": tuple(cfg.air_mouse.hotkey)}  # 舊的兩格在最前面
    for t, ks in {**cfg.hotkeys.keys, **cfg.hotkeys.table}.items():
        out.setdefault(t, tuple(ks))
    return out


def source_of(cfg: Any, target: str) -> str:
    return cfg.hotkeys.source.get(target, "[hotkeys]" if target in cfg.hotkeys.keys else "預設")


def target_label(cfg: Any, target: str) -> str:
    if target in TARGET_LABELS:
        return TARGET_LABELS[target]
    a = cfg.actions.get(target) if cfg is not None else None
    return a.label if a is not None else target


# ---------------------------------------------------------------- 設定畫面的寫入：改一格全域快捷鍵

@settings_op("controls_set_hotkey")
def set_hotkey(doc: Any, op: dict) -> None:
    """``{"op": "controls_set_hotkey", "target": "ui.lock", "keys": ["ctrl","alt","p"]}``：寫 ``[hotkeys]`` 的一格。

    - ``keys = []``：這一格不要快捷鍵（舊的兩格寫成 ``[]``，不然會回到預設；其他格就是拿掉）。
    - ``keys = null``：拿掉這一格（舊的兩格回到預設）。
    - 舊的兩格（``ui.toggle``、``lab.air_mouse``）：一律拿掉 ``[app] summon_hotkey``／``[air_mouse] hotkey`` 那一行（12.2）。
    只改文件；按鍵名、target 存不存在、重複、能不能當全域快捷鍵都交給驗證器（config.py 的 ``_hotkeys``）。"""
    import tomlkit

    from .settings import SettingsError, _bind_del  # _bind_del：拿掉一個 key（"ui.lock" = … 或手寫的巢狀 ui.lock = …）

    target, keys = op.get("target"), op.get("keys")
    if not isinstance(target, str) or not target or len(target) > 80:
        raise SettingsError("controls_set_hotkey 要有 target（動作 id）")
    if keys is not None and (not isinstance(keys, list) or len(keys) > MAX_KEYS
                             or not all(isinstance(k, str) and 0 < len(k) <= 24 for k in keys)):
        raise SettingsError(f"keys 要是最多 {MAX_KEYS} 個按鍵名稱的 list（或 null＝回到預設）")
    tbl = doc.get("hotkeys")
    if tbl is None:
        tbl = tomlkit.table()
        doc["hotkeys"] = tbl
    if not isinstance(tbl, dict):
        raise SettingsError("[hotkeys] 要是一個表格")
    _bind_del(tbl, target)
    if target in LEGACY:
        sec, key = LEGACY[target]
        old = doc.get(sec)
        if isinstance(old, dict) and key in old:
            del old[key]
    if keys is not None and (keys or target in LEGACY):
        tbl[target] = [k.strip().lower() for k in keys]
    if not tbl and "hotkeys" in doc:
        del doc["hotkeys"]


# ---------------------------------------------------------------- 手勢的三段敏感度（settings-redesign 2.2、5）

SENSE_LEVELS = ("sharp", "normal", "dull")
SENSE_LABELS = {"sharp": "靈", "normal": "一般", "dull": "鈍"}
# 一種手勢動哪一個參數、三段各怎麼從預設值算（mode：scale＝×、excess＝1 以上的部分 ×、deficit＝1 以下的部分 ×、int＝× 後取整數）。
# 寫進 [gestures.params] 的還是同一批數字（不加新機制）；「一般」＝拿掉覆寫、回到預設。沒列的：有 hold 的就調 hold。
_HOLD = ("hold", "scale", 2 / 3, 5 / 3)       # 停住類：0.6 → 0.4／1.0（2.2 的起始值）
SENSE_RULES: dict[str, tuple[str, str, float, float]] = {
    "motion.v_swipe_left": ("distance", "scale", 0.8, 1.25),
    "motion.v_swipe_right": ("distance", "scale", 0.8, 1.25),
    "motion.push": ("ratio", "excess", 2 / 3, 1.5),
    "motion.pull": ("ratio", "excess", 2 / 3, 1.5),
    "motion.circle_cw": ("min_turn", "scale", 0.9, 1.15),
    "motion.circle_ccw": ("min_turn", "scale", 0.9, 1.15),
    "motion.wave": ("reversals", "int", 2 / 3, 4 / 3),
    "two.spread": ("ratio", "excess", 2 / 3, 1.5),
    "two.together": ("ratio", "deficit", 2 / 3, 1.5),
}
SWIPES = tuple(f"motion.swipe_{d}" for d in ("up", "down", "left", "right"))
GLOBAL_SENSE = {"sharp": "easy", "normal": "normal", "dull": "strict"}  # 四個滑動跟著整體的靈敏度（[gestures] sensitivity）


def _scaled(value: float, mode: str, factor: float, limits: tuple[float, float] | None) -> float | int:
    if mode == "excess":
        v = 1 + (value - 1) * factor
    elif mode == "deficit":
        v = 1 - (1 - value) * factor
    else:
        v = value * factor
    if limits:
        v = min(limits[1], max(limits[0], v))
    return int(round(v)) if mode == "int" else round(v, 2)


def sensitivity(gid: str, defaults: dict, overrides: dict | None, detector_sensitivity: str) -> dict | None:
    """一個手勢的三段：``{param, level, values: {sharp, normal, dull}, global, labels}``；沒有可以調的回 None。

    ``level``：現在是哪一段；手寫了別的數字＝``"custom"``。四個滑動的是整體的（``global``：寫 ``[gestures] sensitivity``，
    手指組合滑動的距離也跟著它）。"""
    from .gestures.library.catalog import PARAM_LIMITS

    if gid in SWIPES:
        level = next((k for k, v in GLOBAL_SENSE.items() if v == detector_sensitivity), "custom")
        return {"param": "sensitivity", "level": level, "global": True,
                "values": dict(GLOBAL_SENSE), "labels": {"sharp": "容易", "normal": "一般", "dull": "嚴格"}}
    rule = SENSE_RULES.get(gid) or (_HOLD if "hold" in defaults else None)
    if rule is None or rule[0] not in defaults:
        return None
    param, mode, sharp, dull = rule
    base = defaults[param]
    limits = PARAM_LIMITS.get(param)
    values = {"sharp": _scaled(float(base), mode, sharp, limits),
              "normal": int(base) if mode == "int" else round(float(base), 2),
              "dull": _scaled(float(base), mode, dull, limits)}
    cur = (overrides or {}).get(param)
    level = "normal" if cur is None else next((k for k, v in values.items() if abs(float(cur) - v) < 1e-6), "custom")
    return {"param": param, "level": level, "global": False, "values": values,
            "current": cur if cur is not None else base, "labels": dict(SENSE_LABELS)}


def sensitivity_op(gid: str, level: str, defaults: dict, detector_sensitivity: str = "easy") -> dict | None:
    """選了一段 → 設定的修改（``set_gesture_params``，或四個滑動的 ``[gestures] sensitivity``）。網頁照同一個規則寫。"""
    info = sensitivity(gid, defaults, None, detector_sensitivity)
    if info is None or level not in SENSE_LEVELS:
        return None
    if info["global"]:
        return {"op": "set_section", "section": "gestures", "values": {"sensitivity": GLOBAL_SENSE[level]}}
    return {"op": "set_gesture_params", "gesture": gid,
            "values": {info["param"]: None if level == "normal" else info["values"][level]}}


# ---------------------------------------------------------------- 衝突的規則（資料；settings-redesign 2.3）

# 手指組合（四根：食指、中指、無名指、小指）一開始停住的手型＝哪幾個靜態手勢（停太久會先觸發它們）
FINGER_POSES: dict[str, tuple[str, ...]] = {
    "1000": ("pose.point", "pose.l_shape"), "1100": ("pose.v_sign",), "1110": ("pose.three",),
    "1111": ("pose.four",), "1001": ("pose.rock",), "0001": ("pose.call_me",),
}
# 容易看錯成對方的（手勢庫目錄的誤觸說明已經有這些字）
LOOKALIKE: tuple[tuple[str, str, str], ...] = (
    ("pose.ok", "pose.pinch", "OK 側一點就會被看成「捏」"),
    ("pose.four", "pose.open_palm", "「四」跟「張開手掌」只差大拇指（大拇指是最不準的一根）"),
)


def _flag(cfg: Any, what: str) -> bool:
    nav, air = cfg.navigation, cfg.air_mouse
    if what == "circles":
        return any(registry.canonical(registry.split(k)[1]) in ("motion.circle_cw", "motion.circle_ccw")
                   for k in cfg.bindings)
    return {
        "always": True,
        "navigation": nav.enabled,
        "summon_hold": nav.enabled and nav.summon_hold > 0,
        "air": air.enabled,
        "pointer": nav.enabled and nav.pointer,
        "disengage": getattr(cfg.presence, "disengage", "none") == "fist",
    }.get(what, False)


# 系統自己在用的手型：(什麼時候算, 說什麼)；{hold}＝那個手勢停多久、{arm}＝準備要停多久、{summon}＝捏住展開要停多久
SYSTEM_SHAPES: dict[str, tuple[tuple[str, str], ...]] = {
    "pose.pinch": (
        ("navigation", "捏是「用手選」：啟動器展開時捏住拖＝選、快捏快放＝進入，那時候這個不會觸發"),
        ("summon_hold", "收起時捏住不動 {summon} 秒會展開啟動器，這個停 {hold} 秒就觸發：會搶在展開之前"),
        ("air", "空中滑鼠開著時，捏＝點擊、捏住＝拖"),
    ),
    "pose.open_palm": (
        ("always", "張開手掌也是「準備」（停 {arm} 秒）：每次滑動之前都會先比它，停久一點（{hold} 秒）就會觸發這個"),
    ),
    "pose.point": (
        ("pointer", "食指模式開著：比食指是在選清單"),
        ("circles", "畫圈要先比食指：比食指停太久會先觸發這個"),
        ("air", "空中滑鼠開著時，食指在移游標"),
    ),
    "pose.fist": (
        ("disengage", "握拳是「先離開」：用手選、空中滑鼠時握拳＝暫停這隻手"),
    ),
}


@dataclass(frozen=True)
class Conflict:
    level: str        # block（要人按「換過去」）｜warn（說出來、人確定才存）｜info（說出來就好）
    code: str         # replace｜hand｜system｜prefix｜lookalike｜risk｜danger｜dup｜combo｜nomod｜sends
    text: str
    other: str = ""   # 撞到的那一個（綁定的 key、快捷鍵的 target、動作 id）
    swap: tuple = ()  # 「換過去」要先做的修改（ops）

    def public(self) -> dict:
        d: dict[str, Any] = {"level": self.level, "code": self.code, "text": self.text}
        if self.other:
            d["other"] = self.other
        if self.swap:
            d["swap"] = [dict(o) for o in self.swap]
        return d


def _spec(gid: str, catalog: dict | None) -> dict:
    if catalog and gid in catalog:
        return catalog[gid]
    from .gestures.library.catalog import BY_ID

    s = BY_ID.get(gid)
    return s.to_dict() if s is not None else {}


def _gname(gid: str, catalog: dict | None = None) -> str:
    e = _spec(gid, catalog)
    if e.get("name"):
        return e["name"]
    info = registry.get(gid)
    return info.label if info else gid


def _alabel(cfg: Any, aid: str) -> str:
    if aid in TARGET_LABELS:
        return TARGET_LABELS[aid]
    a = cfg.actions.get(aid)
    return a.label if a is not None else aid


def _hands_overlap(h1: str | None, h2: str | None) -> bool:
    return h1 is None or h2 is None or h1 == h2


def _prefix_poses(gid: str, catalog: dict | None) -> list[str]:
    """``gid`` 的開頭是哪幾個靜態手勢（比太久會先觸發它們）。"""
    spec = _spec(gid, catalog)
    out = [spec["gate"]] if str(spec.get("gate", "")).startswith("pose.") else []
    m = finger_swipes.NAME_RE.match(gid)
    if m:
        out += list(FINGER_POSES.get(m.group(1), ()))
    return out


def binding_conflicts(cfg: Any, key: str, action: str, catalog: dict | None = None) -> list[Conflict]:
    """一個綁定（``right.pose.ok`` → ``mute``）跟設定裡其他綁定、系統在用的手型撞到什麼。
    「同一個手勢本來綁別的」不在這裡（存了就換掉，那是 :func:`check` 的 ``replace``）。"""
    key = registry.canonical_key(key)
    hand, gid = registry.split(key)
    out: list[Conflict] = []
    spec = _spec(gid, catalog)
    name = _gname(gid, catalog)
    alabel = _alabel(cfg, action)
    hold = (cfg.gesture_params.get(gid) or {}).get("hold", (spec.get("params") or {}).get("hold", ""))
    fmt = {"hold": hold, "arm": cfg.detector.arm_hold, "summon": cfg.navigation.summon_hold}
    who = {"left": "左手", "right": "右手"}
    # 同一個手勢：一個分手、一個不分手，綁了不一樣的（只綁一隻手的優先：Config.resolve_binding）
    for k, aid in cfg.bindings.items():
        h2, g2 = registry.split(k)
        if aid == action or k == key or registry.canonical(g2) != gid:
            continue
        if hand and not h2:
            out.append(Conflict("info", "hand", f"{who[hand]}比「{name}」會做「{alabel}」；另一隻手照樣做「{_alabel(cfg, aid)}」", k))
        elif h2 and not hand:
            out.append(Conflict("info", "hand", f"{who[h2]}比「{name}」還是做「{_alabel(cfg, aid)}」（只綁一隻手的優先）", k))
    # 系統自己在用的手型
    for when, text in SYSTEM_SHAPES.get(gid, ()):
        if _flag(cfg, when):
            out.append(Conflict("warn", "system", text.format(**fmt)))
    if gid == "two.both_open" and action != "ui.lock" and cfg.air_mouse.enabled:
        out.append(Conflict("warn", "system", "雙手張開停住也是空中滑鼠的「全部停」"))
    # 一個是另一個的開頭（比 V 停太久會先觸發「比 V」，來不及滑）
    bound: dict[str, list[tuple[str | None, str]]] = {}
    for k, aid in cfg.bindings.items():
        h2, g2 = registry.split(k)
        bound.setdefault(registry.canonical(g2), []).append((h2, aid))
    for pose in _prefix_poses(gid, catalog):
        for h2, aid in bound.get(pose, ()):
            if aid != action and _hands_overlap(hand, h2):
                out.append(Conflict("warn", "prefix", f"「{name}」要先比「{_gname(pose, catalog)}」：停太久會先觸發"
                                    f"「{_gname(pose, catalog)}」（{_alabel(cfg, aid)}）", pose))
                break
    for other, lst in bound.items():
        if gid not in _prefix_poses(other, catalog):
            continue
        for h2, aid in lst:
            if aid != action and _hands_overlap(hand, h2):
                out.append(Conflict("warn", "prefix", f"「{_gname(other, catalog)}」（{_alabel(cfg, aid)}）要先比「{name}」："
                                    "停太久會先觸發這個", other))
                break
    # 容易看錯成對方
    for a, b, text in LOOKALIKE:
        other = b if gid == a else a if gid == b else ""
        for h2, aid in bound.get(other, ()):
            if aid != action and _hands_overlap(hand, h2):
                out.append(Conflict("info", "lookalike", f"{text}：可能會觸發「{_alabel(cfg, aid)}」", other))
                break
    # 誤觸風險高的手勢（手指組合的「高」是很難比穩，不是誤觸）；送出去收不回來的鍵配上不用準備的手勢
    if spec.get("risk") == "high" and spec.get("category") != "fingers":
        out.append(Conflict("warn", "risk", "誤觸風險高：" + (spec.get("risk_note") or "很容易無意間比出來")))
    # 有後果的動作（送 DANGEROUS_KEYS 的鍵、貼上／復原、內建工具組標 danger 的）配上不用準備的手勢：規則只在
    # registry.careful_reason／prep_problem（P8 的精靈也只推薦過得了它的）
    careful = registry.careful_reason(action, cfg) if action in cfg.actions else ""
    if careful and not spec.get("risk") == "high" and registry.prep_problem(gid, spec, registry.effective_hold(gid, spec, cfg)):
        out.append(Conflict("warn", "danger", f"{careful}，「{name}」又不用先準備：比錯一次就送出去了。"
                            "建議換成要先準備的（向上滑之類），或調鈍一點（停 1 秒以上）"))
    return out


def _hotkey_senders(cfg: Any, packs: dict | None = None, kits: Iterable[dict] = ()) -> list[tuple[str, tuple, str]]:
    """會**送出**按鍵的動作：(id, 按鍵, 怎麼稱呼)。你的設定裡的、擴充組的（還沒加的看那一組預設的）、開著的內建工具組的。"""
    out: list[tuple[str, tuple, str]] = []
    seen: set[str] = set()
    owner: dict[str, str] = {}
    for pack in (packs or {}).values():
        for a in pack.actions:
            owner[a.get("id", "")] = pack.name
    for a in cfg.actions.values():
        if a.type == "hotkey" and a.keys:
            seen.add(a.id)
            kit = _kit_name(cfg, a.id)  # 內建工具組的項目也在 cfg.actions 裡（P5：跟 media.* 一樣是內建動作）
            src = f"擴充組「{owner[a.id]}」的" if a.id in owner else (f"內建工具組「{kit}」的" if kit else "")
            out.append((a.id, tuple(a.keys), f"{src}「{a.label}」"))
    for pack in (packs or {}).values():
        for a in pack.actions:
            aid = a.get("id")
            if aid in seen or a.get("type") != "hotkey" or not isinstance(a.get("keys"), list):
                continue
            keys = tuple(str(k).lower() for k in a["keys"] if isinstance(k, str) and keymod.lookup(k))
            if keys:
                seen.add(aid)
                out.append((aid, keys, f"擴充組「{pack.name}」的「{a.get('label', aid)}」"))
    for a in kits:
        if a.get("id") in seen:
            continue
        seen.add(a["id"])
        out.append((a["id"], tuple(a["keys"]), f"內建工具組「{a.get('kit', '')}」的「{a.get('label', a['id'])}」"))
    return out


def _kit_name(cfg: Any, aid: str) -> str:
    """這個動作是哪一組內建工具組的（P5 的 ``KitsConfig.kit_of``）：那一組的名字；不是＝空字串。"""
    kits = getattr(cfg, "kits", None)
    kid = kits.kit_of(aid) if kits is not None and hasattr(kits, "kit_of") else None
    kit = kits.view.catalog.kits.get(kid) if kid and kits.view is not None else None
    return kit.name if kit is not None else ""


def kit_hotkeys(cfg: Any) -> list[dict]:
    """開著的內建工具組（``config/kits/<組>.toml``，跟擴充組同一種寫法）裡送按鍵的項目：只讀 ``[[actions]]`` 的 id、名字、按鍵。
    讀不到、看不懂的組略過（工具組本身是 P5 的；這裡只拿來查「全域快捷鍵會不會搶走它送的鍵」）。"""
    from . import paths

    out = []
    folder = paths.kits_dir()
    for kid in getattr(cfg.kits, "enabled", ()):
        try:
            data = tomllib.loads((folder / f"{kid}.toml").read_text(encoding="utf-8-sig"))
        except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError):
            continue
        head = data.get("pack") if isinstance(data.get("pack"), dict) else data.get("kit")
        name = str(head.get("name", kid)) if isinstance(head, dict) else kid
        for a in data.get("actions", []) if isinstance(data.get("actions"), list) else []:
            if not isinstance(a, dict) or a.get("type") != "hotkey" or not isinstance(a.get("keys"), list):
                continue
            keys = tuple(str(k).lower() for k in a["keys"] if isinstance(k, str) and keymod.lookup(k))
            if keys and isinstance(a.get("id"), str):
                out.append({"id": a["id"], "label": str(a.get("label", a["id"])), "keys": keys, "kit": name})
    return out


def hotkey_conflicts(cfg: Any, target: str, keys: tuple[str, ...], table: dict[str, tuple] | None = None,
                     packs: dict | None = None, kits: Iterable[dict] = ()) -> list[Conflict]:
    """一格全域快捷鍵（``target`` → ``keys``）撞到什麼。``table``：要比的整張表（預設＝現在生效的）。"""
    if not keys:
        return []
    out: list[Conflict] = []
    s = _set(keys)
    text_keys = shown(keys)
    table = effective(cfg) if table is None else table
    for other, ks in table.items():
        if other != target and ks and _set(ks) == s:
            swap = ({"op": "controls_set_hotkey", "target": other, "keys": []},)
            out.append(Conflict("block", "dup", f"{text_keys} 已經是「{target_label(cfg, other)}」的快捷鍵：一組鍵只能做一件事。"
                                f"換過去的話，「{target_label(cfg, other)}」會變成沒有快捷鍵", other, swap))
    if "win" in s:
        out.append(Conflict("warn", "combo", f"{text_keys}：Windows 自己用了很多 Win 組合鍵（Win+D 桌面、Win+E 檔案總管…），"
                            "可能註冊不了、或蓋掉 Windows 的功能"))
    elif s in SYSTEM_COMBOS:
        out.append(Conflict("warn", "combo", f"{text_keys} 是大家常用的「{SYSTEM_COMBOS[s]}」：設成全域快捷鍵之後，"
                            "每個程式裡按它都會變成 GestureToy 的"))
    elif not s & {"ctrl", "alt"}:
        out.append(Conflict("warn", "nomod", f"{text_keys} 沒有 Ctrl／Alt／Win：每個程式裡的 {text_keys} 都會被 GestureToy 拿走"))
    for aid, ks, label in _hotkey_senders(cfg, packs, kits):
        if aid != target and _set(ks) == s:
            out.append(Conflict("warn", "sends", f"{label}送的就是 {text_keys}：設成全域快捷鍵之後，它送出去會變成 GestureToy "
                                "自己收到，那個程式收不到（兩個程式也只有一個註冊得到）", aid))
    return out


def all_conflicts(cfg: Any, catalog: dict | None = None, packs: dict | None = None,
                  kits: Iterable[dict] = ()) -> dict[str, list[Conflict]]:
    """現在的設定裡每一個觸發撞到什麼：``"g:<綁定的 key>"``、``"h:<target>"`` → 衝突。"""
    out: dict[str, list[Conflict]] = {}
    for k, aid in cfg.bindings.items():
        c = binding_conflicts(cfg, k, aid, catalog)
        if c:
            out["g:" + k] = c
    kits = list(kits)
    table = effective(cfg)
    for t, ks in table.items():
        if t == "lab.air_mouse" and not cfg.air_mouse.enabled:
            continue
        c = hotkey_conflicts(cfg, t, ks, table, packs, kits)
        if c:
            out["h:" + t] = c
    return out


def _hand_word(hand: str | None) -> str:
    return {"left": "（左手）", "right": "（右手）"}.get(hand or "", "")


def check(old: Any, new: Any | None, ops: list, catalog: dict | None = None, packs: dict | None = None,
          kits: Iterable[dict] = ()) -> list[Conflict]:
    """存檔前：這一串修改**新多出來的**衝突。``new``＝套用後的設定；驗證器不收的話是 None：只看全域快捷鍵的重複，
    讓人可以按「換過去」（重複的那一組驗證器一定擋）。"""
    kits = list(kits)
    out: list[Conflict] = []
    base = new if new is not None else old
    table = dict(effective(base))
    if new is None:
        for op in ops:
            if isinstance(op, dict) and op.get("op") == "controls_set_hotkey" and isinstance(op.get("target"), str):
                k = op.get("keys")
                table[op["target"]] = tuple(str(x).lower() for x in k) if isinstance(k, list) else ()
    before = effective(old)
    for t, ks in table.items():
        if ks and _set(ks) != _set(before.get(t, ())):
            out += hotkey_conflicts(base, t, ks, table, packs, kits)
    if new is None:
        return out
    # 手勢：同一個手勢（同一隻手）本來綁別的＝換掉（要人按「換過去」）；其他的只列新多出來的
    old_all = {(k, c.code, c.other) for k, cs in all_conflicts(old, catalog).items() if k.startswith("g:") for c in cs}
    for k, aid in new.bindings.items():
        was = old.bindings.get(k)
        if was == aid:
            continue
        if was:
            hand, gid = registry.split(k)
            out.append(Conflict("block", "replace", f"「{_gname(gid, catalog)}」{_hand_word(hand)}本來是「{_alabel(old, was)}」："
                                f"換過去的話，「{_alabel(old, was)}」就沒有這個手勢了", k))
        for c in binding_conflicts(new, k, aid, catalog):
            if ("g:" + k, c.code, c.other) not in old_all:
                out.append(c)
    return out


# ---------------------------------------------------------------- 一張表（settings-redesign 2.1）

# 建議先挑的手勢（settings-redesign 3：好比、風險低；畫面上還沒用掉的排前面）
RECOMMENDED = ("pose.thumbs_up", "pose.thumbs_down", "pose.v_sign", "pose.ok", "pose.rock", "pose.call_me",
               "pose.l_shape", "pose.fist", "motion.circle_cw", "motion.circle_ccw", "fingers.1000.swipe_left",
               "fingers.1000.swipe_right", "fingers.1001.swipe_up")

# 基本操作：固定的清單（不能刪，只能改觸發方式或關掉）。keys＝啟動器裡的鍵（固定、不給改，只列出來；2.4）；
# hotkey＝[hotkeys] 的哪一格；actions＝綁到這些動作的手勢算這一列（第一個是「＋ 加一個」綁的）；
# switch／hand＝整列的開關、哪隻手寫在設定檔的哪裡；hands＝固定的手的做法；locked＝關不掉（安全）。
BASIC: tuple[dict, ...] = (
    {"id": "summon", "label": "叫出／收起啟動器", "keys": (("Space Enter ↑", "收起時叫出"), ("Esc", "收起")),
     "hotkey": "ui.toggle", "actions": ("ui.show", "ui.toggle", "ui.hide")},
    {"id": "select", "label": "選、進入、退回", "sub": "鍵盤；用手選（捏住拖）",
     "keys": (("↑ ↓", "選"), ("Enter ←", "進入／執行"), ("Esc → Backspace", "退回"), ("Home End", "第一個／最後一個")),
     "hands": (("🤏 捏住往上／下", "選"), ("🤏 快捏快放", "進入／執行"), ("🤏 捏住往左", "往裡面一頁"),
               ("🤏 捏住往右", "退回")),
     "switch": ("navigation", "enabled"), "hand": ("navigation", "hand"), "page": "navigation"},
    {"id": "number", "label": "直接執行第 N 個", "keys": (("1–9", "首頁或打開的那一疊的第幾個"),)},
    {"id": "search", "label": "打字搜尋", "sub": "名字、說明、設定頁都找得到",
     "keys": (("打字", "開始搜尋（C、數字、逗號除外）"), ("/", "打開搜尋框（打中文先按它）"), ("↑ ↓ Enter", "選、執行"),
              ("Esc", "清掉"))},
    {"id": "help", "label": "現在可以做什麼（小抄）", "keys": (("?", "打開這張小抄"),)},
    {"id": "settings", "label": "設定", "keys": ((",", "打開設定"),), "mouse": ("齒輪",)},
    {"id": "camera", "label": "開／關鏡頭", "keys": (("C", "開／關"),), "mouse": ("狀態球裡的開關", "系統匣")},
    {"id": "leave", "label": "離開一下（暫停這隻手）", "sub": "狀態都留著", "locked": True,
     "hands": (("✋ 手放下／移出畫面", "先離開"),)},
    {"id": "pause", "label": "暫停全部手勢", "hotkey": "ui.lock", "actions": ("ui.lock",), "mouse": ("狀態球裡的開關",)},
    {"id": "air", "label": "空中滑鼠 開始／停止", "sub": "實驗室（測試中）", "hotkey": "lab.air_mouse",
     "switch": ("air_mouse", "enabled"), "hand": ("air_mouse", "hand"), "mouse": ("實驗室的「開始」",), "page": "lab"},
    {"id": "stop", "label": "全部停下來", "sub": "空中滑鼠開著時；關不掉（安全）", "locked": True,
     "keys": (("Esc", "任何地方都有效（空中滑鼠開著時）"),), "hands": (("🙌 雙手張開停住", "全部停"),),
     "mouse": ("「停止」",)},
    {"id": "practice", "label": "練習場", "hotkey": "ui.practice", "actions": ("ui.practice",)},
    {"id": "box", "label": "手勢盒", "hotkey": "ui.box", "actions": ("ui.box",)},
)
BASIC_ACTIONS = frozenset(a for op in BASIC for a in op.get("actions", ()))


def _type_text(a: Any) -> str:
    if a.type == "hotkey":
        return "送 " + shown(a.keys)
    return {"url": "網址", "open": "開啟", "command": "CLI／程式", "menu": "選單", "media": "媒體",
            "ui": "GestureToy", "mouse": "滑鼠側鍵"}.get(a.type, a.type)  # mouse.*：P6 的上一頁／下一頁


def _gesture_trigger(cfg: Any, key: str, aid: str, catalog: dict, conflicts: dict) -> dict:
    hand, gid = registry.split(key)
    gid = registry.canonical(gid)
    e = catalog.get(gid, {})
    icon, glyph = registry.look(gid)
    return {
        "kind": "gesture", "key": key, "gesture": gid, "hand": hand, "action": aid,
        "name": e.get("name", gid), "glyph": glyph, "icon": icon, "clutch": bool(e.get("clutch")),
        "two_hands": e.get("hands", 1) == 2, "risk": e.get("risk", ""), "missing": not e,
        "sense": sensitivity(gid, e.get("params", {}), cfg.gesture_params.get(gid), cfg.detector.sensitivity) if e else None,
        "conflicts": [c.public() for c in conflicts.get("g:" + key, [])],
    }


def _hotkey_trigger(cfg: Any, target: str, conflicts: dict, errors: dict) -> dict:
    keys = effective(cfg).get(target, ())
    return {"kind": "hotkey", "target": target, "keys": list(keys), "shown": shown(keys) if keys else "",
            "source": source_of(cfg, target), "legacy": target in LEGACY, "error": errors.get(target, ""),
            "inactive": "空中滑鼠關著：打開才會註冊" if target == "lab.air_mouse" and not cfg.air_mouse.enabled else "",
            "conflicts": [c.public() for c in conflicts.get("h:" + target, [])]}


def table(cfg: Any, catalog: dict, conflicts: dict | None = None, errors: dict | None = None) -> dict:
    """「操作與按鍵」那一頁：基本操作、我的捷徑、沒在用的。``catalog``：手勢 id → 手勢庫目錄的那一項（含自訂）。"""
    conflicts = conflicts or {}
    errors = errors or {}
    by_action: dict[str, list[str]] = {}
    for k, aid in cfg.bindings.items():
        by_action.setdefault(aid, []).append(k)
    hk = effective(cfg)
    nav, air, app = cfg.navigation, cfg.air_mouse, cfg.app

    ops = []
    for op in BASIC:
        trig: list[dict] = []
        for text, what in op.get("keys", ()):
            trig.append({"kind": "key", "text": text, "what": what, "fixed": True})
        if op.get("hotkey"):
            trig.append(_hotkey_trigger(cfg, op["hotkey"], conflicts, errors))
        for m in op.get("mouse", ()):
            trig.append({"kind": "mouse", "text": m, "fixed": True})
        if op["id"] == "summon":
            trig.append({"kind": "mouse", "text": f"碰螢幕右邊 {app.edge_dwell:g} 秒", "what": "展開",
                         "toggle": {"section": "app", "key": "edge_reveal", "on": app.edge_reveal,
                                    "on_value": True, "off_value": False},
                         "note": "" if app.dock == "edge" else "收起時要縮成右邊一條（浮動與收起）才有"})
            trig.append({"kind": "hand", "text": f"🤏 收起時捏住不動 {nav.summon_hold or 0.8:g} 秒", "what": "展開",
                         "toggle": {"section": "navigation", "key": "summon_hold", "on": nav.enabled and nav.summon_hold > 0,
                                    "on_value": 0.8, "off_value": 0},
                         "note": "" if nav.enabled else "要先打開「用手選」"})
        for text, what in op.get("hands", ()):
            trig.append({"kind": "hand", "text": text, "what": what, "fixed": True})
        if op["id"] == "leave":
            trig.append({"kind": "hand", "text": "✊ 握拳", "what": "先離開",
                         "toggle": {"section": "presence", "key": "disengage", "on": cfg.presence.disengage == "fist",
                                    "on_value": "fist", "off_value": "none"}})
        for aid in op.get("actions", ()):
            for k in by_action.get(aid, []):
                t = _gesture_trigger(cfg, k, aid, catalog, conflicts)
                t["what"] = _alabel(cfg, aid) if len(op["actions"]) > 1 else ""
                trig.append(t)
        entry: dict[str, Any] = {"id": op["id"], "label": op["label"], "sub": op.get("sub", ""), "triggers": trig,
                                 "locked": bool(op.get("locked")), "page": op.get("page", ""),
                                 "add": op["actions"][0] if op.get("actions") else ""}
        if op.get("switch"):
            sec, key = op["switch"]
            entry["switch"] = {"section": sec, "key": key, "on": bool(getattr(nav if sec == "navigation" else air, key))}
        if op.get("hand"):
            sec, key = op["hand"]
            entry["hand"] = {"section": sec, "key": key, "value": getattr(nav if sec == "navigation" else air, key)}
        ops.append(entry)

    mine, unused = [], []
    for a in cfg.actions.values():
        if a.id in BASIC_ACTIONS:
            continue
        trig = [_gesture_trigger(cfg, k, a.id, catalog, conflicts) for k in by_action.get(a.id, [])]
        if hk.get(a.id) or a.id in cfg.hotkeys.keys:
            trig.append(_hotkey_trigger(cfg, a.id, conflicts, errors))
        entry = {"id": a.id, "label": a.label, "sub": _type_text(a), "triggers": trig, "add": a.id,
                 "type": a.type, "builtin": a.builtin}
        if trig:
            mine.append(entry)
        elif not a.builtin:
            unused.append(entry)
    return {"ops": ops, "mine": mine, "unused": unused}


# ---------------------------------------------------------------- 小抄（v040-experience 5.3、9.7）

# 空中滑鼠的鍵（9.7 那一張，**只列現在真的有、而且開著的**）：(怎麼做, 做什麼, 要哪個 [air_mouse] 開關；空的＝一定有)。
# 之後的包加了新的鍵（三擊、「更多」環、兩手縮放…）就在這裡加一列，開關寫 [air_mouse] 的欄位名（或 AirMouseConfig 的 property）。
MOUSE_SHEET: tuple[tuple[str, str, str], ...] = (
    ("☝ 移動手", "移游標（慢＝準、快＝遠；停住自動變精準）", ""),
    ("👌 拇指碰食指一下", "左鍵", ""),
    ("👌 很快碰兩下", "雙擊（同一個點）", ""),
    ("👌 很快碰三下", "三擊：選一整段", "triple_click"),
    ("👌 捏住＋移動", "拖（拖著選字也是；捏住先停一下再移比較準）", ""),
    # S-B：「更多」環（捏住不動 more_hold 秒）、黏鍵、中鍵拖、兩手縮放、量過才開的無名指
    ("👌 捏住不動等一下", "「更多」環：往一格移、放開＝選；原地放開＝取消", "ring_on"),
    ("　環 ↑／→／↓", "中鍵（在連結上＝新分頁）／右鍵／取消", "ring_middle"),
    ("　環 →／↓", "右鍵／取消", "ring_plain"),
    ("　環 ←／↖", "下一下加 Ctrl／加 Shift（多選、範圍選；再選一次＝鎖住）", "ring_sticky"),
    ("　環 ↗", "下一下拖用中鍵（自動捲動、平移畫布）", "ring_middle"),
    ("💍 拇指碰無名指", "中鍵；捏住＋移動＝中鍵拖（校正量過才有）", "ring_pinch_on"),
    ("🤏🤏 兩手都捏住、停一下，拉開／靠近", "放大／縮小（Ctrl＋滾輪，游標底下的視窗）", "zoom_two"),
    ("🤏 拇指碰中指一下", "右鍵", "right_click"),
    ("🤏 拇指碰中指捏住＋上下左右", "捲（第一下往哪邊就鎖住那一軸）", "scroll_middle"),
    ("🤏 捲的時候甩一下放開", "繼續滑；再捏一下就停", "scroll_coast"),
    ("✌ 食指＋中指上下", "捲動", "scroll_two"),
    ("✋ 手放下", "先離開（游標留著、按著的鍵放開）", ""),
    ("🙌 雙手張開停住、Esc", "全部停", ""),
)


def _row(how: str, what: str, keys: Iterable[Iterable[str]] = (), note: str = "") -> dict:
    """小抄的一列。``keys``：幾組鍵（一組＝同時按，例如 ``[["Ctrl","Alt","Space"]]``；好幾組＝任一個，例如 ``[["↑"],["↓"]]``）。"""
    d: dict[str, Any] = {"how": how, "what": what}
    keys = [list(k) for k in keys]
    if keys:
        d["keys"] = keys
    if note:
        d["note"] = note
    return d


def _gesture_how(key: str, catalog: dict) -> str:
    hand, gid = registry.split(key)
    gid = registry.canonical(gid)
    e = catalog.get(gid, {})
    _icon, glyph = registry.look(gid)
    pre = "準備後" if e.get("clutch") else ""
    h = {"left": "左手 ", "right": "右手 "}.get(hand or "", "")
    return f"{glyph} {h}{pre}{e.get('name', gid)}"


UI_IDS = frozenset({"ui.show", "ui.toggle", "ui.hide", "ui.lock", "ui.practice", "ui.box"})


def cheatsheet(cfg: Any, catalog: dict, camera_on: bool, errors: dict | None = None, edge: bool = True) -> dict:
    """「現在可以做什麼」：從同一份設定算，**只列開著的**（關掉的、沒設的、沒綁的都不出現）。

    ``edge``：收起時縮成右邊一條（滑鼠碰邊會展開）。``errors``：註冊不了的全域快捷鍵（target → 人話）。"""
    errors = errors or {}
    hk = effective(cfg)
    sections: list[dict] = []

    fav = [_row(_gesture_how(k, catalog), _alabel(cfg, aid)) for k, aid in cfg.bindings.items()
           if aid not in UI_IDS and aid in cfg.actions]
    if fav and camera_on:
        sections.append({"id": "favorites", "title": "你的最愛（直接比就做）", "rows": fav})

    sections.append({"id": "keys", "title": "鍵盤（啟動器裡）", "rows": [
        _row("", "選", [["↑"], ["↓"]]), _row("", "打開／執行", [["←"], ["Enter"]]), _row("", "退回／收起", [["Esc"], ["→"]]),
        _row("", "直接執行第幾個", [["1–9"]]), _row("", "設定", [[","]]), _row("", "鏡頭", [["C"]]), _row("", "這一頁", [["?"]]),
        _row("打字（中文先按 /）", "搜尋全部的工具與設定")]})

    anytime = []
    for target, ks in hk.items():
        if not ks or (target == "lab.air_mouse" and not cfg.air_mouse.enabled):
            continue
        if target not in LEGACY and target not in cfg.actions:
            continue
        anytime.append(_row("", target_label(cfg, target), [[keymod.display(k) for k in _ordered(ks)]],
                            note=errors.get(target, "")))
    if edge and cfg.app.edge_reveal:
        anytime.append(_row("🖱 滑鼠推到螢幕最右邊", "叫出"))
    if anytime:
        sections.append({"id": "anytime", "title": "任何時候", "rows": anytime})

    if camera_on:
        hands = [_row(_gesture_how(k, catalog), _alabel(cfg, aid)) for k, aid in cfg.bindings.items()
                 if aid in ("ui.show", "ui.toggle", "ui.hide")]
        if cfg.navigation.enabled:
            hands += [_row("🤏 捏住 → 上下拖", "選"), _row("🤏 快捏快放", "進入／執行"), _row("🤏 捏住 → 往右拖", "退回")]
            if cfg.navigation.summon_hold > 0:
                hands.append(_row(f"🤏 收起時捏住不動 {cfg.navigation.summon_hold:g} 秒", "展開"))
        hands += [_row(_gesture_how(k, catalog), _alabel(cfg, aid) + ("／繼續" if aid == "ui.lock" else ""))
                  for k, aid in cfg.bindings.items() if aid in ("ui.lock", "ui.practice", "ui.box")]
        hands.append(_row("✋ 手放下", "先離開（東西都留著）"))
        if cfg.presence.disengage == "fist":
            hands.append(_row("✊ 握拳", "先離開"))
        sections.append({"id": "hands", "title": "用手（鏡頭開著）", "rows": hands})
    else:
        sections.append({"id": "hands", "title": "用手", "rows": [], "camera_off": "開鏡頭就能用手"})

    if cfg.air_mouse.enabled:
        rows = [_row(how, what) for how, what, flag in MOUSE_SHEET if not flag or getattr(cfg.air_mouse, flag, False)]
        if cfg.presence.disengage == "fist":
            rows.insert(-1, _row("✊ 握拳", "先離開（游標留著）"))
        sections.append({"id": "mouse", "title": "空中滑鼠（實驗室，開著的時候）", "rows": rows})
    return {"sections": sections, "camera_on": camera_on}


# ---------------------------------------------------------------- 全域快捷鍵註冊不了時的人話

def plain_error(label: str, keys: Iterable[str], raw: str) -> str:
    """平台層的錯（``RegisterHotKey`` 失敗、錯誤碼、英文）→ 一句中文：發生什麼、為什麼、下一步。原文只進 log。"""
    text = shown(keys)
    if "主鍵" in raw:
        return f"{text}（{label}）不能當全域快捷鍵：要剛好一個主鍵，再加 Ctrl／Alt／Shift／Win。換一組"
    if "不認得" in raw:
        return f"{text}（{label}）裡有這台電腦不認得的鍵：換一組"
    return (f"{text}（{label}）註冊不了：多半是別的程式已經在用這組鍵（Windows 一組全域快捷鍵只給一個程式）。"
            "換一組，或關掉那個程式之後按「重試」")


# ---------------------------------------------------------------- 接進 runtime

class ControlsExt(Extension):
    """全域快捷鍵（``[hotkeys]`` 裡 runtime 不管的那幾格）的註冊、「操作與按鍵」頁與小抄的資料、存檔前的衝突檢查。"""

    ROUTES = (
        (("GET",), "/state", "只讀：操作與按鍵的表、小抄、全域快捷鍵註冊得怎樣（從設定檔算；不寫檔、不執行任何東西）"),
        (("POST",), "/check", "只算不寫：一串設定的修改（跟 /api/settings/apply 同一種）套在記憶體裡的副本上、過讀檔同一個驗證器、"
                              "列出會撞到什麼；不寫檔、不註冊、不執行任何東西"),
        (("POST",), "/retry", "沒有參數：照設定檔裡的按鍵重新註冊全域快捷鍵（別的程式放掉之後）；不收按鍵、不執行動作"),
    )
    RETRIES = 3        # 剛放掉的鍵，Windows 那邊要一下子才真的放掉（另一條執行緒收到 WM_QUIT 才 UnregisterHotKey）：再試幾次
    RETRY_GAP = 0.15

    def __init__(self, rt: Any) -> None:
        super().__init__(rt)
        self._lock = threading.RLock()
        self._stops: dict[str, Callable[[], None] | None] = {}  # target → 停止的函式（dry-run 是 None）
        self._keys: dict[str, tuple[str, ...]] = {}              # target → 註冊（或試過）的鍵
        self.errors: dict[str, str] = {}                          # target → 註冊不了的人話

    # ---- 生命週期
    def start(self) -> None:
        self._sync(self.rt.config, force=True)

    def shutdown(self) -> None:
        with self._lock:
            for t in list(self._stops):
                self._stop(t)
            self._keys.clear()
            self.errors.clear()

    def on_config(self, new: Any, old: Any) -> None:
        before, after = effective(old), effective(new)
        if after != before or set(new.actions) != set(old.actions):
            # runtime 那兩格剛換過鍵：它放掉的那一組，Windows 要一下子才真的放掉（這裡要用的話多等幾次）
            patient = any(before.get(t) != after.get(t) for t in RUNTIME_TARGETS)
            self._runtime_retry(new, self._sync(new, patient=patient) or patient)

    def public(self) -> dict[str, Any]:
        return {"errors": self.error_list()}

    # ---- 註冊
    @staticmethod
    def _wanted(cfg: Any) -> dict[str, tuple[str, ...]]:
        return {t: tuple(ks) for t, ks in effective(cfg).items()
                if ks and t not in RUNTIME_TARGETS and t in cfg.actions}

    def _stop(self, target: str) -> None:
        stop = self._stops.pop(target, None)
        if stop is not None:
            try:
                stop()
            except Exception:  # noqa: BLE001 — 停不掉也要往下走
                log.exception("放掉全域快捷鍵 %s 失敗", target)

    def _sync(self, cfg: Any, force: bool = False, patient: bool = False) -> bool:
        """讓註冊著的跟設定一樣。回傳這一輪有沒有放掉任何一組（runtime 那兩格可能要再試）。
        ``force``：註冊不了的也重來一次（啟動、「重試」）；``patient``：runtime 那兩格剛放掉鍵，註冊不了的多試幾次。"""
        from .platform.base import PlatformError

        wanted = self._wanted(cfg)
        released = False
        with self._lock:
            for t in list(self._keys):
                if wanted.get(t) != self._keys[t] or (force and t in self.errors):
                    released = released or self._stops.get(t) is not None
                    self._stop(t)
                    self._keys.pop(t, None)
                    self.errors.pop(t, None)
            for t, ks in wanted.items():
                if t in self._keys:
                    continue
                self._keys[t] = ks
                tries = self.RETRIES if (released or force or patient) else 1
                for attempt in range(tries):
                    try:
                        self._stops[t] = self.rt.platform.start_hotkey_listener(list(ks), self._callback(t))
                        self.errors.pop(t, None)
                        break
                    except PlatformError as exc:
                        log.warning("全域快捷鍵 %s（%s）註冊不了：%s", "+".join(ks), t, exc)
                        self.errors[t] = plain_error(target_label(cfg, t), ks, str(exc))
                        if attempt + 1 < tries:
                            time.sleep(self.RETRY_GAP)
        return released

    def _callback(self, target: str) -> Callable[[], None]:
        def fire() -> None:  # 快捷鍵的執行緒：不在這裡執行，交給 runtime 的 executor（跟按一顆球一樣用 id）
            self.rt.executor.submit(self.rt.run_action, target, "hotkey")
        return fire

    def _runtime_retry(self, cfg: Any, released: bool) -> None:
        """兩格互換鍵時：runtime 那兩格先註冊（設定套用時），這裡後放掉——它會撞到還沒放掉的那一組。放掉之後替它再試。
        （用的是 runtime 自己註冊那兩格的方法：那兩格照舊由它管，這裡只是在換鍵的那一刻再叫它一次。）"""
        rt = self.rt

        def failing() -> list:
            out = []
            if cfg.app.summon_hotkey and getattr(rt, "hotkey_error", "") and hasattr(rt, "_register_hotkey"):
                out.append(rt._register_hotkey)
            if cfg.air_mouse.enabled and cfg.air_mouse.hotkey and getattr(rt, "air_hotkey_error", "") \
                    and hasattr(rt, "_register_air_hotkey"):
                out.append(rt._register_air_hotkey)
            return out

        for attempt in range(self.RETRIES if released else 1):
            todo = failing()
            if not todo:
                return
            if released:
                time.sleep(self.RETRY_GAP)
            for register in todo:
                register()

    def retry(self) -> dict[str, Any]:
        """``POST /retry``：別的程式放掉之後，照設定再註冊一次（沒有參數）。"""
        cfg = self.rt.config
        self._sync(cfg, force=True)
        self._runtime_retry(cfg, True)
        return {"errors": self.error_list()}

    def all_errors(self) -> dict[str, str]:
        """每一格註冊不了的人話（含 runtime 那兩格：它記的是平台層的原文，這裡換成人話）。"""
        cfg = self.rt.config
        out = dict(self.errors)
        raw = getattr(self.rt, "hotkey_error", "")
        if raw and cfg.app.summon_hotkey:
            out["ui.toggle"] = plain_error(target_label(cfg, "ui.toggle"), cfg.app.summon_hotkey, raw)
        raw = getattr(self.rt, "air_hotkey_error", "")
        if raw and cfg.air_mouse.enabled and cfg.air_mouse.hotkey:
            out["lab.air_mouse"] = plain_error(target_label(cfg, "lab.air_mouse"), cfg.air_mouse.hotkey, raw)
        return out

    def error_list(self) -> list[dict]:
        cfg = self.rt.config
        hk = effective(cfg)
        return [{"target": t, "label": target_label(cfg, t), "keys": shown(hk.get(t, ())), "message": m}
                for t, m in self.all_errors().items()]

    # ---- 給網頁
    def _catalog(self) -> dict[str, dict]:
        return {e["id"]: e for e in self.rt.gestures_public()["gestures"]}

    def state(self) -> dict[str, Any]:
        cfg = self.rt.config
        catalog = self._catalog()
        packs = getattr(self.rt, "packs", None) or {}
        conflicts = all_conflicts(cfg, catalog, packs, kit_hotkeys(cfg))
        errors = self.all_errors()
        cam = (getattr(self.rt, "camera_state", None) or {}).get("state", "off") not in ("off", "error", "unavailable")
        shell = getattr(self.rt, "shell", None)
        edge = cfg.app.dock == "edge" and shell is not None
        used = {registry.canonical(registry.split(k)[1]): _alabel(cfg, aid) for k, aid in cfg.bindings.items()}
        gestures = [{"id": e["id"], "name": e["name"], "glyph": e.get("glyph", ""), "category": e.get("category", ""),
                     "two_hands": bool(e.get("two_hands")), "risk": e.get("risk", ""), "clutch": bool(e.get("clutch")),
                     "used": used.get(e["id"], "")}
                    for e in catalog.values() if e.get("bindable", True)]
        return {
            **table(cfg, catalog, conflicts, errors),
            "cheatsheet": cheatsheet(cfg, catalog, cam, errors, edge),
            "gestures": gestures,
            "recommended": [g for g in RECOMMENDED if g in catalog],
            "errors": self.error_list(),
            "actions": [{"id": a.id, "label": _alabel(cfg, a.id), "type": a.type} for a in cfg.actions.values()
                        if a.id not in ("ui.show", "ui.hide")],
        }

    def check_ops(self, ops: Any) -> dict[str, Any]:
        """``POST /check``：套在記憶體裡的副本上、過同一個驗證器；**不寫檔**、不註冊、不執行。"""
        import tomlkit

        from . import config as configmod
        from .settings import SettingsError, apply_ops

        store = getattr(self.rt, "store", None)
        if store is None:
            return {"ok": False, "problems": ["這次啟動沒有設定檔可以改"], "conflicts": []}
        if not isinstance(ops, list) or not ops or len(ops) > 200:
            return {"ok": False, "problems": ["ops 要是 1～200 個修改"], "conflicts": []}
        old = self.rt.config
        problems: list[str] = []
        new = None
        try:
            doc = tomlkit.parse(store.raw().decode("utf-8-sig"))
            apply_ops(doc, ops)
            new = configmod.parse(tomlkit.dumps(doc), source=store.path)
        except SettingsError as exc:
            problems = list(exc.problems) or [exc.message]
        except configmod.ConfigError as exc:
            problems = list(exc.problems)
        except (UnicodeDecodeError, ValueError) as exc:  # tomlkit 的語法錯也是 ValueError
            problems = [f"設定檔讀不了：{exc}"]
        conflicts = check(old, new, ops, self._catalog(), getattr(self.rt, "packs", None) or {}, kit_hotkeys(new or old))
        return {"ok": not problems, "problems": problems, "conflicts": [c.public() for c in conflicts]}

    def routes(self, router: Any, kit: Any) -> None:
        from fastapi import Request

        async def state() -> dict:
            return await kit.threadpool(self.state)

        async def check_route(request: Request) -> dict:
            body = await kit.json(request)
            unknown = set(body) - {"ops"}
            if unknown:
                raise kit.HTTPException(status_code=422, detail=f"unknown fields: {sorted(unknown)}")
            return await kit.threadpool(self.check_ops, body.get("ops"))

        async def retry() -> dict:
            return await kit.threadpool(self.retry)

        # 這支有 from __future__ import annotations：註記是字串，FastAPI 要真的 Request 型別才知道要把請求給它
        check_route.__annotations__.update(request=Request, **{"return": dict})
        state.__annotations__["return"] = retry.__annotations__["return"] = dict
        router.get("/state")(state)
        router.post("/check")(check_route)
        router.post("/retry")(retry)


def make(rt: Any) -> Extension:
    return ControlsExt(rt)
