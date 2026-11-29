"""Read helpers for the app: windows merged with the still-open raw tail, weighted stats, coverage segments.

Uses the colleague's tables read-only (``sensor_windows``, ``sensor_readings``, ``rover_heartbeats``,
``sensor_state_events``) and the colleague's ``CoverageTracker`` for short ranges.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.container import Container
from app.domain.sensors import SENSORS as COLLEAGUE_SENSORS
from app.domain.sensors import toggle_for_sensor
from app.domain.timeutil import floor_bucket_5m
from app.infrastructure.database.models import (
    Device,
    RoverHeartbeat,
    SensorReading,
    SensorStateEvent,
    SensorWindow,
)
from app.processing.coverage import CoverageTracker

from .security import ensure_utc, utcnow
from .settings import get_compat_settings

UTC = timezone.utc

# ---- the GAIA sensor set (contract section 2) ------------------------------------------------------------
STORED_SENSORS = ("temperature", "humidity", "soil_moisture", "soil_moisture_adc", "mq5", "mq6")
HOME_SENSORS = ("temperature", "humidity", "soil_moisture", "mq5", "mq6")
UNITS = {"temperature": "°C", "humidity": "%", "soil_moisture": "%", "soil_moisture_adc": "ADC", "mq5": "ADC", "mq6": "ADC"}

# (lo, hi, key, tone) - identical to the GAIA bands so the app's labels/tones are the same on both backends.
_MQ = ((None, 300, "baseline", "ok"), (300, 500, "elevated", "warn"), (500, None, "high", "bad"))
BANDS: dict[str, tuple[tuple[float | None, float | None, str, str], ...]] = {
    "temperature": (
        (None, 10, "cold", "warn"),
        (10, 18, "cool", "info"),
        (18, 32, "comfortable", "ok"),
        (32, 38, "hot", "warn"),
        (38, None, "very_hot", "bad"),
    ),
    "humidity": (
        (None, 30, "very_dry_air", "warn"),
        (30, 60, "moderate", "ok"),
        (60, 85, "humid", "info"),
        (85, None, "very_humid", "bad"),
    ),
    "soil_moisture": (
        (None, 25, "dry", "warn"),
        (25, 60, "adequate", "ok"),
        (60, 80, "moist", "info"),
        (80, None, "saturated", "bad"),
    ),
    "mq5": _MQ,
    "mq6": _MQ,
}


def band_for(sensor: str, value: float) -> dict:
    for lo, hi, key, tone in BANDS.get(sensor, ()):
        if (lo is None or value >= lo) and (hi is None or value < hi):
            return {"key": key, "tone": tone}
    return {"key": "none", "tone": "info"}


def fmt_unit(sensor: str) -> str:
    return UNITS.get(sensor) or (COLLEAGUE_SENSORS[sensor].unit if sensor in COLLEAGUE_SENSORS else "")


# ---- range tokens -----------------------------------------------------------------------------------------
class RangeError(ValueError):
    pass


_RANGE_RE = re.compile(r"^(last_hours|last_days):(\d{1,4})$|^day:(-?\d{1,3})$|^today$|^now$")


def _local_day_bounds(day_local, tz: ZoneInfo) -> tuple[datetime, datetime]:
    start = datetime.combine(day_local, time.min, tzinfo=tz)
    end = datetime.combine(day_local + timedelta(days=1), time.min, tzinfo=tz)
    return start.astimezone(UTC), end.astimezone(UTC)


def parse_range(token: str, tz: ZoneInfo, now: datetime | None = None) -> tuple[datetime, datetime]:
    now = ensure_utc(now or utcnow())
    token = (token or "").strip()
    m = _RANGE_RE.match(token)
    if not m:
        raise RangeError(f"bad range token: {token!r}")
    if token == "now":
        start, end = now - timedelta(minutes=5), now
    elif token == "today":
        start, end = _local_day_bounds(now.astimezone(tz).date(), tz)[0], now
    elif m.group(1) == "last_hours":
        start, end = now - timedelta(hours=int(m.group(2))), now
    elif m.group(1) == "last_days":
        start, end = now - timedelta(days=int(m.group(2))), now
    else:
        k = int(m.group(3))
        if k > 0:
            raise RangeError("day:K must be <= 0")
        start, end = _local_day_bounds(now.astimezone(tz).date() + timedelta(days=k), tz)
        end = min(end, now) if k == 0 else end
    if end - start > timedelta(days=90):
        raise RangeError("range too long (max 90 days)")
    if end <= start:
        raise RangeError("empty range")
    return start, end


def get_tz(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "Asia/Kolkata")
    except Exception:  # noqa: BLE001
        return ZoneInfo("Asia/Kolkata")


# ---- aggregation freshness --------------------------------------------------------------------------------
_agg_lock = threading.Lock()
_agg_last: datetime | None = None


def ensure_aggregated(container: Container) -> None:
    """When the colleague's scheduler is off nobody closes windows; do it lazily (at most every 30 s)."""
    global _agg_last
    if container.settings.scheduler_enabled:
        return
    now = utcnow()
    with _agg_lock:
        if _agg_last is not None and now - _agg_last < timedelta(seconds=30):
            return
        _agg_last = now
    try:
        container.aggregation.process_dirty_windows(include_open=False)
    except Exception:  # noqa: BLE001 - reads must still work from the raw tail
        pass


