"""Health, capabilities (backend + agents readiness) and the internal embed endpoints."""

from __future__ import annotations

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import scheduler
from ..db.models import User
from ..db.session import get_db
from ..gateway.agents import AgentsClient, get_agents_client
from ..knowledge.embeddings import EmbeddingError, get_embedder
from .deps import current_user, require_service_key

router = APIRouter(tags=["system"])


def _db_ok(db: Session) -> bool:
    try:
        db.execute(sa.text("SELECT 1"))
        return True
    except Exception:  # noqa: BLE001
        return False


@router.get("/api/v1/health")
@router.get("/health")
def health(db: Session = Depends(get_db)):
    ok = _db_ok(db)
    return {"status": "ok" if ok else "down", "database": ok}


def embedding_health() -> dict:
    emb = get_embedder()
    if emb is None:
        return {"configured": False, "available": False, "model": None, "dim": None}
    return emb.health()


@router.get("/api/v1/capabilities")
def capabilities(_: User = Depends(current_user), db: Session = Depends(get_db),
                 client: AgentsClient = Depends(get_agents_client)):
    db_ok = _db_ok(db)
    agents = client.capabilities()
    emb = embedding_health()
    st = scheduler.state()
    backend = {"database": db_ok, "embeddings": emb,
               "scheduler": {"running": st["running"], "last_run": st["last_run"].strftime("%Y-%m-%dT%H:%M:%SZ")
                             if st.get("last_run") else None, "last_error": st.get("last_error")}}
    if not db_ok:
        status = "down"
    elif agents.get("reachable") and (agents.get("capabilities") or {}).get("status") == "ready" and emb["available"]:
        status = "ready"
    else:
        status = "degraded"
    return {"status": status, "backend": backend, "agents": agents}


class EmbedIn(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=64)
    kind: str = "query"


@router.post("/internal/v1/embed", dependencies=[Depends(require_service_key)])
async def embed(body: EmbedIn):
    if body.kind not in ("query", "document"):
        raise HTTPException(422, "invalid_kind")
    if any(len(t) > 8000 for t in body.texts):
        raise HTTPException(413, "text_too_long")
    emb = get_embedder()
    if emb is None:
        raise HTTPException(503, "embedding_model_not_configured")
    try:
        vecs = await run_in_threadpool(emb.embed, body.texts, body.kind)
    except EmbeddingError as exc:
        raise HTTPException(502, f"embedding_unavailable: {exc}") from None
    return {"model": emb.model, "dim": emb.dim, "embeddings": vecs}


@router.get("/internal/v1/embed/health", dependencies=[Depends(require_service_key)])
async def embed_health():
    return await run_in_threadpool(embedding_health)
