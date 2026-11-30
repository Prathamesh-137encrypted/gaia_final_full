"""Tests for Step 9: Hybrid Agent B pipeline (Stage 1 ConvNeXt + Stage 2 QLoRA wrapper, thresholds, semaphore, contracts)."""

from __future__ import annotations

import asyncio
from pathlib import Path
import threading
import time

from PIL import Image

from gaia_agents.capabilities import collect, reset_probe_cache
from gaia_agents.graph.agent_b import run_agent_b
from gaia_agents.llm.base import ChatResult
from gaia_agents.schemas import AgentBResponse, DiagnosePayload
from gaia_agents.vision.classifier import load_classifier
from gaia_agents.vision.hybrid_engine import HybridVisionEngine, HybridVisionUnavailable

from .conftest import FARM, NOW, FakeSearch, ScriptedLLM, jpeg_bytes, make_services, make_settings


class _StubStage1:
    name = "convnext_maharashtra"

    def __init__(self, candidates, top1_prob, margin):
        self.candidates = candidates
        self.top1_prob = top1_prob
        self.margin = margin
        self.calls = 0

    def predict_candidates(self, image: Image.Image, crop_hint: str | None = None, top_k: int = 3):  # noqa: ARG002
        self.calls += 1
        return {
            "resolved_crop": crop_hint or self.candidates[0]["plant"],
            "candidates": self.candidates[:top_k],
            "top1_prob": self.top1_prob,
            "margin": self.margin,
        }


def _vlm_json(
    plant: str = "Tomato",
    health: str = "unhealthy",
    diagnosis: str = "Early blight of tomato",
    is_plant: bool = True,
) -> dict:
    return {
        "raw_observations": {
            "leaf_shape": "pinnately compound deeply serrated tomato leaflets",
            "lesion_color": "dark brown necrotic spots with yellow halos",
            "lesion_texture_and_elevation": "flat dry necrotic lesions",
            "pattern_location": "concentric rings on lower leaflets",
        },
        "plant": plant,
        "health_status": health,
        "condition": "Early blight" if health == "unhealthy" else "Healthy",
        "possible_diagnosis": diagnosis,
        "issue_categories": ["fungal", "disease"] if health == "unhealthy" else [],
        "visible_evidence": ["Concentric brown rings with yellow halos on older leaflets"],
        "assumptions": ["Lower older leaves inspected first"],
        "differential": ["Septoria leaf spot"],
        "image_quality": "good",
        "is_plant": is_plant,
    }


def _payload(crop_hint: str | None = "tomato", actions=None):
    return DiagnosePayload.model_validate(
        {
            "request_id": "hb-1",
            "language": "en",
            "crop_hint": crop_hint,
            "actions": actions or ["diagnosis", "farm_context", "research"],
            "context": {"farm_id": FARM, "farm": {"name": "Private", "state": "Maharashtra", "district": "Pune"}},
        }
    )


