"""Shared pytest fixtures for GAIA Backend unit and API suites (no external DB required)."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path

import pytest
from PIL import Image

from app.config import Settings
from app.container import Container
from app.infrastructure.database.session import create_db_engine, create_test_schema
from app.knowledge.embeddings import EmbeddingModelInfo, EmbeddingProvider, l2_normalize


class DeterministicTestEmbedder(EmbeddingProvider):
    """Test-only deterministic embedder verifying vector dimension & normalization pipelines."""

    provider_name = "test_deterministic"

    def __init__(self, *, model: str = "test-embed", version: str = "1.0", dimensions: int = 8) -> None:
        self._info = EmbeddingModelInfo(
            provider="test_deterministic",
            model=model,
            version=version,
            dimensions=dimensions,
            distance="cosine",
            normalize_l2=True,
            configured=True,
        )

    def get_model_info(self) -> EmbeddingModelInfo:
        return self._info

    def _vec(self, text: str) -> list[float]:
        dim = self._info.dimensions or 8
        vec = [0.0] * dim
        for tok in text.lower().split():
            h = int.from_bytes(hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest(), "little")
            vec[h % dim] += 1.0 if (h & 1) == 0 else -1.0
        if all(v == 0.0 for v in vec):
            vec[0] = 1.0
        return l2_normalize(vec)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)


def make_png_bytes(size: tuple[int, int] = (64, 64), color: tuple[int, int, int] = (40, 140, 50)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def make_jpeg_bytes(size: tuple[int, int] = (64, 64), color: tuple[int, int, int] = (50, 120, 40)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="JPEG")
    return buf.getvalue()


@pytest.fixture()
def test_settings(tmp_path: Path) -> Settings:
    db_path = tmp_path / "test_gaia.db"
    media_dir = tmp_path / "media"
    return Settings(
        gaia_env="test",
        scheduler_enabled=False,
        database_url=f"sqlite:///{db_path.as_posix()}",
        media_storage_path=media_dir,
        agent_engine_url="http://mock-agent-engine.local",
        agent_engine_auth_token="test-engine-token",
        device_auth_enabled=True,
        dev_auth_enabled=True,
        auth_token_secret="test-jwt-hmac-secret",
        sensor_window_minutes=15,
        ingest_grace_seconds=90,
        default_timezone="Asia/Kolkata",
    )


@pytest.fixture()
def test_container(test_settings: Settings) -> Container:
    engine = create_db_engine(test_settings)
    create_test_schema(engine)
    container = Container.build(test_settings, engine=engine)
    try:
        yield container
    finally:
        container.stop_background()
        engine.dispose()


def valid_agent_b_payload(
    *,
    request_id: str = "diag_req_1",
    status: str = "completed",
    language: str = "en",
    plant: str = "Cotton",
    condition: str = "Bacterial Blight",
    warnings: list[str] | None = None,
    unavailable_tools: list[str] | None = None,
) -> dict:
    return {
        "request_id": request_id,
        "session_id": "sess_1",
        "agent_id": "agent_b",
        "status": status,
        "stage": status,
        "language": language,
        "image_sha256": "a" * 64,
        "hybrid_mode": "hybrid",
        "classifier_available": True,
        "canonical_diagnosis": {
            "raw_observations": {
                "leaf_shape": "palmate cotton leaf",
                "lesion_color": "dark angular brown lesions",
                "lesion_texture_and_elevation": "water-soaked",
                "pattern_location": "interveinal",
            },
            "plant": plant,
            "health_status": "unhealthy",
            "condition": condition,
            "possible_diagnosis": f"Possible {plant} {condition}",
            "issue_categories": ["bacterial", "foliar"],
            "visible_evidence": ["Angular water-soaked leaf lesions"],
            "assumptions": ["Vein-delimited spread observed"],
            "differential": ["Alternaria Leaf Spot"],
            "image_quality": "good",
            "is_confused": False,
            "confidence": 0.91,
            "score_type": "model_score",
            "confidence_caveat": "Model score only; verify with KVK.",
            "top_candidates": [
                {
                    "class_id": "Cotton___Bacterial_Blight",
                    "plant": plant,
                    "condition": condition,
                    "health_status": "unhealthy",
                    "probability": 0.91,
                    "score_type": "model_score",
                }
            ],
            "uncertainty_reason": None,
            "recommended_capture": [],
            "quality_metrics": {
                "image_quality": "good",
                "is_acceptable": True,
                "blur_score": 250.0,
                "brightness": 120.0,
                "contrast": 48.0,
                "issues": [],
                "tips": [],
            },
            "is_plant": True,
            "terminal_hint": "completed",
            "hybrid_mode": "hybrid",
            "classifier_available": True,
            "crop_hint_applied": plant,
            "image_sha256": "a" * 64,
            "image_width": 64,
            "image_height": 64,
            "timings": {"validate_ms": 2.0, "inference_ms": 110.0, "total_ms": 112.0},
        },
        "overview": {
            "language": language,
            "plant": plant,
            "health_status": "unhealthy",
            "condition": condition,
            "possible_diagnosis": f"Possible {plant} {condition}",
            "confidence": 0.91,
            "score_type": "model_score",
            "confidence_caveat": "Model score only; verify with KVK.",
            "image_quality": "good",
            "summary": f"{plant}: Possible {plant} {condition}.",
            "treatment_highlights": ["Remove heavily infected leaves and avoid overhead irrigation."],
            "top_candidates": [],
            "recommended_capture": [],
            "features": {
                "second_opinion": False,
                "farm_context": True,
                "weather": False,
                "nearby_shops": False,
                "research": True,
                "translation": language != "en",
            },
        },
        "visual_observations": {
            "leaf_shape": "palmate cotton leaf",
            "lesion_color": "dark angular brown lesions",
            "lesion_texture_and_elevation": "water-soaked",
            "pattern_location": "interveinal",
        },
        "evidence": ["Angular water-soaked leaf lesions"],
        "assumptions": ["Vein-delimited spread observed"],
        "differential": ["Alternaria Leaf Spot"],
        "gemini_second_opinion": None,
        "farm_context": {"sensor_observations": {"series": [{"sensor_name": "humidity", "mean_value": 82.0}]}},
        "weather": None,
        "remedy_research": {"cultural_and_sanitation": ["Remove infected leaves"]},
        "treatment_verification": {"verified_items": ["Remove infected leaves"]},
        "web_search": None,
        "nearby_shops": None,
        "sources": [
            {
                "source_id": "src_1",
                "title": "ICAR Cotton Bacterial Blight Advisory",
                "url": "https://example.org/cotton-blight",
                "domain": "example.org",
                "source_type": "web",
                "verified_label": True,
                "untrusted_reference": False,
            }
        ],
        "tool_summary": {
            "total_calls": 2,
            "succeeded": ["farm_context", "remedy_research"],
            "unavailable": unavailable_tools or [],
            "skipped": [],
            "empty": [],
            "failed": [],
        },
        "tool_trace": [
            {
                "tool_name": "farm_context",
                "purpose_code": "correlate_farm",
                "status": "success",
                "reason_code": None,
                "started_at": "2026-11-28T10:00:00Z",
                "ended_at": "2026-11-28T10:00:01Z",
                "duration_ms": 100.0,
                "sanitized_error": None,
            }
        ],
        "translation_status": "applied" if language != "en" else "not_requested",
        "warnings": warnings or [],
        "unavailable_tools": unavailable_tools or [],
        "timings": {"total_ms": 420.0},
    }


def valid_agent_a_payload(
    *,
    request_id: str = "agent_a_req_1",
    session_id: str = "sess_a_1",
    mode: str = "query_my_farm",
    language: str = "mr",
    status: str = "completed",
    answer: str = "काल सरासरी मातीतील ओलावा ४२.५ % होता.",
    warnings: list[str] | None = None,
    unavailable_integrations: list[str] | None = None,
) -> dict:
    return {
        "request_id": request_id,
        "session_id": session_id,
        "agent_id": "agent_a",
        "status": status,
        "mode": mode,
        "language": language,
        "answer": answer,
        "retrieved_measurements_summary": "soil_moisture: avg=42.5 %, readings=4, status=ok",
        "interpretation": "Soil moisture remained adequate.",
        "key_findings": ["Average soil moisture was 42.5%."],
        "relevant_numerical_observations": [
            {
                "sensor_name": "soil_moisture",
                "mean_value": 42.5,
                "min_value": 41.0,
                "max_value": 44.0,
                "reading_count": 4,
                "unit": "%",
                "quality_status": "ok",
                "source": "sql_telemetry",
            }
        ],
        "sensor_coverage": {"overall_status": "ok"},
        "sources": [],
        "tools_invoked": ["farm_telemetry_query"],
        "tools_skipped": ["web_search"],
        "unavailable_integrations": unavailable_integrations or [],
        "execution_trace": [
            {
                "tool_name": "farm_telemetry_query",
                "purpose_code": "sql_farm_telemetry",
                "status": "success",
                "reason_code": None,
                "started_at": "2026-11-28T10:00:00Z",
                "ended_at": "2026-11-28T10:00:01Z",
                "duration_ms": 45.0,
                "sanitized_error": None,
            }
        ],
        "text_generation_status": "unavailable" if status == "unavailable" else "applied",
        "translation_status": "applied" if language != "en" and status == "completed" else "not_requested",
        "warnings": warnings or [],
        "timings": {"total_ms": 110.0},
    }
