"""產生 icon.ico / icon.png（exe 檔案、視窗左上角、工作列共用）。

用法：python tools/make_icon.py        （在專案的 .venv 內跑；需要 Pillow，已列在 requirements.txt）

圖案由 APP_NAME 確定性決定（同一個名字永遠長一樣）：
  - 兩個色相由名稱的 SHA-256 決定，畫成對角漸層的圓角方塊
  - 再依雜湊挑一種裝飾圖形（圓環 / 斜帶 / 點陣）
  - 中央放名稱的第一個字母
想換成自己設計的圖：直接改這支腳本的 draw_*() 或換掉 icon.ico（要內含 16/24/32/48/64/128/256 多尺寸）。
註：字母用系統字型（Segoe UI Bold / Arial Bold…），不同電腦字型缺失時會退回備用字型，字母外觀可能略有差異。
"""
import hashlib
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from version import APP_NAME  # noqa: E402

SS = 1024  # 超取樣畫布，最後再縮小
SIZES = (16, 24, 32, 48, 64, 128, 256)
FONT_CANDIDATES = (
    r"C:\Windows\Fonts\segoeuib.ttf",
    r"C:\Windows\Fonts\arialbd.ttf",
    "DejaVuSans-Bold.ttf",
)


def _hsv(h: float, s: float, v: float) -> tuple[int, int, int]:
    import colorsys
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, s, v)
    return int(r * 255), int(g * 255), int(b * 255)


def palette(name: str):
    d = hashlib.sha256(name.encode("utf-8")).digest()
    h1 = d[0] / 255
    h2 = (h1 + 0.08 + d[1] / 255 * 0.14) % 1.0
    return d, _hsv(h1, 0.62, 0.95), _hsv(h2, 0.80, 0.52)


def gradient(c1, c2) -> Image.Image:
    """對角線性漸層（左上 c1 -> 右下 c2）。"""
    small = Image.new("RGB", (256, 256))
    px = small.load()
    for y in range(256):
        for x in range(256):
            t = (x + y) / 510
            px[x, y] = tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))
    return small.resize((SS, SS), Image.BICUBIC)


def decoration(kind: int) -> Image.Image:
    """半透明白色裝飾層。"""
    layer = Image.new("RGBA", (SS, SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    white = (255, 255, 255, 46)
    if kind == 0:      # 同心圓環
        for r in (0.62, 0.46, 0.30):
            rr = SS * r
            d.ellipse((SS * 0.5 - rr, SS * 0.5 - rr, SS * 0.5 + rr, SS * 0.5 + rr), outline=white, width=int(SS * 0.04))
    elif kind == 1:    # 斜帶
        for off in (-0.25, 0.0, 0.25):
            o = SS * off
            d.polygon([(SS * 0.1 + o, SS), (SS * 0.3 + o, SS), (SS * 0.9 + o, 0), (SS * 0.7 + o, 0)], fill=white)
    else:              # 點陣
        step = SS // 6
        for gy in range(1, 6):
            for gx in range(1, 6):
                cx, cy, rr = gx * step, gy * step, SS * 0.022
                d.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), fill=(255, 255, 255, 70))
    return layer


def load_font(size: int):
    for path in FONT_CANDIDATES:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def build() -> Image.Image:
    d, c1, c2 = palette(APP_NAME)
    base = gradient(c1, c2).convert("RGBA")
    base.alpha_composite(decoration(d[2] % 3))

    letter = (APP_NAME.strip()[:1] or "?").upper()
    font = load_font(int(SS * 0.56))
    txt = Image.new("RGBA", (SS, SS), (0, 0, 0, 0))
    td = ImageDraw.Draw(txt)
    box = td.textbbox((0, 0), letter, font=font)
    x = (SS - (box[2] - box[0])) / 2 - box[0]
    y = (SS - (box[3] - box[1])) / 2 - box[1]
    shadow = Image.new("RGBA", (SS, SS), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).text((x + SS * 0.012, y + SS * 0.02), letter, font=font, fill=(0, 0, 0, 120))
    base.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(SS * 0.012)))
    td.text((x, y), letter, font=font, fill=(255, 255, 255, 255))
    base.alpha_composite(txt)

    mask = Image.new("L", (SS, SS), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, SS - 1, SS - 1), radius=int(SS * 0.22), fill=255)
    out = Image.new("RGBA", (SS, SS), (0, 0, 0, 0))
    out.paste(base, (0, 0), mask)
    return out


if __name__ == "__main__":
    img = build()
    img.resize((256, 256), Image.LANCZOS).save(ROOT / "icon.png")
    img.save(ROOT / "icon.ico", sizes=[(s, s) for s in SIZES])
    print(f"icon.ico（{len(SIZES)} 種尺寸）/ icon.png 已產生")
