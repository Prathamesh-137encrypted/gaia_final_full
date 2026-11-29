"""Farm, membership, and plot CRUD schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

FarmRole = Literal["farm_owner", "farm_admin", "operator", "viewer"]


class FarmCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    region: str = Field(default="Maharashtra, India", max_length=160)
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)
    timezone: str = Field(default="Asia/Kolkata", max_length=64)
    metadata: dict = Field(default_factory=dict)


class FarmUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    region: str | None = Field(default=None, max_length=160)
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)
    timezone: str | None = Field(default=None, max_length=64)
    metadata: dict | None = None


class FarmOut(BaseModel):
    id: str
    name: str
    region: str
    latitude: float | None
    longitude: float | None
    timezone: str
    metadata: dict
    role: str | None = None
    created_at: datetime
    updated_at: datetime


class MembershipCreate(BaseModel):
    user_id: str = Field(min_length=1, max_length=64)
    role: FarmRole = "operator"


class MembershipOut(BaseModel):
    id: str
    user_id: str
    farm_id: str
    role: str
    is_active: bool
    created_at: datetime


class PlotCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    crop_name: str | None = Field(default=None, max_length=120)
    area_ha: float | None = Field(default=None, ge=0.0)
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)
    metadata: dict = Field(default_factory=dict)


class PlotUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    crop_name: str | None = Field(default=None, max_length=120)
    area_ha: float | None = Field(default=None, ge=0.0)
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)
    metadata: dict | None = None


class PlotOut(BaseModel):
    id: str
    farm_id: str
    name: str
    crop_name: str | None
    area_ha: float | None
    latitude: float | None
    longitude: float | None
    metadata: dict
    created_at: datetime
    updated_at: datetime
