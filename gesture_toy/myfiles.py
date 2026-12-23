"""我的東西：連結與檔案（**P9**）。

設計：docs/plans/v040-experience.md 第 7 節；約定：docs/plans/v040-contract.md「P9」；安全：docs/security.md「我的東西」。
（不叫 library：``gestures/library/`` 是手勢庫，``tests/test_library_*.py`` 是它的測試，名字撞了會看錯。）

一個概念一個地方：

- **放在哪**：``paths.files_dir()``（%APPDATA%\\GestureToy\\files，**不是**安裝資料夾：升級會整個換掉）。一個工具一個資料夾：
  ``files/<動作 id>/<檔名>``。設定檔寫 ``path = "@files/<資料夾>/<檔名>"``（:data:`FILES_PREFIX`）、``source``＝從哪裡複製來的。
  ``@files/…`` 怎麼解析、什麼樣算合格只在這裡（:func:`split_ref`、:func:`resolve`；``config.py`` 的驗證器與 ``expand_path`` 叫它們）：
  剛好兩段、資料夾跟動作 id 同一套字、檔名一定是 :func:`safe_name` 洗過的樣子、``..`` 一律拒絕、解析後一定在 ``files_dir()`` 裡。
- **路徑不從網頁請求來**（7.6）：選檔視窗（``POST /api/myfiles/pick``，server 這邊開系統的視窗）或原生視窗的拖放（pywebview 的
  ``drop`` 事件：完整路徑只在 Python 這一側拿得到）只給網頁一張**一次性的票**（:class:`Tickets`：5 分鐘、用一次就丟）；複製、取代、
  匯入都只收票。**沒有任何端點收路徑來讀或複製**：每一條路由只收寫明的欄位（:func:`_only`，``tests/test_myfiles.py`` 釘住）。
- **複製**（:func:`copy_file`）：Python 自己一塊一塊讀寫（不叫 shell、不解壓縮、不執行、不讀內容）、有上限、可以取消、
  先寫 ``.gt-part-*.tmp`` 再改名（中途取消、失敗不留半個檔）、複製前先看剩多少空間；Windows 的下載標記（``Zone.Identifier``）
  一起帶過去（``platform/motw.py``），SmartScreen 照樣會擋下載來的程式。
- **會執行的檔案**（:data:`EXEC_EXTS`，一張表）：要複製得帶 ``exec_ok``（畫面上多勾一行「我知道這是一個程式，按了就會執行」）；
  加的時候絕不執行、不開。
- **拿掉**：刪掉的檔先進 ``files/.trash/<時間>-<亂數>/<資料夾>/<檔名>``，30 天後（或按「清空」）才真的刪；還原舊的備份、設定又指到它時
  自己搬回來（:meth:`MyFilesExt.on_config`）——所以「備份只備份設定檔」也不會讓參照斷掉。
- **匯出／匯入連檔案一起**（.zip）：``actions.toml``＋用到的 ``files/``＋用到的自己上傳的圖示＋自己錄的手勢。匯入的 .zip 也是用票
  選的；任何一個項目跑出資料夾（``../``、絕對路徑、磁碟代號）整包拒絕；每個檔名都洗過、目的地一定在 ``files_dir()`` 裡；
  總大小超過 :data:`IMPORT_SOFT` 要再確認、超過 :data:`IMPORT_HARD` 不收。設定的部分走 ``settings.Store.apply_import``（同一個驗證器、版本、備份）。
- **log 只寫動作 id**（P11 的 ``history.Redactor`` 也會洗）：不寫檔名、路徑；``no_history`` 的工具提到它的那一行由 Redactor 拿掉。
- 測試與 dry-run：沒有原生的選檔視窗時，``GESTURE_TOY_FAKE_PICK``（**只在 dry-run** 有用）指到一個文字檔，裡面那一行就是
  「人在選檔視窗選了什麼」（空的＝取消）。端到端測試靠它；真的 Windows 一律是系統的視窗。
"""

from __future__ import annotations

import datetime as _dt
import json
import logging
import os
import re
import secrets
import shutil
import stat as statmod
import tempfile
import threading
import time
import unicodedata
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from . import paths
from .hooks import Extension

if TYPE_CHECKING:
    from .config import Action, Config

log = logging.getLogger(__name__)

FILES_PREFIX = "@files/"
TRASH_NAME = ".trash"
PART_PREFIX = ".gt-part-"           # 複製中的暫存檔（同一個資料夾裡；改名才算數）
FOLDER_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")   # 跟 config.ID_RE 同一套字（資料夾＝動作 id）
TICKET_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
STAMP_RE = re.compile(r"^(\d{8}-\d{6})-[0-9a-f]+$")
MB = 1024 * 1024
GB = 1024 * MB
MAX_NAME = 120                      # 檔名最長幾個字（中文照留）
WARN_BYTES = 50 * MB                # 超過：先說一聲（複製要一點時間、也佔一樣多的空間）
LINK_BYTES = 500 * MB               # 超過：預設改成「只連過去」
MAX_COPY = 2 * GB                   # 超過：不複製（只能連過去）
IMPORT_SOFT = 1 * GB                # 匯入的 .zip 解開超過：要再確認
IMPORT_HARD = 4 * GB                # 超過：不收
IMPORT_ENTRIES = 5000               # .zip 裡最多幾個項目
SPACE_MARGIN = 64 * MB              # 複製完至少還要剩這麼多
TICKET_TTL = 300.0                  # 票的壽命（秒）
TRASH_DAYS = 30
CHUNK = 1024 * 1024
PROGRESS_EVERY = 0.2                # 進度事件最多幾秒一次
CHECK_EVERY = 10.0                  # 「找不到檔案」多久重看一次
PURGE_EVERY = 6 * 3600.0
PICK_KINDS = ("file", "folder", "program", "import")
FAKE_PICK_ENV = "GESTURE_TOY_FAKE_PICK"
MISSING_TEXT = "找不到檔案：到 設定 → 我的東西 重新選一次"

# 會執行的檔案（一張表，7.3）：點了就會跑程式、腳本、安裝、改登錄檔、開捷徑指到的東西
EXEC_EXTS = frozenset({
    ".exe", ".com", ".scr", ".pif", ".cpl", ".msi", ".msp", ".msc", ".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".vbe",
    ".js", ".jse", ".wsf", ".wsh", ".hta", ".reg", ".lnk", ".url", ".jar", ".appref-ms", ".application", ".scf",
    ".inf", ".gadget", ".sh",
})
# 圖示照副檔名（icons.js 裡有的名字）；程式＝terminal、資料夾＝folder、其他＝note
KIND_ICONS: dict[str, tuple[str, ...]] = {
    "note": (".doc", ".docx", ".odt", ".rtf", ".txt", ".md", ".pages"),
    "grid": (".xls", ".xlsx", ".xlsm", ".csv", ".ods", ".numbers"),
    "slides": (".ppt", ".pptx", ".odp", ".key"),
    "book": (".pdf", ".epub"),
    "image": (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".heic", ".svg", ".tif", ".tiff"),
    "video": (".mp4", ".mkv", ".mov", ".avi", ".webm", ".wmv", ".m4v"),
    "music": (".mp3", ".m4a", ".flac", ".wav", ".ogg", ".aac", ".wma", ".m3u", ".m3u8"),
    "box": (".zip", ".7z", ".rar", ".tar", ".gz", ".bz2", ".xz"),
    "code": (".py", ".html", ".htm", ".css", ".json", ".xml", ".yml", ".yaml", ".toml", ".ts", ".java", ".c", ".cpp",
             ".h", ".go", ".rs", ".ipynb", ".ini"),
}
# Windows 的保留名（加任何副檔名都一樣是裝置）
RESERVED = frozenset({"con", "prn", "aux", "nul", "conin$", "conout$", *(f"com{i}" for i in range(1, 10)),
                      *(f"lpt{i}" for i in range(1, 10))})
