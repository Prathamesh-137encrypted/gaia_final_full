"""Private agricultural image and video upload endpoints."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.api.deps import get_container, get_current_user, get_db, require_farm_membership
from app.api.schemas.media import MediaAssetOut
from app.container import Container
from app.domain.auth import AuthenticatedUser
from app.infrastructure.database.models import MediaAsset
from app.infrastructure.database.repositories import MediaRepository
from app.ingestion.device_auth import extract_device_token
from app.ingestion.media import MediaIngestionService

router = APIRouter(tags=["media"])


def _media_out(m: MediaAsset) -> MediaAssetOut:
    return MediaAssetOut(
        id=m.id,
        farm_id=m.farm_id,
        plot_id=m.plot_id,
        device_id=m.device_id,
        mission_id=m.mission_id,
        media_type=m.media_type,
        mime_type=m.mime_type,
        original_filename=m.original_filename,
        sha256=m.sha256,
        size_bytes=m.size_bytes,
        width=m.width,
        height=m.height,
        captured_at=m.captured_at,
        processing_status=m.processing_status,
        metadata=dict(m.meta or {}),
        created_at=m.created_at,
    )


@router.post("/media", response_model=MediaAssetOut, status_code=201)
async def upload_media(
    request: Request,
    file: UploadFile = File(...),
    farm_id: str = Form(...),
    plot_id: str | None = Form(default=None),
    device_id: str | None = Form(default=None),
    mission_id: str | None = Form(default=None),
    captured_at: datetime | None = Form(default=None),
    session: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> MediaAssetOut:
    """Upload JPEG, PNG, or MP4 privately from either an authenticated device or farmer."""
    uploaded_by_user_id: str | None = None
    resolved_device_id = device_id

    if extract_device_token(request) and device_id:
        device = container.device_auth.authenticate(
            request=request,
            session=session,
            claimed_device_identifier=device_id,
        )
        if device.farm_id != farm_id:
            raise HTTPException(403, "Authenticated device does not belong to requested farm_id.")
        resolved_device_id = device.id
    else:
        user = container.user_auth.authenticate(request, session)
        require_farm_membership(farm_id=farm_id, user=user, session=session, min_role="operator")
        uploaded_by_user_id = user.user_id

    max_read = max(
        container.settings.max_image_upload_bytes,
        container.settings.max_video_upload_bytes,
    )
    raw = await file.read(max_read + 1)
    await file.close()
    if len(raw) > max_read:
        raise HTTPException(413, f"Media upload exceeds maximum allowed size ({max_read} bytes).")

    svc = MediaIngestionService(session=session, storage=container.storage, settings=container.settings)
    asset = svc.ingest_upload(
        farm_id=farm_id,
        data=raw,
        original_filename=file.filename,
        plot_id=plot_id,
        device_id=resolved_device_id,
        mission_id=mission_id,
        uploaded_by_user_id=uploaded_by_user_id,
        captured_at=captured_at,
    )
    session.commit()
    return _media_out(asset)


@router.get("/farms/{farm_id}/media", response_model=list[MediaAssetOut])
def list_farm_media(
    farm_id: str,
    limit: int = 50,
    offset: int = 0,
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> list[MediaAssetOut]:
    require_farm_membership(farm_id=farm_id, user=current, session=session, min_role="viewer")
    rows = MediaRepository(session).list_for_farm(farm_id, limit=min(limit, 200), offset=max(offset, 0))
    return [_media_out(m) for m in rows]


@router.get("/farms/{farm_id}/media/{media_id}", response_model=MediaAssetOut)
def get_media_metadata(
    farm_id: str,
    media_id: str,
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> MediaAssetOut:
    require_farm_membership(farm_id=farm_id, user=current, session=session, min_role="viewer")
    asset = MediaRepository(session).get_for_farm(farm_id, media_id)
    if asset is None:
        raise HTTPException(404, "Media asset not found.")
    return _media_out(asset)


@router.get("/farms/{farm_id}/media/{media_id}/content")
def download_media_content(
    farm_id: str,
    media_id: str,
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> Response:
    require_farm_membership(farm_id=farm_id, user=current, session=session, min_role="viewer")
    asset = MediaRepository(session).get_for_farm(farm_id, media_id)
    if asset is None:
        raise HTTPException(404, "Media asset not found.")
    try:
        data = container.storage.read_bytes(key=asset.storage_key)
    except FileNotFoundError as exc:
        raise HTTPException(404, "Media file missing from storage.") from exc
    return Response(content=data, media_type=asset.mime_type)
