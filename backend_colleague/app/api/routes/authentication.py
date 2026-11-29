"""Authentication routes (strictly gated dev token issuer + current session inspection)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_container, get_current_user, get_db
from app.api.schemas.auth import DevTokenRequest, DevTokenResponse, FarmerOut, FarmMembershipSummary
from app.container import Container
from app.domain.auth import AuthenticatedUser, issue_hmac_token
from app.infrastructure.database.repositories import FarmRepository, UserRepository

router = APIRouter(prefix="/auth", tags=["authentication"])


@router.post("/dev-token", response_model=DevTokenResponse)
def issue_development_token(
    body: DevTokenRequest,
    session: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> DevTokenResponse:
    """Development-only token issuer; forcibly disabled outside development/test mode."""
    if not container.settings.is_dev_auth_active:
        raise HTTPException(403, "Development authentication is disabled in this environment.")
    if not container.settings.auth_token_secret:
        raise HTTPException(503, "GAIA_AUTH_TOKEN_SECRET must be configured to issue tokens.")

    users = UserRepository(session)
    user = users.get_by_email(body.email)
    if user is None:
        user = users.create(
            email=body.email,
            display_name=body.display_name or body.email.split("@")[0],
            preferred_language=body.preferred_language,
        )
        session.commit()
    token = issue_hmac_token(user_id=user.id, secret=container.settings.auth_token_secret)
    return DevTokenResponse(
        access_token=token,
        user_id=user.id,
        email=user.email,
        display_name=user.display_name,
    )


@router.get("/me", response_model=FarmerOut)
def get_me(
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> FarmerOut:
    user = UserRepository(session).get(current.user_id)
    if user is None:
        raise HTTPException(404, "User account not found.")
    farms = FarmRepository(session).list_for_user(user.id)
    return FarmerOut(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        preferred_language=user.preferred_language,
        is_active=user.is_active,
        created_at=user.created_at,
        farms=[
            FarmMembershipSummary(
                farm_id=f.id,
                farm_name=f.name,
                role=role,
                timezone=f.timezone,
            )
            for f, role in farms
        ],
    )
