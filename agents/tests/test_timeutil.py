from datetime import datetime, timedelta, timezone

import pytest

from gaia_agents.data.timeutil import RangeError, ceil_bucket, clip_to_now, floor_bucket, resolve_range

NOW = datetime(2026, 11, 29, 8, 0, tzinfo=timezone.utc)  # 13:30 IST on 29 Nov
IST = "Asia/Kolkata"


def test_yesterday_is_local_calendar_day():
    r = resolve_range({"token": "day:-1"}, IST, NOW)
    assert r.start == datetime(2026, 11, 27, 18, 30, tzinfo=timezone.utc)  # 28 Nov 00:00 IST
    assert r.end == datetime(2026, 11, 28, 18, 30, tzinfo=timezone.utc)
    assert r.kind == "day" and r.n == 1


def test_today_runs_from_local_midnight_to_now():
    r = resolve_range("today", IST, NOW)
    assert r.start == datetime(2026, 11, 28, 18, 30, tzinfo=timezone.utc)
    assert r.end == NOW


def test_last_hours_and_days():
    assert resolve_range("last_hours:6", IST, NOW).start == NOW - timedelta(hours=6)
    assert resolve_range("last_days:7", IST, NOW).start == NOW - timedelta(days=7)


def test_daypart_morning_yesterday():
    r = resolve_range("daypart:-1:morning", IST, NOW)
    assert r.start == datetime(2026, 11, 27, 23, 30, tzinfo=timezone.utc)  # 05:00 IST 28 Nov
    assert r.end == datetime(2026, 11, 28, 6, 30, tzinfo=timezone.utc)  # 12:00 IST


def test_night_crosses_midnight():
    r = resolve_range("daypart:-1:night", IST, NOW)
    assert (r.end - r.start) == timedelta(hours=8)


def test_explicit_range_and_naive_treated_as_utc():
    r = resolve_range({"start": "2026-11-28T01:30:00Z", "end": "2026-11-28T02:00:00"}, IST, NOW)
    assert r.kind == "custom" and r.span == timedelta(minutes=30)


@pytest.mark.parametrize("spec", [
    "last_days:91", "last_hours:0", "day:-500", "yesterday", "DROP TABLE", "last_days:7; select 1", {},
    {"start": "2026-01-01T00:00:00Z", "end": "2026-12-01T00:00:00Z"},  # > 90 days
    {"start": "2026-11-28T02:00:00Z", "end": "2026-11-28T01:00:00Z"},  # reversed
    {"start": "garbage", "end": "2026-11-28T01:00:00Z"},
])
def test_invalid_ranges_rejected(spec):
    with pytest.raises(RangeError):
        resolve_range(spec, IST, NOW)


def test_clip_to_now_and_future_rejected():
    r = resolve_range("day:0", IST, NOW)
    assert clip_to_now(r, NOW).end <= NOW
    future = resolve_range({"start": "2026-11-30T00:00:00Z", "end": "2026-11-30T01:00:00Z"}, IST, NOW)
    with pytest.raises(RangeError):
        clip_to_now(future, NOW)


def test_bucket_helpers():
    t = datetime(2026, 11, 28, 1, 32, 30, tzinfo=timezone.utc)
    assert floor_bucket(t) == datetime(2026, 11, 28, 1, 30, tzinfo=timezone.utc)
    assert ceil_bucket(t) == datetime(2026, 11, 28, 1, 35, tzinfo=timezone.utc)
    assert ceil_bucket(floor_bucket(t)) == floor_bucket(t)
