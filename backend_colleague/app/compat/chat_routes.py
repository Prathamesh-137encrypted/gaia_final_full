"""Chat (CONTRACTS.md section 5) on top of the colleague's ``AssistantOrchestrator``.

The colleague owns session history (``assistant_sessions`` / ``assistant_messages``) and calls the engine's
``POST /internal/v1/agent-a/chat``. This adapter picks the engine ``mode`` (the app has one chat box),
converts the engine response into the app's display block, and offers the SSE endpoint the app uses
(``session`` -> ``stage`` -> ``final``; the colleague engine does not stream, so ``stage`` is a single heartbeat).
"""

from __future__ import annotations

import json
import re
from datetime import timedelta

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.agent_gateway import AgentGatewayError, AssistantOrchestrator
from app.container import Container
from app.domain.auth import AuthenticatedUser
from app.infrastructure.database.models import AssistantSession, Farm, User
from app.infrastructure.database.repositories import AssistantSessionRepository

from .convert import agent_a_to_app, unavailable_response
from .deps import current_account, get_container, get_db, user_farm
from .models import CompatAccount
from .queries import bucketize, fetch_windows
from .security import iso, utcnow

router = APIRouter(prefix="/api/v1/chat", tags=["compat-chat"])

UA = tuple[User, CompatAccount]
_FARM_WORDS = re.compile(
    r"\b(my|our|farm|field|plot|soil|moisture|temperature|humidity|humid|sensor|rover|gas|mq5|mq6|reading|readings|"
    r"data|today|yesterday|last|week|hours?|now|coverage|offline|diagnos\w*|note)\b",
    re.I,
)


def pick_mode(message: str, language: str) -> str:
    """The colleague engine wants an explicit mode. Non-English text and anything that mentions the farm or its
    sensors goes to ``query_my_farm``; plain general questions in English go to ``open_ended`` (web allowed)."""
    if language != "en" or _FARM_WORDS.search(message):
        return "query_my_farm"
    return "open_ended"


class ChatIn(BaseModel):
    session_id: str | None = None
    message: str = Field(min_length=1, max_length=4000)


def _auth(user: User) -> AuthenticatedUser:
    return AuthenticatedUser(user_id=user.id, email=user.email, display_name=user.display_name, auth_method="compat")


def _chart_provider(db: Session, farm: Farm, wmin: int):
    def provider(sensor: str) -> list[dict]:
        now = utcnow()
        wins = fetch_windows(db, farm.id, sensor, now - timedelta(hours=24), now, wmin, now)
        return [
            {"t": iso(p["t"]), "v": round(p["mean"], 2), "min": p["min"], "max": p["max"]} for p in bucketize(wins, 3600)
        ]

    return provider


async def run_chat(db: Session, container: Container, user: User, farm: Farm, body: ChatIn, session_id: str | None) -> tuple[str | None, dict]:
    lang = user.preferred_language
    message = body.message.strip()[:2000]
    mode = pick_mode(message, lang)
    orch = AssistantOrchestrator(session=db, gateway=container.agent_gateway)
    try:
        sess, resp = await orch.chat(
            user=_auth(user),
            message=message,
            mode=mode,  # type: ignore[arg-type]
            language=lang,  # type: ignore[arg-type]
            farm_id=farm.id,
            session_id=session_id,
            allow_web_search=True if mode == "open_ended" else None,
            lookback_hours=72,
        )
    except AgentGatewayError as exc:  # engine down / not configured / rejected: the app shows its own message
        db.rollback()
        sid = session_id
        if sid is None:
            row = AssistantSessionRepository(db).list_sessions_for_user(user_id=user.id, limit=1)
            sid = row[0].id if row else None
        return sid, unavailable_response(exc.code, None, lang)
    except ValueError as exc:
        raise HTTPException(404, "session_not_found") from exc
    wmin = container.settings.sensor_window_minutes
    out = agent_a_to_app(resp.model_dump(mode="json"), chart_points=_chart_provider(db, farm, wmin))
    return sess.id, out


