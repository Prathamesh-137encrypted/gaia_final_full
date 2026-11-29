"""Embedding providers. The model is hosted WITH the backend (llama.cpp --embeddings, OpenAI-compatible).

Embeddings never fall back to another model (different models = incompatible vector spaces).
`fake` is a deterministic bag-of-words hasher for tests / dev seeding only and is refused in prod.
"""

from __future__ import annotations

import hashlib
import math
import re
import threading
import time

import httpx

from ..config import Settings, get_settings


class EmbeddingError(RuntimeError):
    pass


class NotConfigured(EmbeddingError):
    pass


def l2_normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vec))
    if norm == 0:
        return vec
    return [x / norm for x in vec]


class EmbeddingProvider:
    name = "base"
    model = ""
    dim = 768

    def embed(self, texts: list[str], kind: str) -> list[list[float]]:  # pragma: no cover - interface
        raise NotImplementedError

    def health(self) -> dict:
        return {"configured": True, "available": True, "model": self.model, "dim": self.dim}


class LlamaCppEmbedder(EmbeddingProvider):
    name = "llamacpp"

    def __init__(self, s: Settings, client: httpx.Client | None = None):
        if not s.embedding_base_url:
            raise NotConfigured("EMBEDDING_BASE_URL not set")
        self.base = s.embedding_base_url.rstrip("/")
        self.model = s.embedding_model
        self.dim = s.embedding_dim
        self.doc_prefix = s.embedding_doc_prefix
        self.query_prefix = s.embedding_query_prefix
        self._client = client or httpx.Client(timeout=httpx.Timeout(60.0, connect=3.0))
        self._health: tuple[float, dict] | None = None
        self._lock = threading.Lock()

    def embed(self, texts: list[str], kind: str) -> list[list[float]]:
        prefix = self.query_prefix if kind == "query" else self.doc_prefix
        payload = {"model": self.model, "input": [prefix + t for t in texts]}
        try:
            r = self._client.post(f"{self.base}/embeddings", json=payload)
            r.raise_for_status()
            data = r.json()["data"]
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise EmbeddingError(f"embedding server error: {type(exc).__name__}") from exc
        data = sorted(data, key=lambda d: d.get("index", 0))
        if len(data) != len(texts):
            raise EmbeddingError("embedding count mismatch")
        out = []
        for d in data:
            vec = [float(x) for x in d["embedding"]]
            if len(vec) != self.dim:
                raise EmbeddingError(f"embedding dimension {len(vec)} != expected {self.dim}")
            out.append(l2_normalize(vec))
        return out

    def health(self) -> dict:
        with self._lock:
            if self._health and time.monotonic() - self._health[0] < 15:
                return self._health[1]
        try:
            self.embed(["ping"], "query")
            res = {"configured": True, "available": True, "model": self.model, "dim": self.dim}
        except EmbeddingError:
            res = {"configured": True, "available": False, "model": self.model, "dim": self.dim}
        with self._lock:
            self._health = (time.monotonic(), res)
        return res


_TOKEN = re.compile(r"[a-z0-9]+")


class FakeEmbedder(EmbeddingProvider):
    name = "fake"

    def __init__(self, s: Settings):
        if s.is_prod:
            raise NotConfigured("the fake embedder is refused in prod")
        self.model = "fake-hash-768"
        self.dim = s.embedding_dim

    def embed(self, texts: list[str], kind: str) -> list[list[float]]:
        out = []
        for t in texts:
            vec = [0.0] * self.dim
            for tok in _TOKEN.findall(t.lower()):
                h = int(hashlib.md5(tok.encode()).hexdigest(), 16)
                vec[h % self.dim] += 1.0 if (h >> 20) & 1 else -1.0
            out.append(l2_normalize(vec))
        return out


_provider: EmbeddingProvider | None = None
_provider_key: tuple | None = None


def get_embedder(settings: Settings | None = None) -> EmbeddingProvider | None:
    """The configured provider, or None when embeddings are not configured."""
    global _provider, _provider_key
    s = settings or get_settings()
    key = (s.embedding_provider, s.embedding_base_url, s.embedding_model, s.embedding_dim, s.gaia_env)
    if _provider is not None and _provider_key == key:
        return _provider
    try:
        if s.embedding_provider == "fake":
            _provider = FakeEmbedder(s)
        elif s.embedding_provider == "llamacpp":
            _provider = LlamaCppEmbedder(s)
        else:
            _provider = None
    except NotConfigured:
        _provider = None
    _provider_key = key
    return _provider


def set_embedder(provider: EmbeddingProvider | None) -> None:
    """Test hook."""
    global _provider, _provider_key
    s = get_settings()
    _provider = provider
    _provider_key = (s.embedding_provider, s.embedding_base_url, s.embedding_model, s.embedding_dim, s.gaia_env)


def reset_embedder() -> None:
    global _provider, _provider_key
    _provider, _provider_key = None, None
