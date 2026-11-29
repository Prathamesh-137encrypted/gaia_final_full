"""Software-controlled sensor collection state resolution and transition audit service."""

from __future__ import annotations

from bisect import bisect_right
from datetime import datetime, timedelta
from typing import Iterable

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.domain.sensors import (
    COLLECTION_TOGGLES,
    TOGGLES,
    default_collection_state,
    normalize_collection_toggle_key,
    toggle_for_sensor,
)
from app.domain.timeutil import ensure_utc
from app.infrastructure.database.base import utcnow
from app.infrastructure.database.models import Device, SensorStateEvent

COLLECTION_STATES = ("on", "off")


class CollectionTimeline:
    """In-memory timestamp-aware resolver for effective sensor collection state.

    When ``device.collection_control_enabled_at`` is set (migrated pre-existing devices),
    timestamps strictly earlier than that boundary preserve legacy ingestion semantics
    (valid readings and unconfigured soil probes are not retroactively treated as ``off``).
    Newly registered devices have ``collection_control_enabled_at = None``, meaning software
    collection defaults and transitions govern their entire lifetime.
    """

    def __init__(
        self,
        session: Session,
        device_id: str,
        *,
        up_to: datetime | None = None,
    ) -> None:
        self.device_id = device_id
        raw_act = session.scalar(
            sa.select(Device.collection_control_enabled_at).where(Device.id == device_id)
        )
        self.activation_ts: datetime | None = ensure_utc(raw_act) if raw_act is not None else None
        self._times: dict[str, list[datetime]] = {}
        self._states: dict[str, list[str]] = {}
        self._sources: dict[str, list[str]] = {}

        stmt = (
            sa.select(
                SensorStateEvent.toggle,
                SensorStateEvent.recorded_at,
                SensorStateEvent.state,
                SensorStateEvent.event_source,
            )
            .where(
                SensorStateEvent.device_id == device_id,
                SensorStateEvent.state.in_(COLLECTION_STATES),
            )
            .order_by(
                SensorStateEvent.recorded_at.asc(),
                SensorStateEvent.sequence_no.asc(),
                SensorStateEvent.id.asc(),
            )
        )
        if up_to is not None:
            stmt = stmt.where(SensorStateEvent.recorded_at <= ensure_utc(up_to))

        for toggle, rec_at, state, source in session.execute(stmt).all():
            ts = ensure_utc(rec_at)
            self._times.setdefault(toggle, []).append(ts)
            self._states.setdefault(toggle, []).append(state)
            self._sources.setdefault(toggle, []).append(source or "device")

    def has_history(self, toggle: str) -> bool:
        return bool(self._times.get(toggle))

    def has_source_history(self, toggle: str, *sources: str) -> bool:
        allowed = set(sources)
        return any(src in allowed for src in self._sources.get(toggle, ()))

    def is_collection_active_at(self, ts: datetime) -> bool:
        return self.activation_ts is None or ensure_utc(ts) >= self.activation_ts

    def state_at(self, toggle: str, ts: datetime) -> str:
        """Return effective collection state ('on' or 'off') at *ts*."""
        utc_ts = ensure_utc(ts)
        spec = TOGGLES.get(toggle)
        act = self.activation_ts

        if act is not None and utc_ts < act:
            # Pre-activation legacy data: honour explicit switch events if any exist,
            # otherwise preserve legacy active semantics (never inherit default_enabled=False).
            times = self._times.get(toggle)
            if times:
                idx = bisect_right(times, utc_ts) - 1
                if idx >= 0:
                    return self._states[toggle][idx]
            return "on"

        times = self._times.get(toggle)
        if times:
            idx = bisect_right(times, utc_ts) - 1
            if idx >= 0:
                ev_ts = times[idx]
                ev_src = self._sources[toggle][idx]
                # Pre-activation device switch hints must not bypass post-activation default-off
                # semantics for software toggles like soil_moisture.
                if (
                    act is not None
                    and ev_ts < act
                    and ev_src == "device"
                    and spec is not None
                    and spec.software_toggle
                    and not spec.default_enabled
                ):
                    return "off"
                return self._states[toggle][idx]

        if spec is None:
            return "on"
        return "on" if spec.default_enabled else "off"

    def is_toggle_enabled_at(self, toggle: str, ts: datetime) -> bool:
        return self.state_at(toggle, ts) == "on"

    def is_sensor_enabled_at(self, sensor_name: str, ts: datetime) -> tuple[bool, str | None]:
        """Return ``(enabled, toggle_key)`` for *sensor_name* at *ts*."""
        toggle = toggle_for_sensor(sensor_name)
        if toggle is None:
            return True, None
        return self.is_toggle_enabled_at(toggle, ts), toggle

    def record_local_event(self, toggle: str, ts: datetime, state: str, source: str = "device") -> None:
        """Append an in-batch event in sorted order so subsequent lookups see it immediately."""
        utc_ts = ensure_utc(ts)
        times = self._times.setdefault(toggle, [])
        states = self._states.setdefault(toggle, [])
        sources = self._sources.setdefault(toggle, [])
        idx = bisect_right(times, utc_ts)
        times.insert(idx, utc_ts)
        states.insert(idx, state)
        sources.insert(idx, source)

    def interval_breakdown(self, toggle: str | None, start: datetime, end: datetime) -> dict:
        """Compute exact enabled and disabled minutes over ``[start, end)`` for *toggle*."""
        s_utc = ensure_utc(start)
        e_utc = ensure_utc(end)
        if e_utc <= s_utc:
            return {
                "enabled_minutes": 0.0,
                "disabled_minutes": 0.0,
                "had_enabled": False,
                "had_disabled": False,
            }
        if toggle is None:
            mins = round((e_utc - s_utc).total_seconds() / 60.0, 2)
            return {
                "enabled_minutes": mins,
                "disabled_minutes": 0.0,
                "had_enabled": True,
                "had_disabled": False,
            }
        boundaries = {s_utc, e_utc}
        for t in self._times.get(toggle, []):
            if s_utc < t < e_utc:
                boundaries.add(t)
        if self.activation_ts is not None and s_utc < self.activation_ts < e_utc:
            boundaries.add(self.activation_ts)
        points = sorted(boundaries)

        en_sec = 0.0
        off_sec = 0.0
        for a, b in zip(points, points[1:]):
            seg = (b - a).total_seconds()
            if self.state_at(toggle, a) == "on":
                en_sec += seg
            else:
                off_sec += seg
        return {
            "enabled_minutes": round(en_sec / 60.0, 2),
            "disabled_minutes": round(off_sec / 60.0, 2),
            "had_enabled": en_sec > 0,
            "had_disabled": off_sec > 0,
        }


