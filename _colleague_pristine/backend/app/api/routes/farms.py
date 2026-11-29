"""Farm management, memberships, farm telemetry, history, and coverage endpoints."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import get_container, get_current_user, get_db, require_farm_membership
from app.api.schemas.farms import FarmCreate, FarmOut, FarmUpdate, MembershipCreate, MembershipOut
from app.container import Container
from app.domain.auth import AuthenticatedUser
from app.domain.sensors import SENSORS, get_sensor_definition
from app.domain.timeutil import ensure_utc, get_tz
from app.infrastructure.database.base import utcnow
from app.infrastructure.database.models import Farm
from app.infrastructure.database.repositories import (
    DeviceRepository,
    FarmRepository,
    PlotRepository,
    TelemetryQueryRepository,
    UserRepository,
)
from app.processing.coverage import CoverageService

router = APIRouter(prefix="/farms", tags=["farms"])


def _farm_out(farm: Farm, role: str | None = None) -> FarmOut:
    return FarmOut(
        id=farm.id,
        name=farm.name,
        region=farm.region,
        latitude=farm.latitude,
        longitude=farm.longitude,
        timezone=farm.timezone,
        metadata=dict(farm.meta or {}),
        role=role,
        created_at=farm.created_at,
        updated_at=farm.updated_at,
    )


@router.post("", response_model=FarmOut, status_code=201)
def create_farm(
    body: FarmCreate,
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> FarmOut:
    # Validate timezone early
    get_tz(body.timezone)
    farm, membership = FarmRepository(session).create_with_owner(
        owner_user_id=current.user_id,
        name=body.name,
        region=body.region,
        latitude=body.latitude,
        longitude=body.longitude,
        timezone=body.timezone,
        meta=body.metadata,
    )
    session.commit()
    return _farm_out(farm, membership.role)


@router.get("", response_model=list[FarmOut])
def list_my_farms(
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> list[FarmOut]:
    items = FarmRepository(session).list_for_user(current.user_id)
    return [_farm_out(f, role) for f, role in items]


@router.get("/{farm_id}", response_model=FarmOut)
def get_farm(
    farm_id: str,
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> FarmOut:
    require_farm_membership(farm_id=farm_id, user=current, session=session, min_role="viewer")
    repo = FarmRepository(session)
    farm = repo.get(farm_id)
    if farm is None:
        raise HTTPException(404, "Farm not found.")
    m = repo.get_membership(current.user_id, farm_id)
    return _farm_out(farm, m.role if m else None)


@router.patch("/{farm_id}", response_model=FarmOut)
def update_farm(
    farm_id: str,
    body: FarmUpdate,
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> FarmOut:
    require_farm_membership(farm_id=farm_id, user=current, session=session, min_role="farm_admin")
    repo = FarmRepository(session)
    farm = repo.get(farm_id)
    if farm is None:
        raise HTTPException(404, "Farm not found.")
    if body.name is not None:
        farm.name = body.name.strip()
    if body.region is not None:
        farm.region = body.region.strip()
    if body.latitude is not None:
        farm.latitude = body.latitude
    if body.longitude is not None:
        farm.longitude = body.longitude
    if body.timezone is not None:
        get_tz(body.timezone)
        farm.timezone = body.timezone
    if body.metadata is not None:
        farm.meta = dict(body.metadata)
    session.commit()
    m = repo.get_membership(current.user_id, farm_id)
    return _farm_out(farm, m.role if m else None)


@router.post("/{farm_id}/memberships", response_model=MembershipOut, status_code=201)
def add_farm_membership(
    farm_id: str,
    body: MembershipCreate,
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> MembershipOut:
    require_farm_membership(farm_id=farm_id, user=current, session=session, min_role="farm_owner")
    if UserRepository(session).get(body.user_id) is None:
        raise HTTPException(404, f"User {body.user_id!r} not found.")
    repo = FarmRepository(session)
    if repo.get_membership(body.user_id, farm_id) is not None:
        raise HTTPException(409, "User already has an active membership in this farm.")
    m = repo.add_membership(user_id=body.user_id, farm_id=farm_id, role=body.role)
    session.commit()
    return MembershipOut(
        id=m.id,
        user_id=m.user_id,
        farm_id=m.farm_id,
        role=m.role,
        is_active=m.is_active,
        created_at=m.created_at,
    )


@router.get("/{farm_id}/telemetry")
def get_farm_telemetry(
    farm_id: str,
    plot_id: str | None = Query(default=None),
    device_id: str | None = Query(default=None),
    hours: int = Query(default=24, ge=1, le=720),
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> dict:
    """Return latest per-sensor readings plus aggregated summaries including the current open window."""
    require_farm_membership(farm_id=farm_id, user=current, session=session, min_role="viewer")
    farm = FarmRepository(session).get(farm_id)
    if farm is None:
        raise HTTPException(404, "Farm not found.")
    if plot_id and PlotRepository(session).get_for_farm(farm_id, plot_id) is None:
        raise HTTPException(404, f"Plot {plot_id!r} not found in farm {farm_id}.")
    resolved_dev_id: str | None = None
    if device_id:
        dev = DeviceRepository(session).get_for_farm(farm_id, device_id)
        if dev is None:
            raise HTTPException(404, f"Device {device_id!r} not found in farm {farm_id}.")
        resolved_dev_id = dev.id

    tz = get_tz(farm.timezone)
    now = utcnow()
    start_time = now - timedelta(hours=hours)

    t_repo = TelemetryQueryRepository(session)
    latest_rows = t_repo.latest_per_sensor(farm_id=farm_id, plot_id=plot_id, device_id=resolved_dev_id)

    latest_out = []
    for r in latest_rows:
        spec = get_sensor_definition(r.sensor_name)
        band = spec.band_for(r.value) if r.value is not None else None
        latest_out.append(
            {
                "sensor_name": r.sensor_name,
                "label": spec.label,
                "value": r.value,
                "unit": r.unit or spec.unit,
                "quality_status": r.quality_status,
                "calibration_version": r.calibration_version,
                "plot_id": r.plot_id,
                "device_id": r.device_id,
                "recorded_at_utc": ensure_utc(r.recorded_at).isoformat(),
                "recorded_at_local": ensure_utc(r.recorded_at).astimezone(tz).isoformat(),
                "band": band.label if band else None,
            }
        )

    summaries = []
    for sensor_name in SENSORS:
        summary = container.aggregation.query_sensor_summary_with_partial(
            session,
            farm_id=farm_id,
            sensor_name=sensor_name,
            start_time=start_time,
            end_time=now,
            plot_id=plot_id,
        )
        if summary:
            summaries.append(summary)

    return {
        "farm_id": farm_id,
        "farm_timezone": farm.timezone,
        "plot_id": plot_id,
        "device_id": resolved_dev_id,
        "period": {"start": start_time.isoformat(), "end": now.isoformat()},
        "latest": latest_out,
        "summaries": summaries,
    }


@router.get("/{farm_id}/history")
def get_farm_history(
    farm_id: str,
    mode: Literal["windows", "raw"] = Query(default="windows"),
    plot_id: str | None = Query(default=None),
    device_id: str | None = Query(default=None),
    sensor_name: str | None = Query(default=None),
    start_time: datetime | None = Query(default=None),
    end_time: datetime | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> dict:
    """Paginated historical sensor windows or raw readings with date/time and plot filters."""
    require_farm_membership(farm_id=farm_id, user=current, session=session, min_role="viewer")
    farm = FarmRepository(session).get(farm_id)
    if farm is None:
        raise HTTPException(404, "Farm not found.")
    tz = get_tz(farm.timezone)

    resolved_dev_id: str | None = None
    if device_id:
        dev = DeviceRepository(session).get_for_farm(farm_id, device_id)
        if dev is None:
            raise HTTPException(404, f"Device {device_id!r} not found in farm {farm_id}.")
        resolved_dev_id = dev.id

    s_time = ensure_utc(start_time) if start_time else None
    e_time = ensure_utc(end_time) if end_time else None
    t_repo = TelemetryQueryRepository(session)

    if mode == "raw":
        rows, total = t_repo.query_raw(
            farm_id=farm_id,
            plot_id=plot_id,
            device_id=resolved_dev_id,
            sensor_name=sensor_name,
            start_time=s_time,
            end_time=e_time,
            limit=limit,
            offset=offset,
        )
        items = [
            {
                "id": r.id,
                "plot_id": r.plot_id,
                "device_id": r.device_id,
                "mission_id": r.mission_id,
                "sensor_name": r.sensor_name,
                "value": r.value,
                "unit": r.unit,
                "quality_status": r.quality_status,
                "calibration_version": r.calibration_version,
                "recorded_at_utc": ensure_utc(r.recorded_at).isoformat(),
                "recorded_at_local": ensure_utc(r.recorded_at).astimezone(tz).isoformat(),
            }
            for r in rows
        ]
    else:
        rows_w, total = t_repo.query_windows(
            farm_id=farm_id,
            plot_id=plot_id,
            device_id=resolved_dev_id,
            sensor_name=sensor_name,
            start_time=s_time,
            end_time=e_time,
            limit=limit,
            offset=offset,
        )
        items = [
            {
                "id": w.id,
                "plot_id": w.plot_id,
                "device_id": w.device_id,
                "sensor_name": w.sensor_name,
                "unit": w.unit,
                "window_start_utc": ensure_utc(w.window_start).isoformat(),
                "window_end_utc": ensure_utc(w.window_end).isoformat(),
                "window_start_local": ensure_utc(w.window_start).astimezone(tz).isoformat(),
                "count": w.count,
                "min_value": w.min_value,
                "max_value": w.max_value,
                "avg_value": w.avg_value,
                "std_value": w.std_value,
                "first_value": w.first_value,
                "last_value": w.last_value,
                "quality_status": w.quality_status,
                "coverage_metadata": w.coverage_metadata,
            }
            for w in rows_w
        ]

    return {
        "farm_id": farm_id,
        "farm_timezone": farm.timezone,
        "mode": mode,
        "items": items,
        "pagination": {
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": offset + len(items) < total,
        },
    }


@router.get("/{farm_id}/coverage")
def get_farm_coverage(
    farm_id: str,
    device_id: str | None = Query(default=None),
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> dict:
    """Return sensor availability, switch transitions, and rover connectivity for registered devices."""
    require_farm_membership(farm_id=farm_id, user=current, session=session, min_role="viewer")
    d_repo = DeviceRepository(session)
    if device_id:
        dev = d_repo.get_for_farm(farm_id, device_id)
        if dev is None:
            raise HTTPException(404, "Device not found in farm.")
        devices = [dev]
    else:
        devices = d_repo.list_for_farm(farm_id)

    cov = CoverageService(session)
    return {
        "farm_id": farm_id,
        "devices": [cov.get_device_switch_state(device=d) for d in devices],
    }
