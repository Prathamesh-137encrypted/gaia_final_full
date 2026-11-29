"""Diagnosis history, Backend-owned Agent execution jobs, and notifications."""

from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base, JSONType, UTCDateTime, new_id, utcnow


class Diagnosis(Base):
    """Permanent crop diagnosis record owned by GAIA Backend."""

    __tablename__ = "diagnoses"

    id: Mapped[str] = mapped_column(sa.String(64), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    farm_id: Mapped[str] = mapped_column(
        sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False
    )
    plot_id: Mapped[str | None] = mapped_column(
        sa.ForeignKey("plots.id", ondelete="SET NULL"), nullable=True
    )
    session_id: Mapped[str | None] = mapped_column(sa.String(128), nullable=True)
    device_id: Mapped[str | None] = mapped_column(
        sa.ForeignKey("devices.id", ondelete="SET NULL"), nullable=True
    )
    media_id: Mapped[str] = mapped_column(
        sa.ForeignKey("media_assets.id", ondelete="RESTRICT"), nullable=False
    )
    agent_request_id: Mapped[str] = mapped_column(sa.String(128), unique=True, nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(sa.String(128), nullable=True)
    language: Mapped[str] = mapped_column(sa.String(8), default="en", nullable=False)
    crop_hint: Mapped[str | None] = mapped_column(sa.String(128), nullable=True)
    user_question: Mapped[str | None] = mapped_column(sa.Text, nullable=True)
    # queued | processing | completed | not_plant | needs_retake | partial | failed
    status: Mapped[str] = mapped_column(sa.String(24), default="queued", nullable=False)
    stage: Mapped[str] = mapped_column(sa.String(32), default="queued", nullable=False)
    hybrid_mode: Mapped[str | None] = mapped_column(sa.String(32), nullable=True)
    classifier_available: Mapped[bool | None] = mapped_column(sa.Boolean, nullable=True)
    canonical_diagnosis: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    overview: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    detailed_response: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    error_code: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(sa.Text, nullable=True)
    knowledge_chunk_ids: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow, nullable=False)

    __table_args__ = (
        sa.UniqueConstraint("user_id", "farm_id", "idempotency_key", name="uq_diagnoses_idempotency"),
        sa.Index("ix_diagnoses_farm_created", "farm_id", "created_at"),
        sa.Index("ix_diagnoses_user_created", "user_id", "created_at"),
    )


class AgentJob(Base):
    """Background execution tracking for asynchronous diagnosis/media jobs."""

    __tablename__ = "agent_jobs"

    id: Mapped[str] = mapped_column(sa.String(64), primary_key=True, default=new_id)
    diagnosis_id: Mapped[str | None] = mapped_column(
        sa.ForeignKey("diagnoses.id", ondelete="CASCADE"), nullable=True
    )
    media_id: Mapped[str | None] = mapped_column(
        sa.ForeignKey("media_assets.id", ondelete="CASCADE"), nullable=True
    )
    farm_id: Mapped[str] = mapped_column(
        sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str | None] = mapped_column(
        sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    job_type: Mapped[str] = mapped_column(sa.String(32), default="agent_b_diagnose", nullable=False)
    # pending | processing | completed | failed
    status: Mapped[str] = mapped_column(sa.String(24), default="pending", nullable=False)
    attempts: Mapped[int] = mapped_column(sa.Integer, default=0, nullable=False)
    payload: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
    locked_by: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)
    locked_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    last_error: Mapped[str | None] = mapped_column(sa.Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow, nullable=False)

    __table_args__ = (
        sa.Index("ix_agent_jobs_status_type", "status", "job_type", "created_at"),
    )


class NotificationRecord(Base):
    """Database-backed notification outbox / delivery log."""

    __tablename__ = "notifications"

    id: Mapped[str] = mapped_column(sa.String(64), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    farm_id: Mapped[str] = mapped_column(
        sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False
    )
    diagnosis_id: Mapped[str | None] = mapped_column(
        sa.ForeignKey("diagnoses.id", ondelete="SET NULL"), nullable=True
    )
    channel: Mapped[str] = mapped_column(sa.String(32), default="in_app", nullable=False)
    title: Mapped[str] = mapped_column(sa.String(200), nullable=False)
    body: Mapped[str] = mapped_column(sa.Text, nullable=False)
    status: Mapped[str] = mapped_column(sa.String(24), default="pending", nullable=False)
    meta: Mapped[dict] = mapped_column("metadata", JSONType, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    __table_args__ = (
        sa.Index("ix_notifications_user_status", "user_id", "status", "created_at"),
    )
