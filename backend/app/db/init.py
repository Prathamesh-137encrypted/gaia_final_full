"""Idempotent database initialisation (no Alembic): extensions, tables, indexes, views, reader role."""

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
)


def _quote_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def init_database(engine: sa.Engine, reader_password: str | None = None) -> None:
    s = get_settings()
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS vector")
        conn.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        # idempotent column upgrades for databases created by an earlier version of the schema
        for stmt in UPGRADES:
            conn.exec_driver_sql(stmt)
    with engine.begin() as conn:
        # drop/create so a changed view definition is always applied
        for v in (
            "agent_raw_telemetry_v", "agent_sensor_windows_v", "agent_sensor_coverage_v",
            "agent_rover_sessions_v", "agent_knowledge_chunks_v",
        ):
            conn.exec_driver_sql(f"DROP VIEW IF EXISTS {v}")
        conn.exec_driver_sql((HERE / "views.sql").read_text(encoding="utf-8"))

        pw = reader_password or s.agent_reader_password
        if not pw:
            if s.is_prod:
                raise RuntimeError("AGENT_READER_PASSWORD is required in prod")
            pw = DEV_READER_PASSWORD
        sql = (SCRIPTS / "provision_agent_reader.sql").read_text(encoding="utf-8")
        conn.exec_driver_sql(sql.replace("{{READER_PASSWORD}}", _quote_literal(pw)))
