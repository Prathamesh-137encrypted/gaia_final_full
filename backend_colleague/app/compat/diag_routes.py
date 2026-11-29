"""Crop diagnosis (CONTRACTS.md section 5) on top of the colleague's ``DiagnosisOrchestrator``.

``POST /api/v1/diagnoses`` (multipart ``image`` OR ``capture_request_id``) answers ``202 {id, status:"processing"}`` at once
and calls Agent B in the background (exactly once; a timeout marks the job failed, it is never resubmitted).
The colleague's status set (queued/processing/completed/not_plant/needs_retake/partial/failed) is folded into the
app's three (processing/completed/failed); the engine result is converted by ``convert.agent_b_to_result``.
"""

from __future__ import annotations

import logging

import sqlalchemy as sa
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from fastapi.routing import APIRoute
from sqlalchemy.orm import Session
from starlette.routing import Match

from app.agent_gateway import AgentGatewayError, DiagnosisOrchestrator, GeoPoint
from app.agent_gateway.schemas import InternalDiagnosisMetadata
from app.container import Container
from app.infrastructure.database.models import Diagnosis, User
from app.infrastructure.database.repositories import MediaRepository
from app.ingestion.media import MediaValidationError

from .chat_routes import _auth
from .convert import agent_b_to_result
from .deps import current_account, get_container, get_db, require_device, user_farm
from .models import CompatAccount, CompatCameraCommand
from .security import iso, is_compat_token_header

class CompatRoute(APIRoute):
    """Matches only requests that carry a token issued by the GAIA app flow (``c`` claim).

    The colleague's own ``/api/v1/diagnoses`` routes (``farm_id`` based, native overview/details contract) keep
    serving every other caller, so the colleague's API and test-suite are unchanged."""

    def matches(self, scope):
        match, child = super().matches(scope)
        if match == Match.NONE:
            return match, child
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        if not is_compat_token_header(headers.get("authorization", "")):
            return Match.NONE, {}
        return match, child


router = APIRouter(prefix="/api/v1/diagnoses", tags=["compat-diagnoses"], route_class=CompatRoute)
log = logging.getLogger(__name__)

UA = tuple[User, CompatAccount]
VALID_ACTIONS = {"diagnosis", "farm_context", "research"}
DONE = {"completed", "not_plant", "needs_retake", "partial"}


def app_status(d: Diagnosis) -> str:
    if d.status in DONE:
        return "completed"
    if d.status == "failed":
        return "failed"
    return "processing"


async def run_diagnosis_job(container: Container, diagnosis_id: str, metadata: InternalDiagnosisMetadata) -> None:
    """Calls Agent B once and stores the outcome. Uses its own DB session (the request session is long closed)."""
    with container.session_factory() as db:
        diag = db.get(Diagnosis, diagnosis_id)
        if diag is None or diag.status != "processing":
            return
        asset = MediaRepository(db).get(diag.media_id)
        orch = DiagnosisOrchestrator(
            session=db,
            storage=container.storage,
            gateway=container.agent_gateway,
            embedder=container.embedder,
            settings=container.settings,
        )
        try:
            raw = container.storage.read_bytes(key=asset.storage_key)
            resp = await container.agent_gateway.diagnose(
                image_bytes=raw,
                filename=asset.original_filename or f"{asset.id}.jpg",
                mime_type=asset.mime_type,
                metadata=metadata,
            )
            orch.apply_agent_response(diag=diag, response=resp)
        except AgentGatewayError as exc:
            orch.mark_failed(diag=diag, error=exc)
        except Exception as exc:  # noqa: BLE001 - a failed job must never stay "processing"
            log.exception("diagnosis job failed")
            orch.mark_failed(diag=diag, error=exc)
        db.commit()