async def test_hybrid_confident_unhealthy_keeps_contracts_and_separation(provider):
    cands = [
        {"class_id": "Tomato___Early_blight", "plant": "Tomato", "condition": "Early Blight",
         "health_status": "unhealthy", "probability": 0.91},
        {"class_id": "Tomato___Septoria_leaf_spot", "plant": "Tomato", "condition": "Septoria Leaf Spot",
         "health_status": "unhealthy", "probability": 0.06},
    ]
    clf = _StubStage1(cands, 0.91, 0.85)
    vlm_calls = 0

    def fake_vlm(model, proc, image, *, crop_hint, candidates, max_new_tokens):  # noqa: ARG001
        nonlocal vlm_calls
        vlm_calls += 1
        assert candidates == cands
        return {"raw_text": "{}", "parsed": _vlm_json(), "valid_json": True}

    settings = make_settings(vision_mode="hybrid_local")
    eng = HybridVisionEngine(settings, classifier=clf, vlm_model=object(), vlm_processor=object(), vlm_predict_fn=fake_vlm)
    llm = ScriptedLLM(chat=[ChatResult('{"remedies": [{"text": "Prune lower leaves", "source": "W1"}]}')])
    hits = [{"title": "Early blight - TNAU", "url": "https://tnau.ac.in/eb", "snippet": "Prune lower leaves promptly."}]
    svc = make_services(provider, llm, search=FakeSearch(hits), hybrid_engine=eng, settings=settings)

    out = await run_agent_b(svc, _payload(), jpeg_bytes((640, 480)), now=NOW)
    r = AgentBResponse.model_validate(out)
    assert r.status == "ok" and vlm_calls == 1 and clf.calls == 1
    assert r.visual is not None
    assert r.visual.hybrid_mode == "hybrid"
    assert r.visual.raw_observations is not None and "leaf_shape" in r.visual.raw_observations
    assert r.visual.top_candidates == cands
    assert r.visual.is_confused is False and r.visual.confidence == 0.91
    assert r.visual.diagnosis and r.visual.diagnosis.startswith("Possible ")
    assert r.environment.observations and "not proof of cause" in r.environment.note
    assert [x["text"] for x in r.research.remedies] == ["Prune lower leaves"]


async def test_hybrid_poor_image_short_circuits_vlm_and_gives_recapture(provider):
    cands = [
        {"class_id": "Tomato___Late_blight", "plant": "Tomato", "condition": "Late Blight",
         "health_status": "unhealthy", "probability": 0.55},
    ]
    clf = _StubStage1(cands, 0.55, 0.55)
    vlm_called = False

    def fake_vlm(*a, **k):
        nonlocal vlm_called
        vlm_called = True
        return {"raw_text": "{}", "parsed": _vlm_json(), "valid_json": True}

    settings = make_settings(vision_mode="hybrid_local")
    eng = HybridVisionEngine(settings, classifier=clf, vlm_model=object(), vlm_processor=object(), vlm_predict_fn=fake_vlm)
    svc = make_services(provider, ScriptedLLM(), hybrid_engine=eng, settings=settings)
    flat_img = jpeg_bytes((640, 480), noise=False)

    out = await run_agent_b(svc, _payload(actions=["diagnosis"]), flat_img, now=NOW)
    assert vlm_called is False
    v = out["visual"]
    assert v["health_status"] == "uncertain" and v["image_quality"] == "poor"
    assert v["uncertainty_reason"] and v["recommended_capture"]
    assert "Retake a sharp close-up" in out["display"]["advice"]


async def test_hybrid_confusion_margin_triggers_uncertain_and_recapture(provider):
    cands = [
        {"class_id": "Tomato___Early_blight", "plant": "Tomato", "condition": "Early Blight",
         "health_status": "unhealthy", "probability": 0.72},
        {"class_id": "Tomato___Target_Spot", "plant": "Tomato", "condition": "Target Spot",
         "health_status": "unhealthy", "probability": 0.58},
    ]
    clf = _StubStage1(cands, 0.72, 0.14)  # above 0.70 conf, below 0.20 margin -> confused!
    settings = make_settings(vision_mode="hybrid_local", hybrid_conf_threshold=0.70, hybrid_margin_threshold=0.20)
    eng = HybridVisionEngine(
        settings,
        classifier=clf,
        vlm_model=object(),
        vlm_processor=object(),
        vlm_predict_fn=lambda *a, **k: {"raw_text": "{}", "parsed": _vlm_json(), "valid_json": True},
    )
    svc = make_services(provider, ScriptedLLM(), hybrid_engine=eng, settings=settings)

    out = await run_agent_b(svc, _payload(actions=["diagnosis"]), jpeg_bytes((640, 480)), now=NOW)
    v = out["visual"]
    assert v["health_status"] == "uncertain" and v["is_confused"] is True
    assert "too close" in v["uncertainty_reason"]
    assert len(v["recommended_capture"]) >= 1
    assert any("close-up" in tip.lower() or "10" in tip for tip in v["recommended_capture"])


