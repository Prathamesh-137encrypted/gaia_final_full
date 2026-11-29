"""Media upload validation (signature sniffing), private storage, and asset persistence."""

from __future__ import annotations

import io
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy.orm import Session

from app.config import Settings
from app.domain.timeutil import ensure_utc
from app.infrastructure.database.base import utcnow
from app.infrastructure.database.models import AgentJob, MediaAsset
from app.infrastructure.database.repositories import DeviceRepository, PlotRepository
from app.infrastructure.storage import MediaStorageProvider

_MP4_BRANDS = {b"isom", b"iso2", b"mp41", b"mp42", b"avc1", b"M4V ", b"dash", b"msnv", b"qt  "}


class MediaValidationError(ValueError):
    def __init__(self, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def sniff_media_signature(data: bytes) -> tuple[str, str, str]:
    """Detect media type strictly from file header magic bytes (ignores filenames/MIME headers).

    Returns ``(media_type, mime_type, canonical_ext)``.
    """
    if len(data) < 12:
        raise MediaValidationError("Uploaded media file is empty or truncated.", status_code=400)
    if data[:3] == b"\xff\xd8\xff":
        return "image", "image/jpeg", "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image", "image/png", "png"
    if data[4:8] == b"ftyp" and data[8:12] in _MP4_BRANDS:
        return "video", "video/mp4", "mp4"
    raise MediaValidationError(
        "Unsupported media signature; only JPEG, PNG, and MP4 files are accepted.",
        status_code=415,
    )


class MediaIngestionService:
    """Validates and privately stores agricultural images and videos."""

    def __init__(
        self,
        *,
        session: Session,
        storage: MediaStorageProvider,
        settings: Settings,
    ) -> None:
        self.s = session
        self.storage = storage
        self.settings = settings
        self.plots = PlotRepository(session)
        self.devices = DeviceRepository(session)

    def ingest_upload(
        self,
        *,
        farm_id: str,
        data: bytes,
        original_filename: str | None = None,
        plot_id: str | None = None,
        device_id: str | None = None,
        mission_id: str | None = None,
        uploaded_by_user_id: str | None = None,
        captured_at: datetime | None = None,
        meta: dict | None = None,
    ) -> MediaAsset:
        media_type, mime_type, ext = sniff_media_signature(data)

        max_bytes = (
            self.settings.max_image_upload_bytes
            if media_type == "image"
            else self.settings.max_video_upload_bytes
        )
        if len(data) > max_bytes:
            raise MediaValidationError(
                f"{media_type.capitalize()} upload exceeds limit ({max_bytes} bytes).",
                status_code=413,
            )

        resolved_plot_id: str | None = None
        if plot_id is not None:
            plot = self.plots.get_for_farm(farm_id, plot_id)
            if plot is None:
                raise MediaValidationError(f"plot_id {plot_id!r} does not belong to farm {farm_id}.", status_code=400)
            resolved_plot_id = plot.id

        resolved_device_id: str | None = None
        if device_id is not None:
            dev = self.devices.get_for_farm(farm_id, device_id)
            if dev is None:
                raise MediaValidationError(f"device_id {device_id!r} does not belong to farm {farm_id}.", status_code=400)
            resolved_device_id = dev.id

        resolved_mission_id: str | None = None
        if mission_id is not None:
            mission = self.devices.get_mission_for_farm(farm_id, mission_id)
            if mission is None:
                raise MediaValidationError(
                    f"mission_id {mission_id!r} does not belong to farm {farm_id}.",
                    status_code=400,
                )
            resolved_mission_id = mission.id

        width: int | None = None
        height: int | None = None
        if media_type == "image":
            try:
                with Image.open(io.BytesIO(data)) as img:
                    img.verify()
                with Image.open(io.BytesIO(data)) as img2:
                    transposed = ImageOps.exif_transpose(img2)
                    width, height = transposed.size
            except (UnidentifiedImageError, OSError, ValueError) as exc:
                raise MediaValidationError(f"Corrupt image payload: {exc}", status_code=400) from exc

        now = utcnow()
        asset_id = uuid4().hex
        key = Path(farm_id) / f"{now:%Y}" / f"{now:%m}" / f"{asset_id}.{ext}"
        stored = self.storage.save_bytes(key=key.as_posix(), data=data)

        proc_status = "pending" if media_type == "video" else "stored"
        safe_name = Path(original_filename).name[:255] if original_filename else None

        asset = MediaAsset(
            id=asset_id,
            farm_id=farm_id,
            plot_id=resolved_plot_id,
            device_id=resolved_device_id,
            mission_id=resolved_mission_id,
            uploaded_by_user_id=uploaded_by_user_id,
            media_type=media_type,
            mime_type=mime_type,
            original_filename=safe_name,
            storage_provider=stored.provider,
            storage_key=stored.storage_key,
            sha256=stored.sha256,
            size_bytes=stored.size_bytes,
            width=width,
            height=height,
            captured_at=ensure_utc(captured_at) if captured_at else None,
            processing_status=proc_status,
            meta=dict(meta or {}),
        )
        self.s.add(asset)
        self.s.flush()

        # Enqueue long-running video processing instead of running inside the HTTP request
        if media_type == "video":
            self.s.add(
                AgentJob(
                    media_id=asset.id,
                    farm_id=farm_id,
                    user_id=uploaded_by_user_id,
                    job_type="media_video_process",
                    status="pending",
                    payload={"media_id": asset.id, "mime_type": mime_type},
                )
            )
            self.s.flush()

        return asset
