"""Image provider interface, factory, and output validation."""
from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from PIL import Image

from ..config import Config


class ImageError(Exception):
    pass


class ImageProvider(ABC):
    name: str = "base"

    def __init__(self, cfg: Config):
        self.cfg = cfg

    @abstractmethod
    def generate(self, prompt: str, out_path: Path, size: tuple[int, int]) -> Path:
        """Write an image to out_path and return it."""


def finalize_image(
    path: Path,
    size: tuple[int, int] | None = None,
    min_short_side: int = 800,
    max_bytes: int = 8 * 1024 * 1024,
) -> Path:
    """Validate + normalise an image: real file, big enough, JPEG q90, < 8MB.

    Resizes up to ``size`` (cover-crop) when given, otherwise only enforces that
    the short side is large enough (upscaling if necessary).
    """
    path = Path(path)
    if not path.exists() or path.stat().st_size == 0:
        raise ImageError(f"Image missing or empty: {path}")
    try:
        img = Image.open(path)
        img.load()
    except Exception as e:
        raise ImageError(f"Not a valid image: {path} ({e})") from e

    img = img.convert("RGB")

    if size is not None:
        img = _cover_resize(img, size)
    else:
        w, h = img.size
        if min(w, h) < min_short_side:
            scale = min_short_side / min(w, h)
            img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)

    # Re-encode as JPEG q90; shrink quality until under the size cap.
    quality = 90
    while True:
        img.save(path, "JPEG", quality=quality, optimize=True)
        if path.stat().st_size <= max_bytes or quality <= 60:
            break
        quality -= 10
    return path


def _cover_resize(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Resize preserving aspect ratio and centre-crop to exactly ``size``."""
    tw, th = size
    w, h = img.size
    scale = max(tw / w, th / h)
    nw, nh = max(1, int(w * scale)), max(1, int(h * scale))
    img = img.resize((nw, nh), Image.LANCZOS)
    left = (nw - tw) // 2
    top = (nh - th) // 2
    return img.crop((left, top, left + tw, top + th))


def generate_image(
    cfg: Config,
    prompt: str,
    out_path: Path,
    size: tuple[int, int] | None = None,
    attempts: int = 3,
) -> Path:
    """Generate, finalize, and (on repeated failure) fall back to manual images.

    Never returns a broken/empty image: raises ImageError if everything fails.
    """
    size = size or cfg.image_size
    out_path = Path(out_path)
    provider = get_image_provider(cfg)
    last_err: Exception | None = None

    for attempt in range(1, attempts + 1):
        try:
            provider.generate(prompt, out_path, size)
            return finalize_image(out_path, size)
        except ImageError as e:
            last_err = e

    if provider.name != "poster":
        try:
            from .poster import PosterProvider

            PosterProvider(cfg).generate(prompt, out_path, size)
            return finalize_image(out_path, size)
        except ImageError as e:
            last_err = e

    if provider.name != "manual":
        try:
            from .manual import ManualProvider

            ManualProvider(cfg).generate(prompt, out_path, size)
            return finalize_image(out_path, size)
        except ImageError as e:
            last_err = e

    raise ImageError(
        f"Image generation failed after {attempts} attempts and fallbacks: {last_err}"
    )


def get_image_provider(cfg: Config) -> ImageProvider:
    provider = (cfg.image.provider or "").lower()
    if provider == "gemini":
        from .gemini_image import GeminiImageProvider

        return GeminiImageProvider(cfg)
    if provider == "openai":
        from .openai_image import OpenAIImageProvider

        return OpenAIImageProvider(cfg)
    if provider == "pollinations":
        from .pollinations import PollinationsProvider

        return PollinationsProvider(cfg)
    if provider == "manual":
        from .manual import ManualProvider

        return ManualProvider(cfg)
    if provider == "poster":
        from .poster import PosterProvider

        return PosterProvider(cfg)
    raise ImageError(
        f"Unknown IMAGE_PROVIDER '{cfg.image.provider}'. "
        "Use one of: gemini | openai | pollinations | manual | poster"
    )
