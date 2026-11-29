"""Configurable embedding provider abstraction enforcing strict Engine parity.

No default neural model or dimension is invented when unconfigured; documents stay
marked as ``awaiting_config`` until an explicit model, version, and dimension are set.
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Literal

import httpx

from app.config import Settings

DistanceMetric = Literal["cosine", "l2", "inner_product"]


class EmbeddingNotConfiguredError(RuntimeError):
    """Raised when embedding generation is invoked without an explicit compatible configuration."""


class EmbeddingProviderError(RuntimeError):
    """Raised when an external embedding provider returns an error or incompatible vector."""


@dataclass(frozen=True)
class EmbeddingModelInfo:
    provider: str
    model: str | None
    version: str | None
    dimensions: int | None
    distance: DistanceMetric = "cosine"
    normalize_l2: bool = True
    lowercase: bool = False
    query_prefix: str = ""
    configured: bool = False


def preprocess_embedding_text(
    text: str,
    *,
    lowercase: bool = False,
    prefix: str = "",
) -> str:
    """Apply deterministic normalization matching Agentic Engine query preprocessing."""
    cleaned = " ".join(text.strip().split())
    if lowercase:
        cleaned = cleaned.lower()
    if prefix:
        return f"{prefix}{cleaned}"
    return cleaned


def l2_normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    if norm <= 0.0:
        return list(vec)
    return [float(v) / norm for v in vec]


class EmbeddingProvider(ABC):
    """Abstract text embedding provider used during knowledge ingestion and Backend search."""

    provider_name: str = "base"

    @abstractmethod
    def get_model_info(self) -> EmbeddingModelInfo:
        """Return full model provenance, dimension, distance, and normalization settings."""

    @property
    def is_configured(self) -> bool:
        return self.get_model_info().configured

    def validate_compatibility(self, settings: Settings) -> tuple[bool, str | None, str | None]:
        info = self.get_model_info()
        if not info.configured or not info.model or not info.version or not info.dimensions:
            return (
                False,
                "embedding_model_not_configured",
                "Embedding model, version, and dimensions are not configured.",
            )
        if settings.embedding_is_configured:
            if info.model != settings.embedding_model or info.version != settings.embedding_version:
                return (
                    False,
                    "embedding_model_mismatch",
                    f"Provider ({info.model}@{info.version}) mismatches settings ({settings.embedding_model}@{settings.embedding_version}).",
                )
            if info.dimensions != settings.embedding_dimensions:
                return (
                    False,
                    "embedding_model_mismatch",
                    f"Provider dimensions ({info.dimensions}) mismatch settings ({settings.embedding_dimensions}).",
                )
        return True, None, None

    @abstractmethod
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Embed document texts with configured normalization."""

    @abstractmethod
    def embed_query(self, text: str) -> list[float]:
        """Embed a search query applying configured preprocessing and prefix."""


class UnconfiguredEmbeddingProvider(EmbeddingProvider):
    """Explicit placeholder provider when embedding model configuration is not yet finalized."""

    provider_name = "unconfigured"

    def __init__(self, settings: Settings | None = None) -> None:
        self._distance: DistanceMetric = settings.embedding_distance if settings else "cosine"
        self._normalize = settings.embedding_normalize_l2 if settings else True
        self._lowercase = settings.embedding_lowercase if settings else False
        self._prefix = settings.embedding_query_prefix if settings else ""

    def get_model_info(self) -> EmbeddingModelInfo:
        return EmbeddingModelInfo(
            provider="unconfigured",
            model=None,
            version=None,
            dimensions=None,
            distance=self._distance,
            normalize_l2=self._normalize,
            lowercase=self._lowercase,
            query_prefix=self._prefix,
            configured=False,
        )

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        raise EmbeddingNotConfiguredError(
            "Embedding provider is unconfigured; set GAIA_EMBEDDING_PROVIDER, GAIA_EMBEDDING_MODEL, "
            "GAIA_EMBEDDING_VERSION, and GAIA_EMBEDDING_DIMENSIONS."
        )

    def embed_query(self, text: str) -> list[float]:
        raise EmbeddingNotConfiguredError(
            "Embedding provider is unconfigured; semantic vector query embedding is unavailable."
        )


class OpenAICompatEmbeddingProvider(EmbeddingProvider):
    """Configurable OpenAI-compatible HTTP `/embeddings` provider."""

    provider_name = "openai_compat"

    def __init__(
        self,
        *,
        model: str,
        version: str,
        dimensions: int,
        base_url: str,
        api_key: str,
        distance: DistanceMetric = "cosine",
        normalize_l2: bool = True,
        lowercase: bool = False,
        query_prefix: str = "",
        timeout_s: float = 30.0,
    ) -> None:
        self._info = EmbeddingModelInfo(
            provider="openai_compat",
            model=model,
            version=version,
            dimensions=dimensions,
            distance=distance,
            normalize_l2=normalize_l2,
            lowercase=lowercase,
            query_prefix=query_prefix,
            configured=True,
        )
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout_s,
        )

    def get_model_info(self) -> EmbeddingModelInfo:
        return self._info

    def _call(self, inputs: list[str]) -> list[list[float]]:
        if not inputs:
            return []
        try:
            resp = self._client.post(
                "/embeddings",
                json={
                    "model": self._info.model,
                    "input": inputs,
                    "dimensions": self._info.dimensions,
                },
            )
            resp.raise_for_status()
            payload = resp.json()
            rows = sorted(payload["data"], key=lambda row: row["index"])
        except Exception as exc:
            raise EmbeddingProviderError(f"OpenAI-compatible embedding call failed: {exc}") from exc

        vectors: list[list[float]] = []
        for row in rows:
            vec = [float(x) for x in row["embedding"]]
            if len(vec) != self._info.dimensions:
                raise EmbeddingProviderError(
                    f"Embedding dimension mismatch: expected {self._info.dimensions}, got {len(vec)}"
                )
            vectors.append(l2_normalize(vec) if self._info.normalize_l2 else vec)
        return vectors

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        cleaned = [
            preprocess_embedding_text(t, lowercase=self._info.lowercase, prefix="")
            for t in texts
        ]
        return self._call(cleaned)

    def embed_query(self, text: str) -> list[float]:
        cleaned = preprocess_embedding_text(
            text,
            lowercase=self._info.lowercase,
            prefix=self._info.query_prefix,
        )
        return self._call([cleaned])[0]


