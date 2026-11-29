"""Environment-driven application configuration for GAIA Backend."""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

BACKEND_ROOT = Path(__file__).resolve().parent.parent

DistanceMetric = Literal["cosine", "l2", "inner_product"]
EnvironmentName = Literal["development", "staging", "production", "test"]


def _load_dotenv_file(env_path: Path) -> None:
    """Populate unset os.environ values from .env without overriding real environment variables."""
    if not env_path.is_file():
        return
    try:
        from dotenv import load_dotenv

        load_dotenv(env_path, override=False)
        return
    except ImportError:
        pass
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def _env_str(name: str, default: str | None = None) -> str | None:
    val = os.getenv(name)
    if val is None:
        return default
    stripped = val.strip()
    return stripped if stripped else default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return int(raw.strip())


def _env_optional_int(name: str) -> int | None:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return None
    return int(raw.strip())


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return float(raw.strip())


def _env_list(name: str, default: list[str]) -> list[str]:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    txt = raw.strip()
    if txt.startswith("["):
        parsed = json.loads(txt)
        if isinstance(parsed, list):
            return [str(x).strip() for x in parsed if str(x).strip()]
    return [part.strip() for part in txt.split(",") if part.strip()]


class Settings(BaseModel):
    """Typed, validated configuration for the standalone GAIA Backend."""

    # Application
    gaia_env: EnvironmentName = "development"
    gaia_host: str = "127.0.0.1"
    gaia_port: int = Field(default=8000, ge=1, le=65535)
    log_level: str = "INFO"
    default_timezone: str = "Asia/Kolkata"
    scheduler_enabled: bool = True

    # Database
    database_url: str | None = None
    db_pool_size: int = Field(default=10, ge=1, le=100)
    db_max_overflow: int = Field(default=10, ge=0, le=100)

    # Agentic Engine integration
    agent_engine_url: str | None = None
    agent_engine_auth_token: str | None = None
    agent_timeout_seconds: float = Field(default=120.0, ge=1.0, le=600.0)
    agent_connect_timeout_seconds: float = Field(default=5.0, ge=0.5, le=60.0)

    # IoT ingestion & aggregation
    telemetry_batch_size: int = Field(default=500, ge=1, le=5000)
    max_telemetry_batch_size: int = Field(default=5000, ge=1, le=50000)
    sensor_window_minutes: int = Field(default=15, ge=1, le=1440)
    aggregation_sync_seconds: int = Field(default=60, ge=5, le=3600)
    ingest_grace_seconds: int = Field(default=90, ge=0, le=3600)
    allow_unregistered_sensors: bool = False

    # Media storage
    media_storage_path: Path = Field(default=BACKEND_ROOT / "storage" / "media")
    max_image_upload_mb: int = Field(default=10, ge=1, le=100)
    max_video_upload_mb: int = Field(default=50, ge=1, le=500)

    # Embeddings (strictly unconfigured unless explicitly specified)
    embedding_provider: str | None = None
    embedding_model: str | None = None
    embedding_version: str | None = None
    embedding_dimensions: int | None = Field(default=None, gt=0)
    embedding_distance: DistanceMetric = "cosine"
    embedding_normalize_l2: bool = True
    embedding_lowercase: bool = False
    embedding_query_prefix: str = ""
    embedding_base_url: str | None = None
    embedding_api_key: str | None = None

    # Optional Layer-3 LLM digest
    llm_digest_enabled: bool = False
    llm_provider: str = "none"
    llm_model: str | None = None
    llm_api_key: str | None = None
    llm_base_url: str | None = None

    # Security & Auth
    device_auth_enabled: bool = True
    dev_auth_enabled: bool = True
    auth_token_secret: str | None = None
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"])

    @field_validator("sensor_window_minutes")
    @classmethod
    def _validate_window_divides_day(cls, v: int) -> int:
        if 1440 % v != 0:
            raise ValueError("SENSOR_WINDOW_MINUTES must evenly divide 1440 (e.g., 5, 10, 15, 30, 60)")
        return v

    @model_validator(mode="after")
    def _enforce_security_invariants(self) -> Settings:
        if self.telemetry_batch_size > self.max_telemetry_batch_size:
            raise ValueError("TELEMETRY_BATCH_SIZE cannot exceed MAX_TELEMETRY_BATCH_SIZE")
        # Development authentication is strictly disabled outside development/test
        if self.gaia_env not in {"development", "test"} and self.dev_auth_enabled:
            self.dev_auth_enabled = False
        return self

    @property
    def is_dev_auth_active(self) -> bool:
        return self.gaia_env in {"development", "test"} and self.dev_auth_enabled

    @property
    def max_image_upload_bytes(self) -> int:
        return self.max_image_upload_mb * 1024 * 1024

    @property
    def max_video_upload_bytes(self) -> int:
        return self.max_video_upload_mb * 1024 * 1024

    @property
    def embedding_is_configured(self) -> bool:
        return bool(
            self.embedding_provider
            and self.embedding_model
            and self.embedding_version
            and self.embedding_dimensions is not None
            and self.embedding_dimensions > 0
        )

    @classmethod
    def from_env(cls, env_file: Path | None = None) -> Settings:
        _load_dotenv_file(env_file or (BACKEND_ROOT / ".env"))
        raw_env = (_env_str("GAIA_ENV", "development") or "development").lower()
        dist = (_env_str("GAIA_EMBEDDING_DISTANCE", "cosine") or "cosine").lower()
        if dist not in {"cosine", "l2", "inner_product"}:
            dist = "cosine"
        storage_raw = _env_str("GAIA_MEDIA_STORAGE_PATH")
        storage_path = Path(storage_raw) if storage_raw else (BACKEND_ROOT / "storage" / "media")
        if not storage_path.is_absolute():
            storage_path = (BACKEND_ROOT / storage_path).resolve()

        return cls(
            gaia_env=raw_env,  # type: ignore[arg-type]
            gaia_host=_env_str("GAIA_HOST", "127.0.0.1") or "127.0.0.1",
            gaia_port=_env_int("GAIA_PORT", 8000),
            log_level=(_env_str("LOG_LEVEL", "INFO") or "INFO").upper(),
            default_timezone=_env_str("GAIA_DEFAULT_TIMEZONE", "Asia/Kolkata") or "Asia/Kolkata",
            scheduler_enabled=_env_bool("GAIA_SCHEDULER_ENABLED", True),
            database_url=_env_str("GAIA_DATABASE_URL"),
            db_pool_size=_env_int("GAIA_DB_POOL_SIZE", 10),
            db_max_overflow=_env_int("GAIA_DB_MAX_OVERFLOW", 10),
            agent_engine_url=_env_str("GAIA_AGENT_ENGINE_URL"),
            agent_engine_auth_token=_env_str("GAIA_AGENT_ENGINE_AUTH_TOKEN"),
            agent_timeout_seconds=_env_float("GAIA_AGENT_TIMEOUT_SECONDS", 120.0),
            agent_connect_timeout_seconds=_env_float("GAIA_AGENT_CONNECT_TIMEOUT_SECONDS", 5.0),
            telemetry_batch_size=_env_int("TELEMETRY_BATCH_SIZE", 500),
            max_telemetry_batch_size=_env_int("MAX_TELEMETRY_BATCH_SIZE", 5000),
            sensor_window_minutes=_env_int("SENSOR_WINDOW_MINUTES", 15),
            aggregation_sync_seconds=_env_int("AGGREGATION_SYNC_SECONDS", 60),
            ingest_grace_seconds=_env_int("INGEST_GRACE_SECONDS", 90),
            allow_unregistered_sensors=_env_bool("GAIA_ALLOW_UNREGISTERED_SENSORS", False),
            media_storage_path=storage_path,
            max_image_upload_mb=_env_int("GAIA_MAX_IMAGE_UPLOAD_MB", 10),
            max_video_upload_mb=_env_int("GAIA_MAX_VIDEO_UPLOAD_MB", 50),
            embedding_provider=_env_str("GAIA_EMBEDDING_PROVIDER"),
            embedding_model=_env_str("GAIA_EMBEDDING_MODEL"),
            embedding_version=_env_str("GAIA_EMBEDDING_VERSION"),
            embedding_dimensions=_env_optional_int("GAIA_EMBEDDING_DIMENSIONS"),
            embedding_distance=dist,  # type: ignore[arg-type]
            embedding_normalize_l2=_env_bool("GAIA_EMBEDDING_NORMALIZE_L2", True),
            embedding_lowercase=_env_bool("GAIA_EMBEDDING_LOWERCASE", False),
            embedding_query_prefix=_env_str("GAIA_EMBEDDING_QUERY_PREFIX", "") or "",
            embedding_base_url=_env_str("GAIA_EMBEDDING_BASE_URL"),
            embedding_api_key=_env_str("GAIA_EMBEDDING_API_KEY"),
            llm_digest_enabled=_env_bool("GAIA_LLM_DIGEST_ENABLED", False),
            llm_provider=(_env_str("GAIA_LLM_PROVIDER", "none") or "none").lower(),
            llm_model=_env_str("GAIA_LLM_MODEL"),
            llm_api_key=_env_str("GAIA_LLM_API_KEY"),
            llm_base_url=_env_str("GAIA_LLM_BASE_URL"),
            device_auth_enabled=_env_bool("GAIA_DEVICE_AUTH_ENABLED", True),
            dev_auth_enabled=_env_bool("GAIA_DEV_AUTH_ENABLED", True),
            auth_token_secret=_env_str("GAIA_AUTH_TOKEN_SECRET"),
            cors_origins=_env_list("GAIA_CORS_ORIGINS", ["http://localhost:3000", "http://127.0.0.1:3000"]),
        )


@lru_cache
def get_settings() -> Settings:
    """Return cached Settings constructed from the current process environment."""
    return Settings.from_env()
