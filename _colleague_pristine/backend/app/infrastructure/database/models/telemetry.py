"""Telemetry, aggregation, coverage, and daily rollup ORM models."""

from __future__ import annotations

from datetime import date, datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base, BigIntPK, JSONType, UTCDateTime, new_id, utcnow


class TelemetryBatchRecord(Base):
    """Idempotency ledger for batch_id deduplication per device."""

    __tablename__ = "telemetry_batches"

    id: Mapped[str] = mapped_column(sa.String(64), primary_key=True, default=new_id)
    farm_id: Mapped[str] = mapped_column(
        sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False
    )
    device_id: Mapped[str] = mapped_column(
        sa.ForeignKey("devices.id", ondelete="CASCADE"), nullable=False
    )
    batch_id: Mapped[str] = mapped_column(sa.String(128), nullable=False)
    payload_hash: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    reading_count: Mapped[int] = mapped_column(sa.Integer, default=0, nullable=False)
    accepted_count: Mapped[int] = mapped_column(sa.Integer, default=0, nullable=False)
    rejected_count: Mapped[int] = mapped_column(sa.Integer, default=0, nullable=False)
    duplicate_count: Mapped[int] = mapped_column(sa.Integer, default=0, nullable=False)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)

    __table_args__ = (
        sa.UniqueConstraint("device_id", "batch_id", name="uq_telemetry_batch_device_batch"),
        sa.Index("ix_telemetry_batches_farm_received", "farm_id", "received_at"),
    )


class SensorReading(Base):
    """Long-format sensor observation with explicit quality and calibration metadata."""

    __tablename__ = "sensor_readings"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    farm_id: Mapped[str] = mapped_column(
        sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False
    )
    plot_id: Mapped[str | None] = mapped_column(
        sa.ForeignKey("plots.id", ondelete="SET NULL"), nullable=True
    )
    device_id: Mapped[str] = mapped_column(
        sa.ForeignKey("devices.id", ondelete="CASCADE"), nullable=False
    )
    mission_id: Mapped[str | None] = mapped_column(
        sa.ForeignKey("rover_missions.id", ondelete="SET NULL"), nullable=True
    )
    sensor_name: Mapped[str] = mapped_column(sa.String(48), nullable=False)
    # Null when quality_status != 'ok' (never synthesize 0.0 for missing readings)
    value: Mapped[float | None] = mapped_column(sa.Float, nullable=True)
    unit: Mapped[str] = mapped_column(sa.String(24), default="", nullable=False)
    # ok | recorded | off | no_reading | offline | unknown | invalid
    quality_status: Mapped[str] = mapped_column(sa.String(24), default="ok", nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    calibration_version: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)
    meta: Mapped[dict] = mapped_column("metadata", JSONType, default=dict, nullable=False)

    __table_args__ = (
        sa.UniqueConstraint("device_id", "sensor_name", "recorded_at", name="uq_sensor_reading"),
        sa.Index("ix_sensor_readings_farm_sensor_ts", "farm_id", "sensor_name", "recorded_at"),
        sa.Index("ix_sensor_readings_farm_plot_ts", "farm_id", "plot_id", "recorded_at"),
        sa.Index("ix_sensor_readings_device_ts", "device_id", "recorded_at"),
    )


