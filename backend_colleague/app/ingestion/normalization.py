"""Timestamp reconstruction and sensor identifier normalization for IoT ingestion."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.domain.sensors import normalize_sensor_key
from app.domain.timeutil import ensure_utc

MIN_VALID_TS = datetime(2020, 1, 1, tzinfo=timezone.utc)
MAX_FUTURE_SKEW = timedelta(minutes=5)


def resolve_reading_timestamp(
    *,
    ts: datetime | float | int | None,
    uptime_ms: int | None,
    sent_uptime_ms: int | None,
    received_at: datetime,
) -> tuple[datetime | None, str | None]:
    """Reconstruct UTC observation timestamp from explicit ts or device uptime delta.

    Returns ``(utc_timestamp, rejection_reason)``.
    """
    recv_utc = ensure_utc(received_at)

    if ts is not None:
        resolved: datetime | None = None
        if isinstance(ts, (int, float)):
            # Values above 1e11 are treated as epoch milliseconds; smaller values as epoch seconds
            seconds = float(ts) / 1000.0 if float(ts) > 1e11 else float(ts)
            try:
                resolved = datetime.fromtimestamp(seconds, tz=timezone.utc)
            except (OverflowError, OSError, ValueError):
                return None, "invalid numeric epoch timestamp"
        elif isinstance(ts, datetime):
            resolved = ensure_utc(ts)

        if resolved is not None:
            if resolved < MIN_VALID_TS:
                # Firmware booted without NTP/RTC may still supply uptime_ms fallback
                if uptime_ms is not None and sent_uptime_ms is not None:
                    pass
                else:
                    return None, "timestamp earlier than 2020-01-01 without uptime fallback"
            elif resolved > recv_utc + MAX_FUTURE_SKEW:
                return None, "reading timestamp is too far in the future"
            else:
                return resolved, None

    if uptime_ms is not None and sent_uptime_ms is not None:
        age_ms = sent_uptime_ms - uptime_ms
        if age_ms < 0:
            return None, "reading uptime_ms exceeds batch sent_uptime_ms"
        reconstructed = recv_utc - timedelta(milliseconds=age_ms)
        if reconstructed < MIN_VALID_TS:
            return None, "reconstructed uptime timestamp earlier than 2020-01-01"
        return reconstructed, None

    if ts is None and uptime_ms is None:
        return recv_utc, None

    return None, "missing usable timestamp (provide ISO-8601 ts, or uptime_ms with sent_uptime_ms)"


def normalize_reading_sensor_key(raw_key: str, *, allow_unregistered: bool = False) -> str | None:
    return normalize_sensor_key(raw_key, allow_unregistered=allow_unregistered)
