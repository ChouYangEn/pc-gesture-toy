"""內建工具組（kit）與「執行之後」（after_run）（**P5**）。

設計：docs/plans/v040-experience.md 1.2（內建的與自己的怎麼並存）、1.9（有後果的項目）、1.10（新使用者的預設）、3.2（after_run）。
給寫工具組的人（P6、P7、P8、P11…）的說明：**docs/kits.md**（檔案格式、`[kit]` 表、這支的 API、設定的修改）。

**工具組建在擴充組上**（契約 7.1）：同一種檔案（``[pack]``＋``[[actions]]``）、同一個讀法（``packs.parse(kit=True)``）、
同一個動作驗證器。差別只在用法：

- 擴充組＝「加入這組」**複製**進你的設定，之後隨你改、不跟著更新。
- 工具組＝**引用**：每次啟動從出貨的檔讀（``config/kits/<組>.toml``，``paths.kits_dir()``），你的設定只記
  ``[kits]``（開了哪幾組、``hide``／``show``／``extra``／``order``、``[kits.item."<id>"]`` 的外觀）。新版本加的項目自動出現、
  你改過的永遠贏；「變成我自己的」＝擴充組的「加入這組」（整組複製、id 改成 ``my-<組>…``、關掉那一組）。

一個概念一個地方：

- **哪些 id 算數、指到沒有的怎麼辦**只在 :func:`resolve`（``config.from_dict`` 叫它）：每一組的球與項目都是內建動作
  （跟 ``media.*`` 一樣隨時可以綁、放進選單）；**球只在那一組開著時出現**；指到已經沒有的 ``kit.*``（升級少一項、改名、
  關掉的那一組的球）**不是錯誤**——改名的照改名表換、沒有的拿掉，記一筆 :attr:`KitsConfig.notes` 給設定畫面列
  「這個內建工具已經沒有了：[拿掉]」。
- **執行之後啟動器做什麼**只在 :func:`after_run`（``actions.py`` 送鍵前「先收」、:meth:`KitsExt.after_action` 做完「收起」都問它）。
- **沒送出**（``ActionResult.skipped``）：:meth:`KitsExt.before_action`——最前面不是那一組要的程式（``[kit.foreground]``）、
  有後果的項目從啟動器按要再按一次確認（3 秒）、有後果的項目兩次之間至少 2 秒。

這裡不執行任何東西（只讀出貨的檔、只改設定檔的 tomlkit 文件、只決定要不要送），沒有新的執行端點。
"""

from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Mapping

from .hooks import AskAgain, Extension, settings_op

if TYPE_CHECKING:  # 只給型別看（config import 這支；這支不在模組最上面 import config／packs／settings）
    from .actions import ActionResult
    from .config import Action, Config

log = logging.getLogger(__name__)

AFTER_RUN = ("auto", "collapse", "stay", "hide")   # 執行之後啟動器做什麼（3.2）；auto＝照類型
KIT_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")  # [kits] enabled 裡的組名（＝config/kits/<組>.toml 的檔名）
KIT_PREFIX = "kit."
# [kits.<組>] 每一組都有的（1.2 的四顆鍵）。show＝「預設收起」的項目我要放出來（hide 只能收、不能放出預設收起的，
# 不然新版本多一個有後果的項目，寫過 hide 的人就會直接看到它）
KIT_FIELDS = ("hide", "show", "extra", "order")
# [kits.<組>] 各組自己的選項（名字 → 型別）。P5／P6／P7 加自己那一組的，跟著改契約
KIT_OPTIONS: dict[str, dict[str, type]] = {
    "browser": {"any_app": bool},     # 1.5：不檢查最前面是不是瀏覽器
    "media": {"thumbnail": bool},     # 1.3：「現在在播」的縮圖
    "slides": {"any_app": bool},      # 1.10（P6）：不檢查最前面是不是簡報軟體或瀏覽器
}
# 沒寫的選項是什麼（設定畫面顯示的、各包讀的；沒列＝False）。P7：縮圖預設顯示（media.controller.media_orbs 也讀 True）
KIT_OPTION_DEFAULTS: dict[str, dict[str, Any]] = {"media": {"thumbnail": True}}
ITEM_FIELDS = ("label", "icon", "color", "hint", "after_run", "confirm")  # [kits.item."<id>"] 只能改這幾個（不能改送什麼）
# 工具組檔的 [kit] 表（docs/kits.md）
KIT_META = ("order", "home", "default", "hidden", "danger", "renamed", "since", "version", "foreground")
FOREGROUND_FIELDS = ("apps", "name", "skip", "option")
APP_RE = re.compile(r"^[a-z0-9][a-z0-9 _.+-]{0,63}$")   # 執行檔名（小寫；.exe 可寫可不寫）
VERSION_RE = re.compile(r"^\d+\.\d+(?:\.\d+)?$")
CONFIRM_WINDOW = 3.0   # 有後果的項目：從啟動器按了，幾秒內再按一次才做（1.9）
DANGER_GAP = 2.0       # 有後果的項目：兩次之間至少幾秒（不會一路關下去；1.9）
MAX_RENAME_HOPS = 8
# 只有這些鍵的快捷鍵是「全域」的（送到哪個視窗都一樣）：執行之後預設留著、送之前不用先收
MEDIA_KEYS = frozenset({"playpause", "nexttrack", "prevtrack", "mediastop", "volumeup", "volumedown", "mute"})
MY_PREFIX = "my-"      # 「變成我自己的」的 id 開頭（kit.media → my-media）


# ================================================================ 你的設定：[kits]

@dataclass(frozen=True)
class KitSettings:
    """``[kits.<組>]``：這一組我收起了哪幾項、接了哪些自己的、排過的順序、這一組自己的選項、放出了哪幾個預設收起的。"""

    hide: tuple[str, ...] = ()
    extra: tuple[str, ...] = ()
    order: tuple[str, ...] = ()
    options: dict[str, Any] = field(default_factory=dict)
    show: tuple[str, ...] = ()


@dataclass(frozen=True)
class KitsConfig:
    """``[kits]``：沒有這一節＝沒開任何內建組（0.3.0 的設定檔行為不變，A12）。

    ``enabled``／``kits``／``items`` 是設定檔裡寫的樣子（指到沒有的也留著）；後面幾個是 :func:`resolve` 算的。"""

    enabled: tuple[str, ...] = ()
    kits: dict[str, KitSettings] = field(default_factory=dict)       # [kits.<組>]
    items: dict[str, dict[str, Any]] = field(default_factory=dict)   # [kits.item."<id>"]：只有 ITEM_FIELDS
    choose: bool = False            # [kits] choose = true：第一次啟動還沒選過要哪幾組（種子寫的；選完就拿掉）
    declared: bool = False          # 設定檔裡有 [kits]（0.3.0 的沒有：設定首頁問一次「要不要加內建的工具組」）
    active: tuple[str, ...] = ()    # enabled 裡真的有的組（照 enabled 的順序）
    notes: tuple[dict[str, Any], ...] = ()   # 指到已經沒有、改了名、沒在用的 kit.*（設定畫面列出來，不是錯誤）
    view: "KitView | None" = field(default=None, compare=False, repr=False)

    def kit_of(self, action_id: str) -> str | None:
        """這個動作是哪一組的（自己的 kit.<組>.*，或那一組的球裡放的內建動作 media.*）；不是任何一組的＝None。"""
        return self.view.owner.get(action_id) if self.view else None

    def confirm(self, action_id: str) -> bool:
        """從啟動器按要不要再按一次確認（有後果的項目預設要；``[kits.item."<id>"] confirm`` 可以改）。"""
        return bool(self.view and action_id in self.view.confirm)

    def danger(self, action_id: str) -> bool:
        return bool(self.view and action_id in self.view.danger)

    def option(self, kit: str, name: str, default: Any = None) -> Any:
        s = self.kits.get(kit)
        return s.options.get(name, default) if s else default


