"""Anthropic provider (anthropic SDK)."""
from __future__ import annotations

from ..config import Config
from .base import LLMError, LLMProvider


class AnthropicProvider(LLMProvider):
    name = "anthropic"

    def __init__(self, cfg: Config):
        super().__init__(cfg)
        if not cfg.llm.anthropic_api_key:
            raise LLMError("ANTHROPIC_API_KEY is not set in .env")
        try:
            import anthropic
        except ImportError as e:  # pragma: no cover
            raise LLMError("anthropic is not installed. Run: pip install anthropic") from e
        self._client = anthropic.Anthropic(api_key=cfg.llm.anthropic_api_key)

    def generate(self, system: str, user: str) -> str:
        try:
            resp = self._client.messages.create(
                model=self.cfg.llm.model,
                max_tokens=2000,
                system=system,
                messages=[{"role": "user", "content": user}],
            )
        except Exception as e:
            raise LLMError(f"Anthropic request failed: {e}") from e
        parts = [b.text for b in resp.content if getattr(b, "type", "") == "text"]
        text = "".join(parts)
        if not text:
            raise LLMError("Anthropic returned an empty response")
        return text
