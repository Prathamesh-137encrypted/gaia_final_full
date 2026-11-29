"""Chat: the backend owns session history; the agents are stateless."""

from __future__ import annotations

import json
from uuid import uuid4

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core.timeutil import iso, utcnow
from ..db.models import ChatMessage, ChatSession, Farm, User
from ..db.session import SessionLocal, get_db
from ..gateway.agents import OK_STATUSES, AgentError, AgentsClient, get_agents_client, unavailable_response
from .deps import current_user, user_farm

router = APIRouter(prefix="/api/v1/chat", tags=["chat"])


class ChatIn(BaseModel):
    session_id: str | None = None
    message: str = Field(min_length=1, max_length=4000)


def build_context(user: User, farm: Farm, request_id: str) -> dict:
    return {
        "request_id": request_id, "farm_id": farm.id, "user_id": user.id,
        "farm": {"name": farm.name, "state": farm.state, "district": farm.district, "timezone": farm.timezone,
                 "lat": farm.lat, "lon": farm.lon},
        "language": user.language,
    }


def build_history(db: Session, session_id: str) -> list[dict]:
    """Last N messages as English texts (content_en preferred)."""
    n = get_settings().chat_history_messages
    rows = list(db.scalars(sa.select(ChatMessage).where(ChatMessage.session_id == session_id)
                           .order_by(ChatMessage.id.desc()).limit(n)))
    return [{"role": m.role, "content": m.content_en or m.content} for m in reversed(rows)]


def _get_session(db: Session, user: User, farm: Farm, session_id: str | None, first_message: str) -> ChatSession:
    if session_id:
        sess = db.get(ChatSession, session_id)
        if sess is None or sess.user_id != user.id:
            raise HTTPException(404, "session_not_found")
        return sess
    sess = ChatSession(user_id=user.id, farm_id=farm.id, title=first_message.strip()[:40] or "New chat")
    db.add(sess)
    db.flush()
    return sess


def persist_assistant(db: Session, sess: ChatSession, user_msg: ChatMessage, resp: dict) -> ChatMessage | None:
    details = resp.get("details") or {}
    user_msg.content_en = details.get("english_message") or user_msg.content_en
    if resp.get("status") not in OK_STATUSES:
        return None
    text = resp.get("answer_text") or (resp.get("display") or {}).get("headline") or ""
    msg = ChatMessage(
        session_id=sess.id, role="assistant", content=text, content_en=details.get("english_answer"),
        display=resp.get("display"),
        meta={"status": resp.get("status"), "reason": resp.get("reason"), "request_id": resp.get("request_id"),
              "observations": resp.get("observations", []), "coverage": resp.get("coverage", []),
              "sources": resp.get("sources", []), "details": details})
    db.add(msg)
    sess.updated_at = utcnow()
    db.flush()
    return msg


def _prepare(db: Session, user: User, body: ChatIn) -> tuple[ChatSession, ChatMessage, dict]:
    farm = user_farm(db, user)
    sess = _get_session(db, user, farm, body.session_id, body.message)
    history = build_history(db, sess.id)
    user_msg = ChatMessage(session_id=sess.id, role="user", content=body.message.strip())
    db.add(user_msg)
    sess.updated_at = utcnow()
    db.commit()
    request_id = str(uuid4())
    payload = {"request_id": request_id, "message": user_msg.content, "language": user.language, "history": history,
               "context": build_context(user, farm, request_id)}
    return sess, user_msg, payload


@router.post("")
def chat(body: ChatIn, user: User = Depends(current_user), db: Session = Depends(get_db),
         client: AgentsClient = Depends(get_agents_client)):
    sess, user_msg, payload = _prepare(db, user, body)
    try:
        resp = client.chat(payload)
    except AgentError as exc:
        resp = unavailable_response(exc.reason, payload["request_id"], user.language)
    msg = persist_assistant(db, sess, user_msg, resp)
    db.commit()
    return {**resp, "session_id": sess.id, "message_id": msg.id if msg else None}


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.post("/stream")
def chat_stream(body: ChatIn, user: User = Depends(current_user), db: Session = Depends(get_db),
                client: AgentsClient = Depends(get_agents_client)):
    sess, user_msg, payload = _prepare(db, user, body)
    session_id, user_msg_id, language, request_id = sess.id, user_msg.id, user.language, payload["request_id"]

    def gen():
        yield _sse("session", {"session_id": session_id})
        final = None
        try:
            for event, data in client.chat_stream(payload):
                if event == "final":
                    final = data
                    break
                if event == "error":
                    final = unavailable_response(str(data.get("reason", "agent_error")), request_id, language)
                    break
                yield _sse("stage", data) if event == "stage" else _sse(event, data)
        except AgentError as exc:
            final = unavailable_response(exc.reason, request_id, language)
        if final is None:
            final = unavailable_response("agent_stream_ended", request_id, language)
        own = SessionLocal()  # independent of the request-scoped session
        try:
            sess2, um = own.get(ChatSession, session_id), own.get(ChatMessage, user_msg_id)
            msg = persist_assistant(own, sess2, um, final)
            own.commit()
            message_id = msg.id if msg else None
        finally:
            own.close()
        yield _sse("final", {**final, "session_id": session_id, "message_id": message_id})

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.get("/sessions")
def sessions(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(sa.select(ChatSession).where(ChatSession.user_id == user.id)
                      .order_by(ChatSession.updated_at.desc()).limit(50))
    return [{"id": s.id, "title": s.title, "updated_at": iso(s.updated_at)} for s in rows]


@router.get("/sessions/{session_id}")
def session_detail(session_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    sess = db.get(ChatSession, session_id)
    if sess is None or sess.user_id != user.id:
        raise HTTPException(404, "session_not_found")
    msgs = db.scalars(sa.select(ChatMessage).where(ChatMessage.session_id == sess.id).order_by(ChatMessage.id))
    out = []
    for m in msgs:
        item = {"id": m.id, "role": m.role, "content": m.content, "created_at": iso(m.created_at)}
        if m.role == "assistant":
            item.update({"display": m.display, "status": (m.meta or {}).get("status"),
                         "observations": (m.meta or {}).get("observations", []),
                         "coverage": (m.meta or {}).get("coverage", []),
                         "sources": (m.meta or {}).get("sources", []), "details": (m.meta or {}).get("details", {})})
        out.append(item)
    return {"id": sess.id, "title": sess.title, "messages": out}
