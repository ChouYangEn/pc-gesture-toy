"""擴充組（pack）：一個 TOML 檔＝一顆現成的球，設定畫面按「加入這組」才合進你的設定。

用途：把「另一個程式」接進來——開它（``open``／``command``）、送出它自己註冊的快速鍵（``hotkey``）——
或只是一組常用按鍵（例如內建的寫法範例「擴充組範例：簡報遙控」）。GestureToy 不知道、也不需要知道那是什麼程式：
一組裡寫的就是設定檔的資料，再加幾行說明。

- **兩個地方**（位置只在 ``paths.py`` 決定）：
  內建的 ``paths.packs_dir()``（``config/packs/<id>.toml``，唯讀，exe 裡也有一份）；
  你匯入的 ``paths.user_packs_dir()``（你的設定旁邊的 ``packs/<id>.toml``）。檔名就是 id。
  請求裡只會有 id（過 :data:`PACK_ID_RE`、而且要是載入了的）或**檔案的內容**（設定畫面裡人選的 .toml，網頁讀好送來），
  從來沒有路徑。
- **一個檔的形狀**：``[pack]``（給 GestureToy 看的：名字、哪一顆球、哪一項是「開它」、偵測、按鍵檔的對照、建議的手勢）
  ＋設定檔的一小段（只准 ``[launcher]`` 與 ``[[actions]]``），後者跟你的 ``actions.toml`` 同一個寫法、
  **過同一個驗證器**（``config.from_dict``）。每個 id 都是「``<pack id>``」或「``<pack id>.``」開頭，之後不改。
- **合進你的設定只在** ``settings.Store.add_pack``（只寫檔、同一個驗證器、版本、備份）：只加你還沒有的 id，
  **你改過的不蓋**；建議的手勢預設不綁（設定畫面一個一個按「綁上」才走 ``set_bindings``）。
- **讀按鍵檔**（:func:`read_keys`，選配）：有些程式把快速鍵寫在 ``KEY=VALUE`` 的檔裡。一組可以用 ``[pack.env_map]``
  寫「哪個 key → 哪一項」；**只讀對照表裡的那幾個 key**，其他行一個字都不看，結果只有按鍵、存進那幾項的 ``keys``。
  檔案是人在網頁上自己選的，網頁也只把那幾個 key 的行送過來；server 不讀使用者磁碟上的任何檔。
- **偵測**（:func:`status_of`）：只問平台層有沒有某個標題的視窗（``Platform.has_window``）；不讀那個程式的任何東西。
  結果只用在畫面上（:func:`decorate`：球的說明寫「執行中」、沒在跑時「開它」那一項標亮），不影響執行。
- 這裡不執行任何東西、不碰網路。
- **內建工具組（kit，v0.4.0）用同一個讀法**：:func:`parse` 的 ``kit=True``（``config/kits/<組>.toml``，``kits.py`` 讀）。
  差別只在 id 與用法：一組的 id 是「``kit.<組>``」或「``kit.<組>.``」開頭（``kit.`` 是保留給內建的，所以那一段逐項過
  ``config`` 的同一個動作驗證器，不經過 ``from_dict`` 的保留字檢查），多一個 ``[kit]`` 表（預設收起、有後果、改名表、
  只送給哪些程式…，``kits.check_meta`` 驗）；選單裡可以直接放內建的動作（``media.*``）。擴充組＝**複製**進你的設定，
  工具組＝開著就每次從出貨的檔讀（docs/kits.md）。
"""

from __future__ import annotations

import logging
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import config as configmod
from . import paths
from .config import Config, ConfigError
from .gestures import registry
from .platform import keys as keymod

log = logging.getLogger(__name__)

PACK_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
RESERVED_IDS = frozenset({"import"})          # 端點的路徑用掉了（/api/settings/packs/import/…）
ENV_KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")  # KEY=VALUE 檔的 key
PACK_MAX = 64 * 1024         # 匯入的擴充組檔案最多多大
ENV_MAX = 16 * 1024          # 網頁送來的按鍵檔（只有對照表裡那幾行）最多多大
ENV_MAX_LINES = 500
MAX_ENV_KEYS = 32
MAX_TITLES = 8
FRAGMENT_SECTIONS = ("launcher", "actions")  # 一組只准帶這兩塊：不准改你的 [app]、[camera]、手勢綁定…
KIT_SECTION = "kit"                          # 內建工具組（kit=True）多一個 [kit]：給 kits.py 看的（docs/kits.md）
PACK_FIELDS = ("id", "name", "summary", "docs", "menu", "launch", "keys_file", "env_map", "detect",
               "suggested_bindings")
