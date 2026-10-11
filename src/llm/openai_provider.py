"""OpenAI provider (openai SDK)."""
from __future__ import annotations

from ..config import Config
from .base import LLMError, LLMProvider


class OpenAIProvider(LLMProvider):
    name = "openai"

    def __init__(self, cfg: Config):
        super().__init__(cfg)
        if not cfg.llm.openai_api_key:
            raise LLMError("OPENAI_API_KEY is not set in .env")
        try:
            from openai import OpenAI
        except ImportError as e:  # pragma: no cover
            raise LLMError("openai is not installed. Run: pip install openai") from e
        self._client = OpenAI(api_key=cfg.llm.openai_api_key)

    def generate(self, system: str, user: str) -> str:
        try:
            resp = self._client.chat.completions.create(
                model=self.cfg.llm.model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                response_format={"type": "json_object"},
            )
        except Exception as e:
            raise LLMError(f"OpenAI request failed: {e}") from e
        text = resp.choices[0].message.content if resp.choices else None
        if not text:
            raise LLMError("OpenAI returned an empty response")
        return text
