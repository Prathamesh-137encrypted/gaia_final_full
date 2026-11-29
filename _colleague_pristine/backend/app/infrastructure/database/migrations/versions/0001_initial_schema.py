"""Initial GAIA Backend PostgreSQL + pgvector schema, read views, and RLS policies.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-11-28
"""

from __future__ import annotations

import os

import sqlalchemy as sa
from alembic import op

from app.infrastructure.database.base import EmbeddingType, JSONType, UTCDateTime
from app.infrastructure.database.views import (
    ALL_AGENT_VIEW_STATEMENTS,
    DROP_AGENT_VIEWS_SQL,
    TENANT_RLS_POLICIES_SQL,
)

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def _configured_embedding_dim() -> int | None:
    raw = os.getenv("GAIA_EMBEDDING_DIMENSIONS", "").strip()
    if not raw:
        return None
    dim = int(raw)
    return dim if dim > 0 else None


def upgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    emb_dim = _configured_embedding_dim()

    if is_pg:
        op.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector"))
        op.execute(sa.text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))

    op.create_table(
        "users",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("external_subject", sa.String(128), nullable=True, unique=True),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("display_name", sa.String(160), nullable=False),
        sa.Column("preferred_language", sa.String(8), nullable=False, server_default="en"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
    )

    op.create_table(
        "farms",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("region", sa.String(160), nullable=False, server_default="Maharashtra, India"),
        sa.Column("latitude", sa.Float(), nullable=True),
        sa.Column("longitude", sa.Float(), nullable=True),
        sa.Column("timezone", sa.String(64), nullable=False, server_default="Asia/Kolkata"),
        sa.Column("metadata", JSONType, nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
    )

    op.create_table(
        "farm_memberships",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.String(64), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("farm_id", sa.String(64), sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(32), nullable=False, server_default="farm_owner"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.UniqueConstraint("user_id", "farm_id", name="uq_farm_membership_user_farm"),
    )
    op.create_index("ix_farm_memberships_farm_user", "farm_memberships", ["farm_id", "user_id"])

    op.create_table(
        "plots",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("farm_id", sa.String(64), sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("crop_name", sa.String(120), nullable=True),
        sa.Column("area_ha", sa.Float(), nullable=True),
        sa.Column("latitude", sa.Float(), nullable=True),
        sa.Column("longitude", sa.Float(), nullable=True),
        sa.Column("metadata", JSONType, nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
    )
    op.create_index("ix_plots_farm", "plots", ["farm_id"])

    op.create_table(
        "devices",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("farm_id", sa.String(64), sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("default_plot_id", sa.String(64), sa.ForeignKey("plots.id", ondelete="SET NULL"), nullable=True),
        sa.Column("external_device_id", sa.String(64), nullable=False, unique=True),
        sa.Column("device_type", sa.String(32), nullable=False, server_default="rover"),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("credential_hash", sa.String(256), nullable=True),
        sa.Column("credential_prefix", sa.String(24), nullable=True),
        sa.Column("firmware_version", sa.String(64), nullable=True),
        sa.Column("battery_pct", sa.Float(), nullable=True),
        sa.Column("battery_v", sa.Float(), nullable=True),
        sa.Column("current_state", JSONType, nullable=False),
        sa.Column("last_seen_at", UTCDateTime(), nullable=True),
        sa.Column("metadata", JSONType, nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
    )
    op.create_index("ix_devices_farm", "devices", ["farm_id"])
    op.create_index("ix_devices_external_id", "devices", ["external_device_id"])

    op.create_table(
        "rover_missions",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("farm_id", sa.String(64), sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plot_id", sa.String(64), sa.ForeignKey("plots.id", ondelete="SET NULL"), nullable=True),
        sa.Column("device_id", sa.String(64), sa.ForeignKey("devices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("started_at", UTCDateTime(), nullable=False),
        sa.Column("ended_at", UTCDateTime(), nullable=True),
        sa.Column("metadata", JSONType, nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
    )
    op.create_index("ix_rover_missions_farm_device", "rover_missions", ["farm_id", "device_id"])

    op.create_table(
        "telemetry_batches",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("farm_id", sa.String(64), sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("device_id", sa.String(64), sa.ForeignKey("devices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("batch_id", sa.String(128), nullable=False),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("reading_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("accepted_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rejected_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("duplicate_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("received_at", UTCDateTime(), nullable=False),
        sa.UniqueConstraint("device_id", "batch_id", name="uq_telemetry_batch_device_batch"),
    )
    op.create_index("ix_telemetry_batches_farm_received", "telemetry_batches", ["farm_id", "received_at"])

    pk_type = sa.BigInteger().with_variant(sa.Integer(), "sqlite")

    op.create_table(
        "sensor_readings",
        sa.Column("id", pk_type, primary_key=True, autoincrement=True),
        sa.Column("farm_id", sa.String(64), sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plot_id", sa.String(64), sa.ForeignKey("plots.id", ondelete="SET NULL"), nullable=True),
        sa.Column("device_id", sa.String(64), sa.ForeignKey("devices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("mission_id", sa.String(64), sa.ForeignKey("rover_missions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("sensor_name", sa.String(48), nullable=False),
        sa.Column("value", sa.Float(), nullable=True),
        sa.Column("unit", sa.String(24), nullable=False, server_default=""),
        sa.Column("quality_status", sa.String(24), nullable=False, server_default="ok"),
        sa.Column("recorded_at", UTCDateTime(), nullable=False),
        sa.Column("received_at", UTCDateTime(), nullable=False),
        sa.Column("calibration_version", sa.String(64), nullable=True),
        sa.Column("metadata", JSONType, nullable=False),
        sa.UniqueConstraint("device_id", "sensor_name", "recorded_at", name="uq_sensor_reading"),
    )
    op.create_index("ix_sensor_readings_farm_sensor_ts", "sensor_readings", ["farm_id", "sensor_name", "recorded_at"])
    op.create_index("ix_sensor_readings_farm_plot_ts", "sensor_readings", ["farm_id", "plot_id", "recorded_at"])
    op.create_index("ix_sensor_readings_device_ts", "sensor_readings", ["device_id", "recorded_at"])

    op.create_table(
        "sensor_state_events",
        sa.Column("id", pk_type, primary_key=True, autoincrement=True),
        sa.Column("farm_id", sa.String(64), sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plot_id", sa.String(64), sa.ForeignKey("plots.id", ondelete="SET NULL"), nullable=True),
        sa.Column("device_id", sa.String(64), sa.ForeignKey("devices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("toggle", sa.String(48), nullable=False),
        sa.Column("state", sa.String(24), nullable=False),
        sa.Column("recorded_at", UTCDateTime(), nullable=False),
        sa.Column("received_at", UTCDateTime(), nullable=False),
        sa.Column("metadata", JSONType, nullable=False),
        sa.UniqueConstraint("device_id", "toggle", "recorded_at", name="uq_sensor_state_event"),
    )
    op.create_index("ix_sensor_state_device_toggle_ts", "sensor_state_events", ["device_id", "toggle", "recorded_at"])

    op.create_table(
        "rover_heartbeats",
        sa.Column("device_id", sa.String(64), sa.ForeignKey("devices.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("bucket_start", UTCDateTime(), primary_key=True),
        sa.Column("farm_id", sa.String(64), sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plot_id", sa.String(64), sa.ForeignKey("plots.id", ondelete="SET NULL"), nullable=True),
        sa.Column("last_seen", UTCDateTime(), nullable=False),
        sa.Column("connection_status", sa.String(24), nullable=False, server_default="online"),
        sa.Column("uptime_ms", sa.BigInteger(), nullable=True),
        sa.Column("battery_pct", sa.Float(), nullable=True),
        sa.Column("battery_v", sa.Float(), nullable=True),
        sa.Column("firmware_version", sa.String(64), nullable=True),
        sa.Column("rover_state", JSONType, nullable=False),
    )
    op.create_index("ix_rover_heartbeats_farm_seen", "rover_heartbeats", ["farm_id", "last_seen"])

    op.create_table(
        "dirty_windows",
        sa.Column("device_id", sa.String(64), sa.ForeignKey("devices.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("window_start", UTCDateTime(), primary_key=True),
        sa.Column("farm_id", sa.String(64), sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("marked_at", UTCDateTime(), nullable=False),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
    )

    op.create_table(
        "sensor_windows",
        sa.Column("id", pk_type, primary_key=True, autoincrement=True),
        sa.Column("farm_id", sa.String(64), sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plot_id", sa.String(64), sa.ForeignKey("plots.id", ondelete="SET NULL"), nullable=True),
        sa.Column("plot_scope_key", sa.String(64), nullable=False, server_default=""),
        sa.Column("device_id", sa.String(64), sa.ForeignKey("devices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sensor_name", sa.String(48), nullable=False),
        sa.Column("unit", sa.String(24), nullable=False, server_default=""),
        sa.Column("window_start", UTCDateTime(), nullable=False),
        sa.Column("window_end", UTCDateTime(), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("min_value", sa.Float(), nullable=True),
        sa.Column("max_value", sa.Float(), nullable=True),
        sa.Column("avg_value", sa.Float(), nullable=True),
        sa.Column("std_value", sa.Float(), nullable=True),
        sa.Column("first_value", sa.Float(), nullable=True),
        sa.Column("last_value", sa.Float(), nullable=True),
        sa.Column("first_ts", UTCDateTime(), nullable=True),
        sa.Column("last_ts", UTCDateTime(), nullable=True),
        sa.Column("min_ts", UTCDateTime(), nullable=True),
        sa.Column("max_ts", UTCDateTime(), nullable=True),
        sa.Column("quality_status", sa.String(24), nullable=False, server_default="ok"),
        sa.Column("coverage_metadata", JSONType, nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.UniqueConstraint("device_id", "sensor_name", "window_start", "plot_scope_key", name="uq_sensor_window_scope"),
    )
    op.create_index("ix_sensor_windows_farm_sensor_start", "sensor_windows", ["farm_id", "sensor_name", "window_start"])
    op.create_index("ix_sensor_windows_farm_plot_start", "sensor_windows", ["farm_id", "plot_id", "window_start"])

    op.create_table(
        "sensor_daily",
        sa.Column("id", pk_type, primary_key=True, autoincrement=True),
        sa.Column("farm_id", sa.String(64), sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plot_id", sa.String(64), sa.ForeignKey("plots.id", ondelete="SET NULL"), nullable=True),
        sa.Column("plot_scope_key", sa.String(64), nullable=False, server_default=""),
        sa.Column("device_id", sa.String(64), sa.ForeignKey("devices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sensor_name", sa.String(48), nullable=False),
        sa.Column("unit", sa.String(24), nullable=False, server_default=""),
        sa.Column("summary_date", sa.Date(), nullable=False),
        sa.Column("window_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reading_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("min_value", sa.Float(), nullable=True),
        sa.Column("max_value", sa.Float(), nullable=True),
        sa.Column("avg_value", sa.Float(), nullable=True),
        sa.Column("min_ts", UTCDateTime(), nullable=True),
        sa.Column("max_ts", UTCDateTime(), nullable=True),
        sa.Column("quality_status", sa.String(24), nullable=False, server_default="ok"),
        sa.Column("day_part_stats", JSONType, nullable=False),
        sa.Column("coverage_metadata", JSONType, nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.UniqueConstraint("device_id", "sensor_name", "summary_date", "plot_scope_key", name="uq_sensor_daily_scope"),
    )
    op.create_index("ix_sensor_daily_farm_date", "sensor_daily", ["farm_id", "summary_date"])

    op.create_table(
        "sensor_coverage_records",
        sa.Column("id", pk_type, primary_key=True, autoincrement=True),
        sa.Column("farm_id", sa.String(64), sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plot_id", sa.String(64), sa.ForeignKey("plots.id", ondelete="SET NULL"), nullable=True),
        sa.Column("plot_scope_key", sa.String(64), nullable=False, server_default=""),
        sa.Column("device_id", sa.String(64), sa.ForeignKey("devices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sensor_name", sa.String(48), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="no_reading"),
        sa.Column("raw_status", sa.String(24), nullable=False, server_default="unknown"),
        sa.Column("last_seen_at", UTCDateTime(), nullable=True),
        sa.Column("completeness_pct", sa.Float(), nullable=True),
        sa.Column("missing_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("disabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("disabled_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("offline_windows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("window_time", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.UniqueConstraint("device_id", "sensor_name", "plot_scope_key", name="uq_sensor_coverage_scope"),
    )
    op.create_index("ix_sensor_coverage_farm_plot", "sensor_coverage_records", ["farm_id", "plot_id"])

    op.create_table(
        "knowledge_chunks",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("farm_id", sa.String(64), sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plot_id", sa.String(64), sa.ForeignKey("plots.id", ondelete="SET NULL"), nullable=True),
        sa.Column("source_type", sa.String(32), nullable=False),
        sa.Column("source_id", sa.String(160), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("embedding", EmbeddingType(emb_dim), nullable=True),
        sa.Column("embedding_model", sa.String(160), nullable=True),
        sa.Column("embedding_version", sa.String(64), nullable=True),
        sa.Column("embedding_dimensions", sa.Integer(), nullable=True),
        sa.Column("embedding_status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("language", sa.String(8), nullable=False, server_default="en"),
        sa.Column("metadata", JSONType, nullable=False),
        sa.Column("time_start", UTCDateTime(), nullable=True),
        sa.Column("time_end", UTCDateTime(), nullable=True),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
    )
    op.create_index("ix_knowledge_farm_source", "knowledge_chunks", ["farm_id", "source_type", "source_id"])
    op.create_index("ix_knowledge_farm_time", "knowledge_chunks", ["farm_id", "time_start", "time_end"])
    op.create_index("ix_knowledge_embedding_status", "knowledge_chunks", ["embedding_status"])

    op.create_table(
        "farm_documents",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("farm_id", sa.String(64), sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plot_id", sa.String(64), sa.ForeignKey("plots.id", ondelete="SET NULL"), nullable=True),
        sa.Column("user_id", sa.String(64), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("filename", sa.String(300), nullable=True),
        sa.Column("language", sa.String(8), nullable=False, server_default="en"),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("chunk_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
    )
    op.create_index("ix_farm_documents_farm", "farm_documents", ["farm_id", "created_at"])

    op.create_table(
        "embedding_jobs",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("farm_id", sa.String(64), sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("chunk_id", sa.String(64), sa.ForeignKey("knowledge_chunks.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("locked_by", sa.String(64), nullable=True),
        sa.Column("locked_at", UTCDateTime(), nullable=True),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
    )
    op.create_index("ix_embedding_jobs_status", "embedding_jobs", ["status", "created_at"])

    op.create_table(
        "media_assets",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("farm_id", sa.String(64), sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plot_id", sa.String(64), sa.ForeignKey("plots.id", ondelete="SET NULL"), nullable=True),
        sa.Column("device_id", sa.String(64), sa.ForeignKey("devices.id", ondelete="SET NULL"), nullable=True),
        sa.Column("mission_id", sa.String(64), sa.ForeignKey("rover_missions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("uploaded_by_user_id", sa.String(64), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("media_type", sa.String(16), nullable=False),
        sa.Column("mime_type", sa.String(64), nullable=False),
        sa.Column("original_filename", sa.String(255), nullable=True),
        sa.Column("storage_provider", sa.String(32), nullable=False, server_default="local"),
        sa.Column("storage_key", sa.String(512), nullable=False, unique=True),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("captured_at", UTCDateTime(), nullable=True),
        sa.Column("processing_status", sa.String(24), nullable=False, server_default="stored"),
        sa.Column("metadata", JSONType, nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
    )
    op.create_index("ix_media_assets_farm_created", "media_assets", ["farm_id", "created_at"])
    op.create_index("ix_media_assets_sha256", "media_assets", ["sha256"])

    op.create_table(
        "diagnoses",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.String(64), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("farm_id", sa.String(64), sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plot_id", sa.String(64), sa.ForeignKey("plots.id", ondelete="SET NULL"), nullable=True),
        sa.Column("session_id", sa.String(128), nullable=True),
        sa.Column("device_id", sa.String(64), sa.ForeignKey("devices.id", ondelete="SET NULL"), nullable=True),
        sa.Column("media_id", sa.String(64), sa.ForeignKey("media_assets.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("agent_request_id", sa.String(128), nullable=False, unique=True),
        sa.Column("idempotency_key", sa.String(128), nullable=True),
        sa.Column("language", sa.String(8), nullable=False, server_default="en"),
        sa.Column("crop_hint", sa.String(128), nullable=True),
        sa.Column("user_question", sa.Text(), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="queued"),
        sa.Column("stage", sa.String(32), nullable=False, server_default="queued"),
        sa.Column("hybrid_mode", sa.String(32), nullable=True),
        sa.Column("classifier_available", sa.Boolean(), nullable=True),
        sa.Column("canonical_diagnosis", JSONType, nullable=True),
        sa.Column("overview", JSONType, nullable=True),
        sa.Column("detailed_response", JSONType, nullable=True),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("knowledge_chunk_ids", JSONType, nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.UniqueConstraint("user_id", "farm_id", "idempotency_key", name="uq_diagnoses_idempotency"),
    )
    op.create_index("ix_diagnoses_farm_created", "diagnoses", ["farm_id", "created_at"])
    op.create_index("ix_diagnoses_user_created", "diagnoses", ["user_id", "created_at"])

    op.create_table(
        "agent_jobs",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("diagnosis_id", sa.String(64), sa.ForeignKey("diagnoses.id", ondelete="CASCADE"), nullable=True),
        sa.Column("media_id", sa.String(64), sa.ForeignKey("media_assets.id", ondelete="CASCADE"), nullable=True),
        sa.Column("farm_id", sa.String(64), sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(64), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("job_type", sa.String(32), nullable=False, server_default="agent_b_diagnose"),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("payload", JSONType, nullable=False),
        sa.Column("locked_by", sa.String(64), nullable=True),
        sa.Column("locked_at", UTCDateTime(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
    )
    op.create_index("ix_agent_jobs_status_type", "agent_jobs", ["status", "job_type", "created_at"])

    op.create_table(
        "notifications",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.String(64), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("farm_id", sa.String(64), sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("diagnosis_id", sa.String(64), sa.ForeignKey("diagnoses.id", ondelete="SET NULL"), nullable=True),
        sa.Column("channel", sa.String(32), nullable=False, server_default="in_app"),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("metadata", JSONType, nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("sent_at", UTCDateTime(), nullable=True),
    )
    op.create_index("ix_notifications_user_status", "notifications", ["user_id", "status", "created_at"])

    if is_pg:
        # Full-text search GIN index using 'simple' (language-neutral whitespace tokenization)
        # plus optional trigram GIN index for multilingual scripts (mr, hi, ta, kn, en).
        op.execute(
            sa.text(
                "CREATE INDEX IF NOT EXISTS ix_knowledge_fts_simple ON knowledge_chunks "
                "USING gin (to_tsvector('simple', coalesce(title, '') || ' ' || content))"
            )
        )
        op.execute(
            sa.text(
                "CREATE INDEX IF NOT EXISTS ix_knowledge_fts_english ON knowledge_chunks "
                "USING gin (to_tsvector('english', coalesce(title, '') || ' ' || content))"
            )
        )
        op.execute(
            sa.text(
                "CREATE INDEX IF NOT EXISTS ix_knowledge_content_trgm ON knowledge_chunks "
                "USING gin ((coalesce(title, '') || ' ' || content) gin_trgm_ops)"
            )
        )
        if emb_dim is not None:
            op.execute(
                sa.text(
                    "CREATE INDEX IF NOT EXISTS ix_knowledge_embedding_hnsw ON knowledge_chunks "
                    "USING hnsw (embedding vector_cosine_ops)"
                )
            )
        for view_sql in ALL_AGENT_VIEW_STATEMENTS:
            op.execute(sa.text(view_sql))
        op.execute(sa.text(TENANT_RLS_POLICIES_SQL))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(sa.text(DROP_AGENT_VIEWS_SQL))

    for table in (
        "notifications",
        "agent_jobs",
        "diagnoses",
        "media_assets",
        "embedding_jobs",
        "farm_documents",
        "knowledge_chunks",
        "sensor_coverage_records",
        "sensor_daily",
        "sensor_windows",
        "dirty_windows",
        "rover_heartbeats",
        "sensor_state_events",
        "sensor_readings",
        "telemetry_batches",
        "rover_missions",
        "devices",
        "plots",
        "farm_memberships",
        "farms",
        "users",
    ):
        op.drop_table(table)
