"""Runtime configuration (env vars / backend/.env). See docs/CONTRACTS.md section 1."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent

LANGUAGES = ("en", "hi", "mr", "ta", "kn")
THEMES = ("system", "light", "dark")

DEFAULT_JWT_SECRET = "dev-only-secret-change-me-in-env-0123456789"
DEFAULT_SERVICE_KEY = "dev-service-key"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore")

    gaia_env: str = "dev"  # dev | test | prod
    database_url: str = "postgresql+psycopg://postgres@127.0.0.1:54329/gaia_dev"

    jwt_secret: str = DEFAULT_JWT_SECRET  # set a long random JWT_SECRET in prod
    access_token_minutes: int = 60
    refresh_token_days: int = 30
    admin_username: str | None = None
    admin_password_hash: str | None = None
    admin_password: str | None = None

    agents_base_url: str = "http://127.0.0.1:8010"
    agents_service_key: str = DEFAULT_SERVICE_KEY
    agent_request_timeout_s: float = 240.0

    embedding_provider: str = "llamacpp"  # llamacpp | fake (fake refused in prod)
    embedding_base_url: str | None = "http://127.0.0.1:11436/v1"
    embedding_model: str = "embeddinggemma-300m"
    embedding_dim: int = 768
    embedding_doc_prefix: str = "title: none | text: "
    embedding_query_prefix: str = "task: search result | query: "

    device_require_key: bool = True
    default_device_id: str | None = None
    mq_warmup_seconds: int = 120
    session_gap_minutes: int = 10
    window_minutes: int = 5
    window_grace_seconds: int = 90
    raw_retention_days: int = 30
    data_dir: Path = BACKEND_DIR / "data"
    farm_timezone: str = "Asia/Kolkata"
    otp_ttl_minutes: int = 10
    cors_origins: str = "*"
    chat_history_messages: int = 12
    max_upload_mb: int = 12
    scheduler_enabled: bool = True  # the ingestion loop must run by default; tests set SCHEDULER_ENABLED=false
    scheduler_interval_seconds: int = 60
    agent_reader_password: str | None = None

    # --- Voice assistant (Sarvam AI Bulbul TTS) ---
    sarvam_api_key: str | None = None
    tts_model: str = Field(default="bulbul:v3", validation_alias=AliasChoices("GAIA_TTS_MODEL", "TTS_MODEL", "tts_model"))
    tts_speaker: str = Field(
        default="shubh", validation_alias=AliasChoices("GAIA_TTS_SPEAKER", "TTS_SPEAKER", "tts_speaker")
    )

    @field_validator("sarvam_api_key", mode="before")
    @classmethod
    def _blank_to_none(cls, v):
        if isinstance(v, str) and not v.strip():
            return None
        return v

    @field_validator("window_minutes")
    @classmethod
    def _window_ok(cls, v: int) -> int:
        if v <= 0 or 1440 % v:
            raise ValueError("window_minutes must divide 1440")
        return v

    @property
    def is_prod(self) -> bool:
        return self.gaia_env.lower() == "prod"

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def ensure_dirs(self) -> None:
        for sub in ("captures", "diagnoses"):
            (self.data_dir / sub).mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reset_settings() -> None:
    get_settings.cache_clear()


def validate_production_secrets(s: Settings) -> None:
    """Reject dev/default or weak secrets when GAIA_ENV=prod."""
    if not s.is_prod:
        return
    errors: list[str] = []
    jwt = (s.jwt_secret or "").strip()
    if len(jwt) < 32 or jwt == DEFAULT_JWT_SECRET or jwt.startswith(("dev-", "test-")):
        errors.append("JWT_SECRET must be a random secret of at least 32 characters")
    svc = (s.agents_service_key or "").strip()
    if len(svc) < 16 or svc in (DEFAULT_SERVICE_KEY, "test-service-key") or svc.startswith(("dev-", "test-")):
        errors.append("AGENTS_SERVICE_KEY must be a non-default secret of at least 16 characters")
    if (s.embedding_provider or "").lower() == "fake":
        errors.append("EMBEDDING_PROVIDER=fake is forbidden in prod")
    reader_pw = (s.agent_reader_password or "").strip()
    if not reader_pw or reader_pw in ("gaia_reader_dev", "reader-test-pw"):
        errors.append("AGENT_READER_PASSWORD must be configured with a non-default value")
    if not (s.admin_username or "").strip():
        errors.append("ADMIN_USERNAME must be configured")
    admin_pw = (s.admin_password or "").strip()
    admin_hash = (s.admin_password_hash or "").strip()
    if not admin_hash and (len(admin_pw) < 12 or admin_pw in ("admin", "admin-pass", "changeme", "password")):
        errors.append("ADMIN_PASSWORD_HASH (or strong ADMIN_PASSWORD >= 12 chars) is required")
    if errors:
        raise RuntimeError("Invalid production configuration: " + "; ".join(errors))