def _item(d: Diagnosis, full: bool) -> dict:
    status = app_status(d)
    out = {
        "id": d.id,
        "status": status,
        "source": "rover" if d.device_id else "phone",
        "crop_hint": d.crop_hint,
        "created_at": iso(d.created_at),
        "completed_at": iso(d.updated_at) if status != "processing" else None,
        "error": (d.error_code or d.error_message) if status == "failed" else None,
    }
    result = agent_b_to_result(d.detailed_response) if (status == "completed" and d.detailed_response) else None
    if full:
        out["result"] = result
    else:
        out["headline"] = (result or {}).get("display", {}).get("headline")
        out["health_status"] = (result or {}).get("visual", {}).get("health_status")
    return out


@router.post("", status_code=202)
async def create(
    background: BackgroundTasks,
    image: UploadFile | None = File(None),
    capture_request_id: int | None = Form(None),
    crop_hint: str | None = Form(None),
    lat: float | None = Form(None),
    lon: float | None = Form(None),
    actions: str | None = Form(None),
    ua: UA = Depends(current_account),
    db: Session = Depends(get_db),
    container: Container = Depends(get_container),
):
    user, _ = ua
    farm = user_farm(db, user)
    if image is None and capture_request_id is None:
        raise HTTPException(422, "image_or_capture_required")
    act = [a.strip() for a in (actions or "diagnosis,farm_context,research").split(",") if a.strip()]
    if not act or any(a not in VALID_ACTIONS for a in act):
        raise HTTPException(422, "invalid_actions")

    device_id: str | None = None
    if image is not None:
        max_b = container.settings.max_image_upload_bytes
        data = await image.read(max_b + 1)
        if len(data) > max_b:
            raise HTTPException(413, "too_large")
        filename = image.filename or "upload.jpg"
    else:
        device = require_device(db, farm)
        cmd = db.get(CompatCameraCommand, capture_request_id)
        if cmd is None or cmd.device_id != device.id or cmd.completed_at is None or not cmd.image_path:
            raise HTTPException(404, "capture_not_ready")
        with open(cmd.image_path, "rb") as fh:
            data = fh.read()
        filename, device_id = f"capture-{cmd.id}.jpg", device.id

    loc = None
    if lat is not None and lon is not None:
        try:
            loc = GeoPoint(latitude=lat, longitude=lon)
        except ValueError as exc:
            raise HTTPException(422, "invalid_coordinates") from exc

    orch = DiagnosisOrchestrator(
        session=db,
        storage=container.storage,
        gateway=container.agent_gateway,
        embedder=container.embedder,
        settings=container.settings,
    )
    try:
        diag, _asset, meta, _dup = orch.prepare_diagnosis(
            user=_auth(user),
            farm_id=farm.id,
            image_bytes=data,
            filename=filename,
            device_id=device_id,
            crop_name=(crop_hint or None),
            language=user.preferred_language,  # type: ignore[arg-type]
            requested_actions=act,  # type: ignore[arg-type]
            mobile_location=loc,
            # Privacy: leaf photos stay on the local model unless the operator opts in per deployment.
            allow_external_vision=False,
        )
    except MediaValidationError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    db.commit()
    background.add_task(run_diagnosis_job, container, diag.id, meta)
    return {"id": diag.id, "status": "processing"}


def _owned(db: Session, user: User, did: str) -> Diagnosis:
    d = db.get(Diagnosis, did)
    if d is None or d.user_id != user.id:
        raise HTTPException(404, "not_found")
    return d


@router.get("")
def list_diagnoses(ua: UA = Depends(current_account), db: Session = Depends(get_db)):
    rows = db.scalars(
        sa.select(Diagnosis).where(Diagnosis.user_id == ua[0].id).order_by(Diagnosis.created_at.desc()).limit(100)
    )
    return [_item(d, False) for d in rows]


@router.get("/{did}")
def get_diagnosis(did: str, ua: UA = Depends(current_account), db: Session = Depends(get_db)):
    return _item(_owned(db, ua[0], did), True)


@router.get("/{did}/image")
def get_image(did: str, ua: UA = Depends(current_account), db: Session = Depends(get_db), container: Container = Depends(get_container)):
    d = _owned(db, ua[0], did)
    asset = MediaRepository(db).get(d.media_id)
    if asset is None:
        raise HTTPException(404, "not_found")
    return Response(content=container.storage.read_bytes(key=asset.storage_key), media_type=asset.mime_type)
