"""OpenAI image provider (gpt-image-1)."""
from __future__ import annotations

import base64
from pathlib import Path

from ..config import Config
from .base import ImageError, ImageProvider

_SIZES = {
    (1024, 1024): "1024x1024",
    (1024, 1536): "1024x1536",
    (1536, 1024): "1536x1024",
}


class OpenAIImageProvider(ImageProvider):
    name = "openai"

    def __init__(self, cfg: Config):
        super().__init__(cfg)
        if not cfg.llm.openai_api_key:
            raise ImageError("OPENAI_API_KEY is not set in .env")
        try:
            from openai import OpenAI
        except ImportError as e:  # pragma: no cover
            raise ImageError("openai is not installed. Run: pip install openai") from e
        self._client = OpenAI(api_key=cfg.llm.openai_api_key)

    def generate(self, prompt: str, out_path: Path, size: tuple[int, int]) -> Path:
        api_size = _SIZES.get(size, "1024x1536")
        model = self.cfg.image.model or "gpt-image-1"
        try:
            resp = self._client.images.generate(
                model=model, prompt=prompt, size=api_size, n=1
            )
        except Exception as e:
            raise ImageError(f"OpenAI image request failed: {e}") from e
        b64 = resp.data[0].b64_json
        if not b64:
            raise ImageError("OpenAI returned no image data")
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(base64.b64decode(b64))
        return out_path
