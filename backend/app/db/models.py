"""ORM models (docs/CONTRACTS.md section 3). The backend is the only writer."""

from __future__ import annotations

from datetime import datetime
from uuid import uuid4

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from ..core.timeutil import utcnow

EMBEDDING_DIM = 768


def uid() -> str:
    return str(uuid4())


TS = sa.DateTime(timezone=True)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(sa.String(36), primary_key=True, default=uid)
    name: Mapped[str] = mapped_column(sa.String(80))
    username: Mapped[str | None] = mapped_column(sa.String(24), nullable=True)
    phone: Mapped[str] = mapped_column(sa.String(20), unique=True)
    password_hash: Mapped[str | None] = mapped_column(sa.Text, nullable=True)
    language: Mapped[str] = mapped_column(sa.String(2), default="en")
    theme: Mapped[str] = mapped_column(sa.String(8), default="system")
    status: Mapped[str] = mapped_column(sa.String(10), default="pending")  # pending|active|rejected|disabled
    created_at: Mapped[datetime] = mapped_column(TS, default=utcnow)
    activated_at: Mapped[datetime | None] = mapped_column(TS, nullable=True)

    __table_args__ = (
        sa.Index("uq_users_username_lower", sa.func.lower(username), unique=True, postgresql_where=username.isnot(None)),
    )


