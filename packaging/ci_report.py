"""CI（.github/workflows/windows.yml）用的小工具：把結果變成 GitHub 看得到的形狀。只用標準函式庫。

為什麼要它：Windows 的 job 一次要跑好久，原始 log 不一定拿得到（下載 log 會轉到別的網域）。所以每一個重要的結果都
變成 **annotation**（``::error``／``::warning``／``::notice``，API 讀得到：
``gh api repos/<owner>/<repo>/check-runs/<job_id>/annotations``）＋ **step summary**（run 頁面上的表格）。

    python packaging/ci_report.py versions                       # Python 與重要套件的版本 → 一個 ::notice
    python packaging/ci_report.py junit reports/junit.xml        # pytest 的結果 → 每個失敗一個 ::error
    python packaging/ci_report.py text reports/selftest.txt --title selftest   # [XX]→::error、[!!]→::warning
    python packaging/ci_report.py tail reports/pyinstaller.txt --title PyInstaller   # 最後幾行 → 一個 ::error
    python packaging/ci_report.py grep reports/pyinstaller.txt --title PyInstaller --pattern WARNING
    python packaging/ci_report.py installer dist/GestureToy dist/GestureToy-Setup-0.3.0.exe --pruned build/pruned.txt
                                                                 # 程式資料夾與安裝檔的大小、最大的幾樣、瘦身拿掉了什麼
    python packaging/ci_report.py files dist/GestureToy reports/dist-files.txt   # 記下 exe 資料夾裡有哪些檔
    python packaging/ci_report.py newfiles dist/GestureToy reports/dist-files.txt --title selftest  # 多了檔＝寫在 exe 旁邊
    python packaging/ci_report.py verdict                        # 讀 OUTCOME_*／SUMMARY_* 環境變數，有失敗就 exit 1
    python packaging/ci_report.py version                        # pyproject.toml 的版本（跟 gesture_toy.__version__ 不一樣就 exit 1）
    python packaging/ci_report.py release-kind 0.3.0             # draft（0.4.0 之前：內部測試，不公開）或 public
    python packaging/ci_report.py notes packaging/release-notes.md dist/GestureToy-Setup-0.3.0.exe reports/release-notes.md \
        --version 0.3.0                                          # Release 的說明：範本＋安裝檔的 SHA-256＋來源

GitHub 一個 step 最多 10 個 error（與 10 個 warning）annotation、一個 job 最多 50 個：每一步都有上限，
超過的只寫一行「還有 N 個」，完整清單在 summary；最後的 verdict 一定排得進去。
"""

from __future__ import annotations

import argparse
import hashlib
import os
import platform
import re
import sys
import tomllib
import xml.etree.ElementTree as ET
from importlib import metadata
from pathlib import Path

SUMMARY_LINES = 200
ROOT = Path(__file__).resolve().parent.parent
KEY_PACKAGES = ("fastapi", "uvicorn", "mediapipe", "opencv-contrib-python", "numpy", "matplotlib",
                "pyinstaller", "pyinstaller-hooks-contrib", "pywebview", "pystray", "pythonnet", "pytest")


# ---------------------------------------------------------------- GitHub 的輸出格式

def _esc_data(s: str) -> str:
    return s.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _esc_prop(s: str) -> str:
    return _esc_data(s).replace(":", "%3A").replace(",", "%2C")


def annotate(level: str, message: str, *, title: str = "", file: str = "") -> str:
    props = ",".join(f"{k}={_esc_prop(v)}" for k, v in (("title", title), ("file", file)) if v)
    line = f"::{level}{(' ' + props) if props else ''}::{_esc_data(message)}"
    print(line, flush=True)
    return line


def summary(markdown: str) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(markdown.rstrip("\n") + "\n\n")
    else:
        print(markdown)


def output(**values: str) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as f:
        for k, v in values.items():
            f.write(f"{k}={str(v).replace(chr(13), ' ').replace(chr(10), ' ')}\n")


def _code_block(text: str) -> str:
    lines = text.splitlines()
    if len(lines) > SUMMARY_LINES:
        lines = lines[:SUMMARY_LINES] + [f"... ({len(lines) - SUMMARY_LINES} more lines)"]
    return "```text\n" + "\n".join(lines).replace("```", "'''") + "\n```"


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8", errors="replace")


# ---------------------------------------------------------------- 版本

def versions() -> int:
    got = []
    for name in KEY_PACKAGES:
        try:
            got.append(f"{name} {metadata.version(name)}")
        except metadata.PackageNotFoundError:
            pass
    line = f"Python {platform.python_version()} ({platform.architecture()[0]}); " + ", ".join(got)
    annotate("notice", line, title="versions")
    summary(f"### Versions\n\n{line}")
    output(summary=line)
    return 0


