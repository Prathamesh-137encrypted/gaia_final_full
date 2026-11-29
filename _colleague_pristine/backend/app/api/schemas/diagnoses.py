"""Knowledge note, search, and diagnosis API schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class NoteCreateIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=20000)
    plot_id: str | None = Field(default=None, max_length=64)
    language: str = Field(default="en", pattern=r"^(en|mr|hi|ta|kn)$")


class DiagnosisOverviewOut(BaseModel):
    id: str
    user_id: str
    farm_id: str
    plot_id: str | None
    device_id: str | None
    media_id: str
    session_id: str | None
    agent_request_id: str
    language: str
    status: str
    stage: str
    hybrid_mode: str | None
    classifier_available: bool | None
    overview: dict[str, Any] | None
    error_code: str | None
    error_message: str | None
    image_url: str
    created_at: datetime
    updated_at: datetime


class DiagnosisDetailsOut(DiagnosisOverviewOut):
    canonical_diagnosis: dict[str, Any] | None
    detailed_response: dict[str, Any] | None
    knowledge_chunk_ids: list[str]
