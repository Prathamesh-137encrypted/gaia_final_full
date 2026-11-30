"""The worked example end to end: ingestion -> windows -> coverage -> session/daily chunks -> agent views.

The scenario is built ONCE for this module (read-only assertions), so the per-test cleanup is disabled here.
"""

import math
import re
from datetime import date, timedelta

import psycopg
import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from app import scheduler
from app.db.models import (
    Farm, KnowledgeChunk, RoverSession, SensorCoverage, SensorReading, SensorWindow,
)
from app.db.session import SessionLocal, get_engine
from app.ingestion.queries import fetch_windows, weighted_stats
from app.knowledge.chunks import build_daily_chunk
from app.main import app

from .helpers import BASE, add_device, backdate_device, register, worked_example
from .conftest import TEST_DB_URL


@pytest.fixture(autouse=True)
def _clean():  # override: keep the module-scoped scenario
    yield


@pytest.fixture(scope="module")
def scenario(_database):
    tables = ", ".join(f'"{t}"' for t in
                       ("users", "farms", "devices", "otp_requests", "sensor_readings", "sensor_windows",
                        "sensor_coverage", "knowledge_chunks", "rover_sessions", "sensor_state_events",
                        "device_switches", "dirty_windows", "rover_heartbeats"))
    with get_engine().begin() as conn:
        conn.execute(sa.text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    from app.core.ratelimit import limiter
    limiter.clear()
    client = TestClient(app)
    reg = register(client, phone="9200000001", username="scenario1")
    dev = add_device(client, reg)
    db = SessionLocal()
    backdate_device(db, dev["device_id"])
    worked_example(db, dev["device_id"])
    first = scheduler.run_once(now=BASE + timedelta(hours=1))
    second = scheduler.run_once(now=BASE + timedelta(hours=1))
    farm = db.scalars(sa.select(Farm)).one()
    yield {"db": db, "device_id": dev["device_id"], "farm": farm, "first": first, "second": second, "client": client,
           "reg": reg}
    db.close()


def window(db, sensor, minute):
    return db.scalars(sa.select(SensorWindow).where(
        SensorWindow.sensor == sensor, SensorWindow.window_start == BASE + timedelta(minutes=minute))).one()


def cov(db, sensor, minute):
    return db.scalars(sa.select(SensorCoverage).where(
        SensorCoverage.sensor == sensor, SensorCoverage.bucket_start == BASE + timedelta(minutes=minute))).one()


# ---- raw + windows -------------------------------------------------------------------------

def test_only_eligible_readings_were_stored(scenario):
    db = scenario["db"]
    counts = dict(db.execute(sa.select(SensorReading.sensor, sa.func.count()).group_by(SensorReading.sensor)).all())
    assert counts["humidity"] == 400 and counts["temperature"] == 400
    assert counts["mq6"] == 280  # 180 after warm-up in bucket 1 + 100 in bucket 2
    assert counts["soil_moisture"] == 100 and counts["soil_moisture_adc"] == 100  # only after the 07:06 toggle
    assert "mq5" not in counts and "distance_cm" not in counts


def test_window_rows_are_exact(scenario):
    db = scenario["db"]
    w1, w2 = window(db, "humidity", 0), window(db, "humidity", 5)
    assert (w1.count, w1.sum_value, w1.min_value, w1.max_value) == (300, 19320.0, 63.0, 66.0)
    assert (w2.count, w2.sum_value, w2.min_value, w2.max_value) == (100, 7000.0, 69.0, 71.0)
    assert w1.first_value == 63.0 and w1.last_value == 66.0
    assert w1.sum_sq == pytest.approx(2 * 63.0**2 + 237 * 64.0**2 + 61 * 66.0**2)
    s = window(db, "soil_moisture", 5)
    assert (s.count, s.min_value, s.max_value, s.sum_value) == (100, 50.0, 50.0, 5000.0)


def test_weighted_mean_is_65_8_not_the_mean_of_means(scenario):
    db = scenario["db"]
    row = db.execute(sa.text(
        """SELECT SUM(count), SUM(sum_value) / SUM(count), MIN(min_value), MAX(max_value), AVG(mean_value)
           FROM agent_sensor_windows_v WHERE sensor = 'humidity'""")).one()
    assert row[0] == 400
    assert row[1] == pytest.approx(65.8)  # (19320 + 7000) / 400
    assert (row[2], row[3]) == (63.0, 71.0)
    assert row[4] == pytest.approx(67.2)  # the naive average of window means (64.4, 70.0) is WRONG
    assert row[1] != pytest.approx(row[4])


def test_view_std_matches_population_std(scenario):
    db = scenario["db"]
    vals = [63.0] * 2 + [64.0] * 237 + [66.0] * 61
    mean = sum(vals) / len(vals)
    expected = math.sqrt(sum((v - mean) ** 2 for v in vals) / len(vals))
    std = db.execute(sa.text("SELECT std_value FROM agent_sensor_windows_v WHERE sensor='humidity' "
                             "ORDER BY window_start LIMIT 1")).scalar()
    assert std == pytest.approx(expected, rel=1e-6)


def test_fetch_windows_helper_agrees(scenario):
    db, farm = scenario["db"], scenario["farm"]
    wins = fetch_windows(db, farm.id, "humidity", BASE, BASE + timedelta(minutes=10), BASE + timedelta(hours=1))
    st = weighted_stats(wins)
    assert st["count"] == 400 and st["mean"] == pytest.approx(65.8) and st["min"] == 63.0 and st["max"] == 71.0


def test_open_window_is_computed_live_from_raw(scenario):
    db, farm = scenario["db"], scenario["farm"]
    # 'now' = 07:09:30: the 07:05 window is still open (not in the window table for that moment) but raw data is exact
    now = BASE + timedelta(minutes=9, seconds=30)
    wins = fetch_windows(db, farm.id, "humidity", BASE + timedelta(minutes=5), BASE + timedelta(minutes=10), now)
    assert sum(w.count for w in wins) == 100


# ---- coverage ---------------------------------------------------------------------------------

def test_coverage_statuses_for_the_worked_example(scenario):
    db = scenario["db"]
    for sensor in ("soil_moisture", "soil_moisture_adc"):
        c = cov(db, sensor, 0)
        assert (c.status, c.readings, c.expected) == ("off", 0, 0)
    for minute in (0, 5):
        assert cov(db, "mq5", minute).status == "off"
    assert (cov(db, "humidity", 0).status, cov(db, "humidity", 0).readings, cov(db, "humidity", 0).expected) == ("recorded", 300, 300)
    c = cov(db, "humidity", 5)
    assert (c.status, c.readings, c.expected) == ("recorded", 100, 300)  # the Wi-Fi gap is visible as 100/300
    c = cov(db, "soil_moisture", 5)
    assert (c.status, c.readings, c.expected) == ("recorded", 100, 240)  # on from 07:06, only 100 s arrived
    c = cov(db, "mq6", 0)
    assert (c.status, c.readings, c.expected) == ("recorded", 180, 180)  # first 120 s were warm-up
    c = cov(db, "mq6", 5)
    assert (c.status, c.readings, c.expected) == ("recorded", 100, 300)


# ---- sessions + chunks -------------------------------------------------------------------------

def test_session_closed_and_chunked(scenario):
    db = scenario["db"]
    sess = db.scalars(sa.select(RoverSession)).one()
    assert sess.status == "closed" and sess.ended_at == BASE + timedelta(seconds=599)
    assert sess.chunk_id and sess.summary["chunked"] is True
    assert sess.summary["sensors"]["humidity"]["count"] == 400


def test_session_chunk_text_matches_the_template(scenario):
    db = scenario["db"]
    ch = db.scalars(sa.select(KnowledgeChunk).where(KnowledgeChunk.source_type == "sensor_session")).one()
    text = ch.content
    assert text.startswith("Rover session, 28 Nov 2026, 07:00–07:09 IST.")
    assert re.search(r"Humidity 63–71% \(mean 65\.8%, 400 readings; connection gap 07:0[45]–07:08\)\.", text), text
    assert "MQ6 gas index 205–221 (relative index, not ppm), baseline." in text
    assert "Soil probe switched on at 07:06: soil moisture mean 50.0% (adequate)." in text
    assert "MQ5 off." in text
    assert "Air temperature 26.8–27.4°C" in text
    assert ch.time_start == BASE and ch.meta["device"] == scenario["device_id"]
    assert ch.source_id.startswith("session:") and ch.lang == "en"


def test_chunk_is_embedded_and_second_pass_changes_nothing(scenario):
    db = scenario["db"]
    ch = db.scalars(sa.select(KnowledgeChunk).where(KnowledgeChunk.source_type == "sensor_session")).one()
    assert ch.embed_status == "done" and ch.embed_model == "fake-hash-768" and len(ch.embedding) == 768
    assert scenario["first"]["session_chunks"] == 1 and scenario["first"]["embedded"] >= 1
    assert scenario["second"]["session_chunks"] == 0 and scenario["second"]["embedded"] == 0
    assert scenario["second"]["windows"] == 0
    assert db.scalar(sa.select(sa.func.count()).select_from(KnowledgeChunk)) == db.scalar(
        sa.select(sa.func.count()).select_from(KnowledgeChunk).where(KnowledgeChunk.embed_status == "done"))


def test_dirty_windows_all_cleared(scenario):
    assert scenario["db"].execute(sa.text("SELECT count(*) FROM dirty_windows")).scalar() == 0


def test_daily_chunk_template(scenario):
    db, farm = scenario["db"], scenario["farm"]
    ch = build_daily_chunk(db, farm, date(2026, 11, 28))
    db.commit()
    assert ch is not None and ch.source_id == f"daily:{farm.id}:2026-11-28"
    t = ch.content
    assert t.startswith("Daily summary, 28 Nov 2026 (IST). Rover ran 1 session, total 9 min (07:00–07:09).")
    assert "Humidity 63–71% (mean 65.8%; lowest at 07:00, highest at 07:09)." in t
    assert "MQ6 gas index 205–221 (relative index, not ppm), baseline." in t
    assert "Soil moisture mean 50.0% (adequate)" in t and "MQ5 off." in t
    assert ch.embed_status == "pending"
    h = ch.content_hash
    again = build_daily_chunk(db, farm, date(2026, 11, 29))  # a day with no data produces nothing
    assert again is None
    same = build_daily_chunk(db, farm, date(2026, 11, 28))
    assert same.content_hash == h and same.id == ch.id


# ---- agent views + read-only reader role --------------------------------------------------------

VIEW_COLUMNS = {
    "agent_raw_telemetry_v": ["farm_id", "device_id", "sensor", "ts", "value"],
    "agent_sensor_windows_v": ["farm_id", "device_id", "sensor", "window_start", "window_end", "count", "sum_value",
                               "mean_value", "min_value", "max_value", "std_value", "first_value", "last_value",
                               "first_ts", "last_ts", "min_ts", "max_ts"],
    "agent_sensor_coverage_v": ["farm_id", "device_id", "sensor", "bucket_start", "status", "readings", "expected"],
    "agent_rover_sessions_v": ["farm_id", "device_id", "started_at", "last_data_at", "ended_at", "status"],
    "agent_knowledge_chunks_v": ["id", "farm_id", "source_type", "source_id", "title", "content", "lang", "embedding",
                                 "embed_model", "time_start", "time_end", "meta", "created_at", "tsv"],
}


@pytest.fixture(scope="module")
def reader():
    url = sa.make_url(TEST_DB_URL)
    conn = psycopg.connect(host=url.host, port=url.port, dbname=url.database, user="gaia_agent_reader",
                           password="reader-test-pw", autocommit=True)
    yield conn
    conn.close()


def test_view_column_contracts(scenario):
    db = scenario["db"]
    for view, cols in VIEW_COLUMNS.items():
        got = [r[0] for r in db.execute(sa.text(
            "SELECT column_name FROM information_schema.columns WHERE table_name = :v ORDER BY ordinal_position"),
            {"v": view})]
        assert got == cols, view


def test_reader_can_select_all_five_views(scenario, reader):
    farm_id = scenario["farm"].id
    expected_min = {"agent_raw_telemetry_v": 1, "agent_sensor_windows_v": 1, "agent_sensor_coverage_v": 1,
                    "agent_rover_sessions_v": 1, "agent_knowledge_chunks_v": 1}
    # Fail closed: without app.current_farm_id set, views must return zero rows to gaia_agent_reader
    for view in expected_min:
        assert reader.execute(f"SELECT count(*) FROM {view}").fetchone()[0] == 0, view
    with reader.transaction():
        reader.execute("SELECT set_config('app.current_farm_id', %s, true)", (farm_id,))
        for view, n in expected_min.items():
            rows = reader.execute(f"SELECT * FROM {view} WHERE farm_id = %s", (farm_id,)).fetchall()
            assert len(rows) >= n, view
    # views never expose personal data
    for view in VIEW_COLUMNS:
        for banned in ("phone", "name", "username", "password_hash"):
            assert banned not in VIEW_COLUMNS[view]


def test_reader_is_read_only_and_cannot_touch_base_tables(scenario, reader):
    farm_id = scenario["farm"].id
    for stmt in (
        "INSERT INTO agent_raw_telemetry_v VALUES ('f','d','temperature', now(), 1)",
        "UPDATE agent_sensor_windows_v SET count = 0",
        "DELETE FROM agent_sensor_coverage_v",
        "SELECT * FROM sensor_readings",
        "SELECT * FROM users",
        "SELECT * FROM knowledge_chunks",
        "DELETE FROM sensor_readings",
        "CREATE TABLE evil (x int)",
        "DROP VIEW agent_raw_telemetry_v",
        "TRUNCATE sensor_readings",
    ):
        with pytest.raises(psycopg.errors.Error):
            reader.execute(stmt)
    with reader.transaction():
        reader.execute("SELECT set_config('app.current_farm_id', %s, true)", (farm_id,))
        assert reader.execute("SELECT count(*) FROM agent_raw_telemetry_v WHERE farm_id = %s", (farm_id,)).fetchone()[0] == 1280


def test_reader_role_settings(scenario, reader):
    assert reader.execute("SHOW statement_timeout").fetchone()[0] == "5s"
    assert reader.execute("SHOW default_transaction_read_only").fetchone()[0] == "on"
    row = scenario["db"].execute(sa.text(
        "SELECT rolconnlimit, rolsuper, rolcreatedb, rolcreaterole, rolbypassrls FROM pg_roles WHERE rolname='gaia_agent_reader'")).one()
    assert tuple(row) == (5, False, False, False, False)


def test_reader_statement_timeout_is_enforced(scenario, reader):
    with pytest.raises(psycopg.errors.QueryCanceled):
        reader.execute("SELECT pg_sleep(7)")


def test_reader_vector_and_lexical_queries_work_on_the_view(scenario, reader):
    farm_id = scenario["farm"].id
    from app.knowledge.embeddings import FakeEmbedder
    from app.config import get_settings
    qvec = FakeEmbedder(get_settings()).embed(["humidity connection gap soil probe"], "query")[0]
    lit = "[" + ",".join(f"{x:.6f}" for x in qvec) + "]"
    with reader.transaction():
        reader.execute("SELECT set_config('app.current_farm_id', %s, true)", (farm_id,))
        vec = reader.execute("SELECT id FROM agent_knowledge_chunks_v WHERE farm_id=%s AND embedding IS NOT NULL "
                             "ORDER BY embedding <=> %s::vector LIMIT 3", (farm_id, lit)).fetchall()
        assert len(vec) == 1
        lex = reader.execute("SELECT id FROM agent_knowledge_chunks_v WHERE farm_id=%s AND tsv @@ plainto_tsquery('english', %s)",
                             (farm_id, "humidity gap")).fetchall()
        assert len(lex) == 1 and lex[0][0] == vec[0][0]