# ---------------------------------------------------------------- pytest junit

def junit(path: Path, limit: int = 6) -> int:
    if not path.is_file():
        annotate("error", f"pytest did not write {path} (it crashed before the tests ran?)", title="pytest")
        output(summary="no junit report", failed="?")
        summary("### Tests\n\npytest wrote no report.")
        return 0
    root = ET.parse(path).getroot()
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    total = sum(int(s.get("tests", 0)) for s in suites)
    skipped = sum(int(s.get("skipped", 0)) for s in suites)
    bad = []
    for case in root.iter("testcase"):
        for kind in ("failure", "error"):
            el = case.find(kind)
            if el is None:
                continue
            cls = case.get("classname", "")
            name = f"{cls}::{case.get('name', '')}" if cls else case.get("name", "")
            detail = (el.text or "").strip()
            msg = (el.get("message") or "").strip() or (detail.splitlines()[-1] if detail else kind)
            msg = " / ".join(ln.strip() for ln in msg.splitlines()[:3] if ln.strip()) or kind
            bad.append((kind, name, cls, msg, detail))
    failed = sum(1 for b in bad if b[0] == "failure")
    errors = len(bad) - failed
    passed = total - skipped - len(bad)
    line = f"{passed} passed, {failed} failed, {errors} errors, {skipped} skipped (of {total})"
    print(f"tests: {line}")
    for kind, name, cls, msg, _detail in bad[:limit]:
        file = cls.replace(".", "/") + ".py" if cls.startswith("tests.") else ""
        annotate("error", f"{name}: {msg[:600]}", title=f"pytest {kind}", file=file)
    if len(bad) > limit:
        annotate("error", f"... and {len(bad) - limit} more failing tests (see the job summary)", title="pytest")
    md = [f"### Tests on Windows\n\n{line}"]
    if bad:
        md.append("| test | message |\n|---|---|")
        md += [f"| `{n}` | {m[:200].replace('|', '/')} |" for _k, n, _c, m, _d in bad]
        for _k, n, _c, _m, d in bad[:10]:
            md.append(f"<details><summary>{n}</summary>\n\n{_code_block(d[-4000:])}\n\n</details>")
    summary("\n\n".join(md))
    output(summary=line, failed=str(len(bad)), passed=str(passed))
    return 0


# ---------------------------------------------------------------- [OK]/[!!]/[XX] 一行一個的輸出（doctor、selftest、start.bat）

LEVEL_RE = re.compile(r"^\s*\[(OK|!!|XX|--|\.\.)\]\s?(.*)$")


def text(path: Path, title: str, limit: int = 5) -> int:
    if not path.is_file():
        annotate("error", f"{path} was not written", title=title)
        output(summary="no output", failures="?")
        summary(f"### {title}\n\nNo output file.")
        return 0
    body = _read(path)
    lines = body.splitlines()
    counts = {"XX": 0, "!!": 0}
    shown = 0
    i = 0
    while i < len(lines):
        m = LEVEL_RE.match(lines[i])
        if not (m and m.group(1) in counts):
            i += 1
            continue
        msg = [m.group(2)]
        j = i + 1
        while j < len(lines) and lines[j].startswith("     ") and not LEVEL_RE.match(lines[j]):
            msg.append(lines[j].strip())  # doctor／selftest 的「怎麼修」縮排 5 格接在下面
            j += 1
        counts[m.group(1)] += 1
        if shown < limit:
            annotate("error" if m.group(1) == "XX" else "warning", "\n".join(msg)[:1500], title=title)
            shown += 1
        i = j
    if counts["XX"] + counts["!!"] > shown:
        annotate("warning", f"... {counts['XX'] + counts['!!'] - shown} more [XX]/[!!] lines (see the job summary)",
                 title=title)
    last = [ln.strip() for ln in lines if ln.strip()][-1:] or [""]
    line = f"{counts['XX']} [XX], {counts['!!']} [!!]; last line: {last[0][:160]}"
    print(f"{title}: {line}")
    summary(f"### {title}\n\n{_code_block(body)}")
    output(summary=line, failures=str(counts["XX"]))
    return 0


def tail(path: Path, title: str, lines: int = 15) -> int:
    body = _read(path) if path.is_file() else f"({path} was not written)"
    last = [ln for ln in body.splitlines() if ln.strip()][-lines:]
    annotate("error", "\n".join(last)[-3000:], title=title)
    summary(f"### {title} (last {lines} lines)\n\n{_code_block(chr(10).join(last))}")
    return 0


