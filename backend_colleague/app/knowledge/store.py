"""Multi-tenant KnowledgeStore: deterministic content-hashed chunk upserts & provenance."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.infrastructure.database.base import utcnow
from app.infrastructure.database.models import EmbeddingJob, KnowledgeChunk
from app.knowledge.chunker import chunk_text
from app.knowledge.embeddings import (
    EmbeddingNotConfiguredError,
    EmbeddingProvider,
    EmbeddingProviderError,
)

SENSOR_SOURCE_TYPES = ("sensor_window", "sensor_daily", "sensor_sessions", "sensor_digest_llm")
DIAGNOSIS_SOURCE_TYPES = ("diagnosis", "agent_finding")
FARMER_SOURCE_TYPES = ("farm_note", "document")
ALL_SOURCE_TYPES = SENSOR_SOURCE_TYPES + DIAGNOSIS_SOURCE_TYPES + FARMER_SOURCE_TYPES
VALID_SOURCE_TYPES = frozenset(ALL_SOURCE_TYPES)


@dataclass
class ChunkDraft:
    title: str
    content: str
    time_start: datetime | None = None
    time_end: datetime | None = None
    meta: dict = field(default_factory=dict)
    language: str = "en"

    @property
    def embed_text(self) -> str:
        return f"{self.title}\n{self.content}"

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(self.embed_text.encode("utf-8")).hexdigest()


class KnowledgeStore:
    """Manages knowledge_chunks with idempotent content-hash deduplication and embedding jobs."""

    def __init__(self, session: Session, embedder: EmbeddingProvider) -> None:
        self.s = session
        self.embedder = embedder

    def upsert_source(
        self,
        *,
        farm_id: str,
        plot_id: str | None,
        source_type: str,
        source_id: str,
        drafts: list[ChunkDraft],
    ) -> list[str]:
        if source_type not in VALID_SOURCE_TYPES:
            raise ValueError(f"Unsupported knowledge source_type: {source_type!r}")

        existing = list(
            self.s.scalars(
                sa.select(KnowledgeChunk)
                .where(
                    KnowledgeChunk.farm_id == farm_id,
                    KnowledgeChunk.source_type == source_type,
                    KnowledgeChunk.source_id == source_id,
                )
                .order_by(KnowledgeChunk.chunk_index.asc())
            ).all()
        )
        info = self.embedder.get_model_info()
        model_ready = bool(info.configured and info.model and info.version and info.dimensions)

        if (
            existing
            and [c.content_hash for c in existing] == [d.content_hash for d in drafts]
            and all(
                (
                    c.embedding_status == "embedded"
                    and c.embedding_model == info.model
                    and c.embedding_version == info.version
                    and c.embedding_dimensions == info.dimensions
                )
                if model_ready
                else c.embedding_status in {"awaiting_config", "pending", "embedded"}
                for c in existing
            )
        ):
            for c, d in zip(existing, drafts):
                c.plot_id = plot_id
                c.meta = dict(d.meta)
                c.time_start = d.time_start
                c.time_end = d.time_end
                c.language = d.language
            self.s.flush()
            return [c.id for c in existing]

        for c in existing:
            self.s.delete(c)
        self.s.flush()

        if not drafts:
            return []

        vectors: list[list[float]] | None = None
        emb_status = "awaiting_config"
        emb_error: str | None = None

        if model_ready:
            try:
                vectors = self.embedder.embed_documents([d.embed_text for d in drafts])
                if len(vectors) != len(drafts) or any(len(v) != info.dimensions for v in vectors):
                    raise EmbeddingProviderError(
                        f"Expected {len(drafts)} vectors of dim {info.dimensions}."
                    )
                emb_status = "embedded"
            except (EmbeddingNotConfiguredError, EmbeddingProviderError) as exc:
                vectors = None
                emb_status = "failed" if isinstance(exc, EmbeddingProviderError) else "awaiting_config"
                emb_error = str(exc)

        chunks: list[KnowledgeChunk] = []
        for idx, d in enumerate(drafts):
            vec = vectors[idx] if vectors is not None else None
            ch = KnowledgeChunk(
                farm_id=farm_id,
                plot_id=plot_id,
                source_type=source_type,
                source_id=source_id,
                chunk_index=idx,
                title=d.title[:300],
                content=d.content,
                embedding=vec,
                embedding_model=info.model if vec is not None else None,
                embedding_version=info.version if vec is not None else None,
                embedding_dimensions=info.dimensions if vec is not None else None,
                embedding_status=emb_status,
                language=d.language,
                meta=dict(d.meta),
                time_start=d.time_start,
                time_end=d.time_end,
                content_hash=d.content_hash,
            )
            chunks.append(ch)
        self.s.add_all(chunks)
        self.s.flush()

        if emb_status != "embedded":
            job_status = "pending" if emb_status == "failed" else "awaiting_config"
            for ch in chunks:
                self.s.add(
                    EmbeddingJob(
                        farm_id=farm_id,
                        chunk_id=ch.id,
                        status=job_status,
                        attempts=1 if emb_error else 0,
                        last_error=emb_error,
                    )
                )
            self.s.flush()

        return [c.id for c in chunks]

    def index_document_text(
        self,
        *,
        farm_id: str,
        plot_id: str | None,
        source_type: str,
        source_id: str,
        title: str,
        content: str,
        language: str = "en",
        meta: dict | None = None,
    ) -> list[str]:
        pieces = chunk_text(content)
        drafts = [
            ChunkDraft(
                title=title if len(pieces) == 1 else f"{title} (part {i}/{len(pieces)})",
                content=piece,
                language=language,
                meta={**(meta or {}), "chunk_total": len(pieces), "chunk_part": i},
            )
            for i, piece in enumerate(pieces, start=1)
        ]
        return self.upsert_source(
            farm_id=farm_id,
            plot_id=plot_id,
            source_type=source_type,
            source_id=source_id,
            drafts=drafts,
        )

    def delete_source(self, *, farm_id: str, source_type: str, source_id: str) -> int:
        res = self.s.execute(
            sa.delete(KnowledgeChunk).where(
                KnowledgeChunk.farm_id == farm_id,
                KnowledgeChunk.source_type == source_type,
                KnowledgeChunk.source_id == source_id,
            )
        )
        return int(res.rowcount or 0)

    def list_chunks(
        self,
        *,
        farm_id: str,
        plot_id: str | None = None,
        source_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[KnowledgeChunk]:
        stmt = sa.select(KnowledgeChunk).where(KnowledgeChunk.farm_id == farm_id)
        if plot_id is not None:
            stmt = stmt.where(KnowledgeChunk.plot_id == plot_id)
        if source_type is not None:
            stmt = stmt.where(KnowledgeChunk.source_type == source_type)
        return list(
            self.s.scalars(
                stmt.order_by(KnowledgeChunk.created_at.desc(), KnowledgeChunk.chunk_index.asc())
                .limit(limit)
                .offset(offset)
            ).all()
        )

    def stats(self, *, farm_id: str) -> dict:
        rows = self.s.execute(
            sa.select(KnowledgeChunk.source_type, sa.func.count())
            .where(KnowledgeChunk.farm_id == farm_id)
            .group_by(KnowledgeChunk.source_type)
        ).all()
        emb_rows = self.s.execute(
            sa.select(KnowledgeChunk.embedding_status, sa.func.count())
            .where(KnowledgeChunk.farm_id == farm_id)
            .group_by(KnowledgeChunk.embedding_status)
        ).all()
        by_type = {t: int(n) for t, n in rows}
        by_status = {st: int(n) for st, n in emb_rows}
        return {
            "total": sum(by_type.values()),
            "by_type": by_type,
            "by_embedding_status": by_status,
            "updated_at": utcnow().isoformat(),
        }
