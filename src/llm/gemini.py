"""Google Gemini provider (google-genai SDK)."""
from __future__ import annotations

import time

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
        # A hung socket used to block the whole daily run forever (a single
        # request kept a LaunchAgent alive for 28h). Bound every call.
        self._client = genai.Client(
            api_key=cfg.llm.gemini_api_key,
            http_options=genai.types.HttpOptions(timeout=90_000),
        )

    def generate(self, system: str, user: str) -> str:
        # Free-tier Gemini frequently returns 503/429 during demand spikes;
        # retry those with a short backoff instead of failing the whole slot.
        # DNS/connection errors are usually the home network blinking, so they
        # deserve a retry too instead of losing the slot immediately.
        transient = (
            "503", "429", "unavailable", "high demand", "overloaded",
            "resource_exhausted", "nodename nor servname",
            "name or service not known", "temporary failure in name resolution",
            "connection reset", "connection aborted", "timed out", "timeout",
        )
        delays = [2, 5, 10, 20, 30]
        last: Exception | None = None
        for attempt in range(len(delays) + 1):
            try:
                resp = self._client.models.generate_content(
                    model=self.cfg.llm.model,
                    contents=f"{system}\n\n{user}",
                )
                text = getattr(resp, "text", None)
                if not text:
                    raise LLMError("Gemini returned an empty response")
                return text
            except Exception as e:  # SDK raises many types
                last = e
                message = str(e).lower()
                if attempt < len(delays) and any(t in message for t in transient):
                    time.sleep(delays[attempt])
                    continue
                break
        raise LLMError(f"Gemini request failed: {last}") from last
