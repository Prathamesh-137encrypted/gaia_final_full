"""User authentication interfaces, development-only auth provider, and farm RBAC."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass

from fastapi import Request
from sqlalchemy.orm import Session

from app.config import Settings
from app.infrastructure.database.models import FarmMembership, User
from app.infrastructure.database.repositories import FarmRepository, UserRepository

ROLE_HIERARCHY: dict[str, int] = {
    "viewer": 10,
    "operator": 20,
    "farm_admin": 30,
    "farm_owner": 40,
}

VALID_ROLES = frozenset(ROLE_HIERARCHY)


class AuthenticationError(Exception):
    """Raised when user identity cannot be established or is invalid."""

    def __init__(self, message: str, *, status_code: int = 401) -> None:
        super().__init__(message)
        self.status_code = status_code


class AuthorizationError(Exception):
    """Raised when an authenticated user lacks farm membership or required role."""


@dataclass(frozen=True)
class AuthenticatedUser:
    user_id: str
    email: str
    display_name: str
    auth_method: str


def issue_hmac_token(
    *,
    user_id: str,
    secret: str,
    ttl_seconds: int = 86400,
) -> str:
    """Create a compact HMAC-SHA256 bearer token for local/mobile session testing."""
    payload = {
        "sub": user_id,
        "iat": int(time.time()),
        "exp": int(time.time()) + ttl_seconds,
    }
    raw = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii")
    sig = hmac.new(secret.encode("utf-8"), raw.encode("ascii"), hashlib.sha256).hexdigest()
    return f"gaia_tok.{raw}.{sig}"


def verify_hmac_token(token: str, secret: str) -> str:
    """Verify HMAC bearer token signature & expiry and return user_id."""
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != "gaia_tok":
        raise AuthenticationError("Malformed bearer token.")
    _, raw, presented_sig = parts
    expected_sig = hmac.new(secret.encode("utf-8"), raw.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(presented_sig, expected_sig):
        raise AuthenticationError("Invalid bearer token signature.")
    try:
        payload = json.loads(base64.urlsafe_b64decode(raw.encode("ascii")).decode("utf-8"))
    except Exception as exc:
        raise AuthenticationError("Corrupt bearer token payload.") from exc
    exp = int(payload.get("exp") or 0)
    if exp < int(time.time()):
        raise AuthenticationError("Bearer token has expired.")
    sub = str(payload.get("sub") or "").strip()
    if not sub:
        raise AuthenticationError("Bearer token missing subject.")
    return sub


class UserAuthProvider(ABC):
    """Pluggable user authentication interface (OIDC/JWT in production, dev provider locally)."""

    @abstractmethod
    def authenticate(self, request: Request, session: Session) -> AuthenticatedUser:
        """Authenticate the incoming HTTP request or raise AuthenticationError."""


class CompositeUserAuthProvider(UserAuthProvider):
    """Supports signed bearer tokens plus strictly-gated development header authentication."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def authenticate(self, request: Request, session: Session) -> AuthenticatedUser:
        users = UserRepository(session)

        auth_header = request.headers.get("Authorization", "").strip()
        if auth_header.lower().startswith("bearer "):
            token = auth_header[7:].strip()
            if not self.settings.auth_token_secret:
                raise AuthenticationError(
                    "Bearer token validation secret (GAIA_AUTH_TOKEN_SECRET) is not configured.",
                    status_code=503,
                )
            user_id = verify_hmac_token(token, self.settings.auth_token_secret)
            user = users.get(user_id)
            if user is None or not user.is_active:
                raise AuthenticationError("User account not found or inactive.")
            return AuthenticatedUser(
                user_id=user.id,
                email=user.email,
                display_name=user.display_name,
                auth_method="bearer_hmac",
            )

        # Development-only header provider: strictly refused when GAIA_ENV != development/test
        dev_user_id = request.headers.get("X-Dev-User-Id", "").strip()
        dev_user_email = request.headers.get("X-Dev-User-Email", "").strip()
        if dev_user_id or dev_user_email:
            if not self.settings.is_dev_auth_active:
                raise AuthenticationError(
                    "Development header authentication is disabled outside development mode.",
                    status_code=401,
                )
            user: User | None = (
                users.get(dev_user_id) if dev_user_id else users.get_by_email(dev_user_email)
            )
            if user is None or not user.is_active:
                raise AuthenticationError("Development user not found or inactive.")
            return AuthenticatedUser(
                user_id=user.id,
                email=user.email,
                display_name=user.display_name,
                auth_method="dev_header",
            )

        raise AuthenticationError("Missing authentication credentials.")


class AuthorizationService:
    """Enforces explicit User -> FarmMembership role checks (never trusts raw request IDs)."""

    def __init__(self, session: Session) -> None:
        self.farms = FarmRepository(session)

    def require_farm_access(
        self,
        *,
        user: AuthenticatedUser,
        farm_id: str,
        min_role: str = "viewer",
    ) -> FarmMembership:
        membership = self.farms.get_membership(user.user_id, farm_id)
        if membership is None or not membership.is_active:
            raise AuthorizationError(f"User {user.user_id} does not have active membership for farm {farm_id}.")
        user_level = ROLE_HIERARCHY.get(membership.role, 0)
        required_level = ROLE_HIERARCHY.get(min_role, 999)
        if user_level < required_level:
            raise AuthorizationError(
                f"Role '{membership.role}' is insufficient; requires at least '{min_role}'."
            )
        return membership
