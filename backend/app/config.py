"""Runtime configuration (env vars / backend/.env). See docs/CONTRACTS.md section 1."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent

LANGUAGES = ("en", "hi", "mr", "ta", "kn")
THEMES = ("system", "light", "dark")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore")

    gaia_env: str = "dev"  # dev | test | prod
    database_url: str = "postgresql+psycopg://postgres@127.0.0.1:54329/gaia_dev"

    jwt_secret: str = "dev-only-secret-change-me-in-env-0123456789"  # set a long random JWT_SECRET in prod
    access_token_minutes: int = 60
    refresh_token_days: int = 30
    admin_username: str | None = None
    admin_password_hash: str | None = None
    admin_password: str | None = None

    agents_base_url: str = "http://127.0.0.1:8010"
    agents_service_key: str = "dev-service-key"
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
