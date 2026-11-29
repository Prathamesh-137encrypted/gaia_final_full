"""Google Gemini via langchain-google-genai. The model id comes ONLY from GAIA_GEMINI_MODEL (never hard-coded; verify
against the live model list). Cloud provider: the router never sends it farm data unless explicitly allowed."""

from __future__ import annotations

from ..config import Settings
from .base import ChatResult, ProviderError, from_langchain_result, map_exception, to_langchain_messages


class GeminiProvider:
    name = "gemini"
    is_cloud = True
    supports_vision = True

    def __init__(self, api_key: str | None, model: str | None, timeout_s: float = 90.0, llm_factory=None):
        self._key = api_key
        self.model = model
        self._timeout = timeout_s
        self._llm_factory = llm_factory

    @classmethod
    def from_settings(cls, s: Settings) -> "GeminiProvider":
        return cls(s.gemini_api_key, s.gemini_model, min(s.llm_timeout_s, 90.0))

    @property
    def configured(self) -> bool:
        return bool(self._key and self.model)

    async def health(self) -> bool:
        # No live ping (would spend quota); a configured key+model counts as available until a call fails.
        return self.configured

    def _llm(self, json_mode: bool, temperature: float, max_tokens: int):
        if self._llm_factory:
            return self._llm_factory(json_mode=json_mode, temperature=temperature, max_tokens=max_tokens)
        from langchain_google_genai import ChatGoogleGenerativeAI

        kwargs = {"response_mime_type": "application/json"} if json_mode else {}
        return ChatGoogleGenerativeAI(model=self.model, google_api_key=self._key, temperature=temperature,
                                      max_output_tokens=max_tokens, timeout=self._timeout, max_retries=0, **kwargs)

    async def chat(self, messages: list[dict], tools: list[dict] | None = None, json_mode: bool = False,
                   temperature: float = 0.2, max_tokens: int = 1024) -> ChatResult:
        if not self.configured:
            raise ProviderError("not_configured", self.name)
        try:
            llm = self._llm(json_mode, temperature, max_tokens)
            if tools:
                llm = llm.bind_tools(tools)
            msg = await llm.ainvoke(to_langchain_messages(messages))
            return from_langchain_result(msg)
        except ProviderError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise map_exception(exc, self.name) from None
