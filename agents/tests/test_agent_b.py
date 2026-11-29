"""Agent B end to end: scripted VLM + real Postgres views + stub search."""

import json

import pytest

from gaia_agents.graph.agent_b import run_agent_b
from gaia_agents.llm.base import ChatResult
from gaia_agents.schemas import AgentBResponse, DiagnosePayload
from gaia_agents.tools.second_opinion import make_second_opinion_tool
from gaia_agents.translate.service import TranslationService
from gaia_agents.vision.classifier import ClassifierResult
from gaia_agents.vision.vlm import ImageRejected, normalise, prepare_image

from .conftest import FARM, NOW, FakeSearch, ScriptedLLM, jpeg_bytes, make_services, make_settings
from .test_tools import FakeGemini

UNHEALTHY = {"is_plant": True, "plant": "Tomato", "health_status": "unhealthy", "diagnosis": "Early blight",
             "issue_categories": ["fungal", "disease", "nonsense"], "evidence": ["concentric brown rings on lower leaves",
             "yellow halo around spots"], "assumptions": ["lower leaves are older"], "differential": ["Septoria leaf spot"],
             "severity": "moderate", "confidence": 0.8, "image_quality": "good"}
HEALTHY = {**UNHEALTHY, "health_status": "healthy", "diagnosis": None, "evidence": ["uniform green leaves"],
           "confidence": 0.9}
HITS = [{"title": "Early blight in tomato - TNAU", "url": "https://tnau.ac.in/eb",
         "snippet": "Remove infected leaves and apply copper-based fungicide for early blight."},
        {"title": "Blog", "url": "https://blog.example.com/x", "snippet": "tomato tips"}]
REMEDIES = ChatResult('{"remedies": [{"text": "Remove infected leaves", "source": "W1"}, '
                      '{"text": "Spray 500 ml per litre of copper fungicide", "source": "W1"}, '
                      '{"text": "Invented option", "source": "W99"}]}')
IMG = jpeg_bytes((640, 480))


def payload(actions=None, language="en", **kw):
    return DiagnosePayload.model_validate({
        "request_id": "d1", "language": language, "crop_hint": kw.pop("crop_hint", "tomato"),
        "actions": actions or ["diagnosis", "farm_context", "research"],
        "context": {"farm_id": FARM, "farm": {"name": "Secret Farm", "district": "Pune", "state": "Maharashtra"}}, **kw})


def vlm(*outputs):
    return ScriptedLLM(planner=[o if isinstance(o, ChatResult) else ChatResult(json.dumps(o)) for o in outputs])


async def test_unhealthy_photo_full_flow_keeps_visual_and_environment_separate(provider):
    llm = vlm(UNHEALTHY, REMEDIES)
    out = await run_agent_b(make_services(provider, llm, search=FakeSearch(HITS)), payload(), IMG, now=NOW)
    r = AgentBResponse.model_validate(out)
    assert r.status == "ok" and r.visual.health_status == "unhealthy"
    assert r.visual.diagnosis == "Possible early blight"  # phrased as a possibility, enforced in code
    assert r.visual.issue_categories == ["fungal", "disease"] and r.visual.confidence == 0.8
    assert r.display.headline == "Tomato: possible problem" and r.display.notes[0] == "Confidence about 80% (rough indicator)"
    assert len(r.display.notes) <= 3 and "Farm conditions are context only, not proof of cause" in r.display.notes
    assert r.display.charts[0].type == "gauge" and r.display.charts[0].value == 80.0
    assert {"ai_vision", "farm_data", "web"} <= set(r.display.badges)
    # environment is separate real data with the 'not causation' note; visual evidence has no sensor facts
    assert r.environment.observations and r.environment.coverage and "not proof of cause" in r.environment.note
    assert not any("%" in e or "humidity" in e.lower() for e in r.visual.evidence)
    # remedies: only source-backed, dose-free options; invented source ids are dropped
    assert [x["text"] for x in r.research.remedies] == ["Remove infected leaves"]
    assert r.research.verification and r.research.sources and r.research.sources[0].kind == "web"
    assert "Possible early blight" in (r.display.advice or "") and "500 ml" not in (r.display.advice or "")
    tools = [t.tool for t in r.details.trace]
    assert tools == ["farm_context", "remedy_research", "treatment_verification"]


async def test_vlm_prompt_has_image_and_no_farm_data(provider):
    llm = vlm(UNHEALTHY, REMEDIES)
    await run_agent_b(make_services(provider, llm, search=FakeSearch(HITS)), payload(), IMG, now=NOW)
    first = llm.calls[0]
    assert first["json_mode"] is True
    blob = json.dumps(first["messages"])
    assert "data:image/jpeg;base64," in blob and "Secret Farm" not in blob and "Pune" not in blob and FARM not in blob
    assert "The farmer says the crop is: tomato" in blob  # crop hint is the only extra context


