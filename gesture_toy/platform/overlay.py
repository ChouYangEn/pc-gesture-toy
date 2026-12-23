"""游標旁的光圈：空中滑鼠的狀態、「更多」環（**P3**）。

設計：docs/plans/v040-experience.md 第 10 節第 2 條（分層、穿透、置頂、DPI；不擋點擊的小視窗）、9.3（「更多」環畫在它上面）、
camera-controller.md 4.1「指示」（接手＝青、暫停＝琥珀、拖曳＝實心、半徑 14 px）。約定：docs/plans/v040-contract.md「P3」。

座標是**實體像素**（跟 ``platform.cursor_pos()`` 一樣），光圈的圓心＝游標的尖端。這一層只畫，不決定任何事：
要畫什麼由 ``system.py`` 的 ``Halo``（現在看空中滑鼠的狀態；P2 可以接手）決定。**光圈只有一個**：``rt.ext["system"].overlay``，
別的包要畫就用它，不要自己再 ``for_platform`` 一個。

- Windows：:class:`LayeredOverlay`＋:class:`Win32Layered`——一條自己的執行緒、一個分層（每個像素自己的透明度）、滑鼠穿透、
  置頂、不拿焦點、不在工作列與 Alt+Tab 的小視窗（``WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW |
  WS_EX_NOACTIVATE``）；每個螢幕各自的 DPI（字與圈跟著縮放）。字用 GDI 的 Unicode API（``TextOutW``；契約 1.2）。
- **省 CPU**：``show``／``ring``／``hide`` 只記下「最新想要的」、叫醒視窗的執行緒，不等它；同一個位置、同一個樣子＝什麼都不做；
  只有位置變了＝搬視窗（一個 ``SetWindowPos``）；樣子變了才重畫，而且每一種樣子只算一次（記起來）。沒有計時器、不輪詢。
- 其他系統、測試、``--dry-run``：:class:`RecordingOverlay` 只記下狀態的順序（``calls``），什麼都不畫；還沒做的（macOS）：:class:`NullOverlay`。

畫圖（:func:`halo_sprite`、:func:`pill_sprite`、:func:`compose`）是純 Python（預先乘過透明度的 BGRA），在 Linux 上就測得到。
"""

from __future__ import annotations

import ctypes
import logging
import math
import os
import threading
from abc import ABC, abstractmethod
from collections import OrderedDict
from dataclasses import dataclass
from typing import Callable, Sequence

log = logging.getLogger(__name__)

STATES = ("engaged", "paused", "warn", "pressed", "dragging", "ring", "blocked")
RING_SLOTS = ("up", "right", "down", "left", "up_left", "up_right", "down_left", "down_right")

# 顏色跟網頁同一套（web/app.css）：青＝接手、琥珀＝暫停／提醒、紅＝擋住（系統管理員的視窗、沒認出是哪根手指）
CYAN = (0x22, 0xD3, 0xEE)
AMBER = (0xFB, 0xBF, 0x24)
RED = (0xFB, 0x71, 0x85)
INK = (0x05, 0x06, 0x0C)
PANEL = (0x16, 0x18, 0x2E)
TEXT = (0xEC, 0xEE, 0xFF)

