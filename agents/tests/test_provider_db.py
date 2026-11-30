"""Real-Postgres tests of PostgresViewProvider against the fixture schema (views + read-only role)."""

from datetime import timedelta

import pytest
import sqlalchemy as sa

from gaia_agents.data.provider import APPROVED_VIEWS, PostgresViewProvider, choose_bucket

from .conftest import FARM, OTHER_FARM, T0, make_settings, stat_ref, temp_value, unit_vec

END10 = T0 + timedelta(minutes=10)


def test_humidity_weighted_not_average_of_means(provider):
    """The conversation's example: 300 @ 64.4 and 100 @ 70.0 -> 400 readings, mean 65.8 (NOT 67.2), min 63, max 71."""
    st = provider.window_stats(FARM, "humidity", T0, END10)
    assert st["count"] == 400
    assert st["mean"] == pytest.approx(65.8, abs=1e-9)
    assert st["mean"] != pytest.approx(67.2)
    assert st["min"] == 63.0 and st["max"] == 71.0
    assert st["basis"] == "windows_weighted" and st["windows"] == 400
    assert st["std"] == pytest.approx(2.5342, abs=1e-3)  # pooled population std
    assert st["first"]["value"] == 64.0 and st["last"]["value"] == 70.5


def test_other_farm_never_leaks(provider):
    st = provider.window_stats(OTHER_FARM, "humidity", T0, END10)
    assert st["count"] == 50 and st["mean"] == 100.0
    mine = provider.window_stats(FARM, "humidity", T0, END10)
    assert mine["count"] == 400
    assert provider.window_stats("33333333-3333-3333-3333-333333333333", "humidity", T0, END10)["count"] == 0


def test_windows_plus_raw_tail_is_exact(provider):
    """Windows cover 01:30-01:40; raw humidity (60 x 72.0) after that is merged in for the still-open window."""
    st = provider.window_stats(FARM, "humidity", T0, T0 + timedelta(minutes=11))
    assert st["count"] == 460
    assert st["mean"] == pytest.approx((26320.0 + 60 * 72.0) / 460)
    assert st["basis"] == "mixed" and st["max"] == 72.0


def test_windows_raw_edges_match_direct_raw(provider):
    """Windows + raw edges must equal computing directly over the raw readings (min/max/mean/std/count)."""
    start, end = T0, T0 + timedelta(seconds=360)  # half-open [01:30:00, 01:36:00)
    ref = stat_ref([temp_value(i) for i in range(360)])
    st = provider.window_stats(FARM, "temperature", start, end)
    assert st["count"] == ref["n"] == 360
    assert st["mean"] == pytest.approx(ref["mean"])
    assert st["min"] == pytest.approx(ref["min"]) and st["max"] == pytest.approx(ref["max"])
    assert st["std"] == pytest.approx(ref["std"], abs=1e-6)
    assert st["basis"] == "mixed"


def test_unaligned_start_uses_raw_head(provider):
    start, end = T0 + timedelta(seconds=150), T0 + timedelta(seconds=360)
    ref = stat_ref([temp_value(i) for i in range(150, 360)])
    st = provider.window_stats(FARM, "temperature", start, end)
    assert st["count"] == ref["n"] == 210
    assert st["mean"] == pytest.approx(ref["mean"])
    assert st["basis"] == "raw"


def test_raw_resolution_forced(provider):
    st = provider.window_stats(FARM, "temperature", T0, T0 + timedelta(seconds=300), resolution="raw")
    assert st["count"] == 300 and st["basis"] == "raw"


def test_no_data_is_count_zero_not_zero_mean(provider):
    st = provider.window_stats(FARM, "mq5", T0, END10)
    assert st["count"] == 0 and st["mean"] is None and st["min"] is None  # never zero-filled


def test_extreme_timestamps_reported(provider):
    st = provider.window_stats(FARM, "humidity", T0, END10)
    assert st["min_ts"] and st["max_ts"]


