"""Google Gemini / Imagen image provider (google-genai SDK)."""
from __future__ import annotations

from pathlib import Path

from ..config import Config
from .base import ImageError, ImageProvider


class GeminiImageProvider(ImageProvider):
    name = "gemini"

    def __init__(self, cfg: Config):
        super().__init__(cfg)
        if not cfg.llm.gemini_api_key:
            raise ImageError("GEMINI_API_KEY is not set in .env")
        try:
            from google import genai
        except ImportError as e:  # pragma: no cover
            raise ImageError("google-genai is not installed. Run: pip install google-genai") from e
        self._genai = genai
        self._client = genai.Client(api_key=cfg.llm.gemini_api_key)

    def _aspect(self, size: tuple[int, int]) -> str:
        w, h = size
        ratio = w / h
        options = {
            "1:1": 1.0,
            "3:4": 0.75,
            "4:3": 1.3333,
            "9:16": 0.5625,
            "16:9": 1.7777,
        }
        return min(options, key=lambda k: abs(options[k] - ratio))

    def generate(self, prompt: str, out_path: Path, size: tuple[int, int]) -> Path:
        from google.genai import types

        model = self.cfg.image.model or "imagen-3.0-generate-002"
        try:
            result = self._client.models.generate_images(
                model=model,
                prompt=prompt,
                config=types.GenerateImagesConfig(
                    number_of_images=1, aspect_ratio=self._aspect(size)
                ),
            )
        except Exception as e:
            raise ImageError(f"Gemini image request failed: {e}") from e
        images = getattr(result, "generated_images", None)
        if not images:
            raise ImageError("Gemini returned no images")
        data = images[0].image.image_bytes
        if not data:
            raise ImageError("Gemini returned empty image bytes")
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(data)
        return out_path
