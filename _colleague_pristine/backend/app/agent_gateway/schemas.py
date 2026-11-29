"""Validated Pydantic contracts mirroring the GAIA Agentic Engine (P:\\gaia)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

LanguageCode = Literal["mr", "hi", "en", "ta", "kn"]

RequestedAction = Literal[
    "diagnosis",
    "second_opinion",
    "farm_context",
    "research",
    "treatment_guidance",
    "weather",
    "nearby_shops",
    "news",
]

ExecutionStatus = Literal["completed", "not_plant", "needs_retake", "partial", "failed"]
TranslationStatus = Literal["not_requested", "applied", "unavailable", "failed"]


class GeoPoint(BaseModel):
    latitude: float = Field(ge=-90.0, le=90.0)
    longitude: float = Field(ge=-180.0, le=180.0)
    accuracy_m: float | None = Field(default=None, ge=0.0)


class TrustedBackendContext(BaseModel):
    """Authorization and farm context asserted strictly by GAIA Backend."""

    user_id: str = Field(min_length=1, max_length=128)
    farm_id: str | None = Field(default=None, max_length=128)
    plot_id: str | None = Field(default=None, max_length=128)
    device_id: str | None = Field(default=None, max_length=128)
    farm_authorized: bool = False
    registered_farm_location: GeoPoint | None = None


class InternalDiagnosisMetadata(BaseModel):
    """Multipart ``metadata`` JSON forwarded to Engine ``POST /internal/v1/agent-b/diagnose``."""

    request_id: str = Field(min_length=1, max_length=128)
    session_id: str | None = Field(default=None, max_length=128)
    trusted_context: TrustedBackendContext
    crop_name: str | None = Field(default=None, max_length=128)
    language: LanguageCode = "en"
    user_question: str | None = Field(default=None, max_length=1000)
    requested_actions: list[RequestedAction] = Field(default_factory=lambda: ["diagnosis"])
    mobile_location: GeoPoint | None = None
    allow_external_vision: bool = True


class RawObservationsSchema(BaseModel):
    leaf_shape: str = ""
    lesion_color: str = ""
    lesion_texture_and_elevation: str = ""
    pattern_location: str = ""


class TopCandidateSchema(BaseModel):
    class_id: str
    plant: str
    condition: str
    health_status: str
    probability: float
    score_type: Literal["model_score"] = "model_score"


class QualityMetricsSchema(BaseModel):
    image_quality: str = "unknown"
    is_acceptable: bool = True
    blur_score: float | None = None
    brightness: float | None = None
    contrast: float | None = None
    issues: list[str] = Field(default_factory=list)
    tips: list[str] = Field(default_factory=list)


class CanonicalVisualDiagnosis(BaseModel):
    raw_observations: RawObservationsSchema = Field(default_factory=RawObservationsSchema)
    plant: str = "Uncertain"
    health_status: Literal["healthy", "unhealthy", "uncertain"] = "uncertain"
    condition: str = "Uncertain"
    possible_diagnosis: str = ""
    issue_categories: list[str] = Field(default_factory=list)
    visible_evidence: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    differential: list[str] = Field(default_factory=list)
    image_quality: str = "unknown"
    is_confused: bool = False
    confidence: float | None = None
    score_type: Literal["model_score"] = "model_score"
    confidence_caveat: str = ""
    top_candidates: list[TopCandidateSchema] = Field(default_factory=list)
    uncertainty_reason: str | None = None
    recommended_capture: list[str] = Field(default_factory=list)
    quality_metrics: QualityMetricsSchema = Field(default_factory=QualityMetricsSchema)
    is_plant: bool = True
    terminal_hint: Literal["completed", "needs_retake", "not_plant"] = "completed"
    hybrid_mode: Literal["hybrid", "vlm_only_degraded"] = "hybrid"
    classifier_available: bool = True
    crop_hint_applied: str | None = None
    image_sha256: str | None = None
    image_width: int = 0
    image_height: int = 0
    timings: dict[str, Any] = Field(default_factory=dict)


class FeatureAvailability(BaseModel):
    second_opinion: bool = False
    farm_context: bool = False
    weather: bool = False
    nearby_shops: bool = False
    research: bool = False
    translation: bool = False


class LocalizedOverview(BaseModel):
    language: LanguageCode = "en"
    plant: str
    health_status: Literal["healthy", "unhealthy", "uncertain"]
    condition: str
    possible_diagnosis: str = ""
    confidence: float | None = None
    score_type: Literal["model_score"] = "model_score"
    confidence_caveat: str = ""
    image_quality: str = "unknown"
    summary: str = ""
    treatment_highlights: list[str] = Field(default_factory=list)
    top_candidates: list[TopCandidateSchema] = Field(default_factory=list)
    recommended_capture: list[str] = Field(default_factory=list)
    features: FeatureAvailability = Field(default_factory=FeatureAvailability)


class SourceCitation(BaseModel):
    source_id: str
    title: str
    url: str | None = None
    domain: str | None = None
    source_type: str = "web"
    published_at: str | None = None
    snippet: str | None = None
    verified_label: bool = False
    untrusted_reference: bool = True


class ToolExecutionSummary(BaseModel):
    total_calls: int = 0
    succeeded: list[str] = Field(default_factory=list)
    unavailable: list[str] = Field(default_factory=list)
    skipped: list[str] = Field(default_factory=list)
    empty: list[str] = Field(default_factory=list)
    failed: list[str] = Field(default_factory=list)


class ToolTraceEntry(BaseModel):
    tool_name: str
    purpose_code: str
    status: str
    reason_code: str | None = None
    started_at: str
    ended_at: str
    duration_ms: float
    sanitized_error: str | None = None


class AgentBExecutionResponse(BaseModel):
    """Exact response contract returned by Engine ``POST /internal/v1/agent-b/diagnose``."""

    request_id: str
    session_id: str | None = None
    agent_id: Literal["agent_b"] = "agent_b"
    status: ExecutionStatus
    stage: str
    language: LanguageCode = "en"
    image_sha256: str
    hybrid_mode: Literal["hybrid", "vlm_only_degraded"]
    classifier_available: bool

    canonical_diagnosis: CanonicalVisualDiagnosis
    overview: LocalizedOverview
    visual_observations: RawObservationsSchema
    evidence: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    differential: list[str] = Field(default_factory=list)

    gemini_second_opinion: dict[str, Any] | None = None
    farm_context: dict[str, Any] | None = None
    weather: dict[str, Any] | None = None
    remedy_research: dict[str, Any] | None = None
    treatment_verification: dict[str, Any] | None = None
    web_search: dict[str, Any] | None = None
    nearby_shops: dict[str, Any] | None = None

    sources: list[SourceCitation] = Field(default_factory=list)
    tool_summary: ToolExecutionSummary = Field(default_factory=ToolExecutionSummary)
    tool_trace: list[ToolTraceEntry] = Field(default_factory=list)
    translation_status: TranslationStatus = "not_requested"
    warnings: list[str] = Field(default_factory=list)
    unavailable_tools: list[str] = Field(default_factory=list)
    timings: dict[str, float] = Field(default_factory=dict)


AgentAMode = Literal["query_my_farm", "open_ended"]
AgentAStatus = Literal["completed", "partial", "unavailable", "error"]


class ConversationTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=2000)
    timestamp: str | None = Field(default=None, max_length=64)


class AgentAChatRequest(BaseModel):
    """Exact JSON payload sent to Engine ``POST /internal/v1/agent-a/chat``."""

    request_id: str = Field(min_length=1, max_length=128)
    session_id: str | None = Field(default=None, max_length=128)
    agent: Literal["agent_a"] = "agent_a"
    mode: AgentAMode = "query_my_farm"
    language: LanguageCode = "en"
    message: str = Field(min_length=1, max_length=2000)
    trusted_context: TrustedBackendContext
    conversation_history: list[ConversationTurn] = Field(default_factory=list, max_length=20)
    allow_web_search: bool | None = None
    lookback_hours: int = Field(default=72, ge=1, le=720)
    crop_hint: str | None = Field(default=None, max_length=128)


class NumericalObservation(BaseModel):
    sensor_name: str
    mean_value: float | None = None
    min_value: float | None = None
    max_value: float | None = None
    stddev_value: float | None = None
    first_value: float | None = None
    last_value: float | None = None
    reading_count: int = 0
    unit: str | None = None
    quality_status: str = "unknown"
    window_start: str | None = None
    recorded_at: str | None = None
    value: float | None = None
    weighted_window_mean: float | None = None
    unweighted_window_mean: float | None = None
    raw_mean_value: float | None = None
    window_count: int | None = None
    aggregation_basis: str | None = None
    source: Literal["sql_telemetry"] = "sql_telemetry"


class AgentAChatResponse(BaseModel):
    """Exact JSON contract returned by Engine ``POST /internal/v1/agent-a/chat``."""

    request_id: str
    session_id: str | None = None
    agent_id: Literal["agent_a"] = "agent_a"
    status: AgentAStatus
    mode: AgentAMode
    language: LanguageCode = "en"
    answer: str
    retrieved_measurements_summary: str = ""
    interpretation: str = ""
    key_findings: list[str] = Field(default_factory=list)
    relevant_numerical_observations: list[NumericalObservation] = Field(default_factory=list)
    sensor_coverage: dict[str, Any] | None = None
    sources: list[SourceCitation] = Field(default_factory=list)
    tools_invoked: list[str] = Field(default_factory=list)
    tools_skipped: list[str] = Field(default_factory=list)
    unavailable_integrations: list[str] = Field(default_factory=list)
    execution_trace: list[ToolTraceEntry] = Field(default_factory=list)
    text_generation_status: Literal["applied", "unavailable", "failed"] = "unavailable"
    translation_status: TranslationStatus = "not_requested"
    llm_provider: str | None = None
    llm_model: str | None = None
    fallback_used: bool = False
    fallback_reason: str | None = None
    error_code: str | None = None
    warnings: list[str] = Field(default_factory=list)
    timings: dict[str, float] = Field(default_factory=dict)
