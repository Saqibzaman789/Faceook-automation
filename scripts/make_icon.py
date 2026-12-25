"""Generate the FB AutoPost desktop app icon (PNG, ICO and macOS ICNS).

Usage:
    python scripts/make_icon.py
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
SIZE = 1024


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        r"C:\Windows\Fonts\arialbd.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    for path in candidates:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def make_icon() -> Path:
    ASSETS.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Rounded dark-navy tile with a subtle vertical gradient.
    radius = int(SIZE * 0.22)
    mask = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, SIZE - 1, SIZE - 1), radius=radius, fill=255)
    grad = Image.new("RGBA", (SIZE, SIZE))
    gdraw = ImageDraw.Draw(grad)
    for y in range(SIZE):
        t = y / (SIZE - 1)
        color = (
            int(18 + t * 8),
            int(34 + t * 14),
            int(62 + t * 22),
            255,
        )
        gdraw.line((0, y, SIZE, y), fill=color)
    img.paste(grad, (0, 0), mask)

    # Soft blue glow behind the main badge.
    glow = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((SIZE * 0.16, SIZE * 0.14, SIZE * 0.84, SIZE * 0.82),
                                 fill=(24, 119, 242, 120))
    glow = glow.filter(ImageFilter.GaussianBlur(SIZE * 0.09))
    glow.putalpha(Image.composite(glow.getchannel("A"), Image.new("L", (SIZE, SIZE), 0), mask))
    img = Image.alpha_composite(img, glow)
    draw = ImageDraw.Draw(img)

    # Facebook-blue circular badge with a thin highlight ring.
    badge = (int(SIZE * 0.20), int(SIZE * 0.16), int(SIZE * 0.80), int(SIZE * 0.76))
    draw.ellipse(badge, fill=(24, 119, 242, 255), outline=(88, 165, 255, 255), width=14)

    # Crisp white "f" mark.
    font = _font(int(SIZE * 0.52))
    f_char = "f"
    bbox = draw.textbbox((0, 0), f_char, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    tx = (badge[0] + badge[2]) / 2 - tw / 2 - bbox[0] + SIZE * 0.03
    ty = (badge[1] + badge[3]) / 2 - th / 2 - bbox[1] - SIZE * 0.02
    draw.text((tx, ty), f_char, font=font, fill=(255, 255, 255, 255))

    # Small green "auto" spark in the bottom-right corner.
    spark_cx, spark_cy = int(SIZE * 0.77), int(SIZE * 0.77)
    sr = int(SIZE * 0.13)
    draw.ellipse((spark_cx - sr, spark_cy - sr, spark_cx + sr, spark_cy + sr),
                 fill=(34, 197, 94, 255), outline=(18, 34, 62, 255), width=12)
    bolt = [(spark_cx + 10, spark_cy - 62), (spark_cx - 36, spark_cy + 4),
            (spark_cx - 2, spark_cy + 4), (spark_cx - 18, spark_cy + 66),
            (spark_cx + 40, spark_cy - 10), (spark_cx + 6, spark_cy - 10)]
    draw.polygon(bolt, fill=(255, 255, 255, 255))

    # Save high-resolution PNG and Windows ICO.
    png = ASSETS / "app.png"
    ico = ASSETS / "app.ico"
    img.resize((512, 512), Image.Resampling.LANCZOS).save(png)
    img.resize((256, 256), Image.Resampling.LANCZOS).save(
        ico, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48),
                                  (64, 64), (128, 128), (256, 256)])

    # macOS ICNS via iconutil when available.
    if shutil.which("iconutil"):
        iconset = Path(tempfile.mkdtemp(prefix="fbautopost-iconset-")) / "app.iconset"
        iconset.mkdir(parents=True, exist_ok=True)
        for px in (16, 32, 128, 256, 512):
            resized = img.resize((px, px), Image.Resampling.LANCZOS)
            resized.save(iconset / f"icon_{px}x{px}.png")
            if px <= 512:
                resized2 = img.resize((px * 2, px * 2), Image.Resampling.LANCZOS)
                resized2.save(iconset / f"icon_{px}x{px}@2x.png")
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(ASSETS / "app.icns")],
                       check=False)
        shutil.rmtree(iconset.parent, ignore_errors=True)
    return ico


if __name__ == "__main__":
    print(make_icon())
