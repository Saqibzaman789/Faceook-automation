"""Google Gemini provider (google-genai SDK)."""
from __future__ import annotations

from ..config import Config
from .base import LLMError, LLMProvider


class GeminiProvider(LLMProvider):
    name = "gemini"

    def __init__(self, cfg: Config):
        super().__init__(cfg)
        if not cfg.llm.gemini_api_key:
            raise LLMError("GEMINI_API_KEY is not set in .env")
        try:
            from google import genai
        except ImportError as e:  # pragma: no cover - depends on env
            raise LLMError("google-genai is not installed. Run: pip install google-genai") from e
        self._genai = genai
        self._client = genai.Client(api_key=cfg.llm.gemini_api_key)

    def generate(self, system: str, user: str) -> str:
        try:
            resp = self._client.models.generate_content(
                model=self.cfg.llm.model,
                contents=f"{system}\n\n{user}",
            )
        except Exception as e:  # SDK raises many types
            raise LLMError(f"Gemini request failed: {e}") from e
        text = getattr(resp, "text", None)
        if not text:
            raise LLMError("Gemini returned an empty response")
        return text
