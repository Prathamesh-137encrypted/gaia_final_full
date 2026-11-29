"""IoT telemetry, heartbeat, and sensor-state-event ingestion service."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

import sqlalchemy as sa
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.config import Settings
from app.domain.sensors import TOGGLES
from app.domain.timeutil import ensure_utc, floor_bucket_5m, floor_window, get_tz
from app.infrastructure.database.base import utcnow
from app.infrastructure.database.models import (
    Device,
    DirtyWindow,
    Farm,
    RoverHeartbeat,
    SensorReading,
    SensorStateEvent,
    TelemetryBatchRecord,
)
from app.infrastructure.database.repositories import DeviceRepository, PlotRepository
from app.ingestion.normalization import normalize_reading_sensor_key, resolve_reading_timestamp
from app.ingestion.validation import is_soil_probe_valid, validate_sensor_value
from app.processing.collection import CollectionTimeline, SensorCollectionService

IGNORED_LEGACY_TELEMETRY_FIELDS = frozenset({"arm_deployed", "armdeployed"})


def _sanitize_rover_state(state: dict | None) -> dict:
    if not state:
        return {}
    return {k: v for k, v in state.items() if str(k).strip().lower() not in IGNORED_LEGACY_TELEMETRY_FIELDS}


class RoverStateIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    moving: bool | None = None
    soil_valid: bool | None = None
    sensor_switches: dict[str, bool] | None = None


class ReadingIn(BaseModel):
    ts: datetime | float | int | None = None
    uptime_ms: int | None = Field(default=None, ge=0)
    plot_id: str | None = Field(default=None, max_length=64)
    mission_id: str | None = Field(default=None, max_length=64)
    values: dict[str, float | int | None]
    quality_statuses: dict[str, str] | None = None
    state: RoverStateIn | None = None


class TelemetryBatchIn(BaseModel):
    device_id: str = Field(pattern=r"^[A-Za-z0-9_.\-]{1,64}$")
    batch_id: str | None = Field(default=None, max_length=128)
    plot_id: str | None = Field(default=None, max_length=64)
    mission_id: str | None = Field(default=None, max_length=64)
    sent_uptime_ms: int | None = Field(default=None, ge=0)
    sensor_switches: dict[str, bool] | None = None
    readings: list[ReadingIn] = Field(default_factory=list)


class HeartbeatIn(BaseModel):
    ts: datetime | None = None
    connection_status: Literal["online", "degraded", "offline"] = "online"
    uptime_ms: int | None = Field(default=None, ge=0)
    battery_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    battery_v: float | None = Field(default=None, ge=0.0, le=60.0)
    firmware_version: str | None = Field(default=None, max_length=64)
    plot_id: str | None = Field(default=None, max_length=64)
    rover_state: dict = Field(default_factory=dict)


class SensorStateEventItem(BaseModel):
    toggle: str = Field(min_length=1, max_length=48)
    state: Literal["on", "off", "no_reading", "offline", "unknown", "invalid"]
    ts: datetime | None = None
    plot_id: str | None = Field(default=None, max_length=64)
    meta: dict = Field(default_factory=dict)


class SensorStateEventsIn(BaseModel):
    events: list[SensorStateEventItem] = Field(min_length=1, max_length=500)


@dataclass
class IngestBatchResult:
    device_id: str
    farm_id: str
    batch_id: str | None = None
    duplicate_batch: bool = False
    accepted: int = 0
    rejected: int = 0
    discarded_disabled: int = 0
    duplicates: int = 0
    windows_marked: int = 0
    switches_changed: int = 0
    switch_changes: list[dict] = field(default_factory=list)
    discarded_by_sensor: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def warn(self, msg: str) -> None:
        if len(self.warnings) < 25 and msg not in self.warnings:
            self.warnings.append(msg)

    def to_dict(self) -> dict:
        return {
            "device_id": self.device_id,
            "farm_id": self.farm_id,
            "batch_id": self.batch_id,
            "duplicate_batch": self.duplicate_batch,
            "accepted": self.accepted,
            "rejected": self.rejected,
            "discarded_disabled": self.discarded_disabled,
            "duplicates": self.duplicates,
            "windows_marked": self.windows_marked,
            "switches_changed": self.switches_changed,
            "discarded_by_sensor": self.discarded_by_sensor,
            "warnings": self.warnings,
        }


def _upsert_rows(
    session: Session,
    model,
    rows: list[dict],
    index_elements: list[str],
    update_cols: tuple[str, ...] = (),
    returning=None,
):
    dialect = session.get_bind().dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    elif dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert
    else:
        raise RuntimeError(f"Unsupported SQL dialect for upsert: {dialect}")
    stmt = insert(model)
    if update_cols:
        col_map = {c: getattr(model, c).property.columns[0].name for c in update_cols}
        stmt = stmt.on_conflict_do_update(
            index_elements=index_elements,
            set_={col_name: stmt.excluded[col_name] for col_name in col_map.values()},
        )
    else:
        stmt = stmt.on_conflict_do_nothing(index_elements=index_elements)
    if returning is not None:
        stmt = stmt.returning(returning)
    return session.execute(stmt, rows)


class TelemetryIngestionService:
    """Validates, normalizes, deduplicates, and persists IoT telemetry batches."""

    def __init__(self, session: Session, settings: Settings) -> None:
        self.s = session
        self.settings = settings
        self.plots = PlotRepository(session)
        self.devices = DeviceRepository(session)

    def _validate_plot_and_mission(
        self,
        *,
        farm_id: str,
        default_plot_id: str | None,
        requested_plot_id: str | None,
        requested_mission_id: str | None,
    ) -> tuple[str | None, str | None, str | None]:
        plot_id = requested_plot_id if requested_plot_id is not None else default_plot_id
        if plot_id is not None:
            plot = self.plots.get_for_farm(farm_id, plot_id)
            if plot is None:
                return None, None, f"plot_id {plot_id!r} does not belong to farm {farm_id}"
            plot_id = plot.id
        mission_id = requested_mission_id
        if mission_id is not None:
            mission = self.devices.get_mission_for_farm(farm_id, mission_id)
            if mission is None:
                return None, None, f"mission_id {mission_id!r} does not belong to farm {farm_id}"
            mission_id = mission.id
        return plot_id, mission_id, None

    def _record_heartbeat_bucket(
        self,
        *,
        device: Device,
        received_at: datetime,
        plot_id: str | None = None,
        connection_status: str = "online",
        uptime_ms: int | None = None,
        battery_pct: float | None = None,
        battery_v: float | None = None,
        firmware_version: str | None = None,
        rover_state: dict | None = None,
    ) -> None:
        bucket = floor_bucket_5m(received_at)
        sanitized_state = _sanitize_rover_state(rover_state)
        existing_hb = self.s.get(RoverHeartbeat, (device.id, bucket))
        merged_hb_state = dict(existing_hb.rover_state or {}) if existing_hb else {}
        if sanitized_state:
            merged_hb_state.update(sanitized_state)

        _upsert_rows(
            self.s,
            RoverHeartbeat,
            [
                {
                    "device_id": device.id,
                    "bucket_start": bucket,
                    "farm_id": device.farm_id,
                    "plot_id": plot_id if plot_id is not None else device.default_plot_id,
                    "last_seen": received_at,
                    "connection_status": connection_status,
                    "uptime_ms": uptime_ms,
                    "battery_pct": battery_pct,
                    "battery_v": battery_v,
                    "firmware_version": firmware_version or device.firmware_version,
                    "rover_state": merged_hb_state,
                }
            ],
            ["device_id", "bucket_start"],
            update_cols=(
                "plot_id",
                "last_seen",
                "connection_status",
                "uptime_ms",
                "battery_pct",
                "battery_v",
                "firmware_version",
                "rover_state",
            ),
        )
        device.last_seen_at = received_at
        if firmware_version is not None:
            device.firmware_version = firmware_version
        if battery_pct is not None:
            device.battery_pct = battery_pct
        if battery_v is not None:
            device.battery_v = battery_v
        if sanitized_state:
            merged_dev_state = dict(device.current_state or {})
            merged_dev_state.update(sanitized_state)
            device.current_state = merged_dev_state
        if connection_status == "offline":
            device.status = "offline"
        elif device.status == "offline":
            device.status = "active"

    def _record_invalid_buckets(
        self,
        *,
        device: Device,
        plot_id: str | None,
        received_at: datetime,
        invalid_buckets: dict[datetime, set[str]],
    ) -> None:
        for bucket, sensors in invalid_buckets.items():
            existing_hb = self.s.get(RoverHeartbeat, (device.id, bucket))
            hb_state = dict(existing_hb.rover_state or {}) if existing_hb else {}
            existing_invalid = set(hb_state.get("invalid_sensors") or [])
            existing_invalid.update(sensors)
            hb_state["invalid_sensors"] = sorted(existing_invalid)
            _upsert_rows(
                self.s,
                RoverHeartbeat,
                [
                    {
                        "device_id": device.id,
                        "bucket_start": bucket,
                        "farm_id": device.farm_id,
                        "plot_id": plot_id if plot_id is not None else device.default_plot_id,
                        "last_seen": existing_hb.last_seen if existing_hb else received_at,
                        "connection_status": existing_hb.connection_status if existing_hb else "online",
                        "uptime_ms": existing_hb.uptime_ms if existing_hb else None,
                        "battery_pct": existing_hb.battery_pct if existing_hb else None,
                        "battery_v": existing_hb.battery_v if existing_hb else None,
                        "firmware_version": (
                            existing_hb.firmware_version if existing_hb else device.firmware_version
                        ),
                        "rover_state": hb_state,
                    }
                ],
                ["device_id", "bucket_start"],
                update_cols=("rover_state",),
            )

    def _record_switches(
        self,
        *,
        device: Device,
        plot_id: str | None,
        timeline: list[tuple[datetime, dict[str, bool]]],
        received_at: datetime,
        result: IngestBatchResult,
        collection_timeline: CollectionTimeline,
        collection_svc: SensorCollectionService,
        last_cache: dict[str, str | None],
    ) -> None:
        for ts, switches in sorted(timeline, key=lambda item: item[0]):
            for raw_toggle, is_on in switches.items():
                toggle = raw_toggle.strip().lower().replace("-", "_")
                if toggle not in TOGGLES:
                    result.warn(f"unknown sensor switch {raw_toggle!r}")
                    continue
                spec = TOGGLES[toggle]
                if toggle == "soil_moisture" or (
                    spec.software_toggle
                    and collection_timeline.has_source_history(toggle, "mobile_app", "farm_admin", "admin", "api")
                ):
                    result.warn(
                        f"device switch {raw_toggle!r} ignored: {toggle} collection is managed by Backend configuration"
                    )
                    continue
                state = "on" if is_on else "off"
                if toggle not in last_cache:
                    last_cache[toggle] = self.s.scalar(
                        sa.select(SensorStateEvent.state)
                        .where(
                            SensorStateEvent.device_id == device.id,
                            SensorStateEvent.toggle == toggle,
                            SensorStateEvent.recorded_at <= ts,
                        )
                        .order_by(SensorStateEvent.recorded_at.desc(), SensorStateEvent.id.desc())
                        .limit(1)
                    )
                prev_state = last_cache[toggle]
                if prev_state == state:
                    continue
                last_cache[toggle] = state
                seq_no = collection_svc._next_sequence_no(device.id, toggle)
                _upsert_rows(
                    self.s,
                    SensorStateEvent,
                    [
                        {
                            "farm_id": device.farm_id,
                            "plot_id": plot_id,
                            "device_id": device.id,
                            "toggle": toggle,
                            "state": state,
                            "previous_state": prev_state,
                            "event_source": "device",
                            "sequence_no": seq_no,
                            "recorded_at": ts,
                            "received_at": received_at,
                            "meta": {"sensor_name": toggle, "event_source": "device", "sequence_no": seq_no},
                        }
                    ],
                    ["device_id", "toggle", "recorded_at"],
                )
                collection_timeline.record_local_event(toggle, ts, state, source="device")
                result.switch_changes.append({"toggle": toggle, "state": state, "ts": ts.isoformat()})
        result.switches_changed = len(result.switch_changes)

    def ingest_batch(
        self,
        *,
        device: Device,
        batch: TelemetryBatchIn,
        received_at: datetime | None = None,
    ) -> IngestBatchResult:
        if len(batch.readings) > self.settings.max_telemetry_batch_size:
            raise ValueError(
                f"Batch reading count ({len(batch.readings)}) exceeds MAX_TELEMETRY_BATCH_SIZE "
                f"({self.settings.max_telemetry_batch_size})."
            )

        recv_utc = ensure_utc(received_at or utcnow())
        farm = self.s.get(Farm, device.farm_id)
        tz = get_tz(farm.timezone if farm else self.settings.default_timezone)
        result = IngestBatchResult(
            device_id=device.id,
            farm_id=device.farm_id,
            batch_id=batch.batch_id,
        )

        # Validate batch-level plot & mission
        batch_plot_id, batch_mission_id, scope_err = self._validate_plot_and_mission(
            farm_id=device.farm_id,
            default_plot_id=device.default_plot_id,
            requested_plot_id=batch.plot_id,
            requested_mission_id=batch.mission_id,
        )
        if scope_err:
            raise ValueError(scope_err)

        payload_hash = hashlib.sha256(
            json.dumps(batch.model_dump(mode="json"), sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

        # Always record heartbeat even on duplicate or empty-reading batches
        self._record_heartbeat_bucket(device=device, received_at=recv_utc, plot_id=batch_plot_id)

        if batch.batch_id:
            existing_batch = self.s.scalar(
                sa.select(TelemetryBatchRecord).where(
                    TelemetryBatchRecord.device_id == device.id,
                    TelemetryBatchRecord.batch_id == batch.batch_id,
                )
            )
            if existing_batch is not None:
                total_vals = sum(len(r.values) for r in batch.readings)
                result.duplicate_batch = True
                result.duplicates = total_vals
                result.warn(f"duplicate batch_id {batch.batch_id!r} ignored idempotently")
                return result

        deduped_rows: dict[tuple[str, datetime], dict] = {}
        invalid_buckets: dict[datetime, set[str]] = {}
        switch_last_cache: dict[str, str | None] = {}
        collection_svc = SensorCollectionService(self.s)
        collection_timeline = CollectionTimeline(self.s, device.id)

        for reading in batch.readings:
            r_plot_id, r_mission_id, r_err = self._validate_plot_and_mission(
                farm_id=device.farm_id,
                default_plot_id=batch_plot_id,
                requested_plot_id=reading.plot_id,
                requested_mission_id=reading.mission_id or batch_mission_id,
            )
            n_vals = sum(
                1
                for k in reading.values
                if k.strip().lower().replace("-", "_").replace(" ", "_") not in IGNORED_LEGACY_TELEMETRY_FIELDS
            )
            if r_err:
                result.rejected += n_vals
                result.warn(r_err)
                continue

            resolved_ts, ts_err = resolve_reading_timestamp(
                ts=reading.ts,
                uptime_ms=reading.uptime_ms,
                sent_uptime_ms=batch.sent_uptime_ms,
                received_at=recv_utc,
            )
            if resolved_ts is None:
                result.rejected += n_vals
                result.warn(ts_err or "invalid reading timestamp")
                continue

            if reading.state and reading.state.sensor_switches:
                self._record_switches(
                    device=device,
                    plot_id=r_plot_id,
                    timeline=[(resolved_ts, reading.state.sensor_switches)],
                    received_at=recv_utc,
                    result=result,
                    collection_timeline=collection_timeline,
                    collection_svc=collection_svc,
                    last_cache=switch_last_cache,
                )

            soil_ok = is_soil_probe_valid(
                moving=reading.state.moving if reading.state else None,
                soil_valid=reading.state.soil_valid if reading.state else None,
            )

            for raw_key, raw_val in reading.values.items():
                cleaned_raw = raw_key.strip().lower().replace("-", "_").replace(" ", "_")
                if cleaned_raw in IGNORED_LEGACY_TELEMETRY_FIELDS:
                    continue

                canonical = normalize_reading_sensor_key(
                    raw_key, allow_unregistered=self.settings.allow_unregistered_sensors
                )
                if canonical is None:
                    result.rejected += 1
                    result.warn(f"unknown or invalid sensor alias {raw_key!r}")
                    continue

                enabled, toggle_key = collection_timeline.is_sensor_enabled_at(canonical, resolved_ts)
                if not enabled:
                    result.discarded_disabled += 1
                    result.discarded_by_sensor[canonical] = (
                        result.discarded_by_sensor.get(canonical, 0) + 1
                    )
                    result.warn(
                        f"{canonical} discarded at {resolved_ts.isoformat()}: collection disabled ({toggle_key})"
                    )
                    continue

                explicit_q = (
                    reading.quality_statuses.get(raw_key) or reading.quality_statuses.get(canonical)
                    if reading.quality_statuses
                    else None
                )
                validated, val_err = validate_sensor_value(
                    canonical_key=canonical,
                    raw_value=raw_val,
                    explicit_quality=explicit_q,
                    soil_probe_ok=soil_ok,
                )
                if validated is None:
                    result.rejected += 1
                    invalid_buckets.setdefault(floor_bucket_5m(resolved_ts), set()).add(canonical)
                    if val_err:
                        result.warn(val_err)
                    continue

                if canonical == "battery_v" and validated.value is not None:
                    device.battery_v = validated.value

                deduped_rows[(canonical, resolved_ts)] = {
                    "farm_id": device.farm_id,
                    "plot_id": r_plot_id,
                    "device_id": device.id,
                    "mission_id": r_mission_id,
                    "sensor_name": validated.sensor_name,
                    "value": validated.value,
                    "unit": validated.unit,
                    "quality_status": validated.quality_status,
                    "recorded_at": resolved_ts,
                    "received_at": recv_utc,
                    "calibration_version": validated.calibration_version,
                    "meta": validated.metadata,
                }

        if batch.sensor_switches:
            self._record_switches(
                device=device,
                plot_id=batch_plot_id,
                timeline=[(recv_utc, batch.sensor_switches)],
                received_at=recv_utc,
                result=result,
                collection_timeline=collection_timeline,
                collection_svc=collection_svc,
                last_cache=switch_last_cache,
            )

        if invalid_buckets:
            self._record_invalid_buckets(
                device=device,
                plot_id=batch_plot_id,
                received_at=recv_utc,
                invalid_buckets=invalid_buckets,
            )

        if deduped_rows:
            rows_list = list(deduped_rows.values())
            inserted = _upsert_rows(
                self.s,
                SensorReading,
                rows_list,
                ["device_id", "sensor_name", "recorded_at"],
                returning=SensorReading.id,
            )
            inserted_count = len(inserted.all())
            result.accepted = inserted_count
            result.duplicates = len(rows_list) - inserted_count

            dirty_keys = {
                (device.id, floor_window(row["recorded_at"], self.settings.sensor_window_minutes, tz))
                for row in rows_list
            }
            dirty_rows = [
                {
                    "device_id": dev_id,
                    "window_start": win_start,
                    "farm_id": device.farm_id,
                    "marked_at": recv_utc,
                    "retry_count": 0,
                    "last_error": None,
                }
                for dev_id, win_start in dirty_keys
            ]
            _upsert_rows(
                self.s,
                DirtyWindow,
                dirty_rows,
                ["device_id", "window_start"],
                update_cols=("marked_at", "last_error"),
            )
            result.windows_marked = len(dirty_rows)

        if batch.batch_id:
            self.s.add(
                TelemetryBatchRecord(
                    farm_id=device.farm_id,
                    device_id=device.id,
                    batch_id=batch.batch_id,
                    payload_hash=payload_hash,
                    reading_count=len(batch.readings),
                    accepted_count=result.accepted,
                    rejected_count=result.rejected,
                    duplicate_count=result.duplicates,
                    received_at=recv_utc,
                )
            )
            self.s.flush()

        return result

    def record_heartbeat(
        self,
        *,
        device: Device,
        payload: HeartbeatIn,
        received_at: datetime | None = None,
    ) -> dict:
        recv_utc = ensure_utc(payload.ts or received_at or utcnow())
        plot_id, _, err = self._validate_plot_and_mission(
            farm_id=device.farm_id,
            default_plot_id=device.default_plot_id,
            requested_plot_id=payload.plot_id,
            requested_mission_id=None,
        )
        if err:
            raise ValueError(err)
        self._record_heartbeat_bucket(
            device=device,
            received_at=recv_utc,
            plot_id=plot_id,
            connection_status=payload.connection_status,
            uptime_ms=payload.uptime_ms,
            battery_pct=payload.battery_pct,
            battery_v=payload.battery_v,
            firmware_version=payload.firmware_version,
            rover_state=payload.rover_state,
        )
        self.s.flush()
        return {
            "device_id": device.id,
            "external_device_id": device.external_device_id,
            "farm_id": device.farm_id,
            "plot_id": plot_id,
            "connection_status": payload.connection_status,
            "last_seen_at": recv_utc.isoformat(),
        }

    def record_sensor_events(
        self,
        *,
        device: Device,
        payload: SensorStateEventsIn,
        received_at: datetime | None = None,
    ) -> dict:
        recv_utc = ensure_utc(received_at or utcnow())
        collection_svc = SensorCollectionService(self.s)
        timeline = CollectionTimeline(self.s, device.id)
        recorded = 0
        warnings: list[str] = []
        for item in payload.events:
            toggle = item.toggle.strip().lower().replace("-", "_")
            if toggle not in TOGGLES and not self.settings.allow_unregistered_sensors:
                warnings.append(f"unknown toggle {item.toggle!r} skipped")
                continue
            spec = TOGGLES.get(toggle)
            if item.state in ("on", "off") and (
                toggle == "soil_moisture"
                or (
                    spec is not None
                    and spec.software_toggle
                    and timeline.has_source_history(toggle, "mobile_app", "farm_admin", "admin", "api")
                )
            ):
                warnings.append(
                    f"device sensor event for {toggle!r} skipped: managed by Backend collection configuration"
                )
                continue
            plot_id, _, err = self._validate_plot_and_mission(
                farm_id=device.farm_id,
                default_plot_id=device.default_plot_id,
                requested_plot_id=item.plot_id,
                requested_mission_id=None,
            )
            if err:
                warnings.append(err)
                continue
            ev_ts = ensure_utc(item.ts or recv_utc)
            prev_state = self.s.scalar(
                sa.select(SensorStateEvent.state)
                .where(
                    SensorStateEvent.device_id == device.id,
                    SensorStateEvent.toggle == toggle,
                    SensorStateEvent.recorded_at <= ev_ts,
                )
                .order_by(SensorStateEvent.recorded_at.desc(), SensorStateEvent.id.desc())
                .limit(1)
            )
            seq_no = collection_svc._next_sequence_no(device.id, toggle)
            meta = dict(item.meta or {})
            meta.setdefault("sensor_name", toggle)
            meta.setdefault("event_source", "device")
            res = _upsert_rows(
                self.s,
                SensorStateEvent,
                [
                    {
                        "farm_id": device.farm_id,
                        "plot_id": plot_id,
                        "device_id": device.id,
                        "toggle": toggle,
                        "state": item.state,
                        "previous_state": prev_state,
                        "event_source": "device",
                        "sequence_no": seq_no,
                        "recorded_at": ev_ts,
                        "received_at": recv_utc,
                        "meta": meta,
                    }
                ],
                ["device_id", "toggle", "recorded_at"],
                update_cols=("state", "previous_state", "event_source", "sequence_no", "meta"),
                returning=SensorStateEvent.id,
            )
            if res.all():
                recorded += 1
        self._record_heartbeat_bucket(device=device, received_at=recv_utc)
        self.s.flush()
        return {"device_id": device.id, "recorded": recorded, "warnings": warnings}
