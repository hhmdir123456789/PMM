# -*- coding: utf-8 -*-
"""生成 GitHub 社交预览图（1280×640）

用法：python tools/make_social_preview.py
输出：docs/screenshots/social-preview.png
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "docs" / "screenshots" / "01-memories.png"
OUT = ROOT / "docs" / "screenshots" / "social-preview.png"

W, H = 1280, 640
BAR = 76
TITLE = "PMM · 本地优先的个人记忆体"
URL = "github.com/hhmdir123456789/PMM"


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    name = "msyhbd.ttc" if bold else "msyh.ttc"
    return ImageFont.truetype(str(Path(r"C:\Windows\Fonts") / name), size)


def main() -> int:
    if not SRC.exists():
        print(f"缺少源图：{SRC}")
        return 1

    shot = Image.open(SRC).convert("RGB")
    scale = W / shot.width
    shot = shot.resize((W, round(shot.height * scale)), Image.LANCZOS)
    shot = shot.crop((0, 0, W, H - BAR))

    canvas = Image.new("RGB", (W, H), (11, 18, 32))
    canvas.paste(shot, (0, BAR))

    d = ImageDraw.Draw(canvas)
    d.rectangle([0, BAR - 2, W, BAR - 1], fill=(38, 58, 88))

    d.text((24, 18), TITLE, font=font(30, bold=True), fill=(232, 240, 255))

    f_url = font(17)
    box = d.textbbox((0, 0), URL, font=f_url)
    d.text((W - 24 - (box[2] - box[0]), 30), URL, font=f_url,
           fill=(118, 170, 226))

    canvas.save(OUT, optimize=True)
    print(f"已生成 {OUT}  {canvas.width}×{canvas.height}  {OUT.stat().st_size // 1024} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
