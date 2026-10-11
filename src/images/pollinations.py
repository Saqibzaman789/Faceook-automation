"""Pollinations.ai image provider (free, no API key).

Quality control is limited, so prompts must be explicit (handled in content.py).
The public endpoint is rate-limited, so we retry with backoff and add a random
seed; the caller additionally falls back to a local poster if this still fails.
"""
from __future__ import annotations

import random
import time
from pathlib import Path
from urllib.parse import quote

import requests

from ..config import Config
from .base import ImageError, ImageProvider


class PollinationsProvider(ImageProvider):
    name = "pollinations"
    BASE = "https://image.pollinations.ai/prompt"

    def __init__(self, cfg: Config):
        super().__init__(cfg)
        self.session = requests.Session()

    def generate(self, prompt: str, out_path: Path, size: tuple[int, int]) -> Path:
        w, h = size
        url = f"{self.BASE}/{quote(prompt, safe='')}"
        params = {
            "width": w,
            "height": h,
            "nologo": "true",
            "model": self.cfg.image.model or "flux",
        }
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)

        last_err: Exception | None = None
        delay = 5
        for attempt in range(1, 4):
            try:
                resp = self.session.get(
                    url,
                    params={**params, "seed": random.randint(1, 1_000_000)},
                    timeout=180,
                )
                if resp.status_code != 200:
                    raise ImageError(
                        f"Pollinations HTTP {resp.status_code}: {resp.text[:120]}"
                    )
                if not resp.content or not resp.headers.get("content-type", "").startswith("image"):
                    raise ImageError("Pollinations did not return an image")
                out_path.write_bytes(resp.content)
                return out_path
            except (requests.RequestException, ImageError) as e:
                last_err = e
                if attempt < 3:
                    time.sleep(delay)
                    delay *= 3
        raise ImageError(f"Pollinations request failed: {last_err}")

