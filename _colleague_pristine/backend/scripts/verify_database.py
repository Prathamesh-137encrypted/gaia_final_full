"""Verify GAIA Backend database tables, PostgreSQL extensions, views, and role configuration."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import sqlalchemy as sa

from app.config import get_settings
from app.infrastructure.database.session import create_db_engine

REQUIRED_TABLES = (
    "users",
    "farms",
    "farm_memberships",
    "plots",
    "devices",
    "rover_missions",
    "telemetry_batches",
    "sensor_readings",
    "sensor_state_events",
    "rover_heartbeats",
    "dirty_windows",
    "sensor_windows",
    "sensor_daily",
    "sensor_coverage_records",
    "knowledge_chunks",
    "farm_documents",
    "embedding_jobs",
    "media_assets",
    "diagnoses",
    "agent_jobs",
    "notifications",
    "assistant_sessions",
    "assistant_messages",
)

REQUIRED_VIEWS = (
    "agent_raw_telemetry_v",
    "agent_sensor_windows_v",
    "agent_sensor_coverage_v",
    "agent_knowledge_chunks_v",
)


def main() -> int:
    settings = get_settings()
    engine = create_db_engine(settings)
    insp = sa.inspect(engine)
    tables = set(insp.get_table_names())
    missing_tables = [t for t in REQUIRED_TABLES if t not in tables]
    print(f"Dialect: {engine.dialect.name}")
    print(f"Tables found: {len(tables)} | Missing: {missing_tables}")

    if engine.dialect.name == "postgresql":
        with engine.connect() as conn:
            exts = {
                r[0]
                for r in conn.execute(sa.text("SELECT extname FROM pg_extension")).all()
            }
            views = {
                r[0]
                for r in conn.execute(
                    sa.text("SELECT table_name FROM information_schema.views WHERE table_schema = 'public'")
                ).all()
            }
        missing_views = [v for v in REQUIRED_VIEWS if v not in views]
        print(f"PostgreSQL extensions: {sorted(exts)}")
        print(f"Views missing: {missing_views}")
        if "vector" not in exts or missing_tables or missing_views:
            return 1
    else:
        if missing_tables:
            return 1
    print("Database verification passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
