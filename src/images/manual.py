"""Manual image provider: reuse an image dropped into ./manual_images/.

Useful as an offline fallback. Picks the newest image file by mtime.
"""
from __future__ import annotations

import shutil
from pathlib import Path

from ..config import Config
from .base import ImageError, ImageProvider

_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


class ManualProvider(ImageProvider):
    name = "manual"

    def __init__(self, cfg: Config):
        super().__init__(cfg)
        self.folder = Path(cfg.root) / "manual_images"

    def generate(self, prompt: str, out_path: Path, size: tuple[int, int]) -> Path:
        if not self.folder.exists():
            raise ImageError(f"manual_images folder not found: {self.folder}")
        candidates = [
            p for p in self.folder.iterdir() if p.suffix.lower() in _EXTS and p.is_file()
        ]
        if not candidates:
            raise ImageError(
                f"No images in {self.folder}. Drop a .jpg/.png there or use another provider."
            )
        newest = max(candidates, key=lambda p: p.stat().st_mtime)
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(newest, out_path)
        return out_path
