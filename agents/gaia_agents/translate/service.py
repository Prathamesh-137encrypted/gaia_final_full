"""Translation pipeline: detect locally -> English passes through -> else translate to English -> agent runs in English
-> answer translated back to the profile language. Numbers/units/names are protected by placeholders; a provider
chain with survival checks and a small TTL cache keeps it robust."""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field

from ..config import Settings
from .adapters import Adapter, TranslationError, build_adapters
from .detect import detect
from .placeholders import protect, restore

WARNING = "translation_unavailable"


@dataclass
class Outcome:
    texts: list[str]
    provider: str | None
    detected: str | None
    warning: str | None = None
    errors: list[str] = field(default_factory=list)


class TranslationService:
    def __init__(self, settings: Settings, adapters: dict[str, Adapter] | None = None, client_factory=None):
        self.s = settings
        self.adapters = adapters if adapters is not None else build_adapters(settings, client_factory)
        self._cache: dict[tuple, tuple[float, str]] = {}

    # -- configuration -----------------------------------------------------------
    def chain(self) -> list[Adapter]:
        """Ordered providers from GAIA_TRANSLATE_PROVIDERS whose keys/config are present."""
        return [self.adapters[n] for n in self.s.translate_providers if n in self.adapters
                and self.adapters[n].available()]

    @property
    def available(self) -> bool:
        return bool(self.chain())

    @property
    def provider_name(self) -> str | None:
        c = self.chain()
        return c[0].name if c else None

    # -- cache -------------------------------------------------------------------
    @staticmethod
    def _key(text: str, source: str, target: str) -> tuple:
        return (hashlib.sha1(text.encode()).hexdigest(), source, target)

    def _get(self, key: tuple) -> str | None:
        v = self._cache.get(key)
        if v and time.monotonic() - v[0] < self.s.translate_cache_ttl_s:
            return v[1]
        self._cache.pop(key, None)
        return None

    def _put(self, key: tuple, value: str) -> None:
        if len(self._cache) > 2000:
            self._cache.clear()
        self._cache[key] = (time.monotonic(), value)

    # -- core --------------------------------------------------------------------
    async def translate(self, texts: list[str], source: str, target: str,
                        protect_terms: list[str] | tuple[str, ...] = ()) -> Outcome:
        """Translate with placeholder protection and provider fallback. Never raises."""
        if source == target or not texts:
            return Outcome(list(texts), None, source if source != "auto" else None)
        results: list[str | None] = [None] * len(texts)
        prot = [protect(t, protect_terms) for t in texts]
        for i, t in enumerate(texts):
            if not t.strip():
                results[i] = t
                continue
            cached = self._get(self._key(t, source, target))
            if cached is not None:
                results[i] = cached
        used: str | None = None
        detected: str | None = None
        errors: list[str] = []
        for adapter in self.chain():
            pending = [i for i, r in enumerate(results) if r is None]
            if not pending:
                break
            try:
                out, det = await adapter.translate([prot[i].text for i in pending], source, target)
            except TranslationError as exc:
                errors.append(f"{adapter.name}:{exc.code}")
                continue
            except Exception:  # noqa: BLE001
                errors.append(f"{adapter.name}:error")
                continue
            if len(out) != len(pending):
                errors.append(f"{adapter.name}:bad_response")
                continue
            detected = detected or det
            for idx, translated in zip(pending, out):
                restored = restore(translated, prot[idx].mapping)
                if restored.ok:
                    results[idx] = restored.text
                    self._put(self._key(texts[idx], source, target), restored.text)
                    used = adapter.name
                else:
                    errors.append(f"{adapter.name}:placeholder_lost")
        failed = any(r is None for r in results)
        final = [r if r is not None else texts[i] for i, r in enumerate(results)]
        return Outcome(final, used, detected, WARNING if failed else None, errors)

    # -- pipeline helpers ------------------------------------------------------------
    async def to_english(self, text: str, profile_lang: str) -> tuple[str, dict]:
        det = detect(text, profile_lang)
        info = {"provider": None, "source_lang": det.lang or "auto", "translated_in": False, "warning": None}
        if det.is_english:
            info["source_lang"] = "en"
            return text, info
        out = await self.translate([text], det.lang or "auto", "en")
        info.update(provider=out.provider, translated_in=out.warning is None,
                    warning=out.warning, source_lang=det.lang or out.detected or "auto")
        if out.warning:
            return text, info
        return out.texts[0], info

    async def from_english(self, texts: list[str], target: str,
                           protect_terms: list[str] | tuple[str, ...] = ()) -> tuple[list[str], dict]:
        info = {"provider": None, "translated_out": False, "warning": None}
        if target == "en" or not texts:
            return list(texts), info
        out = await self.translate(texts, "en", target, protect_terms)
        info.update(provider=out.provider, translated_out=out.warning is None, warning=out.warning)
        return out.texts, info
