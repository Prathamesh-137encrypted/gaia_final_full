"""Ingestion filter rules (docs/CONTRACTS.md section 4), using the worked example."""

import sqlalchemy as sa
from datetime import timedelta

from app.db.models import Device, DeviceSwitch, RoverSession, SensorReading, SensorStateEvent
from app.ingestion.telemetry import process_frame, set_desired

from .helpers import BASE, add_device, backdate_device, device_headers, frame, register


def make_device(client, db, phone="9100000001", username="ingest1"):
    reg = register(client, phone=phone, username=username)
    dev = add_device(client, reg)
    backdate_device(db, dev["device_id"])
    return reg, dev, db.get(Device, dev["device_id"])


def stored(db, sensor=None):
    q = sa.select(SensorReading.sensor, SensorReading.value, SensorReading.ts).order_by(SensorReading.ts, SensorReading.sensor)
    if sensor:
        q = q.where(SensorReading.sensor == sensor)
    return list(db.execute(q))


def test_first_frame_worked_example(client, db):
    """soil toggle off => soil discarded; MQ6 warming up => discarded; MQ5 off; distance never stored."""
    _, _, device = make_device(client, db)
    set_desired(db, device, "mq6", True, BASE - timedelta(seconds=1))
    res = process_frame(db, device, frame(101, mq6=212, mq6_en=True), BASE + timedelta(seconds=1))
    db.commit()
    assert res == {"ok": True, "stored": 2, "mq5": 0, "mq6": 1, "soil": 0}
    assert {r[0] for r in stored(db)} == {"temperature", "humidity"}
    assert "distance_cm" not in {r[0] for r in stored(db)}


def test_mq_stored_only_after_warmup(client, db):
    _, _, device = make_device(client, db)
    set_desired(db, device, "mq6", True, BASE)
    process_frame(db, device, frame(1, mq6=300, mq6_en=True), BASE)
    process_frame(db, device, frame(2, mq6=301, mq6_en=True), BASE + timedelta(seconds=119))
    process_frame(db, device, frame(3, mq6=302, mq6_en=True), BASE + timedelta(seconds=120))
    process_frame(db, device, frame(4, mq6=303, mq6_en=True), BASE + timedelta(seconds=121))
    db.commit()
    assert [r[1] for r in stored(db, "mq6")] == [302.0, 303.0]


def test_mq_not_stored_when_device_reports_disabled_or_raw_null(client, db):
    _, _, device = make_device(client, db)
    set_desired(db, device, "mq5", True, BASE)  # app wants it on, but the Nano reports the MOSFET off
    process_frame(db, device, frame(1, mq5=500, mq5_en=False), BASE + timedelta(seconds=500))
    process_frame(db, device, frame(2, mq5=None, mq5_en=True), BASE + timedelta(seconds=501))  # enabled, no value
    process_frame(db, device, frame(3, mq5=400, mq5_en=True), BASE + timedelta(seconds=700))  # past warm-up
    db.commit()
    assert [r[1] for r in stored(db, "mq5")] == [400.0]


def test_soil_stored_only_while_toggle_on_with_calibration(client, db):
    _, _, device = make_device(client, db)
    process_frame(db, device, frame(1, soil=450), BASE)
    assert stored(db, "soil_moisture") == []
    set_desired(db, device, "soil_moisture", True, BASE + timedelta(seconds=10))
    res = process_frame(db, device, frame(2, soil=450), BASE + timedelta(seconds=11))
    assert res["soil"] == 1
    adc = stored(db, "soil_moisture_adc")
    pct = stored(db, "soil_moisture")
    assert adc[0][1] == 450.0 and pct[0][1] == 50.0  # (620-450)/(620-280)*100
    process_frame(db, device, frame(3, soil=900), BASE + timedelta(seconds=12))  # drier than dry cal => clamped 0 %
    process_frame(db, device, frame(4, soil=100), BASE + timedelta(seconds=13))  # wetter than wet cal => clamped 100 %
    assert [r[1] for r in stored(db, "soil_moisture")] == [50.0, 0.0, 100.0]
    process_frame(db, device, frame(5, soil=2000), BASE + timedelta(seconds=14))  # impossible ADC value
    assert len(stored(db, "soil_moisture")) == 3
    set_desired(db, device, "soil_moisture", False, BASE + timedelta(seconds=20))
    process_frame(db, device, frame(6, soil=450), BASE + timedelta(seconds=21))
    assert len(stored(db, "soil_moisture")) == 3


def test_nan_null_and_out_of_range_values_rejected(client, db):
    _, _, device = make_device(client, db)
    nan = float("nan")
    process_frame(db, device, frame(1, temp=nan, hum=None), BASE)
    process_frame(db, device, frame(2, temp=-50.0, hum=120.0), BASE + timedelta(seconds=1))
    process_frame(db, device, frame(3, temp="bad", hum=True), BASE + timedelta(seconds=2))
    assert stored(db) == []
    process_frame(db, device, frame(4, temp=21.5, hum=55.0), BASE + timedelta(seconds=3))
    assert {r[0]: r[1] for r in stored(db)} == {"temperature": 21.5, "humidity": 55.0}


def test_duplicate_seq_is_ignored(client, db):
    _, _, device = make_device(client, db)
    first = process_frame(db, device, frame(7), BASE)
    dup = process_frame(db, device, frame(7), BASE + timedelta(seconds=1))
    assert first["stored"] == 2 and dup["stored"] == 0 and dup.get("duplicate") is True
    assert len(stored(db)) == 2
    reboot = process_frame(db, device, frame(1), BASE + timedelta(seconds=2))  # device reboot: seq restarts
    assert reboot["stored"] == 2


