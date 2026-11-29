"""Tiny in-memory sliding-window limiter (single process; fine for this deployment)."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque


class RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: str, window_s: float, now: float) -> deque[float]:
        q = self._hits[key]
        while q and now - q[0] > window_s:
            q.popleft()
        return q

    def count(self, key: str, window_s: float) -> int:
        with self._lock:
            return len(self._prune(key, window_s, time.monotonic()))

    def hit(self, key: str, window_s: float) -> int:
        with self._lock:
            now = time.monotonic()
            q = self._prune(key, window_s, now)
            q.append(now)
            return len(q)

    def allow(self, key: str, limit: int, window_s: float) -> bool:
        """Record a hit; False when the limit is exceeded."""
        return self.hit(key, window_s) <= limit

    def clear(self, key: str | None = None) -> None:
        with self._lock:
            if key is None:
                self._hits.clear()
            else:
                self._hits.pop(key, None)


limiter = RateLimiter()
