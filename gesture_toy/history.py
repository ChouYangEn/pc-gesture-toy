"""紀錄與隱私、首次導覽、log 只寫 id、密碼鎖的位置（**P11**）。

設計：docs/plans/v040-experience.md 第 8 節（紀錄、隱私、鎖）、5.1（導覽）、5.4（說明）；約定：docs/plans/v040-contract.md「P11」。

一個概念一個地方：

- **記不記、記在哪**只看 ``[privacy] history``（:class:`Store`）：``session``＝只在記憶體、結束就沒了（硬碟上不留）；
  ``keep``＝另外寫 ``paths.history_file()``（原子寫、UTF-8、最多 ``history_size`` 筆；鏡頭執行緒不碰硬碟，``poll`` 每秒寫一次、
  結束時再寫一次）；``off``＝什麼都不記，「最近」「剛剛發生什麼」都不出現。
- **一筆紀錄只有 id**：動作 id、手勢 id、哪隻手、來源、結果（``ok``｜``err``｜``skipped``｜``ran``｜``suppressed``｜``unbound``｜``missed``）、
  原因的**代號**（``SKIP_WHY``／沒滑成的原因）。名字在**畫面上**才從 id 查；``keep`` 另外存當時的名字（之後那個動作被刪了也認得出來）。
  動作結果的那一句話（``message``，跟 ``action`` 事件的同一句）只在記憶體：不寫檔、不進 log。
- **單一個工具不進紀錄**：動作的 ``no_history = true``：不進最近、事件紀錄、log（:class:`Redactor` 也把提到它的那幾行拿掉）。
- **log 永遠只寫 id**（:class:`Redactor`，``__main__._setup_logging`` 掛在每一個 handler 上）：名字、網址、路徑、指令的參數、
  自訂手勢的名字在寫出去之前換成 ``‹名字›``／``‹網址›``／``‹路徑›``／``‹參數›``；``log_actions = false`` 或 ``history = "off"``
  連「做了什麼」那幾行都不寫，錯誤裡的動作 id 換成 ``‹動作›``。
- 「清除紀錄與 log」（:meth:`HistoryExt.purge`）：清記憶體、刪 ``history.jsonl``、``usage.json``、把 GestureToy 自己的 log 檔清空
  （開著的那一個在 handler 的鎖裡截成 0；輪替的舊檔刪掉）。不收任何參數。
- 首次導覽（:class:`Onboarding`，``paths.onboarding_file()``）：只有全新的設定資料夾（種子的 ``[kits] choose = true``）會自己出現；
  導覽開著時手勢只顯示、不執行（``skip_reason`` → ``onboarding``）。
- 「不是我要的」（:func:`fixes`）：一個手勢可以怎麼改（調鈍一點、只認一隻手、拿掉）＝一批設定的修改，網頁照樣走
  ``/api/settings/apply``（版本、備份、同一個驗證器）。這裡不寫設定檔。
- ``[lock]``（:class:`LockConfig`）、動作的 ``locked``：**0.4.0 只留位置**，讀得進來、沒有作用（設定畫面寫「之後的版本」）。
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Iterable

from . import paths
from .hooks import Extension

if TYPE_CHECKING:
    from .actions import ActionResult
    from .config import Config

log = logging.getLogger(__name__)

HISTORY_MODES = ("session", "keep", "off")   # 只在這次開著時｜一直記著（history.jsonl）｜不要記
HISTORY_SIZES = (50, 200, 1000)
LOCK_SCOPES = ("settings", "items", "launcher")

KINDS = ("action", "gesture", "miss")
RESULTS = ("ok", "err", "skipped", "ran", "suppressed", "unbound", "missed")
# 沒滑成的原因：記哪幾種（準備好了卻沒滑成；還沒準備就滑、停到一半手掌合起來是平常的手在動，不記——跟那條光的提示同一套）
MISS_KEPT = ("too_short", "too_slow", "diagonal", "exited_early")
SWIPE_DIRS = ("up", "down", "left", "right")
RECENT_N = 12                 # /api/state 帶幾筆最近的動作（首頁、狀態那一疊的「最近」）
NOT_RECENT = ("menu", "ui")   # 打開一顆球、叫出／收起／暫停不算「用了一個工具」：只進事件紀錄
FLUSH_EVERY = 1.0             # keep：最多每幾秒寫一次檔（poll）
GUIDE_TIMEOUT = 15 * 60.0     # 導覽開著最多算幾秒（網頁不見了，手勢不能一直被擋著）
GUIDE_ALONE = 30.0            # 沒有任何網頁連著超過幾秒＝導覽已經不在了
LOG_DIR = "logs"
LOG_NAME = "gesture-toy.log"  # __main__ 的 RotatingFileHandler；輪替的舊檔是 .1、.2
LOG_EXTRA = ("crash.txt", "last-exit.txt")   # packaging/launcher.py 也寫在 logs/ 的兩個檔
# 檔案裡一筆的欄位（記憶體裡另外有 id、message）。只有 id 與代號；label 只在 keep 才有字
FILE_FIELDS = ("t", "kind", "action", "type", "gesture", "hand", "source", "result", "reason", "label")
ONBOARDING_STATES = ("new", "started", "done", "skipped")
ONBOARDING_OPS = ("open", "step", "done", "skip", "close")
ONBOARDING_STEPS = 4
HAND_WORD = {"left": "左手", "right": "右手"}


@dataclass(frozen=True)
class PrivacyConfig:
    """``[privacy]``（8.1）。"""

    history: str = "session"
    history_size: int = 200
    show_recent: bool = True     # 首頁的「最近」（分享螢幕時關掉）
    log_actions: bool = True     # log 寫不寫做了什麼（只寫 id；False＝連 id 都不寫，只留錯誤）
    usage: bool = True           # 使用次數（「常用」要它；只有 id 與次數）


@dataclass(frozen=True)
class LockConfig:
    """``[lock]``（8.2）：**0.4.0 只留位置**，讀得進來、沒有作用。"""

    auto_lock: float = 10.0                 # 閒置幾分鐘自動鎖上（0～240）
    scope: tuple[str, ...] = ("settings",)  # 鎖什麼：settings｜items｜launcher


def usage_allowed(privacy: PrivacyConfig) -> bool:
    """使用次數（``usage.json``、「常用」、推薦手勢的「做得成的」）可不可以記：**問這裡**，不要自己看 ``[privacy]``。"""
    return privacy.history != "off" and privacy.usage


def logs_actions(privacy: PrivacyConfig) -> bool:
    """log 裡寫不寫「做了什麼」（只寫 id）。"""
    return privacy.history != "off" and privacy.log_actions


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _unlink(path: Path) -> bool:
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        return False
    except OSError:  # Windows：別的程式開著它（防毒、編輯器）——清空也算
        try:
            path.write_bytes(b"")
            return True
        except OSError:
            log.warning("刪不掉 %s", path.name)
            return False


# ================================================================ 紀錄

class Store:
    """最近做了什麼（動作）、剛剛發生什麼（手勢、沒滑成）。執行緒安全；寫檔只在 :meth:`flush`。"""

    def __init__(self, path: Path, privacy: PrivacyConfig, clock: Callable[[], float] = time.time) -> None:
        self.path = path
        self.clock = clock
        self._lock = threading.Lock()   # 記憶體（任何執行緒，鏡頭也是：拿著它的時候不做 I/O）
        self._io = threading.Lock()     # 硬碟（寫檔、刪檔一次一個：切到「只在這次」時不會被寫到一半的那一份又寫回來）
        self._items: deque[dict[str, Any]] = deque(maxlen=privacy.history_size)
        self._n = 0
        self._dirty = False
        self.mode = "session"
        self.configure(privacy, first=True)

    # ---- 設定
    def configure(self, privacy: PrivacyConfig, first: bool = False) -> None:
        """換模式、換筆數。``keep`` → 讀檔（第一次）／把記憶體寫下去；離開 ``keep`` 或 ``off`` → 硬碟上的那一份刪掉。"""
        with self._lock:
            old = self.mode
            self.mode = privacy.history
            if self._items.maxlen != privacy.history_size:
                self._items = deque(self._items, maxlen=privacy.history_size)
            if self.mode == "off":
                self._items.clear()
            if self.mode == "keep":
                if first:
                    self._load()
                elif old != "keep":
                    self._dirty = True   # 剛改成「一直記著」：這次已經記下的也寫下去
            else:
                self._dirty = False
        if self.mode != "keep":
            with self._io:
                _unlink(self.path)
                _unlink(self.path.with_name(self.path.name + ".tmp"))

    def _load(self) -> None:
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return
        except (OSError, UnicodeDecodeError):
            log.warning("紀錄檔讀不了，從空的開始")
            return
        for line in text.splitlines():
            e = _clean(line)
            if e is not None:
                self._n += 1
                e["id"] = self._n
                self._items.append(e)

    # ---- 寫
    def add(self, entry: dict[str, Any], label: str = "", message: str = "") -> dict[str, Any] | None:
        """記一筆；``off`` 回 None。``label`` 只有 ``keep`` 才留；``message`` 只在記憶體（不寫檔）。"""
        with self._lock:
            if self.mode == "off":
                return None
            self._n += 1
            e = {"id": self._n, "t": round(self.clock(), 3), **entry, "label": label if self.mode == "keep" else ""}
            if message:
                e["message"] = message[:300]
            if self.mode == "keep":
                self._dirty = True
            self._items.append(e)
            return dict(e)

    def remove(self, n: int) -> bool:
        with self._lock:
            for e in self._items:
                if e["id"] == n:
                    self._items.remove(e)
                    self._dirty = self.mode == "keep"
                    return True
        return False

    def clear(self) -> int:
        with self._lock:
            n = len(self._items)
            self._items.clear()
            self._dirty = self.mode == "keep"
        return n

    def flush(self) -> bool:
        """``keep``：有改過就整份原子寫一次（tmp＋os.replace、UTF-8、最多 history_size 筆）。"""
        with self._io:
            with self._lock:
                if self.mode != "keep" or not self._dirty:
                    return False
                lines = [json.dumps({k: e.get(k, "") for k in FILE_FIELDS}, ensure_ascii=False) for e in self._items]
                self._dirty = False
            try:
                _atomic_write(self.path, "".join(x + "\n" for x in lines))
            except OSError:
                log.warning("紀錄檔寫不進去（之後再試）")
                with self._lock:
                    self._dirty = True
                return False
        return True

    # ---- 讀
    def entries(self, kind: str | None = None, limit: int | None = None,
                skip_types: tuple[str, ...] = ()) -> list[dict[str, Any]]:
        """新的在前面。"""
        with self._lock:
            out = [dict(e) for e in reversed(self._items)
                   if (kind is None or e["kind"] == kind) and e.get("type") not in skip_types]
        return out[:limit] if limit else out

    def __len__(self) -> int:
        return len(self._items)


def _clean(line: str) -> dict[str, Any] | None:
    """檔案裡的一行 → 一筆（欄位不對、型別不對就丟掉；只收我們自己寫的那幾個欄位）。"""
    try:
        raw = json.loads(line)
    except ValueError:
        return None
    if not isinstance(raw, dict) or raw.get("kind") not in KINDS or raw.get("result") not in RESULTS:
        return None
    t = raw.get("t")
    if not isinstance(t, (int, float)) or isinstance(t, bool):
        return None
    e: dict[str, Any] = {"t": float(t)}
    for k in FILE_FIELDS[1:]:
        v = raw.get(k, "")
        e[k] = v[:80] if isinstance(v, str) else ""
    return e


# ================================================================ log 只寫 id

URL_RE = re.compile(r"\b[a-z][a-z0-9+.-]{1,15}://[^\s'\"<>()\]]+", re.I)
PATH_RES = (
    re.compile(r"(?<![\w%])[A-Za-z]:[\\/][^\s'\"<>|,)\]]*"),                      # C:\… C:/…
    re.compile(r"\\\\[^\s\\'\"]+\\[^\s'\"<>|,)\]]*"),                             # \\server\share
    re.compile(r"(?<![\w.])(?:/home|/Users|/root|/mnt|/media|/var/folders)/[^\s'\"<>|,)\]]*"),
    re.compile(r"(?<![\w%])~[\\/][^\s'\"<>|,)\]]*"),
)
NAME, URL, PATH, ARG, ACTION = "‹名字›", "‹網址›", "‹路徑›", "‹參數›", "‹動作›"
# 「做了什麼」的那幾行（logger、訊息樣板的開頭）：log_actions = false／history = "off" 時不寫（錯誤照寫）
ACTIVITY = (
    ("gesture_toy.actions", "動作 "),
    ("gesture_toy.runtime", "動作 "),
    ("gesture_toy.runtime", "%s%s被略過"),
    ("gesture_toy.platform.dryrun", ""),
    ("gesture_toy.platform.mouse", ""),
    ("gesture_toy.media.controller", "媒體 "),
    ("gesture_toy.media.skip", "按了"),
)


def _alternation(words: Iterable[str]) -> re.Pattern | None:
    """一串字 → 一個 regex（長的先）。英數的字要整個字才算（參數 ``log`` 不能吃掉 ``catalog``）；中文沒有字的邊界，照字比。"""
    ws = sorted({w for w in words if w}, key=len, reverse=True)
    parts = [rf"(?<![\w.-]){re.escape(w)}(?![\w-])" if re.fullmatch(r"[\w.-]+", w, re.ASCII) else re.escape(w) for w in ws]
    return re.compile("|".join(parts)) if parts else None


def _id_pattern(ids: Iterable[str]) -> re.Pattern | None:
    ws = sorted({i for i in ids if i}, key=len, reverse=True)
    return re.compile(r"(?<![\w.-])(?:" + "|".join(re.escape(i) for i in ws) + r")(?![\w-]|\.\w)") if ws else None


class Redactor(logging.Filter):
    """掛在 log handler 上：寫出去之前把名字、網址、路徑、指令的參數拿掉，只留 id（8.1）。

    只改**參數**（``%s`` 帶進來的字、例外的內容），不改訊息的樣板（樣板是程式裡寫死的字，不會有你的資料）；沒有參數的訊息整句掃。
    設定換了就 :meth:`update`（:class:`HistoryExt` 在建立與 ``on_config`` 時叫）。"""

    def __init__(self) -> None:
        super().__init__("")
        self._words: dict[str, str] = {}
        self._literal: re.Pattern | None = None
        self._ids: re.Pattern | None = None
        self._idset: frozenset[str] = frozenset()
        self._quiet: re.Pattern | None = None   # no_history 的動作 id
        self.actions_on = True

    def update(self, cfg: "Config", extra_names: Iterable[str] = ()) -> None:
        words: dict[str, str] = {}

        def put(text: Any, token: str, minimum: int = 2) -> None:
            if isinstance(text, str) and len(text.strip()) >= minimum:
                words.setdefault(text.strip(), token)

        for a in cfg.actions.values():
            if a.builtin:
                continue   # GestureToy 出貨的名字（「瀏覽器」「下一首」）不是你的資料；你改過的名字在下面
            put(a.url, URL)
            put(a.path, PATH)
            put(a.cwd, PATH)
            for arg in a.argv[1:]:
                put(arg, ARG)
            if a.argv and ("/" in a.argv[0] or "\\" in a.argv[0]):
                put(a.argv[0], PATH)
            put(a.label, NAME)
            put(a.hint, NAME, 4)
            put(a.profile, NAME)
        kits = getattr(cfg, "kits", None)
        for item in (getattr(kits, "items", None) or {}).values():   # [kits.item."<id>"] 你自己取的名字、說明
            if isinstance(item, dict):
                put(item.get("label"), NAME)
                put(item.get("hint"), NAME, 4)
        for n in extra_names:
            put(n, NAME)
        ids = [a.id for a in cfg.actions.values()]
        quiet = [a.id for a in cfg.actions.values() if a.no_history]
        self._words, self._literal = words, _alternation(words)
        self._idset = frozenset(ids)
        self._ids, self._quiet = _id_pattern(ids), _id_pattern(quiet)
        self.actions_on = logs_actions(cfg.privacy)

    # ---- 字
    def scrub(self, text: str) -> str:
        """一段字：設定裡的名字、網址、路徑、參數 → 記號；再掃一般的網址、路徑。"""
        lit = self._literal
        if lit is not None:
            words = self._words
            text = lit.sub(lambda m: words.get(m.group(0), NAME), text)
        text = URL_RE.sub(URL, text)
        for rx in PATH_RES:
            text = rx.sub(PATH, text)
        return text

    def _activity(self, record: logging.LogRecord) -> bool:
        msg = record.msg if isinstance(record.msg, str) else ""
        return any(record.name == name and msg.startswith(prefix) for name, prefix in ACTIVITY)

    @staticmethod
    def _args(record: logging.LogRecord) -> tuple:
        a = record.args
        if not a:
            return ()
        return tuple(a.values()) if isinstance(a, dict) else a if isinstance(a, tuple) else (a,)

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: A003 — logging.Filter 的名字
        quiet = self._quiet
        if record.levelno < logging.WARNING:
            if not self.actions_on and self._activity(record):
                return False
            # no_history 的工具：提到它的那一行（INFO 以下）整行不寫
            if quiet is not None and any(quiet.search(str(a)) for a in self._args(record)
                                         if isinstance(a, (str, tuple, list))):
                return False
        hide = record.levelno >= logging.WARNING
        idp = (self._ids if not self.actions_on else quiet) if hide else None

        def clean(v: Any) -> Any:
            if v is None or isinstance(v, (bool, int, float)):
                return v
            if isinstance(v, str) and v in self._idset:   # 一個動作 id（「動作 %s」）：id 照寫，就算它剛好跟某個參數同一個字
                return ACTION if idp is not None and idp.fullmatch(v) else v
            s = self.scrub(str(v))
            return idp.sub(ACTION, s) if idp is not None else s

        if record.args:
            if isinstance(record.args, dict):
                record.args = {k: clean(v) for k, v in record.args.items()}
            else:
                record.args = tuple(clean(a) for a in self._args(record))
        elif isinstance(record.msg, str) and record.msg:
            record.msg = clean(record.msg)
        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = clean(record.exc_text)
            record.exc_info = None   # 已經是乾淨的字：formatter 不要再印一次原文
        return True


REDACTOR = Redactor()   # __main__ 掛在每一個 handler 上；HistoryExt 換設定時更新


def install(handler: logging.Handler) -> logging.Handler:
    """``__main__._setup_logging``：每一個 handler（檔案、主控台）寫出去之前都過 :data:`REDACTOR`。"""
    handler.addFilter(REDACTOR)
    return handler


def purge_logs(folder: Path) -> int:
    """清空 GestureToy 自己的 log：開著的那一個（root 的 FileHandler）在它的鎖裡截成 0，其他（輪替的舊檔、crash.txt）刪掉。
    只動 ``folder`` 裡固定的檔名。回傳清了幾個檔。"""
    folder = Path(folder).resolve()
    done: set[Path] = set()
    for h in list(logging.getLogger().handlers):
        if not isinstance(h, logging.FileHandler):
            continue
        p = Path(h.baseFilename).resolve()
        if p.parent != folder or not p.name.startswith(LOG_NAME):
            continue
        h.acquire()
        try:
            if h.stream is not None:
                h.stream.flush()
                h.stream.seek(0)
                h.stream.truncate()
            elif p.exists():
                p.write_bytes(b"")
        except (OSError, ValueError):
            log.warning("log 檔清不掉")
        finally:
            h.release()
        done.add(p)
    if folder.is_dir():
        for f in folder.iterdir():
            r = f.resolve()
            if r in done or not f.is_file():
                continue
            if f.name.startswith(LOG_NAME) or f.name in LOG_EXTRA:
                if _unlink(f):
                    done.add(r)
    return len(done)


# ================================================================ 首次導覽

class Onboarding:
    """``onboarding.json``：``{"state": new|started|done|skipped, "step": 0～3, "t": 時間}``（原子寫、UTF-8）。"""

    def __init__(self, path: Path, clock: Callable[[], float] = time.time) -> None:
        self.path = path
        self.clock = clock
        self.state, self.step = "new", 0
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            raw = {}
        if isinstance(raw, dict) and raw.get("state") in ONBOARDING_STATES:
            self.state = raw["state"]
            s = raw.get("step")
            self.step = s if isinstance(s, int) and not isinstance(s, bool) and 0 <= s < ONBOARDING_STEPS else 0

    def due(self, fresh: bool) -> bool:
        """要不要自己出現：走到一半的（started）一定；沒看過的只有全新的設定資料夾（``fresh``）。升級的人不會被打斷。"""
        return self.state == "started" or (self.state == "new" and fresh)

    def mark(self, state: str, step: int | None = None) -> None:
        self.state = state
        if step is not None:
            self.step = step
        try:
            _atomic_write(self.path, json.dumps({"state": self.state, "step": self.step, "t": round(self.clock())},
                                                ensure_ascii=False) + "\n")
        except OSError:
            log.warning("導覽的狀態存不了")

    def public(self, fresh: bool) -> dict[str, Any]:
        return {"show": self.due(fresh), "state": self.state, "step": self.step}


# ================================================================ 「不是我要的」

def binding_key(cfg: "Config", gesture: str, hand: str | None) -> str | None:
    """這個手勢（這隻手比的）是哪一條綁定觸發的：先 ``<手>.<手勢>`` 再不分手（跟 ``Config.resolve_binding`` 同一個順序）。"""
    from .gestures import registry

    gid = registry.canonical(gesture)
    if hand in registry.HANDS and cfg.bindings.get(f"{hand}.{gid}"):
        return f"{hand}.{gid}"
    return gid if cfg.bindings.get(gid) else None


def fixes(cfg: "Config", gesture: str, hand: str | None, params: dict | None) -> list[dict[str, Any]]:
    """「不是我要的」：這個手勢可以怎麼改，每一種是一批設定的修改（``ops``，網頁送 ``/api/settings/apply``）。

    - ``dull``：調鈍一級（``controls.sensitivity`` 的三段：靈 → 一般 → 鈍；四個滑動是整體的靈敏度）；已經最鈍就沒有。
    - ``hand``：只認左手／右手（綁的是不分手的、而且不是雙手的手勢）。
    - ``unbind``：拿掉這個手勢的綁定。
    ``params``＝手勢庫目錄裡這個手勢的預設參數（``None``＝不知道：不給「調鈍」）。"""
    from . import controls
    from .gestures import registry

    key = binding_key(cfg, gesture, hand)
    if key is None:
        return []
    gid = registry.canonical(gesture)
    action = cfg.bindings[key]
    out: list[dict[str, Any]] = []
    if params is not None:
        info = controls.sensitivity(gid, params, cfg.gesture_params.get(gid), cfg.detector.sensitivity)
        nxt = {"sharp": "normal", "normal": "dull", "custom": "dull"}.get(info["level"]) if info else None
        op = controls.sensitivity_op(gid, nxt, params, cfg.detector.sensitivity) if nxt else None
        if op is not None:
            labels = info["labels"]
            now = labels.get(info["level"], "自己寫的數字")
            note = f"四個滑動一起調：{now} → {labels[nxt]}" if info["global"] else f"{now} → {labels[nxt]}"
            out.append({"kind": "dull", "label": "調鈍一點", "note": note, "ops": [op]})
    if key == gid and not gid.startswith("two."):
        for h in registry.HANDS:
            out.append({"kind": "hand", "hand": h, "label": f"只認{HAND_WORD[h]}",
                        "ops": [{"op": "set_bindings", "bindings": {gid: None, f"{h}.{gid}": action}}]})
    out.append({"kind": "unbind", "label": "拿掉這個手勢", "ops": [{"op": "set_bindings", "bindings": {key: None}}]})
    return out


# ================================================================ 接進 runtime（hooks.Extension）

class HistoryExt(Extension):
    """記最近做了什麼（``after_action``）、剛剛發生什麼（``gesture``、``miss`` 事件）；導覽開著時手勢不執行。"""

    SKIP_WHY = {"onboarding": "導覽開著：手勢只顯示、不執行"}
    ROUTES = (
        (("GET",), "/list", "只讀：記憶體裡的紀錄（只有 id、結果、原因的代號）＋每個手勢「不是我要的」可以怎麼改"
                            "（一批設定的修改，網頁照樣送 /api/settings/apply）；不收參數、不寫檔、不執行"),
        (("POST",), "/remove", "只收一筆紀錄的編號（整數）：從記憶體與 history.jsonl 拿掉那一筆；不收路徑、不執行"),
        (("POST",), "/clear", "不收任何參數：清掉紀錄（記憶體與 history.jsonl）"),
        (("POST",), "/purge", "不收任何參數：「清除紀錄與 log」＝清紀錄、刪 usage.json、清空 GestureToy 自己的 log 檔"
                              "（只在本機狀態的 logs/、固定的檔名）"),
        (("POST",), "/onboarding", "只收固定的 op（open｜step｜done｜skip｜close）與 0～3 的步數：寫 onboarding.json；"
                                   "導覽開著時手勢只顯示、不執行"),
    )

    def __init__(self, rt: Any) -> None:
        super().__init__(rt)
        cfg = rt.config
        self.store = Store(paths.history_file(), cfg.privacy)
        self.onboarding = Onboarding(paths.onboarding_file())
        self.guiding = 0.0            # 導覽開著（monotonic 的開始時間；0＝沒開）
        self._alone_since = 0.0
        self._flushed = 0.0
        self._update_redactor(cfg)
        hub = getattr(rt, "hub", None)
        if hub is not None and hasattr(hub, "listen"):
            hub.listen(self._on_event)

    # ---- 生命週期
    def on_config(self, new: "Config", old: "Config") -> None:
        if new.privacy != old.privacy:
            self.store.configure(new.privacy)
            if new.privacy.history == "off" and old.privacy.history != "off":
                self._publish({"op": "clear"})
        self._update_redactor(new)

    def poll(self, now: float) -> None:
        if now - self._flushed >= FLUSH_EVERY:
            self._flushed = now
            self.store.flush()
        if self.guiding:
            alone = getattr(self.rt.hub, "client_count", 1) == 0
            if alone and not self._alone_since:
                self._alone_since = now
            elif not alone:
                self._alone_since = 0.0
            if now - self.guiding > GUIDE_TIMEOUT or (self._alone_since and now - self._alone_since > GUIDE_ALONE):
                self.guiding = 0.0
                self._alone_since = 0.0

    def shutdown(self) -> None:
        self.store.flush()

    def _update_redactor(self, cfg: "Config") -> None:
        custom = getattr(getattr(self.rt, "engine", None), "custom", None) or {}
        REDACTOR.update(cfg, [getattr(g, "name", "") for g in custom.values()])

    # ---- 給網頁
    def fresh(self) -> bool:
        """全新的設定資料夾：種子才有的 ``[kits] choose = true``（還沒選過要放哪幾組）。"""
        kits = getattr(self.rt.config, "kits", None)
        return bool(getattr(kits, "choose", False))

    def public(self) -> dict[str, Any]:
        p = self.rt.config.privacy
        recent = [self._out(e) for e in self.store.entries("action", RECENT_N, NOT_RECENT)]
        return {"mode": p.history, "size": p.history_size, "show_recent": p.show_recent, "log_actions": p.log_actions,
                "count": len(self.store), "recent": recent, "onboarding": self.onboarding.public(self.fresh())}

    def _out(self, e: dict[str, Any]) -> dict[str, Any]:
        """給網頁的一筆：加上原因的人話（手勢沒執行的代號 → runtime 的 SKIP_WHY；沒滑成的字在網頁那一邊）。"""
        out = dict(e)
        if e["kind"] == "gesture" and e.get("reason") and hasattr(self.rt, "skip_text"):
            out["why"] = self.rt.skip_text(e["reason"])
        return out

    def listing(self) -> dict[str, Any]:
        cfg = self.rt.config
        entries = [self._out(e) for e in self.store.entries()]
        params: dict[str, dict] = {}
        try:
            params = {g["id"]: g.get("params", {}) for g in self.rt.gestures_public()["gestures"]}
        except Exception:  # noqa: BLE001 — 讀不到手勢目錄：只是不給「調鈍」
            log.debug("手勢目錄讀不到", exc_info=True)
        fx: dict[str, list] = {}
        for e in entries:
            if e["kind"] == "action" or not e.get("gesture"):
                continue
            k = f"{e.get('hand') or ''}|{e['gesture']}"
            if k not in fx:
                fx[k] = fixes(cfg, e["gesture"], e.get("hand") or None, params.get(e["gesture"]))
        return {"mode": cfg.privacy.history, "size": cfg.privacy.history_size, "entries": entries, "fixes": fx}

    # ---- 記
    def _publish(self, ev: dict[str, Any]) -> None:
        self.rt.hub.publish({"type": "history", **ev})

    def _add(self, entry: dict[str, Any], label: str = "", message: str = "") -> None:
        e = self.store.add(entry, label, message)
        if e is None:
            return
        self._publish({"op": "add", "entry": self._out(e)})

    def _quiet(self, action_id: str | None) -> bool:
        a = self.rt.config.action(action_id) if action_id else None
        return bool(a is not None and a.no_history)

    def after_action(self, result: "ActionResult", source: str) -> None:
        if self._quiet(result.action_id):
            return
        res = "ok" if result.ok else "skipped" if result.skipped else "err"
        self._add({"kind": "action", "action": result.action_id, "type": result.action_type, "gesture": "",
                   "hand": "", "source": source, "result": res, "reason": ""},
                  label=result.label, message=result.message if res != "ok" else "")

    def _on_event(self, ev: dict[str, Any]) -> None:
        """EventHub 的每一個事件（任何執行緒、鏡頭也是）：只挑手勢與沒滑成的，不做 I/O。"""
        kind = ev.get("type")
        if kind == "gesture":
            if ev.get("practice"):
                return  # 練習場：只是練習
            action = ev.get("action") or ""
            if self._quiet(action):
                return
            reason = ev.get("suppressed") or ""
            res = "unbound" if not action else "suppressed" if reason else "ran"
            self._add({"kind": "gesture", "action": action, "type": "", "gesture": str(ev.get("gesture") or ""),
                       "hand": ev.get("hand") or "", "source": ev.get("source") or "", "result": res,
                       "reason": str(reason)}, label=str(ev.get("label") or ""))
        elif kind == "miss":
            reason, d, hand = ev.get("reason"), ev.get("direction"), ev.get("hand")
            if reason not in MISS_KEPT or d not in SWIPE_DIRS:
                return
            gesture = f"motion.swipe_{d}"
            if not self.rt.config.resolve_binding(gesture, hand):
                return  # 沒綁的方向：沒滑成也無所謂
            self._add({"kind": "miss", "action": "", "type": "", "gesture": gesture, "hand": hand or "",
                       "source": "gesture", "result": "missed", "reason": reason})

    # ---- 刪、清
    def remove(self, n: int) -> bool:
        ok = self.store.remove(n)
        if ok:
            self.store.flush()
            self._publish({"op": "remove", "id": n})
        return ok

    def clear(self) -> int:
        n = self.store.clear()
        self.store.flush()
        self._publish({"op": "clear"})
        return n

    def purge(self) -> dict[str, Any]:
        """「清除紀錄與 log」：紀錄（記憶體與檔）、使用次數、log 檔。"""
        n = self.store.clear()
        self.store.flush()
        files = 0
        for f in (paths.history_file(), paths.usage_file()):
            if self.store.mode == "keep" and f == paths.history_file():
                continue   # 一直記著：剛剛寫了一份空的
            for p in (f, f.with_name(f.name + ".tmp")):
                files += _unlink(p)
        logs = purge_logs(Path(self.rt.home) / LOG_DIR)
        self._publish({"op": "clear"})
        log.info("清除紀錄與 log：%d 筆紀錄、%d 個 log 檔", n, logs)
        return {"entries": n, "files": files, "logs": logs}

    # ---- 導覽
    def guide(self, op: str, step: int | None = None) -> dict[str, Any]:
        ob = self.onboarding
        if op == "open":
            self.guiding = time.monotonic()
            self._alone_since = 0.0
            if ob.state == "new" and self.fresh():
                ob.mark("started", 0)
        elif op == "step":
            if ob.state == "started" and step is not None:
                ob.mark("started", step)
        elif op in ("done", "skip"):
            self.guiding = 0.0
            ob.mark("done" if op == "done" else "skipped", step)
        elif op == "close":
            self.guiding = 0.0
        return ob.public(self.fresh())

    def skip_reason(self, action_id: str | None, source: str, hand: str | None) -> str | None:
        if self.guiding and source != "simulate":
            return "onboarding"
        return None

    # ---- 路由
    def routes(self, router: Any, kit: Any) -> None:
        from fastapi import Request

        async def listing() -> dict:
            return await kit.threadpool(self.listing)

        async def remove(request: Request) -> dict:
            body = await kit.json(request)
            if set(body) - {"id"}:
                raise kit.HTTPException(status_code=422, detail=f"unknown fields: {sorted(set(body) - {'id'})}")
            n = body.get("id")
            if not isinstance(n, int) or isinstance(n, bool):
                raise kit.HTTPException(status_code=422, detail="id 要是紀錄的編號（整數）")
            if not await kit.threadpool(self.remove, n):
                raise kit.HTTPException(status_code=404, detail="沒有這一筆（可能已經刪掉了）")
            return {"ok": True}

        async def clear(request: Request) -> dict:
            if await kit.json(request):
                raise kit.HTTPException(status_code=422, detail="這個端點不收任何參數")
            return {"ok": True, "entries": await kit.threadpool(self.clear)}

        async def purge(request: Request) -> dict:
            if await kit.json(request):
                raise kit.HTTPException(status_code=422, detail="這個端點不收任何參數")
            return {"ok": True, **(await kit.threadpool(self.purge))}

        async def onboarding(request: Request) -> dict:
            body = await kit.json(request)
            if set(body) - {"op", "step"}:
                raise kit.HTTPException(status_code=422, detail=f"unknown fields: {sorted(set(body) - {'op', 'step'})}")
            op, step = body.get("op"), body.get("step")
            if op not in ONBOARDING_OPS:
                raise kit.HTTPException(status_code=422, detail=f"op 只能是 {' | '.join(ONBOARDING_OPS)}")
            if step is not None and (not isinstance(step, int) or isinstance(step, bool)
                                     or not 0 <= step < ONBOARDING_STEPS):
                raise kit.HTTPException(status_code=422, detail=f"step 要是 0～{ONBOARDING_STEPS - 1}")
            return await kit.threadpool(self.guide, op, step)

        # 這支有 from __future__ import annotations：註記是字串，FastAPI 要真的 Request 型別才知道要把請求給它
        for fn in (remove, clear, purge, onboarding):
            fn.__annotations__["request"] = Request
        for fn in (listing, remove, clear, purge, onboarding):
            fn.__annotations__["return"] = dict
        router.get("/list")(listing)
        router.post("/remove")(remove)
        router.post("/clear")(clear)
        router.post("/purge")(purge)
        router.post("/onboarding")(onboarding)


def make(rt: Any) -> Extension:
    return HistoryExt(rt)
