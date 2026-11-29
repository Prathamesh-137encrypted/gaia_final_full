"""Deterministic time-range resolution. The LLM never computes dates: it emits tokens, code resolves them.

Grammar (docs/CONTRACTS.md section 6): ``now | today | day:-K | last_hours:N | last_days:N |
daypart:-K:morning|afternoon|evening|night`` or an explicit ``{"start": iso, "end": iso}``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MAX_SPAN = timedelta(days=90)
DEFAULT_TZ = "Asia/Kolkata"
DAYPARTS = {"morning": (5, 12), "afternoon": (12, 17), "evening": (17, 21), "night": (21, 29)}  # night ends 05:00 next day


class RangeError(ValueError):
    """Raised for an invalid, unsupported, or too-large time range (safe to show to the model)."""


@dataclass(frozen=True)
class ResolvedRange:
    start: datetime  # aware UTC
    end: datetime  # aware UTC
    kind: str  # now | today | day | last_hours | last_days | daypart | custom
    n: int | None = None
    part: str | None = None

    @property
    def span(self) -> timedelta:
        return self.end - self.start

    def as_dict(self) -> dict:
        return {"start": iso(self.start), "end": iso(self.end), "kind": self.kind, "n": self.n, "part": self.part}


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        except ValueError as exc:
            raise RangeError(f"invalid timestamp: {value!r}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def get_tz(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or DEFAULT_TZ)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(DEFAULT_TZ)


_TOKEN_RE = re.compile(
    r"^(?:(?P<now>now)|(?P<today>today)|day:(?P<day>-?\d{1,3})|last_hours:(?P<hours>\d{1,4})|"
    r"last_days:(?P<days>\d{1,3})|daypart:(?P<dp_k>-?\d{1,3}):(?P<dp>morning|afternoon|evening|night))$"
)


def resolve_range(spec: dict | str, tz_name: str | None = DEFAULT_TZ, now: datetime | None = None) -> ResolvedRange:
    """Resolve a range spec to aware-UTC ``[start, end]`` in the farm timezone. Span is capped at 90 days."""
    tz = get_tz(tz_name)
    now_utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if isinstance(spec, str):
        spec = {"token": spec}
    if not isinstance(spec, dict):
        raise RangeError("range must be a token or {start,end}")

    token = spec.get("token")
    if token:
        m = _TOKEN_RE.match(str(token).strip().lower())
        if not m:
            raise RangeError(
                f"unsupported range token {token!r}; use now|today|day:-K|last_hours:N|last_days:N|daypart:-K:<part>"
            )
        local_now = now_utc.astimezone(tz)
        midnight = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
        if m.group("now"):
            res = ResolvedRange(now_utc - timedelta(minutes=15), now_utc, "now")
        elif m.group("today"):
            res = ResolvedRange(midnight.astimezone(timezone.utc), now_utc, "today")
        elif m.group("day") is not None:
            k = abs(int(m.group("day")))
            if k > 90:
                raise RangeError("day offset too large (max 90)")
            s = midnight - timedelta(days=k)
            e = s + timedelta(days=1)
            res = ResolvedRange(s.astimezone(timezone.utc), min(e.astimezone(timezone.utc), now_utc) if k == 0 else e.astimezone(timezone.utc), "day", k)
        elif m.group("hours") is not None:
            n = int(m.group("hours"))
            if not 1 <= n <= 24 * 90:
                raise RangeError("last_hours must be between 1 and 2160")
            res = ResolvedRange(now_utc - timedelta(hours=n), now_utc, "last_hours", n)
        elif m.group("days") is not None:
            n = int(m.group("days"))
            if not 1 <= n <= 90:
                raise RangeError("last_days must be between 1 and 90")
            res = ResolvedRange(now_utc - timedelta(days=n), now_utc, "last_days", n)
        else:
            k = abs(int(m.group("dp_k")))
            if k > 90:
                raise RangeError("daypart offset too large (max 90)")
            part = m.group("dp")
            h0, h1 = DAYPARTS[part]
            day0 = midnight - timedelta(days=k)
            s = day0 + timedelta(hours=h0)
            e = day0 + timedelta(hours=h1)
            res = ResolvedRange(s.astimezone(timezone.utc), e.astimezone(timezone.utc), "daypart", k, part)
    elif spec.get("start") and spec.get("end"):
        res = ResolvedRange(parse_iso(spec["start"]), parse_iso(spec["end"]), "custom")
    else:
        raise RangeError("range needs a token or both start and end")

    if res.end <= res.start:
        raise RangeError("range end must be after start (the requested period may be in the future)")
    if res.span > MAX_SPAN:
        raise RangeError("range too long: maximum span is 90 days")
    return res


def clip_to_now(r: ResolvedRange, now: datetime | None = None) -> ResolvedRange:
    n = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if r.start >= n:
        raise RangeError("requested period has not happened yet")
    return ResolvedRange(r.start, min(r.end, n), r.kind, r.n, r.part)


def floor_bucket(dt: datetime, minutes: int = 5) -> datetime:
    dt = dt.astimezone(timezone.utc)
    sec = int(dt.timestamp())
    step = minutes * 60
    return datetime.fromtimestamp(sec - sec % step, tz=timezone.utc)


def ceil_bucket(dt: datetime, minutes: int = 5) -> datetime:
    f = floor_bucket(dt, minutes)
    return f if f == dt.astimezone(timezone.utc) else f + timedelta(minutes=minutes)