@dataclass(frozen=True)
class KitView:
    """:func:`resolve` 算出來、執行時要查的（哪一項是哪一組的、要確認的、有後果的、收起的、球裡現在有什麼）。"""

    catalog: "Catalog"
    owner: dict[str, str]                    # 動作 id → 組
    confirm: frozenset[str]
    danger: frozenset[str]
    hidden: dict[str, tuple[str, ...]]       # 組 → 收起來的項目
    balls: dict[str, tuple[str, ...]]        # 組 → 球裡現在的項目（收起、自己的、排序都算過）


# ================================================================ 出貨的工具組：config/kits/<組>.toml

@dataclass(frozen=True)
class ForegroundRule:
    """``[kit.foreground]``：這一組（除了 ``skip`` 的那幾項）只送給最前面是這些程式的時候（1.5）。"""

    apps: frozenset[str]                  # 執行檔名，小寫、不含 .exe
    name: str                             # 給人看的：「瀏覽器」
    skip: frozenset[str] = frozenset()    # 不檢查的項目（例如滑鼠側鍵：送到游標底下的視窗）
    option: str = ""                      # [kits.<組>] 的哪個選項打開時不檢查（瀏覽器的 any_app）

    def matches(self, exe: str) -> bool:
        return _app_name(exe) in self.apps


@dataclass(frozen=True)
class Kit:
    """一組內建工具（出貨的、唯讀）。``actions`` 是這一組自己的（球＋``kit.<組>.*``），照檔裡寫的樣子。"""

    id: str
    name: str
    summary: str
    actions: dict[str, Any]                 # id → config.Action（球＋自己的項目）
    members: frozenset[str]                 # 算這一組的：自己的＋球裡放的內建動作（media.*）
    order: int = 100
    home: bool = True                       # 開的時候放在首頁（false：開著但不佔一顆球，例如編輯、聲音）
    default: bool = False                   # 新使用者預設開著（第一次啟動的選擇預設打勾）
    hidden: frozenset[str] = frozenset()    # 預設收起（含 danger）
    danger: frozenset[str] = frozenset()    # 有後果（1.9）：預設收起＋從啟動器按要確認＋兩次之間 2 秒
    renamed: dict[str, str] = field(default_factory=dict)
    since: dict[str, str] = field(default_factory=dict)
    version: str = ""
    foreground: ForegroundRule | None = None
    suggested: dict[str, str] = field(default_factory=dict)   # 建議的手勢（預設不綁）
    source: Path | None = None

    @property
    def ball(self) -> str:
        return KIT_PREFIX + self.id

    def items(self) -> tuple[str, ...]:
        """球裡出貨時的項目（照檔裡的順序；可能有別組的 kit.*、內建的 media.*）。"""
        return tuple(self.actions[self.ball].items)

    def is_new(self, item: str, version: str) -> bool:
        """這一項是這一版才加的（而且這一組不是這一版才有）：設定畫面旁邊標一個「新」。"""
        since = self.since.get(item)
        return bool(since) and since != self.version and _vkey(since) == _vkey(version)


class Catalog:
    """全部出貨的工具組（照 ``order``、組名排）。壞掉的一組跳過、記在 ``problems``（``--selftest`` 與測試會看）。"""

    def __init__(self, kits: Mapping[str, Kit] | None = None, problems: list[str] | tuple[str, ...] = ()) -> None:
        self.kits: dict[str, Kit] = dict(sorted((kits or {}).items(), key=lambda kv: (kv[1].order, kv[0])))
        self.problems: tuple[str, ...] = tuple(problems)
        self.ids: frozenset[str] = frozenset(i for k in self.kits.values() for i in k.actions)
        self.owner: dict[str, str] = {}
        for k in self.kits.values():
            for i in k.actions:
                self.owner[i] = k.id
        for k in self.kits.values():  # 球裡放的內建動作（media.*）：第一個放它的那一組
            for i in sorted(k.members - set(k.actions)):
                self.owner.setdefault(i, k.id)
        self.renamed: dict[str, str] = {}
        for k in self.kits.values():
            self.renamed.update(k.renamed)

    def __repr__(self) -> str:
        return f"Catalog({list(self.kits)})"

    def rename(self, aid: str) -> str:
        """照改名表一路換到現在的 id（改過好幾次也跟得上；繞圈就停）。"""
        hops = 0
        while aid in self.renamed and hops < MAX_RENAME_HOPS:
            aid = self.renamed[aid]
            hops += 1
        return aid

    def ball_kit(self, aid: str) -> str | None:
        """``kit.<組>`` → 組名；不是一顆球＝None。"""
        if aid.startswith(KIT_PREFIX) and aid[len(KIT_PREFIX):] in self.kits:
            return aid[len(KIT_PREFIX):]
        return None

    def defaults(self) -> dict[str, Any]:
        """每一組的球與項目，照出貨的樣子（``config.BUILTIN_ACTIONS`` 收這些：設定畫面的名字、圖示、選項目的清單）。"""
        return {aid: a for k in self.kits.values() for aid, a in k.actions.items()}


def _app_name(exe: str) -> str:
    name = (exe or "").strip().lower().replace("\\", "/").rsplit("/", 1)[-1]
    return name[:-4] if name.endswith(".exe") else name


def _vkey(v: str) -> tuple[int, ...]:
    """版本比大小：只比 major.minor（0.4.0 與 0.4.2 是同一版的工具組）。"""
    parts = [int(x) for x in re.findall(r"\d+", v or "")[:2]]
    return tuple(parts + [0] * (2 - len(parts)))


