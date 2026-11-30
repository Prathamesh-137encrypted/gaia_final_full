"""Local Ollama adapter over `/api/chat` implementing the `ChatProvider` protocol."""

from __future__ import annotations

from typing import Any, Callable
from urllib.parse import urlparse
from uuid import uuid4

import httpx

from ..config import Settings
from .base import (
    ChatResult,
    ProviderError,
    ToolCall,
    content_to_text,
    parse_tool_arguments,
    recover_tool_calls,
    strip_thinking,
)


def _is_loopback(url: str) -> bool:
    host = (urlparse(url.strip()).hostname or "").strip().lower()
    return host in {"127.0.0.1", "localhost", "::1"}


def _to_ollama_messages(messages: list[dict]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in messages:
        role = m["role"]
        content = m.get("content", "")
        if role == "tool":
            entry: dict[str, Any] = {"role": "tool", "content": content_to_text(content)}
            if m.get("name"):
                entry["tool_name"] = m["name"]
            out.append(entry)
        elif role == "assistant" and m.get("tool_calls"):
            calls = []
            for idx, c in enumerate(m.get("tool_calls") or []):
                fn = c.get("function") or {}
                calls.append(
                    {
                        "type": "function",
                        "function": {
                            "index": idx,
                            "name": fn.get("name", ""),
                            "arguments": parse_tool_arguments(fn.get("arguments")),
                        },
                    }
                )
            out.append({"role": "assistant", "content": content_to_text(content), "tool_calls": calls})
        elif isinstance(content, list):
            texts: list[str] = []
            images: list[str] = []
            for part in content:
                if not isinstance(part, dict):
                    texts.append(str(part))
                    continue
                if part.get("type") == "text":
                    texts.append(str(part.get("text") or ""))
                elif part.get("type") == "image_url":
                    url = str(((part.get("image_url") or {}).get("url")) or "")
                    if ";base64," in url:
                        images.append(url.split(";base64,", 1)[1])
            entry = {"role": role, "content": "\n".join(t for t in texts if t)}
            if images:
                entry["images"] = images
            out.append(entry)
        else:
            out.append({"role": role, "content": content_to_text(content)})
    return out


class OllamaProvider:
    name = "ollama"
    is_cloud = False
    supports_vision = True

    def __init__(
        self,
        base_url: str,
        model: str,
        timeout_s: float = 180.0,
        keep_alive: str = "10m",
        disable_thinking: bool = True,
        local_only: bool = True,
        client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self.base_url = base_url.strip().rstrip("/")
        self.model = model.strip()
        self._timeout = max(1.0, float(timeout_s))
        self._keep_alive = keep_alive.strip() or "10m"
        self._disable_thinking = disable_thinking
        self._local_only = local_only
        self._factory = client_factory

    @classmethod
    def from_settings(cls, s: Settings, client_factory=None) -> "OllamaProvider":
        return cls(
            base_url=s.ollama_base_url,
            model=s.ollama_model,
            timeout_s=s.llm_timeout_s,
            keep_alive=s.ollama_keep_alive,
            disable_thinking=s.ollama_disable_thinking,
            local_only=s.ollama_local_only,
            client_factory=client_factory,
        )

    @property
    def configured(self) -> bool:
        if not self.base_url or not self.model:
            return False
        if self._local_only and not _is_loopback(self.base_url):
            return False
        return True

    @staticmethod
    def _model_matches(target: str, available: set[str]) -> bool:
        return target in available or (":" not in target and f"{target}:latest" in available)

    async def health(self) -> bool:
        if not self.configured:
            return False
        try:
            client = self._factory() if self._factory else httpx.AsyncClient(timeout=3.0)
            async with client as c:
                r = await c.get(f"{self.base_url}/api/tags")
                if r.status_code != 200:
                    return False
                models = (r.json() or {}).get("models") or []
                names = {
                    str(item.get(k))
                    for item in models
                    if isinstance(item, dict)
                    for k in ("name", "model")
                    if item.get(k)
                }
                return not names or self._model_matches(self.model, names)
        except (httpx.HTTPError, ValueError):
            return False

    async def chat(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        json_mode: bool = False,
        temperature: float = 0.2,
        max_tokens: int = 1024,
    ) -> ChatResult:
        if not self.configured:
            raise ProviderError("provider_error", self.name)
        body: dict[str, Any] = {
            "model": self.model,
            "messages": _to_ollama_messages(messages),
            "stream": False,
            "keep_alive": self._keep_alive,
            "options": {"temperature": temperature, "num_predict": max_tokens},
        }
        if self._disable_thinking:
            body["think"] = False
        if tools:
            body["tools"] = tools
        elif json_mode:
            body["format"] = "json"

        try:
            client = self._factory() if self._factory else httpx.AsyncClient(timeout=self._timeout)
            async with client as c:
                r = await c.post(f"{self.base_url}/api/chat", json=body)
        except httpx.TimeoutException:
            raise ProviderError("timeout", self.name) from None
        except httpx.HTTPError:
            raise ProviderError("connection_error", self.name) from None

        if r.status_code == 404:
            raise ProviderError("model_not_found", self.name)
        if r.status_code in (401, 403):
            raise ProviderError("auth_error", self.name)
        if r.status_code == 429:
            raise ProviderError("rate_limited", self.name)
        if r.status_code >= 400:
            raise ProviderError("provider_error", self.name)

        try:
            data = r.json()
        except ValueError:
            raise ProviderError("provider_error", self.name) from None
        if data.get("error"):
            err = str(data["error"]).lower()
            raise ProviderError("model_not_found" if "not found" in err else "provider_error", self.name)

        msg = data.get("message")
        if not isinstance(msg, dict):
            raise ProviderError("provider_error", self.name)

        content = strip_thinking(str(msg.get("content") or ""))
        calls: list[ToolCall] = []
        for idx, tc in enumerate(msg.get("tool_calls") or []):
            if not isinstance(tc, dict):
                continue
            fn = tc.get("function") or {}
            fname = str(fn.get("name") or "").strip()
            if not fname:
                continue
            calls.append(
                ToolCall(
                    id=str(tc.get("id") or f"call_{idx}_{uuid4().hex[:6]}"),
                    name=fname,
                    args=parse_tool_arguments(fn.get("arguments")),
                )
            )
        if not calls and content:
            content, calls = recover_tool_calls(content)
        if not content and not calls:
            raise ProviderError("provider_error", self.name)

        p_tok = data.get("prompt_eval_count")
        c_tok = data.get("eval_count")
        usage: dict[str, int] = {}
        if p_tok is not None:
            usage["input_tokens"] = int(p_tok)
        if c_tok is not None:
            usage["output_tokens"] = int(c_tok)
        if p_tok is not None or c_tok is not None:
            usage["total_tokens"] = int(p_tok or 0) + int(c_tok or 0)
        return ChatResult(content=content, tool_calls=calls, usage=usage)
