"""Unit tests for sensor registry, telemetry ingestion, duplicates, timestamps, and coverage."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import sqlalchemy as sa

from app.domain.sensors import normalize_sensor_key
from app.infrastructure.database.models import Device, DirtyWindow, SensorReading
from app.infrastructure.database.repositories import FarmRepository, PlotRepository, UserRepository
from app.ingestion.telemetry import (
    HeartbeatIn,
    ReadingIn,
    RoverStateIn,
    SensorStateEventItem,
    SensorStateEventsIn,
    TelemetryBatchIn,
    TelemetryIngestionService,
)
from app.processing.collection import SensorCollectionService
from app.processing.coverage import CoverageTracker


def _setup_farm_and_rover(session):
    u = UserRepository(session).create(email="ingest@farm.local", display_name="Ingest User")
    f, _ = FarmRepository(session).create_with_owner(owner_user_id=u.id, name="Ingest Farm")
    p = PlotRepository(session).create(farm_id=f.id, name="Plot A", crop_name="Cotton")
    d = Device(
        farm_id=f.id,
        default_plot_id=p.id,
        external_device_id="rover_001",
        device_type="rover",
        name="Rover 001",
    )
    session.add(d)
    session.commit()
    return f, p, d


def test_sensor_alias_normalization_and_strict_unknown_rejection() -> None:
    assert normalize_sensor_key("temp") == "temperature"
    assert normalize_sensor_key("MQ-5") == "mq5"
    assert normalize_sensor_key("mq-6") == "mq6"
    assert normalize_sensor_key("soil_pct") == "soil_moisture"
    assert normalize_sensor_key("ultrasonic_cm") == "distance_cm"
    assert normalize_sensor_key("unknown_xyz_sensor", allow_unregistered=False) is None
    assert normalize_sensor_key("unknown_xyz_sensor", allow_unregistered=True) == "unknown_xyz_sensor"


def test_telemetry_ingestion_validation_duplicates_and_uptime_reconstruction(test_container) -> None:
    with test_container.session_factory() as s:
        farm, plot, device = _setup_farm_and_rover(s)
        recv_now = datetime(2026, 11, 28, 10, 10, 0, tzinfo=timezone.utc)
        # soil_moisture defaults to disabled; explicitly enable before ingesting valid soil readings
        SensorCollectionService(s).update_collection(
            device=device,
            sensors={"soil_moisture": True},
            event_source="mobile_app",
            effective_at=datetime(2026, 11, 28, 9, 55, 0, tzinfo=timezone.utc),
        )
        s.commit()

        svc = TelemetryIngestionService(s, test_container.settings)

        batch = TelemetryBatchIn(
            device_id="rover_001",
            batch_id="batch_001",
            sent_uptime_ms=120_000,
            sensor_switches={"dht11": True, "mq5": False},
            readings=[
                # Valid reading using aliases + explicit ISO timestamp
                ReadingIn(
                    ts=datetime(2026, 11, 28, 10, 0, 0, tzinfo=timezone.utc),
                    values={
                        "temp": 28.5,
                        "humidity": 72.0,
                        "soil_moisture": 41.0,
                        "mq-5": 120,
                        "mq6": 95,
                        "distance": 185.0,
                    },
                    state=RoverStateIn(moving=False),
                ),
                # Uptime-reconstructed timestamp (60s earlier -> 10:09:00Z), moving rover drops soil_moisture,
                # out-of-range temperature rejected, unknown alias rejected, null value never coerced to 0
                ReadingIn(
                    ts=None,
                    uptime_ms=60_000,
                    values={
                        "temperature": 95.0,  # out of [-10, 60]
                        "humidity": None,     # missing -> rejected, not 0
                        "soil_moisture": 40.0,  # dropped because moving=True
                        "mystery_probe": 12.3,  # unknown alias
                        "mq6": 110,            # valid
                    },
                    state=RoverStateIn(moving=True),
                ),
            ],
        )

        res = svc.ingest_batch(device=device, batch=batch, received_at=recv_now)
        s.commit()

        assert res.duplicate_batch is False
        assert res.accepted == 7  # 6 from reading 1 + mq6 from reading 2
        assert res.rejected == 4
        assert res.windows_marked == 1
        assert res.switches_changed == 2

        # Replaying identical batch_id is blocked idempotently by telemetry_batches
        dup_res = svc.ingest_batch(device=device, batch=batch, received_at=recv_now)
        s.commit()
        assert dup_res.duplicate_batch is True
        assert dup_res.accepted == 0

        # Replaying same (device, sensor, recorded_at) under a NEW batch_id hits DB reading uniqueness
        batch2 = batch.model_copy(update={"batch_id": "batch_002"})
        dup_reading_res = svc.ingest_batch(device=device, batch=batch2, received_at=recv_now)
        s.commit()
        assert dup_reading_res.duplicate_batch is False
        assert dup_reading_res.accepted == 0
        assert dup_reading_res.duplicates == 7

        # Verify raw MQ values retained as ADC (not ppm) and uptime ts reconstructed
        mq5_row = s.scalar(sa.select(SensorReading).where(SensorReading.sensor_name == "mq5"))
        assert mq5_row is not None
        assert mq5_row.unit == "ADC"
        assert mq5_row.value == 120.0
        assert mq5_row.calibration_version == "raw-10bit-adc-v1"

        mq6_rows = list(
            s.scalars(
                sa.select(SensorReading)
                .where(SensorReading.sensor_name == "mq6")
                .order_by(SensorReading.recorded_at.asc())
            ).all()
        )
        assert len(mq6_rows) == 2
        assert mq6_rows[1].recorded_at == datetime(2026, 11, 28, 10, 9, 0, tzinfo=timezone.utc)
        assert s.scalar(sa.select(sa.func.count()).select_from(DirtyWindow)) == 1


def test_missing_timestamp_defaults_and_sensor_state_coverage(test_container) -> None:
    with test_container.session_factory() as s:
        _, _, device = _setup_farm_and_rover(s)
        svc = TelemetryIngestionService(s, test_container.settings)
        t0 = datetime(2026, 11, 28, 8, 0, 0, tzinfo=timezone.utc)

        # Single live reading without ts or uptime_ms reconstructs to received_at
        res = svc.ingest_batch(
            device=device,
            batch=TelemetryBatchIn(
                device_id="rover_001",
                readings=[ReadingIn(values={"temperature": 26.0})],
            ),
            received_at=t0,
        )
        assert res.accepted == 1

        # Record heartbeat + explicit off/no_reading switch transitions at 08:05
        t1 = t0 + timedelta(minutes=5)
        svc.record_heartbeat(device=device, payload=HeartbeatIn(ts=t1, battery_pct=88.0, uptime_ms=300_000))
        svc.record_sensor_events(
            device=device,
            payload=SensorStateEventsIn(
                events=[
                    SensorStateEventItem(toggle="mq5", state="off", ts=t0),
                    SensorStateEventItem(toggle="dht11", state="on", ts=t0),
                ]
            ),
            received_at=t1,
        )
        s.commit()

        cov = CoverageTracker(s, device.id, t0, t0 + timedelta(minutes=15), now=t0 + timedelta(minutes=15))
        # Bucket 08:00: dht11 recorded, mq5 off; Bucket 08:05: dht11 no_reading, mq5 off; Bucket 08:10: offline
        assert cov.status("dht11", t0) == "recorded"
        assert cov.status("mq5", t0) == "off"
        assert cov.status("dht11", t1) == "no_reading"
        assert cov.status("dht11", t0 + timedelta(minutes=10)) == "offline"