def grep(path: Path, title: str, pattern: str, limit: int = 3, level: str = "warning") -> int:
    if not path.is_file():
        return 0
    rx = re.compile(pattern)
    hits = [ln.strip() for ln in _read(path).splitlines() if rx.search(ln)]
    for ln in hits[:limit]:
        annotate(level, ln[:1000], title=title)
    if len(hits) > limit:
        annotate(level, f"... {len(hits) - limit} more lines match {pattern!r}", title=title)
    if hits:
        summary(f"### {title}: lines matching `{pattern}`\n\n{_code_block(chr(10).join(hits))}")
    output(matches=str(len(hits)))
    return 0


# ---------------------------------------------------------------- 打包結果

def _files(path: Path) -> list[Path]:
    # Linux 版的 PyInstaller 會放 symlink；不跳過的話同一個檔會算兩次（Windows 版沒有 symlink）
    return [f for f in path.rglob("*") if f.is_file() and not f.is_symlink()]


def _size(path: Path) -> int:
    return sum(f.stat().st_size for f in _files(path))


def _mb(n: int) -> str:
    return f"{n / 1_000_000:.0f} MB"


def installer(folder: Path, setup: Path, pruned: Path | None = None) -> int:
    """程式資料夾（PyInstaller 建的）與安裝檔（Inno Setup 包的）：大小、檔數、最大的幾樣、瘦身拿掉了什麼。"""
    exe = folder / "GestureToy.exe"
    if not exe.is_file() and not any(folder.glob("GestureToy*")):
        annotate("error", f"{folder} has no GestureToy executable", title="installer")
        output(summary="no app folder")
        return 1
    files = len(_files(folder))
    size = _size(folder)
    internal = folder / "_internal"
    biggest = []
    if internal.is_dir():
        parts = [(p.name, _size(p) if p.is_dir() else p.lstat().st_size) for p in internal.iterdir()]
        biggest = sorted(parts, key=lambda x: -x[1])[:8]
    line = f"app {_mb(size)} in {files} files"
    md = [f"### Installer\n\n`{folder.name}/`: {_mb(size)} in {files} files"]
    if pruned is not None and pruned.is_file():
        first = _read(pruned).splitlines()[0] if _read(pruned).strip() else ""
        md.append(f"Left out by `packaging/prune.py`: {first}\n\n{_code_block(_read(pruned))}")
    if setup.is_file():
        ssize = setup.stat().st_size
        digest = sha256_file(setup)
        line += f", {setup.name} {_mb(ssize)}"
        md.append(f"`{setup.name}`: {_mb(ssize)}, SHA-256 `{digest}`")
        output(setup_mb=f"{ssize / 1_000_000:.0f}", sha256=digest)
    else:
        line += ", no installer"
        annotate("error", f"{setup} was not built", title="installer")
    if biggest:
        md.append("| biggest in `_internal` | size |\n|---|---|")
        md += [f"| `{n}` | {_mb(s)} |" for n, s in biggest]
    annotate("notice" if setup.is_file() else "error", line, title="installer")
    summary("\n\n".join(md))
    output(summary=line, size_mb=f"{size / 1_000_000:.0f}", files=str(files))
    return 0 if setup.is_file() else 1


# ---------------------------------------------------------------- exe 不准把使用者資料寫在自己旁邊

def _listing(folder: Path) -> list[str]:
    return sorted(f.relative_to(folder).as_posix() for f in _files(folder)) if folder.is_dir() else []


def files(folder: Path, out: Path) -> int:
    names = _listing(folder)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(names) + "\n", encoding="utf-8")
    print(f"{len(names)} files listed in {out}")
    return 0


def newfiles(folder: Path, listing: Path, title: str, limit: int = 5) -> int:
    before = set(_read(listing).splitlines()) if listing.is_file() else set()
    added = [n for n in _listing(folder) if n not in before]
    for n in added[:limit]:
        annotate("error", f"the exe wrote {folder.name}/{n} next to itself (user data must go to %APPDATA% / "
                          "%LOCALAPPDATA%)", title=title)
    if len(added) > limit:
        annotate("error", f"... and {len(added) - limit} more new files in {folder.name}/", title=title)
    print(f"{title}: {len(added)} new files in {folder}")
    return 1 if added else 0


# ---------------------------------------------------------------- 最後一步：一行看完全部

