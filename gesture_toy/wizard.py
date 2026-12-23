"""新增一個工具的精靈（**P8**）：「＋ 新增」→ 做什麼 → 名字 → 推薦的手勢 → 試一次（≤ 30 秒、≤ 4 步）。

設計：docs/plans/v040-experience.md 第 2 節（四個畫面、入口、邊界情況）、settings-redesign.md 第 9 節（把一個快捷鍵變成手勢）。
約定：docs/plans/v040-contract.md「P8」。畫面在 ``web/wizard.js``（＋``wizard.css``）。

這支只有**算**、沒有寫設定檔的路：精靈存檔照舊走核心的 ``POST /api/settings/apply``（一批 ops、同一個驗證器、要版本、先備份），
存之前問 P10 的 ``POST /api/controls/check``（衝突的規則只在 ``controls.py``）。推薦哪幾個手勢是 ``registry.recommend``（純函式）。

- :data:`TEMPLATES`：常用的快捷鍵（複製、貼上、復原、播放／暫停、Alt+Tab、截圖、麥克風靜音…）。按鍵一樣的動作已經有了
  （你的、內建工具組的）就**用那一個**，不建第二個（2.3、9.3）。
- :func:`find_same`：網址、檔案、按鍵、指令跟哪一個已經有的動作一樣。
- :func:`new_id`、:func:`suggest_label`：新動作的 id 與名字（網址取網域、檔案取檔名、快捷鍵取「複製（Ctrl+C）」）。
- :func:`builtins`：「內建的工具」：每一組內建工具組的每一項（**沒開的組也算**：P5 說每一項隨時都能綁）、媒體。
- :class:`WizardExt`：四條唯讀（或只記次數）的路由（``ROUTES``），``usage.json`` 的 ``gestures``（試一次成了幾次）。

模組層只 import 標準庫與套件裡的純 Python；fastapi 在用到的地方才 import。
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from typing import Any, Iterable

from .gestures import registry
from .hooks import Extension
from .platform import keys as keymod

log = logging.getLogger(__name__)

TYPES = ("url", "open", "command", "hotkey")   # 精靈新建的四種（選單、子選單走設定畫面的完整表單）
HANDS = ("any", "left", "right")
MAX_LABEL = 40
ID_MAX = 64
_ID_OK = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")   # 跟 config.ID_RE 一樣（這支不 import config 的私有東西）
_SLUG = re.compile(r"[^a-z0-9]+")
RUNNABLE = (".exe", ".bat", ".cmd", ".ps1", ".com", ".msi", ".vbs", ".lnk", ".scr")  # 會執行一個程式：多一行黃字（2.3）

# 常用的（2.2 第 1 步的「常用的」、settings-redesign 9.2 ① 的範本）。keys＝送什麼鍵；action＝直接用這個內建動作；
# variants＝同一件事、各家軟體不同的鍵（麥克風靜音）；quick＝第 1 步那一列就看得到。
TEMPLATES: tuple[dict[str, Any], ...] = (
    {"id": "copy", "label": "複製", "keys": ("ctrl", "c"), "icon": "stack", "group": "編輯", "quick": True},
    {"id": "paste", "label": "貼上", "keys": ("ctrl", "v"), "icon": "download", "group": "編輯", "quick": True},
    {"id": "undo", "label": "復原", "keys": ("ctrl", "z"), "icon": "back", "group": "編輯", "quick": True},
    {"id": "redo", "label": "重做", "keys": ("ctrl", "y"), "icon": "refresh", "group": "編輯"},
    {"id": "cut", "label": "剪下", "keys": ("ctrl", "x"), "icon": "scissors", "group": "編輯"},
    {"id": "select_all", "label": "全選", "keys": ("ctrl", "a"), "icon": "grid", "group": "編輯"},
    {"id": "save", "label": "存檔", "keys": ("ctrl", "s"), "icon": "download", "group": "編輯"},
    {"id": "find", "label": "尋找", "keys": ("ctrl", "f"), "icon": "search", "group": "編輯"},
    {"id": "play_pause", "label": "播放／暫停", "action": "media.play_pause", "keys": ("playpause",), "icon": "play-pause",
     "group": "媒體", "quick": True},
    {"id": "next_track", "label": "下一首", "action": "media.next", "keys": ("nexttrack",), "icon": "next", "group": "媒體"},
    {"id": "prev_track", "label": "上一首", "action": "media.prev", "keys": ("prevtrack",), "icon": "prev", "group": "媒體"},
    {"id": "mute", "label": "靜音", "keys": ("mute",), "icon": "mute", "group": "媒體"},
    {"id": "alt_tab", "label": "切換視窗", "keys": ("alt", "tab"), "icon": "desktop", "group": "視窗", "quick": True},
    {"id": "task_view", "label": "所有視窗", "keys": ("win", "tab"), "icon": "grid", "group": "視窗"},
    {"id": "show_desktop", "label": "顯示桌面", "keys": ("win", "d"), "icon": "desktop", "group": "視窗"},
    {"id": "screenshot", "label": "截圖", "keys": ("win", "shift", "s"), "icon": "camera", "group": "截圖", "quick": True},
    {"id": "mic_mute", "label": "麥克風靜音", "icon": "mic", "group": "會議", "quick": True,
     "action": ("sound.mic_mute", "sound.mic_toggle", "sound.mic"),
     "variants": (("Windows 11 通話", ("win", "alt", "k")), ("Teams", ("ctrl", "shift", "m")),
                  ("Google Meet", ("ctrl", "d")), ("Zoom", ("alt", "a")), ("Discord", ("ctrl", "shift", "m")))},
    {"id": "next_slide", "label": "下一張", "keys": ("right",), "icon": "arrow-right", "group": "簡報", "quick": True},
    {"id": "prev_slide", "label": "上一張", "keys": ("left",), "icon": "arrow-left", "group": "簡報"},
    {"id": "new_tab", "label": "新分頁", "keys": ("ctrl", "t"), "icon": "plus", "group": "瀏覽器"},
    {"id": "close_tab", "label": "關分頁", "keys": ("ctrl", "w"), "icon": "x", "group": "瀏覽器"},
    {"id": "refresh", "label": "重新整理", "keys": ("f5",), "icon": "refresh", "group": "瀏覽器"},
    {"id": "back", "label": "上一頁", "keys": ("alt", "left"), "icon": "back", "group": "瀏覽器"},
)


# ================================================================ 純函式（測試直接叫）

def _keyset(keys: Iterable[str]) -> frozenset:
    return frozenset(keymod.canonical(k) if keymod.lookup(k) else k for k in keys)


def shown(keys: Iterable[str]) -> str:
    from . import controls

    return controls.shown(keys)


def _norm_url(url: str) -> str:
    u = url.strip()
    m = re.match(r"^([a-zA-Z][a-zA-Z0-9+.-]*)://([^/?#]*)(.*)$", u)
    if not m:
        return u.rstrip("/")
    rest = m.group(3).rstrip("/")
    return f"{m.group(1).lower()}://{m.group(2).lower()}{rest}"


def _norm_path(path: str) -> str:
    return path.strip().strip('"').replace("\\", "/").rstrip("/").lower()


def find_same(draft: dict, cfg: Any) -> Any:
    """跟草稿做同一件事、已經有的動作（``config.Action``）；沒有＝None。

    按鍵一樣（不管順序、別名）、網址一樣（大小寫、最後的 / 不算）、路徑一樣（\\ 和 /、大小寫不算）、指令一樣。
    你自己的先，內建的（內建工具組、媒體）後；``ui.*`` 不算（那是 GestureToy 自己的操作）。"""
    t = draft.get("type")
    mine, built = [], []
    for a in cfg.actions.values():
        if a.type == "ui" or a.type != t:
            continue
        (built if a.builtin else mine).append(a)
    for a in mine + built:
        if t == "hotkey" and draft.get("keys") and _keyset(a.keys) == _keyset(draft["keys"]):
            return a
        if t == "url" and draft.get("url") and _norm_url(a.url) == _norm_url(str(draft["url"])) \
                and (a.browser, a.profile, a.private) == (draft.get("browser", "default"), draft.get("profile", ""),
                                                          bool(draft.get("private", False))):
            return a
        if t == "open" and draft.get("path") and _norm_path(a.path) == _norm_path(str(draft["path"])):
            return a
        if t == "command" and draft.get("argv") and list(a.argv) == [str(x) for x in draft["argv"]]:
            return a
    return None


def _host(url: str) -> str:
    m = re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://(?:[^@/]*@)?([^/:?#]+)", url.strip())
    host = m.group(1).lower() if m else ""
    return host[4:] if host.startswith("www.") else host


def _basename(path: str) -> str:
    p = path.strip().strip('"').replace("\\", "/").rstrip("/")
    return p.rsplit("/", 1)[-1] if p else ""


def suggest_label(draft: dict, template: dict | None = None) -> str:
    """新動作的名字（2.2 第 2 步）：網址取網域、檔案取檔名（程式、捷徑去掉副檔名）、快捷鍵取「複製（Ctrl+C）」、指令取前兩格。"""
    t = draft.get("type")
    if t == "url":
        label = _host(str(draft.get("url", ""))) or "網站"
    elif t == "open":
        name = _basename(str(draft.get("path", "")))
        low = name.lower()
        if low.endswith((".exe", ".lnk", ".bat", ".cmd", ".url")):
            name = name.rsplit(".", 1)[0]
        label = name or "檔案"
    elif t == "hotkey":
        keys = [str(k) for k in draft.get("keys", ()) if keymod.lookup(str(k))]
        what = (template or {}).get("label") or "快捷鍵"
        label = f"{what}（{shown(keys)}）" if keys else what
    elif t == "command":
        argv = [str(x) for x in draft.get("argv", ()) if str(x).strip()]
        label = " ".join([_basename(argv[0])] + argv[1:2]) if argv else "指令"
    else:
        label = str(draft.get("label", "")) or "新的工具"
    return label[:MAX_LABEL]


def _slug(text: str) -> str:
    return _SLUG.sub("-", text.lower()).strip("-")


def new_id(draft: dict, taken: Iterable[str], template: dict | None = None) -> str:
    """新動作的 id：``key-ctrl-c``、``web-example-com``、``open-report-docx``、``cmd-git-status``；撞到就加 ``-2``、``-3``。
    一定符合設定檔的 id 規則（小寫英數字與 ``- _ .``、最多 64 字）、不用保留的前綴（``ui.``、``media.``、``kit.``…）。"""
    t = draft.get("type")
    if t == "hotkey":
        base = "key-" + (_slug((template or {}).get("id", "")) or _slug("-".join(str(k) for k in draft.get("keys", ()))))
    elif t == "url":
        base = "web-" + _slug(_host(str(draft.get("url", ""))))
    elif t == "open":
        base = "open-" + _slug(_basename(str(draft.get("path", ""))))
    elif t == "command":
        argv = [str(x) for x in draft.get("argv", ())]
        base = "cmd-" + _slug(" ".join([_basename(argv[0])] + argv[1:2]) if argv else "")
    else:
        base = "my-" + _slug(str(draft.get("label", "")))
    base = base.strip("-")
    if base.count("-") == 0 or len(base) < 4 or base.endswith("-"):  # 只剩前綴（中文的檔名、空的）
        base = (base + "-tool") if base else "my-tool"
    base = base[:ID_MAX - 4].rstrip("-.")
    taken = set(taken)
    cand, n = base, 1
    while cand in taken or not _ID_OK.match(cand) or cand.startswith(("ui.", "media.", "kit.", "sound.", "mouse.")):
        n += 1
        cand = f"{base}-{n}"
        if n > 999:
            raise ValueError("找不到沒用過的 id")
    return cand


def runnable_note(path: str) -> str:
    """拖進來、選到的是會執行的檔案（2.3）：多一行黃字。"""
    if path.strip().strip('"').lower().endswith(RUNNABLE):
        return "這會執行一個程式（跟雙擊一樣），確定是你信任的"
    return ""


def hotkey_draft(keys: Iterable[str]) -> dict:
    """一組按鍵的草稿（還沒存的快捷鍵動作）。"""
    return dict(type="hotkey", keys=list(keys))


def templates(cfg: Any) -> list[dict]:
    """:data:`TEMPLATES` 照現在的設定：``use``＝直接用這個已經有的動作（內建的、你的，按鍵一樣的）；沒有就是新建一個快捷鍵。"""
    out = []
    for t in TEMPLATES:
        d: dict[str, Any] = {"id": t["id"], "label": t["label"], "icon": t["icon"], "group": t["group"],
                             "quick": bool(t.get("quick")), "use": "", "use_label": "", "keys": list(t.get("keys", ()))}
        prefer = t.get("action")
        for aid in ((prefer,) if isinstance(prefer, str) else tuple(prefer or ())):
            if aid in cfg.actions:
                d["use"], d["use_label"] = aid, cfg.actions[aid].label
                break
        if not d["use"] and t.get("keys"):
            same = find_same(hotkey_draft(t["keys"]), cfg)
            if same is not None:
                d["use"], d["use_label"] = same.id, same.label
        if t.get("variants"):
            d["variants"] = []
            for name, keys in t["variants"]:
                v = {"label": name, "keys": list(keys), "shown": shown(keys), "use": ""}
                same = find_same(hotkey_draft(keys), cfg)
                if same is not None:
                    v["use"] = same.id
                d["variants"].append(v)
        if d["keys"]:
            d["shown"] = shown(d["keys"])
        if not d["use"] and not d["keys"] and not d.get("variants"):
            continue
        d["careful"] = registry.careful_reason(d["use"] or hotkey_draft(d["keys"]), cfg) if (d["use"] or d["keys"]) else ""
        out.append(d)
    return out


def builtins(cfg: Any) -> list[dict]:
    """「內建的工具」：每一組內建工具組（沒開的也列，P5：項目隨時都能綁）的每一項＋組外的媒體動作。直接給手勢，不建新動作。"""
    from . import kits as kitsmod

    out = []
    seen: set[str] = set()
    try:
        desc = kitsmod.describe(cfg)["kits"]
    except Exception:  # noqa: BLE001 — 工具組讀不到不能讓精靈打不開
        log.exception("讀不到內建工具組")
        desc = []
    for k in desc:
        items = []
        for it in k["items"]:
            if it["type"] in ("menu", "ui") or it["id"] in seen:
                continue
            seen.add(it["id"])
            items.append({"id": it["id"], "label": it["label"], "icon": it["icon"], "hint": it["hint"],
                          "detail": it["detail"], "type": it["type"], "danger": bool(it["danger"])})
        if items:
            out.append({"kit": k["id"], "name": k["name"], "icon": k["icon"], "color": k["color"],
                        "enabled": bool(k["enabled"]), "items": items})
    rest = [a for a in cfg.actions.values() if a.type == "media" and a.id not in seen]
    if rest:
        out.append({"kit": "", "name": "媒體（其他）", "icon": "music", "color": "", "enabled": True,
                    "items": [{"id": a.id, "label": a.label, "icon": a.icon, "hint": a.hint, "detail": a.detail(),
                               "type": a.type, "danger": False} for a in rest]})
    return out


def _clean_draft(raw: Any) -> dict:
    """網頁送來的草稿：只留認得的欄位、型別對的（這裡只拿來**算**：比對、取名、推薦；真的存檔照舊過 config 的驗證器）。"""
    if not isinstance(raw, dict):
        raise ValueError("action 要是一個物件或動作 id")
    t = raw.get("type")
    if t not in TYPES:
        raise ValueError(f"type 只能是 {' | '.join(TYPES)}")
    d: dict[str, Any] = {"type": t}
    for k in ("label", "url", "path", "browser", "profile", "id", "template"):
        v = raw.get(k)
        if isinstance(v, str) and len(v) <= 2000:
            d[k] = v
    if isinstance(raw.get("private"), bool):
        d["private"] = raw["private"]
    for k, limit in (("keys", 6), ("argv", 64)):
        v = raw.get(k)
        if isinstance(v, list) and len(v) <= limit and all(isinstance(x, str) and len(x) <= 2000 for x in v):
            d[k] = [x.strip().lower() for x in v] if k == "keys" else list(v)
    return d


def _template(tid: Any) -> dict | None:
    return next((t for t in TEMPLATES if t["id"] == tid), None)


def plan(raw: Any, cfg: Any, hand: Any = None, catalog: dict | None = None, stats: dict | None = None) -> dict:
    """``POST /api/wizard/plan``：一個草稿（或已經有的動作 id）→ 名字、id、一樣的動作、要不要小心、推薦的手勢。只算。"""
    from . import kits as kitsmod
    from .config import Action

    hand = hand if hand in ("left", "right") else None
    if isinstance(raw, str):
        a = cfg.actions.get(raw)
        if a is None:
            raise LookupError(f"沒有 {raw!r} 這個動作")
        rec = registry.recommend(a.id, cfg, hand, catalog=catalog, stats=stats)
        return {"existing": True, "id": a.id, "label": a.label, "type": a.type, "same": None,
                "after_run": kitsmod.after_run(a, cfg), **rec}
    draft = _clean_draft(raw)
    tpl = _template(draft.get("template"))
    same = find_same(draft, cfg)
    label = (draft.get("label") or "").strip()[:MAX_LABEL] or suggest_label(draft, tpl)
    aid = new_id(draft, set(cfg.actions), tpl)
    probe = Action(id=aid, type=draft["type"], label=label, keys=tuple(draft.get("keys", ())),
                   argv=tuple(draft.get("argv", ())), url=draft.get("url", ""), path=draft.get("path", ""))
    rec = registry.recommend({**draft, "label": label}, cfg, hand, catalog=catalog, stats=stats)
    out = {"existing": False, "id": aid, "label": label, "type": draft["type"], "after_run": kitsmod.after_run(probe, cfg),
           "same": ({"id": same.id, "label": same.label, "builtin": same.builtin} if same is not None else None),
           "note": runnable_note(draft.get("path", "")) if draft["type"] == "open" else "", **rec}
    return out


# ================================================================ 試一次：成了幾次（usage.json 的 gestures；只記 id 與次數）

_usage_lock = threading.Lock()


def read_stats(path: Any) -> dict[str, dict[str, int]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    g = data.get("gestures") if isinstance(data, dict) else None
    if not isinstance(g, dict):
        return {}
    out = {}
    for k, v in g.items():
        if isinstance(k, str) and isinstance(v, dict):
            out[k] = {"seen": int(v.get("seen", 0) or 0), "ok": int(v.get("ok", 0) or 0)}
    return out


def record_try(path: Any, gesture: str, ok: bool) -> dict[str, int]:
    """``usage.json`` 的 ``gestures.<手勢>``：試了一次（``seen`` +1）、成了（``ok`` +1）。別的 key 原樣留著（使用次數是 P5、P11 的）。
    先寫 ``.tmp`` 再 ``os.replace``（不會寫到一半）。"""
    with _usage_lock:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                data = {}
        except (OSError, ValueError):
            data = {}
        g = data.get("gestures")
        if not isinstance(g, dict):
            g = data["gestures"] = {}
        cur = g.get(gesture) if isinstance(g.get(gesture), dict) else {}
        cur = {"seen": int(cur.get("seen", 0) or 0) + 1, "ok": int(cur.get("ok", 0) or 0) + (1 if ok else 0)}
        g[gesture] = cur
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)
        return cur


# ================================================================ 接進 runtime

class WizardExt(Extension):
    """精靈的資料：第 1 步要的（範本、內建的工具、設定檔能不能寫）、第 3 步的推薦、「加我剛剛在用的程式」、試一次的次數。"""

    ROUTES = (
        (("GET",), "/start", "只讀：常用的範本、內建工具組的每一項、設定檔能不能寫（從設定檔與出貨的工具組算；不寫檔、不執行）"),
        (("POST",), "/plan", "只算不寫：一個草稿（網址、路徑、按鍵、指令，或已經有的動作 id）→ 名字、id、一樣的動作、推薦的手勢；"
                             "草稿不執行、不寫檔、不開任何東西"),
        (("GET",), "/foreground", "只讀：叫出啟動器之前最前面的那個程式的路徑與名字（「加我剛剛在用的程式」）；不收參數、不記錄、"
                                  "不寫檔、不進 log、不執行它"),
        (("POST",), "/tried", "只記數字：試一次的手勢 id（過手勢名稱的白名單）成了沒有 → usage.json 的次數；不收路徑、不執行"),
    )

    def __init__(self, rt: Any) -> None:
        super().__init__(rt)

    # ---- 小工具
    def _catalog(self) -> dict[str, dict]:
        return {e["id"]: e for e in self.rt.gestures_public()["gestures"]}

    def _usage_path(self) -> Any:
        from . import paths

        return paths.usage_file()

    def _usage_on(self) -> bool:
        priv = getattr(self.rt.config, "privacy", None)
        return bool(getattr(priv, "usage", True))

    def stats(self) -> dict:
        return read_stats(self._usage_path()) if self._usage_on() else {}

    # ---- 路由的本體（測試直接叫）
    def start_info(self) -> dict[str, Any]:
        cfg = self.rt.config
        store = getattr(self.rt, "store", None)
        if store is None:
            ok, why = False, "這次啟動沒有設定檔可以改"
        else:
            ok, why = store.writable()
        return {"writable": ok, "reason": why, "templates": templates(cfg), "builtins": builtins(cfg),
                "foreground": self.rt.platform.supports_windows or bool(getattr(self.rt.platform, "dry_run", False)),
                "prep_hold": registry.PREP_HOLD}

    def plan(self, body: Any) -> dict[str, Any]:
        if not isinstance(body, dict):
            raise ValueError("body 要是一個物件")
        unknown = set(body) - {"action", "hand"}
        if unknown:
            raise ValueError(f"unknown fields: {sorted(unknown)}")
        return plan(body.get("action"), self.rt.config, body.get("hand"), self._catalog(), self.stats())

    def foreground(self) -> dict[str, Any]:
        """「加我剛剛在用的程式」：P3 記的（叫出啟動器之前那一個），沒有就問平台現在最前面的（不是我們自己的）。
        **只回路徑與執行檔名**（不回視窗標題：那是你在看的文件名字），不記錄、不寫檔、不進 log。"""
        from .runtime import WINDOW_TITLE

        fg = None
        if "system" in self.rt.ext:
            try:
                fg = self.rt.ext["system"].foreground()
            except Exception:  # noqa: BLE001
                fg = None
        if fg is None:
            try:
                fg = self.rt.platform.last_foreground()
            except Exception:  # noqa: BLE001
                fg = None
            title = getattr(fg, "title", "") or ""
            if fg is not None and (title == WINDOW_TITLE or title.startswith(WINDOW_TITLE + " - ")):
                fg = None
        path = getattr(fg, "path", "") or ""
        if fg is None or not path:
            return {"ok": False, "message": "讀不到這個程式（系統管理員的視窗、商店的 app 讀不到），改用「選一個程式」"}
        name = _basename(path)
        if name.lower().endswith(".exe"):
            name = name[:-4]
        return {"ok": True, "path": path, "name": name[:MAX_LABEL] or "程式", "note": runnable_note(path)}

    def tried(self, body: Any) -> dict[str, Any]:
        if not isinstance(body, dict) or set(body) - {"gesture", "ok"}:
            raise ValueError('body 要是 {"gesture": "…", "ok": true|false}')
        g, ok = body.get("gesture"), body.get("ok")
        if not isinstance(g, str) or not isinstance(ok, bool) or registry.split(g)[0] is not None \
                or not registry.valid_binding_key(g):
            raise ValueError("gesture 要是能綁的手勢名稱（不含 left./right.）、ok 要是 true／false")
        g = registry.canonical(g)
        if not self._usage_on():
            return {"recorded": False, "why": "[privacy] usage = false：不記次數"}
        return {"recorded": True, **record_try(self._usage_path(), g, ok)}

    def routes(self, router: Any, kit: Any) -> None:
        from fastapi import Request

        async def start_route() -> dict:
            return await kit.threadpool(self.start_info)

        async def plan_route(request: Request) -> Any:
            body = await kit.json(request)
            try:
                return await kit.threadpool(self.plan, body)
            except LookupError as exc:
                raise kit.HTTPException(status_code=404, detail=str(exc)) from None
            except ValueError as exc:
                raise kit.HTTPException(status_code=422, detail=str(exc)) from None

        async def foreground_route() -> dict:
            return await kit.threadpool(self.foreground)

        async def tried_route(request: Request) -> Any:
            body = await kit.json(request)
            try:
                return await kit.threadpool(self.tried, body)
            except ValueError as exc:
                raise kit.HTTPException(status_code=422, detail=str(exc)) from None

        # 這支有 from __future__ import annotations：註記是字串，FastAPI 要真的 Request 型別才知道要把請求給它
        for fn in (plan_route, tried_route):
            fn.__annotations__.update(request=Request, **{"return": dict})
        start_route.__annotations__["return"] = foreground_route.__annotations__["return"] = dict
        router.get("/start")(start_route)
        router.post("/plan")(plan_route)
        router.get("/foreground")(foreground_route)
        router.post("/tried")(tried_route)


def make(rt: Any) -> Extension:
    return WizardExt(rt)