class OtpRequest(Base):
    __tablename__ = "otp_requests"

    id: Mapped[str] = mapped_column(sa.String(36), primary_key=True, default=uid)
    user_id: Mapped[str | None] = mapped_column(sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    phone: Mapped[str] = mapped_column(sa.String(20))
    purpose: Mapped[str] = mapped_column(sa.String(8))  # signup|reset
    status: Mapped[str] = mapped_column(sa.String(10), default="pending")  # pending|sent|verified|expired|rejected
    otp_hash: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(TS, nullable=True)
    attempts: Mapped[int] = mapped_column(sa.Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(TS, default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(TS, nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(TS, nullable=True)
    consumed_at: Mapped[datetime | None] = mapped_column(TS, nullable=True)  # deviation: one-time setup token

    __table_args__ = (sa.Index("ix_otp_status_created", "status", "created_at"),)


class Farm(Base):
    __tablename__ = "farms"

    id: Mapped[str] = mapped_column(sa.String(36), primary_key=True, default=uid)
    owner_user_id: Mapped[str] = mapped_column(sa.ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(sa.String(120))
    state: Mapped[str | None] = mapped_column(sa.String(80), nullable=True)
    district: Mapped[str | None] = mapped_column(sa.String(80), nullable=True)
    timezone: Mapped[str] = mapped_column(sa.String(48), default="Asia/Kolkata")
    lat: Mapped[float | None] = mapped_column(sa.Float, nullable=True)
    lon: Mapped[float | None] = mapped_column(sa.Float, nullable=True)

    __table_args__ = (sa.Index("ix_farms_owner", "owner_user_id"),)


class Device(Base):
    __tablename__ = "devices"

    id: Mapped[str] = mapped_column(sa.String(40), primary_key=True)
    farm_id: Mapped[str] = mapped_column(sa.ForeignKey("farms.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(sa.String(80))
    key_hash: Mapped[str] = mapped_column(sa.String(64), unique=True)
    soil_dry_raw: Mapped[float] = mapped_column(sa.Float, default=620.0)
    soil_wet_raw: Mapped[float] = mapped_column(sa.Float, default=280.0)
    last_seen: Mapped[datetime | None] = mapped_column(TS, nullable=True)
    created_at: Mapped[datetime] = mapped_column(TS, default=utcnow)
    # deviation: extra columns (duplicate-frame detection and live status such as distance_cm)
    last_seq: Mapped[int | None] = mapped_column(sa.BigInteger, nullable=True)
    live: Mapped[dict] = mapped_column(JSONB, default=dict)
    # drive extras: LAN IP of the last device request (the phone talks to the ESP32 control server directly)
    last_ip: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)
    last_ip_at: Mapped[datetime | None] = mapped_column(TS, nullable=True)


class DeviceSwitch(Base):
    __tablename__ = "device_switches"

    device_id: Mapped[str] = mapped_column(sa.ForeignKey("devices.id", ondelete="CASCADE"), primary_key=True)
    toggle: Mapped[str] = mapped_column(sa.String(16), primary_key=True)
    desired: Mapped[bool] = mapped_column(sa.Boolean, default=False)
    desired_at: Mapped[datetime | None] = mapped_column(TS, nullable=True)
    reported: Mapped[bool | None] = mapped_column(sa.Boolean, nullable=True)
    reported_at: Mapped[datetime | None] = mapped_column(TS, nullable=True)
    enabled_since: Mapped[datetime | None] = mapped_column(TS, nullable=True)


class SensorStateEvent(Base):
    __tablename__ = "sensor_state_events"

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(sa.ForeignKey("devices.id", ondelete="CASCADE"))
    toggle: Mapped[str] = mapped_column(sa.String(16))
    state: Mapped[str] = mapped_column(sa.String(3))  # on|off
    ts: Mapped[datetime] = mapped_column(TS)
    source: Mapped[str] = mapped_column(sa.String(6))  # app|device

    __table_args__ = (sa.Index("ix_state_events_device_toggle_ts", "device_id", "toggle", "ts"),)


class SensorReading(Base):
    __tablename__ = "sensor_readings"

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True, autoincrement=True)
    farm_id: Mapped[str] = mapped_column(sa.String(36))
    device_id: Mapped[str] = mapped_column(sa.String(40))
    sensor: Mapped[str] = mapped_column(sa.String(24))
    ts: Mapped[datetime] = mapped_column(TS)
    value: Mapped[float] = mapped_column(sa.Float)
    received_at: Mapped[datetime] = mapped_column(TS, default=utcnow)

    __table_args__ = (
        sa.UniqueConstraint("device_id", "sensor", "ts", name="uq_sensor_reading"),
        sa.Index("ix_readings_farm_sensor_ts", "farm_id", "sensor", "ts"),
        sa.Index("ix_readings_ts", "ts"),
    )


class SensorWindow(Base):
    __tablename__ = "sensor_windows"

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True, autoincrement=True)
    farm_id: Mapped[str] = mapped_column(sa.String(36))
    device_id: Mapped[str] = mapped_column(sa.String(40))
    sensor: Mapped[str] = mapped_column(sa.String(24))
    window_start: Mapped[datetime] = mapped_column(TS)
    window_end: Mapped[datetime] = mapped_column(TS)
    count: Mapped[int] = mapped_column(sa.Integer)
    sum_value: Mapped[float] = mapped_column(sa.Float)
    sum_sq: Mapped[float] = mapped_column(sa.Float)
    min_value: Mapped[float] = mapped_column(sa.Float)
    max_value: Mapped[float] = mapped_column(sa.Float)
    first_value: Mapped[float] = mapped_column(sa.Float)
    last_value: Mapped[float] = mapped_column(sa.Float)
    first_ts: Mapped[datetime] = mapped_column(TS)
    last_ts: Mapped[datetime] = mapped_column(TS)
    min_ts: Mapped[datetime] = mapped_column(TS)
    max_ts: Mapped[datetime] = mapped_column(TS)
    updated_at: Mapped[datetime] = mapped_column(TS, default=utcnow)

    __table_args__ = (
        sa.UniqueConstraint("device_id", "sensor", "window_start", name="uq_sensor_window"),
        sa.Index("ix_windows_farm_sensor_start", "farm_id", "sensor", "window_start"),
    )


class DirtyWindow(Base):
    __tablename__ = "dirty_windows"

    device_id: Mapped[str] = mapped_column(sa.String(40), primary_key=True)
    window_start: Mapped[datetime] = mapped_column(TS, primary_key=True)
    marked_at: Mapped[datetime] = mapped_column(TS, default=utcnow)


class SensorCoverage(Base):
    __tablename__ = "sensor_coverage"

    farm_id: Mapped[str] = mapped_column(sa.String(36))
    device_id: Mapped[str] = mapped_column(sa.String(40), primary_key=True)
    sensor: Mapped[str] = mapped_column(sa.String(24), primary_key=True)
    bucket_start: Mapped[datetime] = mapped_column(TS, primary_key=True)
    status: Mapped[str] = mapped_column(sa.String(10))
    readings: Mapped[int] = mapped_column(sa.Integer, default=0)
    expected: Mapped[int] = mapped_column(sa.Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(TS, default=utcnow)

    __table_args__ = (sa.Index("ix_coverage_farm_sensor_bucket", "farm_id", "sensor", "bucket_start"),)


class RoverHeartbeat(Base):
    __tablename__ = "rover_heartbeats"

    device_id: Mapped[str] = mapped_column(sa.String(40), primary_key=True)
    bucket_start: Mapped[datetime] = mapped_column(TS, primary_key=True)
    last_seen: Mapped[datetime] = mapped_column(TS, default=utcnow)
    frames: Mapped[int] = mapped_column(sa.Integer, default=0)


class RoverSession(Base):
    __tablename__ = "rover_sessions"

    id: Mapped[str] = mapped_column(sa.String(36), primary_key=True, default=uid)
    farm_id: Mapped[str] = mapped_column(sa.String(36))
    device_id: Mapped[str] = mapped_column(sa.String(40))
    started_at: Mapped[datetime] = mapped_column(TS)
    last_data_at: Mapped[datetime] = mapped_column(TS)
    ended_at: Mapped[datetime | None] = mapped_column(TS, nullable=True)
    status: Mapped[str] = mapped_column(sa.String(6), default="open")  # open|closed
    summary: Mapped[dict] = mapped_column(JSONB, default=dict)
    chunk_id: Mapped[str | None] = mapped_column(sa.String(36), nullable=True)

    __table_args__ = (sa.Index("ix_sessions_device_started", "device_id", "started_at"),)


class KnowledgeChunk(Base):
    __tablename__ = "knowledge_chunks"

    id: Mapped[str] = mapped_column(sa.String(36), primary_key=True, default=uid)
    farm_id: Mapped[str] = mapped_column(sa.String(36))
    source_type: Mapped[str] = mapped_column(sa.String(20))
    source_id: Mapped[str] = mapped_column(sa.String(200))
    chunk_index: Mapped[int] = mapped_column(sa.Integer, default=0)
    title: Mapped[str] = mapped_column(sa.String(300))
    content: Mapped[str] = mapped_column(sa.Text)  # always English
    content_original: Mapped[str | None] = mapped_column(sa.Text, nullable=True)
    lang: Mapped[str] = mapped_column(sa.String(2), default="en")
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM), nullable=True)
    embed_model: Mapped[str] = mapped_column(sa.String(160), default="")
    embed_status: Mapped[str] = mapped_column(sa.String(8), default="pending")  # pending|done|failed
    time_start: Mapped[datetime | None] = mapped_column(TS, nullable=True)
    time_end: Mapped[datetime | None] = mapped_column(TS, nullable=True)
    meta: Mapped[dict] = mapped_column(JSONB, default=dict)
    content_hash: Mapped[str] = mapped_column(sa.String(64))
    tsv: Mapped[str | None] = mapped_column(
        TSVECTOR,
        sa.Computed("to_tsvector('english', coalesce(title, '') || ' ' || content)", persisted=True),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(TS, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(TS, default=utcnow)

    __table_args__ = (
        sa.UniqueConstraint("farm_id", "source_id", "chunk_index", name="uq_chunk_source"),
        sa.Index("ix_chunks_farm_type_time", "farm_id", "source_type", "time_start"),
        sa.Index("ix_chunks_tsv", "tsv", postgresql_using="gin"),
        sa.Index(
            "ix_chunks_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )


class FarmNote(Base):
    __tablename__ = "farm_notes"

    id: Mapped[str] = mapped_column(sa.String(36), primary_key=True, default=uid)
    farm_id: Mapped[str] = mapped_column(sa.String(36))
    user_id: Mapped[str] = mapped_column(sa.String(36))
    text_original: Mapped[str] = mapped_column(sa.Text)
    lang: Mapped[str] = mapped_column(sa.String(2), default="en")
    text_en: Mapped[str] = mapped_column(sa.Text)
    created_at: Mapped[datetime] = mapped_column(TS, default=utcnow)


class Diagnosis(Base):
    __tablename__ = "diagnoses"

    id: Mapped[str] = mapped_column(sa.String(36), primary_key=True, default=uid)
    farm_id: Mapped[str] = mapped_column(sa.String(36))
    user_id: Mapped[str] = mapped_column(sa.String(36))
    image_path: Mapped[str] = mapped_column(sa.String(512))
    sha256: Mapped[str] = mapped_column(sa.String(64))
    source: Mapped[str] = mapped_column(sa.String(6), default="phone")  # phone|rover
    crop_hint: Mapped[str | None] = mapped_column(sa.String(80), nullable=True)
    language: Mapped[str] = mapped_column(sa.String(2), default="en")
    status: Mapped[str] = mapped_column(sa.String(10), default="processing")  # processing|completed|failed
    result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    error: Mapped[str | None] = mapped_column(sa.Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(TS, default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(TS, nullable=True)
    chunk_id: Mapped[str | None] = mapped_column(sa.String(36), nullable=True)
    # request context kept so the background task needs no extra input
    request: Mapped[dict] = mapped_column(JSONB, default=dict)
    idempotency_key: Mapped[str | None] = mapped_column(sa.String(128), nullable=True)

    __table_args__ = (
        sa.Index("ix_diagnoses_farm_created", "farm_id", "created_at"),
        sa.Index(
            "uq_diagnoses_user_farm_idem",
            "user_id",
            "farm_id",
            "idempotency_key",
            unique=True,
            postgresql_where=idempotency_key.isnot(None),
        ),
    )


class ChatSession(Base):
    __tablename__ = "chat_sessions"

    id: Mapped[str] = mapped_column(sa.String(36), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(sa.String(36))
    farm_id: Mapped[str] = mapped_column(sa.String(36))
    title: Mapped[str] = mapped_column(sa.String(200), default="New chat")
    created_at: Mapped[datetime] = mapped_column(TS, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(TS, default=utcnow)

    __table_args__ = (sa.Index("ix_chat_sessions_user", "user_id", "updated_at"),)


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(sa.ForeignKey("chat_sessions.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(sa.String(9))  # user|assistant
    content: Mapped[str] = mapped_column(sa.Text)
    content_en: Mapped[str | None] = mapped_column(sa.Text, nullable=True)
    display: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    meta: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(TS, default=utcnow)

    __table_args__ = (sa.Index("ix_chat_messages_session", "session_id", "id"),)


class CameraCommand(Base):
    __tablename__ = "camera_commands"

    id: Mapped[int] = mapped_column(sa.Integer, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(sa.String(40))
    requested_at: Mapped[datetime] = mapped_column(TS, default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(TS, nullable=True)
    image_path: Mapped[str | None] = mapped_column(sa.String(512), nullable=True)

    __table_args__ = (sa.Index("ix_camera_device_requested", "device_id", "requested_at"),)
