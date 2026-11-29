"""Engine / session factory. Sync SQLAlchemy 2 + psycopg3."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from ..config import get_settings

_engine: sa.Engine | None = None
_factory: sessionmaker[Session] | None = None


def get_engine() -> sa.Engine:
    global _engine, _factory
    if _engine is None:
        s = get_settings()
        _engine = sa.create_engine(s.database_url, pool_size=10, max_overflow=10, pool_pre_ping=True, future=True)
        _factory = sessionmaker(bind=_engine, expire_on_commit=False, autoflush=False)
    return _engine


def dispose_engine() -> None:
    global _engine, _factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _factory = None


def SessionLocal() -> Session:
    get_engine()
    assert _factory is not None
    return _factory()


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
