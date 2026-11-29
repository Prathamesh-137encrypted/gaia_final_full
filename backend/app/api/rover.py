"""App-facing rover endpoints: status, switches, preview, capture."""

from __future__ import annotations

from datetime import timedelta

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core.security import control_key
from ..core.sensors import STORED_SENSORS, TOGGLES
from ..core.timeutil import ensure_utc, iso, utcnow
from ..db.models import CameraCommand, Device, Farm, RoverSession, User
from ..db.session import get_db
from ..ingestion.queries import latest_values
from ..ingestion.telemetry import ensure_switches, set_desired
from .device import COMMAND_TTL, latest_preview
from .deps import current_user, require_device, user_farm

router = APIRouter(prefix="/api/v1/rover", tags=["rover"])

ONLINE_WINDOW = timedelta(seconds=30)
CONTROL_WINDOW = timedelta(minutes=2)


class SwitchesIn(BaseModel):
    soil_moisture: bool | None = None
    mq5: bool | None = None
    mq6: bool | None = None


def rover_status(db: Session, user: User, farm: Farm, device: Device) -> dict:
    s = get_settings()
    now = utcnow()
    online = bool(device.last_seen and now - ensure_utc(device.last_seen) <= ONLINE_WINDOW)
    sess = db.scalars(sa.select(RoverSession).where(RoverSession.device_id == device.id, RoverSession.status == "open")
                      .order_by(RoverSession.started_at.desc()).limit(1)).first()
    session = None
    if sess is not None and now - ensure_utc(sess.last_data_at) <= timedelta(minutes=s.session_gap_minutes):
        session = {"open": True, "started_at": iso(sess.started_at)}
    sw = ensure_switches(db, device.id)
    warm = timedelta(seconds=s.mq_warmup_seconds)
    switches = {}
    for t in TOGGLES:
        row = sw[t]
        warming_until = None
        if t in ("mq5", "mq6") and row.reported and row.enabled_since and ensure_utc(row.enabled_since) + warm > now:
            warming_until = iso(ensure_utc(row.enabled_since) + warm)
        switches[t] = {"desired": bool(row.desired), "reported": row.reported, "warming_until": warming_until}
    latest = latest_values(db, farm.id, STORED_SENSORS, now - timedelta(minutes=5))
    live = device.live or {}
    control = None
    # the control key is only ever returned to the farm owner, and only while the device was seen recently
    if (device.last_ip and device.last_ip_at and now - ensure_utc(device.last_ip_at) <= CONTROL_WINDOW
            and farm.owner_user_id == user.id):
        control = {"url": f"http://{device.last_ip}:82", "key": control_key(device.id)}
    return {
        "online": online, "last_seen": iso(device.last_seen), "device_id": device.id, "session": session,
        "switches": switches,
        "last_values": {k: round(v[0], 3) for k, v in latest.items()},
        "last_values_at": iso(max((v[1] for v in latest.values()), default=None)),
        "distance_cm": live.get("distance_cm") if online else None,
        "obstacle": bool(live.get("obstacle")) if online and live.get("obstacle") is not None else None,
        "driving": bool(live.get("driving")) if online else False,
        "control": control,
    }


@router.get("/status")
def get_status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    farm = user_farm(db, user)
    out = rover_status(db, user, farm, require_device(db, farm))
    db.commit()
    return out


@router.post("/switches")
def post_switches(body: SwitchesIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    farm = user_farm(db, user)
    device = require_device(db, farm)
    for toggle in body.model_fields_set:
        value = getattr(body, toggle)
        if value is not None:
            set_desired(db, device, toggle, value)
    db.commit()
    return rover_status(db, user, farm, device)


@router.get("/preview")
def preview(user: User = Depends(current_user), db: Session = Depends(get_db)):
    device = require_device(db, user_farm(db, user))
    hit = latest_preview(device.id)
    db.commit()
    if hit is None:
        raise HTTPException(404, "no_preview")
    data, ts = hit
    return Response(data, media_type="image/jpeg", headers={"X-Captured-At": iso(ts), "Cache-Control": "no-store"})


@router.post("/capture")
def capture(user: User = Depends(current_user), db: Session = Depends(get_db)):
    device = require_device(db, user_farm(db, user))
    cmd = CameraCommand(device_id=device.id, requested_at=utcnow())
    db.add(cmd)
    db.commit()
    return {"request_id": cmd.id}


def _owned_command(db: Session, user: User, request_id: int) -> CameraCommand:
    device = require_device(db, user_farm(db, user))
    cmd = db.get(CameraCommand, request_id)
    if cmd is None or cmd.device_id != device.id:
        raise HTTPException(404, "not_found")
    return cmd


@router.get("/capture/{request_id}")
def capture_status(request_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    cmd = _owned_command(db, user, request_id)
    if cmd.completed_at is not None:
        status = "ready"
    elif utcnow() - ensure_utc(cmd.requested_at) > COMMAND_TTL:
        status = "expired"
    else:
        status = "pending"
    return {"status": status}


@router.get("/capture/{request_id}/image")
def capture_image(request_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    cmd = _owned_command(db, user, request_id)
    if cmd.completed_at is None or not cmd.image_path:
        raise HTTPException(404, "not_ready")
    return FileResponse(cmd.image_path, media_type="image/jpeg")
