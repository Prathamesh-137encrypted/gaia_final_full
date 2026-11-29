"""Local private filesystem MediaStorageProvider (never exposed publicly)."""

from __future__ import annotations

import hashlib
from pathlib import Path

from app.infrastructure.storage.base import MediaStorageProvider, StoredObject


class LocalPrivateMediaStorage(MediaStorageProvider):
    """Stores uploaded images and videos in a private directory with path-traversal protection."""

    provider_name = "local"

    def __init__(self, base_dir: Path) -> None:
        self._root = base_dir.resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    def _safe_path(self, key: str) -> Path:
        cleaned = key.lstrip("/\\")
        target = (self._root / cleaned).resolve()
        if target == self._root or self._root not in target.parents:
            raise ValueError(f"Unsafe media storage key rejected: {key!r}")
        return target

    def save_bytes(self, *, key: str, data: bytes) -> StoredObject:
        target = self._safe_path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        return StoredObject(
            provider=self.provider_name,
            storage_key=key.replace("\\", "/"),
            sha256=digest,
            size_bytes=len(data),
        )

    def read_bytes(self, *, key: str) -> bytes:
        target = self._safe_path(key)
        if not target.is_file():
            raise FileNotFoundError(f"Media object not found for key {key!r}")
        return target.read_bytes()

    def delete(self, *, key: str) -> bool:
        target = self._safe_path(key)
        if target.is_file():
            target.unlink()
            return True
        return False

    def resolve_local_path(self, *, key: str) -> Path | None:
        return self._safe_path(key)
