"""Retryable background processor for pending KnowledgeChunk embeddings."""

from __future__ import annotations

import logging
from datetime import timedelta

import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.infrastructure.database.base import utcnow
from app.infrastructure.database.models import EmbeddingJob, KnowledgeChunk
from app.knowledge.embeddings import (
    EmbeddingNotConfiguredError,
    EmbeddingProvider,
    EmbeddingProviderError,
)

log = logging.getLogger(__name__)


class EmbeddingJobProcessor:
    """Processes pending or awaiting_config EmbeddingJobs idempotently in batches."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        embedder: EmbeddingProvider,
        settings: Settings,
    ) -> None:
        self.session_factory = session_factory
        self.embedder = embedder
        self.settings = settings

    def recover_stale_locks(self, *, stale_after_minutes: int = 10) -> int:
        cutoff = utcnow() - timedelta(minutes=stale_after_minutes)
        with self.session_factory() as s:
            res = s.execute(
                sa.update(EmbeddingJob)
                .where(
                    EmbeddingJob.status == "processing",
                    EmbeddingJob.locked_at < cutoff,
                )
                .values(status="pending", locked_by=None, locked_at=None, updated_at=utcnow())
            )
            s.commit()
            return int(res.rowcount or 0)

    def process_batch(self, *, worker_id: str = "embedding-worker", batch_size: int = 32) -> dict:
        ok, reason, msg = self.embedder.validate_compatibility(self.settings)
        if not ok:
            return {"processed": 0, "embedded": 0, "failed": 0, "skipped_reason": reason or msg}

        info = self.embedder.get_model_info()
        assert info.model and info.version and info.dimensions

        now = utcnow()
        with self.session_factory() as s:
            jobs = list(
                s.scalars(
                    sa.select(EmbeddingJob)
                    .where(EmbeddingJob.status.in_(["pending", "awaiting_config", "failed"]))
                    .where(EmbeddingJob.attempts < 5)
                    .order_by(EmbeddingJob.created_at.asc())
                    .limit(batch_size)
                ).all()
            )
            if not jobs:
                return {"processed": 0, "embedded": 0, "failed": 0, "skipped_reason": None}

            for job in jobs:
                job.status = "processing"
                job.locked_by = worker_id
                job.locked_at = now
                job.attempts += 1
            s.commit()

            chunk_ids = [j.chunk_id for j in jobs]
            chunks = {
                c.id: c
                for c in s.scalars(sa.select(KnowledgeChunk).where(KnowledgeChunk.id.in_(chunk_ids))).all()
            }
            ordered_jobs = [j for j in jobs if j.chunk_id in chunks]
            texts = [f"{chunks[j.chunk_id].title}\n{chunks[j.chunk_id].content}" for j in ordered_jobs]

            embedded = 0
            failed = 0
            try:
                vectors = self.embedder.embed_documents(texts)
                if len(vectors) != len(ordered_jobs) or any(len(v) != info.dimensions for v in vectors):
                    raise EmbeddingProviderError(
                        f"Expected {len(ordered_jobs)} vectors of dimension {info.dimensions}."
                    )
                for job, vec in zip(ordered_jobs, vectors):
                    ch = chunks[job.chunk_id]
                    ch.embedding = vec
                    ch.embedding_model = info.model
                    ch.embedding_version = info.version
                    ch.embedding_dimensions = info.dimensions
                    ch.embedding_status = "embedded"
                    job.status = "completed"
                    job.locked_by = None
                    job.locked_at = None
                    job.last_error = None
                    embedded += 1
                s.commit()
            except (EmbeddingNotConfiguredError, EmbeddingProviderError, Exception) as exc:
                s.rollback()
                err = f"{type(exc).__name__}: {exc}"[:500]
                for job in ordered_jobs:
                    j_db = s.get(EmbeddingJob, job.id)
                    ch_db = s.get(KnowledgeChunk, job.chunk_id)
                    if j_db:
                        j_db.status = "failed"
                        j_db.locked_by = None
                        j_db.locked_at = None
                        j_db.last_error = err
                    if ch_db:
                        ch_db.embedding_status = "failed"
                    failed += 1
                s.commit()
                log.warning("Embedding batch failed: %s", err)

            return {
                "processed": len(ordered_jobs),
                "embedded": embedded,
                "failed": failed,
                "skipped_reason": None,
            }