class GeminiEmbeddingProvider(EmbeddingProvider):
    """Configurable Gemini REST embedding provider (`embedContent` / `batchEmbedContents`)."""

    provider_name = "gemini"

    def __init__(
        self,
        *,
        model: str,
        version: str,
        dimensions: int,
        api_key: str,
        distance: DistanceMetric = "cosine",
        normalize_l2: bool = True,
        lowercase: bool = False,
        query_prefix: str = "",
        timeout_s: float = 30.0,
    ) -> None:
        self._info = EmbeddingModelInfo(
            provider="gemini",
            model=model,
            version=version,
            dimensions=dimensions,
            distance=distance,
            normalize_l2=normalize_l2,
            lowercase=lowercase,
            query_prefix=query_prefix,
            configured=True,
        )
        self._api_key = api_key
        self._client = httpx.Client(
            base_url="https://generativelanguage.googleapis.com/v1beta",
            timeout=timeout_s,
        )

    def get_model_info(self) -> EmbeddingModelInfo:
        return self._info

    def _embed_batch(self, texts: list[str], task_type: str) -> list[list[float]]:
        if not texts:
            return []
        model_path = self._info.model if str(self._info.model).startswith("models/") else f"models/{self._info.model}"
        requests_payload = [
            {
                "model": model_path,
                "content": {"parts": [{"text": t}]},
                "taskType": task_type,
                "outputDimensionality": self._info.dimensions,
            }
            for t in texts
        ]
        try:
            resp = self._client.post(
                f"/{model_path}:batchEmbedContents",
                params={"key": self._api_key},
                json={"requests": requests_payload},
            )
            resp.raise_for_status()
            data = resp.json()
            embeddings = data["embeddings"]
        except Exception as exc:
            raise EmbeddingProviderError(f"Gemini embedding call failed: {exc}") from exc

        vectors: list[list[float]] = []
        for item in embeddings:
            vec = [float(x) for x in item["values"]]
            if len(vec) != self._info.dimensions:
                raise EmbeddingProviderError(
                    f"Embedding dimension mismatch: expected {self._info.dimensions}, got {len(vec)}"
                )
            vectors.append(l2_normalize(vec) if self._info.normalize_l2 else vec)
        return vectors

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        cleaned = [preprocess_embedding_text(t, lowercase=self._info.lowercase) for t in texts]
        return self._embed_batch(cleaned, "RETRIEVAL_DOCUMENT")

    def embed_query(self, text: str) -> list[float]:
        cleaned = preprocess_embedding_text(
            text,
            lowercase=self._info.lowercase,
            prefix=self._info.query_prefix,
        )
        return self._embed_batch([cleaned], "RETRIEVAL_QUERY")[0]


def build_embedding_provider(settings: Settings) -> EmbeddingProvider:
    """Construct configured EmbeddingProvider, or UnconfiguredEmbeddingProvider when incomplete."""
    if not settings.embedding_is_configured:
        return UnconfiguredEmbeddingProvider(settings)

    assert settings.embedding_model and settings.embedding_version and settings.embedding_dimensions
    provider = (settings.embedding_provider or "").strip().lower()

    if provider == "gemini" and settings.embedding_api_key:
        return GeminiEmbeddingProvider(
            model=settings.embedding_model,
            version=settings.embedding_version,
            dimensions=settings.embedding_dimensions,
            api_key=settings.embedding_api_key,
            distance=settings.embedding_distance,
            normalize_l2=settings.embedding_normalize_l2,
            lowercase=settings.embedding_lowercase,
            query_prefix=settings.embedding_query_prefix,
        )

    if provider == "openai_compat" and settings.embedding_api_key and settings.embedding_base_url:
        return OpenAICompatEmbeddingProvider(
            model=settings.embedding_model,
            version=settings.embedding_version,
            dimensions=settings.embedding_dimensions,
            base_url=settings.embedding_base_url,
            api_key=settings.embedding_api_key,
            distance=settings.embedding_distance,
            normalize_l2=settings.embedding_normalize_l2,
            lowercase=settings.embedding_lowercase,
            query_prefix=settings.embedding_query_prefix,
        )

    # Configured metadata exists without matching provider transport credentials
    return UnconfiguredEmbeddingProvider(settings)
