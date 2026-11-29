"""Export all SQLAlchemy ORM models so Alembic and metadata discovery see every table."""

from app.infrastructure.database.models.assistant import AssistantMessage, AssistantSession
from app.infrastructure.database.models.diagnosis import AgentJob, Diagnosis, NotificationRecord
from app.infrastructure.database.models.domain import (
    Device,
    Farm,
    FarmMembership,
    Plot,
    RoverMission,
    User,
)
from app.infrastructure.database.models.knowledge import EmbeddingJob, FarmDocument, KnowledgeChunk
from app.infrastructure.database.models.media import MediaAsset
from app.infrastructure.database.models.telemetry import (
    DirtyWindow,
    RoverHeartbeat,
    SensorCoverageRecord,
    SensorDaily,
    SensorReading,
    SensorStateEvent,
    SensorWindow,
    TelemetryBatchRecord,
)

# GAIA compatibility layer tables (alembic 0004). Imported last so create_all / Alembic see them.
from app.compat.models import CompatAccount, CompatCameraCommand, CompatOtpRequest  # noqa: E402,F401

__all__ = [
    "CompatAccount",
    "CompatCameraCommand",
    "CompatOtpRequest",
    "AgentJob",
    "AssistantMessage",
    "AssistantSession",
    "Device",
    "Diagnosis",
    "DirtyWindow",
    "EmbeddingJob",
    "Farm",
    "FarmDocument",
    "FarmMembership",
    "KnowledgeChunk",
    "MediaAsset",
    "NotificationRecord",
    "Plot",
    "RoverHeartbeat",
    "RoverMission",
    "SensorCoverageRecord",
    "SensorDaily",
    "SensorReading",
    "SensorStateEvent",
    "SensorWindow",
    "TelemetryBatchRecord",
    "User",
]
