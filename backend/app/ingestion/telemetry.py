"""Rover frame ingestion (docs/CONTRACTS.md section 4).

The Nano emits one JSON frame per second. Filter rules:
 * DHT11 (temperature, humidity): stored when not null and in range.
 * mq5 / mq6: stored only when the device REPORTS the MOSFET enabled, warm-up has passed and raw is not null.
 * soil: stored only while the backend-side "probe in soil" toggle is on (adc + calibrated percentage).
 * distance_cm: never stored (live status only).
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core.sensors import TOGGLES, in_range, soil_percent
from ..core.timeutil import floor_bucket, floor_second, iso, utcnow
from ..db.models import (
    Device, DeviceSwitch, DirtyWindow, RoverHeartbeat, RoverSession, SensorReading, SensorStateEvent,
)


def _num(v) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def ensure_switches(db: Session, device_id: str) -> dict[str, DeviceSwitch]:
    rows = {r.toggle: r for r in db.scalars(sa.select(DeviceSwitch).where(DeviceSwitch.device_id == device_id))}
    for t in TOGGLES:
        if t not in rows:
            rows[t] = DeviceSwitch(device_id=device_id, toggle=t, desired=False, reported=None)
            db.add(rows[t])
    db.flush()
    return rows


def init_device_switches(db: Session, device: Device) -> None:
    """New device: all toggles off, with an explicit initial 'off' state event so coverage says off, not unknown."""
    ensure_switches(db, device.id)
    ts = device.created_at or utcnow()
    for t in TOGGLES:
        db.add(SensorStateEvent(device_id=device.id, toggle=t, state="off", ts=ts, source="app"))
    db.flush()


def _add_event(db: Session, device_id: str, toggle: str, on: bool, ts: datetime, source: str) -> None:
    db.add(SensorStateEvent(device_id=device_id, toggle=toggle, state="on" if on else "off", ts=ts, source=source))


def _apply_reported(db: Session, device_id: str, sw: DeviceSwitch, reported: bool, now: datetime) -> None:
    if sw.reported is None:
        sw.reported, sw.reported_at = reported, now
        if reported:  # first report is "on": the initial off event exists from registration
            sw.enabled_since = now
            _add_event(db, device_id, sw.toggle, True, now, "device")
        return
    if sw.reported != reported:
        sw.reported, sw.reported_at = reported, now
        sw.enabled_since = now if reported else None
        _add_event(db, device_id, sw.toggle, reported, now, "device")
    elif reported and sw.enabled_since is None:
        sw.enabled_since = now


def set_desired(db: Session, device: Device, toggle: str, value: bool, now: datetime | None = None) -> None:
    """App changed a switch. Soil is backend-only (effective immediately); MQ waits for the device report."""
    now = floor_second(now or utcnow())
    sw = ensure_switches(db, device.id)[toggle]
    sw.desired, sw.desired_at = value, now
    if toggle == "soil_moisture" and sw.reported != value:
        sw.reported, sw.reported_at = value, now
        _add_event(db, device.id, toggle, value, now, "app")
    db.flush()


def switches_response(db: Session, device_id: str) -> dict[str, int]:
    sw = ensure_switches(db, device_id)
    return {
        "mq5": int(sw["mq5"].desired),
        "mq6": int(sw["mq6"].desired),
        "soil": int(sw["soil_moisture"].desired),
    }


def process_frame(db: Session, device: Device, body: dict, now: datetime | None = None) -> dict:
    """Validate, filter and store one telemetry frame. Returns the flat-int response for the ESP32."""
    s = get_settings()
    now = floor_second(now or utcnow())
    switches = ensure_switches(db, device.id)

    seq = body.get("seq")
    seq_i = int(seq) if isinstance(seq, (int, float)) and not isinstance(seq, bool) else None
    if seq_i is not None and device.last_seq is not None and seq_i == device.last_seq:
        device.last_seen = now
        db.flush()
        return {"ok": True, "stored": 0, "duplicate": True, **switches_response(db, device.id)}

    for toggle in ("mq5", "mq6"):
        rep = body.get(f"{toggle}_enabled")
        if isinstance(rep, bool):
            _apply_reported(db, device.id, switches[toggle], rep, now)

    rows: list[dict] = []

    def add(sensor: str, value: float | None) -> None:
        if value is not None and in_range(sensor, value):
            rows.append({"farm_id": device.farm_id, "device_id": device.id, "sensor": sensor, "ts": now,
                         "value": value, "received_at": now})

    add("temperature", _num(body.get("temp_c")))
    add("humidity", _num(body.get("humidity_pct")))
    warm = timedelta(seconds=s.mq_warmup_seconds)
    for toggle in ("mq5", "mq6"):
        sw = switches[toggle]
        if sw.reported is True and sw.enabled_since is not None and now >= sw.enabled_since + warm:
            add(toggle, _num(body.get(f"{toggle}_raw")))
    if switches["soil_moisture"].desired:
        raw = _num(body.get("soil_raw"))
        if raw is not None and 0 <= raw <= 1023:
            rows.append({"farm_id": device.farm_id, "device_id": device.id, "sensor": "soil_moisture_adc", "ts": now,
                         "value": raw, "received_at": now})
            pct = soil_percent(raw, device.soil_dry_raw, device.soil_wet_raw)
            rows.append({"farm_id": device.farm_id, "device_id": device.id, "sensor": "soil_moisture", "ts": now,
                         "value": pct, "received_at": now})

    stored = 0
    if rows:
        res = db.execute(
            pg_insert(SensorReading).values(rows)
            .on_conflict_do_nothing(index_elements=["device_id", "sensor", "ts"])
            .returning(SensorReading.id)
        )
        stored = len(res.all())
        if stored:
            ws = floor_bucket(now, s.window_minutes)
            db.execute(
                pg_insert(DirtyWindow).values(device_id=device.id, window_start=ws, marked_at=now)
                .on_conflict_do_update(index_elements=["device_id", "window_start"], set_={"marked_at": now})
            )

    bucket = floor_bucket(now, s.window_minutes)
    db.execute(
        pg_insert(RoverHeartbeat).values(device_id=device.id, bucket_start=bucket, last_seen=now, frames=1)
        .on_conflict_do_update(
            index_elements=["device_id", "bucket_start"],
            set_={"last_seen": now, "frames": RoverHeartbeat.frames + 1},
        )
    )
    _touch_session(db, device, now)

    # live-only values (never stored in sensor_readings); unknown JSON keys are ignored by construction
    dist = _num(body.get("distance_cm"))
    drive_l, drive_r = _num(body.get("drive_l")), _num(body.get("drive_r"))
    obstacle = _num(body.get("obstacle"))
    device.last_seen = now
    device.last_seq = seq_i
    device.live = {
        "distance_cm": dist, "frame_at": iso(now), "seq": seq_i,
        "obstacle": bool(obstacle) if obstacle is not None else None,
        "drive_l": int(drive_l) if drive_l is not None else None,
        "drive_r": int(drive_r) if drive_r is not None else None,
        "driving": bool((drive_l or 0) != 0 or (drive_r or 0) != 0),
        "mq5_enabled": body.get("mq5_enabled") if isinstance(body.get("mq5_enabled"), bool) else None,
        "mq6_enabled": body.get("mq6_enabled") if isinstance(body.get("mq6_enabled"), bool) else None,
    }
    db.flush()
    return {"ok": True, "stored": stored, **switches_response(db, device.id)}


def _touch_session(db: Session, device: Device, now: datetime) -> None:
    gap = timedelta(minutes=get_settings().session_gap_minutes)
    sess = db.scalars(
        sa.select(RoverSession).where(RoverSession.device_id == device.id, RoverSession.status == "open")
        .order_by(RoverSession.started_at.desc()).limit(1)
    ).first()
    if sess is not None and now - sess.last_data_at > gap:
        sess.status, sess.ended_at = "closed", sess.last_data_at
        sess = None
    if sess is None:
        db.add(RoverSession(farm_id=device.farm_id, device_id=device.id, started_at=now, last_data_at=now))
    elif now > sess.last_data_at:
        sess.last_data_at = now