HALO_DIP = 40            # 光圈那一塊的邊長（DIP）；圓心在正中間
# state → (畫法, 顏色, 半徑, 線寬)（DIP）。研究 4.1 的表：接手＝細的青色圈（半徑 14）；暫停＝琥珀色虛線圈；拖曳＝實心點；
# 按下＝閃一下（縮小、內部半透明）；擋住＝紅圈加一條斜線；「更多」環開著＝中間一個小圈
STYLE: dict[str, tuple[str, tuple[int, int, int], float, float]] = {
    "engaged": ("ring", CYAN, 14.0, 2.0),
    "paused": ("dashed", AMBER, 14.0, 2.0),
    "warn": ("ring", AMBER, 14.0, 3.0),
    "pressed": ("pressed", CYAN, 11.0, 3.0),
    "dragging": ("dot", CYAN, 7.0, 0.0),
    "ring": ("ring", CYAN, 9.0, 2.0),
    "blocked": ("blocked", RED, 14.0, 2.0),
}
LABEL_TINT = {"paused": AMBER, "warn": AMBER, "blocked": RED}  # 小字的顏色；其他是白
DASHES = 10              # 虛線圈有幾段
SHADOW = 0.35            # 深色的外框（白色的背景上也看得到）多濃
PILL_H = 22              # 小字那一塊的高（DIP）
PILL_PAD = 8
PILL_MAX = 64            # 「更多」環一格最寬幾 DIP（八格才不會疊在一起）
LABEL_PX = 12            # 字的大小（DIP）
RING_PX = 13
LABEL_GAP = 22           # 小字離游標多遠（右邊；游標的箭頭在左下，不會被蓋住）
# 「更多」環八格的中心（DIP，相對游標）：上下左右＋四個斜角，彼此不重疊、也不碰到中間的光圈
RING_POS: dict[str, tuple[float, float]] = {
    "up": (0, -62), "down": (0, 62), "left": (-70, 0), "right": (70, 0),
    "up_left": (-66, -44), "up_right": (66, -44), "down_left": (-66, 44), "down_right": (66, 44),
}
RING_LABEL_Y = 86        # 環開著時小字放在最下面
MAX_TEXT = 16            # 小字最多幾個字（再長就截掉加…）
RING_TEXT = 6


@dataclass(frozen=True)
class Glyphs:
    """一段字畫出來的樣子：每個像素一個 byte 的覆蓋率（0～255）。"""
    width: int
    height: int
    alpha: bytes


@dataclass(frozen=True)
class Sprite:
    """一塊圖：預先乘過透明度的 BGRA（``UpdateLayeredWindow`` 要的格式），由上往下一列一列。"""
    width: int
    height: int
    data: bytes


@dataclass(frozen=True)
class Frame(Sprite):
    """整個小視窗要畫的：``(cx, cy)`` 是游標尖端在這塊圖裡的位置（視窗的左上角＝游標－它）。"""
    cx: int = 0
    cy: int = 0


TextFn = Callable[[str, int], "Glyphs | None"]


# ---------------------------------------------------------------- 畫圖（純 Python）

def _cov(x: float) -> float:
    return 0.0 if x <= 0 else 1.0 if x >= 1 else x


def _px(premul: float) -> int:
    v = int(premul * 255 + 0.5)
    return 0 if v < 0 else 255 if v > 255 else v


def quantize_scale(scale: float) -> float:
    """DPI 的倍數取到 0.25（100%、125%、150%…）：同一種樣子不會因為 1.0416 與 1.05 算兩次。"""
    if not scale or scale != scale:
        return 1.0
    return min(4.0, max(1.0, round(scale * 4) / 4))


def halo_sprite(state: str, scale: float = 1.0) -> Sprite:
    """一種狀態的光圈（:data:`STYLE`）。邊緣反鋸齒、外面一圈淡淡的深色（亮的背景上也看得到）。"""
    if state not in STYLE:
        raise ValueError(f"不認得的光圈狀態：{state}")
    kind, (r_, g_, b_), r_dip, w_dip = STYLE[state]
    size = max(8, int(round(HALO_DIP * scale)))
    c = size / 2
    r = r_dip * scale
    half = w_dip * scale / 2
    edge = max(1.0, scale)  # 影子比線寬出去多少
    ik, ig, ib = INK
    out = bytearray(size * size * 4)
    for py in range(size):
        dy = py + 0.5 - c
        row = py * size * 4
        for px in range(size):
            dx = px + 0.5 - c
            d = math.hypot(dx, dy)
            if kind == "dot":
                a = _cov(r + 0.5 - d)
                s = _cov(r + edge + 0.5 - d)
            else:
                ring = abs(d - r)
                a = _cov(half + 0.5 - ring)
                s = _cov(half + edge + 0.5 - ring)
                if kind == "dashed":
                    on = (math.atan2(dy, dx) / (2 * math.pi) * DASHES) % 1.0 < 0.6
                    if not on:
                        a = s = 0.0
                elif kind == "pressed":
                    fill = _cov(r + 0.5 - d) * 0.35
                    a = max(a, fill)
                elif kind == "blocked" and d <= r:
                    slash = abs(dx + dy) / math.sqrt(2)  # 左下到右上的那一條（禁止的標誌）
                    a = max(a, _cov(half + 0.5 - slash))
                    s = max(s, _cov(half + edge + 0.5 - slash))
            sa = s * SHADOW * (1 - a)  # 影子在顏色下面：premultiplied 的「over」
            alpha = a + sa
            if alpha <= 0:
                continue
            i = row + px * 4
            out[i] = _px((b_ * a + ib * sa) / 255)
            out[i + 1] = _px((g_ * a + ig * sa) / 255)
            out[i + 2] = _px((r_ * a + ik * sa) / 255)
            out[i + 3] = _px(alpha)
    return Sprite(size, size, bytes(out))


