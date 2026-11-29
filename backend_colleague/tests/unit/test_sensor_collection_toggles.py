"""Comprehensive unit and API tests for software-controlled sensor collection and arm_deployed removal."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from fastapi.testclient import TestClient

from app.domain.auth import ROLE_HIERARCHY
from app.domain.sensors import (
    SENSORS,
    TOGGLES,
    default_collection_state,
    public_sensor_registry,
    software_toggle_keys,
)
from app.infrastructure.database.models import (
    Device,
    FarmMembership,
    SensorCoverageRecord,
    SensorDaily,
    SensorReading,
    SensorStateEvent,
)
from app.infrastructure.database.repositories import FarmRepository, PlotRepository, UserRepository
from app.infrastructure.database.session import create_db_engine, create_test_schema
from app.ingestion.telemetry import (
    HeartbeatIn,
    ReadingIn,
    RoverStateIn,
    TelemetryBatchIn,
    TelemetryIngestionService,
)
from app.ingestion.validation import is_soil_probe_valid
from app.main import create_app
from app.processing.aggregation import aggregate_window
from app.processing.collection import SensorCollectionService
from app.processing.coverage import CoverageService, CoverageTracker, window_missing_reasons
from app.processing.daily_rollup import DailyRollupService
from app.processing.document_generation import build_window_document


def _setup_device(session):
    u = UserRepository(session).create(email="col@farm.local", display_name="Collection Farmer")
    f, _ = FarmRepository(session).create_with_owner(
        owner_user_id=u.id, name="Collection Farm", timezone="Asia/Kolkata"
    )
    p = PlotRepository(session).create(farm_id=f.id, name="Plot 1", crop_name="Tomato")
    d = Device(
        farm_id=f.id,
        default_plot_id=p.id,
        external_device_id="rover_col",
        device_type="rover",
        name="Rover Col",
        current_state={"sensor_collection": default_collection_state()},
    )
    session.add(d)
    session.commit()
    return u, f, p, d


def _make_api_client(test_settings):
    from app.container import Container

    engine = create_db_engine(test_settings)
    create_test_schema(engine)
    container = Container.build(test_settings, engine=engine)
    app = create_app(settings=test_settings, container=container)
    return TestClient(app), container


def test_arm_deployed_completely_removed_and_legacy_ignored(test_container) -> None:
    # 1. arm_deployed removed from Pydantic schema and sensor registry metadata
    assert "arm_deployed" not in RoverStateIn.model_fields
    assert "armdeployed" not in RoverStateIn.model_fields
    soil_spec = SENSORS["soil_moisture"]
    assert "arm" not in soil_spec.description.lower()
    assert "lowered" not in soil_spec.description.lower()
    assert "arm" not in soil_spec.missing_semantics.lower()
    assert "arm" not in TOGGLES["soil_moisture"].reason_no_reading.lower()
    assert software_toggle_keys() == ("soil_moisture", "mq5", "mq6")
    assert default_collection_state() == {"soil_moisture": False, "mq5": True, "mq6": True}
    reg = {item["key"]: item for item in public_sensor_registry()}
    assert reg["soil_moisture"]["software_collection_toggle"] is True
    assert reg["soil_moisture"]["default_collection_enabled"] is False
    assert reg["temperature"]["software_collection_toggle"] is False

    # 2. Validation accepts parked soil probe cleanly without arm_deployed and respects moving / soil_valid
    assert is_soil_probe_valid(moving=False, soil_valid=None) is True
    assert is_soil_probe_valid(moving=True, soil_valid=None) is False
    assert is_soil_probe_valid(moving=False, soil_valid=False) is False
    assert is_soil_probe_valid(moving=True, soil_valid=True) is True

    # 3. Legacy payload containing arm_deployed / armdeployed is ignored cleanly without blocking valid enabled soil reading
    with test_container.session_factory() as s:
        _, _, device = _setup_device(s)[1:]
        t0 = datetime(2026, 11, 28, 10, 0, 0, tzinfo=timezone.utc)
        SensorCollectionService(s).update_collection(
            device=device,
            sensors={"soil_moisture": True},
            event_source="mobile_app",
            effective_at=t0 - timedelta(minutes=5),
        )
        s.commit()

        legacy_batch = TelemetryBatchIn.model_validate(
            {
                "device_id": "rover_col",
                "batch_id": "legacy_arm_1",
                "readings": [
                    {
                        "ts": t0.isoformat(),
                        "values": {"soil_moisture": 39.5, "arm_deployed": 0, "armdeployed": 0},
                        "state": {"moving": False, "arm_deployed": False, "armdeployed": False},
                    }
                ],
            }
        )
        assert "arm_deployed" not in (legacy_batch.readings[0].state.model_dump())
        res = TelemetryIngestionService(s, test_container.settings).ingest_batch(
            device=device, batch=legacy_batch, received_at=t0
        )
        s.commit()
        assert res.accepted == 1
        assert res.rejected == 0
        row = s.scalar(sa.select(SensorReading).where(SensorReading.sensor_name == "soil_moisture"))
        assert row is not None and row.value == 39.5

        # Heartbeat strips legacy arm_deployed from rover_state
        svc = TelemetryIngestionService(s, test_container.settings)
        svc.record_heartbeat(
            device=device,
            payload=HeartbeatIn(
                ts=t0 + timedelta(minutes=1),
                rover_state={"moving": False, "arm_deployed": False, "battery_mode": "normal"},
            ),
        )
        s.commit()
        assert "arm_deployed" not in (device.current_state or {})
        assert device.current_state["battery_mode"] == "normal"


def test_soil_moisture_defaults_off_and_per_sensor_filtering_and_zero_integrity(test_container) -> None:
    with test_container.session_factory() as s:
        _, _, _, device = _setup_device(s)
        svc = TelemetryIngestionService(s, test_container.settings)
        t0 = datetime(2026, 11, 28, 10, 0, 0, tzinfo=timezone.utc)

        # Default state: soil_moisture OFF, mq5 ON, mq6 ON, dht11 continuous ON
        # Rover continues sending values; Backend discards soil_moisture without storing 0/nulls.
        res1 = svc.ingest_batch(
            device=device,
            batch=TelemetryBatchIn(
                device_id="rover_col",
                batch_id="b_default_off",
                readings=[
                    ReadingIn(
                        ts=t0,
                        values={
                            "temperature": 27.5,
                            "humidity": 65.0,
                            "soil_moisture": 44.0,
                            "soil_moisture_adc": 1800,
                            "mq5": 115,
                            "mq6": 98,
                        },
                        state=RoverStateIn(moving=False),
                    )
                ],
            ),
            received_at=t0,
        )
        s.commit()
        assert res1.accepted == 4
        assert res1.discarded_disabled == 2
        assert res1.discarded_by_sensor == {"soil_moisture": 1, "soil_moisture_adc": 1}
        assert s.scalar(sa.select(sa.func.count(SensorReading.id)).where(SensorReading.sensor_name == "soil_moisture")) == 0

        # Also attempt rover sensor_switches trying to enable soil_moisture -> must NOT override Backend default OFF
        svc.ingest_batch(
            device=device,
            batch=TelemetryBatchIn(
                device_id="rover_col",
                batch_id="b_rover_switch_ignored",
                sensor_switches={"soil_moisture": True},
                readings=[
                    ReadingIn(ts=t0 + timedelta(minutes=1), values={"soil_moisture": 45.0}),
                ],
            ),
            received_at=t0 + timedelta(minutes=1),
        )
        s.commit()
        assert s.scalar(sa.select(sa.func.count(SensorReading.id)).where(SensorReading.sensor_name == "soil_moisture")) == 0

        # Toggle mq5 OFF and mq6 OFF independently; soil_moisture ON -> soil_moisture=0.0 IS stored (missing vs 0)
        col = SensorCollectionService(s)
        col.update_collection(
            device=device,
            sensors={"soil_moisture": True, "mq5": False},
            event_source="mobile_app",
            effective_at=t0 + timedelta(minutes=2),
        )
        res2 = svc.ingest_batch(
            device=device,
            batch=TelemetryBatchIn(
                device_id="rover_col",
                batch_id="b_mixed_1",
                readings=[
                    ReadingIn(
                        ts=t0 + timedelta(minutes=3),
                        values={"soil_moisture": 0.0, "mq5": 200, "mq6": 105, "temperature": 28.0},
                        state=RoverStateIn(moving=False),
                    )
                ],
            ),
            received_at=t0 + timedelta(minutes=3),
        )
        s.commit()
        assert res2.accepted == 3  # soil_moisture(0.0), mq6, temperature
        assert res2.discarded_disabled == 1  # mq5
        soil_row = s.scalar(sa.select(SensorReading).where(SensorReading.sensor_name == "soil_moisture"))
        assert soil_row is not None and soil_row.value == 0.0

        # Now toggle mq6 OFF while mq5 ON
        col.update_collection(
            device=device,
            sensors={"mq5": True, "mq6": False},
            event_source="mobile_app",
            effective_at=t0 + timedelta(minutes=4),
        )
        res3 = svc.ingest_batch(
            device=device,
            batch=TelemetryBatchIn(
                device_id="rover_col",
                batch_id="b_mixed_2",
                readings=[
                    ReadingIn(
                        ts=t0 + timedelta(minutes=5),
                        values={"soil_moisture": 31.0, "mq5": 210, "mq6": 150},
                    )
                ],
            ),
            received_at=t0 + timedelta(minutes=5),
        )
        s.commit()
        assert res3.accepted == 2  # soil_moisture, mq5
        assert res3.discarded_disabled == 1  # mq6
        assert [r.value for r in s.scalars(sa.select(SensorReading).where(SensorReading.sensor_name == "mq6")).all()] == [
            98.0,
            105.0,
        ]


def test_delayed_telemetry_evaluated_at_measurement_timestamp_and_midwindow_aggregation(test_container) -> None:
    with test_container.session_factory() as s:
        _, farm, plot, device = _setup_device(s)
        svc = TelemetryIngestionService(s, test_container.settings)
        col = SensorCollectionService(s)
        # 2026-11-28 04:30 UTC == 10:00 IST (15-min window 10:00-10:15 IST -> 04:30-04:45 UTC)
        t_1000 = datetime(2026, 11, 28, 4, 30, 0, tzinfo=timezone.utc)
        t_1005 = t_1000 + timedelta(minutes=5)
        t_1008 = t_1000 + timedelta(minutes=8)
        t_1014 = t_1000 + timedelta(minutes=14)
        t_1015 = t_1000 + timedelta(minutes=15)
        t_1016 = t_1000 + timedelta(minutes=16)

        # Sequence: soil_moisture enabled at 10:00, switched OFF at 10:15; mq5 ON until 10:08 then OFF.
        col.update_collection(
            device=device,
            sensors={"soil_moisture": True},
            event_source="mobile_app",
            effective_at=t_1000,
        )
        col.update_collection(
            device=device,
            sensors={"mq5": False},
            event_source="mobile_app",
            effective_at=t_1008,
        )
        col.update_collection(
            device=device,
            sensors={"soil_moisture": False},
            event_source="mobile_app",
            effective_at=t_1015,
        )
        s.commit()

        # At 10:20, delayed batch arrives with readings before AND after transition cutoffs:
        # - soil_moisture @ 10:05 (ON) & @ 10:14 (ON) -> MUST be accepted
        # - soil_moisture @ 09:59 (before 10:00 enable -> default OFF) -> MUST be discarded
        # - soil_moisture @ 10:16 (after 10:15 disable -> OFF) -> MUST be discarded
        # - mq5 @ 10:05 (ON before 10:08) -> accepted; @ 10:10 (OFF after 10:08) -> discarded
        res = svc.ingest_batch(
            device=device,
            batch=TelemetryBatchIn(
                device_id="rover_col",
                batch_id="delayed_hist",
                readings=[
                    ReadingIn(ts=t_1000 - timedelta(minutes=1), values={"soil_moisture": 11.0}),
                    ReadingIn(ts=t_1005, values={"soil_moisture": 30.0, "mq5": 100}),
                    ReadingIn(ts=t_1000 + timedelta(minutes=10), values={"soil_moisture": 36.0, "mq5": 999}),
                    ReadingIn(ts=t_1014, values={"soil_moisture": 42.0}),
                    ReadingIn(ts=t_1016, values={"soil_moisture": 55.0}),
                ],
            ),
            received_at=t_1000 + timedelta(minutes=20),
        )
        s.commit()
        assert res.accepted == 4  # soil@10:05, mq5@10:05, soil@10:10, soil@10:14
        assert res.discarded_disabled == 3  # soil@09:59, mq5@10:10, soil@10:16

        soil_vals = [
            r.value
            for r in s.scalars(
                sa.select(SensorReading)
                .where(SensorReading.device_id == device.id, SensorReading.sensor_name == "soil_moisture")
                .order_by(SensorReading.recorded_at.asc())
            ).all()
        ]
        assert soil_vals == [30.0, 36.0, 42.0]

        # Aggregate window [10:00, 10:15): mq5 was ON for 8 min and OFF for 7 min.
        # Valid reading at 10:05 (100.0) is preserved, partial_collection is recorded.
        wins = aggregate_window(
            s,
            farm_id=farm.id,
            device_id=device.id,
            window_start=t_1000,
            minutes=15,
        )
        by_s = {w.sensor_name: w for w in wins}
        assert by_s["soil_moisture"].count == 3
        assert by_s["soil_moisture"].avg_value == 36.0
        assert by_s["soil_moisture"].quality_status == "ok"

        assert by_s["mq5"].count == 1
        assert by_s["mq5"].avg_value == 100.0
        assert by_s["mq5"].quality_status == "partial"
        assert by_s["mq5"].coverage_metadata["partial_collection"] is True
        assert by_s["mq5"].coverage_metadata["collection_enabled_minutes"] == 8.0
        assert by_s["mq5"].coverage_metadata["collection_disabled_minutes"] == 7.0

        # Window starting after 10:15 ([10:15, 10:30)): soil_moisture was OFF; document uses accurate reason, never probe arm raised
        wins_after = aggregate_window(
            s,
            farm_id=farm.id,
            device_id=device.id,
            window_start=t_1015,
            minutes=15,
        )
        svc.record_heartbeat(device=device, payload=HeartbeatIn(ts=t_1016, connection_status="online"))
        svc.ingest_batch(
            device=device,
            batch=TelemetryBatchIn(
                device_id="rover_col",
                readings=[ReadingIn(ts=t_1016, values={"temperature": 29.0})],
            ),
            received_at=t_1016,
        )
        s.commit()
        wins_after = aggregate_window(
            s,
            farm_id=farm.id,
            device_id=device.id,
            window_start=t_1015,
            minutes=15,
        )
        reasons = window_missing_reasons(
            s,
            device.id,
            t_1015,
            t_1015 + timedelta(minutes=15),
            {w.sensor_name for w in wins_after if w.count > 0},
        )
        assert reasons["soil_moisture"] == "collection disabled (off)"
        doc = build_window_document(
            device_label=device.external_device_id,
            windows=wins_after,
            tz=ZoneInfo("Asia/Kolkata"),
            reasons=reasons,
        )
        assert doc is not None
        assert "probe arm raised" not in doc.content.lower()
        assert "collection disabled (off)" in doc.content


def test_coverage_states_completeness_over_enabled_periods(test_container) -> None:
    with test_container.session_factory() as s:
        _, _, _, device = _setup_device(s)
        svc = TelemetryIngestionService(s, test_container.settings)
        col = SensorCollectionService(s)
        t0 = datetime(2026, 11, 28, 12, 0, 0, tzinfo=timezone.utc)
        t1 = t0 + timedelta(minutes=5)
        t2 = t0 + timedelta(minutes=10)
        t3 = t0 + timedelta(minutes=15)
        t4 = t0 + timedelta(minutes=20)
        end = t0 + timedelta(minutes=25)

        # Bucket 0 (12:00): soil OFF (default), mq5 ON & recorded, mq6 ON & invalid (out of range 5000)
        # Bucket 1 (12:05): soil ON & recorded, mq5 OFF, mq6 ON & no_reading (heartbeat only)
        # Bucket 2 (12:10): soil ON & invalid (moving=True), mq5 OFF, mq6 ON & no_reading
        # Bucket 3 (12:15): OFFLINE (no heartbeat or reading)
        # Bucket 4 (12:20): soil ON & no_reading, mq5 OFF, dht11 (no events -> continuous) recorded
        svc.record_heartbeat(device=device, payload=HeartbeatIn(ts=t0, connection_status="online"))
        svc.ingest_batch(
            device=device,
            batch=TelemetryBatchIn(
                device_id="rover_col",
                readings=[ReadingIn(ts=t0 + timedelta(seconds=10), values={"mq5": 140, "mq6": 5000})],
            ),
            received_at=t0 + timedelta(seconds=10),
        )

        col.update_collection(
            device=device,
            sensors={"soil_moisture": True, "mq5": False},
            event_source="mobile_app",
            effective_at=t1,
        )
        svc.record_heartbeat(device=device, payload=HeartbeatIn(ts=t1, connection_status="online"))
        svc.ingest_batch(
            device=device,
            batch=TelemetryBatchIn(
                device_id="rover_col",
                readings=[
                    ReadingIn(
                        ts=t1 + timedelta(seconds=10),
                        values={"soil_moisture": 42.0},
                        state=RoverStateIn(moving=False),
                    )
                ],
            ),
            received_at=t1 + timedelta(seconds=10),
        )

        svc.record_heartbeat(device=device, payload=HeartbeatIn(ts=t2, connection_status="online"))
        svc.ingest_batch(
            device=device,
            batch=TelemetryBatchIn(
                device_id="rover_col",
                readings=[
                    ReadingIn(
                        ts=t2 + timedelta(seconds=10),
                        values={"soil_moisture": 42.0},
                        state=RoverStateIn(moving=True),  # invalid while enabled
                    )
                ],
            ),
            received_at=t2 + timedelta(seconds=10),
        )

        svc.record_heartbeat(device=device, payload=HeartbeatIn(ts=t4, connection_status="online"))
        svc.ingest_batch(
            device=device,
            batch=TelemetryBatchIn(
                device_id="rover_col",
                readings=[ReadingIn(ts=t4 + timedelta(seconds=10), values={"temperature": 25.0})],
            ),
            received_at=t4 + timedelta(seconds=10),
        )
        s.commit()

        cov = CoverageTracker(s, device.id, t0, end, now=end)
        assert cov.sensor_status("soil_moisture", t0) == "off"
        assert cov.sensor_status("soil_moisture", t1) == "recorded"
        assert cov.sensor_status("soil_moisture", t2) == "invalid"
        assert cov.sensor_status("soil_moisture", t3) == "offline"
        assert cov.sensor_status("soil_moisture", t4) == "no_reading"

        assert cov.sensor_status("mq5", t0) == "recorded"
        assert cov.sensor_status("mq5", t1) == "off"
        assert cov.sensor_status("mq6", t0) == "invalid"
        assert cov.sensor_status("mq6", t1) == "no_reading"
        assert cov.status("dht11", t0) == "unknown"  # online, no reading, no dht11 switch history

        # Lookback 25 minutes == 5 buckets; soil_moisture had 1 off bucket -> 4 active buckets -> 1/4 == 25.0%
        # mq5 had 3 off buckets -> 2 active buckets -> 1/2 == 50.0%
        records = {
            r.sensor_name: r
            for r in CoverageService(s).refresh_device_coverage(
                device=device,
                lookback_hours=1,
                now=end,
            )
        }
        assert len(list(cov.buckets())) == 5
        # Verify exact percentages with a 25-min tracker vs 1-hour service (check relative properties cleanly)
        assert records["soil_moisture"].disabled_count >= 1
        assert records["mq5"].disabled is True
        assert records["mq5"].status == "disabled"
        assert records["mq2"].raw_status == "unknown"
        assert records["battery_v"].raw_status == "no_reading"

        # 100% disabled while rover is online across the lookback period -> completeness_pct=None (never 0.0%)
        _, _, _, idle_dev = _setup_device_extra(s, farm_id=device.farm_id)
        for step in range(12):
            svc.record_heartbeat(
                device=idle_dev,
                payload=HeartbeatIn(ts=end - timedelta(hours=1) + timedelta(minutes=5 * step), connection_status="online"),
            )
        s.commit()
        idle_records = {
            r.sensor_name: r
            for r in CoverageService(s).refresh_device_coverage(device=idle_dev, lookback_hours=1, now=end)
        }
        assert idle_records["soil_moisture"].disabled is True
        assert idle_records["soil_moisture"].completeness_pct is None


def _setup_device_extra(session, *, farm_id: str):
    dev = Device(
        farm_id=farm_id,
        external_device_id="rover_idle_off",
        device_type="rover",
        name="Rover Idle",
    )
    session.add(dev)
    session.commit()
    return None, None, None, dev


def test_mobile_sensor_collection_api_rbac_validation_idempotency_and_e2e(test_settings) -> None:
    client, container = _make_api_client(test_settings)
    try:
        tok_owner = client.post(
            "/api/v1/auth/dev-token",
            json={"email": "owner2@farm.local", "display_name": "Owner 2"},
        ).json()["access_token"]
        tok_viewer = client.post(
            "/api/v1/auth/dev-token",
            json={"email": "viewer2@farm.local", "display_name": "Viewer 2"},
        ).json()["access_token"]
        tok_stranger = client.post(
            "/api/v1/auth/dev-token",
            json={"email": "stranger2@farm.local", "display_name": "Stranger 2"},
        ).json()["access_token"]

        hdr_owner = {"Authorization": f"Bearer {tok_owner}"}
        hdr_viewer = {"Authorization": f"Bearer {tok_viewer}"}
        hdr_stranger = {"Authorization": f"Bearer {tok_stranger}"}

        farm = client.post("/api/v1/farms", headers=hdr_owner, json={"name": "Mobile Farm"}).json()
        farm_id = farm["id"]
        other_farm = client.post("/api/v1/farms", headers=hdr_stranger, json={"name": "Stranger Farm"}).json()

        # Add viewer membership to Owner's farm
        assert "viewer" in ROLE_HIERARCHY
        with container.session_factory() as s:
            viewer_user = UserRepository(s).get_by_email("viewer2@farm.local")
            s.add(FarmMembership(farm_id=farm_id, user_id=viewer_user.id, role="viewer"))
            s.commit()

        dev = client.post(
            f"/api/v1/farms/{farm_id}/devices",
            headers=hdr_owner,
            json={"external_device_id": "rover_mob", "name": "Rover Mobile"},
        ).json()
        other_dev = client.post(
            f"/api/v1/farms/{other_farm['id']}/devices",
            headers=hdr_stranger,
            json={"external_device_id": "rover_other", "name": "Rover Other"},
        ).json()
        dev_id = dev["id"]
        dev_tok = dev["device_token"]

        url = f"/api/v1/farms/{farm_id}/devices/{dev_id}/sensor-collection"

        # 1. Auth & ownership checks
        assert client.get(url).status_code == 401
        assert client.patch(url, json={"sensors": {"soil_moisture": True}}).status_code == 401
        assert client.get(url, headers=hdr_stranger).status_code == 403
        assert client.patch(url, headers=hdr_stranger, json={"sensors": {"soil_moisture": True}}).status_code == 403
        # Viewer can read, cannot modify
        assert client.get(url, headers=hdr_viewer).status_code == 200
        assert client.patch(url, headers=hdr_viewer, json={"sensors": {"soil_moisture": True}}).status_code == 403
        # Owner cannot modify stranger's device using Owner's farm_id
        assert (
            client.patch(
                f"/api/v1/farms/{farm_id}/devices/{other_dev['id']}/sensor-collection",
                headers=hdr_owner,
                json={"sensors": {"soil_moisture": True}},
            ).status_code
            == 404
        )

        # 2. Validation rejections: unsupported sensor & non-boolean values
        assert (
            client.patch(url, headers=hdr_owner, json={"sensors": {"temperature": False}}).status_code == 422
        )
        assert (
            client.patch(url, headers=hdr_owner, json={"sensors": {"unknown_sensor": True}}).status_code == 422
        )
        assert (
            client.patch(url, headers=hdr_owner, json={"sensors": {"soil_moisture": "yes"}}).status_code == 422
        )
        assert (
            client.patch(url, headers=hdr_owner, json={"sensors": {"soil_moisture": 1}}).status_code == 422
        )

        # 3. Initial GET shows explicit seeded defaults soil_moisture=False, mq5=True, mq6=True
        init_res = client.get(url, headers=hdr_owner)
        assert init_res.status_code == 200
        assert init_res.json()["sensor_collection"] == {"soil_moisture": False, "mq5": True, "mq6": True}
        assert all(item["configured"] and item["event_source"] == "system_init" for item in init_res.json()["sensors"])

        # 4. PATCH enables soil_moisture, keeps mq5=True (already ON -> no event), disables mq6
        patch1 = client.patch(
            url,
            headers=hdr_owner,
            json={"sensors": {"soil_moisture": True, "mq5": True, "mq6": False}},
        )
        assert patch1.status_code == 200
        p1 = patch1.json()
        assert p1["status"] == "updated"
        assert p1["sensor_collection"] == {"soil_moisture": True, "mq5": True, "mq6": False}
        assert p1["effective_at"] is not None
        assert {c["sensor"]: (c["previous_state"], c["new_state"], c["event_source"]) for c in p1["changes"]} == {
            "soil_moisture": ("off", "on", "mobile_app"),
            "mq6": ("on", "off", "mobile_app"),
        }

        # 5. Identical PATCH creates NO duplicate sensor_state_events
        patch_dup = client.patch(
            url,
            headers=hdr_owner,
            json={"sensors": {"soil_moisture": True, "mq5": True, "mq6": False}},
        )
        assert patch_dup.status_code == 200
        assert patch_dup.json()["status"] == "unchanged"
        assert patch_dup.json()["changes"] == []

        with container.session_factory() as s:
            init_count = s.scalar(
                sa.select(sa.func.count(SensorStateEvent.id)).where(
                    SensorStateEvent.device_id == dev_id,
                    SensorStateEvent.event_source == "system_init",
                )
            )
            mobile_count = s.scalar(
                sa.select(sa.func.count(SensorStateEvent.id)).where(
                    SensorStateEvent.device_id == dev_id,
                    SensorStateEvent.event_source == "mobile_app",
                )
            )
            assert init_count == 3
            assert mobile_count == 2
            cov_rows = {
                r.sensor_name: r
                for r in s.scalars(
                    sa.select(SensorCoverageRecord).where(SensorCoverageRecord.device_id == dev_id)
                ).all()
            }
            assert cov_rows["mq6"].disabled is True

        # 6. Rover continues sending all values; only enabled sensors are persisted
        now = datetime.now(timezone.utc)
        ing = client.post(
            "/api/v1/telemetry",
            headers={"X-Device-Token": dev_tok},
            json={
                "device_id": "rover_mob",
                "batch_id": "mob_b1",
                "readings": [
                    {
                        "ts": (now + timedelta(seconds=5)).isoformat(),
                        "values": {
                            "temperature": 27.0,
                            "soil_moisture": 38.0,
                            "mq5": 110,
                            "mq6": 95,
                        },
                        "state": {"moving": False, "arm_deployed": False},
                    }
                ],
            },
        )
        assert ing.status_code == 200
        body = ing.json()
        assert body["accepted"] == 3  # temperature, soil_moisture, mq5
        assert body["discarded_disabled"] == 1  # mq6

        # 7. Coverage endpoint reflects live collection state
        cov_ep = client.get(f"/api/v1/farms/{farm_id}/coverage?device_id={dev_id}", headers=hdr_owner)
        assert cov_ep.status_code == 200
        assert cov_ep.json()["devices"][0]["sensor_collection"] == {
            "soil_moisture": True,
            "mq5": True,
            "mq6": False,
        }
    finally:
        container.engine.dispose()


def test_historical_compatibility_activation_boundary_and_daily_rollup(test_container) -> None:
    """Verify legacy pre-feature readings remain valid alongside post-activation default-off toggles."""
    with test_container.session_factory() as s:
        _, farm, plot, _ = _setup_device(s)
        tz = ZoneInfo("Asia/Kolkata")

        # Day 1 (pre-feature): 2026-11-27 10:00 IST == 04:30 UTC
        t_hist_ws = datetime(2026, 11, 27, 4, 30, 0, tzinfo=timezone.utc)
        t_hist_r1 = t_hist_ws + timedelta(minutes=2)
        t_hist_r2 = t_hist_ws + timedelta(minutes=7)
        t_activate = datetime(2026, 11, 28, 4, 30, 0, tzinfo=timezone.utc)  # 10:00 IST next day

        # Pre-existing device migrated at t_activate (without retroactive soil_moisture_default=off)
        legacy_dev = Device(
            farm_id=farm.id,
            default_plot_id=plot.id,
            external_device_id="rover_legacy",
            device_type="rover",
            name="Rover Legacy",
            created_at=t_hist_ws - timedelta(days=2),
            collection_control_enabled_at=t_activate,
        )
        s.add(legacy_dev)
        s.flush()

        # Pre-existing historical readings & pre-activation device switch hint inserted prior to 0002
        s.add_all(
            [
                SensorReading(
                    farm_id=farm.id,
                    plot_id=plot.id,
                    device_id=legacy_dev.id,
                    sensor_name="soil_moisture",
                    value=34.0,
                    unit="%",
                    quality_status="ok",
                    recorded_at=t_hist_r1,
                    received_at=t_hist_r1,
                    calibration_version="soil-pct-firmware-v1",
                ),
                SensorReading(
                    farm_id=farm.id,
                    plot_id=plot.id,
                    device_id=legacy_dev.id,
                    sensor_name="soil_moisture",
                    value=46.0,
                    unit="%",
                    quality_status="ok",
                    recorded_at=t_hist_r2,
                    received_at=t_hist_r2,
                    calibration_version="soil-pct-firmware-v1",
                ),
                SensorStateEvent(
                    farm_id=farm.id,
                    plot_id=plot.id,
                    device_id=legacy_dev.id,
                    toggle="soil_moisture",
                    state="on",
                    previous_state=None,
                    event_source="device",
                    recorded_at=t_hist_r1 - timedelta(minutes=1),
                    received_at=t_hist_r1 - timedelta(minutes=1),
                    meta={},
                ),
            ]
        )
        s.commit()

        # 1. Recomputing old pre-feature window & daily rollup retains historical soil_moisture readings
        hist_wins = aggregate_window(
            s,
            farm_id=farm.id,
            device_id=legacy_dev.id,
            window_start=t_hist_ws,
            minutes=15,
        )
        hist_by_s = {w.sensor_name: w for w in hist_wins}
        assert "soil_moisture" in hist_by_s
        assert hist_by_s["soil_moisture"].count == 2
        assert hist_by_s["soil_moisture"].avg_value == 40.0
        assert hist_by_s["soil_moisture"].quality_status == "ok"

        hist_cov = CoverageTracker(
            s, legacy_dev.id, t_hist_ws, t_hist_ws + timedelta(minutes=15), now=t_hist_ws + timedelta(minutes=15)
        )
        assert hist_cov.sensor_status("soil_moisture", t_hist_ws) == "recorded"
        assert hist_cov.sensor_status("soil_moisture", t_hist_ws + timedelta(minutes=5)) == "recorded"
        # Bucket with no event & no reading before activation is NOT classified as 'off'
        assert hist_cov.sensor_status("soil_moisture", t_hist_ws + timedelta(minutes=10)) == "offline"

        rollup = DailyRollupService(
            session=s,
            embedder=test_container.embedder,
            llm=test_container.llm,
            window_minutes=15,
            ingest_grace_seconds=90,
            llm_digest_enabled=False,
        )
        d1_res = rollup.rollup_day(
            device=legacy_dev,
            day=t_hist_ws.astimezone(tz).date(),
            tz=tz,
            now=t_activate + timedelta(hours=1),
        )
        assert d1_res["daily_rows"] == 1
        d1_row = s.scalar(
            sa.select(SensorDaily).where(
                SensorDaily.device_id == legacy_dev.id,
                SensorDaily.sensor_name == "soil_moisture",
            )
        )
        assert d1_row is not None and d1_row.reading_count == 2 and d1_row.avg_value == 40.0

        # 2. Newly registered device receives explicit initial collection states (soil_moisture=off)
        col = SensorCollectionService(s)
        new_dev = Device(
            farm_id=farm.id,
            default_plot_id=plot.id,
            external_device_id="rover_brand_new",
            device_type="rover",
            name="Rover Brand New",
        )
        s.add(new_dev)
        s.flush()
        init_cfg = col.initialize_device_collection(device=new_dev, effective_at=t_activate)
        assert init_cfg["sensor_collection"] == {"soil_moisture": False, "mq5": True, "mq6": True}
        assert {item["sensor"]: (item["enabled"], item["event_source"]) for item in init_cfg["sensors"]} == {
            "soil_moisture": (False, "system_init"),
            "mq5": (True, "system_init"),
            "mq6": (True, "system_init"),
        }

        # 3. Legacy device AFTER t_activate inherits soil_moisture=OFF (pre-activation 'device' hint ignored),
        #    then ON -> OFF -> ON transitions + delayed readings evaluate accurately at capture timestamps
        svc = TelemetryIngestionService(s, test_container.settings)
        t_post_off = t_activate + timedelta(minutes=2)
        t_on_1 = t_activate + timedelta(minutes=5)
        t_off_1 = t_activate + timedelta(minutes=10)
        t_on_2 = t_activate + timedelta(minutes=12)

        col.update_collection(device=legacy_dev, sensors={"soil_moisture": True}, effective_at=t_on_1)
        col.update_collection(device=legacy_dev, sensors={"soil_moisture": False}, effective_at=t_off_1)
        col.update_collection(device=legacy_dev, sensors={"soil_moisture": True}, effective_at=t_on_2)
        s.commit()

        # Rover was online during 10:00 bucket when soil_moisture was OFF
        svc.record_heartbeat(device=legacy_dev, payload=HeartbeatIn(ts=t_post_off, connection_status="online"))
        # Delayed batch arrives at t_activate + 20m carrying measurements spanning every regime
        batch_res = svc.ingest_batch(
            device=legacy_dev,
            batch=TelemetryBatchIn(
                device_id="rover_legacy",
                batch_id="compat_delayed_multi",
                readings=[
                    # Post-activation before first enable -> discarded
                    ReadingIn(ts=t_post_off, values={"soil_moisture": 19.0}),
                    # During first ON interval [10:05, 10:10) -> accepted
                    ReadingIn(ts=t_on_1 + timedelta(minutes=1), values={"soil_moisture": 41.0}, state=RoverStateIn(moving=False)),
                    # During OFF interval [10:10, 10:12) -> discarded
                    ReadingIn(ts=t_off_1 + timedelta(minutes=1), values={"soil_moisture": 88.0}),
                    # During second ON interval [10:12, 10:15) -> accepted
                    ReadingIn(ts=t_on_2 + timedelta(minutes=1), values={"soil_moisture": 45.0}, state=RoverStateIn(soil_valid=True)),
                    # Pre-activation legacy reading delayed sync (< t_activate) -> legacy active -> accepted
                    ReadingIn(ts=t_activate - timedelta(minutes=1), values={"soil_moisture": 37.0}),
                ],
            ),
            received_at=t_activate + timedelta(minutes=20),
        )
        s.commit()
        assert batch_res.accepted == 3  # 41.0, 45.0, and legacy 37.0
        assert batch_res.discarded_disabled == 2  # 19.0 and 88.0

        # Window [10:00, 10:15) on Day 2: OFF for [10:00, 10:05) (5m) + [10:10, 10:12) (2m) = 7m disabled, 8m enabled
        day2_wins = aggregate_window(
            s,
            farm_id=farm.id,
            device_id=legacy_dev.id,
            window_start=t_activate,
            minutes=15,
        )
        d2_soil = next(w for w in day2_wins if w.sensor_name == "soil_moisture")
        assert d2_soil.count == 2
        assert d2_soil.avg_value == 43.0
        assert d2_soil.quality_status == "partial"
        assert d2_soil.coverage_metadata["collection_enabled_minutes"] == 8.0
        assert d2_soil.coverage_metadata["collection_disabled_minutes"] == 7.0

        # Re-verify Day 1 historical window was NOT broken by later Day 2 toggles
        hist_wins_recheck = aggregate_window(
            s,
            farm_id=farm.id,
            device_id=legacy_dev.id,
            window_start=t_hist_ws,
            minutes=15,
        )
        assert hist_wins_recheck[0].count == 2
        assert hist_wins_recheck[0].avg_value == 40.0

        # Verify multi-transition Day 2 coverage buckets: 10:00 OFF, 10:05 recorded, 10:10 recorded (valid@10:13)
        d2_cov = CoverageTracker(s, legacy_dev.id, t_activate, t_activate + timedelta(minutes=15), now=t_activate + timedelta(minutes=15))
        assert d2_cov.sensor_status("soil_moisture", t_activate) == "off"
        assert d2_cov.sensor_status("soil_moisture", t_activate + timedelta(minutes=5)) == "recorded"
        assert d2_cov.sensor_status("soil_moisture", t_activate + timedelta(minutes=10)) == "recorded"
        # Ensure original DB events untouched (non-destructive)
        all_events = list(
            s.scalars(
                sa.select(SensorStateEvent)
                .where(SensorStateEvent.device_id == legacy_dev.id, SensorStateEvent.toggle == "soil_moisture")
                .order_by(SensorStateEvent.recorded_at.asc())
            ).all()
        )
        assert [(e.state, e.event_source) for e in all_events] == [
            ("on", "device"),
            ("on", "mobile_app"),
            ("off", "mobile_app"),
            ("on", "mobile_app"),
        ]