AREAS = (
    ("INSTALL", "pip install"),
    ("TESTS", "pytest on Windows"),
    ("STARTBAT", "start.bat check"),
    ("BUILD", "PyInstaller build"),
    ("SELFTEST", "GestureToy.exe --selftest"),
    ("INSTALLER", "Inno Setup installer"),
    ("SMOKE", "install, run, upgrade, uninstall"),
)


def verdict(env=os.environ) -> int:
    """每一區都要是 success；skipped 也算沒過（前面某一步壞了才會被跳過，那一區其實沒驗到）。"""
    rows = []
    failed = []
    for key, label in AREAS:
        outcome = env.get(f"OUTCOME_{key}", "") or "not run"
        detail = env.get(f"SUMMARY_{key}", "")
        rows.append(f"| {label} | {outcome} | {detail.replace('|', '/')} |")
        ok = outcome == "success"
        if not ok:
            failed.append(label)
        annotate("notice" if ok else "error", f"{label}: {outcome}" + (f" - {detail}" if detail else ""),
                 title="verdict")
    summary("### Verdict\n\n| area | outcome | detail |\n|---|---|---|\n" + "\n".join(rows))
    if failed:
        annotate("error", "Not green: " + ", ".join(failed), title="verdict")
        return 1
    annotate("notice", "All green: tests, start.bat check, exe build, selftest, installer, install/upgrade/uninstall",
             title="verdict")
    return 0


# ---------------------------------------------------------------- GitHub Release

def read_version(root: Path = ROOT) -> str:
    """版本只有一個：pyproject.toml。gesture_toy/__init__.py 的 __version__ 一定要跟它一樣（tag 用它）。"""
    version = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    pkg = (root / "gesture_toy" / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'^__version__ = "([^"]+)"', pkg, re.M)
    if not m or m.group(1) != version:
        raise ValueError(f"pyproject.toml says {version} but gesture_toy/__init__.py says {m.group(1) if m else '?'}")
    return version


# 擁有者（2026-12）：0.4.0 之前的版本還沒做好，**不公開**——Release 建成 draft（不會建出公開的 tag），
# 從 0.4.0 起才是公開的 prerelease。release-notes.md 的 <!-- internal --> 那一段只留在 draft 裡。
PUBLIC_FROM = (0, 4, 0)
_PRE = re.compile(r"^(a|b|c|rc|alpha|beta|pre|preview|dev)", re.I)


def version_key(ver: str) -> tuple[tuple[int, ...], int]:
    """'0.3.0' → ((0, 3, 0), 1)；'0.4.0rc1'、'0.4.0.dev2' → ((0, 4, 0), 0)：預發行排在同號的正式版前面（跟 PEP 440 一樣）。"""
    m = re.match(r"^v?(\d+(?:\.\d+)*)(.*)$", ver.strip())
    if not m:
        raise ValueError(f"not a version: {ver!r}")
    nums = tuple(int(x) for x in m.group(1).split("."))
    nums = nums + (0,) * max(0, len(PUBLIC_FROM) - len(nums))
    rest = m.group(2).lstrip(".-_")
    return nums, 0 if rest and _PRE.match(rest) else 1


def is_public(ver: str) -> bool:
    """這個版本的 Release 能不能公開（0.4.0 起）；之前的建成 draft。"""
    return version_key(ver) >= (PUBLIC_FROM, 1)


def release_kind(ver: str) -> int:
    try:
        print("public" if is_public(ver) else "draft")
    except ValueError as exc:
        annotate("error", str(exc), title="release")
        return 1
    return 0


def _maintainer_notes(body: str) -> str:
    """範本裡給維護的人看的整行註解（例如「0.4.0 每一包併進來時補一行」的位置）：不進 Release 的說明。"""
    return re.sub(r"^<!--(?!\s*/?internal\b).*?-->[ \t]*\n", "", body, flags=re.S | re.M)


def _internal_block(body: str, keep: bool) -> str:
    """<!-- internal --> … <!-- /internal -->：draft 留下內容（拿掉標記），公開的整段拿掉。"""
    pat = re.compile(r"^<!-- internal\b[^\n]*-->\n(.*?)^<!-- /internal -->\n", re.S | re.M)
    return pat.sub(lambda m: m.group(1) if keep else "", body)


