"""瘦身：PyInstaller 收進來、但 GestureToy 永遠不會載入的檔（packaging/gesture_toy.spec 在 COLLECT 之前套用）。

PyInstaller 照「誰 import 了誰」收檔，套件附帶的外掛、範例、別的 CPU 架構用的 DLL 也會一起進來。
這裡每一條規則都寫了理由；拿掉之後能不能用，由 CI 上建好的 exe 跑 ``--selftest``（真的載入 OpenCV、MediaPipe、
手部模型、起一次 server）＋安裝冒煙測試來證明。**手部模型、網頁、範例設定永遠不准被拿掉**（``NEVER``）。

    python packaging/prune.py dist/GestureToy             # 量一份建好的程式：照這些規則會拿掉什麼、剩多少
    python packaging/prune.py GestureToy-windows-x64.zip  # 也可以量舊版的 zip（v0.2.0 的就是這樣量的）

只用標準函式庫：spec、測試、CI 都能 import。路徑一律比 ``/``、不分大小寫（PyInstaller 在 Windows 上給 ``\\``）。
"""

from __future__ import annotations

import fnmatch
import os
import sys
import zipfile
from pathlib import Path

# (樣式, 理由)。樣式比的是 _internal\ 底下的相對路徑（PyInstaller TOC 的 dest_name），fnmatch、小寫。
RULES: tuple[tuple[str, str], ...] = (
    ("cv2/opencv_videoio_ffmpeg*.dll",
     "OpenCV's FFmpeg plugin reads video files and network streams; the camera opens with DirectShow and "
     "falls back to Media Foundation (gestures/camera.py), both built into OpenCV, so neither loads it"),
    ("mediapipe/tasks/c/dxcompiler.dll",
     "DirectX shader compiler, loaded on demand only by MediaPipe's GPU (WebGPU/D3D12) path; "
     "the hand landmarker runs on the CPU and libmediapipe.dll does not import it"),
    ("pil/_avif.*", "Pillow's AVIF codec; Pillow only draws the tray icon (AvifImagePlugin handles its absence)"),
    ("pil/_webp.*", "Pillow's WebP codec; not used (WebPImagePlugin handles its absence)"),
    ("pil/_imagingtk.*", "Pillow's Tk bridge; Tk is not bundled"),
    ("matplotlib/mpl-data/sample_data/*", "matplotlib's example data; MediaPipe imports matplotlib but never plots"),
    ("matplotlib/mpl-data/images/*", "toolbar icons of matplotlib's interactive windows; only the Agg backend is bundled"),
    ("matplotlib/mpl-data/plot_directive/*", "Sphinx plot directive"),
    ("matplotlib/mpl-data/kpsewhich.lua", "TeX helper"),
    ("matplotlib/mpl-data/fonts/afm/*", "PostScript font metrics; nothing is ever drawn"),
    ("matplotlib/mpl-data/fonts/pdfcorefonts/*", "PDF core font metrics; nothing is ever drawn"),
    ("matplotlib/mpl-data/fonts/ttf/*", "fonts other than matplotlib's default DejaVu Sans; nothing is ever drawn"),
    ("tzdata/*", "time zone database (pydantic depends on it on Windows); GestureToy has no time zone fields"),
    ("_sounddevice_data/*", "PortAudio for MediaPipe's audio recorder; GestureToy never records sound"),
    ("api-ms-win-*.dll", "Universal CRT forwarders: part of Windows 10 and later, which always uses its own "
                         "(the installer requires Windows 10)"),
    ("ucrtbase.dll", "Universal CRT: part of Windows 10 and later, which always uses its own"),
    ("webview/lib/runtimes/win-arm64/*", "WebView2 loader for ARM64 Windows; GestureToy is built for x64"),
    ("webview/lib/runtimes/win-x86/*", "WebView2 loader for 32-bit Windows; GestureToy is built for x64"),
    ("webview/lib/webbrowserinterop.x86.dll", "pywebview's 32-bit helper; GestureToy is built for x64"),
    ("webview/lib/pywebview-android.jar", "pywebview's Android bridge"),
    ("clr_loader/ffi/dlls/x86/*", "pythonnet's 32-bit loader; GestureToy is built for x64"),
    ("pythonnet/runtime/*.xml", "API documentation for IDEs"),
    ("*/__pycache__/*", "bytecode caches (the code itself is in GestureToy.exe)"),
    ("*/tests/*", "test suites of bundled packages"),
    ("*/testdata/*", "test data of bundled packages"),
)

