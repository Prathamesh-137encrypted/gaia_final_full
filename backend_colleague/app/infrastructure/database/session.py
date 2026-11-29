"""SQLAlchemy engine and session management.

Schema DDL in production is owned exclusively by Alembic migrations.
Automatic table creation is restricted to ephemeral test databases.
"""

from __future__ import annotations

import logging

import sqlalchemy as sa
from sqlalchemy import event
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.infrastructure.database import models  # noqa: F401
from app.infrastructure.database.base import Base

log = logging.getLogger(__name__)


def normalize_database_url(raw_url: str) -> str:
    """Normalize PostgreSQL scheme to psycopg v3 driver while preserving SQLite URLs."""
    url = raw_url.strip()
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def create_db_engine(settings: Settings, *, database_url_override: str | None = None) -> sa.Engine:
    """Create SQLAlchemy Engine from explicit configuration (no implicit DB fallback)."""
    raw_url = database_url_override or settings.database_url
    if not raw_url:
        raise RuntimeError(
            "GAIA_DATABASE_URL is not configured. Set GAIA_DATABASE_URL to a PostgreSQL "
            "connection string (or pass an explicit test database URL)."
        )
    url = normalize_database_url(raw_url)
    if url.startswith("sqlite"):
        engine = sa.create_engine(url, connect_args={"check_same_thread": False})

        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_conn, _connection_record) -> None:
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.close()

        return engine

    return sa.create_engine(
        url,
        future=True,
        pool_pre_ping=True,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
    )


def make_session_factory(engine: sa.Engine) -> sessionmaker[Session]:
    """Create a thread-safe SQLAlchemy sessionmaker."""
    return sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)


def create_test_schema(engine: sa.Engine) -> None:
    """Create schema on ephemeral SQLite test engines ONLY (never used in production)."""
    if engine.dialect.name != "sqlite":
        raise RuntimeError(
            "Automatic create_all is forbidden outside SQLite unit tests; run Alembic migrations."
        )
    Base.metadata.create_all(engine)