def check_meta(kit_id: str, raw: dict, actions: Mapping[str, Any], members: set[str] | frozenset[str]
               ) -> tuple[dict[str, Any], list[str]]:
    """工具組檔的 ``[kit]`` 表：檢查、整理成 dict；問題一次列完（``packs.parse(kit=True)`` 叫，跟其他問題一起報）。"""
    problems: list[str] = []
    w = "[kit]"
    prefix = KIT_PREFIX + kit_id
    for k in raw:
        if k not in KIT_META:
            problems.append(f"{w} 不認得的欄位 {k!r}")

    def flag(key: str, default: bool) -> bool:
        v = raw.get(key, default)
        if not isinstance(v, bool):
            problems.append(f"{w}.{key} 要是 true/false，現在是 {v!r}")
            return default
        return v

    def id_list(key: str, tbl: dict = raw, where: str = w) -> frozenset[str]:
        v = tbl.get(key, [])
        if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
            problems.append(f"{where}.{key} 要是 id 的 list")
            return frozenset()
        for x in v:
            if x not in members:
                problems.append(f"{where}.{key}：{x!r} 不是這一組的項目")
        return frozenset(x for x in v if x in members)

    order = raw.get("order", 100)
    if not isinstance(order, int) or isinstance(order, bool) or not 0 <= order <= 999:
        problems.append(f"{w}.order 要是 0～999 的整數，現在是 {order!r}")
        order = 100
    out: dict[str, Any] = {"order": order, "home": flag("home", True), "default": flag("default", False),
                           "hidden": id_list("hidden"), "danger": id_list("danger")}
    ball = actions.get(prefix)
    in_ball = set(ball.items) if ball is not None and ball.type == "menu" else set()
    for key in ("hidden", "danger"):
        for x in sorted(out[key]):
            if x not in in_ball:
                problems.append(f"{w}.{key}：{x!r} 要放在這一組的球（{prefix!r}）裡才收得起來")

    renamed = raw.get("renamed", {})
    out["renamed"] = {}
    if not isinstance(renamed, dict):
        problems.append(f"{w}.renamed 要是一個表格：舊 id = 新 id")
    else:
        for old, new in renamed.items():
            if not old.startswith(prefix + "."):
                problems.append(f"{w}.renamed：舊的 id 要是 {prefix + '.'!r} 開頭（只能改自己的），現在是 {old!r}")
            elif old in actions:
                problems.append(f"{w}.renamed：{old!r} 現在還在，不能同時是舊名字")
            elif not isinstance(new, str) or new not in members:
                problems.append(f"{w}.renamed.{old!r}：新的 id 要是這一組現在的項目，現在是 {new!r}")
            else:
                out["renamed"][old] = new

    since = raw.get("since", {})
    out["since"] = {}
    if not isinstance(since, dict):
        problems.append(f"{w}.since 要是一個表格：項目 id = \"版本\"")
    else:
        for aid, v in since.items():
            if aid not in members:
                problems.append(f"{w}.since：{aid!r} 不是這一組的項目")
            elif not isinstance(v, str) or not VERSION_RE.match(v):
                problems.append(f"{w}.since.{aid!r} 要是版本，例如 \"0.4.1\"，現在是 {v!r}")
            else:
                out["since"][aid] = v
    version = raw.get("version", "")
    if version and (not isinstance(version, str) or not VERSION_RE.match(version)):
        problems.append(f"{w}.version 要是版本，例如 \"0.4.0\"，現在是 {version!r}")
        version = ""
    out["version"] = version

    out["foreground"] = None
    fg = raw.get("foreground")
    if fg is not None:
        fw = f"{w}.foreground"
        if not isinstance(fg, dict):
            problems.append(f"{fw} 要是一個表格")
        else:
            for k in fg:
                if k not in FOREGROUND_FIELDS:
                    problems.append(f"{fw} 不認得的欄位 {k!r}")
            apps = fg.get("apps", [])
            if (not isinstance(apps, list) or not apps or len(apps) > 32
                    or not all(isinstance(a, str) and APP_RE.match(a.lower()) for a in apps)):
                problems.append(f"{fw}.apps 要是 1～32 個執行檔名（例如 \"chrome\"、\"msedge.exe\"）")
                apps = []
            name = fg.get("name", "")
            if not isinstance(name, str) or not name.strip() or len(name) > 20:
                problems.append(f"{fw}.name 要是給人看的名字（1～20 字，例如 \"瀏覽器\"）")
                name = ""
            option = fg.get("option", "")
            if option and (not isinstance(option, str) or KIT_OPTIONS.get(kit_id, {}).get(option) is not bool):
                problems.append(f"{fw}.option 要是這一組在 kits.KIT_OPTIONS 登記過的 true/false 選項，現在是 {option!r}")
                option = ""
            skip = id_list("skip", fg, fw)
            if apps and name:
                out["foreground"] = ForegroundRule(frozenset(_app_name(a) for a in apps), name.strip(), skip, option)
    return out, problems


def kit_from_pack(pack: Any) -> Kit:
    """``packs.parse(kit=True)`` 讀好的一組 → :class:`Kit`。"""
    meta = pack.kit or {}
    own = dict(pack.parsed)
    members = set(own)
    for a in own.values():
        if a.type == "menu":
            members.update(i for i in a.items if not i.startswith(KIT_PREFIX))
    danger = frozenset(meta.get("danger", ()))
    return Kit(
        id=pack.id, name=pack.name, summary=pack.summary, actions=own, members=frozenset(members),
        order=meta.get("order", 100), home=meta.get("home", True), default=meta.get("default", False),
        hidden=frozenset(meta.get("hidden", ())) | danger, danger=danger, renamed=dict(meta.get("renamed", {})),
        since=dict(meta.get("since", {})), version=meta.get("version", ""), foreground=meta.get("foreground"),
        suggested=dict(pack.suggested), source=pack.source,
    )


def parse_kit(text: str, source: Path | None = None, expect_id: str | None = None) -> Kit:
    """一個工具組檔的文字 → :class:`Kit`（``packs.PackError``＝有問題，一次列完）。"""
    from . import packs as packmod

    return kit_from_pack(packmod.parse(text, source=source, expect_id=expect_id, builtin=True, kit=True))


def load_catalog(folder: Path | None = None, texts: Mapping[str, str] | None = None) -> Catalog:
    """讀 ``folder``（預設 ``paths.kits_dir()``）裡每一個 ``<組>.toml``；``texts``（組名 → 內容）給測試用。

    壞掉的一組跳過（log 說一聲、記在 ``problems``），不會讓 GestureToy 起不來。"""
    from . import packs as packmod
    from . import paths

    sources: dict[str, tuple[str, Path | None]] = {}
    problems: list[str] = []
    if texts is not None:
        sources = {k: (v, None) for k, v in texts.items()}
    else:
        folder = folder or paths.kits_dir()
        for f in sorted(folder.glob("*.toml")) if folder.is_dir() else []:
            try:
                sources[f.stem] = (f.read_text(encoding="utf-8-sig"), f)
            except (OSError, UnicodeDecodeError) as exc:
                problems.append(f"{f.name}：讀不了（{exc}）")
    kits: dict[str, Kit] = {}
    for kid, (text, src) in sources.items():
        if not KIT_ID_RE.match(kid):
            problems.append(f"{kid}.toml：檔名要是小寫英數字與 - _")
            continue
        try:
            kits[kid] = parse_kit(text, source=src, expect_id=kid)
        except packmod.PackError as exc:
            problems.append(f"{kid}.toml：" + "；".join(exc.problems))
    # 別組的 kit.*（媒體的球裡放「聲音」那一顆）：整份讀完才知道有沒有
    ids = {i for k in kits.values() for i in k.actions}
    for k in kits.values():
        for a in k.actions.values():
            if a.type == "menu":
                for i in a.items:
                    if i.startswith(KIT_PREFIX) and i not in ids:
                        problems.append(f"{k.id}.toml：{a.id!r} 的選項 {i!r} 不是任何一組裡的")
    for p in problems:
        log.warning("內建工具組：%s", p)
    return Catalog(kits, problems)


_catalog: Catalog | None = None
_catalog_lock = threading.RLock()
_installed: set[str] = set()   # 放進 config.BUILTIN_ACTIONS 的那幾個 id（換目錄時拿掉）


def catalog() -> Catalog:
    """現在的工具組目錄。第一次叫的時候讀 ``config/kits``，並把每一組的球與項目（出貨的樣子）放進
    ``config.BUILTIN_ACTIONS``（設定畫面的名字、圖示、選項目的清單用）；之後同一份。

    **不在 import 的時候讀**（packs → config → kits → packs 會繞圈）：第一個 ``config.from_dict`` 會叫到這裡。"""
    global _catalog
    if _catalog is None:
        with _catalog_lock:
            if _catalog is None:
                cat = load_catalog()
                _install(cat)
                _catalog = cat
    return _catalog