DETECT_FIELDS = ("window_titles", "running", "stopped")
MOD_ORDER = ("ctrl", "alt", "shift", "win")


class PackError(Exception):
    def __init__(self, problems: list[str], source: Path | None = None) -> None:
        self.problems = problems
        self.source = source
        where = source.name if source else "擴充組"
        super().__init__(f"{where}：" + "；".join(problems))


@dataclass(frozen=True)
class Pack:
    id: str
    name: str
    summary: str
    menu: str                               # 這組的球（menu 的 id）
    launch: str = ""                        # 開程式的那一項（沒在跑時標亮）；可以沒有
    docs: str = ""                          # 給人看的：說明在哪裡（網址或一句話）
    keys_file: str = ""                     # 給人看的：快速鍵寫在哪個檔（例如 ".env"）
    window_titles: tuple[str, ...] = ()     # 偵測：標題完全是其中一個的視窗
    running_text: str = ""
    stopped_text: str = ""
    env_map: dict[str, str] = field(default_factory=dict)    # 按鍵檔的 KEY → 動作 id
    suggested: dict[str, str] = field(default_factory=dict)  # 手勢（正式名稱）→ 動作 id；預設不綁
    fragment: dict[str, Any] = field(default_factory=dict)   # {"launcher": …, "actions": […]}：設定檔的一小段
    source: Path | None = None
    builtin: bool = False                   # config/packs 的（唯讀）；False＝你匯入的
    kit: dict[str, Any] | None = None       # 內建工具組（parse 的 kit=True）：驗過的 [kit]（kits.check_meta）；擴充組是 None
    parsed: dict[str, Any] = field(default_factory=dict)  # 驗過的動作（id → config.Action）；工具組用，擴充組也有

    @property
    def actions(self) -> list[dict]:
        return list(self.fragment.get("actions", []))

    def action_ids(self) -> list[str]:
        return [a["id"] for a in self.actions]

    @property
    def prefix(self) -> str:
        """這一組自己的 id 用什麼開頭：擴充組＝``<id>``，工具組＝``kit.<id>``。"""
        return ("kit." + self.id) if self.kit is not None else self.id

    def owns(self, action_id: str) -> bool:
        return action_id == self.prefix or action_id.startswith(self.prefix + ".")

    def installed(self, cfg: Config) -> bool:
        a = cfg.actions.get(self.menu)
        return a is not None and a.type == "menu"


# ---------------------------------------------------------------- 讀

