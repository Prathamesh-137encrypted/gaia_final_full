"""LLM router: primary (llama.cpp/Qwen) -> fallback (Gemini), modes primary_with_fallback | primary_only |
fallback_only | none.

Rules:
  * health is cached for <= ``health_ttl`` seconds and rechecked afterwards, so Agent A recovers by itself when
    llama.cpp restarts (no engine restart);
  * per-turn privacy: a cloud provider is skipped once farm data is in the turn (unless explicitly allowed);
  * callers keep plain-dict history, so a switch mid-turn never re-runs a tool;
  * errors are reported as short safe codes -- never provider text, URLs or keys.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

from .base import ChatProvider, ChatResult, ProviderError


class LLMUnavailable(Exception):
    def __init__(self, reasons: list[str]):
        super().__init__("text_llm_unavailable")
        self.reasons = reasons


@dataclass
class RouteMeta:
    name: str
    model: str | None
    fallback_used: bool
    reason: str | None = None  # why the fallback was used / skipped
    skipped: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"name": self.name, "model": self.model, "fallback_used": self.fallback_used, "reason": self.reason,
                "skipped": self.skipped}


class LLMRouter:
    def __init__(self, primary: ChatProvider | None, fallback: ChatProvider | None, mode: str = "primary_with_fallback",
                 allow_farm_cloud: bool = False, health_ttl: float = 15.0, clock: Callable[[], float] = time.monotonic):
        self.primary = primary
        self.fallback = fallback
        self.mode = mode
        self.allow_farm_cloud = allow_farm_cloud
        self.health_ttl = health_ttl
        self._clock = clock
        self._health: dict[str, tuple[float, bool]] = {}

    # ------------------------------------------------------------------ chain
    def chain(self) -> list[tuple[ChatProvider, bool]]:
        """[(provider, is_fallback)] in preference order for the configured mode."""
        p, f = self.primary, self.fallback
        if self.mode == "primary_only":
            return [(p, False)] if p else []
        if self.mode == "fallback_only":
            return [(f, True)] if f else []
        if self.mode == "none":
            return []
        out = []
        if p:
            out.append((p, False))
        if f:
            out.append((f, True))
        return out

    # ------------------------------------------------------------------ health
    async def _is_healthy(self, provider: ChatProvider) -> bool:
        now = self._clock()
        cached = self._health.get(provider.name)
        if cached and now - cached[0] < self.health_ttl:
            return cached[1]
        ok = False
        if provider.configured:
            try:
                ok = bool(await provider.health())
            except Exception:  # noqa: BLE001
                ok = False
        self._health[provider.name] = (now, ok)
        return ok

    def _mark(self, provider: ChatProvider, ok: bool) -> None:
        self._health[provider.name] = (self._clock(), ok)

    # ------------------------------------------------------------------ chat
    async def chat(self, messages: list[dict], tools: list[dict] | None = None, json_mode: bool = False,
                   farm_data_used: bool = False, vision: bool = False, temperature: float = 0.2,
                   max_tokens: int = 1024) -> tuple[ChatResult, RouteMeta]:
        chain = self.chain()
        if not chain:
            raise LLMUnavailable(["router_mode_none" if self.mode == "none" else "no_provider_configured"])
        reasons: list[str] = []
        skipped: list[str] = []
        first_failure: str | None = None
        for provider, is_fallback in chain:
            if provider.is_cloud and farm_data_used and not self.allow_farm_cloud:
                skipped.append(f"{provider.name}:cloud_blocked_farm_context")
                reasons.append(f"{provider.name}:cloud_blocked_farm_context")
                continue
            if vision and not provider.supports_vision:
                skipped.append(f"{provider.name}:no_vision")
                continue
            if not provider.configured:
                reasons.append(f"{provider.name}:not_configured")
                continue
            if not await self._is_healthy(provider):
                reasons.append(f"{provider.name}:unavailable")
                first_failure = first_failure or f"{provider.name}:unavailable"
                continue
            try:
                result = await provider.chat(messages, tools=tools, json_mode=json_mode, temperature=temperature,
                                             max_tokens=max_tokens)
            except ProviderError as exc:
                self._mark(provider, False)
                reasons.append(f"{provider.name}:{exc.code}")
                first_failure = first_failure or f"{provider.name}:{exc.code}"
                continue
            self._mark(provider, True)
            return result, RouteMeta(provider.name, provider.model, is_fallback,
                                     first_failure if is_fallback else None, skipped)
        raise LLMUnavailable(reasons or ["no_provider_available"])

    # ------------------------------------------------------------------ status
    async def status(self) -> dict:
        async def info(p: ChatProvider | None, enabled: bool):
            if p is None:
                return {"name": None, "model": None, "configured": False, "available": False}
            avail = enabled and p.configured and await self._is_healthy(p)
            return {"name": p.name, "model": p.model, "configured": p.configured, "available": bool(avail)}

        primary_enabled = self.mode in ("primary_with_fallback", "primary_only")
        fallback_enabled = self.mode in ("primary_with_fallback", "fallback_only")
        return {"router_mode": self.mode, "primary": await info(self.primary, primary_enabled),
                "fallback": await info(self.fallback, fallback_enabled),
                "allow_farm_context_cloud": self.allow_farm_cloud}

    async def any_available(self, farm_data_used: bool = False) -> bool:
        for provider, _ in self.chain():
            if provider.is_cloud and farm_data_used and not self.allow_farm_cloud:
                continue
            if provider.configured and await self._is_healthy(provider):
                return True
        return False
