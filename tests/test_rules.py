"""掃原始碼守規矩：UTF-8 一律明寫、不准 shell=True、影像不落地、MediaPipe 不給路徑、只綁 127.0.0.1、.ps1 只能 ASCII、沒有個資。"""

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "gesture_toy"
PY_FILES = (sorted(PKG.rglob("*.py")) + sorted((ROOT / "tests").glob("*.py")) + [ROOT / "run.py"]
            + sorted((ROOT / "packaging").glob("*.py")) + sorted((ROOT / "packaging").glob("*.spec")))
# 不進版控、只在這台機器上的東西（venv、本機狀態、建 exe 的產物）：裡面是別人的套件，不是我們寫的
LOCAL_ONLY = (".venv", ".venv-build", "var", "node_modules", "build", "dist", "reports")


def _calls(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            yield node


def _name(func: ast.expr) -> str:
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return ""


def _kw(call: ast.Call, name: str):
    return next((k.value for k in call.keywords if k.arg == name), None)


def _is_binary_open(call: ast.Call) -> bool:
    mode = call.args[1] if len(call.args) > 1 else _kw(call, "mode")
    return isinstance(mode, ast.Constant) and isinstance(mode.value, str) and "b" in mode.value


def test_text_io_always_names_an_encoding():
    """Windows 的系統編碼是 cp950：read_text／write_text／open／文字模式的 subprocess 都要明寫 encoding。"""
    bad = []
    for f in PY_FILES:
        tree = ast.parse(f.read_text(encoding="utf-8"), filename=str(f))
        for call in _calls(tree):
            n = _name(call.func)
            where = f"{f.relative_to(ROOT)}:{call.lineno}"
            if n in ("read_text", "write_text") and _kw(call, "encoding") is None:
                bad.append(f"{where} {n} 沒寫 encoding")
            if n == "open" and isinstance(call.func, ast.Name) and not _is_binary_open(call) \
                    and _kw(call, "encoding") is None:
                bad.append(f"{where} open 沒寫 encoding")
            if n in ("run", "Popen", "check_output") and _kw(call, "text") is not None \
                    and _kw(call, "encoding") is None:
                bad.append(f"{where} {n}(text=True) 沒寫 encoding")
            if n == "RotatingFileHandler" and _kw(call, "encoding") is None:
                bad.append(f"{where} log 檔沒寫 encoding")
    assert not bad, "\n".join(bad)


def test_no_shell_true_anywhere():
    bad = []
    for f in PY_FILES:
        tree = ast.parse(f.read_text(encoding="utf-8"), filename=str(f))
        for call in _calls(tree):
            v = _kw(call, "shell")
            if v is not None and not (isinstance(v, ast.Constant) and v.value is False):
                bad.append(f"{f.relative_to(ROOT)}:{call.lineno}")
            if _name(call.func) in ("system", "popen") and isinstance(call.func, ast.Attribute) \
                    and isinstance(call.func.value, ast.Name) and call.func.value.id == "os":
                bad.append(f"{f.relative_to(ROOT)}:{call.lineno} os.{_name(call.func)}")
    assert not bad, "不准用 shell：\n" + "\n".join(bad)


def test_camera_frames_never_leave_memory():
    """影像不寫檔、不編碼、不顯示：這些 OpenCV 函式整個套件都不准出現。"""
    forbidden = re.compile(r"\b(imwrite|imencode|VideoWriter|imshow|namedWindow)\b")
    hits = [f"{f.relative_to(ROOT)}" for f in PKG.rglob("*.py") if forbidden.search(f.read_text(encoding="utf-8"))]
    assert not hits, hits


def test_mediapipe_never_gets_a_file_path():
    """MediaPipe 的原生程式在 Windows 上用 ANSI 開檔：路徑有中文（中文的使用者名稱）就開不了（v0.3.0 的 CI）。
    模型一律由 Python 讀成 bytes 給 ``model_asset_buffer``（``camera.base_options``），程式與工具都不准給 ``model_asset_path``。"""
    given = re.compile(r"""model_asset_path\s*=|["']model_asset_path["']""")
    files = [*PKG.rglob("*.py"), *(ROOT / "tools").glob("*.py"), *(ROOT / "packaging").glob("*.py")]
    hits = [f"{f.relative_to(ROOT)}" for f in files if given.search(f.read_text(encoding="utf-8"))]
    assert not hits, hits


def test_server_binds_loopback_only():
    main = (PKG / "__main__.py").read_text(encoding="utf-8")
    assert 'host="127.0.0.1"' in main
    assert "0.0.0.0" not in main


def test_powershell_scripts_are_ascii():
    # Windows PowerShell 5.1 會用 cp950 讀沒有 BOM 的 .ps1
    for f in ROOT.rglob("*.ps1"):
        if any(p in f.parts for p in LOCAL_ONLY):
            continue
        f.read_bytes().decode("ascii")


# ---------------------------------------------------------------- 個資與秘密（這個 repo 是公開的；CONTRIBUTING.md「範例一律虛構」）
# 範例只准用虛構的：C:/Users/me/…、/Users/me、/home/me、<名字> 這種佔位、%USERNAME%、example.com／*.example。
_EMAIL = re.compile(r"[\w.+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b")
_EMAIL_OK = re.compile(r"(?i)^(?:noreply@anthropic\.com|[^@]+@(?:[\w-]+\.)*example(?:\.(?:com|org|net))?)$")
# 使用者資料夾：抓出資料夾名稱；名稱一定是字母或數字開頭（<名字>、%USERNAME%、$env:USERNAME 這種佔位抓不到＝放行）
_USER_DIRS = (
    re.compile(r"(?i)\b[a-z]:(?:\\{1,4}|/)+users(?:\\{1,4}|/)+([a-z0-9][\w.-]*)"),  # 反斜線、斜線、字串裡跳脫的都算
    re.compile(r"(?<![\w.~-])/Users/([A-Za-z0-9][\w.-]*)"),                         # macOS
    re.compile(r"(?<![\w.~-])/home/([A-Za-z0-9][\w.-]*)"),                          # Linux
)
_USER_OK = {"me", "public", "default", "shared", "runner", "runneradmin"}  # 虛構的、系統的、GitHub Actions runner 的
_SECRETS = {
    "GitHub token": r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})",
    "API key（sk-…）": r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}",
    "AWS access key": r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",
    "Google API key": r"\bAIza[0-9A-Za-z_-]{35}\b",
    "Slack token": r"\bxox[abprs]-[A-Za-z0-9-]{10,}",
    "Hugging Face token": r"\bhf_[A-Za-z0-9]{30,}\b",
    "Telegram bot token": r"\b\d{8,10}:AA[A-Za-z0-9_-]{30,}",
    "JWT": r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.",
    "private key": r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----",
    "Claude session": r"claude\.ai/code/session_|\bsession_01[A-Za-z0-9]{20,}",
    "Windows 電腦名稱": r"\b(?:DESKTOP|LAPTOP)-[A-Z0-9]{7}\b",
    "內網 IP": r"\b(?:192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b",
}
_SECRET_RES = {k: re.compile(v) for k, v in _SECRETS.items()}
# 沒有固定開頭的秘密：32 字以上、大小寫數字都有、亂度高（純十六進位的 SHA-256 不算；網址、base64 圖片先拿掉）
_LONG_TOKEN = re.compile(r"(?<![A-Za-z0-9+/_-])[A-Za-z0-9+/_-]{32,}={0,2}")
_URL = re.compile(r"https?://\S+")
_IMAGE_B64 = ("iVBORw0KGgo", "/9j/", "R0lGOD", "PHN2Zy", "UklGR")  # PNG、JPEG、GIF、SVG、WebP 的 base64 開頭