def _install(cat: Catalog) -> None:
    from .config import BUILTIN_ACTIONS

    with _catalog_lock:
        for aid in _installed:
            BUILTIN_ACTIONS.pop(aid, None)
        _installed.clear()
        defaults = cat.defaults()
        BUILTIN_ACTIONS.update(defaults)
        _installed.update(defaults)


def set_catalog(cat: Catalog | None) -> Catalog | None:
    """換一份目錄（測試用：升級前後的兩版、一組虛構的）；``None``＝下次重讀 ``config/kits``。回傳原本那一份。"""
    global _catalog
    with _catalog_lock:
        old = _catalog
        _catalog = cat
        _install(cat if cat is not None else Catalog())
    return old


# ================================================================ 你的設定 × 出貨的目錄（config.from_dict 叫）

def resolve(data: dict, actions: dict[str, Any], kc: KitsConfig, cat: Catalog | None = None
            ) -> tuple[dict, dict[str, Any], dict[str, Any], KitsConfig]:
    """``config.from_dict`` 在檢查參照（選單、首頁、手勢、全域快捷鍵、快選環、手勢盒）**之前**叫：

    1. 指到 ``kit.*`` 的地方：照改名表換成現在的 id；那一組沒開（它的球）、或已經沒有這個 id → 從這一次的設定裡拿掉
       （設定檔不動），記一筆 note。**不是錯誤**：升級時內建的檔少一項、改名，設定檔照樣讀得進來（1.2、A13）。
    2. 算每一組現在的樣子：項目套上 ``[kits.item."<id>"]``，球的項目照 ``hide``／``show``／``extra``／``order`` 排好。

    回傳（整理過的 data、整理過的你的動作、內建動作＋工具組的動作、算好的 :class:`KitsConfig`）。只動 ``kit.*``：
    其他指到沒有的 id 照樣是錯誤（交給原本的檢查）。"""
    from .config import BUILTIN_ACTIONS, MAX_ITEMS, flatten_bindings

    cat = cat if cat is not None else catalog()
    notes: list[dict[str, Any]] = []
    active = tuple(k for k in kc.enabled if k in cat.kits)
    on = set(active)
    builtin = {k: v for k, v in BUILTIN_ACTIONS.items() if not k.startswith(KIT_PREFIX)}

    def ref(aid: Any, where: str, key: str = "", quiet: bool = False) -> Any:
        if not isinstance(aid, str) or not aid.startswith(KIT_PREFIX):
            return aid
        now = cat.rename(aid)
        kid = cat.ball_kit(now)
        if kid is not None and kid not in on:
            got, state = None, "off"
        elif now in cat.ids or (now != aid and (now in builtin or now in actions)):
            got, state = now, ("renamed" if now != aid else "")
        else:
            got, state = None, "gone"
        if state and not quiet:
            note = {"id": aid, "state": state, "where": where, "key": key}
            if got is not None:
                note["now"] = got
            notes.append(note)
        return got

    def refs(items: Any, where: str, key: str = "") -> Any:
        if not isinstance(items, list):
            return items
        out: list[Any] = []
        for x in items:
            y = ref(x, where, key)
            if y is not None and y not in out:
                out.append(y)
        return out

    data = dict(data)
    # 首頁
    launcher = data.get("launcher")
    if isinstance(launcher, dict) and "items" in launcher:
        data["launcher"] = {**launcher, "items": refs(launcher["items"], "launcher")}
    # 你的選單
    user = dict(actions)
    for aid, a in actions.items():
        if a.type == "menu" and any(i.startswith(KIT_PREFIX) for i in a.items):
            user[aid] = replace(a, items=tuple(refs(list(a.items), "menu", aid)))
    # 手勢綁定（攤平再放回去：config._bindings 兩種寫法都認）
    gest = data.get("gestures")
    if isinstance(gest, dict) and isinstance(gest.get("bindings"), dict):
        flat = flatten_bindings(gest["bindings"])
        if any(isinstance(v, str) and v.startswith(KIT_PREFIX) for v in flat.values()):
            kept = {}
            for g, v in flat.items():
                y = ref(v, "bindings", g)
                if y is not None:
                    kept[g] = y
            data["gestures"] = {**gest, "bindings": kept}
    # 全域快捷鍵（鍵是動作 id）、快選環、手勢盒
    hk = data.get("hotkeys")
    if isinstance(hk, dict):
        flat = flatten_bindings(hk)
        if any(k.startswith(KIT_PREFIX) for k in flat):
            kept = {}
            for k, v in flat.items():
                y = ref(k, "hotkeys", k)
                if y is not None:
                    kept[y] = v
            data["hotkeys"] = kept
    quick = data.get("quick")
    if isinstance(quick, dict) and any(isinstance(v, str) and v.startswith(KIT_PREFIX) for v in quick.values()):
        q = dict(quick)
        for slot, v in quick.items():
            if isinstance(v, str) and v.startswith(KIT_PREFIX):
                y = ref(v, "quick", slot)
                if y is None:
                    del q[slot]
                else:
                    q[slot] = y
        data["quick"] = q
    box = data.get("gesture_box")
    if isinstance(box, dict) and isinstance(box.get("menu"), str) and box["menu"].startswith(KIT_PREFIX):
        y = ref(box["menu"], "gesture_box")
        data["gesture_box"] = {**box, "menu": y} if y is not None else {k: v for k, v in box.items() if k != "menu"}

    # [kits] 自己：開了沒有的組、[kits.<沒有的組>]
    for k in kc.enabled:
        if k not in cat.kits:
            notes.append({"id": KIT_PREFIX + k, "state": "gone", "where": "kits.enabled", "key": k})
    for k in kc.kits:
        if k not in cat.kits:
            notes.append({"id": KIT_PREFIX + k, "state": "gone", "where": "kits.section", "key": k})

    # 每一項的外觀（[kits.item."<id>"]）：改名照換；指到沒有的記一筆
    overrides: dict[str, dict[str, Any]] = {}
    for aid, over in kc.items.items():
        now = cat.rename(aid)
        if now not in cat.owner:
            notes.append({"id": aid, "state": "gone", "where": "kits.item", "key": aid})
            continue
        if now != aid:
            notes.append({"id": aid, "state": "renamed", "now": now, "where": "kits.item", "key": aid})
        overrides[now] = {**overrides.get(now, {}), **over}
    every = {**builtin, **cat.defaults()}
    kit_actions: dict[str, Any] = {}
    for aid, over in overrides.items():
        base = every.get(aid)
        look = {f: v for f, v in over.items() if f in ("label", "icon", "color", "hint", "after_run")}
        if base is not None and look:
            kit_actions[aid] = replace(base, **look)

    # 每一組的球：出貨的順序 → 收起（預設收起的 − show ＋ hide）→ 接上自己的（extra）→ 排過的順序（order）
    hidden_of: dict[str, tuple[str, ...]] = {}
    balls: dict[str, tuple[str, ...]] = {}
    for k in cat.kits.values():
        s = kc.kits.get(k.id, KitSettings())
        where = f"kits.{k.id}"

        def mine(ids: tuple[str, ...], what: str, kit: Kit = k, w: str = where) -> list[str]:
            out = []
            for x in ids:
                now = cat.rename(x)
                if now in kit.members:
                    out.append(now)
                else:
                    notes.append({"id": x, "state": "gone", "where": w + "." + what, "key": kit.id})
            return out

        hide = set(mine(s.hide, "hide")) | (set(k.hidden) - set(mine(s.show, "show")))
        base = [y for y in (ref(x, "kit", k.id, quiet=True) for x in k.items()) if y is not None]
        hidden_of[k.id] = tuple(x for x in base if x in hide)
        seq = [x for x in base if x not in hide]
        for x in s.extra:
            y = ref(x, where + ".extra", k.id) if x.startswith(KIT_PREFIX) else x
            if y is None or y == k.ball or y in seq:
                continue
            if y not in user and y not in builtin and y not in cat.ids:
                notes.append({"id": x, "state": "gone", "where": where + ".extra", "key": k.id})
                continue
            seq.append(y)
        if s.order:
            order = [cat.rename(x) for x in s.order]
            seq = [x for x in order if x in seq] + [x for x in seq if x not in order]
        balls[k.id] = tuple(seq[:MAX_ITEMS])
        ball = kit_actions.get(k.ball, k.actions[k.ball])
        kit_actions[k.ball] = replace(ball, items=balls[k.id])
        # 這一組自己的子選單（kit.<組>.<子選單>）：別組的球沒開就拿掉
        for aid, a in k.actions.items():
            if aid != k.ball and a.type == "menu":
                sub = kit_actions.get(aid, a)
                kit_actions[aid] = replace(sub, items=tuple(
                    y for y in (ref(x, "kit", k.id, quiet=True) for x in a.items) if y is not None))

    danger: set[str] = set()
    for k in cat.kits.values():
        danger |= k.danger
    confirm = set()
    for aid in danger | set(overrides):
        want = overrides.get(aid, {}).get("confirm")
        if want is True or (want is None and aid in danger):
            confirm.add(aid)
    view = KitView(catalog=cat, owner=dict(cat.owner), confirm=frozenset(confirm), danger=frozenset(danger),
                   hidden=hidden_of, balls=balls)
    kc = replace(kc, declared="kits" in data, active=active, notes=tuple(_dedupe(notes)), view=view)
    return data, user, {**builtin, **cat.defaults(), **kit_actions}, kc


