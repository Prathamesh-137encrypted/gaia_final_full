"""FastAPI dependency injection helpers for sessions, auth, and authorization."""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.container import Container
from app.domain.auth import AuthenticatedUser, AuthorizationService


def get_container(request: Request) -> Container:
    return request.app.state.container


def get_db(container: Container = Depends(get_container)) -> Iterator[Session]:
    with container.session_factory() as session:
        yield session


def get_current_user(
    request: Request,
    session: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> AuthenticatedUser:
    return container.user_auth.authenticate(request, session)


def require_farm_membership(
    *,
    farm_id: str,
    user: AuthenticatedUser,
    session: Session,
    min_role: str = "viewer",
) -> None:
    AuthorizationService(session).require_farm_access(
        user=user,
        farm_id=farm_id,
        min_role=min_role,
    )
