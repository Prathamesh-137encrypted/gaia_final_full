"""Authentication and farmer profile schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

SupportedLang = Literal["en", "mr", "hi", "ta", "kn"]


class DevTokenRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    display_name: str | None = Field(default=None, max_length=160)
    preferred_language: SupportedLang = "en"


class DevTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: str
    email: str
    display_name: str


class FarmerCreate(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    display_name: str = Field(min_length=1, max_length=160)
    preferred_language: SupportedLang = "en"


class FarmerUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=160)
    preferred_language: SupportedLang | None = None


class FarmMembershipSummary(BaseModel):
    farm_id: str
    farm_name: str
    role: str
    timezone: str


class FarmerOut(BaseModel):
    id: str
    email: str
    display_name: str
    preferred_language: str
    is_active: bool
    created_at: datetime
    farms: list[FarmMembershipSummary] = Field(default_factory=list)
