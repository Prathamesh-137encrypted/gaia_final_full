"""Mobile-facing Agent A Farm Assistant chat & persisted session history routes."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.agent_gateway import (
    AgentAChatResponse,
    AgentAMode,
    AssistantOrchestrator,
    LanguageCode,
)
from app.api.deps import get_container, get_current_user, get_db
from app.container import Container
from app.domain.auth import AuthenticatedUser
from app.infrastructure.database.repositories import AssistantSessionRepository

router = APIRouter(prefix="/assistant", tags=["assistant"])


class AssistantChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    mode: AgentAMode = "query_my_farm"
    language: LanguageCode = "en"
    farm_id: str | None = Field(default=None, max_length=64)
    plot_id: str | None = Field(default=None, max_length=64)
    device_id: str | None = Field(default=None, max_length=64)
    session_id: str | None = Field(default=None, max_length=64)
    allow_web_search: bool | None = None
    lookback_hours: int = Field(default=72, ge=1, le=720)
    crop_hint: str | None = Field(default=None, max_length=128)


class AssistantChatOut(BaseModel):
    session_id: str
    response: AgentAChatResponse


class AssistantSessionOut(BaseModel):
    id: str
    farm_id: str | None
    plot_id: str | None
    mode: str
    language: str
    title: str
    created_at: datetime
    updated_at: datetime


class AssistantMessageOut(BaseModel):
    id: str
    role: str
    mode: str
    language: str
    content: str
    status: str
    text_generation_status: str | None
    structured_response: dict[str, Any] | None
    warnings: list[str]
    created_at: datetime


@router.post("/chat", response_model=AssistantChatOut)
async def assistant_chat(
    body: AssistantChatIn,
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> AssistantChatOut:
    orch = AssistantOrchestrator(session=session, gateway=container.agent_gateway)
    sess_obj, resp = await orch.chat(
        user=current,
        message=body.message,
        mode=body.mode,
        language=body.language,
        farm_id=body.farm_id,
        plot_id=body.plot_id,
        device_id=body.device_id,
        session_id=body.session_id,
        allow_web_search=body.allow_web_search,
        lookback_hours=body.lookback_hours,
        crop_hint=body.crop_hint,
    )
    return AssistantChatOut(session_id=sess_obj.id, response=resp)


@router.get("/sessions", response_model=list[AssistantSessionOut])
def list_assistant_sessions(
    limit: int = Query(default=20, ge=1, le=100),
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> list[AssistantSessionOut]:
    rows = AssistantSessionRepository(session).list_sessions_for_user(
        user_id=current.user_id,
        limit=limit,
    )
    return [
        AssistantSessionOut(
            id=r.id,
            farm_id=r.farm_id,
            plot_id=r.plot_id,
            mode=r.mode,
            language=r.language,
            title=r.title,
            created_at=r.created_at,
            updated_at=r.updated_at,
        )
        for r in rows
    ]


@router.get("/sessions/{session_id}")
def get_assistant_session(
    session_id: str,
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    repo = AssistantSessionRepository(session)
    sess = repo.get_session_for_user(session_id=session_id, user_id=current.user_id)
    if sess is None:
        raise HTTPException(404, "Assistant session not found.")
    msgs = repo.list_messages(session_id=sess.id, limit=50)
    return {
        "session": AssistantSessionOut(
            id=sess.id,
            farm_id=sess.farm_id,
            plot_id=sess.plot_id,
            mode=sess.mode,
            language=sess.language,
            title=sess.title,
            created_at=sess.created_at,
            updated_at=sess.updated_at,
        ).model_dump(mode="json"),
        "messages": [
            AssistantMessageOut(
                id=m.id,
                role=m.role,
                mode=m.mode,
                language=m.language,
                content=m.content,
                status=m.status,
                text_generation_status=m.text_generation_status,
                structured_response=m.structured_response,
                warnings=list(m.warnings or []),
                created_at=m.created_at,
            ).model_dump(mode="json")
            for m in msgs
        ],
    }