def test_same_second_does_not_duplicate_rows(client, db):
    _, _, device = make_device(client, db)
    process_frame(db, device, frame(1), BASE)
    again = process_frame(db, device, frame(2), BASE)  # different seq, same second: unique constraint
    assert again["stored"] == 0 and len(stored(db)) == 2


def test_unknown_keys_ignored_and_drive_extras_only_live(client, db):
    _, _, device = make_device(client, db)
    res = process_frame(db, device, frame(1, obstacle=1, drive_l=120, drive_r=-120, mystery="x", nested={"a": 1}), BASE)
    db.commit()
    assert res["ok"] is True and res["stored"] == 2
    assert {r[0] for r in stored(db)} == {"temperature", "humidity"}  # never obstacle / drive_* / distance
    db.refresh(device)
    assert device.live["obstacle"] is True and device.live["drive_l"] == 120 and device.live["drive_r"] == -120
    assert device.live["driving"] is True and device.live["distance_cm"] == 84.0
    process_frame(db, device, frame(2, obstacle=0, drive_l=0, drive_r=0), BASE + timedelta(seconds=1))
    db.refresh(device)
    assert device.live["driving"] is False and device.live["obstacle"] is False


def test_mq_flag_changes_create_state_events_and_reset_enabled_since(client, db):
    _, _, device = make_device(client, db)
    set_desired(db, device, "mq5", True, BASE)
    process_frame(db, device, frame(1, mq5_en=False), BASE)  # first report 'off' matches the initial off event
    process_frame(db, device, frame(2, mq5_en=True, mq5=250), BASE + timedelta(seconds=5))
    process_frame(db, device, frame(3, mq5_en=False), BASE + timedelta(seconds=200))
    process_frame(db, device, frame(4, mq5_en=True, mq5=260), BASE + timedelta(seconds=300))
    db.commit()
    events = list(db.scalars(sa.select(SensorStateEvent).where(
        SensorStateEvent.device_id == device.id, SensorStateEvent.toggle == "mq5").order_by(SensorStateEvent.ts, SensorStateEvent.id)))
    assert [(e.state, e.source) for e in events] == [("off", "app"), ("on", "device"), ("off", "device"), ("on", "device")]
    sw = db.get(DeviceSwitch, (device.id, "mq5"))
    assert sw.reported is True and sw.enabled_since == BASE + timedelta(seconds=300)  # warm-up restarted


def test_session_open_and_gap_closes_it(client, db):
    _, _, device = make_device(client, db)
    process_frame(db, device, frame(1), BASE)
    process_frame(db, device, frame(2), BASE + timedelta(minutes=9))  # 9 min < 10 min gap: same session
    process_frame(db, device, frame(3), BASE + timedelta(minutes=30))  # > 10 min: new session
    db.commit()
    sessions = list(db.scalars(sa.select(RoverSession).order_by(RoverSession.started_at)))
    assert len(sessions) == 2
    assert sessions[0].status == "closed" and sessions[0].ended_at == BASE + timedelta(minutes=9)
    assert sessions[1].status == "open" and sessions[1].started_at == BASE + timedelta(minutes=30)


def test_all_sensors_off_frame_still_counts_as_heartbeat(client, db):
    _, _, device = make_device(client, db)
    process_frame(db, device, frame(1, temp=None, hum=None), BASE)
    db.commit()
    assert stored(db) == []
    assert db.scalars(sa.select(RoverSession)).one().status == "open"
    assert db.execute(sa.text("SELECT frames FROM rover_heartbeats")).scalar() == 1


# ---- the HTTP endpoint ------------------------------------------------------------

def test_telemetry_endpoint_auth_unknown_keys_and_ip(client, db):
    _, dev, device = make_device(client, db)
    body = frame(1, extra_future_field=[1, 2, 3], obstacle=0, drive_l=0, drive_r=0)
    assert client.post("/api/telemetry", json=body).status_code == 401
    assert client.post("/api/telemetry", json=body, headers={"X-Device-Key": "wrong"}).status_code == 401
    r = client.post("/api/telemetry", json=body, headers=device_headers(dev))
    assert r.status_code == 200
    out = r.json()
    assert out["ok"] is True and out["stored"] == 2 and (out["mq5"], out["mq6"], out["soil"]) == (0, 0, 0)
    db.refresh(device)
    assert device.last_ip == "testclient" and device.last_ip_at is not None  # request.client.host recorded
    assert device.last_seen is not None


def test_telemetry_default_device_when_key_not_required(client, db, monkeypatch):
    from app.config import reset_settings
    _, dev, device = make_device(client, db)
    monkeypatch.setenv("DEVICE_REQUIRE_KEY", "false")
    monkeypatch.setenv("DEFAULT_DEVICE_ID", dev["device_id"])
    reset_settings()
    try:
        assert client.post("/api/telemetry", json=frame(1)).status_code == 200
    finally:
        monkeypatch.undo()
        reset_settings()
    assert client.post("/api/telemetry", json=frame(2)).status_code == 401  # required again


def test_last_ip_updated_by_every_device_endpoint(client, db):
    _, dev, device = make_device(client, db)
    from .helpers import jpeg_bytes
    assert client.get("/api/camera/command", headers=device_headers(dev)).text == "0"
    db.refresh(device)
    first = device.last_ip_at
    assert device.last_ip == "testclient" and first is not None
    r = client.post("/api/camera/low", content=jpeg_bytes(), headers=device_headers(dev))
    assert r.status_code == 200
    db.expire_all()
    assert db.get(Device, device.id).last_ip_at >= first
