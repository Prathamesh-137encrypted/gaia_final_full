"""Query embeddings via the backend (`POST /internal/v1/embed`, service key). The embedding model is hosted with the
backend; agents never carry or fall back to a different embedding model (different vector spaces)."""

from __future__ import annotations

import time
from typing import Callable

import httpx

from ..config import Settings


class EmbeddingUnavailable(RuntimeError):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason  # embedding_model_not_configured | embedding_unavailable


class BackendEmbedder:
    def __init__(self, settings: Settings, client_factory: Callable[[], httpx.AsyncClient] | None = None):
        self._s = settings
        self._factory = client_factory
        self._health: tuple[float, dict] | None = None

    @property
    def configured(self) -> bool:
        return bool(self._s.backend_url and self._s.service_key)

    def _client(self) -> httpx.AsyncClient:
        return self._factory() if self._factory else httpx.AsyncClient(timeout=10.0)

    @property
    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self._s.service_key}"}

    async def embed_query(self, text: str) -> list[float]:
        if not self.configured:
            raise EmbeddingUnavailable("embedding_model_not_configured")
        url = self._s.backend_url.rstrip("/") + "/internal/v1/embed"
        try:
            async with self._client() as c:
                r = await c.post(url, json={"texts": [text], "kind": "query"}, headers=self._headers)
        except httpx.HTTPError:
            raise EmbeddingUnavailable("embedding_unavailable") from None
        if r.status_code in (404, 501, 503):
            raise EmbeddingUnavailable("embedding_model_not_configured")
        if r.status_code != 200:
            raise EmbeddingUnavailable("embedding_unavailable")
        try:
            vec = r.json()["embeddings"][0]
        except (KeyError, IndexError, ValueError):
            raise EmbeddingUnavailable("embedding_unavailable") from None
        return [float(x) for x in vec]

    async def health(self, ttl: float = 15.0) -> dict:
        now = time.monotonic()
        if self._health and now - self._health[0] < ttl:
            return self._health[1]
        info = {"configured": self.configured, "available": False, "model": None, "dim": None}
        if self.configured:
            url = self._s.backend_url.rstrip("/") + "/internal/v1/embed/health"
            try:
                async with self._client() as c:
                    r = await c.get(url, headers=self._headers)
                if r.status_code == 200:
                    j = r.json()
                    info.update(configured=bool(j.get("configured", True)), available=bool(j.get("available")),
                                model=j.get("model"), dim=j.get("dim"))
            except (httpx.HTTPError, ValueError):
                pass
        self._health = (now, info)
        return info
