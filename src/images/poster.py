"""Local, offline image provider: a clean gradient poster drawn with Pillow.

Used as a reliable fallback when AI image providers are unavailable (rate
limits, quota, no key). It never calls the network, so ``schedule-week`` and
daily runs always produce an image. The optional title overlay (overlay.py)
can draw the headline on top.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from PIL import Image, ImageDraw

from ..config import Config
from .base import ImageProvider

# Pleasant gradient pairs; one is picked deterministically from the prompt.
_PALETTES = [
    ((37, 99, 235), (14, 165, 233)),    # blue -> sky
    ((16, 185, 129), (5, 150, 105)),    # emerald
    ((139, 92, 246), (99, 102, 241)),   # violet -> indigo
    ((249, 115, 22), (234, 88, 12)),    # orange
    ((236, 72, 153), (219, 39, 119)),   # pink
    ((20, 184, 166), (6, 95, 70)),      # teal
    ((30, 41, 59), (71, 85, 105)),      # slate
]


def _lerp(a: int, b: int, t: float) -> int:
    return int(a + (b - a) * t)


class PosterProvider(ImageProvider):
    name = "poster"

    def __init__(self, cfg: Config):
        super().__init__(cfg)

    def generate(self, prompt: str, out_path: Path, size: tuple[int, int]) -> Path:
        w, h = size
        seed = int(hashlib.md5((prompt or "").encode("utf-8")).hexdigest(), 16)
        top, bottom = _PALETTES[seed % len(_PALETTES)]

        img = Image.new("RGB", (w, h), top)
        draw = ImageDraw.Draw(img, "RGBA")

        for y in range(h):
            t = y / max(1, h - 1)
            col = (_lerp(top[0], bottom[0], t), _lerp(top[1], bottom[1], t), _lerp(top[2], bottom[2], t))
            draw.line([(0, y), (w, y)], fill=col)

        rng = seed
        for _ in range(6):
            rng = (rng * 1103515245 + 12345) & 0x7FFFFFFF
            cx = rng % w
            rng = (rng * 1103515245 + 12345) & 0x7FFFFFFF
            cy = rng % h
            rng = (rng * 1103515245 + 12345) & 0x7FFFFFFF
            radius = int(w * (0.12 + (rng % 100) / 100 * 0.25))
            alpha = 18 + (rng % 30)
            draw.ellipse(
                (cx - radius, cy - radius, cx + radius, cy + radius),
                fill=(255, 255, 255, alpha),
            )

        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(out_path, "JPEG", quality=90)
        return out_path
