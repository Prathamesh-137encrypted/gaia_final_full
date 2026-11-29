"""Device, mission, and provisioning response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, StrictBool

DeviceType = Literal["rover", "fixed_station", "camera_node", "gateway"]
DeviceStatus = Literal["active", "offline", "maintenance", "disabled"]


class DeviceCreate(BaseModel):
    external_device_id: str = Field(pattern=r"^[A-Za-z0-9_.\-]{1,64}$")
    name: str = Field(min_length=1, max_length=160)
    device_type: DeviceType = "rover"
    default_plot_id: str | None = Field(default=None, max_length=64)
    firmware_version: str | None = Field(default=None, max_length=64)
    metadata: dict = Field(default_factory=dict)


class DeviceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    default_plot_id: str | None = Field(default=None, max_length=64)
    status: DeviceStatus | None = None
    firmware_version: str | None = Field(default=None, max_length=64)
    metadata: dict | None = None


class DeviceOut(BaseModel):
    id: str
    farm_id: str
    default_plot_id: str | None
    external_device_id: str
    device_type: str
    name: str
    status: str
    credential_prefix: str | None
    firmware_version: str | None
    battery_pct: float | None
    battery_v: float | None
    current_state: dict
    last_seen_at: datetime | None
    metadata: dict
    created_at: datetime
    updated_at: datetime


class DeviceCreatedOut(DeviceOut):
    """Returned once on device registration so operator can flash device credentials."""

    device_token: str


class MissionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    plot_id: str | None = Field(default=None, max_length=64)
    metadata: dict = Field(default_factory=dict)


class MissionOut(BaseModel):
    id: str
    farm_id: str
    plot_id: str | None
    device_id: str
    name: str
    status: str
    started_at: datetime
    ended_at: datetime | None
    metadata: dict


class SensorCollectionUpdateIn(BaseModel):
    sensors: dict[str, StrictBool] = Field(min_length=1)


class SensorCollectionItemOut(BaseModel):
    sensor: str
    enabled: bool
    default_enabled: bool
    sensors: list[str]
    description: str
    effective_at: datetime | None
    previous_state: str | None
    event_source: str
    sequence_no: int | None
    configured: bool


class SensorCollectionChangeOut(BaseModel):
    sensor: str
    previous_state: str
    new_state: str
    effective_at: datetime
    event_source: str
    sequence_no: int


class SensorCollectionOut(BaseModel):
    device_id: str
    external_device_id: str
    farm_id: str
    plot_id: str | None
    collection_control_enabled_at: datetime | None = None
    sensor_collection: dict[str, bool]
    sensors: list[SensorCollectionItemOut]
    effective_at: datetime | None
    status: Literal["current", "updated", "unchanged"] = "current"
    changes: list[SensorCollectionChangeOut] = Field(default_factory=list)