def version() -> int:
    try:
        print(read_version())
    except (ValueError, KeyError, OSError) as exc:
        annotate("error", str(exc), title="version")
        return 1
    return 0


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def notes(template: Path, setup: Path, out: Path, ver: str, env=os.environ) -> int:
    """Release 的說明＝checked-in 的範本（{version} 換掉）＋這一次建出來的安裝檔的 SHA-256 與來源。"""
    digest = sha256_file(setup)
    # Windows 的 checkout（git 的 autocrlf）是 CRLF：先換成 \n，<!-- internal --> 那一段與給維護的人的註解才認得出來
    # （v0.3.0 的 CI：公開版留下了標記）
    template_text = _read(template).replace("\r\n", "\n")
    body = _internal_block(_maintainer_notes(template_text), keep=not is_public(ver)).replace("{version}", ver).rstrip()
    rows = [f"| 檔案 | `{setup.name}`（{_mb(setup.stat().st_size)}） |", f"| SHA-256 | `{digest}` |",
            f"| 核對檔 | `{setup.name}.sha256`（內容：`<SHA-256> *{setup.name}`） |"]
    sha = env.get("GITHUB_SHA", "")
    if sha:
        rows.append(f"| 原始碼 | commit `{sha[:12]}` |")
    run = env.get("GITHUB_RUN_ID", "")
    if run and env.get("GITHUB_REPOSITORY"):
        url = f"{env.get('GITHUB_SERVER_URL', 'https://github.com')}/{env['GITHUB_REPOSITORY']}/actions/runs/{run}"
        rows.append(f"| 建置 | [GitHub Actions run {run}]({url}) |")
    built = []
    for name in ("mediapipe", "opencv-contrib-python", "fastapi", "pywebview", "pyinstaller"):
        try:
            built.append(f"{name} {metadata.version(name)}")
        except metadata.PackageNotFoundError:
            pass
    rows.append(f"| 建置環境 | Python {platform.python_version()}" + (f"、{'、'.join(built)}" if built else "")
                + "、Inno Setup 6.7.4 |")
    table = "\n".join(rows)
    body += (f"\n\n## 檔案核對\n\n| | |\n|---|---|\n{table}\n\n"
             f"核對（PowerShell）：`Get-FileHash .\\{setup.name} -Algorithm SHA256`，"
             "結果要跟上面的 SHA-256 一樣（大小寫不拘）。\n")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(body, encoding="utf-8")
    annotate("notice", f"{setup.name} SHA-256 {digest}", title="release")
    output(sha256=digest)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ci_report.py", description="CI 結果 → GitHub annotation／summary")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("versions")
    j = sub.add_parser("junit")
    j.add_argument("xml", type=Path)
    t = sub.add_parser("text")
    t.add_argument("file", type=Path)
    t.add_argument("--title", required=True)
    tl = sub.add_parser("tail")
    tl.add_argument("file", type=Path)
    tl.add_argument("--title", required=True)
    tl.add_argument("--lines", type=int, default=15)
    g = sub.add_parser("grep")
    g.add_argument("file", type=Path)
    g.add_argument("--title", required=True)
    g.add_argument("--pattern", required=True)
    g.add_argument("--max", type=int, default=3)
    b = sub.add_parser("installer")
    b.add_argument("folder", type=Path)
    b.add_argument("setup", type=Path)
    b.add_argument("--pruned", type=Path)
    fl = sub.add_parser("files")
    fl.add_argument("folder", type=Path)
    fl.add_argument("out", type=Path)
    nf = sub.add_parser("newfiles")
    nf.add_argument("folder", type=Path)
    nf.add_argument("listing", type=Path)
    nf.add_argument("--title", required=True)
    sub.add_parser("verdict")
    sub.add_parser("version")
    rk = sub.add_parser("release-kind")
    rk.add_argument("version")
    nt = sub.add_parser("notes")
    nt.add_argument("template", type=Path)
    nt.add_argument("setup", type=Path)
    nt.add_argument("out", type=Path)
    nt.add_argument("--version", required=True)
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if args.cmd == "versions":
        return versions()
    if args.cmd == "junit":
        return junit(args.xml)
    if args.cmd == "text":
        return text(args.file, args.title)
    if args.cmd == "tail":
        return tail(args.file, args.title, args.lines)
    if args.cmd == "grep":
        return grep(args.file, args.title, args.pattern, args.max)
    if args.cmd == "installer":
        return installer(args.folder, args.setup, args.pruned)
    if args.cmd == "files":
        return files(args.folder, args.out)
    if args.cmd == "newfiles":
        return newfiles(args.folder, args.listing, args.title)
    if args.cmd == "version":
        return version()
    if args.cmd == "release-kind":
        return release_kind(args.version)
    if args.cmd == "notes":
        return notes(args.template, args.setup, args.out, args.version)
    return verdict()


if __name__ == "__main__":
    sys.exit(main())
