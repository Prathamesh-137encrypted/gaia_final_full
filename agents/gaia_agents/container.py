"""Service container: builds (or accepts injected) provider, embedder, router, registry, translator, ...
Tests inject fakes; production builds everything from Settings."""

from __future__ import annotations

from dataclasses import dataclass, field
import threading
from typing import Any, Callable

import httpx

from .config import Settings
from .data.embedder import BackendEmbedder
from .data.provider import PostgresViewProvider
from .llm.gemini import GeminiProvider
from .llm.llamacpp import LlamaCppProvider
from .llm.ollama import OllamaProvider
from .llm.router import LLMRouter
from .tools.base import ToolRegistry
from .tools.registry import build_registry
from .tools.weather import Geo
from .tools.web import SearchBackend, build_search_backend
from .translate.service import TranslationService
from .vision.classifier import ImageClassifier, load_classifier
from .vision.hybrid_engine import HybridVisionEngine


@dataclass
class Services:
    settings: Settings
    provider: PostgresViewProvider
    embedder: BackendEmbedder
    router: LLMRouter
    vision_router: LLMRouter
    registry: ToolRegistry
    translator: TranslationService
    search: SearchBackend
    geo: Geo
    gemini: GeminiProvider | None
    classifier: ImageClassifier | None = None
    classifier_reason: str | None = None
    hybrid_engine: HybridVisionEngine | None = None
    client_factory: Callable[[], httpx.AsyncClient] | None = None
    extras: dict[str, Any] = field(default_factory=dict)


def build_services(settings: Settings, *, provider: PostgresViewProvider | None = None,
                   embedder: BackendEmbedder | None = None, router: LLMRouter | None = None,
                   vision_router: LLMRouter | None = None, translator: TranslationService | None = None,
                   search: SearchBackend | None = None, geo: Geo | None = None,
                   classifier: ImageClassifier | None = None, hybrid_engine: HybridVisionEngine | None = None,
                   client_factory=None) -> Services:
    provider = provider or PostgresViewProvider(settings)
    embedder = embedder or BackendEmbedder(settings, client_factory)
    gemini = GeminiProvider.from_settings(settings)
    if router is None:
        if settings.llm_primary_provider == "ollama":
            primary = OllamaProvider.from_settings(settings, client_factory=client_factory)
        else:
            primary = LlamaCppProvider.from_settings(settings, client_factory=client_factory)
        router = LLMRouter(primary, gemini, settings.llm_router_mode, settings.gemini_allow_farm_context,
                           settings.llm_health_ttl_s)
    if vision_router is None:
        if settings.vlm_base_url:
            vprimary = LlamaCppProvider.from_settings(settings, vision=True, client_factory=client_factory)
            vision_router = LLMRouter(vprimary, gemini, settings.llm_router_mode, settings.gemini_allow_farm_context,
                                      settings.llm_health_ttl_s)
        else:
            vision_router = router
    search = search or build_search_backend(settings, client_factory)
    geo = geo or Geo(client_factory)
    registry = build_registry(provider, embedder, search, geo, gemini)
    translator = translator or TranslationService(settings, client_factory=client_factory)
    gpu_sem = threading.Semaphore(max(1, settings.gpu_concurrency))
    reason = None
    if classifier is None and settings.vision_mode != "hybrid_local":
        classifier, reason = load_classifier(settings.vision_classifier_path, device=settings.classifier_device)
    if hybrid_engine is None:
        hybrid_engine = HybridVisionEngine(settings, classifier=classifier, gpu_semaphore=gpu_sem)
    return Services(settings, provider, embedder, router, vision_router, registry, translator, search, geo, gemini,
                    classifier, reason, hybrid_engine, client_factory)
