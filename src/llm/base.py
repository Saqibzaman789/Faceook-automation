"""LLM provider interface + factory."""
from __future__ import annotations

from abc import ABC, abstractmethod

from ..config import Config


class LLMError(Exception):
    pass


class LLMProvider(ABC):
    """A minimal text-generation interface. Returns raw text (expected JSON)."""

    name: str = "base"

    def __init__(self, cfg: Config):
        self.cfg = cfg

    @abstractmethod
    def generate(self, system: str, user: str) -> str:
        """Return the model's raw text response."""


def get_llm(cfg: Config) -> LLMProvider:
    provider = (cfg.llm.provider or "").lower()
    if provider == "gemini":
        from .gemini import GeminiProvider

        return GeminiProvider(cfg)
    if provider == "openai":
        from .openai_provider import OpenAIProvider

        return OpenAIProvider(cfg)
    if provider == "anthropic":
        from .anthropic_provider import AnthropicProvider

        return AnthropicProvider(cfg)
    if provider == "ollama":
        from .ollama import OllamaProvider

        return OllamaProvider(cfg)
    raise LLMError(
        f"Unknown LLM_PROVIDER '{cfg.llm.provider}'. "
        "Use one of: gemini | openai | anthropic | ollama"
    )
