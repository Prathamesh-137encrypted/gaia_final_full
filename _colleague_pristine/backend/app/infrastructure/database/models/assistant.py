"""Backend-owned Agent A conversation session and message history ORM models."""

from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base, JSONType, UTCDateTime, new_id, utcnow


class AssistantSession(Base):
    """Persistent conversation session owned exclusively by GAIA Backend."""

    __tablename__ = "assistant_sessions"

    id: Mapped[str] = mapped_column(sa.String(64), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    farm_id: Mapped[str | None] = mapped_column(
        sa.ForeignKey("farms.id", ondelete="SET NULL"), nullable=True
    )
    plot_id: Mapped[str | None] = mapped_column(
        sa.ForeignKey("plots.id", ondelete="SET NULL"), nullable=True
    )
    mode: Mapped[str] = mapped_column(sa.String(32), default="query_my_farm", nullable=False)
    language: Mapped[str] = mapped_column(sa.String(8), default="en", nullable=False)
    title: Mapped[str] = mapped_column(sa.String(200), default="Farm Assistant Chat", nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow, nullable=False)

    __table_args__ = (
        sa.Index("ix_assistant_sessions_user_updated", "user_id", "updated_at"),
    )


class AssistantMessage(Base):
    """Single user or assistant turn stored on GAIA Backend after Engine execution."""

    __tablename__ = "assistant_messages"

    id: Mapped[str] = mapped_column(sa.String(64), primary_key=True, default=new_id)
    session_id: Mapped[str] = mapped_column(
        sa.ForeignKey("assistant_sessions.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    farm_id: Mapped[str | None] = mapped_column(
        sa.ForeignKey("farms.id", ondelete="SET NULL"), nullable=True
    )
    agent_request_id: Mapped[str] = mapped_column(sa.String(128), nullable=False)
    role: Mapped[str] = mapped_column(sa.String(16), nullable=False)  # user | assistant
    mode: Mapped[str] = mapped_column(sa.String(32), default="query_my_farm", nullable=False)
    language: Mapped[str] = mapped_column(sa.String(8), default="en", nullable=False)
    content: Mapped[str] = mapped_column(sa.Text, nullable=False)
    status: Mapped[str] = mapped_column(sa.String(24), default="completed", nullable=False)
    text_generation_status: Mapped[str | None] = mapped_column(sa.String(24), nullable=True)
    structured_response: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    warnings: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)

    __table_args__ = (
        sa.Index("ix_assistant_messages_session_created", "session_id", "created_at"),
        sa.Index("ix_assistant_messages_req", "agent_request_id"),
    )