def _clip_text(text: str, limit: int) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def pill_sprite(glyphs: Glyphs | None, scale: float = 1.0, *, selected: bool = False,
                fg: tuple[int, int, int] = TEXT, max_width: int | None = None) -> Sprite:
    """一塊圓角的小牌子＋字（光圈旁的小字、「更多」環的一格）。選到的那一格是青底深色字。"""
    h = max(int(round(PILL_H * scale)), (glyphs.height + 2) if glyphs else 0)
    pad = int(round(PILL_PAD * scale))
    gw = glyphs.width if glyphs else 0
    w = gw + 2 * pad
    if max_width is not None and w > max_width:
        w = max(h, max_width)
        gw = min(gw, w - 2 * pad)  # 還是太寬：字的右邊切掉（環的八格不能疊在一起）
    bg, bg_a = (CYAN, 0.92) if selected else (PANEL, 0.86)
    tr, tg, tb = INK if selected else fg
    br, bgg, bb = bg
    rad = h / 2
    gx = pad
    gy = (h - glyphs.height) // 2 if glyphs else 0
    out = bytearray(w * h * 4)
    for py in range(h):
        y = py + 0.5
        qy = abs(y - h / 2) - (h / 2 - rad)
        for px in range(w):
            x = px + 0.5
            qx = abs(x - w / 2) - (w / 2 - rad)
            dist = math.hypot(max(qx, 0.0), max(qy, 0.0)) + min(max(qx, qy), 0.0) - rad
            ba = _cov(0.5 - dist) * bg_a
            ta = 0.0
            if glyphs and 0 <= px - gx < gw and 0 <= py - gy < glyphs.height:
                ta = glyphs.alpha[(py - gy) * glyphs.width + (px - gx)] / 255 * (1.0 if ba > 0 else 0.0)
            bas = ba * (1 - ta)
            alpha = ta + bas
            if alpha <= 0:
                continue
            i = (py * w + px) * 4
            out[i] = _px((tb * ta + bb * bas) / 255)
            out[i + 1] = _px((tg * ta + bgg * bas) / 255)
            out[i + 2] = _px((tr * ta + br * bas) / 255)
            out[i + 3] = _px(alpha)
    return Sprite(w, h, bytes(out))


def _paste(canvas: bytearray, cw: int, x0: int, y0: int, s: Sprite) -> None:
    """把一塊圖貼上去：那一列原本是空的就整列複製（快）；不是就一個像素一個像素「over」。"""
    stride = s.width * 4
    for row in range(s.height):
        src = s.data[row * stride:(row + 1) * stride]
        at = ((y0 + row) * cw + x0) * 4
        dst = canvas[at:at + stride]
        if not any(dst):
            canvas[at:at + stride] = src
            continue
        for i in range(0, stride, 4):
            sa = src[i + 3]
            if not sa:
                continue
            k = 1 - sa / 255
            for j in range(4):
                canvas[at + i + j] = min(255, int(src[i + j] + dst[i + j] * k + 0.5))


