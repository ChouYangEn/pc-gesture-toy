"""建 exe 時寫 THIRD-PARTY-LICENSES.txt：exe 裡帶了哪些別人的套件、各自的授權全文。

用 pip 裝的時候，授權跟著套件一起裝在使用者的電腦上；打包成 exe＝**我們在散布它們**（Python 本身、FastAPI、
MediaPipe、OpenCV、numpy……），所以授權要一起放進去：``_internal\\THIRD-PARTY-LICENSES.txt``
（安裝程式把它改放在安裝資料夾的最上層，不在 _internal 裡重複：packaging/gesture_toy.iss）。

只列真的被打包進去的套件：從 PyInstaller 收集到的模組名（``a.pure``、``a.binaries``、``a.datas``）反查是哪個
distribution（``importlib.metadata.packages_distributions()``），所以 pytest、PyInstaller 這些只在建置環境裡的不會列進來。

套件 metadata 以外、也被散布的：

- **手部模型** ``hand_landmarker.task``（Google 的 MediaPipe Hand Landmarker；官方 model card 寫 Apache-2.0）：
  名稱、來源網址、SHA-256（``model=``，spec 從 ``gestures/model.py`` 傳進來）。Apache-2.0 全文＝``LICENSE.txt``。
- **WebView2 SDK**：pywebview 把微軟的 ``Microsoft.Web.WebView2.*.dll``、``WebView2Loader.dll`` 放在自己的套件裡，
  它們的授權不在 pywebview 的 metadata 裡：打包的檔案裡有它們，就附上 ``third_party/webview2-*.txt``（NuGet 套件的原文）。
- **pystray**（LGPL-3.0）：``COPYING``（GPL-3.0）與 ``COPYING.LGPL`` 都要帶；spec 用 ``module_collection_mode``
  把它收成一般的 .py 檔（``_internal\\pystray\\``），使用者可以換成自己改過的版本（LGPL 的要求）。

只用標準函式庫；``packaging/gesture_toy.spec`` 呼叫 :func:`write`。
"""

from __future__ import annotations

import sys
from importlib import metadata
from pathlib import Path, PurePosixPath
from typing import Iterable

LICENSE_WORDS = ("license", "licence", "copying", "notice")
# 授權檔的副檔名：沒有、文字檔，以及「哪一種授權」當副檔名的（pystray 的 COPYING.LGPL）。.py、.pyc 這些不算
TEXT_SUFFIXES = ("", ".txt", ".md", ".rst", ".lgpl", ".gpl", ".mit", ".bsd", ".apache", ".psf")
PYTHON_LICENSE_URL = "https://docs.python.org/3/license.html"
THIRD_PARTY = Path(__file__).resolve().parent / "third_party"

# 手部模型：Google 官方的 model card（MediaPipe Hand Tracking Lite/Full，2021-10）寫「LICENSED UNDER Apache License, Version 2.0」
HAND_MODEL_CARD = ("https://storage.googleapis.com/mediapipe-assets/"
                   "Model%20Card%20Hand%20Tracking%20(Lite_Full)%20with%20Fairness%20Oct%202021.pdf")
# WebView2 SDK：檔名（任何資料夾底下）
WEBVIEW2_FILES = ("microsoft.web.webview2.", "webview2loader.dll")
# 套件自己的說明之外，還要告訴拿到 exe 的人的事
DIST_NOTES = {
    "pystray": ("pystray is licensed under the GNU LGPL v3 (COPYING.LGPL, which adds permissions to the GNU GPL v3 in "
                "COPYING). It is shipped as plain Python source files in _internal\\pystray\\ so you can replace it "
                "with a modified version; its source code is at https://github.com/moses-palmer/pystray ."),
}


def module_roots(names: Iterable[str]) -> set[str]:
    """``numpy._core.x``、``numpy/_core/x.pyd`` → ``numpy``。"""
    roots = set()
    for n in names:
        s = str(n).replace("\\", "/")
        if not s:
            continue
        # 有斜線＝檔案的目的地（取第一層資料夾）；沒有＝模組名（numpy._core）或最上層的檔（_cffi_backend.pyd）
        roots.add(s.split("/", 1)[0] if "/" in s else s.split(".", 1)[0])
    return roots


def bundled_distributions(roots: Iterable[str], skip: Iterable[str] = ()) -> list[metadata.Distribution]:
    mapping = metadata.packages_distributions()
    skip = {s.lower() for s in skip}
    found: dict[str, metadata.Distribution] = {}
    for root in roots:
        for name in mapping.get(root, []):
            try:
                dist = metadata.distribution(name)
            except metadata.PackageNotFoundError:
                continue
            key = (dist.metadata["Name"] or name).lower()
            if key not in skip:
                found[key] = dist
    return [found[k] for k in sorted(found)]


