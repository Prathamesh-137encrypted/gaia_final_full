"""Test setup: REAL Postgres test database (default: gaia_test on the dev cluster), fake agents server."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

TEST_DB_URL = os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://postgres@127.0.0.1:54329/gaia_test")
_DATA = tempfile.mkdtemp(prefix="gaia_test_data_")
os.environ.update({
    "DATABASE_URL": TEST_DB_URL, "GAIA_ENV": "test", "EMBEDDING_PROVIDER": "fake", "ADMIN_USERNAME": "admin",
    "ADMIN_PASSWORD": "admin-pass", "ADMIN_PASSWORD_HASH": "", "JWT_SECRET": "test-secret-0123456789-0123456789-abcdef",
    "AGENTS_SERVICE_KEY": "test-service-key", "DATA_DIR": _DATA, "DEVICE_REQUIRE_KEY": "true",
    "SCHEDULER_ENABLED": "false", "AGENT_READER_PASSWORD": "reader-test-pw",
})

import pytest  # noqa: E402
import sqlalchemy as sa  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.config import reset_settings  # noqa: E402

reset_settings()

from app import scheduler, tts  # noqa: E402
from app.api import device as device_api  # noqa: E402
from app.core.ratelimit import limiter  # noqa: E402
from app.db.init import init_database  # noqa: E402
from app.db.models import Base  # noqa: E402
from app.db.session import dispose_engine, get_engine  # noqa: E402
from app.gateway.agents import get_agents_client  # noqa: E402
from app.knowledge import embeddings  # noqa: E402
from app.main import app  # noqa: E402

from .helpers import FakeAgents  # noqa: E402


def _ensure_database() -> None:
    url = sa.make_url(TEST_DB_URL)
    admin = sa.create_engine(url.set(database="template1"), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        exists = c.execute(sa.text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": url.database}).first()
        if not exists:
            c.execute(sa.text(f'CREATE DATABASE "{url.database}"'))
    admin.dispose()


@pytest.fixture(scope="session", autouse=True)
def _database():
    _ensure_database()
    dispose_engine()
    init_database(get_engine(), "reader-test-pw")
    yield
    dispose_engine()


@pytest.fixture(autouse=True)
def _clean(_database):
    tables = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    with get_engine().begin() as conn:
        conn.execute(sa.text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    limiter.clear()
    embeddings.reset_embedder()
    tts.reset_tts()
    device_api._latest_low.clear()
    shutil.rmtree(Path(_DATA) / "captures", ignore_errors=True)  # device ids restart at rover-01 for every test
    scheduler._state.update({"running": False, "last_run": None, "last_error": None, "last_prune": None})
    yield


@pytest.fixture
def db():
    from app.db.session import SessionLocal
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


@pytest.fixture
def agents():
    fake = FakeAgents()
    app.dependency_overrides[get_agents_client] = lambda: fake.client()
    yield fake
    app.dependency_overrides.pop(get_agents_client, None)


@pytest.fixture
def client(agents):
    return TestClient(app)


@pytest.fixture
def data_dir() -> Path:
    return Path(_DATA)
