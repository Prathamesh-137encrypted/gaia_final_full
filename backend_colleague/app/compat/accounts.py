"""Sign-up (admin-approved OTP), login, refresh, reset and profile: docs/CONTRACTS.md section 5.

Colleague ``users``/``farms``/``farm_memberships`` hold the identity; ``compat_accounts`` adds the username,
phone, password and approval status that the GAIA app flow needs. No colleague table is altered.
"""

from __future__ import annotations

from uuid import uuid4

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.infrastructure.database.models import Farm, User

from .deps import client_ip, create_farm_for, current_account, farm_dict, get_db, user_dict, user_farm
from .models import CompatAccount, CompatOtpRequest
from .security import (
    USERNAME_RE,
    ct_equal,
    decode_typed_token,
    hash_otp,
    hash_password,
    iso,
    limiter,
    looks_like_phone,
    make_access_token,
    make_refresh_token,
    make_setup_token,
    normalize_phone,
    utcnow,
    verify_password,
)
from .settings import get_compat_settings

router = APIRouter(prefix="/api/v1", tags=["compat-accounts"])

LANGUAGES = ("en", "hi", "mr", "ta", "kn")
THEMES = ("system", "light", "dark")
MAX_OTP_ATTEMPTS = 5


class SignupIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    phone: str
    language: str = "en"


class VerifyIn(BaseModel):
    request_id: str
    otp: str = Field(min_length=4, max_length=8)


class CompleteIn(BaseModel):
    setup_token: str
    username: str | None = None
    password: str = Field(min_length=8, max_length=128)


class LoginIn(BaseModel):
    identifier: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class RefreshIn(BaseModel):
    refresh_token: str


class ResetIn(BaseModel):
    phone: str


class FarmPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    state: str | None = Field(default=None, max_length=80)
    district: str | None = Field(default=None, max_length=80)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)


