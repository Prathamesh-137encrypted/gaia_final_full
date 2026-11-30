"""App-facing rover endpoints: status, switches, preview, capture, and authenticated drive control proxy."""

from __future__ import annotations

import ipaddress
import math
from datetime import timedelta

import httpx
import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field, model_validator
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
ROVER_FAST_TIMEOUT_S = 0.9
ROVER_SLOW_TIMEOUT_S = 3.0

_proxy_client: httpx.AsyncClient | None = None


def get_rover_http_client() -> httpx.AsyncClient:
    """Return a shared async HTTP client for Backend -> ESP32 `:82` control proxying."""
    global _proxy_client
    if _proxy_client is None or _proxy_client.is_closed:
        _proxy_client = httpx.AsyncClient(timeout=httpx.Timeout(ROVER_SLOW_TIMEOUT_S, connect=0.6))
    return _proxy_client


def set_rover_http_client(client: httpx.AsyncClient | None) -> None:
    """Test hook to inject a mock AsyncClient (pass None to reset)."""
    global _proxy_client
    _proxy_client = client


class SwitchesIn(BaseModel):
    soil_moisture: bool | None = None
    mq5: bool | None = None
    mq6: bool | None = None


class RoverDriveIn(BaseModel):
    throttle: float | None = Field(default=None, ge=-1.0, le=1.0)
    steer: float = Field(default=0.0, ge=-1.0, le=1.0)
    left: int | None = Field(default=None, ge=-230, le=230)
    right: int | None = Field(default=None, ge=-230, le=230)

    @model_validator(mode="after")
    def _validate_shape(self) -> "RoverDriveIn":
        for name in ("throttle", "steer"):
            val = getattr(self, name)
            if val is not None and not math.isfinite(val):
                raise ValueError(f"{name} must be finite")
        tank = self.left is not None or self.right is not None
        if tank:
            if self.left is None or self.right is None:
                raise ValueError("both left and right are required together")
            return self
        if self.throttle is None:
            raise ValueError("throttle or left/right is required")
        return self

    def esp32_payload(self) -> dict[str, float | int]:
        if self.left is not None and self.right is not None:
            return {"left": self.left, "right": self.right}
        return {"throttle": float(self.throttle or 0.0), "steer": float(self.steer)}


class RoverConfigIn(BaseModel):
    obstacle_cm: int = Field(ge=5, le=100)


def _valid_rover_host(raw_ip: str | None) -> str | None:
    """Only allow private RFC1918 LAN IPs (never loopback/link-local/metadata/public IPs)."""
    if not raw_ip:
        return None
    host = raw_ip.strip()
    if get_settings().gaia_env == "test" and host == "testclient":
        return host
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return None
    if ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
        return None
    if not ip.is_private:
        return None
    return str(ip)


def _control_target(device: Device, farm: Farm, user: User, now) -> str | None:
    """Resolve the internal ESP32 `:82` URL only for the farm owner while IP is fresh and LAN-safe."""
    if farm.owner_user_id != user.id:
        return None
    if not device.last_ip_at or now - ensure_utc(device.last_ip_at) > CONTROL_WINDOW:
        return None
    host = _valid_rover_host(device.last_ip)
    if host is None:
        return None
    return f"http://{host}:82"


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
    # Never expose X-Control-Key or direct rover URL to the client app; control is proxied server-side.
    control = (
        {"available": True, "via": "backend"}
        if _control_target(device, farm, user, now) is not None
        else None
    )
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


def _resolve_proxy_target(user: User, db: Session) -> tuple[Device, str]:
    farm = user_farm(db, user)
    device = require_device(db, farm)
    target = _control_target(device, farm, user, utcnow())
    if target is None:
        raise HTTPException(409, "rover_control_unavailable")
    return device, target


async def _forward_to_rover(
    method: str,
    path: str,
    *,
    user: User,
    db: Session,
    payload: dict | None = None,
    timeout_s: float = ROVER_FAST_TIMEOUT_S,
) -> dict:
    device, base_url = _resolve_proxy_target(user, db)
    headers = {"X-Control-Key": control_key(device.id)}
    db.commit()
    client = get_rover_http_client()
    try:
        r = await client.request(
            method,
            f"{base_url}{path}",
            json=payload,
            headers=headers,
            timeout=httpx.Timeout(timeout_s, connect=min(0.6, timeout_s)),
        )
    except httpx.TimeoutException:
        raise HTTPException(504, "rover_timeout") from None
    except httpx.HTTPError:
        raise HTTPException(502, "rover_unreachable") from None
    if r.status_code < 200 or r.status_code >= 300:
        raise HTTPException(502, f"rover_error_{r.status_code}")
    try:
        data = r.json()
    except ValueError:
        raise HTTPException(502, "rover_invalid_response") from None
    if not isinstance(data, dict):
        raise HTTPException(502, "rover_invalid_response")
    return data


@router.get("/status")
def get_status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    farm = user_farm(db, user)
    out = rover_status(db, user, farm, require_device(db, farm))
    db.commit()
    return out


@router.post("/drive")
async def proxy_drive(body: RoverDriveIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return await _forward_to_rover(
        "POST", "/api/drive", user=user, db=db, payload=body.esp32_payload(), timeout_s=ROVER_FAST_TIMEOUT_S
    )


@router.post("/stop")
async def proxy_stop(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return await _forward_to_rover("POST", "/api/stop", user=user, db=db, timeout_s=ROVER_SLOW_TIMEOUT_S)


@router.post("/config")
async def proxy_config(body: RoverConfigIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return await _forward_to_rover(
        "POST", "/api/config", user=user, db=db, payload={"obstacle_cm": body.obstacle_cm}, timeout_s=ROVER_SLOW_TIMEOUT_S
    )


@router.get("/state")
async def proxy_state(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return await _forward_to_rover("GET", "/api/state", user=user, db=db, timeout_s=ROVER_FAST_TIMEOUT_S)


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
