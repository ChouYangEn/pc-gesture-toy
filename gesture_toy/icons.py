"""自己上傳的圖示：存在設定資料夾的 ``icons/``，設定檔裡寫 ``icon = "img:<16 位雜湊>.<副檔名>"``。

安全（→ docs/security.md）：
- 只收 PNG、JPEG、ICO、WebP、SVG，**看檔頭**判斷（不信副檔名），最大 ``MAX_BYTES``。
- 檔名是內容的 SHA-256 前 16 位：上傳的檔名一個字都不用，不會有 ``..``、磁碟代號、保留名稱的問題。
- 讀的時候名字要完全符合 ``NAME_RE``，而且解析出來的路徑一定要在 ``icons/`` 裡面；不能拿來讀任意檔案。
- SVG 先過白名單：只留畫圖用的元素與屬性，``<script>``、``foreignObject``、``on*`` 事件、外部連結、
  ``<!DOCTYPE>``／``<!ENTITY>`` 一律拒絕或拿掉。送出時再加 ``Content-Security-Policy: default-src 'none'; sandbox``，
  網頁也只用 ``<img>`` 顯示（``<img>`` 裡的 SVG 本來就不跑腳本）。三層都要破才有用。
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path

MAX_BYTES = 256 * 1024
NAME_RE = re.compile(r"^[0-9a-f]{16}\.(?:png|jpg|svg|ico|webp)$")
MEDIA_TYPES = {"png": "image/png", "jpg": "image/jpeg", "svg": "image/svg+xml", "ico": "image/x-icon",
               "webp": "image/webp"}

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
# 畫圖用得到的就這些；其他元素整個拿掉
SVG_ELEMENTS = {
    "svg", "g", "path", "circle", "ellipse", "line", "polyline", "polygon", "rect", "text", "tspan",
    "defs", "linearGradient", "radialGradient", "stop", "clipPath", "mask", "title", "desc", "symbol", "use",
}
SVG_ATTRS = {
    "viewBox", "width", "height", "x", "y", "x1", "x2", "y1", "y2", "cx", "cy", "r", "rx", "ry", "d", "points",
    "fill", "fill-opacity", "fill-rule", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin",
    "stroke-opacity", "stroke-dasharray", "stroke-dashoffset", "stroke-miterlimit", "opacity", "transform",
    "id", "class", "offset", "stop-color", "stop-opacity", "gradientUnits", "gradientTransform", "spreadMethod",
    "fx", "fy", "clip-path", "clip-rule", "mask", "font-size", "font-family", "font-weight", "text-anchor",
    "dominant-baseline", "preserveAspectRatio", "version", "href", "style",
}
_BAD_VALUE = re.compile(r"(?i)(javascript:|data:|url\s*\(\s*['\"]?\s*(?!#)|expression\s*\(|@import)")


class IconError(ValueError):
    pass


def sniff(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data[:4] == b"\x00\x00\x01\x00":
        return "ico"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    head = data[:512].lstrip().lower()
    if head.startswith(b"<?xml") or head.startswith(b"<svg") or head.startswith(b"<!--"):
        return "svg"
    return None


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def sanitize_svg(data: bytes) -> bytes:
    """白名單過濾 SVG；有 DOCTYPE／ENTITY（XXE、十億笑聲）直接拒絕。"""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise IconError("SVG 要是 UTF-8") from None
    if re.search(r"(?i)<!(doctype|entity)", text):
        raise IconError("SVG 不能有 DOCTYPE 或 ENTITY")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise IconError(f"SVG 壞掉了：{exc}") from None
    if _local(root.tag) != "svg":
        raise IconError("最外層要是 <svg>")

    def clean(el: ET.Element) -> None:
        for child in list(el):
            if not isinstance(child.tag, str) or _local(child.tag) not in SVG_ELEMENTS:
                el.remove(child)
                continue
            clean(child)
        for attr in list(el.attrib):
            name = _local(attr)
            value = el.attrib[attr]
            if name not in SVG_ATTRS or name.lower().startswith("on") or _BAD_VALUE.search(value):
                del el.attrib[attr]
            elif name == "href" and not value.startswith("#"):  # 只准指到自己裡面的東西
                del el.attrib[attr]

    clean(root)
    ET.register_namespace("", SVG_NS)
    ET.register_namespace("xlink", XLINK_NS)
    out = ET.tostring(root, encoding="utf-8")
    if b"<script" in out.lower() or b"foreignobject" in out.lower():  # 走不到這裡，再確認一次
        raise IconError("SVG 裡有不允許的東西")
    return out


class IconStore:
    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)

    def save(self, b64: str) -> str:
        """收 base64 的圖，回傳 ``img:<名字>``。"""
        if not isinstance(b64, str) or len(b64) > MAX_BYTES * 4 // 3 + 16:
            raise IconError(f"圖太大了（最多 {MAX_BYTES // 1024} KB）")
        try:
            data = base64.b64decode(b64.split(",", 1)[-1], validate=True)
        except (binascii.Error, ValueError):
            raise IconError("不是合格的 base64") from None
        if not data or len(data) > MAX_BYTES:
            raise IconError(f"圖太大了（最多 {MAX_BYTES // 1024} KB）")
        kind = sniff(data)
        if kind is None:
            raise IconError("只收 PNG、JPG、ICO、WebP、SVG")
        if kind == "svg":
            data = sanitize_svg(data)
        name = f"{hashlib.sha256(data).hexdigest()[:16]}.{kind}"
        self.folder.mkdir(parents=True, exist_ok=True)
        target = self.folder / name
        if not target.exists():
            tmp = target.with_suffix(".tmp")
            tmp.write_bytes(data)
            os.replace(tmp, target)
        return "img:" + name

    def path_of(self, name: str) -> Path | None:
        """名字 → 檔案；名字不合格、或不在 icons/ 裡、或不存在都回 None。"""
        if not isinstance(name, str) or not NAME_RE.match(name):
            return None
        root = self.folder.resolve()
        p = (self.folder / name).resolve()
        if p.parent != root or not p.is_file():
            return None
        return p

    def list(self) -> list[str]:
        if not self.folder.is_dir():
            return []
        files = [f for f in self.folder.iterdir() if NAME_RE.match(f.name) and f.is_file()]
        return ["img:" + f.name for f in sorted(files, key=lambda f: f.stat().st_mtime, reverse=True)]