# 上面的規則抓到了也要留下的（matplotlib 一 import 就要有預設字型可以列）
KEEP: tuple[str, ...] = (
    "matplotlib/mpl-data/fonts/ttf/dejavusans.ttf",
    "matplotlib/mpl-data/fonts/ttf/dejavusans-bold.ttf",
    "matplotlib/mpl-data/fonts/ttf/dejavusans-oblique.ttf",
    "matplotlib/mpl-data/fonts/ttf/dejavusans-boldoblique.ttf",
    "matplotlib/mpl-data/fonts/ttf/lastresorthe-regular.ttf",
    "matplotlib/mpl-data/fonts/ttf/license_dejavu",
)

# 不管哪一條規則都不准碰：GestureToy 自己的程式與網頁、手部模型、範例設定、授權
NEVER: tuple[str, ...] = ("gesture_toy/*", "models/*", "config/*", "*license*", "*licence*", "*copying*", "*notice*",
                          "*.dist-info/*")


def _norm(name: str) -> str:
    return name.replace("\\", "/").lower()


def rule_for(name: str) -> str | None:
    """``name``（_internal 底下的相對路徑）該拿掉的話回傳理由，不然 None。"""
    n = _norm(name)
    if n in KEEP or any(fnmatch.fnmatchcase(n, p) for p in NEVER):
        return None
    for pattern, why in RULES:
        if fnmatch.fnmatchcase(n, pattern):
            return why
    return None


def split(toc: list) -> tuple[list, list]:
    """PyInstaller 的 TOC（``(dest_name, src_name, typecode)``）分成（留下的, 拿掉的）。"""
    kept, dropped = [], []
    for entry in toc:
        (dropped if rule_for(entry[0]) else kept).append(entry)
    return kept, dropped


def _size(src: str) -> int:
    try:
        return os.path.getsize(src)
    except OSError:
        return 0


def report(dropped: list, out: Path | None = None) -> str:
    """一行總結（印在 PyInstaller 的輸出裡）；給了 ``out`` 就把每一個拿掉的檔與理由寫進去。"""
    total = sum(_size(e[1]) for e in dropped)
    by_rule: dict[str, list] = {}
    for e in dropped:
        by_rule.setdefault(rule_for(e[0]) or "?", []).append(e)
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        lines = [f"{len(dropped)} files, {total / 1_000_000:.1f} MB left out (packaging/prune.py)", ""]
        for why, entries in sorted(by_rule.items(), key=lambda kv: -sum(_size(e[1]) for e in kv[1])):
            mb = sum(_size(e[1]) for e in entries) / 1_000_000
            lines.append(f"{mb:7.1f} MB {len(entries):4d} files  {why}")
            lines += [f"           {_norm(e[0])}" for e in sorted(entries)[:8]]
            if len(entries) > 8:
                lines.append(f"           ... and {len(entries) - 8} more")
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return f"pruned {len(dropped)} files ({total / 1_000_000:.1f} MB) by {len(by_rule)} rules"


# ---------------------------------------------------------------- 量一份建好的程式（資料夾或 zip）

def _listing(target: Path) -> list[tuple[str, int]]:
    """（_internal 底下的相對路徑, 大小）；GestureToy.exe 本身算 ``../GestureToy.exe``。"""
    items: list[tuple[str, int]] = []
    if target.suffix.lower() == ".zip":
        with zipfile.ZipFile(target) as z:
            for i in z.infolist():
                if not i.is_dir():
                    items.append((i.filename, i.file_size))
    else:
        for p in target.rglob("*"):
            if p.is_file() and not p.is_symlink():
                items.append((p.relative_to(target).as_posix(), p.stat().st_size))
    out = []
    for name, size in items:
        parts = name.split("/")
        if "_internal" in parts:
            out.append(("/".join(parts[parts.index("_internal") + 1:]), size))
        else:
            out.append(("../" + parts[-1], size))
    return out


def measure(target: Path, say=print) -> tuple[int, int, int, int]:
    items = _listing(target)
    gone = [(n, s) for n, s in items if rule_for(n)]
    before = sum(s for _, s in items)
    after = before - sum(s for _, s in gone)
    say(f"{target.name}: {len(items)} files, {before / 1_000_000:.1f} MB")
    say(f"  these rules leave out {len(gone)} files, {(before - after) / 1_000_000:.1f} MB")
    say(f"  left: {len(items) - len(gone)} files, {after / 1_000_000:.1f} MB")
    return len(items), before, len(items) - len(gone), after


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    measure(Path(sys.argv[1]))