def _license_name(dist: metadata.Distribution) -> str:
    meta = dist.metadata
    expr = meta.get("License-Expression")
    if expr:
        return expr
    lic = (meta.get("License") or "").strip()
    if lic and len(lic) < 120 and "\n" not in lic:
        return lic
    classifiers = [c.split("::")[-1].strip() for c in meta.get_all("Classifier") or [] if c.startswith("License ::")]
    return ", ".join(classifiers) or ("see the text below" if lic else "UNKNOWN")


def license_files(dist: metadata.Distribution) -> list[tuple[str, str]]:
    out = []
    for f in dist.files or []:
        name = f.name.lower()
        if not any(w in name for w in LICENSE_WORDS) or PurePosixPath(name).suffix not in TEXT_SUFFIXES:
            continue
        try:
            text = Path(f.locate()).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        out.append((str(f), text.strip()))
    return out


def _python_license() -> str:
    base = Path(sys.base_prefix)
    ver = f"python{sys.version_info.major}.{sys.version_info.minor}"
    for p in (base / "LICENSE.txt", base / "lib" / ver / "LICENSE.txt", Path("/usr/lib") / ver / "LICENSE.txt"):
        if p.is_file():
            return p.read_text(encoding="utf-8", errors="replace").strip()
    return f"Python Software Foundation License Version 2: {PYTHON_LICENSE_URL}"


def webview2_files(names: Iterable[str]) -> list[str]:
    """打包的檔案裡，WebView2 SDK 的那幾個（檔名，排序、不重複）。"""
    out = set()
    for n in names:
        base = str(n).replace("\\", "/").rsplit("/", 1)[-1]
        if base.lower().startswith(WEBVIEW2_FILES[0]) or base.lower() == WEBVIEW2_FILES[1]:
            out.add(base)
    return sorted(out)


def model_section(model: tuple[str, str, str], rule: str) -> list[str]:
    """手部模型：(檔名, 來源網址, SHA-256)。"""
    name, url, sha = model
    return ["", rule, f"MediaPipe Hand Landmarker model ({name})", "License: Apache-2.0",
            f"Source: {url}", f"SHA-256: {sha}", rule,
            "The hand landmark model is published by Google as part of MediaPipe.",
            f"Google's official model card states that it is licensed under the Apache License, Version 2.0: {HAND_MODEL_CARD}",
            "The full text of the Apache License, Version 2.0 is in LICENSE.txt next to this file.", ""]


def webview2_section(files: list[str], rule: str) -> list[str]:
    parts = ["", rule, "Microsoft Edge WebView2 SDK (" + ", ".join(files) + ")",
             "License: Microsoft WebView2 SDK license (BSD-style), from the Microsoft.Web.WebView2 NuGet package",
             "Home: https://aka.ms/webview", rule]
    for fname in ("webview2-LICENSE.txt", "webview2-NOTICE.txt"):
        parts += [f"--- {fname.split('-', 1)[1]} (Microsoft.Web.WebView2 NuGet package)",
                  (THIRD_PARTY / fname).read_text(encoding="utf-8").strip(), ""]
    return parts


def write(path: Path, names: Iterable[str], *, skip: Iterable[str] = (),
          model: tuple[str, str, str] | None = None) -> list[str]:
    """寫出授權檔；回傳列進去的東西（建置時印出來）。``model``＝(檔名, 來源網址, SHA-256)：打包進去的手部模型。"""
    names = list(names)
    dists = bundled_distributions(module_roots(names), skip)
    rule = "=" * 78
    parts = [
        "GestureToy.exe bundles the following third-party software. Each is distributed under its own license,",
        "reproduced below. GestureToy itself is licensed under Apache-2.0 (LICENSE in the source repository).",
        "",
        rule,
        f"Python {sys.version.split()[0]}",
        f"License: PSF-2.0 ({PYTHON_LICENSE_URL})",
        rule,
        _python_license(),
    ]
    listed = []
    seen: dict[str, str] = {}  # 同一份全文只印一次（opencv 在 dist-info 與 cv2/ 各放一份）
    for d in dists:
        meta = d.metadata
        name, version = meta["Name"], d.version
        listed.append(f"{name} {version}")
        home = meta.get("Home-page") or next(
            (u.split(",", 1)[1].strip() for u in meta.get_all("Project-URL") or [] if "," in u), "")
        parts += ["", rule, f"{name} {version}", f"License: {_license_name(d)}"] + ([f"Home: {home}"] if home else [])
        parts.append(rule)
        files = license_files(d)
        if files:
            for rel, text in files:
                if text in seen:
                    parts += [f"--- {rel}: same text as {seen[text]} above", ""]
                    continue
                seen[text] = rel
                parts += [f"--- {rel}", text, ""]
        else:
            parts.append((meta.get("License") or "(no license file in the package metadata)").strip())
        note = DIST_NOTES.get(name.lower())
        if note:
            parts += ["", note]
    wv2 = webview2_files(names)
    if wv2:
        listed.append("Microsoft Edge WebView2 SDK")
        parts += webview2_section(wv2, rule)
    if model is not None:
        listed.append(f"hand model {model[0]}")
        parts += model_section(model, rule)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(parts) + "\n", encoding="utf-8")
    return listed
