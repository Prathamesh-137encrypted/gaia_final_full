"""Idempotent database initialisation (extensions, tables, indexes, views, RLS, reader role)."""

from __future__ import annotations

from pathlib import Path

import sqlalchemy as sa

from ..config import get_settings
from .models import Base

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent.parent / "scripts"

DEV_READER_PASSWORD = "gaia_reader_dev"

UPGRADES = (
    "ALTER TABLE devices ADD COLUMN IF NOT EXISTS last_ip VARCHAR(64)",
    "ALTER TABLE devices ADD COLUMN IF NOT EXISTS last_ip_at TIMESTAMPTZ",
    "ALTER TABLE diagnoses ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(128)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_diagnoses_user_farm_idem ON diagnoses (user_id, farm_id, idempotency_key) WHERE idempotency_key IS NOT NULL",
)

APPROVED_VIEWS = (
    "agent_raw_telemetry_v",
    "agent_sensor_windows_v",
    "agent_sensor_coverage_v",
    "agent_rover_sessions_v",
    "agent_knowledge_chunks_v",
)


def _quote_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def apply_views_and_rls(conn: sa.Connection) -> None:
    """Apply the 5 agent-facing views and table RLS policies."""
    for v in APPROVED_VIEWS:
        conn.exec_driver_sql(f"DROP VIEW IF EXISTS {v}")
    conn.exec_driver_sql((HERE / "views.sql").read_text(encoding="utf-8"))
    conn.exec_driver_sql((HERE / "rls.sql").read_text(encoding="utf-8"))


def provision_reader(conn: sa.Connection, reader_password: str | None = None) -> None:
    """Provision or update the least-privilege `gaia_agent_reader` PostgreSQL role."""
    s = get_settings()
    pw = reader_password or s.agent_reader_password
    if not pw:
        if s.is_prod:
            raise RuntimeError("AGENT_READER_PASSWORD is required in prod")
        pw = DEV_READER_PASSWORD
    sql = (SCRIPTS / "provision_agent_reader.sql").read_text(encoding="utf-8")
    conn.exec_driver_sql(sql.replace("{{READER_PASSWORD}}", _quote_literal(pw)))


def init_database(engine: sa.Engine, reader_password: str | None = None) -> None:
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS vector")
        conn.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        # idempotent column/index upgrades for databases created by an earlier version of the schema
        for stmt in UPGRADES:
            conn.exec_driver_sql(stmt)
    with engine.begin() as conn:
        apply_views_and_rls(conn)
        provision_reader(conn, reader_password)
