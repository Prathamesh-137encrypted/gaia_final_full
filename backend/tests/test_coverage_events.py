"""Coverage statuses beyond the worked example (offline / no_reading / unknown) and anomaly event chunks."""

from datetime import timedelta

import sqlalchemy as sa

from app import scheduler
from app.core.security import hash_device_key
from app.db.models import Device, Farm, KnowledgeChunk, SensorCoverage, SensorReading
from app.ingestion.aggregate import due_dirty_windows
from app.ingestion.telemetry import process_frame, set_desired

from .helpers import BASE, add_device, backdate_device, frame, register


def setup_device(client, db, phone="9300000001", username="cov1"):
    reg = register(client, phone=phone, username=username)
    dev = add_device(client, reg)
    backdate_device(db, dev["device_id"])
    return db.get(Device, dev["device_id"])


def cov(db, device, sensor, minute):
    return db.scalars(sa.select(SensorCoverage).where(
        SensorCoverage.device_id == device.id, SensorCoverage.sensor == sensor,
        SensorCoverage.bucket_start == BASE + timedelta(minutes=minute))).one()


def test_offline_bucket_inside_a_session(client, db):
    device = setup_device(client, db)
    set_desired(db, device, "mq6", True, BASE - timedelta(seconds=1))
    set_desired(db, device, "soil_moisture", True, BASE - timedelta(seconds=1))
    for i in range(100):  # bucket 0 data
        process_frame(db, device, frame(i + 1, mq6=250, mq6_en=True, soil=450), BASE + timedelta(seconds=i))
    for i in range(11):  # bucket 2 data; bucket 1 (07:05-07:10) has no frame at all, 590 s < 10 min => same session
        process_frame(db, device, frame(200 + i, mq6=250, mq6_en=True, soil=450), BASE + timedelta(seconds=690 + i))
    db.commit()
    scheduler.run_once(now=BASE + timedelta(hours=2), embed=False)
    for sensor in ("humidity", "temperature", "mq6", "soil_moisture"):
        c = cov(db, device, sensor, 5)
        assert c.status == "offline" and c.readings == 0 and c.expected == 300, sensor
    assert cov(db, device, "humidity", 0).status == "recorded"
    assert cov(db, device, "humidity", 10).status == "recorded"
    assert cov(db, device, "mq5", 5).status == "off"  # an off toggle stays 'off', even with the rover disconnected


def test_no_reading_while_mq_warms_up(client, db):
    device = setup_device(client, db, "9300000002", "cov2")
    for i in range(100):
        process_frame(db, device, frame(i + 1, mq6_en=False), BASE + timedelta(seconds=i))
    set_desired(db, device, "mq6", True, BASE + timedelta(seconds=689))
    for i in range(11):  # MQ6 reported on at 07:11:30; still warming at the end of the data
        process_frame(db, device, frame(200 + i, mq6=260, mq6_en=True), BASE + timedelta(seconds=690 + i))
    db.commit()
    scheduler.run_once(now=BASE + timedelta(hours=2), embed=False)
    c = cov(db, device, "mq6", 10)
    assert (c.status, c.readings, c.expected) == ("no_reading", 0, 0)
    assert db.scalar(sa.select(sa.func.count()).select_from(SensorReading).where(SensorReading.sensor == "mq6")) == 0


def test_unknown_when_no_switch_information(client, db):
    reg = register(client, phone="9300000003", username="cov3")
    farm = db.scalars(sa.select(Farm)).one()
    device = Device(id="legacy-01", farm_id=farm.id, name="old firmware", key_hash=hash_device_key("k"), created_at=BASE)
    db.add(device)
    db.commit()  # no initial switch events: nothing is known about the toggles
    for i in range(30):
        process_frame(db, device, frame(i + 1), BASE + timedelta(seconds=i))
    db.commit()
    scheduler.run_once(now=BASE + timedelta(hours=2), embed=False)
    assert cov(db, device, "humidity", 0).status == "recorded"
    for sensor in ("soil_moisture", "mq5", "mq6"):
        assert cov(db, device, sensor, 0).status == "unknown", sensor


# ---- anomaly events ----------------------------------------------------------------------------------

def put(db, device, sensor, minute, values, step=1):
    """Raw readings for one 5-minute window starting at BASE+minute."""
    t0 = BASE + timedelta(minutes=minute)
    rows = [{"farm_id": device.farm_id, "device_id": device.id, "sensor": sensor, "ts": t0 + timedelta(seconds=i * step),
             "value": v, "received_at": t0} for i, v in enumerate(values)]
    db.execute(sa.insert(SensorReading), rows)
    from app.db.models import DirtyWindow
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    db.execute(pg_insert(DirtyWindow).values(device_id=device.id, window_start=t0, marked_at=t0)
               .on_conflict_do_nothing())
    db.commit()


def events(db):
    return list(db.scalars(sa.select(KnowledgeChunk).where(KnowledgeChunk.source_type == "sensor_event")
                           .order_by(KnowledgeChunk.time_start)))


def close_all(db):
    scheduler.run_once(now=BASE + timedelta(hours=3), embed=False)