class SensorCollectionService:
    """Manages software-controlled sensor collection toggles and audit transitions."""

    def __init__(self, session: Session) -> None:
        self.s = session

    def _latest_authoritative_event(
        self,
        device: Device,
        toggle: str,
    ) -> SensorStateEvent | None:
        ev = self.s.scalar(
            sa.select(SensorStateEvent)
            .where(
                SensorStateEvent.device_id == device.id,
                SensorStateEvent.toggle == toggle,
                SensorStateEvent.state.in_(COLLECTION_STATES),
            )
            .order_by(
                SensorStateEvent.recorded_at.desc(),
                SensorStateEvent.sequence_no.desc(),
                SensorStateEvent.id.desc(),
            )
            .limit(1)
        )
        if ev is None:
            return None
        spec = TOGGLES.get(toggle)
        act = ensure_utc(device.collection_control_enabled_at) if device.collection_control_enabled_at else None
        if (
            act is not None
            and ensure_utc(ev.recorded_at) < act
            and ev.event_source == "device"
            and spec is not None
            and spec.software_toggle
            and not spec.default_enabled
        ):
            return None
        return ev

    def _next_sequence_no(self, device_id: str, toggle: str) -> int:
        max_seq = self.s.scalar(
            sa.select(sa.func.max(SensorStateEvent.sequence_no)).where(
                SensorStateEvent.device_id == device_id,
                SensorStateEvent.toggle == toggle,
            )
        )
        if max_seq is not None:
            return int(max_seq) + 1
        existing_cnt = int(
            self.s.scalar(
                sa.select(sa.func.count(SensorStateEvent.id)).where(
                    SensorStateEvent.device_id == device_id,
                    SensorStateEvent.toggle == toggle,
                )
            )
            or 0
        )
        return existing_cnt + 1

    def _device_latest_event_ts(self, device_id: str) -> datetime | None:
        raw = self.s.scalar(
            sa.select(sa.func.max(SensorStateEvent.recorded_at)).where(
                SensorStateEvent.device_id == device_id,
            )
        )
        return ensure_utc(raw) if raw is not None else None

    def initialize_device_collection(
        self,
        *,
        device: Device,
        effective_at: datetime | None = None,
        event_source: str = "system_init",
    ) -> dict:
        """Persist explicit initial software-collection states for a newly registered device."""
        now_utc = ensure_utc(utcnow())
        eff_ts = ensure_utc(effective_at or device.created_at or now_utc)
        device.collection_control_enabled_at = None

        for toggle_key, spec in COLLECTION_TOGGLES.items():
            existing = self._latest_authoritative_event(device, toggle_key)
            if existing is not None:
                continue
            init_state = "on" if spec.default_enabled else "off"
            seq_no = self._next_sequence_no(device.id, toggle_key)
            ev = SensorStateEvent(
                farm_id=device.farm_id,
                plot_id=device.default_plot_id,
                device_id=device.id,
                toggle=toggle_key,
                state=init_state,
                previous_state=None,
                event_source=event_source,
                sequence_no=seq_no,
                recorded_at=eff_ts,
                received_at=now_utc,
                meta={
                    "sensor_name": toggle_key,
                    "previous_state": None,
                    "new_state": init_state,
                    "event_source": event_source,
                    "sequence_no": seq_no,
                    "initial_default": True,
                },
            )
            self.s.add(ev)

        self.s.flush()
        config = self.get_current_config(device)
        current_state = dict(device.current_state or {})
        current_state["sensor_collection"] = dict(config["sensor_collection"])
        device.current_state = current_state
        self.s.flush()
        return config

    def get_effective_state_at(self, device_id: str, toggle: str, ts: datetime) -> str:
        return CollectionTimeline(self.s, device_id, up_to=ts).state_at(toggle, ts)

    def get_current_config(self, device: Device) -> dict:
        collection_flags = default_collection_state()
        details: list[dict] = []
        latest_ts: datetime | None = None

        for toggle_key, spec in COLLECTION_TOGGLES.items():
            latest = self._latest_authoritative_event(device, toggle_key)
            if latest is not None:
                enabled = latest.state == "on"
                rec_ts = ensure_utc(latest.recorded_at)
                if latest_ts is None or rec_ts > latest_ts:
                    latest_ts = rec_ts
                details.append(
                    {
                        "sensor": toggle_key,
                        "enabled": enabled,
                        "default_enabled": spec.default_enabled,
                        "sensors": list(spec.sensors),
                        "description": spec.description,
                        "effective_at": rec_ts.isoformat(),
                        "previous_state": latest.previous_state,
                        "event_source": latest.event_source,
                        "sequence_no": latest.sequence_no,
                        "configured": True,
                    }
                )
            else:
                enabled = spec.default_enabled
                details.append(
                    {
                        "sensor": toggle_key,
                        "enabled": enabled,
                        "default_enabled": spec.default_enabled,
                        "sensors": list(spec.sensors),
                        "description": spec.description,
                        "effective_at": (
                            ensure_utc(device.collection_control_enabled_at).isoformat()
                            if device.collection_control_enabled_at
                            else None
                        ),
                        "previous_state": None,
                        "event_source": "default",
                        "sequence_no": None,
                        "configured": False,
                    }
                )
            collection_flags[toggle_key] = enabled

        return {
            "device_id": device.id,
            "external_device_id": device.external_device_id,
            "farm_id": device.farm_id,
            "plot_id": device.default_plot_id,
            "collection_control_enabled_at": (
                ensure_utc(device.collection_control_enabled_at).isoformat()
                if device.collection_control_enabled_at
                else None
            ),
            "sensor_collection": collection_flags,
            "sensors": details,
            "effective_at": latest_ts.isoformat() if latest_ts else None,
        }

    def update_collection(
        self,
        *,
        device: Device,
        sensors: dict[str, bool],
        event_source: str = "mobile_app",
        plot_id: str | None = None,
        effective_at: datetime | None = None,
        actor_user_id: str | None = None,
    ) -> dict:
        if not sensors:
            raise ValueError("sensors mapping must include at least one supported sensor toggle.")

        normalized: dict[str, bool] = {}
        for raw_key, value in sensors.items():
            toggle = normalize_collection_toggle_key(raw_key)
            if toggle is None:
                supported = ", ".join(COLLECTION_TOGGLES.keys())
                raise ValueError(
                    f"Sensor {raw_key!r} does not support software collection toggles "
                    f"(supported: {supported})."
                )
            if not isinstance(value, bool):
                raise ValueError(f"Collection state for {raw_key!r} must be a boolean.")
            if toggle in normalized and normalized[toggle] != value:
                raise ValueError(f"Conflicting boolean values supplied for sensor {toggle!r}.")
            normalized[toggle] = value

        now_utc = ensure_utc(utcnow())
        if effective_at is not None:
            eff_ts = ensure_utc(effective_at)
        else:
            last_ev_ts = self._device_latest_event_ts(device.id)
            eff_ts = now_utc
            if last_ev_ts is not None and eff_ts <= last_ev_ts:
                eff_ts = last_ev_ts + timedelta(microseconds=1)

        effective_plot_id = plot_id if plot_id is not None else device.default_plot_id
        changes: list[dict] = []

        for toggle, enabled in normalized.items():
            latest = self._latest_authoritative_event(device, toggle)
            prev_state = (
                latest.state
                if latest is not None
                else ("on" if COLLECTION_TOGGLES[toggle].default_enabled else "off")
            )
            new_state = "on" if enabled else "off"
            if prev_state == new_state:
                continue

            seq_no = self._next_sequence_no(device.id, toggle)
            meta = {
                "sensor_name": toggle,
                "previous_state": prev_state,
                "new_state": new_state,
                "event_source": event_source,
                "sequence_no": seq_no,
            }
            if actor_user_id:
                meta["actor_user_id"] = actor_user_id

            ev = SensorStateEvent(
                farm_id=device.farm_id,
                plot_id=effective_plot_id,
                device_id=device.id,
                toggle=toggle,
                state=new_state,
                previous_state=prev_state,
                event_source=event_source,
                sequence_no=seq_no,
                recorded_at=eff_ts,
                received_at=now_utc,
                meta=meta,
            )
            self.s.add(ev)
            changes.append(
                {
                    "sensor": toggle,
                    "previous_state": prev_state,
                    "new_state": new_state,
                    "effective_at": eff_ts.isoformat(),
                    "event_source": event_source,
                    "sequence_no": seq_no,
                }
            )

        self.s.flush()
        config = self.get_current_config(device)
        current_state = dict(device.current_state or {})
        current_state["sensor_collection"] = dict(config["sensor_collection"])
        if changes or not current_state.get("sensor_collection_updated_at"):
            current_state["sensor_collection_updated_at"] = (
                eff_ts.isoformat() if changes else config["effective_at"]
            )
        device.current_state = current_state
        self.s.flush()

        config["effective_at"] = eff_ts.isoformat() if changes else config["effective_at"]
        config["changes"] = changes
        config["status"] = "updated" if changes else "unchanged"
        return config


def build_collection_timelines(
    session: Session,
    device_ids: Iterable[str],
    *,
    up_to: datetime | None = None,
) -> dict[str, CollectionTimeline]:
    return {
        dev_id: CollectionTimeline(session, dev_id, up_to=up_to)
        for dev_id in sorted(set(device_ids))
    }
