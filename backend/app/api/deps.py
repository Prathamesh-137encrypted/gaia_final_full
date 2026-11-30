"""Shared FastAPI dependencies: current user, admin, service key, device key, farm helpers."""

from __future__ import annotations

import sqlalchemy as sa
from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core.security import ct_equal, decode_token, hash_device_key
from ..core.timeutil import utcnow
from ..db.models import Device, Farm, User
from ..db.session import get_db


def _bearer(authorization: str | None) -> str | None:
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    return authorization[7:].strip() or None


def current_user(authorization: str | None = Header(None), db: Session = Depends(get_db)) -> User:
    token = _bearer(authorization)
    data = decode_token(token, "access") if token else None
    if not data:
        raise HTTPException(401, "invalid_token")
    user = db.get(User, data["sub"])
    if user is None or user.status != "active":
        raise HTTPException(401, "invalid_token")
    return user


def require_admin(authorization: str | None = Header(None)) -> str:
    token = _bearer(authorization)
    if not token or not decode_token(token, "admin"):
        raise HTTPException(401, "invalid_admin_token")
    return "admin"


def require_service_key(
    authorization: str | None = Header(None),
    x_gaia_service_token: str | None = Header(None, alias="X-GAIA-Service-Token"),
) -> None:
    expected = get_settings().agents_service_key
    bearer = _bearer(authorization)
    if not bearer and not x_gaia_service_token:
        raise HTTPException(401, "invalid_service_key")
    if bearer is not None and not ct_equal(bearer, expected):
        raise HTTPException(401, "invalid_service_key")
    if x_gaia_service_token is not None and not ct_equal(x_gaia_service_token, expected):
        raise HTTPException(401, "invalid_service_key")


def user_farm(db: Session, user: User) -> Farm:
    farm = db.scalars(sa.select(Farm).where(Farm.owner_user_id == user.id).order_by(Farm.id).limit(1)).first()
    if farm is None:  # activation creates it; this is a safety net
        farm = Farm(owner_user_id=user.id, name=f"{user.name}'s farm", timezone=get_settings().farm_timezone)
        db.add(farm)
        db.flush()
    return farm


def farm_device(db: Session, farm: Farm) -> Device | None:
    """The farm's rover (single rover per farm for now: the oldest registered device)."""
    return db.scalars(sa.select(Device).where(Device.farm_id == farm.id).order_by(Device.created_at).limit(1)).first()


def require_device(db: Session, farm: Farm) -> Device:
    d = farm_device(db, farm)
    if d is None:
        raise HTTPException(404, "no_device")
    return d


def device_auth(request: Request, x_device_key: str | None = Header(None), db: Session = Depends(get_db)) -> Device:
    """Authenticate a rover request and record its LAN IP (the phone drives the ESP32 directly)."""
    s = get_settings()
    device = None
    if x_device_key:
        device = db.scalars(sa.select(Device).where(Device.key_hash == hash_device_key(x_device_key))).first()
    elif not s.device_require_key and s.default_device_id:
        device = db.get(Device, s.default_device_id)
    if device is None:
        raise HTTPException(401, "invalid_device_key")
    device.last_ip = request.client.host if request.client else None
    device.last_ip_at = utcnow()
    db.flush()
    return device


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def user_dict(u: User) -> dict:
    return {"id": u.id, "name": u.name, "username": u.username, "phone": u.phone, "language": u.language,
            "theme": u.theme}


def farm_dict(f: Farm) -> dict:
    return {"id": f.id, "name": f.name, "state": f.state, "district": f.district, "timezone": f.timezone,
            "lat": f.lat, "lon": f.lon}
