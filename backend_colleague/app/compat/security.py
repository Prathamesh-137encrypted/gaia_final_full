"""Passwords, OTP, typed signed tokens, phone normalisation, control key, tiny in-process rate limiter."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.config import get_settings

from .settings import get_compat_settings

_ph = PasswordHasher()
_DUMMY_HASH = _ph.hash("gaia-dummy-password")
USERNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{2,23}$")
_PHONE_LIKE = re.compile(r"^[+0-9][0-9 \-()]*$")
UTC = timezone.utc


def secret() -> str:
    """Signing secret: the colleague's GAIA_AUTH_TOKEN_SECRET (shared with its own bearer-token verifier)."""
    s = (os.getenv("GAIA_AUTH_TOKEN_SECRET") or "").strip() or get_settings().auth_token_secret or get_compat_settings().jwt_secret_fallback
    if not s:
        raise RuntimeError("GAIA_AUTH_TOKEN_SECRET is not configured")
    return s


def utcnow() -> datetime:
    return datetime.now(UTC)


def ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def iso(dt: datetime | None) -> str | None:
    return None if dt is None else ensure_utc(dt).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---- passwords -------------------------------------------------------------
def hash_password(pw: str) -> str:
    return _ph.hash(pw)


def verify_password(pw: str, hashed: str | None) -> bool:
    """Verifies against a dummy hash when the user is unknown, to equalise timing."""
    try:
        ok = _ph.verify(hashed or _DUMMY_HASH, pw)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False
    return bool(ok and hashed is not None)


def verify_admin_password(pw: str, stored_hash: str | None, plain: str | None) -> bool:
    if stored_hash:
        try:
            return bool(_ph.verify(stored_hash, pw))
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False
    return ct_equal(pw, plain or "")


def ct_equal(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


# ---- OTP -------------------------------------------------------------------
def new_otp() -> str:
    return f"{secrets.randbelow(10**6):06d}"


def hash_otp(otp: str, request_id: str) -> str:
    return hmac.new(secret().encode(), f"{request_id}:{otp}".encode(), hashlib.sha256).hexdigest()


# ---- typed tokens ----------------------------------------------------------
def make_typed_token(kind: str, subject: str, ttl: timedelta) -> str:
    """``gaia_<kind>.<payload>.<sig>`` (HMAC-SHA256). Access tokens use the colleague's own format instead."""
    now = int(time.time())
    payload = {"sub": subject, "typ": kind, "iat": now, "exp": now + int(ttl.total_seconds())}
    raw = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode()
    sig = hmac.new(secret().encode(), f"{kind}.{raw}".encode(), hashlib.sha256).hexdigest()
    return f"gaia_{kind}.{raw}.{sig}"


def decode_typed_token(token: str, kind: str) -> dict | None:
    parts = (token or "").split(".")
    if len(parts) != 3 or parts[0] != f"gaia_{kind}":
        return None
    _, raw, sig = parts
    expect = hmac.new(secret().encode(), f"{kind}.{raw}".encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expect):
        return None
    try:
        data = json.loads(base64.urlsafe_b64decode(raw.encode()).decode())
    except Exception:  # noqa: BLE001
        return None
    if data.get("typ") != kind or int(data.get("exp") or 0) < int(time.time()):
        return None
    return data


def make_access_token(user_id: str) -> str:
    """Colleague bearer format (``gaia_tok.<payload>.<sig>``), so it is also accepted by ``get_current_user`` on every
    colleague route. The extra ``c`` claim marks tokens issued by the GAIA app flow; the diagnosis routes use it to
    decide between the app contract and the colleague's native contract (see ``CompatRoute``)."""
    now = int(time.time())
    payload = {"sub": user_id, "iat": now, "exp": now + get_compat_settings().access_token_minutes * 60, "c": 1}
    raw = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii")
    sig = hmac.new(secret().encode("utf-8"), raw.encode("ascii"), hashlib.sha256).hexdigest()
    return f"gaia_tok.{raw}.{sig}"


def is_compat_token_header(authorization: str) -> bool:
    """Cheap, signature-free check of the ``c`` claim (the real verification happens in the route dependency)."""
    if not authorization.lower().startswith("bearer "):
        return False
    parts = authorization[7:].strip().split(".")
    if len(parts) != 3 or parts[0] != "gaia_tok":
        return False
    try:
        pad = "=" * (-len(parts[1]) % 4)
        return bool(json.loads(base64.urlsafe_b64decode((parts[1] + pad).encode("ascii"))).get("c"))
    except Exception:  # noqa: BLE001
        return False


def make_refresh_token(user_id: str) -> str:
    return make_typed_token("ref", user_id, timedelta(days=get_compat_settings().refresh_token_days))


def make_admin_token() -> str:
    return make_typed_token("adm", "admin", timedelta(hours=2))


def make_setup_token(request_id: str) -> str:
    return make_typed_token("set", request_id, timedelta(minutes=15))


def expires_in(minutes: int) -> datetime:
    return utcnow() + timedelta(minutes=minutes)


# ---- device / control keys -------------------------------------------------
def control_key(device_external_id: str) -> str:
    """First 24 hex chars of HMAC-SHA256(secret, "control:" + device_id) (same formula as the GAIA backend)."""
    return hmac.new(secret().encode(), f"control:{device_external_id}".encode(), hashlib.sha256).hexdigest()[:24]


def sha256_hex(data: str | bytes) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


# ---- phone -----------------------------------------------------------------
def normalize_phone(raw: str) -> str:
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


# ---- rate limiter ----------------------------------------------------------
class _Limiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: str, window: int) -> deque[float]:
        q, now = self._hits[key], time.monotonic()
        while q and now - q[0] > window:
            q.popleft()
        return q

    def count(self, key: str, window: int) -> int:
        with self._lock:
            return len(self._prune(key, window))

    def hit(self, key: str, window: int) -> None:
        with self._lock:
            self._prune(key, window).append(time.monotonic())

    def allow(self, key: str, limit: int, window: int) -> bool:
        with self._lock:
            q = self._prune(key, window)
            if len(q) >= limit:
                return False
            q.append(time.monotonic())
            return True

    def clear(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)


limiter = _Limiter()
