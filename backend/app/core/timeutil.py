"""Time helpers: UTC handling, window buckets and range tokens resolved in the farm timezone."""

from __future__ import annotations

import re
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

UTC = timezone.utc


def utcnow() -> datetime:
    return datetime.now(UTC)


def ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return ensure_utc(dt).strftime("%Y-%m-%dT%H:%M:%SZ")


def get_tz(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "Asia/Kolkata")
    except Exception:  # unknown tz name
        return ZoneInfo("Asia/Kolkata")


def floor_bucket(dt: datetime, minutes: int) -> datetime:
    dt = ensure_utc(dt)
    epoch = int(dt.timestamp())
    size = minutes * 60
    return datetime.fromtimestamp(epoch - epoch % size, UTC)


def floor_second(dt: datetime) -> datetime:
    return ensure_utc(dt).replace(microsecond=0)


def local_day_bounds(day_local, tz: ZoneInfo) -> tuple[datetime, datetime]:
    start = datetime.combine(day_local, time.min, tzinfo=tz)
    end = datetime.combine(day_local + timedelta(days=1), time.min, tzinfo=tz)
    return start.astimezone(UTC), end.astimezone(UTC)


_RANGE_RE = re.compile(r"^(last_hours|last_days):(\d{1,4})$|^day:(-?\d{1,3})$|^today$|^now$")


class RangeError(ValueError):
    pass


def parse_range(token: str, tz: ZoneInfo, now: datetime | None = None) -> tuple[datetime, datetime]:
    """Resolve a range token to [start, end) in UTC. Max span 90 days."""
    now = ensure_utc(now or utcnow())
    token = (token or "").strip()
    m = _RANGE_RE.match(token)
    if not m:
        raise RangeError(f"bad range token: {token!r}")
    if token == "now":
        start, end = now - timedelta(minutes=5), now
    elif token == "today":
        start, end = local_day_bounds(now.astimezone(tz).date(), tz)[0], now
    elif m.group(1) == "last_hours":
        start, end = now - timedelta(hours=int(m.group(2))), now
    elif m.group(1) == "last_days":
        start, end = now - timedelta(days=int(m.group(2))), now
    else:
        k = int(m.group(3))
        if k > 0:
            raise RangeError("day:K must be <= 0")
        day = now.astimezone(tz).date() + timedelta(days=k)
        start, end = local_day_bounds(day, tz)
        end = min(end, now) if k == 0 else end
    if end - start > timedelta(days=90):
        raise RangeError("range too long (max 90 days)")
    if end <= start:
        raise RangeError("empty range")
    return start, end
