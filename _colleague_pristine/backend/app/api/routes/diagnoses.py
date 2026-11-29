"""Crop diagnosis submission, Agent B gateway orchestration, overview, and detailed report routes."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.agent_gateway import (
    AgentGatewayError,
    DiagnosisOrchestrator,
    GeoPoint,
    LanguageCode,
    RequestedAction,
)
from app.api.deps import get_container, get_current_user, get_db, require_farm_membership
from app.api.schemas.diagnoses import DiagnosisDetailsOut, DiagnosisOverviewOut
from app.container import Container
from app.domain.auth import AuthenticatedUser
from app.infrastructure.database.models import Diagnosis
from app.infrastructure.database.repositories import DiagnosisRepository, MediaRepository

router = APIRouter(prefix="/diagnoses", tags=["diagnoses"])


def _overview_out(d: Diagnosis) -> DiagnosisOverviewOut:
    return DiagnosisOverviewOut(
        id=d.id,
        user_id=d.user_id,
        farm_id=d.farm_id,
        plot_id=d.plot_id,
        device_id=d.device_id,
        media_id=d.media_id,
        session_id=d.session_id,
        agent_request_id=d.agent_request_id,
        language=d.language,
        status=d.status,
        stage=d.stage,
        hybrid_mode=d.hybrid_mode,
        classifier_available=d.classifier_available,
        overview=d.overview,
        error_code=d.error_code,
        error_message=d.error_message,
        image_url=f"/api/v1/diagnoses/{d.id}/image",
        created_at=d.created_at,
        updated_at=d.updated_at,
    )


def _details_out(d: Diagnosis) -> DiagnosisDetailsOut:
    ov = _overview_out(d)
    return DiagnosisDetailsOut(
        **ov.model_dump(),
        canonical_diagnosis=d.canonical_diagnosis,
        detailed_response=d.detailed_response,
        knowledge_chunk_ids=list(d.knowledge_chunk_ids or []),
    )


@router.post("", response_model=DiagnosisDetailsOut)
async def submit_diagnosis(
    farm_id: str = Form(...),
    image: UploadFile | None = File(default=None),
    media_id: str | None = Form(default=None),
    plot_id: str | None = Form(default=None),
    device_id: str | None = Form(default=None),
    session_id: str | None = Form(default=None),
    crop_name: str | None = Form(default=None),
    language: LanguageCode = Form(default="en"),
    user_question: str | None = Form(default=None),
    requested_actions: str | None = Form(default=None, description="JSON array or comma-separated actions"),
    mobile_lat: float | None = Form(default=None),
    mobile_lon: float | None = Form(default=None),
    allow_external_vision: bool = Form(default=True),
    async_mode: bool = Query(default=False, description="Queue job instead of waiting synchronously"),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
    container: Container = Depends(get_container),
):
    actions: list[RequestedAction] | None = None
    if requested_actions:
        raw_act = requested_actions.strip()
        try:
            parsed = json.loads(raw_act) if raw_act.startswith("[") else [a.strip() for a in raw_act.split(",") if a.strip()]
            actions = list(parsed)  # validated inside InternalDiagnosisMetadata
        except Exception as exc:
            raise HTTPException(422, f"Invalid requested_actions format: {exc}") from exc

    mobile_loc: GeoPoint | None = None
    if mobile_lat is not None and mobile_lon is not None:
        try:
            mobile_loc = GeoPoint(latitude=mobile_lat, longitude=mobile_lon)
        except ValidationError as exc:
            raise HTTPException(422, f"Invalid mobile coordinates: {exc}") from exc

    img_bytes: bytes | None = None
    filename = "upload.jpg"
    if image is not None:
        max_b = container.settings.max_image_upload_bytes
        img_bytes = await image.read(max_b + 1)
        filename = image.filename or "upload.jpg"
        await image.close()
        if len(img_bytes) > max_b:
            raise HTTPException(413, f"Uploaded image exceeds limit ({max_b} bytes).")

    orch = DiagnosisOrchestrator(
        session=session,
        storage=container.storage,
        gateway=container.agent_gateway,
        embedder=container.embedder,
        settings=container.settings,
    )
    diag, asset, meta, is_dup = orch.prepare_diagnosis(
        user=current,
        farm_id=farm_id,
        image_bytes=img_bytes,
        filename=filename,
        media_id=media_id,
        plot_id=plot_id,
        device_id=device_id,
        session_id=session_id,
        crop_name=crop_name,
        language=language,
        user_question=user_question,
        requested_actions=actions,
        mobile_location=mobile_loc,
        allow_external_vision=allow_external_vision,
        idempotency_key=idempotency_key,
    )
    if is_dup:
        return _details_out(diag)

    if async_mode:
        orch.enqueue_async_job(diag=diag, metadata=meta)
        session.commit()
        return JSONResponse(_details_out(diag).model_dump(mode="json"), status_code=202)

    session.commit()
    raw_bytes = container.storage.read_bytes(key=asset.storage_key)

    try:
        agent_resp = await container.agent_gateway.diagnose(
            image_bytes=raw_bytes,
            filename=asset.original_filename or f"{asset.id}.jpg",
            mime_type=asset.mime_type,
            metadata=meta,
        )
    except AgentGatewayError as exc:
        orch.mark_failed(diag=diag, error=exc)
        session.commit()
        raise

    orch.apply_agent_response(diag=diag, response=agent_resp)
    session.commit()
    return _details_out(diag)


@router.get("")
def list_diagnoses(
    farm_id: str = Query(...),
    plot_id: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> dict:
    require_farm_membership(farm_id=farm_id, user=current, session=session, min_role="viewer")
    rows, total = DiagnosisRepository(session).list_for_farm(
        farm_id,
        plot_id=plot_id,
        limit=limit,
        offset=offset,
    )
    return {
        "items": [_overview_out(d).model_dump(mode="json") for d in rows],
        "pagination": {"total": total, "limit": limit, "offset": offset, "has_more": offset + len(rows) < total},
    }


@router.get("/{diagnosis_id}", response_model=DiagnosisOverviewOut)
def get_diagnosis_overview(
    diagnosis_id: str,
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> DiagnosisOverviewOut:
    diag = DiagnosisRepository(session).get(diagnosis_id)
    if diag is None:
        raise HTTPException(404, "Diagnosis not found.")
    require_farm_membership(farm_id=diag.farm_id, user=current, session=session, min_role="viewer")
    return _overview_out(diag)


@router.get("/{diagnosis_id}/details", response_model=DiagnosisDetailsOut)
def get_diagnosis_details(
    diagnosis_id: str,
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> DiagnosisDetailsOut:
    diag = DiagnosisRepository(session).get(diagnosis_id)
    if diag is None:
        raise HTTPException(404, "Diagnosis not found.")
    require_farm_membership(farm_id=diag.farm_id, user=current, session=session, min_role="viewer")
    return _details_out(diag)


@router.get("/{diagnosis_id}/image")
def get_diagnosis_image(
    diagnosis_id: str,
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> Response:
    diag = DiagnosisRepository(session).get(diagnosis_id)
    if diag is None:
        raise HTTPException(404, "Diagnosis not found.")
    require_farm_membership(farm_id=diag.farm_id, user=current, session=session, min_role="viewer")
    asset = MediaRepository(session).get(diag.media_id)
    if asset is None:
        raise HTTPException(404, "Diagnosis media asset not found.")
    data = container.storage.read_bytes(key=asset.storage_key)
    return Response(content=data, media_type=asset.mime_type)