def _dedupe(notes: list[dict]) -> list[dict]:
    seen, out = set(), []
    for n in notes:
        key = (n["id"], n["state"], n["where"], n.get("key", ""))
        if key not in seen:
            seen.add(key)
            out.append(n)
    return out


# ================================================================ 執行之後（3.2）

def after_run(action: "Action", cfg: "Config") -> str:
    """這個動作做完（成功）之後啟動器做什麼：``collapse``｜``stay``｜``hide``。**只有這裡決定**。

    動作自己寫的（含 ``[kits.item."<id>"] after_run``）> 舊的 ``hide_first = true``（＝先收）> ``[launcher] after_run`` >
    照類型：網址、開啟、開了就不管的程式、送給別的視窗的快捷鍵＝收起；媒體（``media.*``、只有媒體鍵的快捷鍵）、
    顯示輸出的指令＝留著。選單、GestureToy 自己的（``ui.*``）永遠留著（打開一顆球不是「做完了」）。"""
    if action.type in ("menu", "ui"):
        return "stay"
    if action.after_run != "auto":
        return action.after_run
    if action.type == "hotkey" and action.hide_first:
        return "collapse"
    every = cfg.launcher_opts.after_run
    if every != "auto":
        return every
    if action.type in ("url", "open"):
        return "collapse"
    if action.type == "command":
        return "stay" if action.mode == "capture" else "collapse"
    if action.type == "hotkey":
        return "stay" if action.keys and all(k in MEDIA_KEYS for k in action.keys) else "collapse"
    return "stay"


def launcher_showing(ui: Any) -> bool:
    """啟動器現在真的看得到、而且沒開著設定／練習場（「存檔並試跑」也是從 ui 來的）：after_run 要不要收起、
    送給別的視窗的快捷鍵要不要先收，都先問這個。看不到就什麼都不用做。"""
    if getattr(ui, "panel", "none") != "none":
        return False
    showing = getattr(ui, "_showing", None)  # runtime 的「叫出來會不會有變化」：外殼看得到／瀏覽器視窗在前景
    try:
        return bool(showing()) if callable(showing) else bool(getattr(ui, "ui_visible", False))
    except Exception:  # noqa: BLE001 — 問不到就當作看不到（不收、不先收）
        return False


# ================================================================ 給設定畫面看的

def describe(cfg: "Config") -> dict[str, Any]:
    """設定畫面「內建工具組」那幾頁、第一次啟動的選擇要的：每一組有什麼、開了沒、我改了什麼、指到沒有的。"""
    from . import __version__
    from .gestures import registry

    kc = cfg.kits
    view = kc.view
    cat = view.catalog if view else catalog()
    out = []
    launcher = set(cfg.launcher)
    for k in cat.kits.values():
        s = kc.kits.get(k.id, KitSettings())
        hidden_list = list(view.hidden.get(k.id, ())) if view else [x for x in k.items() if x in k.hidden]
        shown = list(view.balls.get(k.id, ())) if view else [x for x in k.items() if x not in k.hidden]
        items = []
        for aid in shown + [x for x in hidden_list if x not in shown]:
            a = cfg.actions.get(aid)
            if a is None:
                continue
            over = kc.items.get(aid, {})
            items.append({
                "id": aid, "label": a.label, "icon": a.icon, "color": a.color, "hint": a.hint, "type": a.type,
                "detail": a.detail(), "hidden": aid in hidden_list, "default_hidden": aid in k.hidden,
                "danger": aid in k.danger, "confirm": kc.confirm(aid), "extra": aid not in k.members,
                "new": k.is_new(aid, __version__), "after_run": after_run(a, cfg), "changed": sorted(over),
            })
        suggested = []
        for g, aid in k.suggested.items():
            info = registry.get(g)
            bound = cfg.bindings.get(g, "")
            a = cfg.actions.get(aid)
            suggested.append({"gesture": g, "name": info.label if info else g, "action": aid,
                              "label": a.label if a else aid, "bound": bound,
                              "bound_label": cfg.actions[bound].label if bound in cfg.actions else "",
                              "can_bind": bound == ""})
        ball = cfg.actions.get(k.ball) or k.actions[k.ball]
        out.append({
            "id": k.id, "name": k.name, "summary": k.summary, "ball": k.ball, "icon": ball.icon, "color": ball.color,
            "label": ball.label, "order": k.order, "home": k.home, "default": k.default,
            "enabled": k.id in kc.active, "in_launcher": k.ball in launcher,
            "customized": k.id in kc.kits or any(cat.owner.get(cat.rename(i)) == k.id for i in kc.items),
            "options": {name: kc.option(k.id, name, KIT_OPTION_DEFAULTS.get(k.id, {}).get(name, False))
                        for name in KIT_OPTIONS.get(k.id, {})},
            "foreground": ({"name": k.foreground.name, "option": k.foreground.option,
                            "off": bool(k.foreground.option and kc.option(k.id, k.foreground.option, False))}
                           if k.foreground else None),
            "items": items, "hide": list(s.hide), "show": list(s.show), "extra": list(s.extra), "order": list(s.order),
            "suggested": suggested,
        })
    return {"declared": kc.declared, "choose": kc.choose, "enabled": list(kc.enabled), "active": list(kc.active),
            "kits": out, "notes": [dict(n) for n in kc.notes], "problems": list(cat.problems)}