def _entropy(s: str) -> float:
    import math
    from collections import Counter
    n = len(s)
    return -sum(c / n * math.log2(c / n) for c in Counter(s).values())


def _public_files() -> list[Path]:
    """會公開的檔：git 追蹤的＋還沒追蹤但沒被 .gitignore 擋的（git add -A 會加進去的）。沒有 git（下載 ZIP）就掃整個資料夾。

    你本機的 config/actions.toml、var/、.venv 這些被 .gitignore 擋住的不會被掃到——它們本來就不會公開。"""
    import subprocess
    try:
        out = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                             cwd=ROOT, capture_output=True, check=True, timeout=60).stdout
        files = [ROOT / p for p in out.decode("utf-8").split("\0") if p]
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError):
        files = [f for f in ROOT.rglob("*") if not any(p in f.parts for p in (".git", "__pycache__", *LOCAL_ONLY))
                 and f.name not in ("actions.toml", "actions.toml.moved")]
    return sorted(f for f in files if f.is_file())


def _text_of(raw: bytes) -> str | None:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):  # UTF-16（有 BOM）也是文字
        return raw.decode("utf-16", errors="ignore")
    if b"\0" in raw:  # 二進位檔（圖片、模型、圖示）
        return None
    return raw.decode("utf-8", errors="ignore")


