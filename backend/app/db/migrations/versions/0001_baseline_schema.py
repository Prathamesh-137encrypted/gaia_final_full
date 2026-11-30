"""Baseline unified GAIA backend schema (18 tables, 5 agent views, RLS policies).

Revision ID: 0001_baseline_schema
Revises:
Create Date: 2026-11-29
"""

from __future__ import annotations

from pathlib import Path

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision = "0001_baseline_schema"
down_revision = None
branch_labels = None
depends_on = None

DB_DIR = Path(__file__).resolve().parents[2]
TS = sa.DateTime(timezone=True)
EMBEDDING_DIM = 768

APPROVED_VIEWS = (
    "agent_raw_telemetry_v",
    "agent_sensor_windows_v",
    "agent_sensor_coverage_v",
    "agent_rover_sessions_v",
    "agent_knowledge_chunks_v",
)

RLS_TABLES = (
    "sensor_readings",
    "sensor_windows",
    "sensor_coverage",
    "rover_sessions",
    "knowledge_chunks",
)


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    op.create_table(
        "users",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("username", sa.String(length=24), nullable=True),
        sa.Column("phone", sa.String(length=20), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=True),
        sa.Column("language", sa.String(length=2), nullable=False),
        sa.Column("theme", sa.String(length=8), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("activated_at", TS, nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("phone"),
    )
    op.create_index(
        "uq_users_username_lower",
        "users",
        [sa.text("lower(username)")],
        unique=True,
        postgresql_where=sa.text("username IS NOT NULL"),
    )

    op.create_table(
        "otp_requests",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=True),
        sa.Column("phone", sa.String(length=20), nullable=False),
        sa.Column("purpose", sa.String(length=8), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("otp_hash", sa.String(length=64), nullable=True),
        sa.Column("expires_at", TS, nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("sent_at", TS, nullable=True),
        sa.Column("verified_at", TS, nullable=True),
        sa.Column("consumed_at", TS, nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_otp_status_created", "otp_requests", ["status", "created_at"], unique=False)

    op.create_table(
        "farms",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("owner_user_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("state", sa.String(length=80), nullable=True),
        sa.Column("district", sa.String(length=80), nullable=True),
        sa.Column("timezone", sa.String(length=48), nullable=False),
        sa.Column("lat", sa.Float(), nullable=True),
        sa.Column("lon", sa.Float(), nullable=True),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_farms_owner", "farms", ["owner_user_id"], unique=False)

    op.create_table(
        "devices",
        sa.Column("id", sa.String(length=40), nullable=False),
        sa.Column("farm_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.Column("soil_dry_raw", sa.Float(), nullable=False),
        sa.Column("soil_wet_raw", sa.Float(), nullable=False),
        sa.Column("last_seen", TS, nullable=True),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("last_seq", sa.BigInteger(), nullable=True),
        sa.Column("live", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("last_ip", sa.String(length=64), nullable=True),
        sa.Column("last_ip_at", TS, nullable=True),
        sa.ForeignKeyConstraint(["farm_id"], ["farms.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key_hash"),
    )

    op.create_table(
        "device_switches",
        sa.Column("device_id", sa.String(length=40), nullable=False),
        sa.Column("toggle", sa.String(length=16), nullable=False),
        sa.Column("desired", sa.Boolean(), nullable=False),
        sa.Column("desired_at", TS, nullable=True),
        sa.Column("reported", sa.Boolean(), nullable=True),
        sa.Column("reported_at", TS, nullable=True),
        sa.Column("enabled_since", TS, nullable=True),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("device_id", "toggle"),
    )

    op.create_table(
        "sensor_state_events",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("device_id", sa.String(length=40), nullable=False),
        sa.Column("toggle", sa.String(length=16), nullable=False),
        sa.Column("state", sa.String(length=3), nullable=False),
        sa.Column("ts", TS, nullable=False),
        sa.Column("source", sa.String(length=6), nullable=False),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_state_events_device_toggle_ts", "sensor_state_events", ["device_id", "toggle", "ts"], unique=False)

    op.create_table(
        "sensor_readings",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("farm_id", sa.String(length=36), nullable=False),
        sa.Column("device_id", sa.String(length=40), nullable=False),
        sa.Column("sensor", sa.String(length=24), nullable=False),
        sa.Column("ts", TS, nullable=False),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column("received_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("device_id", "sensor", "ts", name="uq_sensor_reading"),
    )
    op.create_index("ix_readings_farm_sensor_ts", "sensor_readings", ["farm_id", "sensor", "ts"], unique=False)
    op.create_index("ix_readings_ts", "sensor_readings", ["ts"], unique=False)

    op.create_table(
        "sensor_windows",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("farm_id", sa.String(length=36), nullable=False),
        sa.Column("device_id", sa.String(length=40), nullable=False),
        sa.Column("sensor", sa.String(length=24), nullable=False),
        sa.Column("window_start", TS, nullable=False),
        sa.Column("window_end", TS, nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("sum_value", sa.Float(), nullable=False),
        sa.Column("sum_sq", sa.Float(), nullable=False),
        sa.Column("min_value", sa.Float(), nullable=False),
        sa.Column("max_value", sa.Float(), nullable=False),
        sa.Column("first_value", sa.Float(), nullable=False),
        sa.Column("last_value", sa.Float(), nullable=False),
        sa.Column("first_ts", TS, nullable=False),
        sa.Column("last_ts", TS, nullable=False),
        sa.Column("min_ts", TS, nullable=False),
        sa.Column("max_ts", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("device_id", "sensor", "window_start", name="uq_sensor_window"),
    )
    op.create_index("ix_windows_farm_sensor_start", "sensor_windows", ["farm_id", "sensor", "window_start"], unique=False)

    op.create_table(
        "dirty_windows",
        sa.Column("device_id", sa.String(length=40), nullable=False),
        sa.Column("window_start", TS, nullable=False),
        sa.Column("marked_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("device_id", "window_start"),
    )

    op.create_table(
        "sensor_coverage",
        sa.Column("farm_id", sa.String(length=36), nullable=False),
        sa.Column("device_id", sa.String(length=40), nullable=False),
        sa.Column("sensor", sa.String(length=24), nullable=False),
        sa.Column("bucket_start", TS, nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("readings", sa.Integer(), nullable=False),
        sa.Column("expected", sa.Integer(), nullable=False),
        sa.Column("updated_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("device_id", "sensor", "bucket_start"),
    )
    op.create_index("ix_coverage_farm_sensor_bucket", "sensor_coverage", ["farm_id", "sensor", "bucket_start"], unique=False)

    op.create_table(
        "rover_heartbeats",
        sa.Column("device_id", sa.String(length=40), nullable=False),
        sa.Column("bucket_start", TS, nullable=False),
        sa.Column("last_seen", TS, nullable=False),
        sa.Column("frames", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("device_id", "bucket_start"),
    )

    op.create_table(
        "rover_sessions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("farm_id", sa.String(length=36), nullable=False),
        sa.Column("device_id", sa.String(length=40), nullable=False),
        sa.Column("started_at", TS, nullable=False),
        sa.Column("last_data_at", TS, nullable=False),
        sa.Column("ended_at", TS, nullable=True),
        sa.Column("status", sa.String(length=6), nullable=False),
        sa.Column("summary", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("chunk_id", sa.String(length=36), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_sessions_device_started", "rover_sessions", ["device_id", "started_at"], unique=False)

    op.create_table(
        "knowledge_chunks",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("farm_id", sa.String(length=36), nullable=False),
        sa.Column("source_type", sa.String(length=20), nullable=False),
        sa.Column("source_id", sa.String(length=200), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_original", sa.Text(), nullable=True),
        sa.Column("lang", sa.String(length=2), nullable=False),
        sa.Column("embedding", Vector(EMBEDDING_DIM), nullable=True),
        sa.Column("embed_model", sa.String(length=160), nullable=False),
        sa.Column("embed_status", sa.String(length=8), nullable=False),
        sa.Column("time_start", TS, nullable=True),
        sa.Column("time_end", TS, nullable=True),
        sa.Column("meta", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "tsv",
            postgresql.TSVECTOR(),
            sa.Computed("to_tsvector('english', coalesce(title, '') || ' ' || content)", persisted=True),
            nullable=True,
        ),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("farm_id", "source_id", "chunk_index", name="uq_chunk_source"),
    )
    op.create_index("ix_chunks_farm_type_time", "knowledge_chunks", ["farm_id", "source_type", "time_start"], unique=False)
    op.create_index("ix_chunks_tsv", "knowledge_chunks", ["tsv"], unique=False, postgresql_using="gin")
    op.create_index(
        "ix_chunks_embedding",
        "knowledge_chunks",
        ["embedding"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )

    op.create_table(
        "farm_notes",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("farm_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("text_original", sa.Text(), nullable=False),
        sa.Column("lang", sa.String(length=2), nullable=False),
        sa.Column("text_en", sa.Text(), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "diagnoses",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("farm_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("image_path", sa.String(length=512), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("source", sa.String(length=6), nullable=False),
        sa.Column("crop_hint", sa.String(length=80), nullable=True),
        sa.Column("language", sa.String(length=2), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("completed_at", TS, nullable=True),
        sa.Column("chunk_id", sa.String(length=36), nullable=True),
        sa.Column("request", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_diagnoses_farm_created", "diagnoses", ["farm_id", "created_at"], unique=False)
    op.create_index(
        "uq_diagnoses_user_farm_idem",
        "diagnoses",
        ["user_id", "farm_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )

    op.create_table(
        "chat_sessions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("farm_id", sa.String(length=36), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_chat_sessions_user", "chat_sessions", ["user_id", "updated_at"], unique=False)

    op.create_table(
        "chat_messages",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("session_id", sa.String(length=36), nullable=False),
        sa.Column("role", sa.String(length=9), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_en", sa.Text(), nullable=True),
        sa.Column("display", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("meta", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["chat_sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_chat_messages_session", "chat_messages", ["session_id", "id"], unique=False)

    op.create_table(
        "camera_commands",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("device_id", sa.String(length=40), nullable=False),
        sa.Column("requested_at", TS, nullable=False),
        sa.Column("completed_at", TS, nullable=True),
        sa.Column("image_path", sa.String(length=512), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_camera_device_requested", "camera_commands", ["device_id", "requested_at"], unique=False)

    for v in APPROVED_VIEWS:
        op.execute(f"DROP VIEW IF EXISTS {v}")
    op.execute((DB_DIR / "views.sql").read_text(encoding="utf-8"))
    op.execute((DB_DIR / "rls.sql").read_text(encoding="utf-8"))
    op.execute(
        """
        DO $do$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'gaia_agent_reader') THEN
            REVOKE ALL ON ALL TABLES IN SCHEMA public FROM gaia_agent_reader;
            GRANT USAGE ON SCHEMA public TO gaia_agent_reader;
            GRANT SELECT ON agent_raw_telemetry_v,
                            agent_sensor_windows_v,
                            agent_sensor_coverage_v,
                            agent_rover_sessions_v,
                            agent_knowledge_chunks_v
              TO gaia_agent_reader;
          END IF;
        END
        $do$;
        """
    )


def downgrade() -> None:
    for v in reversed(APPROVED_VIEWS):
        op.execute(f"DROP VIEW IF EXISTS {v}")
    for tbl in RLS_TABLES:
        op.execute(f"DROP POLICY IF EXISTS p_agent_reader_farm_isolation ON {tbl}")
        op.execute(f"ALTER TABLE {tbl} DISABLE ROW LEVEL SECURITY")

    op.drop_index("ix_camera_device_requested", table_name="camera_commands")
    op.drop_table("camera_commands")

    op.drop_index("ix_chat_messages_session", table_name="chat_messages")
    op.drop_table("chat_messages")

    op.drop_index("ix_chat_sessions_user", table_name="chat_sessions")
    op.drop_table("chat_sessions")

    op.drop_index("uq_diagnoses_user_farm_idem", table_name="diagnoses")
    op.drop_index("ix_diagnoses_farm_created", table_name="diagnoses")
    op.drop_table("diagnoses")

    op.drop_table("farm_notes")

    op.drop_index("ix_chunks_embedding", table_name="knowledge_chunks")
    op.drop_index("ix_chunks_tsv", table_name="knowledge_chunks")
    op.drop_index("ix_chunks_farm_type_time", table_name="knowledge_chunks")
    op.drop_table("knowledge_chunks")

    op.drop_index("ix_sessions_device_started", table_name="rover_sessions")
    op.drop_table("rover_sessions")

    op.drop_table("rover_heartbeats")

    op.drop_index("ix_coverage_farm_sensor_bucket", table_name="sensor_coverage")
    op.drop_table("sensor_coverage")

    op.drop_table("dirty_windows")

    op.drop_index("ix_windows_farm_sensor_start", table_name="sensor_windows")
    op.drop_table("sensor_windows")

    op.drop_index("ix_readings_ts", table_name="sensor_readings")
    op.drop_index("ix_readings_farm_sensor_ts", table_name="sensor_readings")
    op.drop_table("sensor_readings")

    op.drop_index("ix_state_events_device_toggle_ts", table_name="sensor_state_events")
    op.drop_table("sensor_state_events")

    op.drop_table("device_switches")
    op.drop_table("devices")

    op.drop_index("ix_farms_owner", table_name="farms")
    op.drop_table("farms")

    op.drop_index("ix_otp_status_created", table_name="otp_requests")
    op.drop_table("otp_requests")

    op.drop_index("uq_users_username_lower", table_name="users")
    op.drop_table("users")