_BAD_CHARS = set('<>:"|?*')


class MyFilesError(Exception):
    """給人看的一句話＋HTTP 狀態＋給網頁分辨的代號。"""

    def __init__(self, message: str, status: int = 422, code: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


class Cancelled(MyFilesError):
    def __init__(self) -> None:
        super().__init__("取消了：沒有留下任何檔案", 409, "cancelled")


# ---------------------------------------------------------------- 檔名與 @files/ 參照（驗證器也用）

def safe_name(name: Any) -> str:
    """檔名清理：拿掉路徑、控制字元（含看不見的方向字元）、Windows 不收的字、結尾的點與空白、保留名；最長 120 字；中文照留。"""
    text = unicodedata.normalize("NFC", str(name or ""))
    text = re.split(r"[\\/]", text)[-1]
    text = "".join(ch for ch in text if ch not in _BAD_CHARS and unicodedata.category(ch) not in ("Cc", "Cf"))
    text = text.strip().rstrip(". ")
    if not text or set(text) <= {"."}:
        text = "file"
    if text.split(".")[0].strip().lower() in RESERVED or text.startswith(PART_PREFIX):
        text = "_" + text
    if len(text) > MAX_NAME:
        stem, ext = os.path.splitext(text)
        ext = ext if 1 < len(ext) <= 20 else ""
        text = stem[:MAX_NAME - len(ext)].rstrip(". ") + ext
    return text


def is_ref(path: Any) -> bool:
    """設定檔的 ``path`` 是不是「我的東西」的參照（``@files/…``；手寫成反斜線也算，交給驗證器說它哪裡不對）。"""
    return isinstance(path, str) and path[:7].lower() in ("@files/", "@files\\")


def split_ref(ref: str) -> tuple[str, str]:
    """``@files/<資料夾>/<檔名>`` → (資料夾, 檔名)。不合格丟 ``ValueError``（人話）。"""
    if not is_ref(ref) or not ref.startswith(FILES_PREFIX):
        raise ValueError("「我的東西」的檔案要寫成 @files/<動作 id>/<檔名>（斜線用 /）")
    parts = ref[len(FILES_PREFIX):].replace("\\", "/").split("/")
    if any(p in ("..", ".") for p in parts):
        raise ValueError("@files/ 後面不能有 .. 或 .（一定要在「我的東西」的資料夾裡）")
    if len(parts) != 2 or not all(parts):
        raise ValueError("要寫成 @files/<動作 id>/<檔名>（剛好兩段）")
    folder, name = parts
    if not FOLDER_RE.match(folder) or folder.endswith("."):
        raise ValueError(f"資料夾名稱 {folder!r} 不合格：小寫英數與 . _ -，跟動作 id 一樣（不能用 . 結尾）")
    if name != safe_name(name):
        raise ValueError(f"檔名 {name!r} 不合格（不能有 \\ / : * ? \" < > |、控制字元、結尾的點或空白、"
                         f"CON 之類的保留名，最多 {MAX_NAME} 字）")
    return folder, name


def ref_problem(ref: str) -> str | None:
    """驗證器用：合格＝None，不合格＝一句話。"""
    try:
        split_ref(ref)
    except ValueError as exc:
        return str(exc)
    return None


def make_ref(folder: str, name: str) -> str:
    return f"{FILES_PREFIX}{folder}/{name}"


def _inside(path: Path, root: Path) -> bool:
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
    except (ValueError, OSError):
        return False
    return True


def resolve(ref: str, root: Path | None = None) -> Path:
    """``@files/…`` → 真的檔案位置；一定在 ``files_dir()`` 裡（跟圖示、備份同一套檢查），不在就丟 ``ValueError``。"""
    folder, name = split_ref(ref)
    base = Path(root) if root is not None else paths.files_dir()
    p = base / folder / name
    if not _inside(p, base) or _inside(p, base / TRASH_NAME):
        raise ValueError("@files/ 解析出來跑到「我的東西」的資料夾外面了")
    return p


def is_exec(name: str) -> bool:
    return os.path.splitext(str(name))[1].lower() in EXEC_EXTS


def kind_icon(name: str, folder: bool = False) -> str:
    if folder:
        return "folder"
    ext = os.path.splitext(str(name))[1].lower()
    if ext in EXEC_EXTS:
        return "terminal"
    for icon, exts in KIND_ICONS.items():
        if ext in exts:
            return icon
    return "note"


def size_text(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < MB:
        return f"{n / 1024:.0f} KB"
    if n < GB:
        return f"{n / MB:.1f} MB".replace(".0 MB", " MB")
    return f"{n / GB:.2f} GB".replace(".00 GB", " GB")


# ---------------------------------------------------------------- 票

@dataclass
class Ticket:
    path: Path
    kind: str         # file｜folder
    purpose: str      # file（加進來、取代）｜import（匯入的 .zip）
    origin: str       # file｜program｜folder｜drop｜import：從哪裡選的
    at: float


class Tickets:
    """一次性的票：選檔視窗或拖放選過的路徑只在這裡（記憶體），網頁拿到的是一串亂數。5 分鐘、用一次就丟。

    ``peek`` 只看（匯入前先預覽、複製前先檢查程式要不要確認、空間夠不夠）；``take`` 才把票用掉（真的複製、解開的那一下）。"""

    def __init__(self, ttl: float = TICKET_TTL, clock: Callable[[], float] = time.monotonic) -> None:
        self.ttl = ttl
        self.clock = clock
        self._lock = threading.Lock()
        self._t: dict[str, Ticket] = {}

    def issue(self, path: Path, kind: str, purpose: str, origin: str) -> str:
        token = secrets.token_urlsafe(18)
        with self._lock:
            self._sweep()
            self._t[token] = Ticket(Path(path), kind, purpose, origin, self.clock())
        return token

    def _sweep(self) -> None:
        now = self.clock()
        for k in [k for k, t in self._t.items() if now - t.at > self.ttl]:
            del self._t[k]

    def _get(self, token: Any, purpose: str, take: bool) -> Ticket:
        if not isinstance(token, str) or not TICKET_RE.match(token):
            raise MyFilesError("少了票：請用「選檔案」選一次（GestureToy 不收網頁送來的路徑）", 422, "ticket")
        with self._lock:
            self._sweep()
            t = self._t.get(token)
            if t is None:
                raise MyFilesError("這張票用過了或過期了（5 分鐘）：再選一次檔案", 410, "ticket")
            if t.purpose != purpose:
                raise MyFilesError("這張票不是給這件事用的：再選一次檔案", 422, "ticket")
            if take:
                del self._t[token]
            return t

    def peek(self, token: Any, purpose: str = "file") -> Ticket:
        return self._get(token, purpose, False)

    def take(self, token: Any, purpose: str = "file") -> Ticket:
        return self._get(token, purpose, True)


# ---------------------------------------------------------------- 複製

def free_bytes(folder: Path) -> int | None:
    p = Path(folder)
    while not p.exists() and p.parent != p:
        p = p.parent
    try:
        return shutil.disk_usage(p).free
    except OSError:
        return None


def check_space(folder: Path, need: int) -> None:
    free = free_bytes(folder)
    if free is not None and free < need + SPACE_MARGIN:
        raise MyFilesError(f"空間不夠：要 {size_text(need)}，這顆硬碟只剩 {size_text(free)}。改成「只連過去」，或先清出一點空間",
                           507, "space")


def copy_file(src: Path, dst_dir: Path, name: str, *, cancel: threading.Event | None = None,
              progress: Callable[[int, int], None] | None = None, limit: int = MAX_COPY,
              before_replace: Callable[[Path], None] | None = None) -> Path:
    """一塊一塊複製 ``src`` → ``dst_dir/name``：先寫暫存檔、帶上下載標記、再改名。取消、失敗、超過上限都不留半個檔。

    ``before_replace(final)``：改名之前叫（同名的舊檔先搬進 .trash）。"""
    from .platform import motw

    dst_dir.mkdir(parents=True, exist_ok=True)
    tmp = dst_dir / f"{PART_PREFIX}{secrets.token_hex(6)}.tmp"
    try:
        with open(src, "rb") as fi, open(tmp, "xb") as fo:
            total = os.fstat(fi.fileno()).st_size
            done = 0
            while True:
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                chunk = fi.read(CHUNK)
                if not chunk:
                    break
                done += len(chunk)
                if done > limit:
                    raise MyFilesError(f"太大了（最多 {size_text(limit)}）：改成「只連過去」", 413, "too_big")
                fo.write(chunk)
                if progress is not None:
                    progress(done, max(total, done))
            fo.flush()
            os.fsync(fo.fileno())
        motw.copy(src, tmp)   # 資料流跟著檔案改名：複製好的檔一出現就帶著標記
        final = dst_dir / name
        if before_replace is not None:
            before_replace(final)
        os.replace(tmp, final)
        return final
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def extract(src: Any, dest_dir: Path, name: str, size: int, zone: bytes | None,
            before_replace: Callable[[Path], None] | None = None) -> Path:
    """.zip 裡的一個檔 → ``dest_dir/name``：先寫暫存檔、蓋上 .zip 的下載標記、再改名。實際讀到的超過宣告的大小＝不收。"""
    from .platform import motw

    dest_dir.mkdir(parents=True, exist_ok=True)
    tmp = dest_dir / f"{PART_PREFIX}{secrets.token_hex(6)}.tmp"
    try:
        with open(tmp, "xb") as fo:
            done = 0
            while True:
                chunk = src.read(CHUNK)
                if not chunk:
                    break
                done += len(chunk)
                if done > size or done > MAX_COPY:
                    raise MyFilesError("這個 .zip 裡的檔比它說的還大：不收", 422, "zip_bomb")
                fo.write(chunk)
        if zone:
            motw.write(tmp, zone)
        final = dest_dir / name
        if before_replace is not None:
            before_replace(final)
        os.replace(tmp, final)
        return final
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


# ---------------------------------------------------------------- 匯入的 .zip

ZIP_FILES = re.compile(r"^files/([^/]+)/([^/]+)$")
ZIP_ICON = re.compile(r"^icons/([0-9a-f]{16}\.(?:png|jpg|svg|ico|webp))$")
ZIP_GESTURE = re.compile(r"^gestures/([a-z0-9][a-z0-9_-]{0,31})\.json$")
MANIFEST = "gesturetoy-export.json"
ZIP_KNOWN = ("actions.toml", MANIFEST)


def zip_entry_problem(name: str) -> str | None:
    """一個 .zip 項目的名字會不會跑出資料夾（zip slip）。會＝整包拒絕。"""
    if (not name or "\x00" in name or "\\" in name or name.startswith("/") or ":" in name
            or any(p == ".." for p in name.split("/"))):
        return f"這個 .zip 裡有跑出資料夾的路徑（{name[:80]!r}）：整包不收"
    return None


def read_zip(path: Path) -> dict[str, Any]:
    """看一個匯出的 .zip 裡有什麼（不解開）。跑出資料夾的項目＝整包拒絕。"""
    try:
        zf = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise MyFilesError(f"這不是 GestureToy 匯出的 .zip：{exc}") from None
    with zf:
        infos = zf.infolist()
        if len(infos) > IMPORT_ENTRIES:
            raise MyFilesError(f"項目太多了（最多 {IMPORT_ENTRIES} 個）")
        for info in infos:   # 先整包檢查：有一個跑出去就什麼都不看
            problem = zip_entry_problem(info.filename)
            if problem:
                raise MyFilesError(problem, 422, "zip_slip")
        out: dict[str, Any] = {"actions": None, "files": [], "icons": [], "gestures": [], "skipped": []}
        for info in infos:
            if info.is_dir():
                continue
            name = info.filename
            if name == "actions.toml":
                from .settings import MAX_FILE

                if info.file_size > MAX_FILE:
                    raise MyFilesError(f"裡面的設定檔太大了（最多 {MAX_FILE // 1024} KB）")
                out["actions"] = zf.read(info).decode("utf-8-sig", errors="replace")
                continue
            m = ZIP_FILES.match(name)
            if m:
                folder, raw = m.groups()
                if not FOLDER_RE.match(folder) or folder.endswith("."):
                    out["skipped"].append(name)
                    continue
                clean = safe_name(raw)
                out["files"].append({"entry": name, "folder": folder, "name": clean, "renamed": clean != raw,
                                     "size": info.file_size, "exec": is_exec(clean), "icon": kind_icon(clean),
                                     "ref": make_ref(folder, clean)})
                continue
            m = ZIP_ICON.match(name)
            if m:
                out["icons"].append({"entry": name, "name": m.group(1), "size": info.file_size})
                continue
            m = ZIP_GESTURE.match(name)
            if m:
                out["gestures"].append({"entry": name, "id": m.group(1), "size": info.file_size})
                continue
            if name not in ZIP_KNOWN:
                out["skipped"].append(name)
    return out


def _only(body: Any, *keys: str) -> None:
    """每一條路由只收寫明的欄位：多一個（例如 path、source）就 422——路徑不從請求來。"""
    if not isinstance(body, dict):
        raise MyFilesError("內容要是一個 JSON 物件")
    extra = set(body) - set(keys)
    if extra:
        raise MyFilesError(("只收 " + "、".join(keys)) if keys else "不收任何參數", 422, "fields")


def _size(p: Path) -> int:
    try:
        return p.stat().st_size
    except OSError:
        return 0


def limits() -> dict[str, int]:
    return {"warn": WARN_BYTES, "link": LINK_BYTES, "max": MAX_COPY, "import_soft": IMPORT_SOFT,
            "import_hard": IMPORT_HARD, "ticket_seconds": int(TICKET_TTL), "trash_days": TRASH_DAYS}


# ---------------------------------------------------------------- 接進 runtime

class MyFilesExt(Extension):
    """「我的東西」接進 runtime 與 server 的地方（hooks.EXTENSIONS 的 ``myfiles``）。"""

    ROUTES = (
        (("GET",), "/state", "只讀：「我的東西」的每一個檔（在哪、多大、從哪裡複製來的、找不找得到）、總大小、垃圾桶；"
                             "不收參數、不寫檔、不執行"),
        (("POST",), "/pick", "只收 {kind}（固定的幾種）：開系統的選檔視窗，回一張一次性的票＋檔名、大小（路徑只給畫面看、"
                             "給「只連過去」用）；不收路徑、不讀內容、不開、不執行"),
        (("POST",), "/add", "只收 {ticket, id, exec_ok}：把人選過的那個檔複製進 files/<id>/（有上限、先寫暫存檔、帶下載標記）；"
                            "不收路徑、不執行；會執行的檔沒有 exec_ok 就拒絕"),
        (("POST",), "/cancel", "只收 {id}：取消那個工具正在複製的檔（暫存檔刪掉）；不收路徑"),
        (("POST",), "/replace", "只收 {id, ticket, rev, exec_ok}：換成新的版本＝用票複製＋改那個動作的 path、source（settings.Store："
                                "同一個驗證器、要版本、先備份）＋舊的進 .trash；不收路徑、不執行"),
        (("POST",), "/remove", "只收 {id, rev, delete_copy}：拿掉這個工具（settings.Store 的 delete_action）；delete_copy＝那一份搬進 "
                               ".trash（只在 files/ 裡、沒有別的工具在用才搬）；不收路徑"),
        (("POST",), "/reveal", "只收 {} 或 {id}：在檔案總管打開「我的東西」的資料夾、或那個工具的檔所在的資料夾（一定是資料夾，"
                               "位置從設定檔算）；不收路徑、不開檔案、不執行"),
        (("POST",), "/clean", "不收參數：沒有工具在用的檔搬進 .trash（只動 files/<資料夾>/<檔名> 這一層）"),
        (("POST",), "/trash/empty", "不收參數：清空 files/.trash（只刪那個資料夾裡的東西）"),
        (("GET",), "/export", "只讀：設定檔＋用到的 files/＋用到的圖示＋自己錄的手勢打成一個 .zip 給網頁下載；不收參數、不執行"),
        (("POST",), "/import/preview", "只收 {ticket}（匯入用的票）：看那個 .zip 裡有什麼、設定會怎麼變（只算不寫）；"
                                       "跑出資料夾的項目整包拒絕"),
        (("POST",), "/import/apply", "只收 {ticket, rev, files, big_ok}：設定走 settings.Store.apply_import（驗證器、版本、備份）；"
                                     "files＝.zip 裡要解開的項目名（只能是 .zip 自己有的），檔名洗過、目的地一定在 files/ 裡；"
                                     "不收路徑、不執行"),
    )

    def __init__(self, rt: Any) -> None:
        super().__init__(rt)
        self.tickets = Tickets()
        self._io = threading.RLock()               # 搬進／搬出 .trash：一次一件（很快；複製本身不拿著它）
        self._jobs: dict[str, threading.Event] = {}  # 動作 id → 取消
        self._jobs_lock = threading.Lock()
        self._missing: tuple[str, ...] = ()
        self._checked = float("-inf")
        self._checking = False
        self._purged = float("-inf")
        self.drop_ready = False                   # 原生視窗的拖放接上了（pywebview 的 drop 事件）
        self._drop_handler: Any = None
        self._window: Any = None
        # 只連過去的也看在不在（dry-run 的範例路徑都是虛構的：不看）
        self.check_links = not getattr(getattr(rt, "platform", None), "dry_run", False)

    # ------------------------------------------------------------ 小工具
    @property
    def root(self) -> Path:
        return paths.files_dir()

    @property
    def trash(self) -> Path:
        return self.root / TRASH_NAME

    def _cfg(self) -> "Config":
        return self.rt.config

    def _publish(self, ev: dict) -> None:
        hub = getattr(self.rt, "hub", None)
        if hub is not None:
            hub.publish({"type": "myfiles", **ev})

    def _refs(self, cfg: "Config | None" = None) -> dict[tuple[str, str], list[str]]:
        """設定檔裡指到「我的東西」的：(資料夾, 檔名) → [動作 id]。"""
        out: dict[tuple[str, str], list[str]] = {}
        for a in (cfg or self._cfg()).actions.values():
            if a.type == "open" and is_ref(a.path):
                try:
                    out.setdefault(split_ref(a.path), []).append(a.id)
                except ValueError:
                    continue
        return out

    def _action(self, aid: Any) -> "Action":
        from .config import ID_RE

        if not isinstance(aid, str) or not ID_RE.match(aid):
            raise MyFilesError("不合格的動作 id", 422)
        a = self._cfg().action(aid)
        if a is None or a.builtin:
            raise MyFilesError(f"找不到動作 {aid!r}", 404)
        return a

    def _folder_for(self, aid: str) -> str:
        """新的複製放哪個資料夾：動作 id（結尾的點換掉：Windows 會吃掉它）；別的工具在用就加 -2、-3。"""
        base = re.sub(r"\.+$", lambda m: "_" * len(m.group(0)), aid)
        users: dict[str, set[str]] = {}
        for (folder, _name), ids in self._refs().items():
            users.setdefault(folder, set()).update(ids)
        cand, n = base, 2
        while users.get(cand, set()) - {aid}:
            suffix = f"-{n}"
            cand = base[:64 - len(suffix)] + suffix
            n += 1
        return cand

    # ------------------------------------------------------------ 選檔、票
    def picker(self) -> Callable[[str], Any] | None:
        fake = os.environ.get(FAKE_PICK_ENV)
        if fake and getattr(self.rt.platform, "dry_run", False):
            def pick_fake(_kind: str) -> str | None:
                try:
                    text = Path(fake).read_text(encoding="utf-8-sig").strip()
                except OSError:
                    return None
                return text.splitlines()[0].strip() if text else None
            return pick_fake
        if getattr(self.rt, "pick_path", None):
            return self.rt.pick_path
        from .platform import dialogs

        return dialogs.pick_with_tk if dialogs.tk_available() else None

    def offer(self, path: Path, origin: str, purpose: str = "file") -> dict[str, Any]:
        """人選了（或拖進來）一個東西 → 一張票＋給畫面看的資料。不讀內容、不開、不執行。"""
        p = Path(path)
        try:
            st = p.stat()
        except OSError:
            raise MyFilesError("找不到這個檔（剛剛被搬走了？）：再選一次", 404, "gone") from None
        if statmod.S_ISDIR(st.st_mode):
            if purpose == "import":
                raise MyFilesError("要選一個 .zip 檔，不是資料夾")
            kind = "folder"
        elif statmod.S_ISREG(st.st_mode):
            kind = "file"
        else:
            raise MyFilesError("這不是一般的檔案或資料夾")
        size = st.st_size if kind == "file" else 0
        name = p.name or str(p)
        ex = kind == "file" and is_exec(name)
        too_big = kind == "file" and size > MAX_COPY
        ticket = self.tickets.issue(p, kind, purpose, origin)
        return {
            "ticket": ticket, "name": name, "path": str(p), "size": size, "kind": kind, "exec": ex,
            "program": origin == "program", "icon": kind_icon(name, kind == "folder"),
            "can_copy": kind == "file" and not too_big, "too_big": too_big, "big": kind == "file" and size > WARN_BYTES,
            "suggest": "copy" if kind == "file" and not ex and size <= LINK_BYTES else "link",
        }

    def pick(self, body: dict) -> dict[str, Any]:
        _only(body, "kind")
        kind = body.get("kind", "file")
        if kind not in PICK_KINDS:
            raise MyFilesError(f"kind 只能是 {'、'.join(PICK_KINDS)}")
        fn = self.picker()
        if fn is None:
            raise MyFilesError("這裡沒有選檔視窗：把位置貼進輸入框（會是「只連過去」）", 501, "no_picker")
        got = fn("folder" if kind == "folder" else "program" if kind == "program" else "file")
        if not got:
            return {"cancelled": True}
        return self.offer(Path(str(got)), kind, "import" if kind == "import" else "file")

    # ------------------------------------------------------------ 複製進來
    def add(self, body: dict) -> dict[str, Any]:
        """``{ticket, id, exec_ok}`` → 複製進 ``files/<id>/``，回 ``@files/…``（設定檔由呼叫的人寫：精靈的那一批 ops）。"""
        _only(body, "ticket", "id", "exec_ok")
        from .config import ID_RE, RESERVED_PREFIXES

        aid = body.get("id")
        if not isinstance(aid, str) or not ID_RE.match(aid) or aid.startswith(RESERVED_PREFIXES):
            raise MyFilesError("不合格的動作 id", 422)
        return self._copy_ticket(body.get("ticket"), aid, body.get("exec_ok") is True)

    def _copy_ticket(self, token: Any, aid: str, exec_ok: bool) -> dict[str, Any]:
        t = self.tickets.peek(token, "file")
        if t.kind != "file":
            raise MyFilesError("資料夾不複製（整個資料夾太大、而且一直在變）：改成「只連過去」", 422, "folder")
        name = safe_name(t.path.name)
        if is_exec(name) and not exec_ok:
            raise MyFilesError("這是一個程式：要複製它，先勾「我知道這是一個程式，按了就會執行」", 422, "exec")
        size = _size(t.path)
        if not t.path.is_file():
            raise MyFilesError("找不到這個檔（剛剛被搬走了？）：再選一次", 404, "gone")
        if size > MAX_COPY:
            raise MyFilesError(f"這個檔 {size_text(size)}，太大了（最多 {size_text(MAX_COPY)}）：改成「只連過去」", 413,
                               "too_big")
        check_space(self.root, size)
        folder = self._folder_for(aid)
        cancel = threading.Event()
        with self._jobs_lock:
            if aid in self._jobs:
                raise MyFilesError("這個工具的檔案正在複製", 409, "busy")
            self._jobs[aid] = cancel
        try:
            t = self.tickets.take(token, "file")
        except MyFilesError:
            with self._jobs_lock:
                self._jobs.pop(aid, None)
            raise
        last = [0.0]

        def progress(done: int, total: int) -> None:
            now = time.monotonic()
            if now - last[0] >= PROGRESS_EVERY or done >= total:
                last[0] = now
                self._publish({"op": "progress", "id": aid, "done": done, "total": total})

        try:
            dst = copy_file(t.path, self.root / folder, name, cancel=cancel, progress=progress,
                            before_replace=self._trash_if_there)
        except MyFilesError as exc:
            self._publish({"op": "error", "id": aid, "message": exc.message, "code": exc.code})
            raise
        except OSError as exc:
            self._publish({"op": "error", "id": aid, "message": "複製失敗", "code": "io"})
            log.warning("我的東西：%s 複製失敗（%s）", aid, type(exc).__name__)
            raise MyFilesError(f"複製失敗：{exc.strerror or type(exc).__name__}", 500, "io") from None
        finally:
            with self._jobs_lock:
                self._jobs.pop(aid, None)
        log.info("我的東西：%s 複製進來了（%d bytes）", aid, size)
        self._publish({"op": "done", "id": aid, "done": size, "total": size})
        self._checked = float("-inf")
        return {"path": make_ref(folder, name), "source": str(t.path), "name": name, "size": size,
                "icon": kind_icon(name), "where": paths.display(dst)}

    def cancel(self, body: dict) -> dict[str, Any]:
        _only(body, "id")
        aid = body.get("id")
        with self._jobs_lock:
            ev = self._jobs.get(aid) if isinstance(aid, str) else None
        if ev is not None:
            ev.set()
        return {"ok": True, "cancelled": ev is not None}

    # ------------------------------------------------------------ 換成新的版本、拿掉（設定檔照樣走 settings.Store）
    def _store(self) -> Any:
        store = getattr(self.rt, "store", None)
        if store is None:
            raise MyFilesError("這次啟動沒有設定檔可以改", 409)
        return store

    def _check_rev(self, rev: Any) -> None:
        store = self._store()
        ok, why = store.writable()
        if not ok:
            raise MyFilesError(why, 409, "settings")
        if not isinstance(rev, str) or rev != store.rev():
            raise MyFilesError("設定檔在別的地方被改過了：重新整理再試一次", 409, "settings")

    @staticmethod
    def _settings_error(exc: Any) -> MyFilesError:
        return MyFilesError(exc.message + ("：" + "；".join(exc.problems) if exc.problems else ""), exc.status, "settings")

    def _apply(self, ops: list[dict], rev: Any) -> Any:
        from .settings import SettingsError

        try:
            cfg = self._store().apply(ops, rev)
        except SettingsError as exc:
            raise self._settings_error(exc) from None
        self.rt.settings_applied(cfg)
        return cfg

    def _raw_action(self, aid: str) -> dict:
        import tomllib

        data = tomllib.loads(self._store().raw().decode("utf-8-sig"))
        for t in data.get("actions", []):
            if isinstance(t, dict) and t.get("id") == aid:
                return dict(t)
        raise MyFilesError(f"找不到動作 {aid!r}", 404)

    def replace(self, body: dict) -> dict[str, Any]:
        _only(body, "id", "ticket", "rev", "exec_ok")
        a = self._action(body.get("id"))
        if a.type != "open":
            raise MyFilesError("這個工具不是開檔案的", 422)
        self._check_rev(body.get("rev"))   # 版本不對就先說，不要白白複製一次
        old = split_ref(a.path) if is_ref(a.path) else None
        got = self._copy_ticket(body.get("ticket"), a.id, body.get("exec_ok") is True)
        raw = self._raw_action(a.id)
        raw.update(path=got["path"], source=got["source"])
        try:
            self._apply([{"op": "put_action", "action": raw}], body.get("rev"))
        except MyFilesError:
            if old is None or got["path"] != make_ref(*old):
                self._trash_ref(got["path"])   # 設定沒寫成：剛複製的那一份不留著沒人用
            raise
        if old is not None and make_ref(*old) != got["path"]:
            self._trash_unused(*old)
        log.info("我的東西：%s 換成新的版本", a.id)
        return {"ok": True, **got}

    def remove(self, body: dict) -> dict[str, Any]:
        _only(body, "id", "rev", "delete_copy")
        a = self._action(body.get("id"))
        ref = split_ref(a.path) if a.type == "open" and is_ref(a.path) else None
        self._apply([{"op": "delete_action", "id": a.id}], body.get("rev"))
        trashed = False
        if ref is not None and body.get("delete_copy") is True:
            trashed = self._trash_unused(*ref)
        log.info("我的東西：拿掉 %s（%s）", a.id, "那一份進了 .trash" if trashed else "檔案留著")
        return {"ok": True, "trashed": trashed}

    # ------------------------------------------------------------ .trash
    def _bucket(self) -> Path:
        stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        return self.trash / f"{stamp}-{secrets.token_hex(3)}"

    def _trash_path(self, p: Path) -> bool:
        """``files/<資料夾>/<檔名>`` 搬進 .trash（保留資料夾名，還原時找得到）。只動 files/ 裡、不在 .trash 裡的。"""
        root = self.root
        with self._io:
            if not p.is_file() or not _inside(p, root) or _inside(p, self.trash):
                return False
            rel = p.resolve().relative_to(root.resolve())
            target = self._bucket() / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(p, target)
            try:
                p.parent.rmdir()   # 那個工具的資料夾空了就拿掉
            except OSError:
                pass
            return True

    def _trash_if_there(self, final: Path) -> None:
        if final.exists():
            self._trash_path(final)

    def _trash_ref(self, ref: str) -> bool:
        try:
            return self._trash_path(resolve(ref, self.root))
        except ValueError:
            return False

    def _trash_unused(self, folder: str, name: str) -> bool:
        """沒有別的工具指到它才搬。"""
        if (folder, name) in self._refs():
            return False
        return self._trash_ref(make_ref(folder, name))

    def restore(self, folder: str, name: str) -> bool:
        """設定又指到 .trash 裡的那一份（還原了舊的備份、復原）：最新的那一份搬回來。"""
        with self._io:
            trash = self.trash
            dest = self.root / folder / name
            if not trash.is_dir() or dest.exists():
                return False
            for bucket in sorted((b for b in trash.iterdir() if b.is_dir()), key=lambda b: b.name, reverse=True):
                f = bucket / folder / name
                if f.is_file() and _inside(f, trash):
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(f, dest)
                    for d in (f.parent, bucket):
                        try:
                            d.rmdir()
                        except OSError:
                            pass
                    return True
        return False

    def purge(self, now: _dt.datetime | None = None) -> int:
        """.trash 裡超過 30 天的、當機留下的暫存檔：真的刪掉。回傳刪了幾包。"""
        now = now or _dt.datetime.now()
        n = 0
        with self._io:
            if self.trash.is_dir():
                for b in self.trash.iterdir():
                    m = STAMP_RE.match(b.name)
                    if not m or not b.is_dir():
                        continue
                    if now - _dt.datetime.strptime(m.group(1), "%Y%m%d-%H%M%S") > _dt.timedelta(days=TRASH_DAYS):
                        shutil.rmtree(b, ignore_errors=True)
                        n += 1
            with self._jobs_lock:
                busy = bool(self._jobs)
            if not busy and self.root.is_dir():
                for d in self.root.iterdir():
                    if d.is_dir() and d.name != TRASH_NAME:
                        for f in d.glob(PART_PREFIX + "*.tmp"):
                            f.unlink(missing_ok=True)
        return n

    def empty_trash(self, body: dict) -> dict[str, Any]:
        _only(body)
        n = 0
        with self._io:
            if self.trash.is_dir():
                for b in list(self.trash.iterdir()):
                    if b.is_dir() and not b.is_symlink():
                        shutil.rmtree(b, ignore_errors=True)
                    else:
                        b.unlink(missing_ok=True)
                    n += 1
        log.info("我的東西：清空了 .trash")
        return {"ok": True, "removed": n}

    def clean(self, body: dict) -> dict[str, Any]:
        _only(body)
        moved = sum(self._trash_ref(make_ref(folder, name)) for folder, name, _p in self._orphans())
        log.info("我的東西：沒有工具在用的 %d 個檔進了 .trash", moved)
        return {"ok": True, "moved": moved}

    # ------------------------------------------------------------ 看
    def _copies(self) -> list[tuple[str, str, Path]]:
        """files/<資料夾>/<檔名> 這一層的每一個檔（不含 .trash、暫存檔、資料夾名不合格的——那些是你自己放的，不碰）。"""
        out: list[tuple[str, str, Path]] = []
        root = self.root
        if not root.is_dir():
            return out
        for d in sorted(root.iterdir()):
            if not d.is_dir() or d.is_symlink() or d.name == TRASH_NAME or not FOLDER_RE.match(d.name):
                continue
            for f in sorted(d.iterdir()):
                if f.is_file() and not f.is_symlink() and not f.name.startswith(PART_PREFIX) and f.name == safe_name(f.name):
                    out.append((d.name, f.name, f))
        return out

    def _orphans(self) -> list[tuple[str, str, Path]]:
        refs = self._refs()
        return [(fo, n, p) for fo, n, p in self._copies() if (fo, n) not in refs]

    @staticmethod
    def _du(folder: Path) -> tuple[int, int]:
        count = total = 0
        if folder.is_dir():
            for f in folder.rglob("*"):
                if f.is_file():
                    count += 1
                    total += _size(f)
        return count, total

    def _link_missing(self, path: str) -> bool | None:
        """只連過去的在不在；網路上的（\\\\server）不看（可能卡很久）＝None。"""
        if not self.check_links or not path or path.startswith(("\\\\", "//")):
            return None
        from .config import expand_path

        try:
            return not os.path.exists(expand_path(path))
        except (OSError, ValueError):
            return None

    def listing(self) -> dict[str, Any]:
        items = []
        seen: set[tuple[str, str]] = set()
        copied = 0
        for a in self._cfg().actions.values():
            if a.type != "open" or a.builtin:
                continue
            entry: dict[str, Any] = {"id": a.id, "label": a.label, "icon": a.icon, "color": a.color,
                                     "source": a.source}
            if is_ref(a.path):
                entry["mode"] = "copy"
                try:
                    folder, name = split_ref(a.path)
                    p = resolve(a.path, self.root)
                except ValueError:
                    entry.update(name="", missing=True, size=0, where="", exec=False, kind="note")
                    items.append(entry)
                    continue
                entry.update(name=name, exec=is_exec(name), kind=kind_icon(name), where=paths.display(p),
                             folder=paths.display(p.parent))
                try:
                    st = p.stat()
                    entry.update(missing=not statmod.S_ISREG(st.st_mode), size=st.st_size,
                                 copied=_dt.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="minutes"))
                    if (folder, name) not in seen:
                        seen.add((folder, name))
                        copied += st.st_size
                except OSError:
                    entry.update(missing=True, size=0)
            else:
                name = re.split(r"[\\/]", a.path.rstrip("\\/"))[-1] or a.path
                entry.update(mode="link", name=name, path=a.path, exec=is_exec(name), kind=kind_icon(name),
                             missing=bool(self._link_missing(a.path)))
            items.append(entry)
        orphans = self._orphans()
        trash_n, trash_b = self._du(self.trash)
        return {
            "folder": paths.display(self.root),
            "items": items,
            "total": {"count": len(seen), "bytes": copied},
            "orphans": {"count": len(orphans), "bytes": sum(_size(p) for _f, _n, p in orphans)},
            "trash": {"count": trash_n, "bytes": trash_b, "days": TRASH_DAYS},
            "picker": self.picker() is not None,
            "limits": limits(),
        }

    def missing_ids(self) -> tuple[str, ...]:
        out = []
        for a in self._cfg().actions.values():
            if a.type != "open" or a.builtin:
                continue
            if is_ref(a.path):
                try:
                    if resolve(a.path, self.root).is_file():
                        continue
                except (ValueError, OSError):
                    pass
                out.append(a.id)
            elif self._link_missing(a.path):
                out.append(a.id)
        return tuple(out)

    def check_missing(self) -> tuple[str, ...]:
        try:
            got = self.missing_ids()
            if got != self._missing:
                self._missing = got
                self._publish({"op": "missing", "ids": list(got)})
            return got
        except Exception:  # noqa: BLE001 — 看不到就下一次
            log.debug("我的東西：檢查找不到的檔失敗", exc_info=True)
            return self._missing
        finally:
            self._checking = False

    # ------------------------------------------------------------ 打開資料夾
    def reveal(self, body: dict) -> dict[str, Any]:
        _only(body, "id")
        if "id" not in body:
            folder = self.root
            folder.mkdir(parents=True, exist_ok=True)
        else:
            a = self._action(body.get("id"))
            if a.type != "open":
                raise MyFilesError("這個工具不是開檔案的", 422)
            if is_ref(a.path):
                try:
                    folder = resolve(a.path, self.root).parent
                except ValueError as exc:
                    raise MyFilesError(str(exc)) from None
            else:
                from .config import expand_path

                p = Path(expand_path(a.path))
                folder = p if p.is_dir() else p.parent
        if not folder.is_dir():
            raise MyFilesError("這個資料夾不在了", 404, "gone")
        from .platform import PlatformError

        try:
            self.rt.platform.open_path(str(folder))   # 一定是資料夾＝檔案總管；這條路不開檔案、不執行
        except PlatformError as exc:
            raise MyFilesError(str(exc), 500) from None
        return {"ok": True, "folder": paths.display(folder)}

    # ------------------------------------------------------------ 匯出、匯入
    def export(self) -> tuple[str, Path]:
        """打一個 .zip 放在暫存資料夾；回傳（檔名、暫存檔）。送完就刪。"""
        from . import __version__

        store = self._store()
        cfg = self._cfg()
        fd, tmp = tempfile.mkstemp(prefix="gesturetoy-export-", suffix=".zip")
        os.close(fd)
        n_files = n_bytes = 0
        try:
            with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
                zf.writestr("actions.toml", store.raw())
                for folder, name in sorted(self._refs(cfg)):
                    p = self.root / folder / name
                    if p.is_file():
                        zf.write(p, f"files/{folder}/{name}")
                        n_files += 1
                        n_bytes += _size(p)
                icons = getattr(self.rt, "icons", None)
                done_icons: set[str] = set()
                for a in cfg.actions.values():
                    if icons is not None and a.icon.startswith("img:") and a.icon not in done_icons:
                        done_icons.add(a.icon)
                        ip = icons.path_of(a.icon[4:])
                        if ip is not None:
                            zf.write(ip, f"icons/{ip.name}")
                gdir = getattr(self.rt, "gestures_dir", None)
                if gdir is not None and Path(gdir).is_dir():
                    for g in sorted(Path(gdir).glob("*.json")):
                        if ZIP_GESTURE.match(f"gestures/{g.name}"):
                            zf.write(g, f"gestures/{g.name}")
                zf.writestr(MANIFEST, json.dumps({"format": 1, "version": __version__,
                                                  "created": _dt.datetime.now().isoformat(timespec="seconds"),
                                                  "files": n_files, "bytes": n_bytes}, ensure_ascii=False, indent=1))
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        log.info("我的東西：匯出了 %d 個檔", n_files)
        return f"gesturetoy-{_dt.date.today().strftime('%Y%m%d')}.zip", Path(tmp)

    def import_preview(self, body: dict) -> dict[str, Any]:
        _only(body, "ticket")
        t = self.tickets.peek(body.get("ticket"), "import")
        info = read_zip(t.path)
        report = None
        problems: list[str] = []
        if info["actions"] is not None:
            from .settings import SettingsError

            try:
                report = self._store().preview_import(info["actions"], "toml")
            except SettingsError as exc:
                problems = exc.problems or [exc.message]
            if report is not None and not report.get("ok", True):
                problems = list(report.get("problems") or [])
        total = sum(f["size"] for f in info["files"])
        for f in info["files"]:
            f["exists"] = (self.root / f["folder"] / f["name"]).exists()
        return {
            "name": t.path.name, "settings": report, "problems": problems,
            "files": info["files"], "icons": len(info["icons"]), "gestures": len(info["gestures"]),
            "skipped": info["skipped"], "total": total, "big": total > IMPORT_SOFT, "too_big": total > IMPORT_HARD,
            "limits": limits(),
        }

    def import_apply(self, body: dict) -> dict[str, Any]:
        _only(body, "ticket", "rev", "files", "big_ok")
        want = body.get("files", [])
        if not isinstance(want, list) or not all(isinstance(x, str) for x in want):
            raise MyFilesError("files 要是 .zip 裡的項目名稱的一串")
        t = self.tickets.peek(body.get("ticket"), "import")
        info = read_zip(t.path)
        chosen = [f for f in info["files"] if f["entry"] in set(want)]
        total = sum(f["size"] for f in chosen)
        if total > IMPORT_HARD:
            raise MyFilesError(f"解開來 {size_text(total)}，太大了（最多 {size_text(IMPORT_HARD)}）", 413, "too_big")
        if total > IMPORT_SOFT and body.get("big_ok") is not True:
            raise MyFilesError(f"解開來 {size_text(total)}，超過 {size_text(IMPORT_SOFT)}：確定要的話再按一次", 422, "big")
        if chosen:
            check_space(self.root, total)
        if info["actions"] is not None:
            self._check_rev(body.get("rev"))   # 版本不對：什麼都還沒動
        t = self.tickets.take(body.get("ticket"), "import")
        report: dict[str, Any] = {"settings": None, "files": [], "icons": 0, "gestures": 0, "problems": []}
        if info["actions"] is not None:
            from .settings import SettingsError

            try:
                cfg, rep = self._store().apply_import(info["actions"], "toml", body.get("rev"))
            except SettingsError as exc:
                raise self._settings_error(exc) from None
            report["settings"] = rep
        from .platform import motw

        zone = motw.read(t.path)
        try:
            with zipfile.ZipFile(t.path) as zf:
                for f in chosen:
                    dest_dir = self.root / f["folder"]
                    if not _inside(dest_dir / f["name"], self.root) or _inside(dest_dir, self.trash):
                        raise MyFilesError("這個 .zip 裡有跑出資料夾的路徑：不收", 422, "zip_slip")
                    with zf.open(f["entry"]) as src:
                        extract(src, dest_dir, f["name"], f["size"], zone, self._trash_if_there)
                    report["files"].append(f["ref"])
                report["icons"] = self._import_icons(zf, info["icons"], report["problems"])
                report["gestures"] = self._import_gestures(zf, info["gestures"], report["problems"])
        finally:
            if info["actions"] is not None:
                self.rt.settings_applied(cfg)   # 檔都解開了才套用（「找不到檔案」不會閃一下）；解到一半出錯也照樣套用寫好的設定
        log.info("我的東西：匯入了 %d 個檔", len(report["files"]))
        self._checked = float("-inf")
        return {"ok": True, "report": report}

    def _import_icons(self, zf: zipfile.ZipFile, icons: list[dict], problems: list[str]) -> int:
        import base64

        store = getattr(self.rt, "icons", None)
        if store is None:
            return 0
        from .icons import MAX_BYTES, IconError

        n = 0
        for ic in icons:
            if ic["size"] > MAX_BYTES:
                problems.append(f"圖示 {ic['name']} 太大，沒有匯入")
                continue
            try:
                got = store.save(base64.b64encode(zf.read(ic["entry"])).decode("ascii"))
            except IconError as exc:
                problems.append(f"圖示 {ic['name']}：{exc}")
                continue
            if got != "img:" + ic["name"]:
                problems.append(f"圖示 {ic['name']} 存成了 {got[4:]}（指到舊名字的工具會用預設圖示）")
            n += 1
        return n

    def _import_gestures(self, zf: zipfile.ZipFile, gestures: list[dict], problems: list[str]) -> int:
        engine = getattr(self.rt, "engine", None)
        if engine is None:
            return 0
        from .gestures.library.custom import CustomError, CustomGesture

        n = 0
        for g in gestures:
            if g["size"] > 512 * 1024:
                problems.append(f"自己錄的手勢 {g['id']} 太大，沒有匯入")
                continue
            try:
                cg = CustomGesture.from_json(json.loads(zf.read(g["entry"]).decode("utf-8-sig")))
            except (CustomError, ValueError, UnicodeDecodeError) as exc:
                problems.append(f"自己錄的手勢 {g['id']}：{exc}")
                continue
            if cg.id != g["id"]:
                problems.append(f"自己錄的手勢 {g['id']}：裡面的 id 對不上，沒有匯入")
                continue
            lock = getattr(self.rt, "_det_lock", None) or threading.Lock()
            with lock:   # 手勢庫不是執行緒安全的：跟鏡頭執行緒共用 runtime._det_lock
                if cg.gesture_id in engine.custom:
                    continue   # 已經有了：不蓋你的
                engine.add_custom(cg)
            n += 1
        return n

    # ------------------------------------------------------------ 原生視窗的拖放（pywebview）
    def hook_window(self, wait: float = 60.0) -> None:
        """等原生視窗出現，掛上 DOM 的 drop 事件：完整路徑只在 Python 這一側拿得到（pywebview 從 WebView2 的
        ``CoreWebView2File`` 取），換成票再告訴網頁。網頁自己的 JS 拿不到、也不送路徑。"""
        deadline = time.monotonic() + wait
        shell = getattr(self.rt, "shell", None)
        while shell is not None and getattr(shell, "window", None) is None and time.monotonic() < deadline:
            time.sleep(0.2)
        window = getattr(shell, "window", None)
        if window is None:
            return
        self._window = window
        try:
            window.events.loaded += self._on_loaded   # 每次頁面載入（重新整理）都要再掛一次
            done = getattr(window.events.loaded, "is_set", None)
            if callable(done) and done():
                self._on_loaded()
        except Exception:  # noqa: BLE001 — 舊版 pywebview 沒有這些：拖檔案進來退回「選檔案」
            log.info("原生視窗的拖放接不上：拖檔案進來會請你改用「選檔案」")

    def _on_loaded(self, *_args: Any) -> None:
        try:
            from webview.dom import DOMEventHandler  # type: ignore[import-not-found]

            doc = self._window.dom.document
            if self._drop_handler is not None:
                try:
                    doc.events.drop -= self._drop_handler
                except Exception:  # noqa: BLE001
                    pass
            self._drop_handler = DOMEventHandler(self.native_drop, prevent_default=False, stop_propagation=False)
            doc.events.drop += self._drop_handler
            self.drop_ready = True
        except Exception:  # noqa: BLE001
            self.drop_ready = False
            log.info("原生視窗的拖放接不上：拖檔案進來會請你改用「選檔案」", exc_info=True)

    def native_drop(self, event: Any) -> dict | None:
        """pywebview 的 drop 事件（它自己的執行緒）：第一個有完整路徑的檔 → 一張票 → ``myfiles`` 事件 ``op: dropped``。"""
        dt = event.get("dataTransfer") if isinstance(event, dict) else None
        files = dt.get("files") or [] if isinstance(dt, dict) else []
        for f in files:
            full = f.get("pywebviewFullPath") if isinstance(f, dict) else None
            if not isinstance(full, str) or not full:
                continue
            try:
                info = self.offer(Path(full), "drop")
            except MyFilesError as exc:
                self._publish({"op": "error", "id": "", "message": exc.message, "code": exc.code})
                return None
            self._publish({"op": "dropped", **info})
            return info
        return None

    # ------------------------------------------------------------ hooks.Extension
    def start(self) -> None:
        try:
            self.purge()
            self._restore_refs(self._cfg())
        except Exception:  # noqa: BLE001
            log.warning("我的東西：整理 .trash 失敗", exc_info=True)
        self._purged = time.monotonic()
        if getattr(self.rt, "shell", None) is not None:
            threading.Thread(target=self.hook_window, name="myfiles-drop", daemon=True).start()

    def _restore_refs(self, cfg: "Config") -> int:
        n = 0
        for folder, name in self._refs(cfg):
            if not (self.root / folder / name).exists() and self.restore(folder, name):
                log.info("我的東西：設定又用到 .trash 裡的檔，搬回來了（%s）", folder)
                n += 1
        return n

    def on_config(self, new: "Config", old: "Config") -> None:
        if self._refs(new) != self._refs(old):
            self._restore_refs(new)
        self._checked = float("-inf")

    def poll(self, now: float) -> None:
        if now - self._purged > PURGE_EVERY:
            self._purged = now
            self.purge()
        if not self._checking and now - self._checked > CHECK_EVERY:
            self._checked = now
            self._checking = True
            threading.Thread(target=self.check_missing, name="myfiles-check", daemon=True).start()

    def public(self) -> dict[str, Any]:
        return {"picker": self.picker() is not None, "drop": self.drop_ready, "missing": list(self._missing),
                "limits": limits()}

    def before_action(self, action: "Action", source: str) -> str | None:
        if action.type == "open" and is_ref(action.path):
            try:
                if resolve(action.path, self.root).is_file():
                    return None
            except (ValueError, OSError):
                pass
            return MISSING_TEXT
        return None

    def routes(self, router: Any, kit: Any) -> None:
        from fastapi import Request
        from starlette.background import BackgroundTask
        from starlette.responses import FileResponse

        def err(exc: MyFilesError) -> Any:
            return kit.JSONResponse({"error": exc.message, "code": exc.code}, status_code=exc.status)

        def wrap(fn: Callable[[dict], Any]) -> Callable:
            async def route(request: Request) -> Any:
                body = await kit.json(request)
                try:
                    return await kit.threadpool(fn, body)
                except MyFilesError as exc:
                    return err(exc)
            # 這支有 from __future__ import annotations：註記是字串，FastAPI 要真的 Request 型別才知道要把請求給它
            route.__annotations__.update(request=Request, **{"return": Any})
            return route

        async def state_route() -> Any:
            return await kit.threadpool(self.listing)

        async def export_route() -> Any:
            try:
                name, tmp = await kit.threadpool(self.export)
            except MyFilesError as exc:
                return err(exc)
            return FileResponse(tmp, media_type="application/zip", filename=name,
                                background=BackgroundTask(lambda: Path(tmp).unlink(missing_ok=True)))

        state_route.__annotations__["return"] = export_route.__annotations__["return"] = Any
        router.get("/state")(state_route)
        router.get("/export")(export_route)
        for path, fn in (("/pick", self.pick), ("/add", self.add), ("/cancel", self.cancel), ("/replace", self.replace),
                         ("/remove", self.remove), ("/reveal", self.reveal), ("/clean", self.clean),
                         ("/trash/empty", self.empty_trash), ("/import/preview", self.import_preview),
                         ("/import/apply", self.import_apply)):
            router.post(path)(wrap(fn))


def make(rt: Any) -> Extension:
    return MyFilesExt(rt)