def parse(text: str, source: Path | None = None, expect_id: str | None = None, builtin: bool = False,
          kit: bool = False) -> Pack:
    """一個擴充組的 TOML → :class:`Pack`；有問題一次列完（:class:`PackError`）。

    ``kit=True``：內建工具組（``config/kits/<組>.toml``）——同一個檔案格式、同一個讀法，id 用 ``kit.<組>`` 開頭、
    多一個 ``[kit]`` 表（``kits.check_meta``），選單裡可以直接放內建的動作（``media.*``）。"""
    if not isinstance(text, str) or not text.strip():
        raise PackError(["是空的"], source)
    if len(text.encode("utf-8")) > PACK_MAX:
        raise PackError([f"太大了（一組最多 {PACK_MAX // 1024} KB）"], source)
    try:
        data = tomllib.loads(text.lstrip("\ufeff"))
    except tomllib.TOMLDecodeError as exc:
        raise PackError([f"TOML 語法錯誤：{exc}"], source) from None
    problems: list[str] = []
    meta = data.get("pack")
    if not isinstance(meta, dict):
        raise PackError(["少了 [pack]（id、name、menu…）：這不是一個擴充組（一般的匯出檔請用「匯入／匯出」）"], source)
    for k in meta:
        if k not in PACK_FIELDS:
            problems.append(f"[pack] 不認得的欄位 {k!r}")
    pid = meta.get("id")
    if not isinstance(pid, str) or not PACK_ID_RE.match(pid) or pid in RESERVED_IDS:
        raise PackError([f"[pack].id 要是小寫英數字與 - _（最多 32 字，不能是 {'、'.join(sorted(RESERVED_IDS))}），"
                         f"現在是 {pid!r}"], source)
    if expect_id is not None and pid != expect_id:
        problems.append(f"[pack].id 要跟檔名一樣（{expect_id!r}），現在是 {pid!r}")
    allowed = {"pack", *FRAGMENT_SECTIONS} | ({KIT_SECTION} if kit else set())
    extra = sorted(set(data) - allowed)
    if extra:
        problems.append(f"一組只能帶 [launcher]{'、[kit]' if kit else ''} 與 [[actions]]，不能有：" + "、".join(extra))
    fragment = {k: data[k] for k in FRAGMENT_SECTIONS if k in data}
    prefix = ("kit." + pid) if kit else pid

    # 設定檔那一段：跟你的 actions.toml 過同一個驗證器（工具組：逐項過同一個動作驗證器，見 _kit_fragment）
    if kit:
        cfg, frag_problems = _kit_fragment(fragment, prefix)
        problems += frag_problems
    else:
        try:
            cfg = configmod.from_dict(fragment, source=source)
        except ConfigError as exc:
            problems += exc.problems
            cfg = None
    raw_actions = fragment.get("actions", [])
    ids = [a.get("id") for a in raw_actions if isinstance(a, dict)] if isinstance(raw_actions, list) else []
    for aid in ids:
        if isinstance(aid, str) and not (aid == prefix or aid.startswith(prefix + ".")):
            problems.append(f"[[actions]] id={aid!r}：一組裡的 id 要是 {prefix!r} 或 {prefix + '.'!r} 開頭（再加一次靠它認）")

    def text_field(tbl: dict, key: str, where: str, required: bool = False, limit: int = 200) -> str:
        v = tbl.get(key, "")
        if not isinstance(v, str) or (required and not v.strip()):
            problems.append(f"{where}.{key} 要是{'不是空的' if required else ''}字串")
            return ""
        if len(v) > limit:
            problems.append(f"{where}.{key} 太長（最多 {limit} 字）")
            return ""
        return v

    name = text_field(meta, "name", "[pack]", required=True, limit=40)
    summary = text_field(meta, "summary", "[pack]", limit=300)
    menu = text_field(meta, "menu", "[pack]", required=True)
    launch = text_field(meta, "launch", "[pack]")
    docs = text_field(meta, "docs", "[pack]", limit=300)
    keys_file = text_field(meta, "keys_file", "[pack]", limit=60)
    if cfg is not None:
        if menu and (menu not in cfg.actions or cfg.actions[menu].type != "menu"):
            problems.append(f"[pack].menu 要是這一組裡的一個選單（type = \"menu\"），現在是 {menu!r}")
        elif menu and menu not in cfg.launcher:
            problems.append(f"[launcher].items 要有這組的球 {menu!r}")
        if launch and (launch not in cfg.actions or cfg.actions[launch].type not in ("open", "command")):
            problems.append(f"[pack].launch 要是這一組裡 type = \"open\" 或 \"command\" 的一項，現在是 {launch!r}")

    detect = meta.get("detect", {})
    if not isinstance(detect, dict):
        problems.append("[pack.detect] 要是一個表格")
        detect = {}
    for k in detect:
        if k not in DETECT_FIELDS:
            problems.append(f"[pack.detect] 不認得的欄位 {k!r}")
    running = text_field(detect, "running", "[pack.detect]", limit=40)
    stopped = text_field(detect, "stopped", "[pack.detect]", limit=40)
    titles = detect.get("window_titles", [])
    if (not isinstance(titles, list) or len(titles) > MAX_TITLES
            or not all(isinstance(t, str) and t.strip() and len(t) <= 200 for t in titles)):
        problems.append(f"[pack.detect].window_titles 要是最多 {MAX_TITLES} 個不是空的字串")
        titles = []

    env_map = meta.get("env_map", {})
    if not isinstance(env_map, dict) or len(env_map) > MAX_ENV_KEYS:
        problems.append(f"[pack.env_map] 要是一個表格（最多 {MAX_ENV_KEYS} 個 key）")
        env_map = {}
    for key, aid in env_map.items():
        if not ENV_KEY_RE.match(key):
            problems.append(f"[pack.env_map] {key!r}：key 要是大寫英數字與 _（例如 \"PLAY_KEY\"）")
        elif cfg is not None and (not isinstance(aid, str) or aid not in cfg.actions or cfg.actions[aid].type != "hotkey"):
            problems.append(f"[pack.env_map].{key} 要指到這一組裡 type = \"hotkey\" 的一項，現在是 {aid!r}")

    suggested: dict[str, str] = {}
    sb = meta.get("suggested_bindings", {})
    if not isinstance(sb, dict):
        problems.append("[pack.suggested_bindings] 要是一個表格")
        sb = {}
    # 工具組：選單裡放的內建動作（media.*）也算這一組的（建議的手勢可以指到它）
    members = _members(cfg, prefix) if (kit and cfg is not None) else set()
    for g, aid in configmod.flatten_bindings(sb).items():
        why = registry.why_not(g)
        if why:
            problems.append(f"[pack.suggested_bindings].{g}：{why}")
        elif cfg is not None and not (isinstance(aid, str) and (
                (aid in cfg.actions and (kit or not cfg.actions[aid].builtin) and (not kit or aid in members)))):
            problems.append(f"[pack.suggested_bindings].{g} 要指到這一組裡的一項，現在是 {aid!r}")
        else:
            suggested[registry.canonical_key(g)] = aid

    kit_meta: dict[str, Any] | None = None
    if kit:
        from . import kits as kitmod  # 不在模組最上面：kits.py 只 import hooks，這裡才要它的規則

        raw_kit = data.get(KIT_SECTION, {})
        if not isinstance(raw_kit, dict):
            problems.append("[kit] 要是一個表格")
            raw_kit = {}
        if cfg is not None:
            kit_meta, meta_problems = kitmod.check_meta(pid, raw_kit, cfg.actions, members)
            problems += meta_problems

    if problems:
        raise PackError(problems, source)
    own = {aid: a for aid, a in cfg.actions.items() if aid == prefix or aid.startswith(prefix + ".")} if cfg else {}
    return Pack(
        id=pid, name=name, summary=summary, menu=menu, launch=launch, docs=docs, keys_file=keys_file,
        window_titles=tuple(titles), running_text=running or f"{name} 執行中",
        stopped_text=stopped or f"沒看到 {name} 的視窗",
        env_map=dict(env_map), suggested=suggested, fragment=fragment, source=source, builtin=builtin,
        kit=kit_meta, parsed=own,
    )


