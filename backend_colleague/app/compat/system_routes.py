"""``GET /api/v1/capabilities``: backend + engine readiness merged for the app's status chips."""

from __future__ import annotations

import httpx
import sqlalchemy as sa
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.container import Container
from app.infrastructure.database.models import User

from .convert import readiness_to_caps
from .deps import current_account, get_container, get_db
from .models import CompatAccount

router = APIRouter(prefix="/api/v1", tags=["compat-system"])

UA = tuple[User, CompatAccount]


async def engine_readiness(container: Container) -> tuple[bool, dict | None]:
    """(reachable, readiness-document). ``/readiness`` is open on the colleague engine; the token is sent anyway."""
    s = container.settings
    base = (s.agent_engine_url or "").strip().rstrip("/")
    if not base:
        return False, None
    headers = {"Authorization": f"Bearer {s.agent_engine_auth_token}"} if s.agent_engine_auth_token else {}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=s.agent_connect_timeout_seconds)) as client:
            r = await client.get(f"{base}/readiness", headers=headers)
        if r.status_code == 200:
            return True, r.json()
        return True, None  # reachable but not ready / refused
    except (httpx.HTTPError, ValueError):
        return False, None


@router.get("/capabilities")
async def capabilities(ua: UA = Depends(current_account), db: Session = Depends(get_db), container: Container = Depends(get_container)):
    try:
        db.execute(sa.text("SELECT 1"))
        db_ok = True
    except Exception:  # noqa: BLE001
        db_ok = False
    info = container.embedder.get_model_info()
    reachable, ready = await engine_readiness(container)
    caps = readiness_to_caps(ready)
    backend = {
        "database": db_ok,
        "embeddings": {"configured": bool(info.configured), "available": bool(info.configured), "model": info.model},
        "scheduler": {"running": bool(container.settings.scheduler_enabled)},
        "stack": "colleague",
    }
    if not db_ok:
        status = "down"
    elif reachable and caps.get("status") == "ready" and info.configured:
        status = "ready"
    else:
        status = "degraded"
    return {"status": status, "backend": backend, "agents": {"reachable": reachable, "capabilities": caps}}
