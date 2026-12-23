"""畫 GestureToy.exe 的圖示（packaging/gesture_toy.ico）。原創：一顆發光的球＋往上滑的箭頭與拖影＋一顆小星。

    python packaging/make_icon.py            # 重畫 gesture_toy.ico
    python packaging/make_icon.py --png x.png  # 另外存一張 256 px 的 PNG 預覽

- 顏色跟網頁一樣（web/app.css 的 --cyan、--violet、--pink，底色接近 --bg）：exe、系統匣、網頁看起來是同一個東西。
- 意思：「手指由下往上一滑，球就浮上來」——就是叫出選單的那個手勢。
- 需要 Pillow 與 numpy（鏡頭套件會一起裝）。.ico 已經在版控裡，打包時不需要重畫。
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parent
S = 1024  # 先畫大張再縮，邊緣才平滑
SIZES = [16, 20, 24, 32, 40, 48, 64, 128, 256]

BG = (11, 13, 26)
CYAN = np.array([34, 211, 238], dtype=float)
VIOLET = np.array([139, 92, 246], dtype=float)
PINK = np.array([244, 114, 182], dtype=float)


def _diagonal_gradient(size: int) -> Image.Image:
    """左上 cyan → 中間 violet → 右下 pink。"""
    y, x = np.mgrid[0:size, 0:size] / (size - 1)
    t = ((x + y) / 2)[..., None]
    first = CYAN + (VIOLET - CYAN) * np.clip(t / 0.55, 0, 1)
    second = VIOLET + (PINK - VIOLET) * np.clip((t - 0.55) / 0.45, 0, 1)
    rgb = np.where(t < 0.55, first, second)
    return Image.fromarray(rgb.astype(np.uint8), "RGB")


def _circle_mask(size: int, box: tuple[float, float, float, float], blur: float = 0) -> Image.Image:
    m = Image.new("L", (size, size), 0)
    ImageDraw.Draw(m).ellipse(box, fill=255)
    return m.filter(ImageFilter.GaussianBlur(blur)) if blur else m


def draw() -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    # 底：深色圓角方塊（Windows 工作列上深淺背景都看得清楚）
    plate = Image.new("L", (S, S), 0)
    ImageDraw.Draw(plate).rounded_rectangle((24, 24, S - 24, S - 24), radius=int(S * 0.22), fill=255)
    img.paste(Image.new("RGBA", (S, S), BG + (255,)), (0, 0), plate)

    cx, cy, rad = S * 0.5, S * 0.53, S * 0.33
    orb_box = (cx - rad, cy - rad, cx + rad, cy + rad)
    grad = _diagonal_gradient(S).convert("RGBA")

    # 光暈：球的顏色糊開，只留在底板裡
    glow_mask = _circle_mask(S, (cx - rad * 1.12, cy - rad * 1.12, cx + rad * 1.12, cy + rad * 1.12), blur=S * 0.05)
    glow_mask = ImageChops.multiply(glow_mask, plate).point(lambda v: int(v * 0.55))
    img.paste(grad, (0, 0), glow_mask)

    # 球本體：漸層＋右下的陰影＋左上的高光
    orb = grad.copy()
    shade = Image.new("L", (S, S), 0)
    ImageDraw.Draw(shade).ellipse((cx - rad * 0.55, cy - rad * 0.75, cx + rad * 1.45, cy + rad * 1.25), fill=80)
    shade = ImageChops.multiply(shade.filter(ImageFilter.GaussianBlur(S * 0.06)), _circle_mask(S, orb_box))
    orb = Image.composite(Image.new("RGBA", (S, S), (20, 10, 60, 255)), orb, shade)
    hi = _circle_mask(S, (cx - rad * 0.78, cy - rad * 0.86, cx - rad * 0.05, cy - rad * 0.28), blur=S * 0.035)
    hi = hi.point(lambda v: int(v * 0.55))
    orb = Image.composite(Image.new("RGBA", (S, S), (255, 255, 255, 255)), orb, hi)
    img.paste(orb, (0, 0), _circle_mask(S, orb_box, blur=1.5))

    # 往上滑：一道漸淡的拖影＋箭頭
    ink = Image.new("L", (S, S), 0)
    d = ImageDraw.Draw(ink)
    w = int(S * 0.062)
    top, bottom = cy - rad * 0.42, cy + rad * 0.62
    steps = 48
    for i in range(steps):  # 拖影：越往下越淡
        y0 = top + (bottom - top) * i / steps
        y1 = top + (bottom - top) * (i + 1) / steps
        alpha = int(255 * (1 - i / steps) ** 1.4)
        d.rounded_rectangle((cx - w / 2, y0, cx + w / 2, y1 + 1), radius=w // 2 if i == 0 else 0, fill=alpha)
    arm = rad * 0.46
    tip = (cx, cy - rad * 0.55)
    d.line([(cx - arm, tip[1] + arm * 0.95), tip, (cx + arm, tip[1] + arm * 0.95)], fill=255, width=w, joint="curve")
    for px, py in ((cx - arm, tip[1] + arm * 0.95), tip, (cx + arm, tip[1] + arm * 0.95)):
        d.ellipse((px - w / 2, py - w / 2, px + w / 2, py + w / 2), fill=255)
    shadow = ink.filter(ImageFilter.GaussianBlur(S * 0.02)).point(lambda v: int(v * 0.45))
    img.paste(Image.new("RGBA", (S, S), (30, 12, 70, 255)), (0, int(S * 0.012)), shadow)
    img.paste(Image.new("RGBA", (S, S), (255, 255, 255, 255)), (0, 0), ink)

    # 小星（右上）：四角星，跟網頁標題的 ✦ 呼應
    star = Image.new("L", (S, S), 0)
    sx, sy, sr = S * 0.80, S * 0.19, S * 0.085
    k = sr * 0.22
    ImageDraw.Draw(star).polygon([(sx, sy - sr), (sx + k, sy - k), (sx + sr, sy), (sx + k, sy + k),
                                  (sx, sy + sr), (sx - k, sy + k), (sx - sr, sy), (sx - k, sy - k)], fill=255)
    img.paste(Image.new("RGBA", (S, S), tuple(int(c) for c in CYAN) + (255,)), (0, 0),
              star.filter(ImageFilter.GaussianBlur(S * 0.02)))
    img.paste(Image.new("RGBA", (S, S), (255, 255, 255, 255)), (0, 0), star)

    # 最後才裁成圓角方塊：光暈不會溢出去
    alpha = ImageChops.multiply(img.getchannel("A"), plate)
    img.putalpha(alpha)
    return img


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=HERE / "gesture_toy.ico")
    ap.add_argument("--png", type=Path, help="另外存一張 256 px 的 PNG 預覽")
    args = ap.parse_args()
    big = draw().resize((256, 256), Image.Resampling.LANCZOS)
    big.save(args.out, format="ICO", sizes=[(s, s) for s in SIZES])
    if args.png:
        big.save(args.png, format="PNG")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
