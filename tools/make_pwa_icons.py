"""產生 PWA 圖示（docs/）：icon-192 / icon-512（any）、icon-maskable-512、apple-touch-icon（180）、favicon.ico。
用法：python tools/make_pwa_icons.py   （設計改了就改 tools/make_icon.py 再重跑這支）"""
from pathlib import Path

from PIL import Image

import make_icon

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
BG = (9, 14, 24, 255)


def main() -> None:
    DOCS.mkdir(exist_ok=True)
    base = make_icon.build()                                   # 1024，圓角、外側透明
    base.resize((192, 192), Image.LANCZOS).save(DOCS / "icon-192.png")
    base.resize((512, 512), Image.LANCZOS).save(DOCS / "icon-512.png")

    # iOS 主畫面圖示不能有透明：鋪滿深色底（系統自己切圓角）
    ios = Image.new("RGBA", (1024, 1024), BG)
    ios.alpha_composite(base)
    ios.convert("RGB").resize((180, 180), Image.LANCZOS).save(DOCS / "apple-touch-icon.png")

    # maskable：滿版深色底，圖案縮到中央 70%（安全區），被系統裁成圓形 / 圓角也不會切到內容
    mk = Image.new("RGBA", (1024, 1024), BG)
    inner = base.resize((716, 716), Image.LANCZOS)
    mk.alpha_composite(inner, (154, 154))
    mk.convert("RGB").resize((512, 512), Image.LANCZOS).save(DOCS / "icon-maskable-512.png")

    base.save(DOCS / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
    print("PWA icons ->", DOCS)


if __name__ == "__main__":
    main()