class SensorStateEvent(Base):
    """Operational switch or availability transition for a sensor toggle/channel."""

    __tablename__ = "sensor_state_events"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    farm_id: Mapped[str] = mapped_column(
        sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False
    )
    plot_id: Mapped[str | None] = mapped_column(
        sa.ForeignKey("plots.id", ondelete="SET NULL"), nullable=True
    )
    device_id: Mapped[str] = mapped_column(
        sa.ForeignKey("devices.id", ondelete="CASCADE"), nullable=False
    )
    toggle: Mapped[str] = mapped_column(sa.String(48), nullable=False)
    # on | off | no_reading | offline | unknown | invalid
    state: Mapped[str] = mapped_column(sa.String(24), nullable=False)
    previous_state: Mapped[str | None] = mapped_column(sa.String(24), nullable=True)
    event_source: Mapped[str] = mapped_column(
        sa.String(32), default="device", server_default="device", nullable=False
    )
    sequence_no: Mapped[int | None] = mapped_column(sa.Integer, nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    meta: Mapped[dict] = mapped_column("metadata", JSONType, default=dict, nullable=False)

    __table_args__ = (
        sa.UniqueConstraint("device_id", "toggle", "recorded_at", name="uq_sensor_state_event"),
        sa.Index("ix_sensor_state_device_toggle_ts", "device_id", "toggle", "recorded_at"),
    )


class RoverHeartbeat(Base):
    """Five-minute connectivity bucket + latest rover heartbeat metadata."""

    __tablename__ = "rover_heartbeats"

    device_id: Mapped[str] = mapped_column(
        sa.ForeignKey("devices.id", ondelete="CASCADE"), primary_key=True
    )
    bucket_start: Mapped[datetime] = mapped_column(UTCDateTime(), primary_key=True)
    farm_id: Mapped[str] = mapped_column(
        sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False
    )
    plot_id: Mapped[str | None] = mapped_column(
        sa.ForeignKey("plots.id", ondelete="SET NULL"), nullable=True
    )
    last_seen: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    connection_status: Mapped[str] = mapped_column(sa.String(24), default="online", nullable=False)
    uptime_ms: Mapped[int | None] = mapped_column(sa.BigInteger, nullable=True)
    battery_pct: Mapped[float | None] = mapped_column(sa.Float, nullable=True)
    battery_v: Mapped[float | None] = mapped_column(sa.Float, nullable=True)
    firmware_version: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)
    rover_state: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)

    __table_args__ = (
        sa.Index("ix_rover_heartbeats_farm_seen", "farm_id", "last_seen"),
    )


class DirtyWindow(Base):
    """Aggregation windows awaiting recomputation due to new or late-arriving readings."""

    __tablename__ = "dirty_windows"

    device_id: Mapped[str] = mapped_column(
        sa.ForeignKey("devices.id", ondelete="CASCADE"), primary_key=True
    )
    window_start: Mapped[datetime] = mapped_column(UTCDateTime(), primary_key=True)
    farm_id: Mapped[str] = mapped_column(
        sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False
    )
    marked_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    retry_count: Mapped[int] = mapped_column(sa.Integer, default=0, nullable=False)
    last_error: Mapped[str | None] = mapped_column(sa.Text, nullable=True)


class SensorWindow(Base):
    """Deterministic precomputed statistics for one sensor in one window (default 15 minutes)."""

    __tablename__ = "sensor_windows"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    farm_id: Mapped[str] = mapped_column(
        sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False
    )
    plot_id: Mapped[str | None] = mapped_column(
        sa.ForeignKey("plots.id", ondelete="SET NULL"), nullable=True
    )
    # Normalized non-null plot scope for cross-dialect unique constraint ('': farm/unassigned)
    plot_scope_key: Mapped[str] = mapped_column(sa.String(64), default="", nullable=False)
    device_id: Mapped[str] = mapped_column(
        sa.ForeignKey("devices.id", ondelete="CASCADE"), nullable=False
    )
    sensor_name: Mapped[str] = mapped_column(sa.String(48), nullable=False)
    unit: Mapped[str] = mapped_column(sa.String(24), default="", nullable=False)
    window_start: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    window_end: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    count: Mapped[int] = mapped_column(sa.Integer, default=0, nullable=False)
    min_value: Mapped[float | None] = mapped_column(sa.Float, nullable=True)
    max_value: Mapped[float | None] = mapped_column(sa.Float, nullable=True)
    avg_value: Mapped[float | None] = mapped_column(sa.Float, nullable=True)
    std_value: Mapped[float | None] = mapped_column(sa.Float, nullable=True)
    first_value: Mapped[float | None] = mapped_column(sa.Float, nullable=True)
    last_value: Mapped[float | None] = mapped_column(sa.Float, nullable=True)
    first_ts: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    last_ts: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    min_ts: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    max_ts: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    quality_status: Mapped[str] = mapped_column(sa.String(24), default="ok", nullable=False)
    coverage_metadata: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow, nullable=False)

    __table_args__ = (
        sa.UniqueConstraint(
            "device_id",
            "sensor_name",
            "window_start",
            "plot_scope_key",
            name="uq_sensor_window_scope",
        ),
        sa.Index("ix_sensor_windows_farm_sensor_start", "farm_id", "sensor_name", "window_start"),
        sa.Index("ix_sensor_windows_farm_plot_start", "farm_id", "plot_id", "window_start"),
    )


