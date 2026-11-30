"""Request/response models (docs/CONTRACTS.md section 6)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

Lang = Literal["en", "hi", "mr", "ta", "kn"]
Status = Literal["ok", "partial", "unavailable", "error"]
BADGES = ("farm_data", "knowledge", "web", "policy", "weather", "shops", "general", "partial", "translated",
          "cloud_fallback", "ai_vision")


class FarmCtx(BaseModel):
    name: str | None = None
    state: str | None = None
    district: str | None = None
    timezone: str = "Asia/Kolkata"
    lat: float | None = None
    lon: float | None = None


class Context(BaseModel):
    request_id: str | None = None
    farm_id: str = Field(min_length=1, max_length=64)
    user_id: str | None = None
    farm: FarmCtx = Field(default_factory=FarmCtx)
    language: Lang = "en"


class HistoryItem(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=4000)


class ChatRequest(BaseModel):
    request_id: str | None = None
    message: str = Field(min_length=1, max_length=2000)
    language: Lang = "en"
    history: list[HistoryItem] = Field(default_factory=list)
    context: Context

    @field_validator("history")
    @classmethod
    def _last_turns(cls, v):
        return v[-6:]


class GPS(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class DiagnosePayload(BaseModel):
    request_id: str | None = None
    language: Lang = "en"
    crop_hint: str | None = Field(default=None, max_length=80)
    actions: list[str] = Field(default_factory=lambda: ["diagnosis", "farm_context", "research"])
    gps: GPS | None = None
    context: Context


class TranslateRequest(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=50)
    source: str = "auto"
    target: Lang
    protect: list[str] = Field(default_factory=list, max_length=50)

    @field_validator("texts")
    @classmethod
    def _bounded(cls, v):
        if any(len(t) > 5000 for t in v):
            raise ValueError("text too long (max 5000 characters each)")
        return v


class TranslateResponse(BaseModel):
    texts: list[str]
    provider: str | None
    detected: str | None = None
    warning: str | None = None


# ---- responses ------------------------------------------------------------------------
class ChartPoint(BaseModel):
    t: str
    v: float
    min: float | None = None
    max: float | None = None


class ChartSegment(BaseModel):
    start: str
    end: str
    status: str


class Chart(BaseModel):
    id: str
    type: Literal["line", "bar", "coverage", "gauge"]
    title: str
    sensor: str | None = None
    unit: str | None = None
    source_call: str | None = None
    points: list[ChartPoint] | None = None
    segments: list[ChartSegment] | None = None
    value: float | None = None
    band: dict[str, Any] | None = None


class Display(BaseModel):
    headline: str = ""
    notes: list[str] = Field(default_factory=list, max_length=3)
    charts: list[Chart] = Field(default_factory=list, max_length=2)
    badges: list[str] = Field(default_factory=list)
    advice: str | None = Field(default=None, max_length=280)
    follow_ups: list[str] = Field(default_factory=list, max_length=2)


class Observation(BaseModel):
    id: str
    sensor: str
    stat: str
    value: float | None
    unit: str
    count: int | None = None
    basis: Literal["windows_weighted", "raw", "latest", "coverage", "mixed"]
    start: str | None = None
    end: str | None = None
    source_call: str


class CoverageItem(BaseModel):
    sensor: str
    status: str
    start: str
    end: str
    readings: int = 0
    expected: int = 0


class Source(BaseModel):
    id: str
    kind: Literal["web", "policy", "knowledge"]
    title: str
    url: str | None = None
    domain: str | None = None
    as_of: str | None = None


class TraceItem(BaseModel):
    call_id: str
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    status: str
    ms: int = 0
    summary: str = ""


class Details(BaseModel):
    trace: list[TraceItem] = Field(default_factory=list)
    provider: dict[str, Any] = Field(default_factory=dict)
    planner: dict[str, Any] = Field(default_factory=dict)
    translation: dict[str, Any] = Field(default_factory=dict)
    english_message: str | None = None
    english_answer: str | None = None
    latency_ms: int = 0
    warnings: list[str] = Field(default_factory=list)
    extra: dict[str, Any] = Field(default_factory=dict)


class AgentAResponse(BaseModel):
    request_id: str | None = None
    status: Status
    reason: str | None = None
    language: Lang = "en"
    display: Display
    observations: list[Observation] = Field(default_factory=list)
    coverage: list[CoverageItem] = Field(default_factory=list)
    sources: list[Source] = Field(default_factory=list)
    answer_text: str = ""
    details: Details = Field(default_factory=Details)


class Visual(BaseModel):
    is_plant: bool = True
    plant: str | None = None
    health_status: Literal["healthy", "unhealthy", "uncertain"] = "uncertain"
    diagnosis: str | None = None
    issue_categories: list[str] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    severity: Literal["low", "moderate", "high", "unknown"] = "unknown"
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    image_quality: Literal["good", "fair", "poor"] = "fair"
    differential: list[str] = Field(default_factory=list)
    raw_observations: dict[str, str] | None = None
    top_candidates: list[dict[str, Any]] = Field(default_factory=list)
    is_confused: bool = False
    uncertainty_reason: str | None = None
    recommended_capture: list[str] = Field(default_factory=list)
    hybrid_mode: str | None = None


class Environment(BaseModel):
    observations: list[Observation] = Field(default_factory=list)
    coverage: list[CoverageItem] = Field(default_factory=list)
    note: str = ""


class Research(BaseModel):
    remedies: list[dict[str, Any]] = Field(default_factory=list)
    verification: list[dict[str, Any]] = Field(default_factory=list)
    sources: list[Source] = Field(default_factory=list)


class AgentBResponse(BaseModel):
    request_id: str | None = None
    status: Status
    reason: str | None = None
    language: Lang = "en"
    display: Display
    visual: Visual | None = None
    environment: Environment = Field(default_factory=Environment)
    research: Research = Field(default_factory=Research)
    details: Details = Field(default_factory=Details)
