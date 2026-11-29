"""Admin panel API: login from .env, overview, approve requests / send OTP, users, rover registration."""

from __future__ import annotations

from datetime import timedelta

import sqlalchemy as sa
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core.ratelimit import limiter
from ..core.security import (
    control_key, ct_equal, expires_in, hash_device_key, hash_otp, make_admin_token, new_device_key, new_otp,
)
from ..core.timeutil import iso, utcnow
from ..db.models import Device, Farm, OtpRequest, User
from ..db.session import get_db
from ..ingestion.telemetry import init_device_switches
from .auth import display_status
from .deps import client_ip, require_admin

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])

OTP_MESSAGE = "GAIA: Your verification code is {otp}. Valid for {minutes} minutes. Do not share it."
_ph = PasswordHasher()


class AdminLoginIn(BaseModel):
    username: str
    password: str


class DeviceIn(BaseModel):
    user_id: str
    name: str = Field(min_length=1, max_length=80)


def _check_admin(username: str, password: str) -> bool:
    s = get_settings()
    if not s.admin_username or not (s.admin_password_hash or s.admin_password):
        raise HTTPException(503, "admin_not_configured")
    user_ok = ct_equal(username, s.admin_username)
    if s.admin_password_hash:
        try:
            pw_ok = bool(_ph.verify(s.admin_password_hash, password))
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            pw_ok = False
    else:
        pw_ok = ct_equal(password, s.admin_password or "")
    return user_ok and pw_ok


@router.post("/login")
def admin_login(body: AdminLoginIn, request: Request):
    key = "admin:login"
    if limiter.count(key, 900) >= 5:
        raise HTTPException(429, "locked")
    if not _check_admin(body.username, body.password):
        limiter.hit(key, 900)
        raise HTTPException(401, "invalid_credentials")
    limiter.clear(key)
    return {"admin_token": make_admin_token()}


@router.get("/overview")
def overview(_: str = Depends(require_admin), db: Session = Depends(get_db)):
    now = utcnow()
    active = db.scalar(sa.select(sa.func.count()).select_from(User).where(User.status == "active")) or 0
    pending = db.scalar(sa.select(sa.func.count()).select_from(OtpRequest).where(OtpRequest.status == "pending")) or 0
    online = db.scalar(sa.select(sa.func.count()).select_from(Device).where(
        Device.last_seen >= now - timedelta(seconds=30))) or 0
    return {"active_users": active, "pending_requests": pending, "rovers_online": online}


def _request_row(req: OtpRequest, user: User | None) -> dict:
    return {
        "id": req.id, "name": user.name if user else "(no account)", "phone": req.phone, "purpose": req.purpose,
        "language": user.language if user else None, "status": display_status(req),
        "created_at": iso(req.created_at), "sent_at": iso(req.sent_at), "expires_at": iso(req.expires_at),
    }


@router.get("/requests")
def list_requests(status: str = "pending", _: str = Depends(require_admin), db: Session = Depends(get_db)):
    if status not in ("pending", "sent", "all"):
        raise HTTPException(422, "invalid_status")
    q = sa.select(OtpRequest, User).outerjoin(User, User.id == OtpRequest.user_id).order_by(OtpRequest.created_at.desc())
    if status != "all":
        q = q.where(OtpRequest.status == status)
    rows = db.execute(q.limit(200)).all()
    out = [_request_row(r, u) for r, u in rows]
    if status == "sent":
        out = [r for r in out if r["status"] == "sent"]
    return out


@router.post("/requests/{request_id}/send-otp")
def send_otp(request_id: str, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    req = db.get(OtpRequest, request_id)
    if req is None:
        raise HTTPException(404, "not_found")
    if req.status in ("verified", "rejected") or (req.status == "expired" and req.consumed_at is not None):
        raise HTTPException(409, "request_closed")
    if req.consumed_at is not None:
        raise HTTPException(409, "request_closed")
    s = get_settings()
    otp = new_otp()
    req.otp_hash = hash_otp(otp, req.id)
    req.expires_at = expires_in(s.otp_ttl_minutes)
    req.attempts, req.status, req.sent_at = 0, "sent", utcnow()
    db.commit()
    return {"otp": otp, "message": OTP_MESSAGE.format(otp=otp, minutes=s.otp_ttl_minutes), "phone": req.phone,
            "expires_at": iso(req.expires_at)}


@router.post("/requests/{request_id}/reject")
def reject(request_id: str, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    req = db.get(OtpRequest, request_id)
    if req is None:
        raise HTTPException(404, "not_found")
    req.status = "rejected"
    if req.purpose == "signup" and req.user_id:
        user = db.get(User, req.user_id)
        if user is not None and user.status == "pending":
            user.status = "rejected"
    db.commit()
    return {"id": req.id, "status": "rejected"}


@router.get("/users")
def list_users(_: str = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.execute(sa.select(User, Farm.name).outerjoin(Farm, Farm.owner_user_id == User.id)
                      .order_by(User.created_at.desc()).limit(500)).all()
    return [{"id": u.id, "name": u.name, "username": u.username, "phone": u.phone, "status": u.status,
             "language": u.language, "farm": farm, "created_at": iso(u.created_at),
             "activated_at": iso(u.activated_at)} for u, farm in rows]


@router.post("/users/{user_id}/disable")
def disable_user(user_id: str, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "not_found")
    user.status = "disabled"
    db.commit()
    return {"id": user.id, "status": "disabled"}


@router.post("/devices")
def register_device(body: DeviceIn, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    user = db.get(User, body.user_id)
    if user is None or user.status != "active":
        raise HTTPException(404, "user_not_found")
    farm = db.scalars(sa.select(Farm).where(Farm.owner_user_id == user.id).order_by(Farm.id).limit(1)).first()
    if farm is None:
        raise HTTPException(409, "user_has_no_farm")
    n = (db.scalar(sa.select(sa.func.count()).select_from(Device)) or 0) + 1
    while db.get(Device, f"rover-{n:02d}") is not None:
        n += 1
    device_id, key = f"rover-{n:02d}", new_device_key()
    device = Device(id=device_id, farm_id=farm.id, name=body.name.strip(), key_hash=hash_device_key(key),
                    created_at=utcnow())
    db.add(device)
    db.flush()
    init_device_switches(db, device)
    db.commit()
    return {"device_id": device_id, "device_key": key, "control_key": control_key(device_id)}


@router.get("/devices")
def list_devices(_: str = Depends(require_admin), db: Session = Depends(get_db)):
    now = utcnow()
    rows = db.execute(sa.select(Device, User.name).join(Farm, Farm.id == Device.farm_id)
                      .join(User, User.id == Farm.owner_user_id).order_by(Device.created_at)).all()
    return [{"id": d.id, "name": d.name, "farm_id": d.farm_id, "owner": owner, "last_seen": iso(d.last_seen),
             "online": bool(d.last_seen and now - d.last_seen <= timedelta(seconds=30)), "last_ip": d.last_ip}
            for d, owner in rows]
