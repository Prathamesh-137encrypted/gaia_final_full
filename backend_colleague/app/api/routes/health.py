"""Health, sensor registry, and manual aggregation control endpoints."""

from __future__ import annotations

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app import __version__
from app.api.deps import get_container, get_current_user, get_db, require_farm_membership
from app.container import Container
from app.domain.auth import AuthenticatedUser
from app.domain.sensors import public_sensor_registry

router = APIRouter(tags=["system"])


@router.get("/health")
async def health(
    session: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> dict:
    try:
        session.execute(sa.text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False

    emb_info = container.embedder.get_model_info()
    agent_health = await container.agent_gateway.check_health()

    return {
        "status": "ok" if db_ok else "degraded",
        "service": "gaia-backend",
        "version": __version__,
        "environment": container.settings.gaia_env,
        "database": {"connected": db_ok, "dialect": container.engine.dialect.name},
        "embedding": {
            "configured": emb_info.configured,
            "provider": emb_info.provider,
            "model": emb_info.model,
            "version": emb_info.version,
            "dimensions": emb_info.dimensions,
            "distance": emb_info.distance,
        },
        "agent_engine": agent_health,
        "window_minutes": container.settings.sensor_window_minutes,
        "pending_dirty_windows": container.aggregation.pending_count() if db_ok else None,
    }


@router.get("/sensors")
def list_sensor_registry() -> list[dict]:
    """Return canonical sensor definitions, units, bounds, and calibration semantics."""
    return public_sensor_registry()


@router.post("/farms/{farm_id}/ingest/sync")
def sync_farm_windows(
    farm_id: str,
    include_open: bool = Query(default=False),
    user: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> dict:
    """Trigger dirty-window aggregation, daily rollups, and knowledge generation."""
    require_farm_membership(farm_id=farm_id, user=user, session=session, min_role="operator")
    if container.settings.gaia_env == "production" and not container.settings.scheduler_enabled:
        raise HTTPException(503, "Background ingestion scheduler is disabled.")
    report = container.aggregation.process_dirty_windows(include_open=include_open)
    return report.to_dict()
