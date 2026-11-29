"""Extra tables for the compatibility layer (alembic revision 0004).

Colleague tables are NOT altered. Accounts, OTP requests and camera commands live in their own tables.
"""

from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base, BigIntPK, UTCDateTime, new_id, utcnow


class CompatAccount(Base):
    """Username/phone/password/theme + approval status for a colleague ``users`` row."""

    __tablename__ = "compat_accounts"

    user_id: Mapped[str] = mapped_column(sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    username: Mapped[str | None] = mapped_column(sa.String(24), nullable=True)
    username_lc: Mapped[str | None] = mapped_column(sa.String(24), unique=True, nullable=True)
    phone: Mapped[str] = mapped_column(sa.String(20), unique=True, nullable=False)
    password_hash: Mapped[str | None] = mapped_column(sa.String(256), nullable=True)
    theme: Mapped[str] = mapped_column(sa.String(8), default="system", nullable=False)
    # pending | active | rejected | disabled
    status: Mapped[str] = mapped_column(sa.String(12), default="pending", nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    activated_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class CompatOtpRequest(Base):
    __tablename__ = "compat_otp_requests"

    id: Mapped[str] = mapped_column(sa.String(64), primary_key=True, default=new_id)
    user_id: Mapped[str | None] = mapped_column(sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    phone: Mapped[str] = mapped_column(sa.String(20), nullable=False)
    purpose: Mapped[str] = mapped_column(sa.String(8), nullable=False)  # signup | reset
    status: Mapped[str] = mapped_column(sa.String(12), default="pending", nullable=False)
    otp_hash: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    attempts: Mapped[int] = mapped_column(sa.Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    consumed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    __table_args__ = (sa.Index("ix_compat_otp_status_created", "status", "created_at"),)


class CompatCameraCommand(Base):
    __tablename__ = "compat_camera_commands"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(sa.ForeignKey("devices.id", ondelete="CASCADE"), nullable=False)
    requested_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    image_path: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)

    __table_args__ = (sa.Index("ix_compat_camera_device", "device_id", "completed_at"),)