def test_latest_prefers_newest_source(provider):
    now = T0 + timedelta(minutes=30)
    latest = provider.latest(FARM, "soil_moisture", now)
    assert latest["value"] == 47.5 and latest["source"] == "raw"
    assert provider.latest(FARM, "mq5", now) is None


def test_series_buckets_and_total_count(provider):
    ser = provider.series(FARM, "humidity", T0, END10 + timedelta(minutes=1))
    assert ser["bucket_seconds"] == 60  # short span, hybrid windows + raw tail
    assert sum(p["n"] for p in ser["points"]) == 460
    assert all(p["min"] <= p["mean"] <= p["max"] for p in ser["points"])
    ts = [p["t"] for p in ser["points"]]
    assert ts == sorted(ts)


def test_series_raw_for_short_span(provider):
    ser = provider.series(FARM, "temperature", T0, T0 + timedelta(minutes=2))
    assert ser["bucket_seconds"] <= 60
    assert sum(p["n"] for p in ser["points"]) == 120


def test_coverage_statuses_preserved(provider):
    rows = provider.coverage_buckets(FARM, ["soil_moisture", "mq5", "mq6", "temperature", "humidity"], T0,
                                     T0 + timedelta(minutes=20))
    segs = PostgresViewProvider.coverage_segments(rows)
    soil = {s["status"] for s in segs["soil_moisture"]}
    assert soil == {"off", "recorded"}  # off != missing
    assert [s["status"] for s in segs["mq5"]] == ["off", "unknown"]
    assert segs["temperature"][0]["status"] == "offline"
    assert [s["status"] for s in segs["mq6"]] == ["recorded", "no_reading"]
    rec = next(s for s in segs["humidity"] if s["status"] == "recorded")
    assert rec["readings"] == 400 and rec["expected"] == 600  # two consecutive buckets merged, partial coverage visible


def test_coverage_gaps_stay_gaps(provider):
    rows = provider.coverage_buckets(FARM, ["mq5"], T0 + timedelta(hours=5), T0 + timedelta(hours=6))
    assert rows == []


def test_sessions(provider):
    rows = provider.sessions(FARM, T0 - timedelta(hours=1), T0 + timedelta(hours=1))
    assert len(rows) == 1 and rows[0]["status"] == "closed" and rows[0]["minutes"] == 20.0
    assert provider.sessions(OTHER_FARM, T0 - timedelta(hours=1), T0 + timedelta(hours=30)) == []


def test_lexical_search_scoped_by_farm_and_type(provider):
    hits = provider.knowledge_lexical(FARM, "early blight tomato")
    assert [h["source_type"] for h in hits] == ["diagnosis"]
    hits = provider.knowledge_lexical(FARM, "watered eastern field")
    assert len(hits) == 1 and hits[0]["source_id"] == "note:1"  # other farm's similar note never returned
    assert provider.knowledge_lexical(FARM, "watered", source_types=["diagnosis"]) == []


def test_lexical_query_is_safe_text(provider):
    # websearch_to_tsquery treats operators as plain text; SQL-ish input just finds nothing
    assert provider.knowledge_lexical(FARM, "'; DROP TABLE users; --") == []
    with provider.engine.connect() as c:
        assert c.execute(sa.text("SELECT count(*) FROM agent_raw_telemetry_v")).scalar() == 0
        c.execute(sa.text("SELECT set_config('app.current_farm_id', :f, true)"), {"f": FARM})
        assert c.execute(sa.text("SELECT 1 FROM agent_raw_telemetry_v LIMIT 1")).scalar() == 1
        c.rollback()


