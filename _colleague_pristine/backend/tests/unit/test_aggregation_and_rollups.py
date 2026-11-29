"""Unit tests for 15-minute window aggregation, late arrivals, partial windows, and daily rollups."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import sqlalchemy as sa

from app.infrastructure.database.models import Device, KnowledgeChunk, SensorDaily, SensorWindow
from app.infrastructure.database.repositories import FarmRepository, PlotRepository, UserRepository
from app.ingestion.telemetry import ReadingIn, TelemetryBatchIn, TelemetryIngestionService


def test_aggregation_window_stats_late_arrival_idempotency_and_daily_rollup(test_container) -> None:
    with test_container.session_factory() as s:
        u = UserRepository(s).create(email="agg@farm.local", display_name="Agg Farmer")
        farm, _ = FarmRepository(s).create_with_owner(owner_user_id=u.id, name="Agg Farm", timezone="Asia/Kolkata")
        plot_a = PlotRepository(s).create(farm_id=farm.id, name="Plot A")
        plot_b = PlotRepository(s).create(farm_id=farm.id, name="Plot B")
        dev = Device(
            farm_id=farm.id,
            default_plot_id=plot_a.id,
            external_device_id="rover_agg",
            device_type="rover",
            name="Rover Agg",
        )
        s.add(dev)
        s.commit()

        svc = TelemetryIngestionService(s, test_container.settings)
        # 2026-11-28 04:30 UTC == 10:00 IST (15-min window 10:00-10:15 IST)
        t_base = datetime(2026, 11, 28, 4, 30, 0, tzinfo=timezone.utc)
        svc.ingest_batch(
            device=dev,
            batch=TelemetryBatchIn(
                device_id="rover_agg",
                readings=[
                    ReadingIn(ts=t_base + timedelta(minutes=1), values={"temperature": 20.0}),
                    ReadingIn(ts=t_base + timedelta(minutes=5), values={"temperature": 30.0}),
                    ReadingIn(ts=t_base + timedelta(minutes=9), values={"temperature": 25.0}),
                ],
            ),
            received_at=t_base + timedelta(minutes=10),
        )
        s.commit()

        # Before window closes: include_open=True aggregates into sensor_windows while keeping dirty flag
        rep_open = test_container.aggregation.process_dirty_windows(
            include_open=True, now=t_base + timedelta(minutes=11)
        )
        assert rep_open.open_windows == 1
        assert test_container.aggregation.pending_count() == 1

        # Partial query sees live readings even if not yet closed
        partial = test_container.aggregation.query_sensor_summary_with_partial(
            s,
            farm_id=farm.id,
            sensor_name="temperature",
            start_time=t_base,
            end_time=t_base + timedelta(minutes=20),
        )
        assert partial is not None
        assert partial["count"] == 3
        assert partial["avg_value"] == 25.0
        assert partial["first_value"] == 20.0
        assert partial["last_value"] == 25.0

        # After window closes (+90s grace -> 04:47Z): computes window, clears dirty, builds daily rollup & chunks
        closed_now = t_base + timedelta(minutes=18)
        rep_closed = test_container.aggregation.process_dirty_windows(include_open=False, now=closed_now)
        assert rep_closed.windows_aggregated == 1
        assert rep_closed.windows_indexed == 1
        assert rep_closed.days_rolled_up == 1
        assert test_container.aggregation.pending_count() == 0

        win = s.scalar(sa.select(SensorWindow).where(SensorWindow.sensor_name == "temperature"))
        assert win is not None
        assert win.count == 3
        assert win.min_value == 20.0
        assert win.max_value == 30.0
        assert win.avg_value == 25.0
        assert win.first_value == 20.0
        assert win.last_value == 25.0
        assert round(win.std_value or 0.0, 4) == 4.0825

        # Late-arriving reading into the ALREADY-closed 04:30Z window + a Plot B reading in same window
        svc.ingest_batch(
            device=dev,
            batch=TelemetryBatchIn(
                device_id="rover_agg",
                readings=[
                    ReadingIn(ts=t_base + timedelta(minutes=12), values={"temperature": 35.0}),
                    ReadingIn(ts=t_base + timedelta(minutes=13), plot_id=plot_b.id, values={"temperature": 22.0}),
                ],
            ),
            received_at=closed_now + timedelta(minutes=2),
        )
        s.commit()
        assert test_container.aggregation.pending_count() == 1

        rep_recompute = test_container.aggregation.process_dirty_windows(
            include_open=False, now=closed_now + timedelta(minutes=5)
        )
        assert rep_recompute.windows_aggregated == 1
        assert test_container.aggregation.pending_count() == 0

        # Verify plot A and plot B are stored separately and idempotently (fresh view after background commit)
        s.expire_all()
        wins = list(
            s.scalars(
                sa.select(SensorWindow)
                .where(SensorWindow.sensor_name == "temperature")
                .order_by(SensorWindow.plot_scope_key.asc())
            ).all()
        )
        assert len(wins) == 2
        by_plot = {w.plot_id: w for w in wins}
        assert by_plot[plot_a.id].count == 4
        assert by_plot[plot_a.id].avg_value == 27.5
        assert by_plot[plot_a.id].last_value == 35.0
        assert by_plot[plot_b.id].count == 1
        assert by_plot[plot_b.id].avg_value == 22.0

        # Verify sensor_daily & deterministic knowledge_chunks exist and are awaiting embedding config
        daily_rows = list(s.scalars(sa.select(SensorDaily)).all())
        assert len(daily_rows) == 2
        chunks = list(s.scalars(sa.select(KnowledgeChunk)).all())
        assert any(c.source_type == "sensor_window" for c in chunks)
        assert any(c.source_type == "sensor_daily" for c in chunks)
        assert all(c.embedding_status == "awaiting_config" for c in chunks)