def test_gas_high_event(client, db):
    device = setup_device(client, db, "9300000010", "ev1")
    for m in (0, 5, 10):
        put(db, device, "mq6", m, [210 + (i % 5) for i in range(30)])
    put(db, device, "mq6", 15, [520 + i for i in range(30)])  # max 549 >= 500
    close_all(db)
    ev = events(db)
    assert len(ev) == 1
    e = ev[0]
    assert e.meta["type"] == "gas_high" and e.meta["sensor"] == "mq6" and e.time_start == BASE + timedelta(minutes=15)
    assert e.content.startswith("Event, 28 Nov 2026 07:") and "MQ6 gas index high, peak 549 (relative index, not ppm)" in e.content
    assert "baseline about 212" in e.content
    assert e.source_id == f"event:{device.id}:mq6:2026-11-28T01:45:00Z"


def test_gas_spike_needs_a_baseline_and_a_100_point_jump(client, db):
    device = setup_device(client, db, "9300000011", "ev2")
    for m in (0, 5, 10):
        put(db, device, "mq5", m, [200] * 30)
    put(db, device, "mq5", 15, [335] * 30)  # +135 over the 200 baseline, max 335 >= 300, below the 500 'high' mark
    close_all(db)
    ev = events(db)
    assert len(ev) == 1 and ev[0].meta["type"] == "gas_spike" and "rose sharply" in ev[0].content


def test_no_event_without_enough_baseline_or_jump(client, db):
    device = setup_device(client, db, "9300000012", "ev3")
    put(db, device, "mq6", 0, [200] * 30)
    put(db, device, "mq6", 5, [200] * 30)
    put(db, device, "mq6", 10, [420] * 30)  # only two baseline windows => cannot call it a spike
    put(db, device, "mq5", 0, [300] * 30)
    put(db, device, "mq5", 5, [300] * 30)
    put(db, device, "mq5", 10, [300] * 30)
    put(db, device, "mq5", 15, [380] * 30)  # +80 only
    close_all(db)
    assert events(db) == []


def test_consecutive_high_windows_produce_one_event(client, db):
    device = setup_device(client, db, "9300000013", "ev4")
    for m in (0, 5, 10):
        put(db, device, "mq6", m, [200] * 30)
    put(db, device, "mq6", 15, [600] * 30)
    put(db, device, "mq6", 20, [610] * 30)
    close_all(db)
    assert len(events(db)) == 1


def test_very_humid_needs_two_consecutive_windows(client, db):
    device = setup_device(client, db, "9300000014", "ev5")
    put(db, device, "humidity", 0, [90.0] * 30)
    close_all(db)
    assert events(db) == []
    put(db, device, "humidity", 5, [91.0] * 30)
    close_all(db)
    ev = events(db)
    assert len(ev) == 1 and ev[0].meta["type"] == "very_humid"


def test_heat_and_dry_soil_events(client, db):
    device = setup_device(client, db, "9300000015", "ev6")
    put(db, device, "temperature", 0, [36.0] * 15 + [39.2] * 15)
    put(db, device, "soil_moisture", 0, [20.0] * 30)
    put(db, device, "soil_moisture", 5, [18.0] * 30)  # second dry window the same day: no second event
    close_all(db)
    types = sorted(e.meta["type"] for e in events(db))
    assert types == ["heat", "soil_dry"]
    heat = next(e for e in events(db) if e.meta["type"] == "heat")
    assert "39.2°C" in heat.content


def test_late_data_re_marks_and_re_aggregates(client, db):
    from app.ingestion.aggregate import clear_dirty
    from app.db.models import DirtyWindow, SensorWindow
    device = setup_device(client, db, "9300000016", "late1")
    put(db, device, "humidity", 0, [60.0] * 10)
    close_all(db)
    w = db.scalars(sa.select(SensorWindow).where(SensorWindow.sensor == "humidity")).one()
    assert w.count == 10
    # a stored-and-forwarded batch arrives late for the closed window
    t0 = BASE + timedelta(minutes=0, seconds=100)
    db.execute(sa.insert(SensorReading), [{"farm_id": device.farm_id, "device_id": device.id, "sensor": "humidity",
                                           "ts": t0 + timedelta(seconds=i), "value": 70.0, "received_at": t0} for i in range(5)])
    db.execute(sa.insert(DirtyWindow).values(device_id=device.id, window_start=BASE, marked_at=BASE + timedelta(hours=5)))
    db.commit()
    close_all(db)
    db.expire_all()
    w = db.scalars(sa.select(SensorWindow).where(SensorWindow.sensor == "humidity")).one()
    assert w.count == 15 and w.sum_value == 10 * 60.0 + 5 * 70.0 and w.max_value == 70.0


def test_dirty_flag_survives_if_marked_again_during_aggregation(client, db):
    from app.ingestion.aggregate import clear_dirty
    from app.db.models import DirtyWindow
    device = setup_device(client, db, "9300000017", "late2")
    put(db, device, "humidity", 0, [60.0] * 10)
    d = due_dirty_windows(db, BASE + timedelta(hours=1))[0]
    # new data re-marks the window (a later marked_at) between selection and clear
    from app.db.session import SessionLocal
    other = SessionLocal()  # the ingestion path uses its own session, so this session's copy of `d` stays stale
    other.execute(sa.update(DirtyWindow).where(DirtyWindow.device_id == device.id)
                  .values(marked_at=BASE + timedelta(hours=2)))
    other.commit()
    other.close()
    clear_dirty(db, d)
    db.commit()
    assert db.scalar(sa.select(sa.func.count()).select_from(DirtyWindow)) == 1
