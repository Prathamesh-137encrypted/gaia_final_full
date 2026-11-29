"""Read helpers: windows merged with the still-open raw window, weighted stats, latest values."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

import sqlalchemy as sa
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core.timeutil import ensure_utc, floor_bucket, utcnow
from ..db.models import SensorCoverage, SensorReading, SensorWindow


@dataclass
class Win:
    device_id: str
    start: datetime
    count: int
    sum: float
    min: float
    max: float
    min_ts: datetime | None = None
    max_ts: datetime | None = None
    first_ts: datetime | None = None
    last_ts: datetime | None = None


def fetch_windows(db: Session, farm_id: str, sensor: str, start: datetime, end: datetime,
                  now: datetime | None = None) -> list[Win]:
    """Closed windows from the table, with the last ~2 h overridden by exact live raw aggregates."""
    s = get_settings()
    now = ensure_utc(now or utcnow())
    size = timedelta(minutes=s.window_minutes)
    wins: dict[tuple[str, datetime], Win] = {}
    for w in db.scalars(sa.select(SensorWindow).where(
            SensorWindow.farm_id == farm_id, SensorWindow.sensor == sensor,
            SensorWindow.window_start >= start - size, SensorWindow.window_start < end)):
        if w.window_start + size <= start:
            continue
        wins[(w.device_id, ensure_utc(w.window_start))] = Win(
            w.device_id, ensure_utc(w.window_start), w.count, w.sum_value, w.min_value, w.max_value,
            w.min_ts, w.max_ts, w.first_ts, w.last_ts)
    live_from = max(start, floor_bucket(now - timedelta(hours=2), s.window_minutes))
    bucket = sa.func.to_timestamp(sa.func.floor(sa.func.extract("epoch", SensorReading.ts) / (s.window_minutes * 60))
                                  * (s.window_minutes * 60))
    rows = db.execute(
        sa.select(SensorReading.device_id, bucket.label("b"), sa.func.count(), sa.func.sum(SensorReading.value),
                  sa.func.min(SensorReading.value), sa.func.max(SensorReading.value),
                  sa.func.min(SensorReading.ts), sa.func.max(SensorReading.ts))
        .where(SensorReading.farm_id == farm_id, SensorReading.sensor == sensor,
               SensorReading.ts >= live_from, SensorReading.ts < end)
        .group_by(SensorReading.device_id, "b")
    ).all()
    for r in rows:
        key = (r[0], ensure_utc(r[1]))
        wins[key] = Win(r[0], ensure_utc(r[1]), int(r[2]), float(r[3]), float(r[4]), float(r[5]), None, None, r[6], r[7])
    return sorted(wins.values(), key=lambda w: w.start)


def weighted_stats(wins: list[Win]) -> dict | None:
    n = sum(w.count for w in wins)
    if n == 0:
        return None
    return {"mean": sum(w.sum for w in wins) / n, "min": min(w.min for w in wins), "max": max(w.max for w in wins),
            "count": n}


def bucketize(wins: list[Win], bucket_seconds: int) -> list[dict]:
    groups: dict[int, list[Win]] = {}
    for w in wins:
        k = int(w.start.timestamp()) // bucket_seconds * bucket_seconds
        groups.setdefault(k, []).append(w)
    out = []
    for k in sorted(groups):
        st = weighted_stats(groups[k])
        if st:
            out.append({"t": datetime.fromtimestamp(k, ensure_utc(utcnow()).tzinfo), "mean": st["mean"],
                        "min": st["min"], "max": st["max"], "n": st["count"]})
    return out


def pick_bucket_seconds(start: datetime, end: datetime) -> int:
    span = (end - start).total_seconds()
    if span <= 12 * 3600:
        return get_settings().window_minutes * 60
    if span <= 48 * 3600:
        return 1800
    if span <= 8 * 86400:
        return 3600
    return 86400


def latest_values(db: Session, farm_id: str, sensors: tuple[str, ...], since: datetime) -> dict[str, tuple[float, datetime]]:
    out: dict[str, tuple[float, datetime]] = {}
    for sensor in sensors:
        row = db.execute(
            sa.select(SensorReading.value, SensorReading.ts).where(
                SensorReading.farm_id == farm_id, SensorReading.sensor == sensor, SensorReading.ts >= since)
            .order_by(SensorReading.ts.desc()).limit(1)
        ).first()
        if row:
            out[sensor] = (float(row[0]), ensure_utc(row[1]))
    return out


def coverage_segments(db: Session, farm_id: str, sensor: str, start: datetime, end: datetime) -> list[dict]:
    size = timedelta(minutes=get_settings().window_minutes)
    rows = list(db.execute(
        sa.select(SensorCoverage.bucket_start, SensorCoverage.status).where(
            SensorCoverage.farm_id == farm_id, SensorCoverage.sensor == sensor,
            SensorCoverage.bucket_start >= floor_bucket(start, get_settings().window_minutes),
            SensorCoverage.bucket_start < end)
        .order_by(SensorCoverage.bucket_start)
    ))
    segs: list[dict] = []
    for b, status in rows:
        b = ensure_utc(b)
        if segs and segs[-1]["status"] == status and segs[-1]["end"] == b:
            segs[-1]["end"] = b + size
        else:
            segs.append({"start": b, "end": b + size, "status": status})
    return segs
