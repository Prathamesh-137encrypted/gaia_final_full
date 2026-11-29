"""Media asset response schemas."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class MediaAssetOut(BaseModel):
    id: str
    farm_id: str
    plot_id: str | None
    device_id: str | None
    mission_id: str | None
    media_type: str
    mime_type: str
    original_filename: str | None
    sha256: str
    size_bytes: int
    width: int | None
    height: int | None
    captured_at: datetime | None
    processing_status: str
    metadata: dict
    created_at: datetime
