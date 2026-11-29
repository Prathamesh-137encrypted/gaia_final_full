"""Compat-only settings (admin login, OTP, tokens). Read from the environment (``.env`` is loaded by app.config)."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _s(name: str, default: str | None = None) -> str | None:
    v = os.getenv(name)
    if v is None or not v.strip():
        return default
    return v.strip()


def _i(name: str, default: int) -> int:
    try:
        return int(_s(name) or default)
    except ValueError:
        return default


@dataclass(frozen=True)
class CompatSettings:
    admin_username: str | None
    admin_password_hash: str | None
    admin_password: str | None
    otp_ttl_minutes: int
    access_token_minutes: int
    refresh_token_days: int
    mq_warmup_seconds: int
    session_gap_minutes: int
    farm_timezone: str
    jwt_secret_fallback: str | None
    soil_dry_raw: float
    soil_wet_raw: float
    default_device_id: str | None
    device_require_key: bool
    max_upload_mb: int
    online_seconds: int


def get_compat_settings() -> CompatSettings:
    return CompatSettings(
        admin_username=_s("ADMIN_USERNAME"),
        admin_password_hash=_s("ADMIN_PASSWORD_HASH"),
        admin_password=_s("ADMIN_PASSWORD"),
        otp_ttl_minutes=_i("OTP_TTL_MINUTES", 10),
        access_token_minutes=_i("ACCESS_TOKEN_MINUTES", 60),
        refresh_token_days=_i("REFRESH_TOKEN_DAYS", 30),
        mq_warmup_seconds=_i("MQ_WARMUP_SECONDS", 120),
        session_gap_minutes=_i("SESSION_GAP_MINUTES", 10),
        farm_timezone=_s("FARM_TIMEZONE", _s("GAIA_DEFAULT_TIMEZONE", "Asia/Kolkata")) or "Asia/Kolkata",
        jwt_secret_fallback=_s("JWT_SECRET"),
        soil_dry_raw=float(_s("SOIL_DRY_RAW", "620") or 620),
        soil_wet_raw=float(_s("SOIL_WET_RAW", "280") or 280),
        default_device_id=_s("DEFAULT_DEVICE_ID"),
        device_require_key=(_s("DEVICE_REQUIRE_KEY", "true") or "true").lower() in {"1", "true", "yes", "on"},
        max_upload_mb=_i("GAIA_MAX_IMAGE_UPLOAD_MB", 10),
        online_seconds=_i("ONLINE_SECONDS", 30),
    )
