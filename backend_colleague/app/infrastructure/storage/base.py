"""Abstract MediaStorageProvider contract decoupled from local/S3 storage implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class StoredObject:
    provider: str
    storage_key: str
    sha256: str
    size_bytes: int


class MediaStorageProvider(ABC):
    """Abstract binary object storage provider for images and videos."""

    provider_name: str = "base"

    @abstractmethod
    def save_bytes(self, *, key: str, data: bytes) -> StoredObject:
        """Persist binary bytes privately under ``key`` and return storage provenance."""

    @abstractmethod
    def read_bytes(self, *, key: str) -> bytes:
        """Read private binary bytes for ``key``."""

    @abstractmethod
    def delete(self, *, key: str) -> bool:
        """Delete stored binary object if present."""

    @abstractmethod
    def resolve_local_path(self, *, key: str) -> Path | None:
        """Return safe local Path when backed by local disk, or None for remote object stores."""
