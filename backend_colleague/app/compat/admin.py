"""Admin panel API (docs/CONTRACTS.md section 5): login from .env, overview, OTP approval, users, rover registration."""

from __future__ import annotations

import secrets
from datetime import timedelta

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.infrastructure.database.models import Device, Farm, FarmMembership, User
from app.ingestion.device_auth import generate_device_token, hash_device_secret
from app.processing.collection import SensorCollectionService

from .accounts import display_status
from .deps import get_db, last_ip, require_admin
from .models import CompatAccount, CompatOtpRequest
from .security import (
    control_key,
    ct_equal,
    expires_in,
    ensure_utc,
    hash_otp,
    iso,
    limiter,
    make_admin_token,
    new_otp,
    utcnow,
    verify_admin_password,
)
from .settings import get_compat_settings

router = APIRouter(prefix="/api/v1/admin", tags=["compat-admin"])

OTP_MESSAGE = "GAIA: Your verification code is {otp}. Valid for {minutes} minutes. Do not share it."


class AdminLoginIn(BaseModel):
    username: str
    password: str


class DeviceIn(BaseModel):
    user_id: str
    name: str = Field(min_length=1, max_length=80)


@router.post("/login")
def admin_login(body: AdminLoginIn):
    cfg = get_compat_settings()
    if not cfg.admin_username or not (cfg.admin_password_hash or cfg.admin_password):
        raise HTTPException(503, "admin_not_configured")
    key = "admin:login"
    if limiter.count(key, 900) >= 5:
        raise HTTPException(429, "locked")
    ok = ct_equal(body.username, cfg.admin_username) and verify_admin_password(
        body.password, cfg.admin_password_hash, cfg.admin_password
    )
    if not ok:
        limiter.hit(key, 900)
        raise HTTPException(401, "invalid_credentials")
    limiter.clear(key)
    return {"admin_token": make_admin_token()}


@router.get("/overview")
def overview(_: str = Depends(require_admin), db: Session = Depends(get_db)):
    now = utcnow()
    active = db.scalar(sa.select(sa.func.count()).select_from(CompatAccount).where(CompatAccount.status == "active")) or 0
    pending = db.scalar(
        sa.select(sa.func.count()).select_from(CompatOtpRequest).where(CompatOtpRequest.status == "pending")
    ) or 0
    online = db.scalar(
        sa.select(sa.func.count()).select_from(Device).where(
            Device.last_seen_at >= now - timedelta(seconds=get_compat_settings().online_seconds)
        )
    ) or 0
    return {"active_users": active, "pending_requests": pending, "rovers_online": online}


def _request_row(req: CompatOtpRequest, user: User | None) -> dict:
    return {
        "id": req.id,
        "name": user.display_name if user else "(no account)",
        "phone": req.phone,
        "purpose": req.purpose,
        "language": user.preferred_language if user else None,
        "status": display_status(req),
        "created_at": iso(req.created_at),
        "sent_at": iso(req.sent_at),
        "expires_at": iso(req.expires_at),
    }


@router.get("/requests")
def list_requests(status: str = "pending", _: str = Depends(require_admin), db: Session = Depends(get_db)):
    if status not in ("pending", "sent", "all"):
        raise HTTPException(422, "invalid_status")
    q = (
        sa.select(CompatOtpRequest, User)
        .outerjoin(User, User.id == CompatOtpRequest.user_id)
        .order_by(CompatOtpRequest.created_at.desc())
    )
    if status != "all":
        q = q.where(CompatOtpRequest.status == status)
    out = [_request_row(r, u) for r, u in db.execute(q.limit(200)).all()]
    if status == "sent":
        out = [r for r in out if r["status"] == "sent"]
    return out


