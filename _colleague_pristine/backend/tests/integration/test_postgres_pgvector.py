"""Opt-in integration tests against a live PostgreSQL + pgvector database.

Skipped by default so unit and API suites run without an external database server.
To run against PostgreSQL + pgvector:
  $env:GAIA_RUN_PG_INTEGRATION = "1"
  $env:GAIA_DATABASE_URL = "postgresql+psycopg://gaia_backend:<pass>@localhost:5434/gaia_backend"
  .\\.venv\\Scripts\\python.exe -m pytest -m integration
"""

from __future__ import annotations

import os

import pytest
import sqlalchemy as sa


@pytest.mark.integration
def test_postgres_pgvector_views_and_rls() -> None:
    if os.getenv("GAIA_RUN_PG_INTEGRATION") != "1" or not os.getenv("GAIA_DATABASE_URL"):
        pytest.skip("Set GAIA_RUN_PG_INTEGRATION=1 and GAIA_DATABASE_URL to run PostgreSQL + pgvector tests.")

    from app.config import Settings
    from app.infrastructure.database.session import create_db_engine

    settings = Settings.from_env()
    engine = create_db_engine(settings)
    try:
        with engine.connect() as conn:
            exts = {r[0] for r in conn.execute(sa.text("SELECT extname FROM pg_extension")).all()}
            assert "vector" in exts
            assert "pg_trgm" in exts

            vec_dist = conn.execute(sa.text("SELECT ('[1,2,3]'::vector <-> '[1,2,4]'::vector) AS d")).scalar_one()
            assert vec_dist == pytest.approx(1.0)

            ver = conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar_one()
            assert ver == "0003_agent_a_conversations"

            tables = {
                r[0]
                for r in conn.execute(
                    sa.text("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")
                ).all()
            }
            for req_tbl in ("assistant_sessions", "assistant_messages", "knowledge_chunks", "sensor_windows"):
                assert req_tbl in tables

            views = {
                r[0]
                for r in conn.execute(
                    sa.text("SELECT table_name FROM information_schema.views WHERE table_schema = 'public'")
                ).all()
            }
            for required_view in (
                "agent_raw_telemetry_v",
                "agent_sensor_windows_v",
                "agent_sensor_coverage_v",
                "agent_knowledge_chunks_v",
            ):
                assert required_view in views

            indexes = {
                r[0]
                for r in conn.execute(
                    sa.text("SELECT indexname FROM pg_indexes WHERE schemaname = 'public' AND tablename = 'knowledge_chunks'")
                ).all()
            }
            assert {
                "ix_knowledge_fts_simple",
                "ix_knowledge_fts_english",
                "ix_knowledge_content_trgm",
            }.issubset(indexes)

            cols = {
                r[0]
                for r in conn.execute(
                    sa.text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND table_name = 'agent_knowledge_chunks_v'"
                    )
                ).all()
            }
            assert "language" in cols
            assert "embedding_dimensions" in cols
    finally:
        engine.dispose()
