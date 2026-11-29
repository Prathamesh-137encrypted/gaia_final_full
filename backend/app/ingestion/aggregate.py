"""5-minute window aggregation (exact stats; windows merge by count/sum, never by averaging means)."""

from __future__ import annotations

from datetime import datetime, timedelta

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core.timeutil import ensure_utc, utcnow
from ..db.models import Device, DirtyWindow, SensorReading, SensorWindow

_AGG_SQL = sa.text(
    """
    SELECT sensor,
           count(*)                                     AS n,
           sum(value)                                   AS s,
           sum(value * value)                           AS sq,
           min(value)                                   AS mn,
           max(value)                                   AS mx,
           (array_agg(value ORDER BY ts ASC))[1]        AS first_v,
           (array_agg(value ORDER BY ts DESC))[1]       AS last_v,
           min(ts)                                      AS first_ts,
           max(ts)                                      AS last_ts,
           (array_agg(ts ORDER BY value ASC, ts ASC))[1]  AS min_ts,
           (array_agg(ts ORDER BY value DESC, ts ASC))[1] AS max_ts
    FROM sensor_readings
    WHERE device_id = :d AND ts >= :a AND ts < :b
    GROUP BY sensor
    """
)


def aggregate_bucket(db: Session, device: Device, start: datetime) -> list[SensorWindow]:
    """(Re)build every sensor window of one bucket from raw readings. Idempotent."""
    minutes = get_settings().window_minutes
    start = ensure_utc(start)
    end = start + timedelta(minutes=minutes)
    now = utcnow()
    rows = db.execute(_AGG_SQL, {"d": device.id, "a": start, "b": end}).all()
    seen = set()
    out = []
    for r in rows:
        seen.add(r.sensor)
        vals = dict(
            farm_id=device.farm_id, device_id=device.id, sensor=r.sensor, window_start=start, window_end=end,
            count=r.n, sum_value=r.s, sum_sq=r.sq, min_value=r.mn, max_value=r.mx,
            first_value=r.first_v, last_value=r.last_v, first_ts=r.first_ts, last_ts=r.last_ts,
            min_ts=r.min_ts, max_ts=r.max_ts, updated_at=now,
        )
        stmt = pg_insert(SensorWindow).values(**vals).on_conflict_do_update(
            index_elements=["device_id", "sensor", "window_start"],
            set_={k: v for k, v in vals.items() if k not in ("device_id", "sensor", "window_start")},
        )
        db.execute(stmt)
    # sensors that had a window but no longer have readings
    db.execute(
        sa.delete(SensorWindow).where(
            SensorWindow.device_id == device.id, SensorWindow.window_start == start,
            SensorWindow.sensor.notin_(seen) if seen else sa.true(),
        )
    )
    db.flush()
    for w in db.scalars(sa.select(SensorWindow).where(SensorWindow.device_id == device.id,
                                                      SensorWindow.window_start == start)):
        out.append(w)
    return out


def due_dirty_windows(db: Session, now: datetime, include_open: bool = False) -> list[DirtyWindow]:
    """Dirty windows that are closed (window_start + window length + grace <= now), or all when include_open."""
    s = get_settings()
    rows = list(db.scalars(sa.select(DirtyWindow).order_by(DirtyWindow.window_start)))
    if include_open:
        return rows
    closed_after = timedelta(minutes=s.window_minutes, seconds=s.window_grace_seconds)
    return [r for r in rows if ensure_utc(r.window_start) + closed_after <= ensure_utc(now)]


def clear_dirty(db: Session, d: DirtyWindow) -> None:
    """Delete the dirty flag only if marked_at is unchanged (late data re-marks it)."""
    db.execute(
        sa.delete(DirtyWindow).where(
            DirtyWindow.device_id == d.device_id, DirtyWindow.window_start == d.window_start,
            DirtyWindow.marked_at == d.marked_at,
        )
    )


def raw_count(db: Session, device_id: str, sensor: str, start: datetime, end: datetime) -> int:
    return db.scalar(
        sa.select(sa.func.count()).select_from(SensorReading).where(
            SensorReading.device_id == device_id, SensorReading.sensor == sensor,
            SensorReading.ts >= start, SensorReading.ts < end)
    ) or 0