class SensorDaily(Base):
    """Deterministic daily statistics and coverage per farm/plot/device/sensor in farm-local calendar date."""

    __tablename__ = "sensor_daily"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    farm_id: Mapped[str] = mapped_column(
        sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False
    )
    plot_id: Mapped[str | None] = mapped_column(
        sa.ForeignKey("plots.id", ondelete="SET NULL"), nullable=True
    )
    plot_scope_key: Mapped[str] = mapped_column(sa.String(64), default="", nullable=False)
    device_id: Mapped[str] = mapped_column(
        sa.ForeignKey("devices.id", ondelete="CASCADE"), nullable=False
    )
    sensor_name: Mapped[str] = mapped_column(sa.String(48), nullable=False)
    unit: Mapped[str] = mapped_column(sa.String(24), default="", nullable=False)
    summary_date: Mapped[date] = mapped_column(sa.Date, nullable=False)
    window_count: Mapped[int] = mapped_column(sa.Integer, default=0, nullable=False)
    reading_count: Mapped[int] = mapped_column(sa.Integer, default=0, nullable=False)
    min_value: Mapped[float | None] = mapped_column(sa.Float, nullable=True)
    max_value: Mapped[float | None] = mapped_column(sa.Float, nullable=True)
    avg_value: Mapped[float | None] = mapped_column(sa.Float, nullable=True)
    min_ts: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    max_ts: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    quality_status: Mapped[str] = mapped_column(sa.String(24), default="ok", nullable=False)
    day_part_stats: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
    coverage_metadata: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow, nullable=False)

    __table_args__ = (
        sa.UniqueConstraint(
            "device_id",
            "sensor_name",
            "summary_date",
            "plot_scope_key",
            name="uq_sensor_daily_scope",
        ),
        sa.Index("ix_sensor_daily_farm_date", "farm_id", "summary_date"),
    )


class SensorCoverageRecord(Base):
    """Materialized per-device/per-sensor coverage summary exposed to Agentic Engine read views."""

    __tablename__ = "sensor_coverage_records"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    farm_id: Mapped[str] = mapped_column(
        sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False
    )
    plot_id: Mapped[str | None] = mapped_column(
        sa.ForeignKey("plots.id", ondelete="SET NULL"), nullable=True
    )
    plot_scope_key: Mapped[str] = mapped_column(sa.String(64), default="", nullable=False)
    device_id: Mapped[str] = mapped_column(
        sa.ForeignKey("devices.id", ondelete="CASCADE"), nullable=False
    )
    sensor_name: Mapped[str] = mapped_column(sa.String(48), nullable=False)
    # Engine-compatible status: ok | offline | disabled | no_reading
    status: Mapped[str] = mapped_column(sa.String(24), default="no_reading", nullable=False)
    # Detailed domain status: recorded | off | no_reading | offline | unknown | invalid
    raw_status: Mapped[str] = mapped_column(sa.String(24), default="unknown", nullable=False)
    last_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    completeness_pct: Mapped[float | None] = mapped_column(sa.Float, nullable=True)
    missing_count: Mapped[int] = mapped_column(sa.Integer, default=0, nullable=False)
    disabled: Mapped[bool] = mapped_column(sa.Boolean, default=False, nullable=False)
    disabled_count: Mapped[int] = mapped_column(sa.Integer, default=0, nullable=False)
    offline_windows: Mapped[int] = mapped_column(sa.Integer, default=0, nullable=False)
    window_time: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow, nullable=False)

    __table_args__ = (
        sa.UniqueConstraint(
            "device_id",
            "sensor_name",
            "plot_scope_key",
            name="uq_sensor_coverage_scope",
        ),
        sa.Index("ix_sensor_coverage_farm_plot", "farm_id", "plot_id"),
    )