def compose(state: str, label: str = "", ring: Sequence[tuple[str, str]] | None = None,
            selected: str | None = None, scale: float = 1.0, text: TextFn | None = None,
            sprites: dict | None = None) -> Frame:
    """整個小視窗：光圈（圓心＝游標）、旁邊的小字、「更多」環的八格（9.3）。``text`` 畫字（Windows 是 GDI）；
    沒有就只畫圈（小字、環的字省略）。``sprites``：記起來的零件（同一個字、同一個狀態不畫第二次）。"""
    cache = sprites if sprites is not None else {}

    def get(key, make):
        got = cache.get(key)
        if got is None:
            got = cache[key] = make()
        return got

    def glyphs(word: str, px_dip: int):
        if text is None or not word:
            return None
        return get(("text", word, px_dip, scale), lambda: text(word, max(8, int(round(px_dip * scale)))))

    parts: list[tuple[Sprite, int, int]] = []
    halo = get(("halo", state, scale), lambda: halo_sprite(state, scale))
    parts.append((halo, -(halo.width // 2), -(halo.height // 2)))
    if ring:
        cap = int(round(PILL_MAX * scale))
        for slot, word in ring:
            if slot not in RING_POS:
                raise ValueError(f"不認得的格子：{slot}")
            word = _clip_text(word, RING_TEXT)
            g = glyphs(word, RING_PX)
            on = slot == selected
            pill = get(("pill", word, on, scale), lambda g=g, on=on: pill_sprite(g, scale, selected=on, max_width=cap))
            px, py = RING_POS[slot]
            parts.append((pill, int(round(px * scale)) - pill.width // 2, int(round(py * scale)) - pill.height // 2))
    if label:
        word = _clip_text(label, MAX_TEXT)
        tint = LABEL_TINT.get(state, TEXT)
        g = glyphs(word, LABEL_PX)
        if g is not None:
            pill = get(("label", word, tint, scale), lambda: pill_sprite(g, scale, fg=tint))
            if ring:
                parts.append((pill, -(pill.width // 2), int(round(RING_LABEL_Y * scale)) - pill.height // 2))
            else:
                parts.append((pill, int(round(LABEL_GAP * scale)), -(pill.height // 2)))
    left = min(x for _s, x, _y in parts)
    top = min(y for _s, _x, y in parts)
    right = max(x + s.width for s, x, _y in parts)
    bottom = max(y + s.height for s, _x, y in parts)
    cw, ch = right - left, bottom - top
    canvas = bytearray(cw * ch * 4)
    for s, x, y in parts:
        _paste(canvas, cw, x - left, y - top, s)
    return Frame(cw, ch, bytes(canvas), -left, -top)


# ---------------------------------------------------------------- 介面

class Overlay(ABC):
    name = "abstract"

    @abstractmethod
    def show(self, x: int, y: int, state: str, label: str = "") -> None:
        """在 (x, y) 畫光圈；``state`` 是 :data:`STATES` 之一，``label`` 是旁邊的小字（「Ctrl」「沒認出是哪根手指」）。"""

    @abstractmethod
    def ring(self, slots: dict[str, str] | None, selected: str | None = None) -> None:
        """「更多」環：``{格子: 字}``（格子是 :data:`RING_SLOTS`）；None＝收起環。"""

    @abstractmethod
    def hide(self) -> None: ...

    def close(self) -> None:
        self.hide()


def _check_state(state: str) -> None:
    if state not in STATES:
        raise ValueError(f"不認得的光圈狀態：{state}")


def _check_slots(slots: dict[str, str] | None) -> None:
    if slots is not None and set(slots) - set(RING_SLOTS):
        raise ValueError(f"不認得的格子：{sorted(set(slots) - set(RING_SLOTS))}")


class NullOverlay(Overlay):
    """還沒有實作的平台（macOS）、或光圈的視窗開不起來：什麼都不做。"""

    name = "none"

    def show(self, x: int, y: int, state: str, label: str = "") -> None:
        pass

    def ring(self, slots: dict[str, str] | None, selected: str | None = None) -> None:
        pass

    def hide(self) -> None:
        pass


class RecordingOverlay(Overlay):
    """dry-run：只記下來（測試斷言狀態的順序）。``calls`` 最多留最近 ``keep`` 筆。"""

    name = "dry-run"

    def __init__(self, keep: int = 500) -> None:
        self.calls: list[tuple] = []
        self.keep = keep

    def _log(self, *call) -> None:
        self.calls.append(call)
        if len(self.calls) > self.keep:
            del self.calls[: len(self.calls) - self.keep]

    def show(self, x: int, y: int, state: str, label: str = "") -> None:
        _check_state(state)
        self._log("show", int(x), int(y), state, label)

    def ring(self, slots: dict[str, str] | None, selected: str | None = None) -> None:
        _check_slots(slots)
        self._log("ring", dict(slots) if slots is not None else None, selected)

    def hide(self) -> None:
        self._log("hide")

    def states(self) -> Sequence[str]:
        return [c[3] for c in self.calls if c[0] == "show"]


class LayeredOverlay(Overlay):
    """畫在自己的小視窗上的光圈（Windows：:class:`Win32Layered`；測試：假的 backend）。

    ``show``／``ring``／``hide`` 在任何執行緒叫（空中滑鼠在鏡頭執行緒）：只記下最新想要的、叫醒 backend，**不等**。
    backend 在自己的執行緒上叫 :meth:`apply`：同樣子同位置＝不動；只有位置變＝``move``；樣子變＝``present``（重畫）。

    backend 要有：``wake(fn)``（之後在它的執行緒上叫 ``fn``，連叫好幾次只算一次）、``scale_at(x, y)``、``text(s, px)``、
    ``present(frame, x, y)``、``move(x, y)``、``hide()``、``close()``。"""

    name = "layered"
    KEEP = 48  # 最多記幾種畫好的樣子

    def __init__(self, backend) -> None:
        self.backend = backend
        self._lock = threading.Lock()
        self._want: tuple[int, int, str, str] | None = None
        self._ring: tuple[tuple[tuple[str, str], ...], str | None] | None = None
        self._shown: tuple[int, int, tuple] | None = None
        self._frames: OrderedDict = OrderedDict()
        self._sprites: dict = {}
        self._broken = False
        self.renders = 0  # 重畫了幾次（測試、效能）
        self.moves = 0    # 只搬了幾次

    def show(self, x: int, y: int, state: str, label: str = "") -> None:
        _check_state(state)
        want = (int(x), int(y), state, str(label or ""))
        with self._lock:
            if want == self._want:
                return  # 完全一樣：連叫醒都不用
            self._want = want
        self._wake()

    def ring(self, slots: dict[str, str] | None, selected: str | None = None) -> None:
        _check_slots(slots)
        got = None
        if slots is not None:
            got = (tuple((k, str(slots[k])) for k in RING_SLOTS if k in slots), selected if selected in slots else None)
        with self._lock:
            if got == self._ring:
                return
            self._ring = got
        self._wake()

    def hide(self) -> None:
        with self._lock:
            if self._want is None and self._ring is None:
                return
            self._want = self._ring = None
        self._wake()

    def close(self) -> None:
        self.hide()
        try:
            self.backend.close()
        except Exception:  # noqa: BLE001 — 收尾不能拖垮結束
            log.exception("光圈的視窗關不掉")

    def _wake(self) -> None:
        if self._broken:
            return
        try:
            self.backend.wake(self.apply)
        except Exception:  # noqa: BLE001 — 光圈壞了只是看不到，空中滑鼠照常
            self._broken = True
            log.exception("光圈的視窗開不起來：之後不再畫")

    def apply(self) -> None:
        """在 backend 的執行緒上：把最新想要的畫出來（或藏起來）。"""
        with self._lock:
            want, ring = self._want, self._ring
        b = self.backend
        if want is None:
            if self._shown is not None:
                b.hide()
                self._shown = None
            return
        x, y, state, label = want
        scale = quantize_scale(b.scale_at(x, y))
        key = (state, label, ring, scale)
        frame = self._frames.get(key)
        if frame is None:
            pairs, selected = ring if ring else (None, None)
            frame = compose(state, label, pairs, selected, scale, b.text, self._sprites)
            self._frames[key] = frame
            while len(self._frames) > self.KEEP:
                self._frames.popitem(last=False)
            if len(self._sprites) > 4 * self.KEEP:
                self._sprites.clear()
        else:
            self._frames.move_to_end(key)
        x0, y0 = x - frame.cx, y - frame.cy
        if self._shown is not None and self._shown[2] == key:
            if (x0, y0) != self._shown[:2]:
                b.move(x0, y0)
                self.moves += 1
        else:
            b.present(frame, x0, y0)
            self.renders += 1
        self._shown = (x0, y0, key)


# ---------------------------------------------------------------- Windows 的小視窗

WM_APP_WAKE = 0x8000 + 0x31      # WM_APP＋：叫醒光圈的執行緒
WM_NCHITTEST = 0x0084
HTTRANSPARENT = -1
WM_MOUSEACTIVATE = 0x0021
MA_NOACTIVATE = 3
ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01
BI_RGB = 0
DIB_RGB_COLORS = 0
DEFAULT_CHARSET = 1
ANTIALIASED_QUALITY = 4
TRANSPARENT_BK = 1
FONT = "Microsoft JhengHei UI"   # 有中文字；Segoe UI 沒有的字 GDI 會自己找
MDT_EFFECTIVE_DPI = 0
MAX_TEXT_PX = 600


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_uint8), ("BlendFlags", ctypes.c_uint8),
                ("SourceConstantAlpha", ctypes.c_uint8), ("AlphaFormat", ctypes.c_uint8)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32), ("biHeight", ctypes.c_int32),
        ("biPlanes", ctypes.c_uint16), ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32),
        ("biSizeImage", ctypes.c_uint32), ("biXPelsPerMeter", ctypes.c_int32), ("biYPelsPerMeter", ctypes.c_int32),
        ("biClrUsed", ctypes.c_uint32), ("biClrImportant", ctypes.c_uint32),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", ctypes.c_uint32 * 1)]


def _bitmap_info(w: int, h: int) -> BITMAPINFO:
    """32 位元、由上往下（高度給負的）的 DIB。"""
    bmi = BITMAPINFO()
    hdr = bmi.bmiHeader
    hdr.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    hdr.biWidth, hdr.biHeight = w, -h
    hdr.biPlanes, hdr.biBitCount, hdr.biCompression = 1, 32, BI_RGB
    return bmi


def _gdi_api(api):
    """在 win32 的那一份 user32 上補光圈要的函式，另外載 gdi32。只在 Windows 上叫。"""
    if getattr(api, "gdi32", None) is not None:
        return api
    w = api.w
    u = api.user32
    u.GetDC.argtypes = (w.HWND,)
    u.GetDC.restype = w.HDC
    u.ReleaseDC.argtypes = (w.HWND, w.HDC)
    u.ReleaseDC.restype = ctypes.c_int
    u.UpdateLayeredWindow.argtypes = (w.HWND, w.HDC, ctypes.POINTER(w.POINT), ctypes.POINTER(w.SIZE), w.HDC,
                                      ctypes.POINTER(w.POINT), w.DWORD, ctypes.POINTER(BLENDFUNCTION), w.DWORD)
    u.UpdateLayeredWindow.restype = w.BOOL
    g = ctypes.WinDLL("gdi32", use_last_error=True)
    g.CreateCompatibleDC.argtypes = (w.HDC,)
    g.CreateCompatibleDC.restype = w.HDC
    g.DeleteDC.argtypes = (w.HDC,)
    g.DeleteDC.restype = w.BOOL
    g.CreateDIBSection.argtypes = (w.HDC, ctypes.POINTER(BITMAPINFO), w.UINT, ctypes.POINTER(ctypes.c_void_p),
                                   w.HANDLE, w.DWORD)
    g.CreateDIBSection.restype = w.HBITMAP
    g.SelectObject.argtypes = (w.HDC, w.HGDIOBJ)
    g.SelectObject.restype = w.HGDIOBJ
    g.DeleteObject.argtypes = (w.HGDIOBJ,)
    g.DeleteObject.restype = w.BOOL
    g.CreateFontW.argtypes = (ctypes.c_int,) * 5 + (w.DWORD,) * 8 + (w.LPCWSTR,)
    g.CreateFontW.restype = w.HFONT
    g.SetTextColor.argtypes = (w.HDC, w.DWORD)
    g.SetTextColor.restype = w.DWORD
    g.SetBkMode.argtypes = (w.HDC, ctypes.c_int)
    g.SetBkMode.restype = ctypes.c_int
    g.GetTextExtentPoint32W.argtypes = (w.HDC, w.LPCWSTR, ctypes.c_int, ctypes.POINTER(w.SIZE))
    g.GetTextExtentPoint32W.restype = w.BOOL
    g.TextOutW.argtypes = (w.HDC, ctypes.c_int, ctypes.c_int, w.LPCWSTR, ctypes.c_int)
    g.TextOutW.restype = w.BOOL
    g.GdiFlush.argtypes = ()
    g.GdiFlush.restype = w.BOOL
    api.gdi32 = g
    return api


class Win32Layered:
    """:class:`LayeredOverlay` 的 Windows backend：一條自己的執行緒（``win32.MessageWindow``）上的分層小視窗。

    第一次要畫時才開（從來沒開過空中滑鼠的人不多一條執行緒）；開的時候**不等**（鏡頭執行緒不能卡住）——
    視窗建好的那一刻把等著的畫出來。GDI 的東西（DC、DIB、字型）都在那條執行緒上建、上拆。"""

    def __init__(self, api) -> None:
        self.api = api
        self._lock = threading.Lock()
        self._fn: Callable[[], None] | None = None
        self._pending = False
        self._win = None
        self._dc = None
        self._dib = None
        self._old = None
        self._bits = ctypes.c_void_p()
        self._size = (0, 0)
        self._visible = False

    # ---- 別的執行緒叫的
    def wake(self, fn: Callable[[], None]) -> None:
        from .win32 import (MessageWindow, WS_EX_LAYERED, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_EX_TOPMOST,
                            WS_EX_TRANSPARENT)

        with self._lock:
            self._fn = fn
            pending, self._pending = self._pending, True
            if self._win is None:
                _gdi_api(self.api)
                self._win = MessageWindow(
                    self.api, "halo", dpi_aware=True,
                    ex_style=WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
                    handle=self._handle, on_thread=self._on_thread, setup=lambda hwnd: self._drain(),
                    teardown=self._teardown)
                self._win.start(timeout=0)  # 不等：建好的那一刻 setup 會把等著的畫出來
                return
            win = self._win
        if not pending:
            win.post(WM_APP_WAKE)  # 還沒建好就送不出去：沒關係，setup 會補

    def close(self) -> None:
        with self._lock:
            win, self._win = self._win, None
        if win is not None:
            win.close()

    # ---- 視窗的執行緒
    def _drain(self) -> None:
        with self._lock:
            self._pending = False
            fn = self._fn
        if fn is not None:
            fn()

    def _on_thread(self, msg, _wparam, _lparam) -> None:
        if msg == WM_APP_WAKE:
            self._drain()

    def _handle(self, hwnd, msg, wparam, lparam):
        if msg == WM_NCHITTEST:
            return HTTRANSPARENT   # 滑鼠穿過去（WS_EX_TRANSPARENT 之外再保險一次）
        if msg == WM_MOUSEACTIVATE:
            return MA_NOACTIVATE
        return None

    def _hwnd(self) -> int:
        win = self._win
        return win.hwnd if win is not None else 0

    def scale_at(self, x: int, y: int) -> float:
        from .win32 import MONITOR_DEFAULTTONEAREST

        fn = getattr(self.api, "get_dpi_for_monitor", None)
        if not fn:
            return 1.0
        w = self.api.w
        hmon = self.api.user32.MonitorFromPoint(w.POINT(int(x), int(y)), MONITOR_DEFAULTTONEAREST)
        dx, dy = w.UINT(), w.UINT()
        if not hmon or fn(hmon, MDT_EFFECTIVE_DPI, ctypes.byref(dx), ctypes.byref(dy)) != 0:
            return 1.0
        return (dx.value or 96) / 96

    def _dib_for(self, w_: int, h_: int):
        """（DC, DIB 的記憶體位址）：大小一樣就沿用。"""
        g = self.api.gdi32
        if (w_, h_) != self._size or not self._dc:
            self._free_dib()
            dc = g.CreateCompatibleDC(None)
            bits = ctypes.c_void_p()
            dib = g.CreateDIBSection(dc, ctypes.byref(_bitmap_info(w_, h_)), DIB_RGB_COLORS, ctypes.byref(bits), None, 0)
            if not dib or not bits.value:
                g.DeleteDC(dc)
                from .win32 import last_error

                raise OSError(f"CreateDIBSection 失敗（錯誤碼 {last_error()}）")
            self._old = g.SelectObject(dc, dib)
            self._dc, self._dib, self._bits, self._size = dc, dib, bits, (w_, h_)
        return self._dc, self._bits.value

    def _free_dib(self) -> None:
        g = self.api.gdi32
        if self._dc:
            if self._old:
                g.SelectObject(self._dc, self._old)
            g.DeleteDC(self._dc)
        if self._dib:
            g.DeleteObject(self._dib)
        self._dc = self._dib = self._old = None
        self._size = (0, 0)

    def present(self, frame: Frame, x: int, y: int) -> None:
        from .win32 import HWND_TOPMOST, SWP_NOACTIVATE, SWP_NOMOVE, SWP_NOSIZE, SWP_SHOWWINDOW

        hwnd = self._hwnd()
        if not hwnd:
            return
        u, w = self.api.user32, self.api.w
        dc, bits = self._dib_for(frame.width, frame.height)
        ctypes.memmove(bits, frame.data, len(frame.data))
        screen = u.GetDC(None)
        try:
            blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
            u.UpdateLayeredWindow(hwnd, screen, ctypes.byref(w.POINT(int(x), int(y))),
                                  ctypes.byref(w.SIZE(frame.width, frame.height)), dc, ctypes.byref(w.POINT(0, 0)),
                                  0, ctypes.byref(blend), ULW_ALPHA)
        finally:
            u.ReleaseDC(None, screen)
        # 每次換樣子都再放到最上層的最上面一次（啟動器也是「永遠在最上層」，後叫出來的會蓋住光圈）
        u.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                       SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | (0 if self._visible else SWP_SHOWWINDOW))
        self._visible = True

    def move(self, x: int, y: int) -> None:
        from .win32 import HWND_TOPMOST, SWP_NOACTIVATE, SWP_NOSIZE

        hwnd = self._hwnd()
        if hwnd:
            self.api.user32.SetWindowPos(hwnd, HWND_TOPMOST, int(x), int(y), 0, 0, SWP_NOSIZE | SWP_NOACTIVATE)

    def hide(self) -> None:
        from .win32 import SW_HIDE

        hwnd = self._hwnd()
        if hwnd and self._visible:
            self.api.user32.ShowWindow(hwnd, SW_HIDE)
        self._visible = False

    def text(self, s: str, px: int) -> Glyphs | None:
        """用 GDI 把字畫在一塊黑底上（白字、灰階反鋸齒），綠色那一格就是覆蓋率。Unicode 的 API（``…W``）。"""
        g, w = self.api.gdi32, self.api.w
        n = len(s.encode("utf-16-le")) // 2
        if not n:
            return None
        dc = g.CreateCompatibleDC(None)
        font = g.CreateFontW(-int(px), 0, 0, 0, 600, 0, 0, 0, DEFAULT_CHARSET, 0, 0, ANTIALIASED_QUALITY, 0, FONT)
        old_font = g.SelectObject(dc, font) if font else None
        dib = old_bmp = None
        try:
            size = w.SIZE()
            if not g.GetTextExtentPoint32W(dc, s, n, ctypes.byref(size)):
                return None
            tw, th = min(MAX_TEXT_PX, size.cx + 2), min(MAX_TEXT_PX, size.cy + 2)
            bits = ctypes.c_void_p()
            dib = g.CreateDIBSection(dc, ctypes.byref(_bitmap_info(tw, th)), DIB_RGB_COLORS, ctypes.byref(bits), None, 0)
            if not dib or not bits.value:
                return None
            old_bmp = g.SelectObject(dc, dib)
            ctypes.memset(bits.value, 0, tw * th * 4)
            g.SetBkMode(dc, TRANSPARENT_BK)
            g.SetTextColor(dc, 0x00FFFFFF)
            g.TextOutW(dc, 1, 1, s, n)
            g.GdiFlush()
            raw = ctypes.string_at(bits.value, tw * th * 4)
            return Glyphs(tw, th, raw[1::4])
        finally:
            if old_bmp:
                g.SelectObject(dc, old_bmp)
            if dib:
                g.DeleteObject(dib)
            if old_font:
                g.SelectObject(dc, old_font)
            if font:
                g.DeleteObject(font)
            g.DeleteDC(dc)

    def _teardown(self, _hwnd) -> None:
        self._free_dib()
        self._visible = False


def for_platform(platform) -> Overlay:
    """這個平台的光圈：dry-run 只記錄；Windows（真的 ``WindowsPlatform``）是分層小視窗；其他（macOS）先什麼都不畫。"""
    if getattr(platform, "dry_run", True):
        return RecordingOverlay()
    if os.name == "nt":
        from .win32 import WindowsPlatform

        if isinstance(platform, WindowsPlatform):
            return LayeredOverlay(Win32Layered(platform.api))
    return NullOverlay()