async def test_hybrid_non_plant_and_auto_fallback_and_semaphore(provider):
    # 1) Non-plant response
    cands = [{"class_id": "Tomato___healthy", "plant": "Tomato", "condition": "Healthy", "health_status": "healthy", "probability": 0.8}]
    eng_np = HybridVisionEngine(
        make_settings(vision_mode="hybrid_local"),
        classifier=_StubStage1(cands, 0.8, 0.8),
        vlm_model=object(),
        vlm_processor=object(),
        vlm_predict_fn=lambda *a, **k: {"raw_text": "{}", "parsed": _vlm_json(is_plant=False, plant="Chair"), "valid_json": True},
    )
    svc_np = make_services(provider, ScriptedLLM(), hybrid_engine=eng_np, settings=make_settings(vision_mode="hybrid_local"))
    out_np = await run_agent_b(svc_np, _payload(actions=["diagnosis"]), jpeg_bytes((640, 480)), now=NOW)
    assert out_np["visual"]["is_plant"] is False and out_np["visual"]["confidence"] <= 0.2

    # 2) Single-lifecycle loading & GPU semaphore concurrency bound (max active = 1)
    active, max_active, loads = 0, 0, 0
    lock = threading.Lock()

    def count_load(adapter_dir, base_id, local_only, hf_home):  # noqa: ARG001
        nonlocal loads
        loads += 1
        return object(), object()

    def slow_vlm(*a, **k):
        nonlocal active, max_active
        with lock:
            active += 1
            max_active = max(max_active, active)
        time.sleep(0.05)
        with lock:
            active -= 1
        return {"raw_text": "{}", "parsed": _vlm_json(health="healthy", diagnosis=None), "valid_json": True}

    eng_sem = HybridVisionEngine(
        make_settings(vision_mode="hybrid_local", gpu_concurrency=1),
        classifier=_StubStage1(cands, 0.9, 0.85),
        vlm_loader=count_load,
        vlm_predict_fn=slow_vlm,
    )
    eng_sem._effective_adapter_dir = lambda: Path(".")
    svc_sem = make_services(provider, ScriptedLLM(), hybrid_engine=eng_sem, settings=make_settings(vision_mode="hybrid_local"))
    await asyncio.gather(
        run_agent_b(svc_sem, _payload(actions=["diagnosis"]), jpeg_bytes((640, 480)), now=NOW),
        run_agent_b(svc_sem, _payload(actions=["diagnosis"]), jpeg_bytes((640, 480)), now=NOW),
    )
    assert loads == 1 and max_active == 1

    # 3) Auto mode falls back to vision_router when HybridVisionUnavailable is raised
    def boom_loader(*a, **k):
        raise HybridVisionUnavailable("insufficient_vram", "4 GB limit")

    eng_fb = HybridVisionEngine(make_settings(vision_mode="auto"), classifier=_StubStage1(cands, 0.85, 0.8), vlm_loader=boom_loader)
    eng_fb._effective_adapter_dir = lambda: Path(".")
    svc_fb = make_services(
        provider,
        ScriptedLLM(planner=[ChatResult('{"is_plant": true, "plant": "Tomato", "health_status": "healthy", "confidence": 0.9, "evidence": ["green"], "image_quality": "good"}')]),
        hybrid_engine=eng_fb,
        settings=make_settings(vision_mode="auto"),
    )
    out_fb = await run_agent_b(svc_fb, _payload(actions=["diagnosis"]), jpeg_bytes((640, 480)), now=NOW)
    assert out_fb["status"] == "ok" and "hybrid_vision_unavailable:insufficient_vram" in out_fb["details"]["warnings"]

    reset_probe_cache()
    caps = await collect(svc_sem)
    assert caps["vision"]["hybrid"]["loaded"] is True and caps["agents"]["agent_b"] is True


def test_load_classifier_supports_pt_and_missing(tmp_path):
    assert load_classifier(str(tmp_path / "nope.pt")) == (None, "classifier_path_not_found")
