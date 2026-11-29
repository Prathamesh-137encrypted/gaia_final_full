"""Independent device authentication using salted PBKDF2-HMAC-SHA256 credentials."""

from __future__ import annotations

import hashlib
import hmac
import secrets

from fastapi import Request
from sqlalchemy.orm import Session

from app.config import Settings
from app.infrastructure.database.models import Device
from app.infrastructure.database.repositories import DeviceRepository

_ITERATIONS = 120_000


class DeviceAuthError(Exception):
    """Raised when device credentials are missing, invalid, or mismatched."""

    def __init__(self, message: str, *, status_code: int = 401) -> None:
        super().__init__(message)
        self.status_code = status_code


def generate_device_token() -> str:
    """Create a fresh high-entropy device bearer credential (shown once at provisioning)."""
    return f"gaia_dev_{secrets.token_urlsafe(32)}"


def hash_device_secret(raw_secret: str) -> tuple[str, str]:
    """Hash a device credential for persistent storage; returns (hash_string, prefix)."""
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", raw_secret.encode("utf-8"), salt, _ITERATIONS)
    encoded = f"pbkdf2_sha256${_ITERATIONS}${salt.hex()}${dk.hex()}"
    prefix = raw_secret[:12]
    return encoded, prefix


def verify_device_secret(raw_secret: str, stored_hash: str | None) -> bool:
    """Verify raw device token against stored PBKDF2 hash in constant time."""
    if not raw_secret or not stored_hash:
        return False
    parts = stored_hash.split("$")
    if len(parts) != 4 or parts[0] != "pbkdf2_sha256":
        return False
    try:
        iters = int(parts[1])
        salt = bytes.fromhex(parts[2])
        expected = bytes.fromhex(parts[3])
    except ValueError:
        return False
    actual = hashlib.pbkdf2_hmac("sha256", raw_secret.encode("utf-8"), salt, iters)
    return hmac.compare_digest(actual, expected)


def extract_device_token(request: Request) -> str | None:
    token = request.headers.get("X-Device-Token", "").strip()
    if token:
        return token
    auth = request.headers.get("Authorization", "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return None


class DeviceAuthenticator:
    """Authenticates IoT devices independently from farmer user sessions."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def authenticate(
        self,
        *,
        request: Request,
        session: Session,
        claimed_device_identifier: str,
    ) -> Device:
        repo = DeviceRepository(session)
        device = repo.get_by_identifier(claimed_device_identifier)
        if device is None:
            raise DeviceAuthError(f"Registered device {claimed_device_identifier!r} not found.", status_code=401)
        if device.status == "disabled":
            raise DeviceAuthError(f"Device {device.external_device_id!r} is disabled.", status_code=403)

        auth_required = self.settings.device_auth_enabled or self.settings.gaia_env not in {"development", "test"}
        token = extract_device_token(request)

        if auth_required:
            if not token:
                raise DeviceAuthError("Missing X-Device-Token or Bearer device credential.", status_code=401)
            if not verify_device_secret(token, device.credential_hash):
                raise DeviceAuthError("Invalid device authentication credential.", status_code=401)
        elif token and device.credential_hash:
            if not verify_device_secret(token, device.credential_hash):
                raise DeviceAuthError("Invalid device authentication credential.", status_code=401)

        return device
