"""Optional LLM interface for Layer-3 interpretative daily digests (disabled by default)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

import httpx

from app.config import Settings


class LLMUnavailableError(RuntimeError):
    """Raised when an optional LLM digest is requested without a configured provider."""


class LLMCallError(RuntimeError):
    """Raised when a configured LLM provider fails."""


@dataclass(frozen=True)
class ChatTurn:
    role: str
    content: str


class TextGenerationProvider(ABC):
    """Minimal text generation abstraction used strictly for optional Layer-3 digests."""

    model_id: str = "unconfigured"
    available: bool = False

    @abstractmethod
    def complete(
        self,
        *,
        system: str,
        turns: list[ChatTurn],
        temperature: float = 0.2,
        max_tokens: int = 500,
    ) -> str:
        """Generate plain text completion or raise LLMUnavailableError / LLMCallError."""


class UnconfiguredTextProvider(TextGenerationProvider):
    model_id = "unconfigured"
    available = False

    def complete(
        self,
        *,
        system: str,
        turns: list[ChatTurn],
        temperature: float = 0.2,
        max_tokens: int = 500,
    ) -> str:
        raise LLMUnavailableError("No LLM provider is configured for optional Layer-3 digests.")


class OpenAICompatTextProvider(TextGenerationProvider):
    available = True

    def __init__(self, *, base_url: str, api_key: str, model: str, timeout_s: float = 25.0) -> None:
        self.model_id = f"openai_compat:{model}"
        self._model = model
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout_s,
        )

    def complete(
        self,
        *,
        system: str,
        turns: list[ChatTurn],
        temperature: float = 0.2,
        max_tokens: int = 500,
    ) -> str:
        messages = [{"role": "system", "content": system}] + [
            {"role": t.role, "content": t.content} for t in turns
        ]
        try:
            resp = self._client.post(
                "/chat/completions",
                json={
                    "model": self._model,
                    "messages": messages,
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                },
            )
            resp.raise_for_status()
            data = resp.json()
            return str(data["choices"][0]["message"]["content"]).strip()
        except Exception as exc:
            raise LLMCallError(f"LLM completion failed: {type(exc).__name__}: {exc}") from exc


def build_text_provider(settings: Settings) -> TextGenerationProvider:
    if not settings.llm_digest_enabled or settings.llm_provider in {"", "none"}:
        return UnconfiguredTextProvider()
    if settings.llm_provider == "openai_compat" and settings.llm_api_key and settings.llm_model and settings.llm_base_url:
        return OpenAICompatTextProvider(
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key,
            model=settings.llm_model,
        )
    return UnconfiguredTextProvider()
