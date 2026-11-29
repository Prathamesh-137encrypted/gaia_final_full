"""Farm-local time utilities: window bucketing, day parts, and deterministic time expressions."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

UTC = timezone.utc


@lru_cache
def get_tz(name: str) -> ZoneInfo:
    return ZoneInfo(name)


def ensure_utc(ts: datetime) -> datetime:
    """Attach UTC if naive, or convert timezone-aware datetime to UTC."""
    if ts.tzinfo is None:
        return ts.replace(tzinfo=UTC)
    return ts.astimezone(UTC)


def floor_window(ts: datetime, minutes: int, tz: ZoneInfo) -> datetime:
    """Start (UTC) of the fixed local-clock window containing ``ts``."""
    local = ensure_utc(ts).astimezone(tz)
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    offset = int((local - midnight).total_seconds() // 60)
    floored = midnight + timedelta(minutes=offset - offset % minutes)
    return floored.astimezone(UTC)


def floor_bucket_5m(ts: datetime) -> datetime:
    """Floor a timestamp to its 5-minute UTC connectivity bucket."""
    utc_ts = ensure_utc(ts)
    seconds = int(utc_ts.timestamp()) // 300 * 300
    return datetime.fromtimestamp(seconds, tz=UTC)


_DAY_PART_BREAKDOWN = (
    (0, 5, "night"),
    (5, 8, "early morning"),
    (8, 12, "morning"),
    (12, 17, "afternoon"),
    (17, 21, "evening"),
    (21, 24, "late evening"),
)

DAY_PARTS = {
    "early_morning": (5, 8),
    "morning": (5, 12),
    "afternoon": (12, 17),
    "evening": (17, 21),
    "night": (21, 29),
}


def day_part(local_dt: datetime) -> str:
    h = local_dt.hour
    return next(label for lo, hi, label in _DAY_PART_BREAKDOWN if lo <= h < hi)


def day_part_order() -> list[str]:
    return [label for _, _, label in _DAY_PART_BREAKDOWN]


def local_date(ts: datetime, tz: ZoneInfo) -> date:
    return ensure_utc(ts).astimezone(tz).date()


def day_bounds(d: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    start = datetime.combine(d, time(0), tzinfo=tz)
    return start.astimezone(UTC), (start + timedelta(days=1)).astimezone(UTC)


def fmt_local(ts: datetime, tz: ZoneInfo, pattern: str = "%a %d %b %H:%M") -> str:
    return ensure_utc(ts).astimezone(tz).strftime(pattern)


@dataclass(frozen=True)
class TimeRange:
    expr: str
    label: str
    start: datetime
    end: datetime

    def describe(self, tz: ZoneInfo) -> str:
        s, e = self.start.astimezone(tz), self.end.astimezone(tz)
        ends_at_midnight = e.time() == time(0) and e.date() - s.date() == timedelta(days=1)
        if s.date() == e.date() or ends_at_midnight:
            end_txt = "24:00" if ends_at_midnight else f"{e:%H:%M}"
            return f"{s:%a %d %b %Y}, {s:%H:%M}–{end_txt}"
        return f"{s:%a %d %b %H:%M} – {e:%a %d %b %H:%M}"


def resolve_time_expr(expr: str, now: datetime, tz: ZoneInfo) -> TimeRange | None:
    """Resolve a deterministic time expression token against the farm timezone."""
    raw = expr.strip().lower()
    local_now = ensure_utc(now).astimezone(tz)
    today = local_now.replace(hour=0, minute=0, second=0, microsecond=0)

    def build(label: str, start_local: datetime, end_local: datetime) -> TimeRange | None:
        start, end = start_local.astimezone(UTC), min(end_local.astimezone(UTC), ensure_utc(now))
        if start >= end:
            return None
        return TimeRange(raw, label, start, end)

    try:
        if raw in ("now", "latest", "current"):
            return build("right now", local_now - timedelta(minutes=45), local_now + timedelta(seconds=1))
        if m := re.fullmatch(r"day:(-?\d+)", raw):
            n = int(m.group(1))
            if n > 0 or n < -3650:
                return None
            start = today + timedelta(days=n)
            lbl = "today" if n == 0 else ("yesterday" if n == -1 else f"{start.date():%a %d %b}")
            return build(lbl, start, start + timedelta(days=1))
        if m := re.fullmatch(r"last_hours:(\d+)", raw):
            h = int(m.group(1))
            if not 1 <= h <= 720:
                return None
            return build(f"the last {h} hour{'s' if h != 1 else ''}", local_now - timedelta(hours=h), local_now)
        if m := re.fullmatch(r"last_days:(\d+)", raw):
            d = int(m.group(1))
            if not 1 <= d <= 90:
                return None
            lbl = "today" if d == 1 else f"the last {d} days"
            return build(lbl, today - timedelta(days=d - 1), local_now)
        if m := re.fullmatch(r"date:(\d{4}-\d{2}-\d{2})", raw):
            d = date.fromisoformat(m.group(1))
            start = datetime.combine(d, time(0), tzinfo=tz)
            return build(f"{d:%a %d %b %Y}", start, start + timedelta(days=1))
    except (ValueError, OverflowError):
        return None
    return None
