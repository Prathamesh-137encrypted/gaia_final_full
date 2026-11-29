"""Per (sensor, 5-min bucket) coverage: recorded | off | no_reading | offline | unknown.

 * off        - the toggle was off for the whole bucket
 * recorded   - at least one stored reading
 * offline    - eligible but the rover sent no frame at all in the bucket (no heartbeat)
 * no_reading - rover connected, sensor eligible/on, but nothing valid (warm-up, null reading)
 * unknown    - no switch information at all
`expected` = seconds the sensor was eligible (on, past warm-up, inside a rover session); `readings` = stored count.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core.sensors import SENSORS, STORED_SENSORS, toggle_of
from ..core.timeutil import ensure_utc, floor_bucket, utcnow
from ..db.models import Device, RoverHeartbeat, RoverSession, SensorCoverage, SensorReading, SensorStateEvent

Interval = tuple[datetime, datetime]


def _intersect(a: Interval, b: Interval) -> Interval | None:
    s, e = max(a[0], b[0]), min(a[1], b[1])
    return (s, e) if e > s else None


def _total(intervals: list[Interval]) -> int:
    return int(sum((e - s).total_seconds() for s, e in intervals))


def session_spans(db: Session, device_id: str, start: datetime, end: datetime) -> list[Interval]:
    rows = db.scalars(
        sa.select(RoverSession).where(RoverSession.device_id == device_id, RoverSession.started_at < end)
        .order_by(RoverSession.started_at)
    )
    spans: list[Interval] = []
    for s in rows:
        # a frame stamped at second t covers [t, t+1): the span runs one second past the last frame
        s_end = ensure_utc(s.ended_at or s.last_data_at) + timedelta(seconds=1)
        clipped = _intersect((ensure_utc(s.started_at), s_end), (start, end))
        if clipped:
            spans.append(clipped)
    return spans


def toggle_on_intervals(db: Session, device_id: str, toggle: str, end: datetime) -> tuple[list[Interval], bool]:
    """All 'on' intervals up to `end` (open-ended last interval is clipped to `end`) and whether any state is known."""
    events = list(db.scalars(
        sa.select(SensorStateEvent).where(
            SensorStateEvent.device_id == device_id, SensorStateEvent.toggle == toggle, SensorStateEvent.ts <= end)
        .order_by(SensorStateEvent.ts, SensorStateEvent.id)
    ))
    intervals: list[Interval] = []
    on_since: datetime | None = None
    for ev in events:
        ts = ensure_utc(ev.ts)
        if ev.state == "on" and on_since is None:
            on_since = ts
        elif ev.state == "off" and on_since is not None:
            intervals.append((on_since, ts))
            on_since = None
    if on_since is not None:
        intervals.append((on_since, end))
    return intervals, bool(events)


def compute_bucket_coverage(db: Session, device: Device, bucket_start: datetime) -> list[dict]:
    s = get_settings()
    start = ensure_utc(bucket_start)
    end = start + timedelta(minutes=s.window_minutes)
    spans = session_spans(db, device.id, start, end)
    has_heartbeat = db.scalar(
        sa.select(sa.func.count()).select_from(RoverHeartbeat).where(
            RoverHeartbeat.device_id == device.id, RoverHeartbeat.bucket_start == start)
    ) > 0
    counts = dict(db.execute(
        sa.select(SensorReading.sensor, sa.func.count()).where(
            SensorReading.device_id == device.id, SensorReading.ts >= start, SensorReading.ts < end)
        .group_by(SensorReading.sensor)
    ).all())
    warm = timedelta(seconds=s.mq_warmup_seconds)
    cache: dict[str, tuple[list[Interval], bool]] = {}
    out = []
    for sensor in STORED_SENSORS:
        toggle = toggle_of(sensor)
        readings = int(counts.get(sensor, 0))
        if toggle is None:  # DHT11: always on
            elig = [c for sp in spans for c in [_intersect(sp, (start, end))] if c]
            expected, known, on_secs = _total(elig), True, 300
        else:
            if toggle not in cache:
                cache[toggle] = toggle_on_intervals(db, device.id, toggle, end)
            on_ivs, known = cache[toggle]
            on_in_bucket = [c for iv in on_ivs for c in [_intersect(iv, (start, end))] if c]
            on_secs = _total(on_in_bucket)
            eligible_ivs = []
            for iv in on_ivs:
                a = iv[0] + warm if toggle in ("mq5", "mq6") else iv[0]
                if a < iv[1]:
                    eligible_ivs.append((a, iv[1]))
            elig = []
            for iv in eligible_ivs:
                c0 = _intersect(iv, (start, end))
                if not c0:
                    continue
                for sp in spans:
                    c1 = _intersect(c0, sp)
                    if c1:
                        elig.append(c1)
            expected = _total(elig)
        if not known:
            status = "unknown"
        elif toggle is not None and on_secs == 0:
            status = "off"
        elif readings > 0:
            status = "recorded"
        elif not has_heartbeat:
            status = "offline"
        else:
            status = "no_reading"
        out.append({"farm_id": device.farm_id, "device_id": device.id, "sensor": sensor, "bucket_start": start,
                    "status": status, "readings": readings, "expected": expected})
    return out


def upsert_coverage(db: Session, rows: list[dict]) -> None:
    now = utcnow()
    for r in rows:
        vals = {**r, "updated_at": now}
        db.execute(
            pg_insert(SensorCoverage).values(**vals).on_conflict_do_update(
                index_elements=["device_id", "sensor", "bucket_start"],
                set_={"status": r["status"], "readings": r["readings"], "expected": r["expected"],
                      "updated_at": now, "farm_id": r["farm_id"]},
            )
        )


def refresh_bucket(db: Session, device: Device, bucket_start: datetime) -> None:
    upsert_coverage(db, compute_bucket_coverage(db, device, bucket_start))


def ensure_session_coverage(db: Session, now: datetime, lookback_days: int = 3) -> int:
    """Backfill coverage for closed buckets inside recent sessions that have none yet (covers silent gaps)."""
    s = get_settings()
    now = ensure_utc(now)
    size = timedelta(minutes=s.window_minutes)
    grace = timedelta(seconds=s.window_grace_seconds)
    since = now - timedelta(days=lookback_days)
    sessions = list(db.scalars(sa.select(RoverSession).where(RoverSession.last_data_at >= since)))
    made = 0
    for sess in sessions:
        device = db.get(Device, sess.device_id)
        if device is None:
            continue
        b = floor_bucket(sess.started_at, s.window_minutes)
        last = ensure_utc(sess.ended_at or sess.last_data_at)
        have = {
            ensure_utc(r) for r in db.scalars(
                sa.select(SensorCoverage.bucket_start).where(
                    SensorCoverage.device_id == device.id, SensorCoverage.sensor == "humidity",
                    SensorCoverage.bucket_start >= b, SensorCoverage.bucket_start <= last))
        }
        while b <= last:
            if b + size + grace <= now and b not in have:
                refresh_bucket(db, device, b)
                made += 1
            b += size
    return made