@router.post("/requests/{request_id}/send-otp")
def send_otp(request_id: str, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    req = db.get(CompatOtpRequest, request_id)
    if req is None:
        raise HTTPException(404, "not_found")
    if req.status in ("verified", "rejected") or req.consumed_at is not None:
        raise HTTPException(409, "request_closed")
    ttl = get_compat_settings().otp_ttl_minutes
    otp = new_otp()
    req.otp_hash = hash_otp(otp, req.id)
    req.expires_at = expires_in(ttl)
    req.attempts, req.status, req.sent_at = 0, "sent", utcnow()
    db.commit()
    return {
        "otp": otp,
        "message": OTP_MESSAGE.format(otp=otp, minutes=ttl),
        "phone": req.phone,
        "expires_at": iso(req.expires_at),
    }


@router.post("/requests/{request_id}/reject")
def reject(request_id: str, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    req = db.get(CompatOtpRequest, request_id)
    if req is None:
        raise HTTPException(404, "not_found")
    req.status = "rejected"
    if req.purpose == "signup" and req.user_id:
        acct = db.get(CompatAccount, req.user_id)
        if acct is not None and acct.status == "pending":
            acct.status = "rejected"
    db.commit()
    return {"id": req.id, "status": "rejected"}


@router.get("/users")
def list_users(_: str = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.execute(
        sa.select(User, CompatAccount, Farm.name)
        .join(CompatAccount, CompatAccount.user_id == User.id)
        .outerjoin(
            FarmMembership,
            sa.and_(FarmMembership.user_id == User.id, FarmMembership.role == "farm_owner"),
        )
        .outerjoin(Farm, Farm.id == FarmMembership.farm_id)
        .order_by(CompatAccount.created_at.desc())
        .limit(500)
    ).all()
    return [
        {
            "id": u.id,
            "name": u.display_name,
            "username": a.username,
            "phone": a.phone,
            "status": a.status,
            "language": u.preferred_language,
            "farm": farm,
            "created_at": iso(a.created_at),
            "activated_at": iso(a.activated_at),
        }
        for u, a, farm in rows
    ]


@router.post("/users/{user_id}/disable")
def disable_user(user_id: str, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    acct = db.get(CompatAccount, user_id)
    if acct is None:
        raise HTTPException(404, "not_found")
    acct.status = "disabled"
    db.commit()
    return {"id": user_id, "status": "disabled"}


@router.post("/devices")
def register_device(body: DeviceIn, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    acct = db.get(CompatAccount, body.user_id)
    if acct is None or acct.status != "active":
        raise HTTPException(404, "user_not_found")
    farm = db.scalars(
        sa.select(Farm)
        .join(FarmMembership, FarmMembership.farm_id == Farm.id)
        .where(FarmMembership.user_id == body.user_id, FarmMembership.role == "farm_owner")
        .order_by(Farm.created_at)
        .limit(1)
    ).first()
    if farm is None:
        raise HTTPException(409, "user_has_no_farm")
    n = (db.scalar(sa.select(sa.func.count()).select_from(Device)) or 0) + 1
    while db.scalars(sa.select(Device).where(Device.external_device_id == f"rover-{n:02d}")).first() is not None:
        n += 1
    ext_id = f"rover-{n:02d}"
    raw_key = generate_device_token()  # "gaia_dev_<43 chars>", shown once
    cred_hash, cred_prefix = hash_device_secret(raw_key)
    dev = Device(
        farm_id=farm.id,
        external_device_id=ext_id,
        device_type="rover",
        name=body.name.strip(),
        status="active",
        credential_hash=cred_hash,
        credential_prefix=cred_prefix,
        current_state={},
        meta={"registered_via": "compat_admin"},
    )
    db.add(dev)
    db.flush()
    svc = SensorCollectionService(db)
    svc.initialize_device_collection(device=dev, effective_at=dev.created_at)
    # GAIA parity: every switch starts OFF (the colleague default would have mq5/mq6 on).
    svc.update_collection(
        device=dev, sensors={"mq5": False, "mq6": False, "soil_moisture": False}, event_source="admin"
    )
    db.commit()
    return {"device_id": ext_id, "device_key": raw_key, "control_key": control_key(ext_id)}


@router.get("/devices")
def list_devices(_: str = Depends(require_admin), db: Session = Depends(get_db)):
    now = utcnow()
    online_s = get_compat_settings().online_seconds
    rows = db.execute(
        sa.select(Device, User.display_name)
        .join(FarmMembership, sa.and_(FarmMembership.farm_id == Device.farm_id, FarmMembership.role == "farm_owner"))
        .join(User, User.id == FarmMembership.user_id)
        .order_by(Device.created_at)
    ).all()
    out = []
    for d, owner in rows:
        ip, _ = last_ip(d)
        seen = ensure_utc(d.last_seen_at) if d.last_seen_at else None
        out.append(
            {
                "id": d.external_device_id,
                "name": d.name,
                "farm_id": d.farm_id,
                "owner": owner,
                "last_seen": iso(seen),
                "online": bool(seen and now - seen <= timedelta(seconds=online_s)),
                "last_ip": ip,
            }
        )
    return out


__all__ = ["router", "secrets"]