def _members(cfg: Any, prefix: str) -> set[str]:
    """工具組裡算「這一組的」：自己的 id，加上它的選單裡放的內建動作（``media.*``；別組的 ``kit.*`` 不算）。"""
    own = {aid for aid in cfg.actions if aid == prefix or aid.startswith(prefix + ".")}
    out = set(own)
    for aid in own:
        a = cfg.actions[aid]
        if a.type == "menu":
            out.update(i for i in a.items if not i.startswith("kit."))
    return out


def _kit_fragment(fragment: dict, prefix: str) -> tuple[Any, list[str]]:
    """工具組的 ``[launcher]``／``[[actions]]``：每一項過 ``config`` 的同一個動作驗證器（``_action``）。

    ``kit.`` 是保留給內建的前綴（你的設定檔不能用），所以這裡先把自己的 id 換成一個不保留的別名再驗、驗完換回來
    （錯誤訊息也換回來）。選單裡可以放：這一組自己的、內建的動作（``ui.*``、``media.*``…）、別組的 ``kit.*``
    （整份目錄讀完才知道有沒有：``kits.load_catalog`` 檢查）。回傳一個有 ``actions``（自己的＋內建的）、``launcher`` 的東西。"""
    from dataclasses import replace as _replace
    from types import SimpleNamespace

    p = configmod._P()
    alias = "kit-" + prefix[len("kit."):]  # kit.media → kit-media：ID_RE 認得、不是保留的前綴

    def unalias(text: str) -> str:
        return text.replace(f"'{alias}", f"'{prefix}")

    raw = fragment.get("actions", [])
    if not isinstance(raw, list):
        return None, ["要用 [[actions]] 寫成一串"]
    if len(raw) > configmod.MAX_ITEMS * 4:
        return None, [f"一組最多 {configmod.MAX_ITEMS * 4} 項"]
    own: dict[str, Any] = {}
    for i, tbl in enumerate(raw):
        aid = tbl.get("id") if isinstance(tbl, dict) else None
        if not isinstance(aid, str) or not (aid == prefix or aid.startswith(prefix + ".")):
            continue  # parse() 另外說「id 要是 … 開頭」
        a = configmod._action(i, {**tbl, "id": alias + aid[len(prefix):]}, p)
        if a is None:
            continue
        if aid in own:
            p.add(f"[[actions]] id={aid!r}", "id 重複了")
            continue
        own[aid] = _replace(a, id=aid)
    builtin = {k: v for k, v in configmod.BUILTIN_ACTIONS.items() if not k.startswith("kit.")}
    for a in own.values():
        if a.type != "menu":
            continue
        for item in a.items:
            if item.startswith("kit.") and not (item == prefix or item.startswith(prefix + ".")):
                continue  # 別組的：整份目錄讀完再查
            if item not in own and item not in builtin:
                p.add(f"[[actions]] id={a.id!r}.items", f"沒有 id 是 {item!r} 的動作")
    launcher_tbl = fragment.get("launcher", {})
    launcher: tuple[str, ...] = ()
    if not isinstance(launcher_tbl, dict):
        p.add("[launcher]", "要是一個表格")
    else:
        configmod._unknown(launcher_tbl, ("items",), "[launcher]", p)
        launcher = configmod._str_list(launcher_tbl, "items", "[launcher]", p)
        for item in launcher:
            if item not in own:
                p.add("[launcher].items", f"只能放這一組自己的球，現在有 {item!r}")
    return SimpleNamespace(actions={**own, **builtin}, launcher=launcher), [unalias(x) for x in p]


