"""IoT telemetry batch ingestion endpoint (device-authenticated)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.api.deps import get_container, get_db
from app.container import Container
from app.ingestion.telemetry import TelemetryBatchIn, TelemetryIngestionService
from app.processing.coverage import CoverageService

router = APIRouter(tags=["telemetry"])


@router.post("/telemetry")
def ingest_telemetry_batch(
    batch: TelemetryBatchIn,
    request: Request,
    session: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> dict:
    """Ingest a batch of IoT observations with independent device authentication."""
    device = container.device_auth.authenticate(
        request=request,
        session=session,
        claimed_device_identifier=batch.device_id,
    )
    svc = TelemetryIngestionService(session, container.settings)
    res = svc.ingest_batch(device=device, batch=batch)
    CoverageService(session).refresh_device_coverage(device=device)
    session.commit()
    return res.to_dict()