def personal_data_problems(text: str) -> list[str]:
    """一段文字裡看起來像個資或秘密的東西（測試自己也拿它驗正反例）。"""
    bad = []
    for m in _EMAIL.findall(text):
        if not _EMAIL_OK.match(m):
            bad.append(f"信箱 {m}")
    for rx in _USER_DIRS:
        for m in rx.finditer(text):
            if m.group(1).lower() not in _USER_OK:
                bad.append(f"真的使用者路徑 {m.group(0)}")
    for name, rx in _SECRET_RES.items():
        for m in rx.finditer(text):
            bad.append(f"{name} {m.group(0)[:24]}…")
    for m in _LONG_TOKEN.finditer(_URL.sub(" ", text)):
        s = m.group(0)
        if re.fullmatch(r"[0-9a-fA-F]+", s) or s.startswith(_IMAGE_B64):
            continue
        # 路徑、識別字（GestureToy/_internal/api-ms-win-crt-heap-l1-1-0）：每一段都是字，沒有一段像亂碼
        if not any(len(p) >= 8 and re.search(r"[A-Z]", p) and re.search(r"[a-z]", p) and re.search(r"[0-9]", p)
                   for p in re.split(r"[/_.-]", s)):
            continue
        if _entropy(s) >= 4.2:
            bad.append(f"像金鑰的長字串 {s[:12]}…")
    return bad


def test_personal_data_rules_catch_real_looking_data():
    """守門員本身：真的樣子要抓到、虛構的範例不能誤判（不然大家會開始繞過它）。"""
    fake_key = "ghp_" + "Ab1" * 12
    leaks = [
        # 拼起來才是真的樣子：這個檔自己也會被掃，原樣寫進來就會抓到自己
        "C:\\Users\\" + "alice\\Documents", "C:/Users/" + "Bob/AppData", '"C:\\\\Users\\\\' + 'carol\\\\x"',
        "D:\\Users\\" + "dave", "/Users/" + "erin/Library", "/home/" + "frank/.config", "mail me at frank.lin@" + "gmail.com",
        fake_key, "sk-ant-" + "x1Y2" * 8, "AKIA" + "ABCDEFGHIJKLMNOP", "https://claude.ai/code/" + "session_01" + "Ab" * 12,
        "-----BEGIN OPENSSH " + "PRIVATE KEY-----", "DESKTOP-" + "AB12CD3", "192.168." + "1.20",
        "token = " + "Zq8xY4mN2pL7vB9c" + "R1tK6wE3hJ5sD0fG8aQ",
    ]
    for s in leaks:
        assert personal_data_problems(s), f"沒抓到：{s}"
    fine = [
        "C:/Users/me/AppData/Roaming/GestureToy", "C:\\Users\\me\\Apps", '"C:\\\\Users\\\\me\\\\x"', "/Users/me",
        "/home/me/.config", "C:/Users/<真的名字>/…", "C:\\Users\\%USERNAME%\\x", "C:\\Users\\Public",
        "noreply@anthropic.com", "me@example.com", "work@example.com", "someone@mail.example",
        "https://github.com/ChouYangEn/pc-gesture-toy", "fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1",
        "DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2", "C868061E-5726-4985-B589-44AC90215323", "127.0.0.1", "5.1.0.95",
        "test-token-123", "DESKTOP-NEXT", "mask-composite: add", "playwright@1.49.0", "@types/node",
        "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==",
        "https://www.codeproject.com/Tips/76427/How-to-Bring-Window-to-Top-with-SetForegroundWindo",
        "session_id = uuid4()", "~/home/me", "C:/work/sandbox-app",
    ]
    for s in fine:
        assert not personal_data_problems(s), f"誤判：{s} → {personal_data_problems(s)}"


def test_no_personal_data_in_repo():
    """所有會公開的文字檔（.py、.md、.toml、.yml、.json、.js、.css、.html、.iss、.bat、.ps1…）：沒有真的信箱、使用者路徑、
    金鑰、token、Claude session、電腦名稱、內網 IP。"""
    bad = []
    for f in _public_files():
        text = _text_of(f.read_bytes())
        if text is None:
            continue
        bad += [f"{f.relative_to(ROOT).as_posix()}: {p}" for p in personal_data_problems(text)]
    assert not bad, "\n".join(bad)