@router.post("")
async def chat(body: ChatIn, ua: UA = Depends(current_account), db: Session = Depends(get_db), container: Container = Depends(get_container)):
    user, _ = ua
    farm = user_farm(db, user)
    sid, out = await run_chat(db, container, user, farm, body, body.session_id)
    last_id = None
    if sid:
        msgs = AssistantSessionRepository(db).list_messages(session_id=sid, limit=200)
        last = [m for m in msgs if m.role == "assistant"]
        last_id = last[-1].id if last and out.get("status") in ("ok", "partial") else None
    return {**out, "session_id": sid, "message_id": last_id}


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.post("/stream")
async def chat_stream(body: ChatIn, ua: UA = Depends(current_account), db: Session = Depends(get_db), container: Container = Depends(get_container)):
    user, _ = ua
    farm = user_farm(db, user)
    sid = body.session_id
    if sid is None:  # create the session up-front so the app gets its id before the (slow) engine call
        sess = AssistantSessionRepository(db).create_session(
            user_id=user.id,
            farm_id=farm.id,
            plot_id=None,
            mode=pick_mode(body.message, user.preferred_language),
            language=user.preferred_language,
            title=body.message.strip()[:80] or "Farm Assistant Chat",
        )
        db.commit()
        sid = sess.id
    elif AssistantSessionRepository(db).get_session_for_user(session_id=sid, user_id=user.id) is None:
        raise HTTPException(404, "session_not_found")
    user_id, farm_id, lang = user.id, farm.id, user.preferred_language

    async def gen():
        yield _sse("session", {"session_id": sid})
        yield _sse("stage", {"name": "planning", "label": "planning"})
        with container.session_factory() as own:
            try:
                u, f = own.get(User, user_id), own.get(Farm, farm_id)
                _, final = await run_chat(own, container, u, f, body, sid)
            except HTTPException:
                final = unavailable_response("session_not_found", None, lang)
            except Exception:  # noqa: BLE001 - never leave the SSE stream hanging
                final = unavailable_response("agent_error", None, lang)
            msg_id = None
            if final.get("status") in ("ok", "partial"):
                msgs = AssistantSessionRepository(own).list_messages(session_id=sid, limit=200)
                last = [m for m in msgs if m.role == "assistant"]
                msg_id = last[-1].id if last else None
        yield _sse("final", {**final, "session_id": sid, "message_id": msg_id})

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.get("/sessions")
def sessions(ua: UA = Depends(current_account), db: Session = Depends(get_db)):
    rows = AssistantSessionRepository(db).list_sessions_for_user(user_id=ua[0].id, limit=50)
    return [{"id": s.id, "title": s.title, "updated_at": iso(s.updated_at)} for s in rows]


@router.get("/sessions/{session_id}")
def session_detail(session_id: str, ua: UA = Depends(current_account), db: Session = Depends(get_db), container: Container = Depends(get_container)):
    user, _ = ua
    repo = AssistantSessionRepository(db)
    sess: AssistantSession | None = repo.get_session_for_user(session_id=session_id, user_id=user.id)
    if sess is None:
        raise HTTPException(404, "session_not_found")
    farm = user_farm(db, user)
    provider = _chart_provider(db, farm, container.settings.sensor_window_minutes)
    out = []
    for m in repo.list_messages(session_id=sess.id, limit=200):
        item = {"id": m.id, "role": m.role, "content": m.content, "created_at": iso(m.created_at)}
        if m.role == "assistant":
            conv = agent_a_to_app(m.structured_response or {"status": "error", "answer": m.content}, chart_points=provider)
            meta = {k: conv[k] for k in ("status", "reason", "observations", "coverage", "sources", "details")}
            # The app rebuilds history from `display` + `meta` (ChatMessage.fromJson); top-level copies are kept for other clients.
            item.update({"display": conv["display"], "meta": meta, **meta})
        out.append(item)
    return {"id": sess.id, "title": sess.title, "messages": out}


_ = sa
