"""系統匣的圖示：用 Pillow 畫一顆發光的小球（跟右邊那一排同一種），不放圖檔。"""

from __future__ import annotations

import math


def tray_image(size: int = 64):
    from PIL import Image, ImageDraw, ImageFilter

    s = size * 4  # 畫大再縮小，邊緣才平滑
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    glow = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((s * .1, s * .1, s * .9, s * .9), fill=(124, 92, 255, 170))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(s * .06)))
    orb = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(orb)
    c0, c1 = (34, 211, 238), (124, 92, 255)
    r = s * .36
    for i in range(int(r), 0, -2):  # 由外往內：紫 → 青，中間偏上亮一點
        k = i / r
        col = tuple(int(c0[j] * (1 - k) + c1[j] * k) for j in range(3))
        cy = s / 2 + (1 - k) * s * .06
        d.ellipse((s / 2 - i, cy - i, s / 2 + i, cy + i), fill=col + (255,))
    img.alpha_composite(orb)
    star = ImageDraw.Draw(img)  # ✦：四個尖的星
    cx, cy, R, rr = s / 2, s / 2, s * .2, s * .055
    pts = []
    for n in range(8):
        a = -math.pi / 2 + n * math.pi / 4
        rad = R if n % 2 == 0 else rr
        pts.append((cx + rad * math.cos(a), cy + rad * math.sin(a)))
    star.polygon(pts, fill=(255, 255, 255, 245))
    return img.resize((size, size), Image.LANCZOS)