def _load_folder(folder: Path, builtin: bool) -> dict[str, Pack]:
    out: dict[str, Pack] = {}
    if not folder.is_dir():
        return out
    for f in sorted(folder.glob("*.toml")):
        if not PACK_ID_RE.match(f.stem):
            log.warning("擴充組 %s：檔名要是小寫英數字與 - _，跳過", f.name)
            continue
        try:
            out[f.stem] = parse(f.read_text(encoding="utf-8-sig"), source=f, expect_id=f.stem, builtin=builtin)
        except (OSError, UnicodeDecodeError) as exc:
            log.warning("擴充組 %s 讀不了：%s", f.name, exc)
        except PackError as exc:
            log.warning("擴充組 %s 有問題，跳過：%s", f.name, "；".join(exc.problems))
    return out


def load_all(builtin_dir: Path | None = None, user_dir: Path | None = None) -> dict[str, Pack]:
    """內建的（``config/packs``）＋你匯入的（你的設定旁邊的 ``packs/``），照檔名排序。
    壞掉的跳過、log 說一聲，不會讓 GestureToy 起不來；你匯入的跟內建的同名時用內建的。"""
    out = _load_folder(builtin_dir or paths.packs_dir(), builtin=True)
    for pid, pack in _load_folder(user_dir or paths.user_packs_dir(), builtin=False).items():
        if pid in out:
            log.warning("你匯入的擴充組 %s 跟內建的同名，用內建的", pid)
            continue
        out[pid] = pack
    return out


# ---------------------------------------------------------------- 你匯入的：存、拿掉（只在 user_packs_dir 裡）

def save_user(text: str, folder: Path | None = None, builtin_ids: set[str] | frozenset[str] = frozenset()) -> Pack:
    """匯入：驗過才存成 ``<folder>/<id>.toml``（UTF-8、原子寫入）。檔名只來自驗過的 id，跳不出那個資料夾。"""
    pack = parse(text)
    if pack.id in builtin_ids:
        raise PackError([f"跟內建的擴充組同名（{pack.id!r}）：改 [pack].id 與每一項的 id 再匯入"])
    folder = folder or paths.user_packs_dir()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{pack.id}.toml"
    tmp = target.with_suffix(".tmp")
    tmp.write_text(text.lstrip("\ufeff"), encoding="utf-8", newline="\n")
    os.replace(tmp, target)
    return parse(target.read_text(encoding="utf-8"), source=target, expect_id=pack.id)


def forget_user(pack_id: str, folder: Path | None = None) -> bool:
    """從清單拿掉你匯入的那一組（刪 ``<folder>/<id>.toml``）；已經加進設定的球與項目不動。"""
    if not isinstance(pack_id, str) or not PACK_ID_RE.match(pack_id):
        return False
    target = (folder or paths.user_packs_dir()) / f"{pack_id}.toml"
    if not target.is_file():
        return False
    target.unlink()
    return True


# ---------------------------------------------------------------- 讀按鍵檔（KEY=VALUE；只讀對照表裡的 key）