# ---- windows ----------------------------------------------------------------------------------------------
@dataclass
class Win:
    device_id: str
    start: datetime
    count: int
    sum: float
    min: float
    max: float


def _floor(dt: datetime, seconds: int) -> datetime:
    ep = int(ensure_utc(dt).timestamp())
    return datetime.fromtimestamp(ep - ep % seconds, UTC)


def fetch_windows(
    session: Session, farm_id: str, sensor: str, start: datetime, end: datetime, window_minutes: int, now: datetime | None = None
) -> list[Win]:
    """Closed windows from the table, with the last ~2 h replaced by exact aggregates of the raw rows."""
    now = ensure_utc(now or utcnow())
    size = timedelta(minutes=window_minutes)
    wins: dict[tuple[str, datetime], Win] = {}
    for w in session.scalars(
        sa.select(SensorWindow).where(
            SensorWindow.farm_id == farm_id,
            SensorWindow.sensor_name == sensor,
            SensorWindow.window_end > start,
            SensorWindow.window_start < end,
            SensorWindow.count > 0,
        )
    ):
        if w.avg_value is None or w.min_value is None or w.max_value is None:
            continue
        ws = ensure_utc(w.window_start)
        wins[(w.device_id, ws)] = Win(w.device_id, ws, w.count, float(w.avg_value) * w.count, float(w.min_value), float(w.max_value))

    live_from = max(ensure_utc(start), _floor(now - timedelta(hours=2), window_minutes * 60))
    agg: dict[tuple[str, datetime], list[float]] = {}
    for dev_id, ts, val in session.execute(
        sa.select(SensorReading.device_id, SensorReading.recorded_at, SensorReading.value).where(
            SensorReading.farm_id == farm_id,
            SensorReading.sensor_name == sensor,
            SensorReading.quality_status == "ok",
            SensorReading.value.is_not(None),
            SensorReading.recorded_at >= live_from,
            SensorReading.recorded_at < end,
        )
    ):
        agg.setdefault((dev_id, _floor(ts, window_minutes * 60)), []).append(float(val))
    for key, vals in agg.items():
        wins[key] = Win(key[0], key[1], len(vals), sum(vals), min(vals), max(vals))
    _ = size
    return sorted(wins.values(), key=lambda w: w.start)


def weighted_stats(wins: list[Win]) -> dict | None:
    n = sum(w.count for w in wins)
    if n == 0:
        return None
    return {"mean": sum(w.sum for w in wins) / n, "min": min(w.min for w in wins), "max": max(w.max for w in wins), "count": n}


def bucketize(wins: list[Win], bucket_seconds: int) -> list[dict]:
    groups: dict[int, list[Win]] = {}
    for w in wins:
        k = int(w.start.timestamp()) // bucket_seconds * bucket_seconds
        groups.setdefault(k, []).append(w)
    out = []
    for k in sorted(groups):
        st = weighted_stats(groups[k])
        if st:
            out.append({"t": datetime.fromtimestamp(k, UTC), "mean": st["mean"], "min": st["min"], "max": st["max"], "n": st["count"]})
    return out


def pick_bucket_seconds(start: datetime, end: datetime, window_minutes: int) -> int:
    span = (end - start).total_seconds()
    if span <= 12 * 3600:
        return window_minutes * 60
    if span <= 48 * 3600:
        return 1800
    if span <= 8 * 86400:
        return 3600
    return 86400


def latest_values(session: Session, farm_id: str, sensors: tuple[str, ...], since: datetime) -> dict[str, tuple[float, datetime]]:
    out: dict[str, tuple[float, datetime]] = {}
    for sensor in sensors:
        row = session.execute(
            sa.select(SensorReading.value, SensorReading.recorded_at)
            .where(
                SensorReading.farm_id == farm_id,
                SensorReading.sensor_name == sensor,
                SensorReading.quality_status == "ok",
                SensorReading.value.is_not(None),
                SensorReading.recorded_at >= since,
            )
            .order_by(SensorReading.recorded_at.desc())
            .limit(1)
        ).first()
        if row:
            out[sensor] = (float(row[0]), ensure_utc(row[1]))
    return out


