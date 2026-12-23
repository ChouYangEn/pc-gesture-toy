"""掃原始碼守規矩：UTF-8 一律明寫、不准 shell=True、影像不落地、只綁 127.0.0.1、.ps1 只能 ASCII、沒有個資。"""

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


def test_no_personal_data_in_repo():
    email = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
    allowed = {"noreply@anthropic.com"}
    bad = []
    for f in ROOT.rglob("*"):
        if not f.is_file() or any(p in f.parts for p in (".git", "__pycache__", *LOCAL_ONLY)):
            continue
        raw = f.read_bytes()
        if b"\0" in raw:  # 二進位檔（圖片、模型）
            continue
        text = raw.decode("utf-8", errors="ignore")
        for m in email.findall(text):
            if m not in allowed and not m.endswith(("example.com", "example")):
                bad.append(f"{f.relative_to(ROOT)}: {m}")
        if re.search(r"C:[\\/]+Users[\\/]+(?!me[\\/]|<)", text):
            bad.append(f"{f.relative_to(ROOT)}: 真的使用者路徑")
    assert not bad, "\n".join(bad)


def test_web_ui_has_no_inline_scripts_or_external_assets():
    html = (PKG / "web" / "index.html").read_text(encoding="utf-8")
    assert not re.search(r"<script(?![^>]*\bsrc=)", html), "CSP 不准 inline script"
    assert not re.search(r"\son[a-z]+\s*=", html), "CSP 不准 inline 事件（onclick=…）"
    assert "http://" not in html and "https://" not in html  # 不從外面載東西
    for name in ("app.css", "orbs.css"):
        css = (PKG / "web" / name).read_text(encoding="utf-8")
        assert "@import" not in css and "url(http" not in css