# ================================================================ 設定的修改（hooks.settings_op：只改 tomlkit 文件，不寫檔）
# 寫檔前 settings.Store.apply 照樣過同一個驗證器（config.parse）、要版本、先備份。網頁送的 op 形狀寫在 docs/kits.md。

def _settings():
    from . import settings as settingsmod  # settings import config import 這支：用到才拿

    return settingsmod


def _err(msg: str, status: int = 422) -> Exception:
    return _settings().SettingsError(msg, status=status)


def _kit_arg(op: dict, cat: Catalog | None = None, known: bool = True) -> str:
    kid = op.get("kit")
    if not isinstance(kid, str) or not KIT_ID_RE.match(kid):
        raise _err("要有 kit（組名）")
    if known and kid not in (cat or catalog()).kits:
        raise _err(f"沒有這一組內建工具：{kid!r}", 404)
    return kid


def _kits_table(doc):
    import tomlkit

    t = doc.get("kits")
    if t is None:
        t = tomlkit.table()
        t["enabled"] = []
        doc["kits"] = t
    if not isinstance(t, dict):
        raise _err("設定檔的 [kits] 要是一個表格，請先手動修好")
    if "enabled" not in t:
        t["enabled"] = []
    return t


def _kit_section(doc, kid: str):
    import tomlkit

    t = _kits_table(doc)
    s = t.get(kid)
    if s is None:
        s = tomlkit.table()
        t[kid] = s
    if not isinstance(s, dict):
        raise _err(f"[kits.{kid}] 要是一個表格")
    return s


def _drop_empty(doc, kid: str) -> None:
    t = doc.get("kits")
    if isinstance(t, dict) and isinstance(t.get(kid), dict) and not t[kid]:
        del t[kid]


def _set_list(tbl, key: str, values: list[str]) -> None:
    if values:
        tbl[key] = list(values)
    elif key in tbl:
        del tbl[key]


def _enabled(doc) -> list[str]:
    t = doc.get("kits")
    return [str(x) for x in (t.get("enabled") or [])] if isinstance(t, dict) else []


def _launcher_put(doc, add: list[str] | None = None, drop: set[str] | None = None) -> None:
    st = _settings()
    now = st._effective_launcher(doc)
    out = [x for x in now if not drop or x not in drop]
    out += [x for x in (add or []) if x not in out]
    if out != now:
        st._set_launcher(doc, out)


def _remove_from_menus(doc, ids: set[str]) -> None:
    for t in _settings()._actions(doc):
        if t.get("type") == "menu" and any(str(x) in ids for x in t.get("items", [])):
            t["items"] = [x for x in t["items"] if str(x) not in ids]


@settings_op("kits_enable")
def _op_enable(doc, op: dict) -> None:
    """``{op, kit, home?}``：開一組；``home``（預設＝那一組的 ``[kit] home``）＝順便把球放到首頁最後。"""
    cat = catalog()
    kid = _kit_arg(op, cat)
    t = _kits_table(doc)
    en = _enabled(doc)
    if kid not in en:
        t["enabled"] = en + [kid]
    home = op.get("home", cat.kits[kid].home)
    if not isinstance(home, bool):
        raise _err("home 要是 true/false")
    if home:
        _launcher_put(doc, add=[KIT_PREFIX + kid])


@settings_op("kits_disable")
def _op_disable(doc, op: dict) -> None:
    """``{op, kit}``：不要這一組。球從首頁、你的選單拿掉；綁在它上面的手勢、你對它的修改都留著（再開就回來）。"""
    kid = _kit_arg(op, known=False)
    t = _kits_table(doc)
    t["enabled"] = [x for x in _enabled(doc) if x != kid]
    _launcher_put(doc, drop={KIT_PREFIX + kid})
    _remove_from_menus(doc, {KIT_PREFIX + kid})


@settings_op("kits_choose")
def _op_choose(doc, op: dict) -> None:
    """``{op, enabled?: [組…]}``：第一次啟動的選擇（導覽第 4 張、或這一包自己的那一張）、0.3.0 的「不用了」。

    給 ``enabled``：開這幾組（照這個順序），首頁＝這幾組裡 ``home`` 的球（照順序）＋你原本首頁上不是工具組的球；
    沒給：只把「還沒選過」拿掉（照種子的預設）。兩種都拿掉 ``[kits] choose``。"""
    cat = catalog()
    t = _kits_table(doc)
    want = op.get("enabled")
    if want is not None:
        if not isinstance(want, list) or not all(isinstance(x, str) and x in cat.kits for x in want):
            raise _err("enabled 要是內建工具組的組名 list")
        want = list(dict.fromkeys(want))
        t["enabled"] = want
        st = _settings()
        now = st._effective_launcher(doc)
        balls = [KIT_PREFIX + k for k in want if cat.kits[k].home]
        st._set_launcher(doc, balls + [x for x in now if not cat.ball_kit(x)])
        _remove_from_menus(doc, {k.ball for k in cat.kits.values() if k.id not in want})
    if "choose" in t:
        del t["choose"]


@settings_op("kits_hide")
def _op_hide(doc, op: dict) -> None:
    """``{op, kit, item, hidden: bool}``：收起／放回一項（預設收起的放出來寫進 ``show``）。"""
    cat = catalog()
    kid = _kit_arg(op, cat)
    k = cat.kits[kid]
    item = op.get("item")
    hidden = op.get("hidden")
    if not isinstance(item, str) or item not in k.members or not isinstance(hidden, bool):
        raise _err("要有 item（這一組的一項）與 hidden（true/false）")
    s = _kit_section(doc, kid)
    hide = [str(x) for x in s.get("hide", []) if str(x) != item]
    show = [str(x) for x in s.get("show", []) if str(x) != item]
    if hidden and item not in k.hidden:
        hide.append(item)
    if not hidden and item in k.hidden:
        show.append(item)
    _set_list(s, "hide", hide)
    _set_list(s, "show", show)
    _drop_empty(doc, kid)


@settings_op("kits_extra")
def _op_extra(doc, op: dict) -> None:
    """``{op, kit, add?: id, remove?: id, items?: [id…]}``：把自己的工具接在這一組後面（精靈的「＋ 新增到這裡」也用它）。"""
    kid = _kit_arg(op)
    s = _kit_section(doc, kid)
    cur = [str(x) for x in s.get("extra", [])]
    if "items" in op:
        items = op["items"]
        if not isinstance(items, list) or not all(isinstance(x, str) for x in items):
            raise _err("items 要是 id 的 list")
        cur = list(dict.fromkeys(items))
    if isinstance(op.get("add"), str) and op["add"] not in cur:
        cur.append(op["add"])
    if isinstance(op.get("remove"), str):
        cur = [x for x in cur if x != op["remove"]]
    _set_list(s, "extra", cur)
    _drop_empty(doc, kid)


@settings_op("kits_order")
def _op_order(doc, op: dict) -> None:
    """``{op, kit, items: [id…]}``：這一組的順序（空的＝回到出貨的順序）。"""
    kid = _kit_arg(op)
    items = op.get("items")
    if not isinstance(items, list) or not all(isinstance(x, str) for x in items):
        raise _err("items 要是 id 的 list")
    s = _kit_section(doc, kid)
    _set_list(s, "order", list(dict.fromkeys(items)))
    _drop_empty(doc, kid)


