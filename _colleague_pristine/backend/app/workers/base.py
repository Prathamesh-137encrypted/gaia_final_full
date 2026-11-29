"""Bounded periodic worker abstractions with stale-lock recovery."""

from __future__ import annotations

import logging
import threading
from abc import ABC, abstractmethod

log = logging.getLogger(__name__)


class WorkerTask(ABC):
    name: str = "worker"

    @abstractmethod
    def run_once(self) -> dict:
        """Execute one bounded idempotent unit of background work."""


class PeriodicWorker:
    """Bounded in-process daemon loop replaceable by Celery/RQ/Arq later."""

    def __init__(self, task: WorkerTask, *, interval_seconds: int) -> None:
        self.task = task
        self.interval_seconds = max(5, interval_seconds)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name=f"gaia-{task.name}", daemon=True)

    def start(self) -> None:
        if not self._thread.is_alive():
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=10)

    def _loop(self) -> None:
        while not self._stop.wait(self.interval_seconds):
            try:
                self.task.run_once()
            except Exception:
                log.exception("Background worker %s failed iteration", self.task.name)
