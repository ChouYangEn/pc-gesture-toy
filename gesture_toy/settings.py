"""設定畫面的寫入：把網頁上的修改寫回你的 ``actions.toml``。

- **同一個驗證器**：每一次寫入都先把改完的整份文字交給 ``config.parse``（讀檔用的那一個），
  有任何問題就整批不寫、把問題列表回給網頁。寫進去的東西跟你手寫的一樣受檢查。
- **保留你的註解與排版**：用 tomlkit 改「那一張表、那一個欄位」，不是整份重寫。
- **原子寫入**：先寫 ``.tmp`` 再 ``os.replace``，UTF-8。
- **每次寫之前先備份**：``backups/actions-<時間>.toml``，留最近 ``MAX_BACKUPS`` 份，可以一鍵還原。
- **樂觀鎖**：網頁帶著它讀到的版本（``rev``＝檔案內容的 SHA-256）；你同時用記事本改了檔案的話，
  版本對不上就回 409，請網頁重新讀，不會蓋掉你手改的內容。
- 這裡**只寫檔、不執行任何東西**。要執行還是只能 ``POST /api/actions/{id}``（→ docs/security.md）。
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import threading
import tomllib
from pathlib import Path
from typing import Any

import tomlkit
from tomlkit.items import AoT, Table

from . import config as configmod
from . import hooks
from . import packs as packmod
from . import paths
from .config import BUILTIN_ACTIONS, COMMON_FIELDS, TYPE_FIELDS, Config, ConfigError, flatten_bindings
from .gestures import registry
from .platform import keys as keymod

MAX_FILE = 512 * 1024        # 設定檔（與匯入的包）最大多少
MAX_BACKUPS = 10
BACKUP_RE = re.compile(r"^actions-\d{8}-\d{6}-\d{6}\.toml$")
# set_section 可以改的表（欄位由驗證器把關）；[navigation] 捏住選工具、[air_mouse] 實驗室的空中滑鼠；
# v0.4.0（P0）：[launcher]（items 以外的；items 用 set_launcher）、[presence]、[hotkeys]、[privacy]、[lock]、[quick]。
# [kits] 有巢狀的表：P5 自己登記修改（hooks.settings_op）。[media]（P7）：控制誰、倒退快轉幾秒、退回快捷鍵、「略過」
SECTIONS = ("app", "camera", "gestures", "gesture_box", "navigation", "air_mouse",
            "launcher", "presence", "hotkeys", "privacy", "lock", "quick", "media")
CORE_OPS = ("put_action", "delete_action", "set_launcher", "set_items", "set_bindings", "set_gesture_params",
            "set_section")
FIELD_ORDER = COMMON_FIELDS + tuple(f for fs in TYPE_FIELDS.values() for f in fs)
# 跟預設值一樣就不寫進檔案（檔案保持乾淨，手改的人看得懂）
DROP_DEFAULTS = {"browser": "default", "private": False, "hide_first": False, "encoding": "utf-8", "timeout": 15.0,
                 "after_run": "auto", "no_history": False, "locked": False}
OPTIONAL_TEXT = ("icon", "color", "category", "hint", "cwd", "profile", "source")


class SettingsError(Exception):
    def __init__(self, message: str, problems: list[str] | None = None, status: int = 422) -> None:
        super().__init__(message)
        self.message = message
        self.problems = problems or []
        self.status = status


def _rev(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _plain(v: Any) -> Any:
    """tomlkit 的物件 → 普通的 dict／list／str（給 JSON）。"""
    return json.loads(json.dumps(v, default=str)) if not isinstance(v, (str, int, float, bool)) else v


def clean_action(raw: dict) -> dict:
    """網頁送來的一個動作 → 要寫進檔案的欄位（照固定順序、拿掉空字串與預設值）。型別不對的留著給驗證器講。"""
    if not isinstance(raw, dict):
        raise SettingsError("動作要是一個物件")
    out: dict[str, Any] = {}
    for k in FIELD_ORDER:
        if k not in raw or raw[k] is None:
            continue
        v = raw[k]
        if k in OPTIONAL_TEXT and isinstance(v, str) and not v.strip():
            continue
        if k in DROP_DEFAULTS and v == DROP_DEFAULTS[k]:
            continue
        if k == "timeout" and isinstance(v, (int, float)) and not isinstance(v, bool) and float(v) == 15.0:
            continue
        out[k] = v
    for k in raw:  # 不認得的欄位也照樣放進去：驗證器會說「不認得的欄位 …（是不是 …？）」
        if k not in out and k not in FIELD_ORDER and raw[k] is not None:
            out[k] = raw[k]
    return out


def _actions(doc) -> AoT:
    aot = doc.get("actions")
    if aot is None:
        aot = tomlkit.aot()
        doc["actions"] = aot
    if not isinstance(aot, AoT):
        raise SettingsError("設定檔的 actions 不是 [[actions]] 的寫法，請先手動修好")
    return aot


def _find(aot: AoT, action_id: str) -> int:
    for i, t in enumerate(aot):
        if t.get("id") == action_id:
            return i
    return -1


def _table(doc, name: str) -> Table:
    t = doc.get(name)
    if t is None:
        t = tomlkit.table()
        doc[name] = t
    if not isinstance(t, (Table, dict)):
        raise SettingsError(f"[{name}] 要是一個表格")
    return t


def _effective_launcher(doc) -> list[str]:
    """[launcher] items 沒寫的時候，首頁＝不在任何選單裡的動作（跟 config.from_dict 一樣的規則）。"""
    launcher = doc.get("launcher", {})
    if isinstance(launcher, dict) and "items" in launcher:
        return [str(x) for x in launcher["items"]]
    acts = [t for t in doc.get("actions", [])]
    inside = {i for t in acts if t.get("type") == "menu" for i in t.get("items", [])}
    return [t.get("id") for t in acts if t.get("id") not in inside]


def _set_launcher(doc, items: list[str]) -> None:
    _table(doc, "launcher")["items"] = list(items)


def _bind_del(tbl, key: str) -> None:
    """拿掉一個綁定，不管它是寫成 ``"right.swipe_left" = …`` 還是 ``right.swipe_left = …``（巢狀的表）。"""
    if key in tbl:
        del tbl[key]
    parts = key.split(".")
    chain = [tbl]
    for part in parts[:-1]:
        nxt = chain[-1].get(part)
        if not isinstance(nxt, dict):
            return
        chain.append(nxt)
    if parts[-1] in chain[-1] and not isinstance(chain[-1][parts[-1]], dict):
        del chain[-1][parts[-1]]
    for parent, part in zip(reversed(chain[:-1]), reversed(parts[:-1])):  # 空掉的表也拿掉
        if isinstance(parent.get(part), dict) and not parent[part]:
            del parent[part]


def _bind_del_all(tbl, key: str) -> None:
    """拿掉一個手勢（同一隻手）的綁定，新舊名字都算：設定 ``motion.swipe_up`` 會把舊的 ``swipe_up`` 一起拿掉。"""
    want = registry.canonical_key(key)
    for k in [k for k in flatten_bindings(_plain(tbl)) if registry.canonical_key(k) == want]:
        _bind_del(tbl, k)
    _bind_del(tbl, key)


def _bind_set(tbl, key: str, value: str) -> None:
    _bind_del_all(tbl, key)
    tbl[registry.canonical_key(key)] = value  # 一律寫正式名稱；有點的名字 tomlkit 會加引號："right.motion.swipe_left" = "…"


def _set_params(doc, gesture: Any, values: Any) -> None:
    """[gestures.params]."<手勢>" = { 參數 = 值 }：None＝拿掉那個參數（回到預設）；表空了整個拿掉。值由驗證器檢查。"""
    if not isinstance(gesture, str) or not gesture or not isinstance(values, dict):
        raise SettingsError("set_gesture_params 要有 gesture（手勢 id）與 values（參數）")
    gid = registry.canonical(gesture)
    g = _table(doc, "gestures")
    if "params" not in g:
        g["params"] = tomlkit.table()
    params = g["params"]
    cur = dict(_plain(params.get(gid) or {})) if isinstance(params.get(gid), dict) else {}
    for k, v in values.items():
        if not isinstance(k, str):
            raise SettingsError("參數名稱要是字串")
        if v is None:
            cur.pop(k, None)
        else:
            cur[k] = v
    if gid in params:
        del params[gid]
    if cur:
        t = tomlkit.inline_table()
        t.update(cur)
        params[gid] = t
        if not params.as_string().endswith("\n\n"):
            params.add(tomlkit.nl())  # 跟下一張表之間空一行，跟手寫的一樣好讀
    elif not [k for k in params if k]:
        del g["params"]


def _replace_refs(doc, old: str, new: str | None) -> None:
    """選單、首頁、手勢綁定、手勢盒裡指到 ``old`` 的地方改成 ``new``（None＝拿掉）。"""
    for t in _actions(doc):
        if t.get("type") == "menu" and old in t.get("items", []):
            items = [new if x == old else x for x in t["items"] if not (new is None and x == old)]
            t["items"] = items
    if "launcher" in doc and isinstance(doc["launcher"], dict) and "items" in doc["launcher"]:
        items = list(doc["launcher"]["items"])
        if old in items:
            doc["launcher"]["items"] = [new if x == old else x for x in items if not (new is None and x == old)]
    g = doc.get("gestures")
    b = g.get("bindings") if isinstance(g, dict) else None
    if isinstance(b, dict):
        for k in [k for k, v in flatten_bindings(b).items() if v == old]:
            if new is None:
                _bind_del(b, k)
            else:
                _bind_set(b, k, new)
    hk = doc.get("hotkeys")  # [hotkeys]（P10）：全域快捷鍵跟著動作改名、刪掉（不然驗證器會說「沒有這個動作」）
    if isinstance(hk, dict) and old in flatten_bindings(_plain(hk)):
        keys = flatten_bindings(_plain(hk))[old]
        _bind_del(hk, old)
        if new is not None:
            hk[new] = keys
    box = doc.get("gesture_box")
    if isinstance(box, dict) and box.get("menu") == old:
        if new is None:
            del box["menu"]
        else:
            box["menu"] = new


def _put_action(doc, action: dict, rename_from: str | None = None) -> None:
    data = clean_action(action)
    aid = data.get("id")
    if not isinstance(aid, str) or not aid:
        raise SettingsError("動作少了 id")
    aot = _actions(doc)
    old_id = rename_from or aid
    i = _find(aot, old_id)
    if rename_from and rename_from != aid:
        if _find(aot, aid) >= 0 or aid in BUILTIN_ACTIONS:
            raise SettingsError(f"已經有 id 是 {aid!r} 的動作了")
        if i < 0:
            raise SettingsError(f"找不到要改名的動作 {rename_from!r}", status=404)
        explicit = "launcher" in doc and isinstance(doc["launcher"], dict) and "items" in doc["launcher"]
        if not explicit:  # 首頁是「推算」的：先寫明，改名才不會讓球的順序跳動
            _set_launcher(doc, _effective_launcher(doc))
        _replace_refs(doc, rename_from, aid)
    if i >= 0:
        t = aot[i]
        for k in list(t.keys()):
            if k not in data:
                del t[k]
        for k, v in data.items():
            if _plain(t.get(k)) != v:
                t[k] = v
        return
    t = tomlkit.table()
    for k, v in data.items():
        t[k] = v
    if len(aot) and not aot[-1].as_string().endswith("\n\n"):
        aot[-1].add(tomlkit.nl())  # 新的一張表前面空一行，跟手寫的一樣好讀
    aot.append(t)


def _delete_action(doc, action_id: str) -> None:
    aot = _actions(doc)
    i = _find(aot, action_id)
    if i < 0:
        raise SettingsError(f"找不到 {action_id!r}", status=404)
    explicit = "launcher" in doc and isinstance(doc["launcher"], dict) and "items" in doc["launcher"]
    if not explicit:
        _set_launcher(doc, [x for x in _effective_launcher(doc) if x != action_id])
    aot.pop(i)
    _replace_refs(doc, action_id, None)


def _str_list(v: Any, what: str) -> list[str]:
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise SettingsError(f"{what} 要是字串的 list")
    return list(v)


def apply_ops(doc, ops: list[dict]) -> None:
    """把一串修改套到 tomlkit 文件上（還沒驗證、還沒寫檔）。"""
    if not isinstance(ops, list) or not ops or len(ops) > 200:
        raise SettingsError("ops 要是 1～200 個修改")
    for op in ops:
        if not isinstance(op, dict):
            raise SettingsError("每個修改要是一個物件")
        kind = op.get("op")
        if kind == "put_action":
            rename = op.get("rename_from")
            _put_action(doc, op.get("action"), rename if isinstance(rename, str) and rename else None)
        elif kind == "delete_action":
            if not isinstance(op.get("id"), str):
                raise SettingsError("delete_action 要有 id")
            _delete_action(doc, op["id"])
        elif kind == "set_launcher":
            _set_launcher(doc, _str_list(op.get("items"), "首頁"))
        elif kind == "set_items":
            aot = _actions(doc)
            i = _find(aot, op.get("id") if isinstance(op.get("id"), str) else "")
            if i < 0 or aot[i].get("type") != "menu":
                raise SettingsError(f"找不到選單 {op.get('id')!r}", status=404)
            aot[i]["items"] = _str_list(op.get("items"), "選單的項目")
        elif kind == "set_bindings":
            b = op.get("bindings")
            if not isinstance(b, dict):
                raise SettingsError("bindings 要是一個物件")
            g = _table(doc, "gestures")
            if "bindings" not in g:
                g["bindings"] = tomlkit.table()
            tbl = g["bindings"]
            for name, aid in b.items():
                if not isinstance(name, str) or not name:
                    raise SettingsError("手勢名稱要是字串")
                if aid is None or aid == "":
                    _bind_del_all(tbl, name)
                elif isinstance(aid, str):
                    _bind_set(tbl, name, aid)
                else:
                    raise SettingsError(f"手勢 {name!r} 要綁一個動作 id")
        elif kind == "set_gesture_params":
            _set_params(doc, op.get("gesture"), op.get("values"))
        elif kind == "set_section":
            name = op.get("section")
            values = op.get("values")
            if name not in SECTIONS or not isinstance(values, dict):
                raise SettingsError(f"section 只能是 {', '.join(SECTIONS)}，values 要是物件")
            t = _table(doc, name)
            for k, v in values.items():
                if k == "bindings":
                    raise SettingsError("手勢綁定請用 set_bindings")
                if name == "launcher" and k == "items":
                    raise SettingsError("首頁的球請用 set_launcher")
                if name == "gestures" and k == "params":
                    raise SettingsError("手勢參數請用 set_gesture_params")
                if v is None:
                    if k in t:
                        del t[k]
                else:
                    t[k] = v
        elif kind in hooks.SETTINGS_OPS and kind not in CORE_OPS:
            hooks.SETTINGS_OPS[kind](doc, op)  # v0.4.0 各包登記的修改（只改文件；寫檔前照樣過驗證器）
        else:
            raise SettingsError(f"不認得的修改 {kind!r}")


# ---------------------------------------------------------------- 匯入／匯出

def parse_pack(text: str, fmt: str = "auto") -> dict:
    """匯入的包：TOML 或 JSON，形狀跟設定檔一樣（actions、launcher、gestures.bindings、app…都可以只放一部分）。"""
    if not isinstance(text, str) or not text.strip():
        raise SettingsError("是空的")
    if len(text.encode("utf-8")) > MAX_FILE:
        raise SettingsError(f"太大了（最多 {MAX_FILE // 1024} KB）", status=413)
    text = text.lstrip("\ufeff")
    if fmt == "auto":
        fmt = "json" if text.lstrip().startswith("{") else "toml"
    try:
        data = json.loads(text) if fmt == "json" else tomllib.loads(text)
    except (ValueError, tomllib.TOMLDecodeError) as exc:
        raise SettingsError(f"看不懂這個檔（{fmt.upper()}）：{exc}") from None
    if not isinstance(data, dict):
        raise SettingsError("最上層要是一個物件／表格")
    unknown = set(data) - set(configmod.TOP_LEVEL)
    if unknown:
        raise SettingsError("不認得的區塊：" + "、".join(sorted(unknown)))
    acts = data.get("actions", [])
    if not isinstance(acts, list) or not all(isinstance(a, dict) for a in acts):
        raise SettingsError("actions 要是 [[actions]] 的一串")
    return data


def _merge_pack(doc, pack: dict) -> dict:
    """把包合進文件；回傳給人看的差異（加了哪些、取代了哪些、首頁多了什麼、設定改了什麼）。"""
    aot = _actions(doc)
    current = {t.get("id"): _plain(t) for t in aot}
    report: dict[str, Any] = {"added": [], "replaced": [], "launcher_added": [], "bindings": [], "settings": [],
                              "missing_icons": []}
    for a in pack.get("actions", []):
        aid = a.get("id")
        entry = {"id": aid, "label": a.get("label", ""), "type": a.get("type", "")}
        if aid in current:
            old = current[aid]
            new = clean_action(a)
            changed = sorted(k for k in set(old) | set(new) if old.get(k) != new.get(k))
            if not changed:
                continue
            report["replaced"].append({**entry, "changes": changed})
        else:
            report["added"].append({**entry, "icon": a.get("icon", ""), "color": a.get("color", "")})
        if isinstance(a.get("icon"), str) and a["icon"].startswith("img:"):
            report["missing_icons"].append(a["icon"])
        _put_action(doc, a)
    items = (pack.get("launcher") or {}).get("items") if isinstance(pack.get("launcher"), dict) else None
    if items:
        now = _effective_launcher(doc)
        extra = [x for x in items if isinstance(x, str) and x not in now]
        if extra:
            _set_launcher(doc, now + extra)
            report["launcher_added"] = extra
    g = pack.get("gestures") if isinstance(pack.get("gestures"), dict) else {}
    if isinstance(g.get("bindings"), dict):
        cur = flatten_bindings(_plain((doc.get("gestures") or {}).get("bindings") or {}))
        changes = {k: v for k, v in flatten_bindings(g["bindings"]).items() if cur.get(k) != v}
        if changes:
            apply_ops(doc, [{"op": "set_bindings", "bindings": changes}])
            report["bindings"] = [{"gesture": k, "from": cur.get(k), "to": v} for k, v in changes.items()]
    if isinstance(g.get("params"), dict):
        cur_params = _params_of(_plain((doc.get("gestures") or {}).get("params") or {}))
        for gid, table in _params_of(g["params"]).items():
            if cur_params.get(gid) != table:
                apply_ops(doc, [{"op": "set_gesture_params", "gesture": gid, "values": table}])
                report["settings"].append({"key": f"gestures.params.{gid}", "from": cur_params.get(gid), "to": table})
    for name in SECTIONS:
        values = {k: v for k, v in (pack.get(name) or {}).items() if k not in ("bindings", "params")
                  and not (name == "launcher" and k == "items")} \
            if isinstance(pack.get(name), dict) else {}  # 首頁的球在上面另外合（只加、不換掉）
        cur = doc.get(name) or {}
        changes = {k: v for k, v in values.items() if _plain(cur.get(k)) != v}
        if changes:
            apply_ops(doc, [{"op": "set_section", "section": name, "values": changes}])
            report["settings"] += [{"key": f"{name}.{k}", "from": _plain(cur.get(k)), "to": v}
                                   for k, v in changes.items()]
    return report


def _add_pack(doc, pack: packmod.Pack, keys: dict[str, tuple[str, ...]]) -> dict:
    """「加入這組」：只加你還沒有的 id、你改過的不蓋（``_merge_pack`` 的匯入是同 id 取代，這裡不是）。

    - 你已經有的項目：原樣留著。唯一的例外是你剛選了那個程式的按鍵檔（``keys``）：那幾項只換 ``keys`` 這一格。
    - 你本來就有這組的球：這次新加的項目接在它的選單後面（你自己拿掉、但動作還在的，不放回去）。
    - 這組的球不在首頁、也不在任何選單裡：放到首頁最後面。
    - 手勢一個都不綁（建議的手勢要在設定畫面一個一個按「綁上」）。
    """
    aot = _actions(doc)
    have = {t.get("id") for t in aot}
    report: dict[str, Any] = {"added": [], "kept": [], "keys": [], "menu_added": [], "launcher_added": []}
    new_ids: list[str] = []
    for a in pack.actions:
        aid = a["id"]
        if aid in have:
            report["kept"].append(aid)
            t = aot[_find(aot, aid)]
            if aid in keys and t.get("type") == "hotkey" and _plain(t.get("keys")) != list(keys[aid]):
                report["keys"].append({"id": aid, "label": t.get("label", aid), "from": _plain(t.get("keys")),
                                       "to": list(keys[aid])})
                t["keys"] = list(keys[aid])
            continue
        data = dict(a)
        if aid in keys and data.get("type") == "hotkey":
            data["keys"] = list(keys[aid])
        _put_action(doc, data)
        new_ids.append(aid)
        report["added"].append({"id": aid, "label": a.get("label", ""), "type": a.get("type", "")})
    if pack.menu in have and pack.menu not in new_ids:
        t = aot[_find(aot, pack.menu)]
        pack_items = next((a.get("items", []) for a in pack.actions if a["id"] == pack.menu), [])
        if t.get("type") == "menu":
            mine = [str(x) for x in t.get("items", [])]
            extra = [x for x in pack_items if x in new_ids and x not in mine]
            if extra:
                t["items"] = mine + extra
                report["menu_added"] = extra
    in_menus = {str(x) for t in aot if t.get("type") == "menu" for x in t.get("items", [])}
    want = (pack.fragment.get("launcher") or {}).get("items") or []
    now = _effective_launcher(doc)
    extra = [x for x in want if x not in now and x not in in_menus]
    if extra:
        _set_launcher(doc, now + extra)
        report["launcher_added"] = extra
    return report


def _params_of(tbl: dict) -> dict[str, dict]:
    """[gestures.params] 不管寫成 ``"pose.fist" = { hold = 1 }`` 還是 ``[gestures.params.pose.fist]`` → {手勢: {參數: 值}}。"""
    out: dict[str, dict] = {}
    for path, v in flatten_bindings(tbl).items():
        gid, _, key = path.rpartition(".")
        if gid:
            out.setdefault(registry.canonical(gid), {})[key] = v
    return out


def _descendants(by_id: dict[str, dict], root: str) -> list[str]:
    out, todo = [], [root]
    while todo:
        aid = todo.pop(0)
        if aid in out or aid not in by_id:
            continue
        out.append(aid)
        if by_id[aid].get("type") == "menu":
            todo += [x for x in by_id[aid].get("items", []) if x not in out]
    return out


# ---------------------------------------------------------------- 存放

class Store:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    @property
    def folder(self) -> Path:
        return self.path.parent

    @property
    def backup_dir(self) -> Path:
        return self.folder / "backups"

    def writable(self) -> tuple[bool, str]:
        try:
            if self.path.resolve() == paths.seed_config().resolve():
                return False, "現在讀的是範例檔（啟動時用 --config 指到它）。不帶 --config 啟動，就會用你自己的設定檔。"
        except OSError:
            pass
        if not self.path.is_file():
            return False, f"找不到設定檔 {paths.display(self.path)}"
        return True, ""

    def raw(self) -> bytes:
        return self.path.read_bytes()

    def rev(self) -> str:
        return _rev(self.raw())

    def _text(self, raw: bytes) -> str:
        return raw.decode("utf-8-sig")

    # ------------------------------------------------------------ 讀

    def snapshot(self, cfg: Config | None = None, icons: list[str] | None = None) -> dict[str, Any]:
        raw = self.raw()
        ok, why = self.writable()
        try:
            data = tomllib.loads(self._text(raw))
        except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
            data, why, ok = {}, f"設定檔現在有語法錯誤，先手動修好：{exc}", False
        doc_launcher = _effective_launcher(data) if data else []
        g = data.get("gestures", {}) if isinstance(data.get("gestures"), dict) else {}
        return {
            "rev": _rev(raw),
            "writable": ok,
            "reason": why,
            "path": paths.display(self.path),
            "folder": paths.display(self.folder),
            "actions": [a for a in data.get("actions", []) if isinstance(a, dict)],
            "launcher": doc_launcher,
            # 手勢一律用正式名稱給畫面（檔案裡寫舊名字 swipe_up 的也換成 motion.swipe_up）
            "bindings": {registry.canonical_key(k): v for k, v in flatten_bindings(g["bindings"]).items()}
            if isinstance(g.get("bindings"), dict) else {},
            "params": _params_of(g["params"]) if isinstance(g.get("params"), dict) else {},
            "sections": {name: {k: v for k, v in (data.get(name) or {}).items() if k not in ("bindings", "params")}
                         for name in SECTIONS if isinstance(data.get(name, {}), dict)},
            "builtin": [{"id": a.id, "label": a.label, "icon": a.icon} for a in BUILTIN_ACTIONS.values()],
            "keys": sorted(keymod.KEYS),
            "icons": icons or [],
            "backups": self.backups(),
            "limits": {"label": 40, "items": configmod.MAX_ITEMS, "args": configmod.MAX_ARGS,
                       "text": configmod.MAX_TEXT},
        }

    def backups(self) -> list[dict[str, Any]]:
        if not self.backup_dir.is_dir():
            return []
        out = []
        for f in sorted(self.backup_dir.iterdir(), reverse=True):
            if BACKUP_RE.match(f.name) and f.is_file():
                st = f.stat()
                out.append({"name": f.name, "size": st.st_size,
                            "time": _dt.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds")})
        return out

    # ------------------------------------------------------------ 寫

    def _check(self, rev: Any) -> bytes:
        ok, why = self.writable()
        if not ok:
            raise SettingsError(why, status=409)
        raw = self.raw()
        if not isinstance(rev, str) or rev != _rev(raw):
            raise SettingsError("設定檔在別的地方被改過了（例如用記事本）。重新整理設定畫面再改一次。", status=409)
        return raw

    def _validate(self, text: str) -> Config:
        if len(text.encode("utf-8")) > MAX_FILE:
            raise SettingsError(f"設定檔會超過 {MAX_FILE // 1024} KB", status=413)
        try:
            return configmod.parse(text, source=self.path)
        except ConfigError as exc:
            raise SettingsError("改完的設定有問題，沒有存檔", exc.problems) from None

    def _write(self, text: str) -> None:
        self._backup()
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(text, encoding="utf-8", newline="\n")
        os.replace(tmp, self.path)

    def _backup(self) -> None:
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        target = self.backup_dir / f"actions-{stamp}.toml"
        tmp = target.with_suffix(".tmp")
        tmp.write_bytes(self.raw())
        os.replace(tmp, target)
        olds = [f for f in sorted(self.backup_dir.iterdir()) if BACKUP_RE.match(f.name)]
        for f in olds[:-MAX_BACKUPS]:
            f.unlink(missing_ok=True)

    def apply(self, ops: list[dict], rev: Any) -> Config:
        with self._lock:
            raw = self._check(rev)
            doc = tomlkit.parse(self._text(raw))
            apply_ops(doc, ops)
            text = tomlkit.dumps(doc)
            cfg = self._validate(text)
            self._write(text)
            return cfg

    def preview_import(self, text: str, fmt: str = "auto") -> dict[str, Any]:
        pack = parse_pack(text, fmt)
        doc = tomlkit.parse(self._text(self.raw()))
        report = _merge_pack(doc, pack)
        try:
            self._validate(tomlkit.dumps(doc))
            report.update(ok=True, problems=[])
        except SettingsError as exc:
            report.update(ok=False, problems=exc.problems or [exc.message])
        report["empty"] = not any(report[k] for k in ("added", "replaced", "launcher_added", "bindings", "settings"))
        return report

    def apply_import(self, text: str, fmt: str, rev: Any) -> tuple[Config, dict]:
        with self._lock:
            raw = self._check(rev)
            pack = parse_pack(text, fmt)
            doc = tomlkit.parse(self._text(raw))
            report = _merge_pack(doc, pack)
            out = tomlkit.dumps(doc)
            cfg = self._validate(out)
            self._write(out)
            return cfg, report

    def add_pack(self, pack: packmod.Pack, rev: Any, keys_text: Any = None) -> tuple[Config, dict]:
        """設定畫面「加入這組」；``keys_text``＝人選的按鍵檔裡、這一組 ``[pack.env_map]`` 那幾個 key 的行（選配）。

        只寫檔、不執行；過同一個驗證器、要版本、先備份。什麼都沒變就不寫（再按一次不會多一份備份）。"""
        if keys_text is not None and (not isinstance(keys_text, str)
                                      or len(keys_text.encode("utf-8")) > packmod.ENV_MAX):
            raise SettingsError(f"按鍵檔要是文字（最多 {packmod.ENV_MAX // 1024} KB，只放這一組對照表裡的 key）")
        found = packmod.read_keys(pack, keys_text) if keys_text else packmod.KeysResult()
        with self._lock:
            raw = self._check(rev)
            doc = tomlkit.parse(self._text(raw))
            report = _add_pack(doc, pack, found.keys)
            out = tomlkit.dumps(doc)
            cfg = self._validate(out)
            report["changed"] = out != self._text(raw)
            if report["changed"]:
                self._write(out)
        report["keys_file"] = found.public() if keys_text else None
        report["conflicts"] = packmod.conflicts(pack, cfg)
        return cfg, report

    def preview_pack(self, pack: packmod.Pack) -> dict[str, Any]:
        """匯入前先看：加進來會新增哪些、保留你的哪些、加完的設定過不過得了驗證器。不寫檔。"""
        raw = self.raw()
        doc = tomlkit.parse(self._text(raw))
        report = _add_pack(doc, pack, {})
        out = tomlkit.dumps(doc)
        report["changed"] = out != self._text(raw)
        try:
            self._validate(out)
            report.update(ok=True, problems=[])
        except SettingsError as exc:
            report.update(ok=False, problems=exc.problems or [exc.message])
        return report

    def export(self, orb: str | None = None) -> tuple[str, str]:
        """整份（原樣，含註解）或一顆球（它跟它底下所有的東西）。回傳（檔名、內容）。"""
        text = self._text(self.raw())
        day = _dt.date.today().strftime("%Y%m%d")
        if not orb:
            return f"gesturetoy-{day}.toml", text
        data = tomllib.loads(text)
        by_id = {a.get("id"): a for a in data.get("actions", []) if isinstance(a, dict)}
        if orb not in by_id:
            raise SettingsError(f"找不到 {orb!r}", status=404)
        ids = _descendants(by_id, orb)
        doc = tomlkit.document()
        doc.add(tomlkit.comment(f"GestureToy 匯出：{by_id[orb].get('label', orb)}（{day}）"))
        doc.add(tomlkit.comment("匯入：GestureToy → 設定 → 匯入／匯出 → 選這個檔。同 id 的會被取代，其他的會加進去。"))
        if any(str(by_id[i].get("icon", "")).startswith("img:") for i in ids):
            doc.add(tomlkit.comment("自己上傳的圖示不在這個檔裡：匯入的那台電腦會先用預設圖示。"))
        doc.add(tomlkit.nl())
        launcher = tomlkit.table()
        launcher["items"] = [orb]
        doc["launcher"] = launcher
        aot = tomlkit.aot()
        for i in ids:
            t = tomlkit.table()
            for k, v in by_id[i].items():
                t[k] = v
            aot.append(t)
        doc["actions"] = aot
        safe = re.sub(r"[^a-z0-9_.-]", "-", orb)
        return f"gesturetoy-{safe}-{day}.toml", tomlkit.dumps(doc)

    def restore(self, name: Any, rev: Any) -> Config:
        if not isinstance(name, str) or not BACKUP_RE.match(name):
            raise SettingsError("不合格的備份名稱", status=400)
        target = self.backup_dir / name
        if not target.is_file():
            raise SettingsError("找不到這份備份", status=404)
        with self._lock:
            self._check(rev)
            text = target.read_bytes().decode("utf-8-sig")
            cfg = self._validate(text)
            self._write(text)
            return cfg
