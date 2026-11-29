"""llama.cpp (llama-server) via its OpenAI-compatible API, using langchain-openai. Qwen3-VL-4B-Instruct is the
default model: one server handles text, tool calling (needs ``--jinja``) and vision (needs ``--mmproj``)."""

from __future__ import annotations

from typing import Callable

import httpx

from ..config import Settings
from .base import ChatResult, ProviderError, from_langchain_result, map_exception, to_langchain_messages


class LlamaCppProvider:
    name = "llamacpp"
    is_cloud = False
    supports_vision = True

    def __init__(self, base_url: str, model: str, api_key: str = "sk-no-key", timeout_s: float = 180.0,
                 client_factory: Callable[[], httpx.AsyncClient] | None = None, llm_factory=None):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._api_key = api_key
        self._timeout = timeout_s
        self._factory = client_factory
        self._llm_factory = llm_factory  # tests inject a fake LangChain chat model

    @classmethod
    def from_settings(cls, s: Settings, vision: bool = False, client_factory=None) -> "LlamaCppProvider":
        return cls(s.vlm_effective_base_url if vision else s.llm_primary_base_url,
                   s.vlm_effective_model if vision else s.llm_primary_model, s.llm_primary_api_key,
                   s.llm_timeout_s, client_factory)

    @property
    def configured(self) -> bool:
        return bool(self.base_url)

    async def health(self) -> bool:
        root = self.base_url[:-3] if self.base_url.endswith("/v1") else self.base_url
        try:
            client = self._factory() if self._factory else httpx.AsyncClient(timeout=3.0)
            async with client as c:
                r = await c.get(root + "/health")
                if r.status_code == 404:
                    r = await c.get(self.base_url + "/models")
                return r.status_code == 200
        except httpx.HTTPError:
            return False

    def _llm(self, json_mode: bool, temperature: float, max_tokens: int):
        if self._llm_factory:
            return self._llm_factory(json_mode=json_mode, temperature=temperature, max_tokens=max_tokens)
        from langchain_openai import ChatOpenAI

        kwargs = {"response_format": {"type": "json_object"}} if json_mode else {}
        return ChatOpenAI(base_url=self.base_url, api_key=self._api_key, model=self.model, temperature=temperature,
                          max_tokens=max_tokens, timeout=self._timeout, max_retries=0, model_kwargs=kwargs)

    async def chat(self, messages: list[dict], tools: list[dict] | None = None, json_mode: bool = False,
                   temperature: float = 0.2, max_tokens: int = 1024) -> ChatResult:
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
