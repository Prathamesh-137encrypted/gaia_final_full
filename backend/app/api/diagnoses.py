"""Crop diagnosis: multipart upload (or a rover capture) -> background call to Agent B -> stored result + chunk."""

from __future__ import annotations

import io
from datetime import timedelta
from uuid import uuid4

import sqlalchemy as sa
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse
from PIL import Image, UnidentifiedImageError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core.security import sha256_hex
from ..core.timeutil import iso, utcnow
from ..db.models import CameraCommand, Diagnosis, User
from ..db.session import get_db, session_scope
from ..gateway.agents import OK_STATUSES, AgentError, AgentsClient, get_agents_client
from ..knowledge.chunks import build_diagnosis_chunk
from .chat import build_context
from .deps import current_user, require_device, user_farm

router = APIRouter(prefix="/api/v1/diagnoses", tags=["diagnoses"])

VALID_ACTIONS = {"diagnosis", "farm_context", "research"}


def _validate_image(data: bytes) -> tuple[str, str]:
    """Returns (extension, content_type). Rejects non-images and oversized uploads."""
    if len(data) > get_settings().max_upload_mb * 1024 * 1024:
        raise HTTPException(413, "too_large")
    try:
        img = Image.open(io.BytesIO(data))
        fmt = (img.format or "").upper()
        img.verify()
    except (UnidentifiedImageError, OSError):
        raise HTTPException(415, "not_an_image") from None
    if fmt == "JPEG":
        return "jpg", "image/jpeg"
    if fmt == "PNG":
        return "png", "image/png"
    raise HTTPException(415, "unsupported_image_type")


def run_diagnosis(diagnosis_id: str, client: AgentsClient) -> None:
    """Calls Agent B exactly once. A timeout marks the job failed; it is never resubmitted automatically."""
    with session_scope() as db:
        d = db.get(Diagnosis, diagnosis_id)
        if d is None or d.status != "processing":
            return
        req = dict(d.request or {})
        path, ext = d.image_path, d.image_path.rsplit(".", 1)[-1].lower()
    ctype = "image/png" if ext == "png" else "image/jpeg"
    try:
        with open(path, "rb") as fh:
            image = fh.read()
        result = client.diagnose(image, f"diagnosis.{ext}", ctype, req)
        error = None
    except AgentError as exc:
        result, error = None, exc.reason
    except OSError:
        result, error = None, "image_unreadable"
    with session_scope() as db:
        d = db.get(Diagnosis, diagnosis_id)
        if d is None:
            return
        d.completed_at = utcnow()
        if result is not None:
            d.result = result
            if result.get("status") in OK_STATUSES:
                d.status = "completed"
                if (result.get("visual") or {}):
                    build_diagnosis_chunk(db, d)
            else:
                d.status, d.error = "failed", result.get("reason") or result.get("status")
        else:
            d.status, d.error = "failed", error


@router.post("", status_code=202)
async def create(
    background: BackgroundTasks, image: UploadFile | None = File(None), capture_request_id: int | None = Form(None),
    crop_hint: str | None = Form(None), lat: float | None = Form(None), lon: float | None = Form(None),
    actions: str | None = Form(None), idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    user: User = Depends(current_user), db: Session = Depends(get_db),
    client: AgentsClient = Depends(get_agents_client),
):
    farm = user_farm(db, user)
    idem = idempotency_key.strip() if idempotency_key is not None else None
    if idem == "":
        idem = None
    if idem is not None and len(idem) > 128:
        raise HTTPException(422, "invalid_idempotency_key")
    if idem is not None:
        existing = db.scalars(
            sa.select(Diagnosis).where(
                Diagnosis.user_id == user.id, Diagnosis.farm_id == farm.id, Diagnosis.idempotency_key == idem
            )
        ).first()
        if existing is not None:
            return {"id": existing.id, "status": existing.status}
    if image is None and capture_request_id is None:
        raise HTTPException(422, "image_or_capture_required")
    act = [a.strip() for a in (actions or "diagnosis,farm_context,research").split(",") if a.strip()]
    if not act or any(a not in VALID_ACTIONS for a in act):
        raise HTTPException(422, "invalid_actions")
    source = "phone"
    if image is not None:
        data = await image.read()
    else:
        device = require_device(db, farm)
        cmd = db.get(CameraCommand, capture_request_id)
        if cmd is None or cmd.device_id != device.id or cmd.completed_at is None or not cmd.image_path:
            raise HTTPException(404, "capture_not_ready")
        with open(cmd.image_path, "rb") as fh:
            data = fh.read()
        source = "rover"
    ext, _ = _validate_image(data)
    did = str(uuid4())
    path = get_settings().data_dir / "diagnoses" / f"{did}.{ext}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    request_id = str(uuid4())
    gps = {"lat": lat, "lon": lon} if lat is not None and lon is not None else None
    payload = {"request_id": request_id, "language": user.language, "crop_hint": (crop_hint or None), "actions": act,
               "gps": gps, "context": build_context(user, farm, request_id)}
    d = Diagnosis(id=did, farm_id=farm.id, user_id=user.id, image_path=str(path), sha256=sha256_hex(data),
                  source=source, crop_hint=(crop_hint or None), language=user.language, status="processing",
                  request=payload, idempotency_key=idem)
    db.add(d)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        path.unlink(missing_ok=True)
        if idem is not None:
            existing = db.scalars(
                sa.select(Diagnosis).where(
                    Diagnosis.user_id == user.id, Diagnosis.farm_id == farm.id, Diagnosis.idempotency_key == idem
                )
            ).first()
            if existing is not None:
                return {"id": existing.id, "status": existing.status}
        raise
    background.add_task(run_diagnosis, did, client)
    return {"id": did, "status": "processing"}


def mark_interrupted(db: Session) -> int:
    """On startup: jobs left 'processing' by a restart are failed, never resubmitted (no duplicate GPU work)."""
    cutoff = utcnow() - timedelta(minutes=15)
    res = db.execute(sa.update(Diagnosis).where(Diagnosis.status == "processing", Diagnosis.created_at < cutoff)
                     .values(status="failed", error="interrupted", completed_at=utcnow()))
    return res.rowcount or 0


def _owned(db: Session, user: User, did: str) -> Diagnosis:
    d = db.get(Diagnosis, did)
    if d is None or d.user_id != user.id:
        raise HTTPException(404, "not_found")
    return d


def _item(d: Diagnosis, full: bool) -> dict:
    result = d.result or {}
    out = {"id": d.id, "status": d.status, "source": d.source, "crop_hint": d.crop_hint,
           "created_at": iso(d.created_at), "completed_at": iso(d.completed_at), "error": d.error}
    if full:
        out["result"] = d.result
    else:
        out["headline"] = (result.get("display") or {}).get("headline")
        out["health_status"] = (result.get("visual") or {}).get("health_status")
    return out


@router.get("")
def list_diagnoses(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(sa.select(Diagnosis).where(Diagnosis.user_id == user.id)
                      .order_by(Diagnosis.created_at.desc()).limit(100))
    return [_item(d, False) for d in rows]


@router.get("/{did}")
def get_diagnosis(did: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _item(_owned(db, user, did), True)


@router.get("/{did}/image")
def get_image(did: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    d = _owned(db, user, did)
    return FileResponse(d.image_path, media_type="image/png" if d.image_path.endswith(".png") else "image/jpeg")
