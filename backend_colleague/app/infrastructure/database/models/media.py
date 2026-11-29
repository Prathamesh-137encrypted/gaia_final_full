"""Media asset metadata ORM model (binary payloads live in private MediaStorageProvider)."""

from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base, JSONType, UTCDateTime, new_id, utcnow


class MediaAsset(Base):
    __tablename__ = "media_assets"

    id: Mapped[str] = mapped_column(sa.String(64), primary_key=True, default=new_id)
    farm_id: Mapped[str] = mapped_column(
        sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False
    )
    plot_id: Mapped[str | None] = mapped_column(
        sa.ForeignKey("plots.id", ondelete="SET NULL"), nullable=True
    )
    device_id: Mapped[str | None] = mapped_column(
        sa.ForeignKey("devices.id", ondelete="SET NULL"), nullable=True
    )
    mission_id: Mapped[str | None] = mapped_column(
        sa.ForeignKey("rover_missions.id", ondelete="SET NULL"), nullable=True
    )
    uploaded_by_user_id: Mapped[str | None] = mapped_column(
        sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    media_type: Mapped[str] = mapped_column(sa.String(16), nullable=False)  # image | video
    mime_type: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    original_filename: Mapped[str | None] = mapped_column(sa.String(255), nullable=True)
    storage_provider: Mapped[str] = mapped_column(sa.String(32), default="local", nullable=False)
    storage_key: Mapped[str] = mapped_column(sa.String(512), unique=True, nullable=False)
    sha256: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(sa.BigInteger, nullable=False)
    width: Mapped[int | None] = mapped_column(sa.Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(sa.Integer, nullable=True)
    captured_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # stored | pending | processing | completed | failed
    processing_status: Mapped[str] = mapped_column(sa.String(24), default="stored", nullable=False)
    meta: Mapped[dict] = mapped_column("metadata", JSONType, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow, nullable=False)

    __table_args__ = (
        sa.Index("ix_media_assets_farm_created", "farm_id", "created_at"),
        sa.Index("ix_media_assets_sha256", "sha256"),
    )
