"""Home tiles and sensor series (compact, chart-ready)."""

from __future__ import annotations

from datetime import timedelta

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..core.sensors import HOME_SENSORS, SENSORS, STORED_SENSORS
from ..core.timeutil import RangeError, ensure_utc, get_tz, iso, parse_range, utcnow
from ..db.models import Diagnosis, FarmNote, RoverSession, User
from ..db.session import get_db
from ..ingestion.queries import (
    bucketize, coverage_segments, fetch_windows, latest_values, pick_bucket_seconds, weighted_stats,
)
from .deps import current_user, farm_device, user_farm

router = APIRouter(prefix="/api/v1", tags=["home"])


def _band(sensor: str, value: float) -> dict:
    b = SENSORS[sensor].band_for(value)
    return {"key": b.key, "tone": b.tone} if b else {"key": "none", "tone": "info"}


def _note(tiles: list[dict], has_device: bool) -> dict | None:
    by = {t["sensor"]: t for t in tiles}
    for s in ("mq5", "mq6"):
        if s in by and by[s]["band"]["key"] == "high":
            return {"key": "gas_high", "params": {"sensor": s, "value": round(by[s]["value"])}}
    if "soil_moisture" in by and by["soil_moisture"]["band"]["key"] == "dry":
        return {"key": "soil_dry", "params": {"value": round(by["soil_moisture"]["value"], 1)}}
    if "humidity" in by and by["humidity"]["band"]["key"] == "very_humid":
        return {"key": "humidity_high", "params": {"value": round(by["humidity"]["value"], 1)}}
    if "temperature" in by and by["temperature"]["band"]["key"] in ("hot", "very_hot"):
        return {"key": "heat", "params": {"value": round(by["temperature"]["value"], 1)}}
    if tiles:
        return {"key": "all_good", "params": {}}
    return {"key": "no_recent_data", "params": {}} if has_device else None


@router.get("/home")
def home(user: User = Depends(current_user), db: Session = Depends(get_db)):
    farm = user_farm(db, user)
    device = farm_device(db, farm)
    now = utcnow()
    tiles: list[dict] = []
    rover = {"online": False, "last_seen": None, "session_open": False, "device_id": None}
    if device is not None:
        sess_open = db.scalar(sa.select(sa.func.count()).select_from(RoverSession).where(
            RoverSession.device_id == device.id, RoverSession.status == "open",
            RoverSession.last_data_at >= now - timedelta(minutes=10))) or 0
        rover = {"online": bool(device.last_seen and now - ensure_utc(device.last_seen) <= timedelta(seconds=30)),
                 "last_seen": iso(device.last_seen), "session_open": bool(sess_open), "device_id": device.id}
        latest = latest_values(db, farm.id, HOME_SENSORS, now - timedelta(hours=24))
        for sensor in HOME_SENSORS:
            if sensor not in latest:
                continue
            value, ts = latest[sensor]
            wins = fetch_windows(db, farm.id, sensor, now - timedelta(hours=24), now, now)
            trend = [{"t": iso(p["t"]), "v": round(p["mean"], 2)} for p in bucketize(wins, 3600)]
            tiles.append({"sensor": sensor, "value": round(value, 2), "unit": SENSORS[sensor].unit, "ts": iso(ts),
                          "band": _band(sensor, value), "trend": trend})
    counts = {
        "notes": db.scalar(sa.select(sa.func.count()).select_from(FarmNote).where(FarmNote.farm_id == farm.id)) or 0,
        "diagnoses": db.scalar(sa.select(sa.func.count()).select_from(Diagnosis).where(Diagnosis.farm_id == farm.id)) or 0,
    }
    out = {"rover": rover, "tiles": tiles, "any_data": bool(tiles), "note": _note(tiles, device is not None),
           "counts": counts}
    db.commit()
    return out


@router.get("/sensors/{sensor}/series")
def series(sensor: str, range: str = "last_hours:6", user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    if sensor not in STORED_SENSORS:
        raise HTTPException(404, "unknown_sensor")
    farm = user_farm(db, user)
    tz = get_tz(farm.timezone)
    try:
        start, end = parse_range(range, tz)
    except RangeError as exc:
        raise HTTPException(422, str(exc)) from None
    now = utcnow()
    wins = fetch_windows(db, farm.id, sensor, start, end, now)
    wins = [w for w in wins if w.start >= start - timedelta(minutes=5)]
    stats = weighted_stats(wins)
    points = [{"t": iso(p["t"]), "mean": round(p["mean"], 3), "min": p["min"], "max": p["max"], "n": p["n"]}
              for p in bucketize(wins, pick_bucket_seconds(start, end))]
    cov = [{"start": iso(c["start"]), "end": iso(c["end"]), "status": c["status"]}
           for c in coverage_segments(db, farm.id, sensor, start, end)]
    db.commit()
    return {"sensor": sensor, "unit": SENSORS[sensor].unit, "points": points, "coverage": cov,
            "stats": {k: (round(v, 3) if isinstance(v, float) else v) for k, v in stats.items()} if stats
            else {"mean": None, "min": None, "max": None, "count": 0}}
