"""Runtime configuration (environment variables / agents/.env). No secrets are ever logged or returned."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

AGENTS_DIR = Path(__file__).resolve().parent.parent

RouterMode = Literal["primary_with_fallback", "primary_only", "fallback_only", "none"]
PrimaryProviderKind = Literal["llamacpp", "ollama"]
VisionMode = Literal["auto", "hybrid_local", "llamacpp_vlm"]
TRANSLATION_PROVIDER_NAMES = ("azure", "google", "bhashini", "gemini", "qwen")


def _alias(name: str) -> AliasChoices:
    return AliasChoices(name, name.lower())


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=AGENTS_DIR / ".env", env_file_encoding="utf-8", extra="ignore", populate_by_name=True
    )

    # --- service ---------------------------------------------------------
    service_key: str | None = Field(default=None, validation_alias=_alias("GAIA_SERVICE_KEY"))
    request_timeout_s: float = Field(default=240.0, validation_alias=_alias("GAIA_REQUEST_TIMEOUT_S"))
    tool_timeout_s: float = Field(default=45.0, validation_alias=_alias("GAIA_TOOL_TIMEOUT_S"))
    max_tool_rounds: int = Field(default=4, validation_alias=_alias("GAIA_MAX_TOOL_ROUNDS"))
    max_upload_mb: int = Field(default=12, validation_alias=_alias("GAIA_MAX_UPLOAD_MB"))

    # --- data ------------------------------------------------------------
    farm_database_url: str | None = Field(default=None, validation_alias=_alias("GAIA_FARM_DATABASE_URL"))
    db_statement_timeout_ms: int = Field(default=5000, validation_alias=_alias("GAIA_DB_STATEMENT_TIMEOUT_MS"))
    db_pool_size: int = Field(default=3, validation_alias=_alias("GAIA_DB_POOL_SIZE"))
    db_row_cap: int = Field(default=2000, validation_alias=_alias("GAIA_DB_ROW_CAP"))
    backend_url: str | None = Field(default=None, validation_alias=_alias("GAIA_BACKEND_URL"))

    # --- LLM routing -----------------------------------------------------
    llm_router_mode: RouterMode = Field(
        default="primary_with_fallback", validation_alias=_alias("GAIA_LLM_ROUTER_MODE")
    )
    llm_primary_provider: PrimaryProviderKind = Field(
        default="llamacpp", validation_alias=_alias("GAIA_LLM_PRIMARY_PROVIDER")
    )
    llm_primary_base_url: str = Field(
        default="http://127.0.0.1:11435/v1", validation_alias=_alias("GAIA_LLM_PRIMARY_BASE_URL")
    )
    llm_primary_model: str = Field(
        default="Qwen3-VL-4B-Instruct-Q4_K_M", validation_alias=_alias("GAIA_LLM_PRIMARY_MODEL")
    )
    llm_primary_api_key: str = Field(default="sk-no-key", validation_alias=_alias("GAIA_LLM_PRIMARY_API_KEY"))
    ollama_base_url: str = Field(
        default="http://127.0.0.1:11434", validation_alias=_alias("GAIA_OLLAMA_BASE_URL")
    )
    ollama_model: str = Field(default="qwen3:4b", validation_alias=_alias("GAIA_OLLAMA_MODEL"))
    ollama_keep_alive: str = Field(default="10m", validation_alias=_alias("GAIA_OLLAMA_KEEP_ALIVE"))
    ollama_disable_thinking: bool = Field(default=True, validation_alias=_alias("GAIA_OLLAMA_DISABLE_THINKING"))
    ollama_local_only: bool = Field(default=True, validation_alias=_alias("GAIA_OLLAMA_LOCAL_ONLY"))
    llm_timeout_s: float = Field(default=180.0, validation_alias=_alias("GAIA_LLM_TIMEOUT_S"))
    llm_health_ttl_s: float = Field(default=15.0, validation_alias=_alias("GAIA_LLM_HEALTH_TTL_S"))
    gemini_api_key: str | None = Field(default=None, validation_alias=_alias("GAIA_GEMINI_API_KEY"))
    gemini_model: str | None = Field(default=None, validation_alias=_alias("GAIA_GEMINI_MODEL"))
    gemini_allow_farm_context: bool = Field(
        default=False, validation_alias=_alias("GAIA_GEMINI_ALLOW_FARM_CONTEXT")
    )

    # --- translation -----------------------------------------------------
    translate_providers: Annotated[list[str], NoDecode] = Field(
        default_factory=list, validation_alias=_alias("GAIA_TRANSLATE_PROVIDERS")
    )
    azure_translator_key: str | None = Field(default=None, validation_alias=_alias("AZURE_TRANSLATOR_KEY"))
    azure_translator_region: str | None = Field(default=None, validation_alias=_alias("AZURE_TRANSLATOR_REGION"))
    google_translate_api_key: str | None = Field(default=None, validation_alias=_alias("GOOGLE_TRANSLATE_API_KEY"))
    bhashini_user_id: str | None = Field(default=None, validation_alias=_alias("BHASHINI_USER_ID"))
    bhashini_api_key: str | None = Field(default=None, validation_alias=_alias("BHASHINI_API_KEY"))
    translate_cache_ttl_s: float = Field(default=6 * 3600.0, validation_alias=_alias("GAIA_TRANSLATE_CACHE_TTL_S"))

    # --- search / vision -------------------------------------------------
    search_provider: Literal["ddgs", "tavily"] = Field(
        default="ddgs", validation_alias=_alias("GAIA_SEARCH_PROVIDER")
    )
    tavily_api_key: str | None = Field(default=None, validation_alias=_alias("TAVILY_API_KEY"))
    vision_mode: VisionMode = Field(default="auto", validation_alias=_alias("GAIA_VISION_MODE"))
    vision_classifier_path: str | None = Field(
        default=None, validation_alias=_alias("GAIA_VISION_CLASSIFIER_PATH")
    )
    classifier_device: str = Field(default="cuda:0", validation_alias=_alias("GAIA_CLASSIFIER_DEVICE"))
    hybrid_base_model_id: str = Field(
        default="unsloth/Qwen3-VL-2B-Instruct-bnb-4bit", validation_alias=_alias("GAIA_HYBRID_BASE_MODEL_ID")
    )
    hybrid_adapter_dir: str | None = Field(default=None, validation_alias=_alias("GAIA_HYBRID_ADAPTER_DIR"))
    hybrid_fallback_adapter_dir: str | None = Field(
        default=None, validation_alias=_alias("GAIA_HYBRID_FALLBACK_ADAPTER_DIR")
    )
    hybrid_conf_threshold: float = Field(default=0.70, validation_alias=_alias("GAIA_HYBRID_CONF_THRESHOLD"))
    hybrid_margin_threshold: float = Field(default=0.20, validation_alias=_alias("GAIA_HYBRID_MARGIN_THRESHOLD"))
    hybrid_max_new_tokens: int = Field(default=360, validation_alias=_alias("GAIA_HYBRID_MAX_NEW_TOKENS"))
    local_files_only: bool = Field(default=True, validation_alias=_alias("GAIA_LOCAL_FILES_ONLY"))
    gpu_concurrency: int = Field(default=1, validation_alias=_alias("GAIA_GPU_CONCURRENCY"))
    hf_home: str | None = Field(default=None, validation_alias=_alias("HF_HOME"))
    vlm_base_url: str | None = Field(default=None, validation_alias=_alias("GAIA_VLM_BASE_URL"))
    vlm_model: str | None = Field(default=None, validation_alias=_alias("GAIA_VLM_MODEL"))

    @field_validator("translate_providers", mode="before")
    @classmethod
    def _split_providers(cls, v):
        if v is None:
            return []
        if isinstance(v, str):
            v = [p for p in v.split(",")]
        out: list[str] = []
        for p in v:
            p = str(p).strip().lower()
            if p and p in TRANSLATION_PROVIDER_NAMES and p not in out:
                out.append(p)
        return out

    @field_validator("service_key", "farm_database_url", "gemini_api_key", "gemini_model", "backend_url",
                     "azure_translator_key", "google_translate_api_key", "tavily_api_key",
                     "vision_classifier_path", "hybrid_adapter_dir", "hybrid_fallback_adapter_dir", "hf_home",
                     "bhashini_api_key", "bhashini_user_id",
                     "azure_translator_region", "vlm_base_url", "vlm_model", mode="before")
    @classmethod
    def _blank_to_none(cls, v):
        if isinstance(v, str) and not v.strip():
            return None
        return v

    @property
    def vlm_effective_base_url(self) -> str:
        return self.vlm_base_url or self.llm_primary_base_url

    @property
    def vlm_effective_model(self) -> str:
        return self.vlm_model or self.llm_primary_model

    @property
    def sqlalchemy_db_url(self) -> str | None:
        url = self.farm_database_url
        if not url:
            return None
        if url.startswith("postgresql://"):
            return "postgresql+psycopg://" + url[len("postgresql://"):]
        if url.startswith("postgres://"):
            return "postgresql+psycopg://" + url[len("postgres://"):]
        return url


@lru_cache
def get_settings() -> Settings:
    return Settings()