async def test_healthy_clear_photo_skips_farm_context(provider):
    llm = vlm(HEALTHY)
    out = await run_agent_b(make_services(provider, llm), payload(), IMG, now=NOW)
    assert out["status"] == "ok" and out["visual"]["health_status"] == "healthy" and out["visual"]["diagnosis"] is None
    assert out["details"]["trace"] == [] and out["details"]["extra"]["decision"]["need_context"] is False
    assert out["details"]["extra"]["decision"]["context_skipped_reason"] == "photo looks healthy and clear"
    assert out["environment"]["observations"] == [] and "farm_data" not in out["display"]["badges"]
    assert out["display"]["advice"] == "No clear problem is visible. Keep monitoring the crop regularly."


async def test_actions_control_what_runs(provider):
    llm = vlm(UNHEALTHY)
    out = await run_agent_b(make_services(provider, llm, search=FakeSearch(HITS)), payload(actions=["diagnosis"]), IMG, now=NOW)
    assert out["status"] == "ok" and out["details"]["trace"] == [] and out["research"]["remedies"] == []


async def test_poor_photo_is_uncertain_with_capped_confidence_and_retake_advice(provider):
    flat = jpeg_bytes((640, 480), noise=False)
    llm = vlm({**UNHEALTHY, "confidence": 0.95, "health_status": "healthy", "image_quality": "good"})
    out = await run_agent_b(make_services(provider, llm), payload(actions=["diagnosis"]), flat, now=NOW)
    v = out["visual"]
    assert v["image_quality"] == "poor" and v["confidence"] <= 0.5 and v["health_status"] == "uncertain"
    assert "Retake a sharp close-up" in out["display"]["advice"] and "Take a clearer photo" in out["display"]["follow_ups"]
    assert out["details"]["image"]["quality"] == "poor" if "image" in out["details"] else True
    assert out["details"]["extra"]["image"]["quality"] == "poor" and out["details"]["extra"]["decision"]["uncertain"]


async def test_non_plant_image(provider):
    llm = vlm({"is_plant": False, "plant": None, "health_status": "healthy", "diagnosis": "Looks fine", "confidence": 0.9,
               "evidence": [], "image_quality": "good"})
    out = await run_agent_b(make_services(provider, llm), payload(), IMG, now=NOW)
    v = out["visual"]
    assert v["is_plant"] is False and v["health_status"] == "uncertain" and v["confidence"] <= 0.2 and v["diagnosis"] is None
    assert "does not look like a plant photo" in out["display"]["advice"] and out["details"]["trace"] == []


async def test_second_opinion_only_when_uncertain_and_cloud_allowed(provider):
    gem = FakeGemini()
    s = make_services(provider, vlm({**UNHEALTHY, "confidence": 0.4}),
                      settings=make_settings(llm_router_mode="primary_with_fallback", gemini_api_key="k", gemini_model="m"))
    s.gemini = gem
    s.registry._tools["gemini_second_opinion"] = make_second_opinion_tool(gem)
    out = await run_agent_b(s, payload(actions=["diagnosis"]), IMG, now=NOW)
    assert "cloud_fallback" in out["display"]["badges"] and out["details"]["extra"]["second_opinion"]["plant"] == "tomato"
    sent = json.dumps(gem.sent)
    assert "Secret Farm" not in sent and "Pune" not in sent and "tomato" not in gem.sent[0][0]["content"][0]["text"]
    # confident result: no second opinion call
    gem2 = FakeGemini()
    s2 = make_services(provider, vlm({**UNHEALTHY, "confidence": 0.9}),
                       settings=make_settings(gemini_api_key="k", gemini_model="m"))
    s2.gemini = gem2
    s2.registry._tools["gemini_second_opinion"] = make_second_opinion_tool(gem2)
    await run_agent_b(s2, payload(actions=["diagnosis"]), IMG, now=NOW)
    assert gem2.sent == []
    # primary_only mode: cloud is never used
    gem3 = FakeGemini()
    s3 = make_services(provider, vlm({**UNHEALTHY, "confidence": 0.3}), mode="primary_only",
                       settings=make_settings(llm_router_mode="primary_only", gemini_api_key="k", gemini_model="m"))
    s3.gemini = gem3
    s3.registry._tools["gemini_second_opinion"] = make_second_opinion_tool(gem3)
    await run_agent_b(s3, payload(actions=["diagnosis"]), IMG, now=NOW)
    assert gem3.sent == []


async def test_invalid_json_gets_one_self_repair(provider):
    llm = vlm(ChatResult("Sure! The plant looks sick."), HEALTHY)
    out = await run_agent_b(make_services(provider, llm), payload(actions=["diagnosis"]), IMG, now=NOW)
    assert out["status"] == "ok" and out["visual"]["health_status"] == "healthy"
    assert out["details"]["extra"]["route_extra"]["repaired"] is True and len(llm.calls) == 2
    assert llm.calls[1]["messages"][-1]["content"].startswith("That was not valid JSON")