def test_rls_guc_scoping_fail_closed_and_cross_tenant(provider):
    with provider.engine.connect() as c:
        for view in APPROVED_VIEWS:
            assert c.execute(sa.text(f"SELECT count(*) FROM {view}")).scalar() == 0
        c.execute(sa.text("SELECT set_config('app.current_farm_id', :f, true)"), {"f": OTHER_FARM})
        assert c.execute(sa.text("SELECT count(*) FROM agent_sensor_windows_v")).scalar() == 1
        assert c.execute(
            sa.text("SELECT count(*) FROM agent_sensor_windows_v WHERE farm_id = :f"),
            {"f": FARM},
        ).scalar() == 0
        c.rollback()
        # GUC must not leak once transaction rolled back
        assert c.execute(sa.text("SELECT count(*) FROM agent_sensor_windows_v")).scalar() == 0


def test_vector_search(provider):
    hits = provider.knowledge_vector(FARM, unit_vec(2))
    assert hits[0]["source_type"] == "diagnosis" and hits[0]["score"] == pytest.approx(1.0)
    hits = provider.knowledge_vector(FARM, unit_vec(0))
    assert hits[0]["source_id"] == "session:1"
    assert all(h["source_id"] != "note:other" for h in provider.knowledge_vector(FARM, unit_vec(0), k=20))


def test_knowledge_time_filters(provider):
    around = provider.knowledge_in_period(FARM, ["diagnosis"], T0, T0 + timedelta(minutes=10))
    assert len(around) == 1
    assert provider.knowledge_in_period(FARM, ["diagnosis"], T0 + timedelta(days=2), T0 + timedelta(days=3)) == []
    assert [c["source_type"] for c in provider.knowledge_recent(FARM, ["diagnosis"], 3)] == ["diagnosis"]


# ----------------------------------------------------------------------------- read-only / least privilege
def test_reader_role_is_read_only_and_view_only(provider):
    with provider.engine.connect() as c:
        for stmt in ("INSERT INTO sensor_readings (farm_id, device_id, sensor, ts, value) "
                     "VALUES (gen_random_uuid(), 'x', 'humidity', now(), 1)",
                     "UPDATE sensor_windows SET count = 0",
                     "DELETE FROM sensor_readings",
                     "CREATE TABLE evil (x int)",
                     "DROP VIEW agent_raw_telemetry_v",
                     "TRUNCATE sensor_readings"):
            with pytest.raises(sa.exc.DBAPIError):
                c.execute(sa.text(stmt))
            c.rollback()
        # base tables and PII tables are not readable at all
        for table in ("sensor_readings", "users", "knowledge_chunks"):
            with pytest.raises(sa.exc.DBAPIError):
                c.execute(sa.text(f"SELECT * FROM {table} LIMIT 1"))
            c.rollback()
        # approved views are readable
        for v in APPROVED_VIEWS:
            c.execute(sa.text(f"SELECT 1 FROM {v} LIMIT 1"))


def test_statement_timeout_enforced():
    p = PostgresViewProvider(make_settings(db_statement_timeout_ms=300))
    with p.engine.connect() as c:
        with pytest.raises(sa.exc.DBAPIError) as ei:
            c.execute(sa.text("SELECT pg_sleep(2)"))
        assert "statement timeout" in str(ei.value).lower()
    p.close()


def test_pool_is_bounded_and_views_ready(provider):
    assert provider.engine.pool.size() == 3
    assert provider.ping() is True
    assert all(provider.views_ready().values())


def test_unreachable_db_maps_to_unavailable():
    from gaia_agents.data.provider import FarmDataUnavailable

    p = PostgresViewProvider(make_settings(farm_database_url="postgresql://x:y@127.0.0.1:1/none"))
    assert p.ping() is False
    with pytest.raises(FarmDataUnavailable):
        p.latest(FARM, "humidity")
    p.close()


def test_not_configured_provider():
    from gaia_agents.data.provider import FarmDataUnavailable

    p = PostgresViewProvider(make_settings(farm_database_url=None))
    assert p.configured is False and p.ping() is False
    with pytest.raises(FarmDataUnavailable):
        p.latest(FARM, "humidity")


def test_choose_bucket_targets_about_120_points():
    assert choose_bucket(3600, 10) <= 60
    assert choose_bucket(86400, 300) == 900
    assert choose_bucket(90 * 86400, 300) == 86400