@settings_op("kits_options")
def _op_options(doc, op: dict) -> None:
    """``{op, kit, values: {選項: 值｜null}}``：這一組自己的選項（``KIT_OPTIONS``；null＝回到預設）。"""
    kid = _kit_arg(op)
    values = op.get("values")
    known = KIT_OPTIONS.get(kid, {})
    if not isinstance(values, dict) or not all(k in known for k in values):
        raise _err(f"values 只能有 {'、'.join(known) or '（這一組沒有選項）'}")
    s = _kit_section(doc, kid)
    for k, v in values.items():
        if v is None:
            if k in s:
                del s[k]
        else:
            s[k] = v
    _drop_empty(doc, kid)


@settings_op("kits_item")
def _op_item(doc, op: dict) -> None:
    """``{op, id, values: {label|icon|color|hint|after_run|confirm: 值｜null}}``：改一項的外觀（不能改送什麼）。"""
    import tomlkit

    aid = op.get("id")
    values = op.get("values")
    if not isinstance(aid, str) or catalog().owner.get(aid) is None:
        raise _err("id 要是內建工具組裡的一項")
    if not isinstance(values, dict) or not all(k in ITEM_FIELDS for k in values):
        raise _err(f"values 只能有 {'、'.join(ITEM_FIELDS)}")
    t = _kits_table(doc)
    items = t.get("item")
    if items is None:
        items = tomlkit.table(is_super_table=True)
        t["item"] = items
    cur = items.get(aid)
    if cur is None:
        cur = tomlkit.table()
        items[aid] = cur
    for k, v in values.items():
        if v is None or v == "":
            if k in cur:
                del cur[k]
        else:
            cur[k] = v
    if not cur:
        del items[aid]
    if not items:
        del t["item"]


@settings_op("kits_reset")
def _op_reset(doc, op: dict) -> None:
    """``{op, kit}``：回到內建的樣子——拿掉我對這一組的全部修改（``[kits.<組>]``、這一組每一項的 ``[kits.item.*]``）。"""
    cat = catalog()
    kid = _kit_arg(op, known=False)
    t = _kits_table(doc)
    if kid in t and isinstance(t[kid], dict):
        del t[kid]
    items = t.get("item")
    if isinstance(items, dict):
        mine = [str(i) for i in items if cat.owner.get(cat.rename(str(i))) == kid
                or str(i).startswith(KIT_PREFIX + kid + ".")]
        for i in mine:
            del items[i]
        if not items:
            del t["item"]


def rewrite_refs(doc, fn: Callable[[str], str | None]) -> None:
    """設定檔裡每一個「指到動作 id」的地方過一次 ``fn``（回新的 id；None＝拿掉；原樣＝不動）：首頁、你的選單、
    手勢綁定、手勢盒、全域快捷鍵、快選環、``[kits.<組>]`` 的 hide／show／extra／order、``[kits.item.*]`` 的鍵。"""
    from .config import flatten_bindings

    st = _settings()
    now = st._effective_launcher(doc)
    new = list(dict.fromkeys(y for y in (fn(x) for x in now) if y is not None))
    if new != now:
        st._set_launcher(doc, new)
    for t in st._actions(doc):
        if t.get("type") == "menu":
            items = [str(x) for x in t.get("items", [])]
            out = list(dict.fromkeys(y for y in (fn(x) for x in items) if y is not None))
            if out != items:
                t["items"] = out
    g = doc.get("gestures")
    b = g.get("bindings") if isinstance(g, dict) else None
    if isinstance(b, dict):
        for k, v in list(flatten_bindings(st._plain(b)).items()):
            y = fn(v) if isinstance(v, str) else v
            if y is None:
                st._bind_del(b, k)
            elif y != v:
                st._bind_set(b, k, y)
    box = doc.get("gesture_box")
    if isinstance(box, dict) and isinstance(box.get("menu"), str):
        y = fn(str(box["menu"]))
        if y is None:
            del box["menu"]
        elif y != box["menu"]:
            box["menu"] = y
    hk = doc.get("hotkeys")
    if isinstance(hk, dict):
        for k in [str(k) for k in hk.keys()]:
            y = fn(k)
            if y is None:
                del hk[k]
            elif y != k:
                hk[y] = hk[k]
                del hk[k]
    quick = doc.get("quick")
    if isinstance(quick, dict):
        for k in [str(k) for k in quick.keys()]:
            v = quick[k]
            if isinstance(v, str):
                y = fn(str(v))
                if y is None:
                    del quick[k]
                elif y != v:
                    quick[k] = y
    kits = doc.get("kits")
    if isinstance(kits, dict):
        for kid in [str(k) for k in kits.keys()]:
            s = kits[kid]
            if kid == "item" or not isinstance(s, dict):
                continue
            for key in KIT_FIELDS:
                if key in s and isinstance(s[key], list):
                    cur = [str(x) for x in s[key]]
                    out = list(dict.fromkeys(y for y in (fn(x) for x in cur) if y is not None))
                    if out != cur:
                        _set_list(s, key, out)
            _drop_empty(doc, kid)
        items = kits.get("item")
        if isinstance(items, dict):
            for k in [str(k) for k in items.keys()]:
                y = fn(k)
                if y is None:
                    del items[k]
                elif y != k:
                    items[y] = items[k]
                    del items[k]
            if not items:
                del kits["item"]


@settings_op("kits_tidy")
def _op_tidy(doc, op: dict) -> None:
    """``{op, id?}``：設定裡「這個內建工具已經沒有了：[拿掉]」——改了名的換成新的 id、沒有的拿掉
    （給 ``id``＝只整理那一個；沒給＝全部）。沒開的那一組的球不動（再開就回來）。"""
    cat = catalog()
    only = op.get("id")
    if only is not None and not isinstance(only, str):
        raise _err("id 要是字串")

    def fn(aid: str) -> str | None:
        if not aid.startswith(KIT_PREFIX) or (only is not None and aid != only):
            return aid
        now = cat.rename(aid)
        return now if (now in cat.ids or now != aid) else None

    rewrite_refs(doc, fn)
    t = doc.get("kits")
    if isinstance(t, dict):
        gone = [k for k in _enabled(doc) if k not in cat.kits and (only is None or only == KIT_PREFIX + k)]
        if gone:
            t["enabled"] = [k for k in _enabled(doc) if k not in gone]
        for k in [str(k) for k in t.keys()]:
            if k not in ("enabled", "choose", "item") and k not in cat.kits and (only is None or only == KIT_PREFIX + k):
                del t[k]


