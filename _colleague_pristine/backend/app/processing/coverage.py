"""Coverage & connectivity state machine preserving missingness vs zero distinctions.

Bucket resolution is 5 minutes. Every bucket for a sensor receives one deterministic status:
- ``recorded``   : valid sensor readings exist in the bucket
- ``off``        : software sensor collection or toggle was disabled
- ``no_reading`` : rover was online and collection was enabled, yet no reading arrived
- ``offline``    : rover had no heartbeat or reading in the bucket
- ``invalid``    : rover was online and collection enabled, but received readings failed validation
- ``unknown``    : rover was online, no reading arrived, and collection history could not be determined
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.domain.sensors import SENSORS, TOGGLE_ORDER, TOGGLES, toggle_for_sensor
from app.domain.timeutil import day_bounds, ensure_utc, floor_bucket_5m
from app.infrastructure.database.base import utcnow
from app.infrastructure.database.models import (
    Device,
    RoverHeartbeat,
    SensorCoverageRecord,
    SensorReading,
    SensorStateEvent,
)
from app.knowledge.store import ChunkDraft
from app.processing.collection import SensorCollectionService

BUCKET = timedelta(minutes=5)
RECORDED, OFF, NO_READING, OFFLINE, INVALID, UNKNOWN = (
    "recorded",
    "off",
    "no_reading",
    "offline",
    "invalid",
    "unknown",
)
LONG_RANGE = timedelta(hours=36)


@dataclass(frozen=True)
class CoverageSpan:
    start: datetime
    end: datetime
    status: str

    @property
    def minutes(self) -> int:
        return int((self.end - self.start).total_seconds() // 60)


class CoverageTracker:
    """Computes deterministic 5-minute sensor availability & connectivity spans."""

    def __init__(
        self,
        session: Session,
        device_id: str,
        start: datetime,
        end: datetime,
        now: datetime | None = None,
    ) -> None:
        self.device_id = device_id
        self.req_start = ensure_utc(start)
        self.end = min(ensure_utc(end), ensure_utc(now or utcnow()))
        self.first = floor_bucket_5m(self.req_start)
        raw_act = session.scalar(
            sa.select(Device.collection_control_enabled_at).where(Device.id == device_id)
        )
        self.collection_control_enabled_at: datetime | None = (
            ensure_utc(raw_act) if raw_act is not None else None
        )
        self.events: dict[str, list[tuple[datetime, str, str]]] = {}
        self.seen: set[datetime] = set()
        self.recorded: dict[str, set[datetime]] = {}
        self.sensor_recorded: dict[str, set[datetime]] = {}
        self.invalid_sensors: dict[str, set[datetime]] = {}
        self.invalid_toggles: dict[str, set[datetime]] = {}

        if self.end <= self.req_start:
            return

        for toggle, state, ts, src in session.execute(
            sa.select(
                SensorStateEvent.toggle,
                SensorStateEvent.state,
                SensorStateEvent.recorded_at,
                SensorStateEvent.event_source,
            )
            .where(SensorStateEvent.device_id == device_id, SensorStateEvent.recorded_at < self.end)
            .order_by(
                SensorStateEvent.recorded_at.asc(),
                SensorStateEvent.sequence_no.asc(),
                SensorStateEvent.id.asc(),
            )
        ).all():
            self.events.setdefault(toggle, []).append((ensure_utc(ts), state, src or "device"))

        keys_to_toggle = {k: t for t, spec in TOGGLES.items() for k in spec.sensors}

        for b, hb_state in session.execute(
            sa.select(RoverHeartbeat.bucket_start, RoverHeartbeat.rover_state).where(
                RoverHeartbeat.device_id == device_id,
                RoverHeartbeat.bucket_start >= self.first,
                RoverHeartbeat.bucket_start < self.end,
            )
        ).all():
            bucket = floor_bucket_5m(b)
            self.seen.add(bucket)
            for inv_sensor in (hb_state or {}).get("invalid_sensors") or []:
                self.invalid_sensors.setdefault(inv_sensor, set()).add(bucket)
                inv_toggle = keys_to_toggle.get(inv_sensor)
                if inv_toggle:
                    self.invalid_toggles.setdefault(inv_toggle, set()).add(bucket)

        for sensor_name, ts, q_status in session.execute(
            sa.select(SensorReading.sensor_name, SensorReading.recorded_at, SensorReading.quality_status).where(
                SensorReading.device_id == device_id,
                SensorReading.recorded_at >= self.first,
                SensorReading.recorded_at < self.end,
            )
        ).all():
            bucket = floor_bucket_5m(ts)
            self.seen.add(bucket)
            toggle = keys_to_toggle.get(sensor_name)
            if q_status == "ok":
                self.sensor_recorded.setdefault(sensor_name, set()).add(bucket)
                if toggle:
                    self.recorded.setdefault(toggle, set()).add(bucket)
            elif q_status == "invalid":
                self.invalid_sensors.setdefault(sensor_name, set()).add(bucket)
                if toggle:
                    self.invalid_toggles.setdefault(toggle, set()).add(bucket)

    def known(self, toggle: str) -> bool:
        return bool(self.events.get(toggle))

    def state_at(self, toggle: str, ts: datetime) -> str | None:
        utc_ts = ensure_utc(ts)
        act = self.collection_control_enabled_at
        spec = TOGGLES.get(toggle)

        state: str | None = None
        ev_when: datetime | None = None
        ev_src: str | None = None
        for when, st, src in self.events.get(toggle, []):
            if when > utc_ts:
                break
            state = st
            ev_when = when
            ev_src = src

        if act is not None and utc_ts < act:
            # Pre-feature historical era: preserve legacy switch semantics; never apply default_enabled=False.
            return state

        if state is not None:
            if (
                act is not None
                and ev_when is not None
                and ev_when < act
                and ev_src == "device"
                and spec is not None
                and spec.software_toggle
                and not spec.default_enabled
            ):
                return "off"
            return state

        if spec is not None and spec.software_toggle:
            return "on" if spec.default_enabled else "off"
        return None

    def connected(self, bucket: datetime) -> bool:
        return bucket in self.seen

    def status(self, toggle: str, bucket: datetime) -> str:
        if bucket in self.recorded.get(toggle, ()):
            return RECORDED
        if bucket not in self.seen:
            return OFFLINE
        state = self.state_at(toggle, bucket + BUCKET - timedelta(seconds=1))
        if state == "off":
            return OFF
        if state == "invalid" or bucket in self.invalid_toggles.get(toggle, ()):
            return INVALID
        return {"on": NO_READING, "no_reading": NO_READING, "offline": OFFLINE}.get(
            state or "", UNKNOWN
        )

    def sensor_status(self, sensor_name: str, bucket: datetime) -> str:
        if bucket in self.sensor_recorded.get(sensor_name, ()):
            return RECORDED
        toggle = toggle_for_sensor(sensor_name)
        if toggle is not None:
            if bucket not in self.seen:
                return OFFLINE
            state = self.state_at(toggle, bucket + BUCKET - timedelta(seconds=1))
            if state == "off":
                return OFF
            if bucket in self.invalid_sensors.get(sensor_name, ()):
                return INVALID
            return self.status(toggle, bucket)
        if bucket not in self.seen:
            return OFFLINE
        if bucket in self.invalid_sensors.get(sensor_name, ()):
            return INVALID
        return NO_READING

    def buckets(self):
        b = self.first
        while b < self.end:
            yield b
            b += BUCKET

    def spans(self, toggle: str) -> list[CoverageSpan]:
        out: list[CoverageSpan] = []
        for b in self.buckets():
            st = self.status(toggle, b)
            start, end = max(b, self.req_start), min(b + BUCKET, self.end)
            if end <= start:
                continue
            if out and out[-1].status == st and out[-1].end == start:
                out[-1] = CoverageSpan(out[-1].start, end, st)
            else:
                out.append(CoverageSpan(start, end, st))
        return out

    def report_spans(self, toggle: str) -> list[CoverageSpan]:
        out: list[CoverageSpan] = []
        for sp in self.spans(toggle):
            if (
                sp.status in (RECORDED, NO_READING)
                and out
                and out[-1].status in (RECORDED, NO_READING)
                and out[-1].end == sp.start
            ):
                status = RECORDED if RECORDED in (out[-1].status, sp.status) else NO_READING
                out[-1] = CoverageSpan(out[-1].start, sp.end, status)
            else:
                out.append(sp)
        return out

    def window_status(self, toggle: str) -> str | None:
        statuses = {sp.status for sp in self.spans(toggle)}
        if not statuses:
            return None
        if OFF in statuses and statuses <= {OFF, OFFLINE}:
            return OFF
        if OFF in statuses and (RECORDED in statuses or NO_READING in statuses or INVALID in statuses):
            return "partly_off"
        if INVALID in statuses and RECORDED not in statuses:
            return INVALID
        if NO_READING in statuses and statuses <= {NO_READING, OFFLINE}:
            return NO_READING
        if statuses == {OFFLINE}:
            return OFFLINE
        return None


def _duration(minutes: int) -> str:
    h, m = divmod(minutes, 60)
    if h and m:
        return f"{h} h {m} min"
    return f"{h} h" if h else f"{m} min"


def _spans_text(spans: list[CoverageSpan], tz: ZoneInfo, limit: int = 6) -> str:
    multi_day = (
        len({sp.start.astimezone(tz).date() for sp in spans} | {sp.end.astimezone(tz).date() for sp in spans})
        > 1
    )
    fmt = "%a %H:%M" if multi_day else "%H:%M"
    parts = [f"{sp.start.astimezone(tz):{fmt}}–{sp.end.astimezone(tz):{fmt}}" for sp in spans[:limit]]
    if len(spans) > limit:
        parts.append(f"and {len(spans) - limit} more")
    return ", ".join(parts)


def describe_toggle_coverage(cov: CoverageTracker, toggle: str, tz: ZoneInfo) -> str | None:
    spec = TOGGLES[toggle]
    spans = cov.report_spans(toggle)
    if not spans:
        return None
    by: dict[str, list[CoverageSpan]] = {}
    for sp in spans:
        by.setdefault(sp.status, []).append(sp)
    if not cov.known(toggle) and RECORDED not in by and INVALID not in by:
        return None
    if OFF not in by and NO_READING not in by and INVALID not in by:
        if RECORDED in by or OFFLINE not in by:
            return None
        return "no readings: the rover was not connected during this period"
    long_range = (cov.end - cov.req_start) > LONG_RANGE
    parts = []
    for status, label in (
        (RECORDED, "readings recorded"),
        (OFF, "collection disabled"),
        (INVALID, "readings failed validation"),
        (NO_READING, "collection enabled but no readings"),
    ):
        group = by.get(status)
        if not group:
            continue
        if long_range:
            parts.append(f"{label} for {_duration(sum(sp.minutes for sp in group))} in total")
        else:
            extra = f" ({spec.reason_no_reading})" if status == NO_READING else ""
            parts.append(f"{label} {_spans_text(group, tz)}{extra}")
    if OFFLINE in by:
        parts.append(f"rover not connected for {_duration(sum(sp.minutes for sp in by[OFFLINE]))} of the period")
    return "; ".join(parts)


def window_missing_reasons(
    session: Session,
    device_id: str,
    window_start: datetime,
    window_end: datetime,
    present_sensors: set[str],
) -> dict[str, str]:
    cov = CoverageTracker(session, device_id, window_start, window_end, now=window_end)
    reasons: dict[str, str] = {}
    for toggle, spec in TOGGLES.items():
        active_default_off = (
            spec.software_toggle
            and not spec.default_enabled
            and (cov.collection_control_enabled_at is None or window_end > cov.collection_control_enabled_at)
        )
        if not (cov.known(toggle) or cov.invalid_toggles.get(toggle) or active_default_off):
            continue
        missing = [k for k in spec.sensors if k not in present_sensors]
        if not missing:
            continue
        st = cov.window_status(toggle)
        if st == OFF:
            why = "collection disabled (off)"
        elif st == "partly_off":
            why = "collection switched off for part of this window"
        elif st == INVALID:
            why = "received readings failed validation"
        elif st == NO_READING:
            why = f"collection was enabled but had no reading ({spec.reason_no_reading})"
        elif st == OFFLINE:
            why = "rover offline during this window"
        else:
            continue
        for key in missing:
            reasons[key] = why
    return reasons


def day_switch_lines(
    session: Session,
    device_id: str,
    day: date,
    tz: ZoneInfo,
    now: datetime | None = None,
) -> list[str]:
    start, end = day_bounds(day, tz)
    cov = CoverageTracker(session, device_id, start, end, now)
    lines: list[str] = []
    for toggle in TOGGLE_ORDER:
        txt = describe_toggle_coverage(cov, toggle, tz)
        if txt and cov.known(toggle):
            lines.append(f"{TOGGLES[toggle].short}: {txt}.")
    return lines


def sessions_document(
    session: Session,
    *,
    farm_id: str,
    device: Device,
    day: date,
    tz: ZoneInfo,
    now: datetime | None = None,
) -> ChunkDraft | None:
    start, end = day_bounds(day, tz)
    cov = CoverageTracker(session, device.id, start, end, now)
    toggles = [
        t
        for t in TOGGLE_ORDER
        if cov.known(t) or (TOGGLES[t].software_toggle and not TOGGLES[t].default_enabled and cov.seen)
    ]
    if not toggles:
        return None
    sessions: list[tuple[datetime, datetime, tuple[str, ...], tuple[str, ...]]] = []
    for b in cov.buckets():
        if not cov.connected(b):
            continue
        on = tuple(t for t in toggles if cov.status(t, b) in (RECORDED, NO_READING, INVALID))
        off = tuple(t for t in toggles if cov.status(t, b) == OFF)
        b_start, b_end = max(b, start), min(b + BUCKET, cov.end)
        if sessions and sessions[-1][2:] == (on, off) and sessions[-1][1] == b_start:
            sessions[-1] = (sessions[-1][0], b_end, on, off)
        else:
            sessions.append((b_start, b_end, on, off))
    if not sessions:
        return None

    def _names(ts: tuple[str, ...]) -> str:
        return ", ".join(TOGGLES[t].short for t in ts)

    dev_label = device.external_device_id
    lines = [f"Rover sensor on/off log for {day:%A %d %B %Y} from {dev_label} (farm time):"]
    for a, b, on, off in sessions:
        what = []
        if on:
            what.append(f"sensors on: {_names(on)}")
        if off:
            what.append(f"switched off: {_names(off)}")
        if not on:
            what.append("rover connected with every sensor off")
        lines.append(f"- {a.astimezone(tz):%H:%M}–{b.astimezone(tz):%H:%M}: " + "; ".join(what) + ".")
    return ChunkDraft(
        title=f"Rover sensor sessions · {day:%a %d %b %Y} · {dev_label}",
        content="\n".join(lines),
        time_start=sessions[0][0],
        time_end=sessions[-1][1],
        meta={
            "kind": "sessions",
            "farm_id": farm_id,
            "device_id": device.id,
            "external_device_id": dev_label,
            "date": day.isoformat(),
            "sessions": [
                {"start": a.isoformat(), "end": b.isoformat(), "on": list(on), "off": list(off)}
                for a, b, on, off in sessions
            ],
        },
    )


class CoverageService:
    """Computes and materializes device & sensor coverage summaries."""

    def __init__(self, session: Session) -> None:
        self.s = session

    def get_device_switch_state(
        self,
        *,
        device: Device,
        now: datetime | None = None,
        connected_within: timedelta = timedelta(seconds=90),
    ) -> dict:
        ref_now = ensure_utc(now or utcnow())
        last_seen = self.s.scalar(
            sa.select(sa.func.max(RoverHeartbeat.last_seen)).where(RoverHeartbeat.device_id == device.id)
        ) or device.last_seen_at

        rows = self.s.execute(
            sa.select(
                SensorStateEvent.toggle,
                SensorStateEvent.state,
                SensorStateEvent.recorded_at,
                SensorStateEvent.event_source,
            )
            .where(SensorStateEvent.device_id == device.id)
            .order_by(
                SensorStateEvent.recorded_at.asc(),
                SensorStateEvent.sequence_no.asc(),
                SensorStateEvent.id.asc(),
            )
        ).all()
        current: dict[str, tuple[str, datetime, str]] = {}
        prev: dict[str, str] = {}
        for toggle, st, ts, src in rows:
            if prev.get(toggle) != st:
                current[toggle] = (st, ensure_utc(ts), src or "device")
            prev[toggle] = st

        collection_cfg = SensorCollectionService(self.s).get_current_config(device)

        return {
            "device_id": device.id,
            "external_device_id": device.external_device_id,
            "farm_id": device.farm_id,
            "last_seen_at": last_seen.isoformat() if last_seen else None,
            "connected": bool(last_seen and (ref_now - ensure_utc(last_seen)) <= connected_within),
            "sensor_collection": collection_cfg["sensor_collection"],
            "switches": [
                {
                    "toggle": t,
                    "label": TOGGLES[t].label,
                    "short": TOGGLES[t].short,
                    "sensors": list(TOGGLES[t].sensors),
                    "state": current[t][0],
                    "event_source": current[t][2],
                    "since": current[t][1].isoformat(),
                }
                for t in TOGGLE_ORDER
                if t in current
            ],
        }

    def refresh_device_coverage(
        self,
        *,
        device: Device,
        lookback_hours: int = 24,
        now: datetime | None = None,
    ) -> list[SensorCoverageRecord]:
        ref_now = ensure_utc(now or utcnow())
        start = ref_now - timedelta(hours=lookback_hours)
        tracker = CoverageTracker(self.s, device.id, start, ref_now, now=ref_now)
        all_buckets = list(tracker.buckets())
        total_buckets = len(all_buckets)
        last_seen = self.s.scalar(
            sa.select(sa.func.max(RoverHeartbeat.last_seen)).where(RoverHeartbeat.device_id == device.id)
        ) or device.last_seen_at

        plot_id = device.default_plot_id
        plot_scope_key = plot_id or ""
        updated_records: list[SensorCoverageRecord] = []
        collection_flags = SensorCollectionService(self.s).get_current_config(device)["sensor_collection"]

        for sensor_name in SENSORS:
            bucket_statuses = [tracker.sensor_status(sensor_name, b) for b in all_buckets]
            recorded_cnt = sum(1 for st in bucket_statuses if st == RECORDED)
            off_cnt = sum(1 for st in bucket_statuses if st == OFF)
            no_read_cnt = sum(1 for st in bucket_statuses if st == NO_READING)
            offline_cnt = sum(1 for st in bucket_statuses if st == OFFLINE)
            invalid_cnt = sum(1 for st in bucket_statuses if st == INVALID)
            latest_raw = bucket_statuses[-1] if bucket_statuses else UNKNOWN

            col_toggle = toggle_for_sensor(sensor_name)
            curr_col_disabled = col_toggle in collection_flags and not collection_flags[col_toggle]

            if latest_raw == RECORDED:
                engine_status = "ok"
            elif latest_raw == OFF or (curr_col_disabled and not tracker.seen):
                engine_status = "disabled"
                if not tracker.seen:
                    latest_raw = OFF
            elif latest_raw == OFFLINE:
                engine_status = "offline"
            elif latest_raw == INVALID:
                engine_status = "invalid"
            elif latest_raw == UNKNOWN:
                engine_status = "unknown"
            else:
                engine_status = "no_reading"

            # Compute completeness strictly over active (non-disabled) periods.
            active_buckets = total_buckets - off_cnt
            completeness = (
                round((recorded_cnt / active_buckets) * 100.0, 2) if active_buckets > 0 else None
            )

            existing = self.s.scalar(
                sa.select(SensorCoverageRecord).where(
                    SensorCoverageRecord.device_id == device.id,
                    SensorCoverageRecord.sensor_name == sensor_name,
                    SensorCoverageRecord.plot_scope_key == plot_scope_key,
                )
            )
            if existing is None:
                existing = SensorCoverageRecord(
                    farm_id=device.farm_id,
                    plot_id=plot_id,
                    plot_scope_key=plot_scope_key,
                    device_id=device.id,
                    sensor_name=sensor_name,
                )
                self.s.add(existing)

            existing.status = engine_status
            existing.raw_status = latest_raw
            existing.last_seen_at = last_seen
            existing.completeness_pct = completeness
            existing.missing_count = no_read_cnt + offline_cnt + invalid_cnt
            existing.disabled = latest_raw == OFF or curr_col_disabled
            existing.disabled_count = off_cnt
            existing.offline_windows = offline_cnt
            existing.window_time = ref_now
            updated_records.append(existing)

        self.s.flush()
        return updated_records
