"""Knowledge chunks, farmer documents, and retryable embedding jobs."""

from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base, EmbeddingType, JSONType, UTCDateTime, new_id, utcnow


class KnowledgeChunk(Base):
    """Multi-tenant knowledge document chunk with optional pgvector embedding provenance."""

    __tablename__ = "knowledge_chunks"

    id: Mapped[str] = mapped_column(sa.String(64), primary_key=True, default=new_id)
    farm_id: Mapped[str] = mapped_column(
        sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False
    )
    plot_id: Mapped[str | None] = mapped_column(
        sa.ForeignKey("plots.id", ondelete="SET NULL"), nullable=True
    )
    # sensor_window | sensor_daily | sensor_sessions | sensor_digest_llm | diagnosis | agent_finding | farm_note | document
    source_type: Mapped[str] = mapped_column(sa.String(32), nullable=False)
    source_id: Mapped[str] = mapped_column(sa.String(160), nullable=False)
    chunk_index: Mapped[int] = mapped_column(sa.Integer, default=0, nullable=False)
    title: Mapped[str] = mapped_column(sa.String(300), nullable=False)
    content: Mapped[str] = mapped_column(sa.Text, nullable=False)
    embedding: Mapped[list[float] | None] = mapped_column(EmbeddingType(None), nullable=True)
    embedding_model: Mapped[str | None] = mapped_column(sa.String(160), nullable=True)
    embedding_version: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)
    embedding_dimensions: Mapped[int | None] = mapped_column(sa.Integer, nullable=True)
    # pending | embedded | failed | awaiting_config
    embedding_status: Mapped[str] = mapped_column(sa.String(24), default="pending", nullable=False)
    language: Mapped[str] = mapped_column(sa.String(8), default="en", nullable=False)
    meta: Mapped[dict] = mapped_column("metadata", JSONType, default=dict, nullable=False)
    time_start: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    time_end: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    content_hash: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow, nullable=False)

    __table_args__ = (
        sa.Index("ix_knowledge_farm_source", "farm_id", "source_type", "source_id"),
        sa.Index("ix_knowledge_farm_time", "farm_id", "time_start", "time_end"),
        sa.Index("ix_knowledge_embedding_status", "embedding_status"),
    )


class FarmDocument(Base):
    """Farmer-submitted field notes and uploaded agricultural reference documents."""

    __tablename__ = "farm_documents"

    id: Mapped[str] = mapped_column(sa.String(64), primary_key=True, default=new_id)
    farm_id: Mapped[str] = mapped_column(
        sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False
    )
    plot_id: Mapped[str | None] = mapped_column(
        sa.ForeignKey("plots.id", ondelete="SET NULL"), nullable=True
    )
    user_id: Mapped[str | None] = mapped_column(
        sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    kind: Mapped[str] = mapped_column(sa.String(16), nullable=False)  # note | document
    title: Mapped[str] = mapped_column(sa.String(300), nullable=False)
    filename: Mapped[str | None] = mapped_column(sa.String(300), nullable=True)
    language: Mapped[str] = mapped_column(sa.String(8), default="en", nullable=False)
    content: Mapped[str] = mapped_column(sa.Text, nullable=False)
    chunk_count: Mapped[int] = mapped_column(sa.Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow, nullable=False)

    __table_args__ = (sa.Index("ix_farm_documents_farm", "farm_id", "created_at"),)


class EmbeddingJob(Base):
    """Durable retryable job tracking pending chunk embeddings."""

    __tablename__ = "embedding_jobs"

    id: Mapped[str] = mapped_column(sa.String(64), primary_key=True, default=new_id)
    farm_id: Mapped[str] = mapped_column(
        sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False
    )
    chunk_id: Mapped[str] = mapped_column(
        sa.ForeignKey("knowledge_chunks.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    status: Mapped[str] = mapped_column(sa.String(24), default="pending", nullable=False)
    attempts: Mapped[int] = mapped_column(sa.Integer, default=0, nullable=False)
    last_error: Mapped[str | None] = mapped_column(sa.Text, nullable=True)
    locked_by: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)
    locked_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow, nullable=False)

    __table_args__ = (sa.Index("ix_embedding_jobs_status", "status", "created_at"),)