@settings_op("kits_own")
def _op_own(doc, op: dict) -> None:
    """``{op, kit}``：**變成我自己的**——整組（現在的樣子：你的名字、收起、順序都算）複製成普通的 ``[[actions]]``
    （``kit.<組>…`` → ``my-<組>…``；內建的 media.* 照用原本的 id），指到它的地方（首頁、選單、手勢…）換成新的 id，
    關掉這一組、拿掉對它的修改。之後隨你改，但**不再跟著新版本更新**。就是擴充組的「加入這組」（settings._add_pack）。"""
    import json

    from . import config as configmod
    from . import packs as packmod

    st = _settings()
    cat = catalog()
    kid = _kit_arg(op, cat)
    k = cat.kits[kid]
    try:
        cfg = configmod.from_dict(json.loads(json.dumps(st._plain(doc), default=str)))
    except configmod.ConfigError as exc:
        raise st.SettingsError("設定檔現在有問題，先修好再變成自己的", exc.problems) from None
    have = {str(t.get("id")) for t in st._actions(doc)}
    base = MY_PREFIX + kid
    n = 2
    while any(h == base or h.startswith(base + ".") for h in have):
        base = f"{MY_PREFIX}{kid}-{n}"
        n += 1

    def new_id(aid: str) -> str:
        if aid == k.ball:
            return base
        if aid.startswith(k.ball + "."):
            return base + aid[len(k.ball):]
        return aid

    view = cfg.kits.view
    actions = []
    for aid in k.actions:  # 自己的每一項（含收起來的：手勢可能綁著）；外觀照你改過的
        a = cfg.actions.get(aid) or k.actions[aid]
        d = _action_table(a)
        d["id"] = new_id(aid)
        if a.type == "menu":
            items = list(view.balls.get(kid, ())) if (aid == k.ball and view) else list(a.items)
            d["items"] = [new_id(x) for x in items]
        actions.append(d)
    actions.sort(key=lambda d: d["id"] != base)  # 球排第一張
    # 原本的球在首頁、選單裡的位置換成你的（rewrite_refs）；哪裡都沒有、又是放首頁的那種組，才放到首頁最後
    placed = k.ball in st._effective_launcher(doc) or any(
        k.ball in [str(x) for x in t.get("items", [])] for t in st._actions(doc) if t.get("type") == "menu")
    pack = packmod.Pack(id=base, name=k.name, summary=k.summary, menu=base,
                        fragment={"launcher": {"items": [base] if (k.home and not placed) else []}, "actions": actions})
    rewrite_refs(doc, lambda aid: new_id(aid) if (aid == k.ball or aid.startswith(k.ball + ".")) else aid)
    st._add_pack(doc, pack, {})
    _kits_table(doc)["enabled"] = [x for x in _enabled(doc) if x != kid]
    _op_reset(doc, {"kit": kid})


def _action_table(a: "Action") -> dict[str, Any]:
    """一個 config.Action → 設定檔裡一張 ``[[actions]]`` 的欄位（跟手寫的一樣：預設值不寫）。"""
    from .config import COMMON_FIELDS, TYPE_FIELDS
    from .settings import DROP_DEFAULTS, OPTIONAL_TEXT

    d: dict[str, Any] = {}
    for f in COMMON_FIELDS + TYPE_FIELDS.get(a.type, ()):
        v = getattr(a, f, None)
        if isinstance(v, tuple):
            v = list(v)
        if v is None or (f in OPTIONAL_TEXT and v == "") or (f in DROP_DEFAULTS and v == DROP_DEFAULTS[f]):
            continue
        if f == "mode" and v == "capture" or f == "cwd" and not v:
            continue
        d[f] = v
    return d


# ================================================================ 接進 runtime（hooks.Extension）

class KitsExt(Extension):
    """沒送出（最前面不是那一組要的程式、有後果的要確認、太快又按一次）與執行之後（收起）。"""

    ROUTES = (
        (("GET",), "/list", "只讀：出貨的工具組（唯讀的資源）× 你的設定 [kits] 的樣子；不收任何參數、不執行任何東西"),
    )

    def __init__(self, rt: Any) -> None:
        super().__init__(rt)
        self._lock = threading.Lock()
        self._armed: dict[str, float] = {}     # 有後果的項目：從啟動器按了第一下的時間（再按一次才做）
        self._last_run: dict[str, float] = {}  # 有後果的項目：上一次真的做的時間
        self.clock: Callable[[], float] = time.monotonic

    # ---- 給網頁
    def public(self) -> dict[str, Any] | None:
        kc = self.rt.config.kits
        return {"declared": kc.declared, "choose": kc.choose, "enabled": list(kc.enabled), "active": list(kc.active),
                "notes": len([n for n in kc.notes if n["state"] != "off"])}

    def routes(self, router: Any, kit: Any) -> None:
        rt = self.rt

        @router.get("/list")
        async def kits_list() -> dict:
            return await kit.threadpool(describe, rt.config)

    # ---- 執行之前：回一句話＝沒送出
    def before_action(self, action: "Action", source: str) -> str | None:
        kc = self.rt.config.kits
        kid = kc.kit_of(action.id)
        if kid is None and not kc.confirm(action.id):
            return None
        k = kc.view.catalog.kits.get(kid) if (kc.view and kid) else None
        rule = k.foreground if (k and action.type not in ("menu", "ui")) else None  # 打開一顆球不是送鍵
        if rule and action.id not in rule.skip and not (rule.option and kc.option(kid, rule.option, False)):
            why = self._foreground(rule)
            if why:
                return why
        now = self.clock()
        with self._lock:
            if kc.danger(action.id):
                last = self._last_run.get(action.id)
                if last is not None and now - last < DANGER_GAP:
                    return f"剛剛才做過「{action.label}」：{DANGER_GAP:g} 秒內不再做一次"
            if kc.confirm(action.id) and source == "ui":
                armed = self._armed.pop(action.id, None)
                if armed is None or now - armed > CONFIRM_WINDOW:
                    self._armed[action.id] = now
                    return AskAgain(f"再按一次確認：{action.label}（{CONFIRM_WINDOW:g} 秒內）", CONFIRM_WINDOW)
        return None

    def _foreground(self, rule: ForegroundRule) -> str | None:
        """最前面（啟動器出現之前）是不是這一組要的程式；不是、讀不到＝不送，說為什麼（標題、路徑不進訊息：會進 log）。"""
        from . import kitsend  # P6：跟「焦點還給誰」同一個視窗（GestureToy 自己在最前面＝叫出之前的那一個）

        try:
            fg = kitsend.target(self.rt)
        except Exception:  # noqa: BLE001 — 讀不到就當作不確定：不送
            log.debug("last_foreground 失敗", exc_info=True)
            fg = None
        if fg is None or not getattr(fg, "exe", ""):
            return f"不確定現在最前面是什麼，沒有送出（這一項只送給{rule.name}）"
        if rule.matches(fg.exe):
            return None
        return f"現在最前面的不是{rule.name}（是 {_app_name(fg.exe)}），沒有送出"

    # ---- 執行之後：有後果的記時間；成功了照 after_run 收起
    def after_action(self, result: "ActionResult", source: str) -> None:
        cfg = self.rt.config
        if result.ok and cfg.kits.danger(result.action_id):
            with self._lock:
                self._last_run[result.action_id] = self.clock()
        # 只管從啟動器執行的（點、鍵盤、用手選都是 ui）：手勢、全域快捷鍵直接觸發的，啟動器開不開著跟它無關，不動它
        if not result.ok or result.skipped or source != "ui":
            return
        action = cfg.action(result.action_id)
        how = after_run(action, cfg) if action is not None else "stay"
        if how not in ("collapse", "hide"):
            return
        # 設定、練習場開著（「存檔並試跑」也是 ui）、啟動器已經收起來（先收再送的快捷鍵）、本來就看不到：不動
        showing = launcher_showing(self.rt)
        if showing:
            if how == "hide":
                self.rt.ui_hide("after_run", how="hide")  # 整個藏起來（連那一條光也不留，直到下次叫出；S-A）
            else:
                self.rt.ui_hide("after_run")
        # S-A：執行完讓開了（這裡收的、或送鍵之前就先收的）——接下來一下子叫出的手勢不執行，選球的最後一下、
        # 收手不會又把它叫回來（handoff.SUMMON_QUIET）。設定、練習場開著時不算（沒有讓開）
        handoff = getattr(self.rt, "handoff", None)
        if handoff is not None and getattr(self.rt, "panel", "none") == "none":
            handoff.ran()


def make(rt: Any) -> Extension:
    return KitsExt(rt)
