"""產生 icon.ico / icon.png（exe 檔案、視窗左上角、工作列共用）。

用法：python tools/make_icon.py        （在專案的 .venv 內跑；需要 Pillow，已列在 requirements.txt）
圖案：深藍黑圓角底，中央一本霓虹漸層（粉紅→紫→青）的筆記本，左側線圈孔，封面中央是發光鎖孔。
.ico 內含 16/24/32/48/64/128/256 多尺寸。
"""
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
SS = 1024
SIZES = (16, 24, 32, 48, 64, 128, 256)

PINK, PURPLE, CYAN = (255, 45, 120), (157, 78, 221), (0, 229, 255)


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def gradient(box_w, box_h):
    """對角漸層 粉紅 -> 紫 -> 青。"""
    small = Image.new("RGB", (128, 128))
    px = small.load()
    for y in range(128):
        for x in range(128):
            t = (x * 0.4 + y * 0.6) / 127
            px[x, y] = lerp(PINK, PURPLE, t * 2) if t < 0.5 else lerp(PURPLE, CYAN, (t - 0.5) * 2)
    return small.resize((box_w, box_h), Image.BICUBIC)


def build() -> Image.Image:
    bg = Image.new("RGBA", (SS, SS), (9, 14, 24, 255))
    # 背景微光
    glow_bg = Image.new("RGBA", (SS, SS), (0, 0, 0, 0))
    ImageDraw.Draw(glow_bg).ellipse((SS * 0.1, SS * 0.1, SS * 0.9, SS * 0.9), fill=(0, 120, 170, 55))
    bg.alpha_composite(glow_bg.filter(ImageFilter.GaussianBlur(SS * 0.12)))

    # 筆記本本體
    x0, y0, x1, y1 = SS * 0.23, SS * 0.15, SS * 0.79, SS * 0.85
    w, h = int(x1 - x0), int(y1 - y0)
    rad = int(SS * 0.07)
    body_mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(body_mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=rad, fill=255)

    # 外發光
    halo = Image.new("RGBA", (SS, SS), (0, 0, 0, 0))
    halo.paste(gradient(w, h).convert("RGBA"), (int(x0), int(y0)), body_mask)
    bg.alpha_composite(halo.filter(ImageFilter.GaussianBlur(SS * 0.035)))

    # 漸層邊框 + 深色封面
    book = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    book.paste(gradient(w, h).convert("RGBA"), (0, 0), body_mask)
    inset = int(SS * 0.022)
    inner_mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(inner_mask).rounded_rectangle((inset, inset, w - 1 - inset, h - 1 - inset),
                                                 radius=rad - inset // 2, fill=255)
    cover = Image.new("RGBA", (w, h), (13, 22, 38, 255))
    book.paste(cover, (0, 0), inner_mask)
    bg.alpha_composite(book, (int(x0), int(y0)))

    d = ImageDraw.Draw(bg)
    # 左側線圈孔
    for i in range(6):
        cy = y0 + h * (0.14 + i * 0.145)
        r = SS * 0.024
        cx = x0 + SS * 0.005
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=lerp(PINK, CYAN, i / 5))
        d.ellipse((cx - r * 0.45, cy - r * 0.45, cx + r * 0.45, cy + r * 0.45), fill=(9, 14, 24, 255))

    # 封面中央：鎖孔（發光）
    cx, cy = x0 + w * 0.56, y0 + h * 0.50
    lock = Image.new("RGBA", (SS, SS), (0, 0, 0, 0))
    ld = ImageDraw.Draw(lock)
    r = SS * 0.085
    ld.ellipse((cx - r, cy - r * 1.25, cx + r, cy + r * 0.75), fill=(255, 255, 255, 255))
    ld.polygon([(cx - r * 0.5, cy + r * 0.45), (cx + r * 0.5, cy + r * 0.45),
                (cx + r * 0.85, cy + r * 2.0), (cx - r * 0.85, cy + r * 2.0)], fill=(255, 255, 255, 255))
    # 鎖孔外框（漸層描邊的盾形圓）
    ring = Image.new("RGBA", (SS, SS), (0, 0, 0, 0))
    rr = SS * 0.2
    ImageDraw.Draw(ring).ellipse((cx - rr, cy - rr * 0.95, cx + rr, cy + rr * 1.05),
                                 outline=CYAN + (255,), width=int(SS * 0.016))
    glow = Image.new("RGBA", (SS, SS), (0, 0, 0, 0))
    glow.alpha_composite(ring)
    glow.alpha_composite(lock)
    bg.alpha_composite(glow.filter(ImageFilter.GaussianBlur(SS * 0.02)))
    bg.alpha_composite(ring)
    bg.alpha_composite(lock)

    # 封面上方兩條「文字行」暗示筆記
    for k, (yy, ww) in enumerate(((0.22, 0.30), (0.30, 0.20))):
        d.rounded_rectangle((x0 + w * 0.26, y0 + h * yy, x0 + w * (0.26 + ww * 1.4), y0 + h * yy + SS * 0.022),
                            radius=int(SS * 0.011), fill=(70, 110, 150, 255))

    # 圓角外框遮罩
    mask = Image.new("L", (SS, SS), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, SS - 1, SS - 1), radius=int(SS * 0.22), fill=255)
    out = Image.new("RGBA", (SS, SS), (0, 0, 0, 0))
    out.paste(bg, (0, 0), mask)
    return out


if __name__ == "__main__":
    img = build()
    img.resize((256, 256), Image.LANCZOS).save(ROOT / "icon.png")
    img.save(ROOT / "icon.ico", sizes=[(s, s) for s in SIZES])
    print(f"icon.ico（{len(SIZES)} 種尺寸）/ icon.png 已產生")