def hotkey_from_text(text: str) -> tuple[str, ...]:
    """``Ctrl+Alt+S`` → ``("ctrl", "alt", "s")``：用 ``+`` 連接、大小寫不拘，修飾鍵照 ctrl alt shift win 排好。

    主鍵寫了好幾個的話只算最後一個（全域快速鍵只能有一個主鍵）。"""
    parts = [p.strip() for p in text.split("+") if p.strip()]
    if not parts:
        raise ValueError("是空的")
    mods: set[str] = set()
    main = ""
    for p in parts:
        k = keymod.lookup(p)
        if k is None:
            raise ValueError(f"不認得的按鍵 {p!r}")
        if k.name in keymod.MODIFIERS:
            mods.add(k.name)
        else:
            main = k.name
    if not main:
        raise ValueError("只有修飾鍵（Ctrl／Alt／Shift／Win），還要一個主鍵")
    return tuple(m for m in MOD_ORDER if m in mods) + (main,)


@dataclass
class KeysResult:
    keys: dict[str, tuple[str, ...]] = field(default_factory=dict)  # 動作 id → 按鍵
    read: list[str] = field(default_factory=list)       # 讀到、換好的 key
    missing: list[str] = field(default_factory=list)    # 對照表裡有、檔案裡沒有的 key（那一項不動）
    empty: list[str] = field(default_factory=list)      # 寫了但是空的（那個程式通常就不註冊它）
    problems: list[str] = field(default_factory=list)   # 寫了但看不懂

    def public(self) -> dict[str, Any]:
        return {"read": self.read, "missing": self.missing, "empty": self.empty, "problems": self.problems,
                "keys": {k: list(v) for k, v in self.keys.items()}}


def read_keys(pack: Pack, text: str) -> KeysResult:
    """``KEY=VALUE`` 的文字 → 這一組每一項的按鍵。**只看 ``[pack.env_map]`` 裡寫的 key**：其他行一個字都不讀。

    寫法：``KEY=VALUE``、前後空白去掉、值外面的引號去掉、``#`` 開頭的行是註解、同一個 key 寫了兩次算後面那一個。"""
    out = KeysResult()
    if not isinstance(text, str) or not pack.env_map:
        return out
    values: dict[str, str] = {}
    for raw in text.splitlines()[:ENV_MAX_LINES]:
        line = raw.strip()
        key, eq, value = line.partition("=")
        key = key.strip()
        if not eq or key not in pack.env_map:  # 不在對照表裡（含註解、空行）：不看
            continue
        values[key] = value.strip().strip('"').strip("'")
    for key, aid in pack.env_map.items():
        if key not in values:
            out.missing.append(key)
            continue
        value = values[key]
        if not value:
            out.empty.append(key)
            continue
        try:
            out.keys[aid] = hotkey_from_text(value)
        except ValueError as exc:
            out.problems.append(f"{key}={value[:40]}：{exc}")
        else:
            out.read.append(key)
    return out


def own_hotkeys(cfg: Config) -> dict[str, tuple[str, ...]]:
    """GestureToy 自己註冊成全域快捷鍵的組合（另一個程式用同一組會撞到：誰先註冊誰拿到）。

    全域快捷鍵只有一張表：``[hotkeys]``（``controls.effective``；舊的 ``[app] summon_hotkey``、``[air_mouse] hotkey``
    是它的兩格）。回傳「給人看的名字 → 按鍵」，沒設的格不算。"""
    from . import controls  # config import controls：用到才拿

    out = {}
    for target, keys in controls.effective(cfg).items():
        if not keys:
            continue
        what = f"「{controls.target_label(cfg, target)}」（{controls.source_of(cfg, target)}）"
        if target == "lab.air_mouse" and not cfg.air_mouse.enabled:
            what += "；空中滑鼠現在關著，打開時才會撞到"
        out[what] = tuple(keys)
    return out


def conflicts(pack: Pack, cfg: Config) -> list[str]:
    """這一組的快捷鍵（你設定裡的那一份；還沒加的看這一組預設的）跟 GestureToy 自己的全域快捷鍵一樣的：
    兩個程式只有一個註冊得到，送出去也可能按到 GestureToy 自己。"""
    out = []
    own = own_hotkeys(cfg)
    for a in pack.actions:
        mine = cfg.actions.get(a["id"])
        kind = mine.type if mine else a.get("type")
        if kind != "hotkey":
            continue
        keys = tuple(mine.keys) if mine else tuple(keymod.canonical(k) for k in a.get("keys", []))
        label = mine.label if mine else a.get("label", a["id"])
        for what, own_keys in own.items():
            if set(keys) == set(own_keys):
                shown = "+".join(keymod.display(k) for k in keys)
                out.append(f"「{label}」的 {shown} 跟 GestureToy 的全域快捷鍵{what}一樣：兩個程式只有一個拿得到，"
                           "送出去也可能按到 GestureToy 自己。改掉其中一邊（那個程式的設定改了，再讀一次它的按鍵檔）")
    return out


