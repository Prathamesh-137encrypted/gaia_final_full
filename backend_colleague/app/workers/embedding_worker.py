"""Retryable embedding generation worker task."""

from __future__ import annotations

from app.processing.embedding_jobs import EmbeddingJobProcessor
from app.workers.base import WorkerTask


class EmbeddingWorkerTask(WorkerTask):
    name = "embedding"

    def __init__(self, processor: EmbeddingJobProcessor, *, batch_size: int = 32) -> None:
        self.processor = processor
        self.batch_size = batch_size

    def run_once(self) -> dict:
        self.processor.recover_stale_locks()
        return self.processor.process_batch(worker_id="embedding-worker", batch_size=self.batch_size)
