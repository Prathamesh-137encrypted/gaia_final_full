"""Farmer account and notification APIs."""

from __future__ import annotations

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import get_container, get_current_user, get_db
from app.api.schemas.auth import FarmerCreate, FarmerOut, FarmerUpdate, FarmMembershipSummary
from app.container import Container
from app.domain.auth import AuthenticatedUser
from app.infrastructure.database.models import NotificationRecord
from app.infrastructure.database.repositories import FarmRepository, UserRepository

router = APIRouter(prefix="/farmers", tags=["farmers"])


@router.post("", response_model=FarmerOut, status_code=201)
def register_farmer(
    body: FarmerCreate,
    session: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> FarmerOut:
    """Create a farmer account in local development/test mode."""
    if not container.settings.is_dev_auth_active:
        raise HTTPException(403, "Self-registration endpoint is restricted to development mode.")
    repo = UserRepository(session)
    if repo.get_by_email(body.email):
        raise HTTPException(409, f"Farmer with email {body.email!r} already exists.")
    user = repo.create(
        email=body.email,
        display_name=body.display_name,
        preferred_language=body.preferred_language,
    )
    session.commit()
    return FarmerOut(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        preferred_language=user.preferred_language,
        is_active=user.is_active,
        created_at=user.created_at,
        farms=[],
    )


@router.get("/me", response_model=FarmerOut)
def get_farmer_profile(
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> FarmerOut:
    user = UserRepository(session).get(current.user_id)
    if user is None:
        raise HTTPException(404, "Farmer not found.")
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


@router.patch("/me", response_model=FarmerOut)
def update_farmer_profile(
    body: FarmerUpdate,
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> FarmerOut:
    user = UserRepository(session).get(current.user_id)
    if user is None:
        raise HTTPException(404, "Farmer not found.")
    if body.display_name is not None:
        user.display_name = body.display_name.strip()
    if body.preferred_language is not None:
        user.preferred_language = body.preferred_language
    session.commit()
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


@router.get("/me/notifications")
def list_my_notifications(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> dict:
    cond = NotificationRecord.user_id == current.user_id
    total = int(session.scalar(sa.select(sa.func.count()).select_from(NotificationRecord).where(cond)) or 0)
    rows = list(
        session.scalars(
            sa.select(NotificationRecord)
            .where(cond)
            .order_by(NotificationRecord.created_at.desc())
            .limit(limit)
            .offset(offset)
        ).all()
    )
    return {
        "items": [
            {
                "id": n.id,
                "farm_id": n.farm_id,
                "diagnosis_id": n.diagnosis_id,
                "channel": n.channel,
                "title": n.title,
                "body": n.body,
                "status": n.status,
                "metadata": n.meta,
                "created_at": n.created_at.isoformat(),
                "sent_at": n.sent_at.isoformat() if n.sent_at else None,
            }
            for n in rows
        ],
        "pagination": {"total": total, "limit": limit, "offset": offset, "has_more": offset + len(rows) < total},
    }