class MePatch(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    language: str | None = None
    theme: str | None = None
    farm: FarmPatch | None = None


def _phone_or_422(raw: str) -> str:
    try:
        return normalize_phone(raw)
    except ValueError:
        raise HTTPException(422, "invalid_phone") from None


def display_status(req: CompatOtpRequest) -> str:
    from .security import ensure_utc

    if req.status == "sent" and req.expires_at is not None and ensure_utc(req.expires_at) < utcnow():
        return "expired"
    return req.status


def _tokens(user: User, acct: CompatAccount) -> dict:
    return {
        "access_token": make_access_token(user.id),
        "refresh_token": make_refresh_token(user.id),
        "user": user_dict(user, acct),
    }


def _rate_limit_requests(request: Request, phone: str, kind: str) -> None:
    if not limiter.allow(f"{kind}:ip:{client_ip(request)}", 10, 3600) or not limiter.allow(
        f"{kind}:phone:{phone}", 3, 3600
    ):
        raise HTTPException(429, "too_many_requests")


# --------------------------------------------------------------------- auth
@router.post("/auth/signup-request")
def signup_request(body: SignupIn, request: Request, db: Session = Depends(get_db)):
    if body.language not in LANGUAGES:
        raise HTTPException(422, "invalid_language")
    phone = _phone_or_422(body.phone)
    _rate_limit_requests(request, phone, "signup")
    acct = db.scalars(sa.select(CompatAccount).where(CompatAccount.phone == phone)).first()
    if acct is not None and acct.status in ("active", "disabled"):
        raise HTTPException(409, "phone_registered")
    if acct is None:
        user = User(
            email=f"acct-{uuid4().hex}@gaia.invalid",
            display_name=body.name.strip(),
            preferred_language=body.language,
        )
        db.add(user)
        db.flush()
        acct = CompatAccount(user_id=user.id, phone=phone, status="pending")
        db.add(acct)
    else:
        user = db.get(User, acct.user_id)
        user.display_name, user.preferred_language, acct.status = body.name.strip(), body.language, "pending"
    db.flush()
    db.execute(
        sa.update(CompatOtpRequest)
        .where(
            CompatOtpRequest.user_id == user.id,
            CompatOtpRequest.purpose == "signup",
            CompatOtpRequest.status.in_(("pending", "sent")),
        )
        .values(status="expired")
    )
    req = CompatOtpRequest(user_id=user.id, phone=phone, purpose="signup", status="pending")
    db.add(req)
    db.commit()
    return {"request_id": req.id, "status": req.status}


@router.get("/auth/signup-request/{request_id}")
def signup_status(request_id: str, db: Session = Depends(get_db)):
    req = db.get(CompatOtpRequest, request_id)
    if req is None:
        raise HTTPException(404, "not_found")
    return {"status": display_status(req), "expires_at": iso(req.expires_at)}


@router.post("/auth/verify-otp")
def verify_otp(body: VerifyIn, db: Session = Depends(get_db)):
    from .security import ensure_utc

    req = db.get(CompatOtpRequest, body.request_id)
    if req is None or req.status != "sent":
        raise HTTPException(400, "invalid_request")
    if req.expires_at is None or ensure_utc(req.expires_at) < utcnow():
        raise HTTPException(410, "expired")
    if req.attempts >= MAX_OTP_ATTEMPTS:
        raise HTTPException(429, "too_many_attempts")
    if not req.otp_hash or not ct_equal(hash_otp(body.otp.strip(), req.id), req.otp_hash):
        req.attempts += 1
        left = max(0, MAX_OTP_ATTEMPTS - req.attempts)
        db.commit()
        raise HTTPException(400, {"error": "invalid_otp", "attempts_left": left})
    req.status, req.verified_at = "verified", utcnow()
    db.commit()
    return {"setup_token": make_setup_token(req.id)}


@router.get("/auth/username-available")
def username_available(u: str, db: Session = Depends(get_db)):
    if not USERNAME_RE.match(u or ""):
        return {"available": False, "reason": "invalid"}
    taken = db.scalar(
        sa.select(sa.func.count()).select_from(CompatAccount).where(CompatAccount.username_lc == u.lower())
    )
    return {"available": not taken}


@router.post("/auth/complete")
def complete(body: CompleteIn, db: Session = Depends(get_db)):
    data = decode_typed_token(body.setup_token, "set")
    if not data:
        raise HTTPException(401, "invalid_token")
    req = db.get(CompatOtpRequest, data["sub"])
    if req is None or req.status != "verified" or req.consumed_at is not None or req.user_id is None:
        raise HTTPException(400, "invalid_request")
    user, acct = db.get(User, req.user_id), db.get(CompatAccount, req.user_id)
    if user is None or acct is None:
        raise HTTPException(400, "invalid_request")
    if req.purpose == "signup":
        uname = (body.username or "").strip()
        if not USERNAME_RE.match(uname):
            raise HTTPException(422, "invalid_username")
        clash = db.scalars(
            sa.select(CompatAccount).where(CompatAccount.username_lc == uname.lower(), CompatAccount.user_id != user.id)
        ).first()
        if clash:
            raise HTTPException(409, "username_taken")
        acct.username, acct.username_lc = uname, uname.lower()
        acct.password_hash = hash_password(body.password)
        acct.status, acct.activated_at = "active", utcnow()
        user_farm(db, user)  # creates the farm + owner membership on first activation
    else:  # reset
        if acct.status != "active":
            raise HTTPException(400, "invalid_request")
        acct.password_hash = hash_password(body.password)
    req.consumed_at = utcnow()
    db.commit()
    return _tokens(user, acct)


@router.post("/auth/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    ident = body.identifier.strip()
    key_id, key_ip = f"login:id:{ident.lower()}", f"login:ip:{client_ip(request)}"
    if limiter.count(key_id, 900) >= 10 or limiter.count(key_ip, 900) >= 40:
        raise HTTPException(429, "too_many_attempts")
    acct = None
    if looks_like_phone(ident):
        try:
            acct = db.scalars(sa.select(CompatAccount).where(CompatAccount.phone == normalize_phone(ident))).first()
        except ValueError:
            acct = None
    else:
        acct = db.scalars(sa.select(CompatAccount).where(CompatAccount.username_lc == ident.lower())).first()
    ok = verify_password(body.password, acct.password_hash if acct else None)
    if not ok or acct is None or acct.status != "active":
        limiter.hit(key_id, 900)
        limiter.hit(key_ip, 900)
        raise HTTPException(401, "invalid_credentials")
    limiter.clear(key_id)
    return _tokens(db.get(User, acct.user_id), acct)


@router.post("/auth/refresh")
def refresh(body: RefreshIn, db: Session = Depends(get_db)):
    data = decode_typed_token(body.refresh_token, "ref")
    acct = db.get(CompatAccount, data["sub"]) if data else None
    user = db.get(User, acct.user_id) if acct else None
    if acct is None or user is None or acct.status != "active":
        raise HTTPException(401, "invalid_token")
    return _tokens(user, acct)


@router.post("/auth/reset-request")
def reset_request(body: ResetIn, request: Request, db: Session = Depends(get_db)):
    """Identical response whether or not the phone has an account."""
    phone = _phone_or_422(body.phone)
    _rate_limit_requests(request, phone, "reset")
    acct = db.scalars(
        sa.select(CompatAccount).where(CompatAccount.phone == phone, CompatAccount.status == "active")
    ).first()
    req = CompatOtpRequest(user_id=acct.user_id if acct else None, phone=phone, purpose="reset", status="pending")
    db.add(req)
    db.commit()
    return {"request_id": req.id, "status": req.status}


# ------------------------------------------------------------------ profile
def _me(db: Session, user: User, acct: CompatAccount) -> dict:
    return {"user": user_dict(user, acct), "farm": farm_dict(user_farm(db, user))}


@router.get("/me")
def get_me(ua: tuple[User, CompatAccount] = Depends(current_account), db: Session = Depends(get_db)):
    out = _me(db, *ua)
    db.commit()
    return out


@router.patch("/me")
def patch_me(body: MePatch, ua: tuple[User, CompatAccount] = Depends(current_account), db: Session = Depends(get_db)):
    user, acct = ua
    if body.language is not None:
        if body.language not in LANGUAGES:
            raise HTTPException(422, "invalid_language")
        user.preferred_language = body.language
    if body.theme is not None:
        if body.theme not in THEMES:
            raise HTTPException(422, "invalid_theme")
        acct.theme = body.theme
    if body.name is not None:
        user.display_name = body.name.strip()
    if body.farm is not None:
        farm: Farm = user_farm(db, user)
        meta = dict(farm.meta or {})
        for field in body.farm.model_fields_set:
            value = getattr(body.farm, field)
            if field == "name" and value is not None:
                farm.name = value
            elif field == "lat":
                farm.latitude = value
            elif field == "lon":
                farm.longitude = value
            elif field in ("state", "district"):
                meta[field] = value
        farm.meta = meta
        if meta.get("district") or meta.get("state"):
            farm.region = ", ".join(x for x in (meta.get("district"), meta.get("state")) if x)
    db.commit()
    return _me(db, user, acct)


__all__ = ["router", "display_status", "create_farm_for", "get_compat_settings"]