# ---------------------------------------------------------------- 偵測、畫面

def status_of(packs: dict[str, Pack], cfg: Config, platform) -> dict[str, bool | None]:
    """加進你設定裡的每一組：那個程式開著嗎（True／False；平台不支援＝None）。只問視窗標題。"""
    out: dict[str, bool | None] = {}
    for pid, pack in packs.items():
        if not pack.window_titles or not pack.installed(cfg):
            continue
        try:
            out[pid] = platform.has_window(pack.window_titles)
        except Exception:  # noqa: BLE001 — 偵測壞掉只是畫面少一行字
            log.exception("擴充組 %s 偵測失敗", pid)
            out[pid] = None
    return out


def decorate(public: dict[str, Any], packs: dict[str, Pack], status: dict[str, bool | None]) -> dict[str, Any]:
    """給網頁的設定（``Config.public()``）加上偵測的結果：那顆球的說明寫「執行中」／「沒看到視窗」，
    沒在跑時「開它」那一項帶 ``attention``（畫面標亮）。只改給畫面的這一份，設定本身不動。"""
    acts = public.get("actions", {})
    for pid, running in status.items():
        pack = packs.get(pid)
        if pack is None or running is None or pack.menu not in acts:
            continue
        text = pack.running_text if running else pack.stopped_text
        menu = dict(acts[pack.menu])
        menu["hint"] = text + (" · " + menu["hint"] if menu.get("hint") else "")
        menu["pack"] = {"id": pid, "running": running, "text": text}
        acts[pack.menu] = menu
        if not running and pack.launch in acts:
            acts[pack.launch] = {**acts[pack.launch], "attention": True}
    return public


def describe(pack: Pack, cfg: Config, running: bool | None = None) -> dict[str, Any]:
    """設定畫面上的一組：有什麼、你加了沒、少了哪幾項、現在的按鍵、建議的手勢能不能綁、撞到的快捷鍵。"""
    items = []
    for a in pack.actions:
        mine = cfg.actions.get(a["id"])
        items.append({
            "id": a["id"], "type": a.get("type", ""), "label": (mine.label if mine else a.get("label", "")),
            "icon": a.get("icon", ""), "color": a.get("color", ""),
            "have": mine is not None,
            "keys": [keymod.display(k) for k in (mine.keys if mine else a.get("keys", []))]
            if a.get("type") == "hotkey" else [],
            "path": (mine.path if mine else a.get("path", "")) if a.get("type") == "open" else "",
            "env": next((k for k, v in pack.env_map.items() if v == a["id"]), ""),
        })
    labels = {i["id"]: i["label"] for i in items}
    suggested = []
    for g, aid in pack.suggested.items():
        info = registry.get(g)
        bound = cfg.bindings.get(g)
        suggested.append({"gesture": g, "name": info.label if info else g, "action": aid,
                          "label": labels.get(aid, aid),
                          "bound": bound or "", "bound_label": cfg.actions[bound].label if bound in cfg.actions else "",
                          "can_bind": aid in cfg.actions and bound is None})
    return {
        "id": pack.id, "name": pack.name, "summary": pack.summary, "docs": pack.docs, "keys_file": pack.keys_file,
        "builtin": pack.builtin, "menu": pack.menu, "launch": pack.launch, "installed": pack.installed(cfg),
        "missing": [i["id"] for i in items if not i["have"]],
        "running": running, "detects": bool(pack.window_titles),
        "items": items, "env_keys": sorted(pack.env_map), "suggested": suggested,
        "conflicts": conflicts(pack, cfg),
    }


def listing(packs: dict[str, Pack], cfg: Config, status: dict[str, bool | None]) -> list[dict[str, Any]]:
    """設定畫面「擴充組」那一頁：內建的在前、你匯入的在後。"""
    return [describe(p, cfg, status.get(pid)) for pid, p in packs.items()]