async def test_unreadable_after_repair_is_uncertain_not_invented(provider):
    out = await run_agent_b(make_services(provider, vlm(ChatResult("nope"), ChatResult("still nope"))),
                            payload(actions=["diagnosis"]), IMG, now=NOW)
    assert out["status"] == "ok" and out["visual"]["health_status"] == "uncertain" and out["visual"]["confidence"] == 0.0
    assert out["details"]["extra"]["route_extra"]["parse_failed"] is True


async def test_vision_model_unavailable(provider):
    out = await run_agent_b(make_services(provider, ScriptedLLM(healthy=False), mode="primary_only"), payload(), IMG, now=NOW)
    assert out["status"] == "unavailable" and out["reason"] == "vision_model_unavailable" and out["visual"] is None


@pytest.mark.parametrize("data,code", [(b"", "empty_image"), (b"not an image at all", "not_an_image"),
                                       (jpeg_bytes((40, 40)), "image_too_small")])
async def test_bad_images_rejected_before_any_model_call(provider, data, code):
    llm = vlm(UNHEALTHY)
    out = await run_agent_b(make_services(provider, llm), payload(), data, now=NOW)
    assert out["status"] == "error" and out["reason"] == f"image_rejected:{code}" and llm.calls == []
    assert out["display"]["headline"] == "The photo could not be used"


def test_prepare_image_resizes_and_scores_quality():
    p = prepare_image(jpeg_bytes((2400, 1800)))
    assert max(p.width, p.height) == 1280 and p.quality == "good"
    assert prepare_image(jpeg_bytes((300, 200))).quality in ("fair", "good")
    with pytest.raises(ImageRejected):
        prepare_image(b"GIF89a" + b"0" * 50)


def test_normalise_enforces_invariants():
    v = normalise({"is_plant": True, "health_status": "unhealthy", "diagnosis": "Leaf curl virus", "confidence": 7,
                   "severity": "extreme", "image_quality": "weird", "evidence": "not a list"}, "fair")
    assert v.confidence == 1.0 and v.severity == "unknown" and v.diagnosis == "Possible leaf curl virus"
    assert v.evidence == [] and v.image_quality == "fair"
    v2 = normalise({"health_status": "healthy", "diagnosis": "Blight", "confidence": 0.9}, "poor")
    assert v2.health_status == "uncertain" and v2.confidence == 0.5 and v2.diagnosis is None


class FakeClassifier:
    name = "convnext"

    def predict(self, image):
        return ClassifierResult("Tomato___Early_blight", 0.91, [("Tomato___Early_blight", 0.91)])


async def test_optional_classifier_hint_is_used_when_configured(provider):
    llm = vlm(UNHEALTHY)
    s = make_services(provider, llm)
    s.classifier = FakeClassifier()
    out = await run_agent_b(s, payload(actions=["diagnosis"]), IMG, now=NOW)
    assert "Tomato___Early_blight (p=0.91)" in json.dumps(llm.calls[0]["messages"])
    assert out["details"]["extra"]["classifier"]["label"] == "Tomato___Early_blight"
    off = await run_agent_b(make_services(provider, vlm(UNHEALTHY)), payload(actions=["diagnosis"]), IMG, now=NOW)
    assert off["details"]["extra"]["classifier"] == {"enabled": False, "reason": "not_configured"}


def test_classifier_disabled_without_path_or_dependencies(tmp_path):
    from gaia_agents.vision.classifier import load_classifier

    assert load_classifier(None) == (None, "not_configured")
    assert load_classifier(str(tmp_path / "missing")) == (None, "classifier_path_not_found")
    clf, reason = load_classifier(str(tmp_path))  # exists, but torch/transformers are not installed here
    assert clf is None and reason in ("classifier_dependency_missing", "classifier_load_failed")


class HiStub:
    name = "azure"

    def available(self):
        return True

    async def translate(self, texts, source, target):
        return [f"HI:{t}" for t in texts], None


async def test_hindi_output_is_localised(provider):
    settings = make_settings(translate_providers="azure")
    tr = TranslationService(settings, adapters={"azure": HiStub()})
    out = await run_agent_b(make_services(provider, vlm(UNHEALTHY, REMEDIES), search=FakeSearch(HITS), translator=tr, settings=settings),
                            payload(language="hi"), IMG, now=NOW)
    assert out["display"]["headline"] == "Tomato: संभावित समस्या"
    assert out["display"]["notes"][0] == "भरोसा लगभग 80% (मोटा संकेत)" and "संदर्भ" in out["display"]["notes"][-1]
    assert out["display"]["advice"].startswith("HI:") and "translated" in out["display"]["badges"]
    assert out["visual"]["diagnosis"] == "Possible early blight"  # canonical English kept in the structured data
