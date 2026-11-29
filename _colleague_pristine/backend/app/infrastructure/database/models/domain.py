"""Multi-farm domain ORM models: users, farms, memberships, plots, devices, and missions."""

from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.infrastructure.database.base import Base, JSONType, UTCDateTime, new_id, utcnow


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(sa.String(64), primary_key=True, default=new_id)
    external_subject: Mapped[str | None] = mapped_column(sa.String(128), unique=True, nullable=True)
    email: Mapped[str] = mapped_column(sa.String(255), unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(sa.String(160), nullable=False)
    preferred_language: Mapped[str] = mapped_column(sa.String(8), default="en", nullable=False)
    is_active: Mapped[bool] = mapped_column(sa.Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow, nullable=False)

    memberships: Mapped[list[FarmMembership]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class Farm(Base):
    __tablename__ = "farms"

    id: Mapped[str] = mapped_column(sa.String(64), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(sa.String(160), nullable=False)
    region: Mapped[str] = mapped_column(sa.String(160), default="Maharashtra, India", nullable=False)
    latitude: Mapped[float | None] = mapped_column(sa.Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(sa.Float, nullable=True)
    timezone: Mapped[str] = mapped_column(sa.String(64), default="Asia/Kolkata", nullable=False)
    meta: Mapped[dict] = mapped_column("metadata", JSONType, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow, nullable=False)

    memberships: Mapped[list[FarmMembership]] = relationship(
        back_populates="farm", cascade="all, delete-orphan"
    )
    plots: Mapped[list[Plot]] = relationship(back_populates="farm", cascade="all, delete-orphan")
    devices: Mapped[list[Device]] = relationship(back_populates="farm", cascade="all, delete-orphan")


class FarmMembership(Base):
    __tablename__ = "farm_memberships"

    id: Mapped[str] = mapped_column(sa.String(64), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    farm_id: Mapped[str] = mapped_column(
        sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False
    )
    # farm_owner | farm_admin | operator | viewer
    role: Mapped[str] = mapped_column(sa.String(32), default="farm_owner", nullable=False)
    is_active: Mapped[bool] = mapped_column(sa.Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)

    user: Mapped[User] = relationship(back_populates="memberships")
    farm: Mapped[Farm] = relationship(back_populates="memberships")

    __table_args__ = (
        sa.UniqueConstraint("user_id", "farm_id", name="uq_farm_membership_user_farm"),
        sa.Index("ix_farm_memberships_farm_user", "farm_id", "user_id"),
    )


class Plot(Base):
    __tablename__ = "plots"

    id: Mapped[str] = mapped_column(sa.String(64), primary_key=True, default=new_id)
    farm_id: Mapped[str] = mapped_column(
        sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(sa.String(160), nullable=False)
    crop_name: Mapped[str | None] = mapped_column(sa.String(120), nullable=True)
    area_ha: Mapped[float | None] = mapped_column(sa.Float, nullable=True)
    latitude: Mapped[float | None] = mapped_column(sa.Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(sa.Float, nullable=True)
    meta: Mapped[dict] = mapped_column("metadata", JSONType, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow, nullable=False)

    farm: Mapped[Farm] = relationship(back_populates="plots")

    __table_args__ = (sa.Index("ix_plots_farm", "farm_id"),)


class Device(Base):
    __tablename__ = "devices"

    id: Mapped[str] = mapped_column(sa.String(64), primary_key=True, default=new_id)
    farm_id: Mapped[str] = mapped_column(
        sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False
    )
    default_plot_id: Mapped[str | None] = mapped_column(
        sa.ForeignKey("plots.id", ondelete="SET NULL"), nullable=True
    )
    external_device_id: Mapped[str] = mapped_column(sa.String(64), unique=True, nullable=False)
    device_type: Mapped[str] = mapped_column(sa.String(32), default="rover", nullable=False)
    name: Mapped[str] = mapped_column(sa.String(160), nullable=False)
    status: Mapped[str] = mapped_column(sa.String(32), default="active", nullable=False)
    credential_hash: Mapped[str | None] = mapped_column(sa.String(256), nullable=True)
    credential_prefix: Mapped[str | None] = mapped_column(sa.String(24), nullable=True)
    firmware_version: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)
    battery_pct: Mapped[float | None] = mapped_column(sa.Float, nullable=True)
    battery_v: Mapped[float | None] = mapped_column(sa.Float, nullable=True)
    current_state: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
    collection_control_enabled_at: Mapped[datetime | None] = mapped_column(
        UTCDateTime(), nullable=True, default=None
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    meta: Mapped[dict] = mapped_column("metadata", JSONType, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow, nullable=False)

    farm: Mapped[Farm] = relationship(back_populates="devices")

    __table_args__ = (
        sa.Index("ix_devices_farm", "farm_id"),
        sa.Index("ix_devices_external_id", "external_device_id"),
    )


class RoverMission(Base):
    """Optional observation session grouping rover passes across plots."""

    __tablename__ = "rover_missions"

    id: Mapped[str] = mapped_column(sa.String(64), primary_key=True, default=new_id)
    farm_id: Mapped[str] = mapped_column(
        sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False
    )
    plot_id: Mapped[str | None] = mapped_column(
        sa.ForeignKey("plots.id", ondelete="SET NULL"), nullable=True
    )
    device_id: Mapped[str] = mapped_column(
        sa.ForeignKey("devices.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(sa.String(160), nullable=False)
    status: Mapped[str] = mapped_column(sa.String(32), default="active", nullable=False)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    meta: Mapped[dict] = mapped_column("metadata", JSONType, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)

    __table_args__ = (
        sa.Index("ix_rover_missions_farm_device", "farm_id", "device_id"),
    )
