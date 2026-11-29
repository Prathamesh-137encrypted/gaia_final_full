"""Dependencies and small helpers shared by the compat routers."""

from __future__ import annotations

import threading

import sqlalchemy as sa
from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.api.deps import get_container, get_current_user, get_db
from app.container import Container
from app.domain.auth import AuthenticatedUser
from app.infrastructure.database.models import Device, Farm, FarmMembership, User
from app.ingestion.device_auth import verify_device_secret

from .models import CompatAccount
from .security import decode_typed_token, ensure_utc, secret, sha256_hex, utcnow
from .settings import get_compat_settings

# Live-only rover values (distance / obstacle / drive state). Never stored, same rule as the GAIA backend.
LIVE: dict[str, dict] = {}
_KEY_CACHE: dict[str, str] = {}  # sha256(device key) -> devices.id, filled after one PBKDF2 verification
_cache_lock = threading.Lock()


def _bearer(request: Request) -> str | None:
    h = request.headers.get("Authorization", "").strip()
    return h[7:].strip() if h.lower().startswith("bearer ") else None


def require_admin(request: Request) -> str:
    token = _bearer(request)
    if not token or not decode_typed_token(token, "adm"):
        raise HTTPException(401, "invalid_admin_token")
    return "admin"


def current_account(
    user: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> tuple[User, CompatAccount]:
    """Colleague bearer token -> (users row, compat account). The account must be active."""
    acct = session.get(CompatAccount, user.user_id)
    row = session.get(User, user.user_id)
    if acct is None or row is None or acct.status != "active" or not row.is_active:
        raise HTTPException(401, "invalid_token")
    return row, acct


def user_farm(session: Session, user: User) -> Farm:
    farm = session.scalars(
        sa.select(Farm)
        .join(FarmMembership, FarmMembership.farm_id == Farm.id)
        .where(FarmMembership.user_id == user.id, FarmMembership.role == "farm_owner", FarmMembership.is_active)
        .order_by(Farm.created_at)
        .limit(1)
    ).first()
    if farm is None:  # activation creates it; this is a safety net
        farm = create_farm_for(session, user)
    return farm


def create_farm_for(session: Session, user: User) -> Farm:
    farm = Farm(name=f"{user.display_name}'s farm", timezone=get_compat_settings().farm_timezone, meta={})
    session.add(farm)
    session.flush()
    session.add(FarmMembership(user_id=user.id, farm_id=farm.id, role="farm_owner"))
    session.flush()
    return farm


def farm_device(session: Session, farm: Farm) -> Device | None:
    """The farm's rover (single rover per farm: the oldest registered device)."""
    return session.scalars(
        sa.select(Device).where(Device.farm_id == farm.id, Device.status != "disabled").order_by(Device.created_at).limit(1)
    ).first()


def require_device(session: Session, farm: Farm) -> Device:
    d = farm_device(session, farm)
    if d is None:
        raise HTTPException(404, "no_device")
    return d


def device_for_key(session: Session, key: str) -> Device | None:
    """Find the device that owns *key*. PBKDF2 is verified once, then the result is cached in-process."""
    digest = sha256_hex("device:" + key)
    with _cache_lock:
        dev_id = _KEY_CACHE.get(digest)
    if dev_id:
        dev = session.get(Device, dev_id)
        if dev is not None and dev.status != "disabled":
            return dev
        with _cache_lock:
            _KEY_CACHE.pop(digest, None)
    prefix = key[:12]
    for dev in session.scalars(sa.select(Device).where(Device.credential_prefix == prefix)):
        if dev.status != "disabled" and verify_device_secret(key, dev.credential_hash):
            with _cache_lock:
                _KEY_CACHE[digest] = dev.id
            return dev
    return None


def device_auth(request: Request, session: Session = Depends(get_db)) -> Device:
    """Authenticate a rover request by ``X-Device-Key`` and record its LAN IP (the phone drives the ESP32 directly)."""
    cfg = get_compat_settings()
    key = request.headers.get("X-Device-Key", "").strip()
    device = device_for_key(session, key) if key else None
    if device is None and not key and not cfg.device_require_key and cfg.default_device_id:
        device = session.scalars(sa.select(Device).where(Device.external_device_id == cfg.default_device_id)).first()
    if device is None:
        raise HTTPException(401, "invalid_device_key")
    state = dict(device.current_state or {})
    state["last_ip"] = request.client.host if request.client else None
    state["last_ip_at"] = utcnow().isoformat()
    device.current_state = state
    return device


def last_ip(device: Device) -> tuple[str | None, object | None]:
    st = device.current_state or {}
    ts = st.get("last_ip_at")
    if ts:
        try:
            from datetime import datetime

            return st.get("last_ip"), ensure_utc(datetime.fromisoformat(ts))
        except ValueError:
            pass
    return st.get("last_ip"), None


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def user_dict(u: User, a: CompatAccount) -> dict:
    return {
        "id": u.id,
        "name": u.display_name,
        "username": a.username,
        "phone": a.phone,
        "language": u.preferred_language,
        "theme": a.theme,
    }


def farm_dict(f: Farm) -> dict:
    meta = f.meta or {}
    return {
        "id": f.id,
        "name": f.name,
        "state": meta.get("state"),
        "district": meta.get("district"),
        "timezone": f.timezone,
        "lat": f.latitude,
        "lon": f.longitude,
    }


__all__ = [
    "Container",
    "LIVE",
    "client_ip",
    "current_account",
    "device_auth",
    "farm_device",
    "farm_dict",
    "get_container",
    "get_db",
    "last_ip",
    "require_admin",
    "require_device",
    "secret",
    "user_dict",
    "user_farm",
]