# ---- coverage ---------------------------------------------------------------------------------------------
_STATUS_MAP = {"recorded": "recorded", "off": "off", "no_reading": "no_reading", "offline": "offline", "unknown": "unknown", "invalid": "no_reading"}
BUCKET = timedelta(minutes=5)
SHORT_RANGE = timedelta(hours=12)


def _merge(statuses: list[tuple[datetime, str]]) -> list[dict]:
    segs: list[dict] = []
    for b, st in statuses:
        if segs and segs[-1]["status"] == st and segs[-1]["end"] == b:
            segs[-1]["end"] = b + BUCKET
        else:
            segs.append({"start": b, "end": b + BUCKET, "status": st})
    return segs


def coverage_segments(
    session: Session, device: Device, sensor: str, start: datetime, end: datetime, window_minutes: int, now: datetime | None = None
) -> list[dict]:
    """Per-5-minute availability merged into segments. Raw scan for short ranges, windows+heartbeats for long ones."""
    now = ensure_utc(now or utcnow())
    end = min(ensure_utc(end), now)
    start = ensure_utc(start)
    if end <= start:
        return []
    if end - start <= SHORT_RANGE:
        tr = CoverageTracker(session, device.id, start, end, now=now)
        return _merge([(b, _STATUS_MAP.get(tr.sensor_status(sensor, b), "unknown")) for b in tr.buckets()])

    first = floor_bucket_5m(start)
    seen = {
        floor_bucket_5m(b)
        for (b,) in session.execute(
            sa.select(RoverHeartbeat.bucket_start).where(
                RoverHeartbeat.device_id == device.id, RoverHeartbeat.bucket_start >= first, RoverHeartbeat.bucket_start < end
            )
        )
    }
    have: set[datetime] = set()
    win = timedelta(minutes=window_minutes)
    for ws, we in session.execute(
        sa.select(SensorWindow.window_start, SensorWindow.window_end).where(
            SensorWindow.device_id == device.id,
            SensorWindow.sensor_name == sensor,
            SensorWindow.count > 0,
            SensorWindow.window_end > first,
            SensorWindow.window_start < end,
        )
    ):
        b = floor_bucket_5m(ws)
        while b < ensure_utc(we):
            have.add(b)
            b += BUCKET
    _ = win
    toggle = toggle_for_sensor(sensor)
    events: list[tuple[datetime, str]] = []
    if toggle:
        events = [
            (ensure_utc(ts), st)
            for ts, st in session.execute(
                sa.select(SensorStateEvent.recorded_at, SensorStateEvent.state)
                .where(SensorStateEvent.device_id == device.id, SensorStateEvent.toggle == toggle, SensorStateEvent.recorded_at < end)
                .order_by(SensorStateEvent.recorded_at.asc(), SensorStateEvent.id.asc())
            )
        ]

    def state_at(ts: datetime) -> str | None:
        cur = None
        for when, st in events:
            if when > ts:
                break
            cur = st
        return cur

    out: list[tuple[datetime, str]] = []
    b = first
    while b < end:
        if b in have:
            st = "recorded"
        elif b not in seen:
            st = "offline"
        elif toggle and state_at(b + BUCKET - timedelta(seconds=1)) == "off":
            st = "off"
        elif toggle and state_at(b + BUCKET - timedelta(seconds=1)) is None and toggle != "dht11":
            st = "unknown"
        else:
            st = "no_reading"
        out.append((b, st))
        b += BUCKET
    return _merge(out)


# ---- rover session (derived from heartbeat buckets; the colleague has no rover_sessions table) ------------
def open_session(session: Session, device: Device, now: datetime | None = None) -> tuple[bool, datetime | None]:
    """A session is a run of heartbeat buckets with gaps <= SESSION_GAP_MINUTES. Returns (open, started_at)."""
    now = ensure_utc(now or utcnow())
    gap = timedelta(minutes=get_compat_settings().session_gap_minutes)
    rows = [
        ensure_utc(b)
        for (b,) in session.execute(
            sa.select(RoverHeartbeat.bucket_start)
            .where(RoverHeartbeat.device_id == device.id, RoverHeartbeat.bucket_start >= now - timedelta(hours=24))
            .order_by(RoverHeartbeat.bucket_start.desc())
        )
    ]
    if not rows or now - (rows[0] + BUCKET) > gap:
        return False, None
    started = rows[0]
    for b in rows[1:]:
        if started - (b + BUCKET) > gap:
            break
        started = b
    return True, started
