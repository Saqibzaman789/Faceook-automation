"""Local Ollama provider (no API key, uses the OpenAI-compatible endpoint)."""
from __future__ import annotations

import requests

from ..config import Config
from .base import LLMError, LLMProvider


class OllamaProvider(LLMProvider):
    name = "ollama"

    def __init__(self, cfg: Config):
        super().__init__(cfg)
        self.host = cfg.llm.ollama_host.rstrip("/")

    def generate(self, system: str, user: str) -> str:
        try:
            resp = requests.post(
                f"{self.host}/api/chat",
                json={
                    "model": self.cfg.llm.model,
                    "stream": False,
                    "format": "json",
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                },
                timeout=180,
            )
            resp.raise_for_status()
        except requests.RequestException as e:
            raise LLMError(f"Ollama request failed: {e}") from e
        text = (resp.json().get("message") or {}).get("content")
        if not text:
            raise LLMError("Ollama returned an empty response")
        return text
