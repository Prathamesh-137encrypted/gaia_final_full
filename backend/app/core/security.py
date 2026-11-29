"""Password hashing, JWT, OTP hashing, phone/username validation."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from ..config import get_settings
from .timeutil import utcnow

_ph = PasswordHasher()
_DUMMY_HASH = _ph.hash("gaia-dummy-password")

USERNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{2,23}$")
_PHONE_LIKE = re.compile(r"^[+0-9][0-9 \-()]*$")


def hash_password(pw: str) -> str:
    return _ph.hash(pw)


def verify_password(pw: str, hashed: str | None) -> bool:
    """Verifies against a dummy hash when the user is unknown, to equalise timing."""
    try:
        ok = _ph.verify(hashed or _DUMMY_HASH, pw)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False
    return bool(ok and hashed is not None)


def ct_equal(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def sha256_hex(data: str | bytes) -> str:
    if isinstance(data, str):
        data = data.encode()
    return hashlib.sha256(data).hexdigest()


def new_otp() -> str:
    return f"{secrets.randbelow(10**6):06d}"


def hash_otp(otp: str, request_id: str) -> str:
    key = get_settings().jwt_secret.encode()
    return hmac.new(key, f"{request_id}:{otp}".encode(), hashlib.sha256).hexdigest()


def new_device_key() -> str:
    return secrets.token_urlsafe(24)


def hash_device_key(key: str) -> str:
    return sha256_hex("device:" + key)


def control_key(device_id: str) -> str:
    """Derived (not stored): first 24 hex chars of HMAC-SHA256(JWT_SECRET, "control:" + device_id)."""
    key = get_settings().jwt_secret.encode()
    return hmac.new(key, f"control:{device_id}".encode(), hashlib.sha256).hexdigest()[:24]


def normalize_phone(raw: str) -> str:
    """Return E.164. Accepts +<country><n>, 10-digit Indian mobiles, 91xxxxxxxxxx, 0xxxxxxxxxx."""
    s = re.sub(r"[ \-()]", "", (raw or "").strip())
    if not s:
        raise ValueError("phone required")
    if s.startswith("+"):
        digits = s[1:]
    elif s.startswith("00"):
        digits = s[2:]
    elif len(s) == 10:
        digits = "91" + s
    elif len(s) == 11 and s.startswith("0"):
        digits = "91" + s[1:]
    else:
        digits = s
    if not digits.isdigit() or not 8 <= len(digits) <= 15:
        raise ValueError("invalid phone")
    if digits.startswith("91") and len(digits) == 12 and digits[2] not in "6789":
        raise ValueError("invalid phone")
    return "+" + digits


def looks_like_phone(identifier: str) -> bool:
    ident = identifier.strip()
    return bool(_PHONE_LIKE.match(ident)) and sum(c.isdigit() for c in ident) >= 8


# ---- JWT -----------------------------------------------------------------

def _encode(payload: dict, ttl: timedelta) -> str:
    now = utcnow()
    body = {**payload, "iat": int(now.timestamp()), "exp": int((now + ttl).timestamp())}
    return jwt.encode(body, get_settings().jwt_secret, algorithm="HS256")


def make_access_token(user_id: str) -> str:
    return _encode({"sub": user_id, "type": "access"}, timedelta(minutes=get_settings().access_token_minutes))


def make_refresh_token(user_id: str) -> str:
    return _encode({"sub": user_id, "type": "refresh"}, timedelta(days=get_settings().refresh_token_days))


def make_admin_token() -> str:
    return _encode({"sub": "admin", "type": "admin"}, timedelta(hours=2))


def make_setup_token(request_id: str) -> str:
    return _encode({"sub": request_id, "type": "setup"}, timedelta(minutes=15))


def decode_token(token: str, expected_type: str) -> dict | None:
    try:
        data = jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    return data if data.get("type") == expected_type else None


def expires_in(minutes: int) -> datetime:
    return utcnow() + timedelta(minutes=minutes)
