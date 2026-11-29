"""Sign-up (admin-approved OTP), login, refresh, reset. docs/CONTRACTS.md section 5."""

from __future__ import annotations

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..config import LANGUAGES, get_settings
from ..core.ratelimit import limiter
from ..core.security import (
    USERNAME_RE, ct_equal, decode_token, hash_otp, hash_password, looks_like_phone, make_access_token,
    make_refresh_token, make_setup_token, normalize_phone, verify_password,
)
from ..core.timeutil import iso, utcnow
from ..db.models import Farm, OtpRequest, User
from ..db.session import get_db
from .deps import client_ip, user_dict

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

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


def _phone_or_422(raw: str) -> str:
    try:
        return normalize_phone(raw)
    except ValueError:
        raise HTTPException(422, "invalid_phone") from None


def display_status(req: OtpRequest) -> str:
    if req.status == "sent" and req.expires_at is not None and req.expires_at < utcnow():
        return "expired"
    return req.status


def _tokens(user: User) -> dict:
    return {"access_token": make_access_token(user.id), "refresh_token": make_refresh_token(user.id),
            "user": user_dict(user)}


def _rate_limit_requests(request: Request, phone: str, kind: str) -> None:
    if not limiter.allow(f"{kind}:ip:{client_ip(request)}", 10, 3600) or not limiter.allow(f"{kind}:phone:{phone}", 3, 3600):
        raise HTTPException(429, "too_many_requests")


@router.post("/signup-request")
def signup_request(body: SignupIn, request: Request, db: Session = Depends(get_db)):
    if body.language not in LANGUAGES:
        raise HTTPException(422, "invalid_language")
    phone = _phone_or_422(body.phone)
    _rate_limit_requests(request, phone, "signup")
    user = db.scalars(sa.select(User).where(User.phone == phone)).first()
    if user is not None and user.status in ("active", "disabled"):
        raise HTTPException(409, "phone_registered")
    if user is None:
        user = User(name=body.name.strip(), phone=phone, language=body.language, status="pending")
        db.add(user)
        db.flush()
    else:
        user.name, user.language, user.status = body.name.strip(), body.language, "pending"
    db.execute(sa.update(OtpRequest).where(OtpRequest.user_id == user.id, OtpRequest.purpose == "signup",
                                           OtpRequest.status.in_(("pending", "sent"))).values(status="expired"))
    req = OtpRequest(user_id=user.id, phone=phone, purpose="signup", status="pending")
    db.add(req)
    db.commit()
    return {"request_id": req.id, "status": req.status}


@router.get("/signup-request/{request_id}")
def signup_status(request_id: str, db: Session = Depends(get_db)):
    req = db.get(OtpRequest, request_id)
    if req is None:
        raise HTTPException(404, "not_found")
    return {"status": display_status(req), "expires_at": iso(req.expires_at)}


@router.post("/verify-otp")
def verify_otp(body: VerifyIn, db: Session = Depends(get_db)):
    req = db.get(OtpRequest, body.request_id)
    if req is None or req.status not in ("sent", "pending", "verified"):
        raise HTTPException(400, "invalid_request")
    if req.status != "sent":
        raise HTTPException(400, "invalid_request")
    if req.expires_at is None or req.expires_at < utcnow():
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


@router.get("/username-available")
def username_available(u: str, db: Session = Depends(get_db)):
    if not USERNAME_RE.match(u or ""):
        return {"available": False, "reason": "invalid"}
    taken = db.scalar(sa.select(sa.func.count()).select_from(User).where(sa.func.lower(User.username) == u.lower()))
    return {"available": not taken}


@router.post("/complete")
def complete(body: CompleteIn, db: Session = Depends(get_db)):
    data = decode_token(body.setup_token, "setup")
    if not data:
        raise HTTPException(401, "invalid_token")
    req = db.get(OtpRequest, data["sub"])
    if req is None or req.status != "verified" or req.consumed_at is not None:
        raise HTTPException(400, "invalid_request")
    if req.user_id is None:
        raise HTTPException(400, "invalid_request")
    user = db.get(User, req.user_id)
    if user is None:
        raise HTTPException(400, "invalid_request")
    if req.purpose == "signup":
        uname = (body.username or "").strip()
        if not USERNAME_RE.match(uname):
            raise HTTPException(422, "invalid_username")
        clash = db.scalars(sa.select(User).where(sa.func.lower(User.username) == uname.lower(), User.id != user.id)).first()
        if clash:
            raise HTTPException(409, "username_taken")
        user.username = uname
        user.password_hash = hash_password(body.password)
        user.status, user.activated_at = "active", utcnow()
        if not db.scalars(sa.select(Farm).where(Farm.owner_user_id == user.id)).first():
            db.add(Farm(owner_user_id=user.id, name=f"{user.name}'s farm", timezone=get_settings().farm_timezone))
    else:  # reset
        if user.status != "active":
            raise HTTPException(400, "invalid_request")
        user.password_hash = hash_password(body.password)
    req.consumed_at = utcnow()
    db.commit()
    return _tokens(user)


@router.post("/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    ident = body.identifier.strip()
    key_id, key_ip = f"login:id:{ident.lower()}", f"login:ip:{client_ip(request)}"
    if limiter.count(key_id, 900) >= 10 or limiter.count(key_ip, 900) >= 40:
        raise HTTPException(429, "too_many_attempts")
    user = None
    if looks_like_phone(ident):
        try:
            user = db.scalars(sa.select(User).where(User.phone == normalize_phone(ident))).first()
        except ValueError:
            user = None
    else:
        user = db.scalars(sa.select(User).where(sa.func.lower(User.username) == ident.lower())).first()
    ok = verify_password(body.password, user.password_hash if user else None)
    if not ok or user is None or user.status != "active":
        limiter.hit(key_id, 900)
        limiter.hit(key_ip, 900)
        raise HTTPException(401, "invalid_credentials")
    limiter.clear(key_id)
    return _tokens(user)


@router.post("/refresh")
def refresh(body: RefreshIn, db: Session = Depends(get_db)):
    data = decode_token(body.refresh_token, "refresh")
    user = db.get(User, data["sub"]) if data else None
    if user is None or user.status != "active":
        raise HTTPException(401, "invalid_token")
    return _tokens(user)


@router.post("/reset-request")
def reset_request(body: ResetIn, request: Request, db: Session = Depends(get_db)):
    """Identical response whether or not the phone has an account."""
    phone = _phone_or_422(body.phone)
    _rate_limit_requests(request, phone, "reset")
    user = db.scalars(sa.select(User).where(User.phone == phone, User.status == "active")).first()
    req = OtpRequest(user_id=user.id if user else None, phone=phone, purpose="reset", status="pending")
    db.add(req)
    db.commit()
    return {"request_id": req.id, "status": req.status}