def _jpeg_segments(raw: bytes):
    i = 2
    while i + 4 <= len(raw) and raw[i] == 0xFF:
        marker = raw[i + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        length = int.from_bytes(raw[i + 2:i + 4], "big")
        yield marker, raw[i + 4:i + 4 + min(length - 2, 16)]
        if marker == 0xDA:  # 影像資料開始：後面沒有 metadata 了
            return
        i += 2 + length


def test_images_carry_no_metadata():
    """截圖不准帶 EXIF／XMP／註解（裡面可能有作者、電腦名稱、路徑、GPS）。Playwright 拍的只有 JFIF＋ICC 色彩設定。"""
    bad = []
    for f in _public_files():
        raw = f.read_bytes()
        rel = f.relative_to(ROOT).as_posix()
        if raw.startswith(b"\xff\xd8\xff"):
            for marker, head in _jpeg_segments(raw):
                if marker == 0xE0 or (marker == 0xE2 and head.startswith(b"ICC_PROFILE")) or marker == 0xEE:
                    continue  # JFIF、ICC 色彩設定、Adobe 色彩轉換
                if 0xE0 <= marker <= 0xEF or marker == 0xFE:  # APP1＝EXIF／XMP、APP13＝IPTC、COM＝註解…
                    bad.append(f"{rel}: JPEG metadata 0x{marker:02X} {head[:8]!r}")
        elif raw.startswith(b"\x89PNG\r\n\x1a\n"):
            i = 8
            while i + 8 <= len(raw):
                n, kind = int.from_bytes(raw[i:i + 4], "big"), raw[i + 4:i + 8]
                if kind in (b"tEXt", b"zTXt", b"iTXt", b"eXIf"):
                    bad.append(f"{rel}: PNG metadata {kind.decode()}")
                i += 12 + n
    assert not bad, "\n".join(bad)


def test_gitignore_keeps_local_state_out():
    """你的設定、本機狀態、venv、建置產物、模型、log 永遠不會被 git add 進去。"""
    import shutil
    import subprocess
    if not shutil.which("git") or not (ROOT / ".git").exists():
        import pytest
        pytest.skip("沒有 git（下載 ZIP 的）：沒得檢查 .gitignore")
    must_ignore = ["config/actions.toml", "config/actions.toml.moved", "var/logs/gesture-toy.log", "var/models/x.task",
                   ".venv/x", ".venv-build/x", "build/model/hand_landmarker.task", "dist/GestureToy/GestureToy.exe",
                   "reports/junit.xml", "node_modules/x", "gesture-toy.log", "hand_landmarker.task", ".env",
                   "gesture_toy/__pycache__/x.pyc", "package-lock.json"]
    r = subprocess.run(["git", "check-ignore", "--no-index", "--stdin", "-z"], cwd=ROOT, capture_output=True,
                       input="\0".join(must_ignore).encode("utf-8"), timeout=60)
    ignored = {p for p in r.stdout.decode("utf-8").split("\0") if p}
    assert set(must_ignore) <= ignored, f".gitignore 沒擋到：{sorted(set(must_ignore) - ignored)}"
    keep = ["config/actions.example.toml", "README.md", "docs/screenshots/sidebar.jpg", "packaging/gesture_toy.ico"]
    r = subprocess.run(["git", "check-ignore", "--no-index", "--stdin", "-z"], cwd=ROOT, capture_output=True,
                       input="\0".join(keep).encode("utf-8"), timeout=60)
    assert not [p for p in r.stdout.decode("utf-8").split("\0") if p], ".gitignore 擋到了該進版控的檔"


def test_web_ui_has_no_inline_scripts_or_external_assets():
    html = (PKG / "web" / "index.html").read_text(encoding="utf-8")
    assert not re.search(r"<script(?![^>]*\bsrc=)", html), "CSP 不准 inline script"
    assert not re.search(r"\son[a-z]+\s*=", html), "CSP 不准 inline 事件（onclick=…）"
    assert "http://" not in html and "https://" not in html  # 不從外面載東西
    for f in sorted((PKG / "web").glob("*.css")):
        css = f.read_text(encoding="utf-8")
        assert "@import" not in css and "url(http" not in css
