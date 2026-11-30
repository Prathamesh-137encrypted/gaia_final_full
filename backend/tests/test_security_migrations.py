"""Tests for Phase 1 hardening: Alembic baseline migrations, RLS multi-farm isolation, secrets, idempotency, headers."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import psycopg
import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config

from app import scheduler
from app.config import (
    DEFAULT_JWT_SECRET,
    DEFAULT_SERVICE_KEY,
    Settings,
    validate_production_secrets,
)
from app.db.init import APPROVED_VIEWS, apply_views_and_rls, provision_reader
from app.db.models import Base, Device, Farm
from app.ingestion.telemetry import process_frame

from .conftest import TEST_DB_URL
from .helpers import BASE, add_device, backdate_device, frame, jpeg_bytes, register

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _alembic_cfg(db_url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "app" / "db" / "migrations"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def test_alembic_fresh_upgrade_check_downgrade_upgrade(monkeypatch):
    fresh_db = "gaia_alembic_verify"
    base_url = sa.make_url(TEST_DB_URL)
    fresh_url = str(base_url.set(database=fresh_db))
    admin = sa.create_engine(base_url.set(database="template1"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(sa.text(f'DROP DATABASE IF EXISTS "{fresh_db}" WITH (FORCE)'))
        conn.execute(sa.text(f'CREATE DATABASE "{fresh_db}"'))

    monkeypatch.setenv("DATABASE_URL", fresh_url)
    cfg = _alembic_cfg(fresh_url)
    try:
        command.upgrade(cfg, "head")
        command.check(cfg)

        verify_eng = sa.create_engine(fresh_url)
        with verify_eng.connect() as conn:
            tables = set(sa.inspect(conn).get_table_names())
            assert set(Base.metadata.tables.keys()).issubset(tables)
            assert "alembic_version" in tables
            views = {
                r[0]
                for r in conn.execute(
                    sa.text("SELECT table_name FROM information_schema.views WHERE table_schema = 'public'")
                )
            }
            assert set(APPROVED_VIEWS).issubset(views)
            rls_flags = dict(
                conn.execute(
                    sa.text(
                        "SELECT relname, relrowsecurity FROM pg_class WHERE relname = ANY(:t)"
                    ),
                    {"t": ["sensor_readings", "sensor_windows", "sensor_coverage", "rover_sessions", "knowledge_chunks"]},
                ).all()
            )
            assert len(rls_flags) == 5 and all(rls_flags.values())
            provision_reader(conn, "reader-test-pw")
            apply_views_and_rls(conn)
            conn.commit()
        verify_eng.dispose()

        command.downgrade(cfg, "base")
        check_eng = sa.create_engine(fresh_url)
        with check_eng.connect() as conn:
            remaining = set(sa.inspect(conn).get_table_names()) - {"alembic_version"}
            assert not remaining
        check_eng.dispose()

        command.upgrade(cfg, "head")
        command.check(cfg)
    finally:
        monkeypatch.undo()
        with admin.connect() as conn:
            conn.execute(sa.text(f'DROP DATABASE IF EXISTS "{fresh_db}" WITH (FORCE)'))
        admin.dispose()


def test_rls_multi_farm_isolation_and_fail_closed(client, db):
    reg_a = register(client, phone="9811111111", username="farma")
    reg_b = register(client, phone="9822222222", username="farmb")
    dev_a_info = add_device(client, reg_a, "Rover A")
    dev_b_info = add_device(client, reg_b, "Rover B")
    backdate_device(db, dev_a_info["device_id"])
    backdate_device(db, dev_b_info["device_id"])
    dev_a = db.get(Device, dev_a_info["device_id"])
    dev_b = db.get(Device, dev_b_info["device_id"])
    assert dev_a is not None and dev_b is not None

    for seq_offset, sec in enumerate((0, 5), start=1):
        ts = BASE + timedelta(seconds=sec)
        process_frame(db, dev_a, frame(seq_offset, temp=24.5, hum=60.0), ts)
        process_frame(db, dev_b, frame(seq_offset, temp=33.5, hum=72.0), ts)
    db.commit()

    scheduler.run_once(now=BASE + timedelta(minutes=15))
    assert client.post("/api/v1/notes", headers=reg_a["headers"], json={"text": "Farm A irrigated"}).status_code == 201
    assert client.post("/api/v1/notes", headers=reg_b["headers"], json={"text": "Farm B pruned"}).status_code == 201

    farm_a = db.scalars(sa.select(Farm).where(Farm.owner_user_id == reg_a["user"]["id"])).one()
    farm_b = db.scalars(sa.select(Farm).where(Farm.owner_user_id == reg_b["user"]["id"])).one()

    url = sa.make_url(TEST_DB_URL)
    with psycopg.connect(
        host=url.host,
        port=url.port,
        dbname=url.database,
        user="gaia_agent_reader",
        password="reader-test-pw",
        autocommit=True,
    ) as reader:
        for view in APPROVED_VIEWS:
            assert reader.execute(f"SELECT count(*) FROM {view}").fetchone()[0] == 0

        with reader.transaction():
            reader.execute("SELECT set_config('app.current_farm_id', %s, true)", (farm_a.id,))
            for view in APPROVED_VIEWS:
                farm_ids = {r[0] for r in reader.execute(f"SELECT DISTINCT farm_id FROM {view}").fetchall()}
                assert farm_ids == {farm_a.id}, f"{view} leaked rows: {farm_ids}"
            assert reader.execute(
                "SELECT count(*) FROM agent_raw_telemetry_v WHERE farm_id = %s",
                (farm_b.id,),
            ).fetchone()[0] == 0

        with reader.transaction():
            reader.execute("SELECT set_config('app.current_farm_id', %s, true)", (farm_b.id,))
            for view in APPROVED_VIEWS:
                farm_ids = {r[0] for r in reader.execute(f"SELECT DISTINCT farm_id FROM {view}").fetchall()}
                assert farm_ids == {farm_b.id}, f"{view} leaked rows: {farm_ids}"


def test_production_secret_validation():
    good = Settings(
        gaia_env="prod",
        jwt_secret="9f4c2a8b1d7e03f6a92c4d8e1b0f7a3c5e2d9b8a1c6f4e0d",
        agents_service_key="prod-service-key-9f4c2a8b",
        embedding_provider="llamacpp",
        agent_reader_password="strong-reader-pw-9f4c2a8b",
        admin_username="gaiaadmin",
        admin_password_hash="$argon2id$v=19$m=65536,t=3,p=4$fake$hash",
    )
    validate_production_secrets(good)

    bad_cases = [
        {"jwt_secret": DEFAULT_JWT_SECRET},
        {"jwt_secret": "short-secret"},
        {"agents_service_key": DEFAULT_SERVICE_KEY},
        {"embedding_provider": "fake"},
        {"agent_reader_password": ""},
        {"agent_reader_password": "gaia_reader_dev"},
        {"admin_username": ""},
        {"admin_password_hash": "", "admin_password": "admin-pass"},
    ]
    for override in bad_cases:
        s = good.model_copy(update=override)
        with pytest.raises(RuntimeError, match="Invalid production configuration"):
            validate_production_secrets(s)


def test_diagnoses_idempotency_and_service_headers(client, agents):
    reg1 = register(client, phone="9833333333", username="idem1")
    reg2 = register(client, phone="9844444444", username="idem2")
    headers1 = {**reg1["headers"], "Idempotency-Key": "phone-upload-001"}

    r1 = client.post("/api/v1/diagnoses", headers=headers1, files={"image": ("a.jpg", jpeg_bytes(), "image/jpeg")})
    r2 = client.post("/api/v1/diagnoses", headers=headers1, files={"image": ("a.jpg", jpeg_bytes(), "image/jpeg")})
    assert r1.status_code == 202 and r2.status_code == 202
    assert r1.json()["id"] == r2.json()["id"]
    calls = agents.calls_to("/internal/v1/agent-b/diagnose")
    assert len(calls) == 1
    assert calls[0]["headers"].get("x-gaia-service-token") == "test-service-key"
    assert calls[0]["headers"].get("x-request-id") == calls[0]["json"]["request_id"]

    # Same idempotency key for a different user creates an independent diagnosis
    r3 = client.post(
        "/api/v1/diagnoses",
        headers={**reg2["headers"], "Idempotency-Key": "phone-upload-001"},
        files={"image": ("a.jpg", jpeg_bytes(), "image/jpeg")},
    )
    assert r3.status_code == 202 and r3.json()["id"] != r1.json()["id"]
    assert len(agents.calls_to("/internal/v1/agent-b/diagnose")) == 2

    # Chat forwards X-Request-Id + X-GAIA-Service-Token
    chat_r = client.post("/api/v1/chat", headers=reg1["headers"], json={"message": "Soil status?"})
    assert chat_r.status_code == 200
    chat_calls = agents.calls_to("/internal/v1/agent-a/chat")
    assert len(chat_calls) == 1
    assert chat_calls[0]["headers"].get("x-gaia-service-token") == "test-service-key"
    assert chat_calls[0]["headers"].get("x-request-id") == chat_calls[0]["json"]["request_id"]

    # Internal embed endpoint accepts either Authorization: Bearer or X-GAIA-Service-Token
    assert client.get("/internal/v1/embed/health", headers={"X-GAIA-Service-Token": "test-service-key"}).status_code == 200
    assert client.get("/internal/v1/embed/health", headers={"Authorization": "Bearer test-service-key"}).status_code == 200
    assert client.get("/internal/v1/embed/health", headers={"X-GAIA-Service-Token": "wrong"}).status_code == 401
    assert client.get(
        "/internal/v1/embed/health",
        headers={"Authorization": "Bearer test-service-key", "X-GAIA-Service-Token": "wrong"},
    ).status_code == 401
    assert client.get("/internal/v1/embed/health").status_code == 401
