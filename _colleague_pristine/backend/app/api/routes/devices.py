"""Device management (user-authenticated) + heartbeat/sensor-event endpoints (device-authenticated)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.api.deps import get_container, get_current_user, get_db, require_farm_membership
from app.api.schemas.devices import (
    DeviceCreate,
    DeviceCreatedOut,
    DeviceOut,
    DeviceUpdate,
    MissionCreate,
    MissionOut,
    SensorCollectionOut,
    SensorCollectionUpdateIn,
)
from app.container import Container
from app.domain.auth import AuthenticatedUser
from app.domain.sensors import default_collection_state
from app.infrastructure.database.models import Device, RoverMission
from app.infrastructure.database.repositories import DeviceRepository, PlotRepository
from app.ingestion.device_auth import generate_device_token, hash_device_secret
from app.ingestion.telemetry import HeartbeatIn, SensorStateEventsIn, TelemetryIngestionService
from app.processing.collection import SensorCollectionService
from app.processing.coverage import CoverageService

router = APIRouter(tags=["devices"])


def _device_out(d: Device) -> DeviceOut:
    return DeviceOut(
        id=d.id,
        farm_id=d.farm_id,
        default_plot_id=d.default_plot_id,
        external_device_id=d.external_device_id,
        device_type=d.device_type,
        name=d.name,
        status=d.status,
        credential_prefix=d.credential_prefix,
        firmware_version=d.firmware_version,
        battery_pct=d.battery_pct,
        battery_v=d.battery_v,
        current_state=dict(d.current_state or {}),
        last_seen_at=d.last_seen_at,
        metadata=dict(d.meta or {}),
        created_at=d.created_at,
        updated_at=d.updated_at,
    )


@router.post("/farms/{farm_id}/devices", response_model=DeviceCreatedOut, status_code=201)
def register_device(
    farm_id: str,
    body: DeviceCreate,
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> DeviceCreatedOut:
    require_farm_membership(farm_id=farm_id, user=current, session=session, min_role="farm_admin")
    d_repo = DeviceRepository(session)
    if d_repo.get_by_identifier(body.external_device_id) is not None:
        raise HTTPException(409, f"Device identifier {body.external_device_id!r} already exists.")
    if body.default_plot_id is not None:
        if PlotRepository(session).get_for_farm(farm_id, body.default_plot_id) is None:
            raise HTTPException(400, f"default_plot_id {body.default_plot_id!r} does not belong to farm {farm_id}.")

    raw_token = generate_device_token()
    cred_hash, cred_prefix = hash_device_secret(raw_token)
    dev = Device(
        farm_id=farm_id,
        default_plot_id=body.default_plot_id,
        external_device_id=body.external_device_id,
        device_type=body.device_type,
        name=body.name.strip(),
        status="active",
        credential_hash=cred_hash,
        credential_prefix=cred_prefix,
        firmware_version=body.firmware_version,
        current_state={"sensor_collection": default_collection_state()},
        meta=dict(body.metadata or {}),
    )
    session.add(dev)
    session.flush()
    SensorCollectionService(session).initialize_device_collection(device=dev, effective_at=dev.created_at)
    session.commit()
    out = _device_out(dev)
    return DeviceCreatedOut(**out.model_dump(), device_token=raw_token)


@router.get("/farms/{farm_id}/devices", response_model=list[DeviceOut])
def list_devices(
    farm_id: str,
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> list[DeviceOut]:
    require_farm_membership(farm_id=farm_id, user=current, session=session, min_role="viewer")
    return [_device_out(d) for d in DeviceRepository(session).list_for_farm(farm_id)]


@router.get("/farms/{farm_id}/devices/{device_id}", response_model=DeviceOut)
def get_device(
    farm_id: str,
    device_id: str,
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> DeviceOut:
    require_farm_membership(farm_id=farm_id, user=current, session=session, min_role="viewer")
    dev = DeviceRepository(session).get_for_farm(farm_id, device_id)
    if dev is None:
        raise HTTPException(404, "Device not found.")
    return _device_out(dev)


@router.patch("/farms/{farm_id}/devices/{device_id}", response_model=DeviceOut)
def update_device(
    farm_id: str,
    device_id: str,
    body: DeviceUpdate,
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> DeviceOut:
    require_farm_membership(farm_id=farm_id, user=current, session=session, min_role="farm_admin")
    dev = DeviceRepository(session).get_for_farm(farm_id, device_id)
    if dev is None:
        raise HTTPException(404, "Device not found.")
    if "default_plot_id" in body.model_fields_set:
        if body.default_plot_id is not None:
            if PlotRepository(session).get_for_farm(farm_id, body.default_plot_id) is None:
                raise HTTPException(400, f"Plot {body.default_plot_id!r} does not belong to farm {farm_id}.")
        dev.default_plot_id = body.default_plot_id
    if body.name is not None:
        dev.name = body.name.strip()
    if body.status is not None:
        dev.status = body.status
    if body.firmware_version is not None:
        dev.firmware_version = body.firmware_version
    if body.metadata is not None:
        dev.meta = dict(body.metadata)
    session.commit()
    return _device_out(dev)


@router.get(
    "/farms/{farm_id}/devices/{device_id}/sensor-collection",
    response_model=SensorCollectionOut,
)
def get_device_sensor_collection(
    farm_id: str,
    device_id: str,
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> SensorCollectionOut:
    """Return active software-controlled sensor collection settings for a device."""
    require_farm_membership(farm_id=farm_id, user=current, session=session, min_role="viewer")
    dev = DeviceRepository(session).get_for_farm(farm_id, device_id)
    if dev is None:
        raise HTTPException(404, "Device not found.")
    cfg = SensorCollectionService(session).get_current_config(dev)
    return SensorCollectionOut(**cfg, status="current", changes=[])


@router.patch(
    "/farms/{farm_id}/devices/{device_id}/sensor-collection",
    response_model=SensorCollectionOut,
)
def update_device_sensor_collection(
    farm_id: str,
    device_id: str,
    body: SensorCollectionUpdateIn,
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> SensorCollectionOut:
    """Update software-controlled sensor collection toggles from mobile app or operator client."""
    require_farm_membership(farm_id=farm_id, user=current, session=session, min_role="operator")
    dev = DeviceRepository(session).get_for_farm(farm_id, device_id)
    if dev is None:
        raise HTTPException(404, "Device not found.")
    try:
        updated = SensorCollectionService(session).update_collection(
            device=dev,
            sensors=body.sensors,
            event_source="mobile_app",
            actor_user_id=current.user_id,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    CoverageService(session).refresh_device_coverage(device=dev)
    session.commit()
    return SensorCollectionOut(**updated)


@router.post("/farms/{farm_id}/devices/{device_id}/missions", response_model=MissionOut, status_code=201)
def create_mission(
    farm_id: str,
    device_id: str,
    body: MissionCreate,
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> MissionOut:
    require_farm_membership(farm_id=farm_id, user=current, session=session, min_role="operator")
    dev = DeviceRepository(session).get_for_farm(farm_id, device_id)
    if dev is None:
        raise HTTPException(404, "Device not found.")
    if body.plot_id is not None and PlotRepository(session).get_for_farm(farm_id, body.plot_id) is None:
        raise HTTPException(400, f"Plot {body.plot_id!r} does not belong to farm {farm_id}.")
    mission = RoverMission(
        farm_id=farm_id,
        plot_id=body.plot_id,
        device_id=dev.id,
        name=body.name.strip(),
        status="active",
        meta=dict(body.metadata or {}),
    )
    session.add(mission)
    session.commit()
    return MissionOut(
        id=mission.id,
        farm_id=mission.farm_id,
        plot_id=mission.plot_id,
        device_id=mission.device_id,
        name=mission.name,
        status=mission.status,
        started_at=mission.started_at,
        ended_at=mission.ended_at,
        metadata=dict(mission.meta or {}),
    )


@router.post("/devices/{device_id}/heartbeat")
def post_device_heartbeat(
    device_id: str,
    body: HeartbeatIn,
    request: Request,
    session: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> dict:
    """Device-authenticated periodic rover heartbeat."""
    device = container.device_auth.authenticate(
        request=request,
        session=session,
        claimed_device_identifier=device_id,
    )
    svc = TelemetryIngestionService(session, container.settings)
    res = svc.record_heartbeat(device=device, payload=body)
    CoverageService(session).refresh_device_coverage(device=device)
    session.commit()
    return res


@router.post("/devices/{device_id}/sensor-events")
def post_sensor_state_events(
    device_id: str,
    body: SensorStateEventsIn,
    request: Request,
    session: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> dict:
    """Device-authenticated sensor activation, deactivation, and operational state transitions."""
    device = container.device_auth.authenticate(
        request=request,
        session=session,
        claimed_device_identifier=device_id,
    )
    svc = TelemetryIngestionService(session, container.settings)
    res = svc.record_sensor_events(device=device, payload=body)
    CoverageService(session).refresh_device_coverage(device=device)
    session.commit()
    return res
