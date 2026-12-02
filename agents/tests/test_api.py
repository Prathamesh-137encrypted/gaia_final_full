import json

import httpx
import pytest
from fastapi.testclient import TestClient

from gaia_agents import capabilities
from gaia_agents.config import Settings
from gaia_agents.llm.base import ChatResult
from gaia_agents.main import create_app
from gaia_agents.tools.weather import Geo
from gaia_agents.translate.service import TranslationService

from .conftest import (FARM, FakeEmbedder, FakeSearch, ScriptedLLM, jpeg_bytes, make_services, make_settings,
                       mock_client_factory, tool_call)
from .test_agent_a import HUM, PLAN_FARM, calls
from .test_agent_b import HEALTHY, UNHEALTHY

H = {"Authorization": "Bearer test-key"}
BODY = {"request_id": "r1", "message": "What was my average humidity?", "language": "en", "history": [],
        "context": {"farm_id": FARM, "farm": {"state": "Maharashtra", "district": "Pune"}}}


def client_for(services, **kw):
    return TestClient(create_app(services.settings, services), **kw)


@pytest.fixture
def svc(provider):
    llm = ScriptedLLM(planner=[PLAN_FARM], chat=[calls(tool_call("farm_telemetry_query", HUM)), ChatResult("Looks fine.")])
    return make_services(provider, llm)


# ------------------------------------------------------------------ auth
def test_health_is_open_everything_else_needs_the_service_key(svc):
    c = client_for(svc)
    assert c.get("/health").json()["status"] == "ok"
    for method, path in (("get", "/readiness"), ("get", "/capabilities"), ("post", "/internal/v1/agent-a/chat"),
                         ("post", "/internal/v1/agent-b/diagnose"), ("post", "/internal/v1/translate")):
        assert getattr(c, method)(path).status_code == 401, path
        assert getattr(c, method)(path, headers={"Authorization": "Bearer wrong"}).status_code == 401
        assert getattr(c, method)(path, headers={"Authorization": "Basic test-key"}).status_code == 401
    assert c.get("/readiness", headers=H).status_code == 200


def test_unconfigured_service_key_refuses_all_requests(provider):
    s = make_services(provider, ScriptedLLM(), settings=make_settings(service_key=None))
    c = client_for(s)
    assert c.post("/internal/v1/agent-a/chat", json=BODY, headers=H).status_code == 503
    assert c.get("/health").status_code == 200


def test_docs_and_openapi_are_not_exposed(svc):
    c = client_for(svc)
    assert c.get("/docs").status_code == 404 and c.get("/openapi.json").status_code == 404


# ------------------------------------------------------------------ agent A
def test_agent_a_json_response_shape(svc):
    body = {**BODY, "message": "What was my average humidity between 07:00 and 07:10?"}
    r = client_for(svc).post("/internal/v1/agent-a/chat", json=body, headers=H)
    assert r.status_code == 200
    j = r.json()
    assert set(j) == {"request_id", "status", "reason", "language", "display", "observations", "coverage", "sources",
                      "answer_text", "details"}
    assert j["request_id"] == "r1" and j["status"] in ("ok", "partial")
    assert set(j["display"]) == {"headline", "notes", "charts", "badges", "advice", "follow_ups"}


def test_agent_a_sse_stream_emits_stages_then_final(svc):
    c = client_for(svc)
    with c.stream("POST", "/internal/v1/agent-a/chat", json=BODY, headers={**H, "Accept": "text/event-stream"}) as r:
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        raw = "".join(r.iter_text())
    events = [(blk.split("\n")[0][7:], json.loads(blk.split("\n")[1][6:])) for blk in raw.strip().split("\n\n")]
    names = [e for e, _ in events]
    assert names[0] == "stage" and names[-1] == "final" and names.count("final") == 1
    stages = [d["name"] for e, d in events if e == "stage"]
    assert stages[0] == "planning" and set(stages) <= {"translating", "planning", "querying", "searching", "writing"}
    assert all(d["label"] for e, d in events if e == "stage")
    assert events[-1][1]["status"] in ("ok", "partial") and events[-1][1]["request_id"] == "r1"


def test_agent_a_sse_error_event_when_internal_error(provider, monkeypatch):
    from gaia_agents.graph import agent_a

    async def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(agent_a.planner, "plan", boom)
    c = client_for(make_services(provider, ScriptedLLM()))
    with c.stream("POST", "/internal/v1/agent-a/chat", json=BODY, headers={**H, "Accept": "text/event-stream"}) as r:
        raw = "".join(r.iter_text())
    assert "event: error" in raw and "internal_error" in raw and "event: final" not in raw


@pytest.mark.parametrize("patch", [{"language": "fr"}, {"message": ""}, {"message": "x" * 2001}, {"context": {}},
                                   {"context": {"farm_id": ""}}, {"history": [{"role": "system", "content": "x"}]}])
def test_agent_a_validation(svc, patch):
    assert client_for(svc).post("/internal/v1/agent-a/chat", json={**BODY, **patch}, headers=H).status_code == 422


def test_history_is_trimmed_to_six_turns(provider):
    llm = ScriptedLLM(planner=[ChatResult('{"groups": [], "reason": ""}')], chat=[ChatResult("ok.")])
    hist = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"m{i}"} for i in range(10)]
    client_for(make_services(provider, llm)).post("/internal/v1/agent-a/chat", json={**BODY, "history": hist}, headers=H)
    roles = [m["content"] for m in llm.calls[1]["messages"] if m["role"] != "system"]
    assert roles == ["m4", "m5", "m6", "m7", "m8", "m9", BODY["message"]]


def test_agent_a_request_timeout_returns_error_status(provider):
    class Slow(ScriptedLLM):
        async def chat(self, *a, **k):
            import asyncio

            await asyncio.sleep(2)
            return ChatResult("late")

    s = make_services(provider, Slow(), settings=make_settings(request_timeout_s=0.2))
    j = client_for(s).post("/internal/v1/agent-a/chat", json=BODY, headers=H).json()
    assert j["status"] == "error" and j["reason"] == "timeout"


# ------------------------------------------------------------------ agent B
def _post_b(c, image, payload, headers=H):
    return c.post("/internal/v1/agent-b/diagnose", files={"image": ("leaf.jpg", image, "image/jpeg")},
                  data={"payload": json.dumps(payload)}, headers=headers)


PAYLOAD = {"request_id": "d1", "language": "en", "crop_hint": "tomato", "actions": ["diagnosis"],
           "context": {"farm_id": FARM}}


def test_agent_b_multipart(provider):
    s = make_services(provider, ScriptedLLM(planner=[ChatResult(json.dumps(HEALTHY))]))
    r = _post_b(client_for(s), jpeg_bytes((640, 480)), PAYLOAD)
    assert r.status_code == 200
    j = r.json()
    assert j["status"] == "ok" and j["visual"]["health_status"] == "healthy" and j["request_id"] == "d1"
    assert set(j) >= {"display", "visual", "environment", "research", "details"}


def test_agent_b_validation_and_limits(provider):
    s = make_services(provider, ScriptedLLM(planner=[ChatResult(json.dumps(UNHEALTHY))]),
                      settings=make_settings(max_upload_mb=1))
    c = client_for(s)
    assert c.post("/internal/v1/agent-b/diagnose", files={"image": ("a.jpg", b"x", "image/jpeg")},
                  data={"payload": "{not json"}, headers=H).status_code == 422
    assert _post_b(c, b"x", {"language": "xx", "context": {"farm_id": FARM}}).status_code == 422
    assert _post_b(c, b"x", {"context": {}}).status_code == 422
    assert _post_b(c, b"\0" * (2 * 1024 * 1024), PAYLOAD).status_code == 413
    bad = _post_b(c, b"not an image", PAYLOAD)
    assert bad.status_code == 200 and bad.json()["status"] == "error" and bad.json()["reason"].startswith("image_rejected")
    assert _post_b(c, jpeg_bytes(), {**PAYLOAD, "gps": {"lat": 999, "lon": 0}}).status_code == 422


# ------------------------------------------------------------------ translate endpoint
class Echo:
    name = "azure"

    def __init__(self):
        self.calls = []

    def available(self):
        return True

    async def translate(self, texts, source, target):
        self.calls.append((source, target))
        return [f"[{target}] {t}" for t in texts], None


def _translate_client(provider):
    echo = Echo()
    settings = make_settings(translate_providers="azure")
    s = make_services(provider, ScriptedLLM(), translator=TranslationService(settings, adapters={"azure": echo}), settings=settings)
    return client_for(s), echo


def test_translate_endpoint_auto_detects_and_protects_numbers(provider):
    c, echo = _translate_client(provider)
    r = c.post("/internal/v1/translate", json={"texts": ["कल की नमी 40.7% थी"], "source": "auto", "target": "en"}, headers=H)
    assert r.status_code == 200 and r.json()["detected"] == "hi" and r.json()["provider"] == "azure"
    assert "40.7%" in r.json()["texts"][0] and echo.calls == [("hi", "en")]
    r2 = c.post("/internal/v1/translate", json={"texts": ["Water the field"], "source": "auto", "target": "ta",
                                                "protect": ["field"]}, headers=H)
    assert r2.json()["detected"] == "en" and r2.json()["texts"][0].endswith("field") and echo.calls[-1] == ("en", "ta")


def test_translate_same_language_passthrough_and_validation(provider):
    c, echo = _translate_client(provider)
    r = c.post("/internal/v1/translate", json={"texts": ["Hello there friend"], "source": "auto", "target": "en"}, headers=H)
    assert r.json()["texts"] == ["Hello there friend"] and r.json()["provider"] is None and echo.calls == []
    assert c.post("/internal/v1/translate", json={"texts": ["x"], "target": "fr"}, headers=H).status_code == 422
    assert c.post("/internal/v1/translate", json={"texts": [], "target": "hi"}, headers=H).status_code == 422
    assert c.post("/internal/v1/translate", json={"texts": ["x"], "source": "zz", "target": "hi"}, headers=H).status_code == 422


def test_translate_without_provider_reports_warning(provider):
    s = make_services(provider, ScriptedLLM())
    r = client_for(s).post("/internal/v1/translate", json={"texts": ["Hello"], "source": "en", "target": "hi"}, headers=H)
    assert r.json()["texts"] == ["Hello"] and r.json()["provider"] is None and r.json()["warning"] == "translation_unavailable"


# ------------------------------------------------------------------ capabilities / readiness
class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


def _caps_services(provider, primary, embedder=None, geo_ok=True, search_ok=True):
    handler = (lambda r: httpx.Response(200, json={})) if geo_ok else (lambda r: httpx.Response(500))
    s = make_services(provider, primary, ScriptedLLM("gemini", "g-model", True), embedder=embedder or FakeEmbedder(),
                      search=FakeSearch(available=search_ok), geo=Geo(mock_client_factory(handler)))
    return s


def test_capabilities_shape_and_independent_flags(provider):
    capabilities.reset_probe_cache()
    s = _caps_services(provider, ScriptedLLM())
    j = client_for(s).get("/capabilities", headers=H).json()
    assert j["status"] == "ready" and j["agents"] == {"agent_a": True, "agent_b": True}
    assert j["llm"]["router_mode"] == "primary_with_fallback" and j["llm"]["primary"]["available"] is True
    assert j["llm"]["fallback"] == {"name": "gemini", "model": "g-model", "configured": True, "available": True}
    assert j["llm"]["allow_farm_context_cloud"] is False
    assert j["farm_db"]["connected"] and j["telemetry_sql"] and j["lexical_search"]
    assert j["embeddings"] == {"configured": True, "available": True, "model": "test-embed", "dim": 768}
    assert j["semantic_search"] is True and j["web_search"] == {"available": True, "provider": "fake"}
    assert j["policy_search"] and j["weather"] and j["nearby_shops"]
    assert j["translation"] == {"available": False, "provider": None}
    assert {"vision", "classifier"} <= set(j)


def test_db_connection_alone_never_makes_semantic_search_ready(provider):
    capabilities.reset_probe_cache()
    emb = FakeEmbedder(available=False, reason="embedding_model_not_configured")
    j = client_for(_caps_services(provider, ScriptedLLM(), emb)).get("/capabilities", headers=H).json()
    assert j["farm_db"]["connected"] and j["telemetry_sql"] and j["lexical_search"]
    assert j["embeddings"]["available"] is False and j["semantic_search"] is False


def test_running_process_does_not_make_agents_operational(provider):
    capabilities.reset_probe_cache()
    s = make_services(provider, ScriptedLLM(healthy=False), mode="primary_only")
    j = client_for(s).get("/capabilities", headers=H).json()
    assert j["agents"] == {"agent_a": False, "agent_b": False} and j["status"] == "down" and j["farm_db"]["connected"]
    rd = client_for(s).get("/readiness", headers=H).json()
    assert rd == {"status": "down", "agents": {"agent_a": False, "agent_b": False}, "primary_available": False,
                  "farm_connected": True, "gemini_key_present": False}  # no fallback configured in this scenario


def test_degraded_when_only_fallback_is_alive(provider):
    capabilities.reset_probe_cache()
    s = make_services(provider, ScriptedLLM(healthy=False), ScriptedLLM("gemini", "g", True))
    j = client_for(s).get("/capabilities", headers=H).json()
    assert j["status"] == "ready" and j["llm"]["primary"]["available"] is False and j["llm"]["fallback"]["available"]


def test_db_down_is_reported_and_telemetry_sql_off(provider):
    capabilities.reset_probe_cache()
    from gaia_agents.data.provider import PostgresViewProvider

    bad = PostgresViewProvider(make_settings(farm_database_url="postgresql://x:y@127.0.0.1:1/none"))
    j = client_for(make_services(bad, ScriptedLLM())).get("/capabilities", headers=H).json()
    assert j["farm_db"]["connected"] is False and j["telemetry_sql"] is False and j["lexical_search"] is False
    assert j["status"] == "degraded" and j["agents"]["agent_a"] is True  # diagnosis-only functionality survives
    bad.close()


def test_external_services_reported_unavailable_when_unreachable(provider):
    capabilities.reset_probe_cache()
    j = client_for(_caps_services(provider, ScriptedLLM(), geo_ok=False, search_ok=False)).get("/capabilities", headers=H).json()
    assert j["weather"] is False and j["nearby_shops"] is False
    assert j["web_search"]["available"] is False and j["policy_search"] is False


def test_capabilities_nearby_shops_falls_back_to_nominatim_probe(provider):
    capabilities.reset_probe_cache()
    def handler(req):
        if "overpass" in req.url.host:
            return httpx.Response(502)
        return httpx.Response(200, json={"status": 0, "message": "OK"})

    s = make_services(provider, ScriptedLLM(), ScriptedLLM("gemini", "g-model", True),
                      embedder=FakeEmbedder(), search=FakeSearch(), geo=Geo(mock_client_factory(handler)))
    j = client_for(s).get("/capabilities", headers=H).json()
    assert j["weather"] is True and j["nearby_shops"] is True


async def test_agent_a_readiness_recovers_when_llama_restarts_without_engine_restart(provider):
    capabilities.reset_probe_cache()
    clock = Clock()
    llm = ScriptedLLM(healthy=False)
    s = make_services(provider, llm, mode="primary_only")
    s.router._clock = clock
    assert (await capabilities.collect(s))["agents"]["agent_a"] is False
    llm.healthy = True  # llama-server comes back
    assert (await capabilities.collect(s))["agents"]["agent_a"] is False  # still inside the 15 s cache window
    clock.t += 16
    caps = await capabilities.collect(s)
    assert caps["agents"]["agent_a"] is True and caps["llm"]["primary"]["available"] is True
    llm.healthy = False
    clock.t += 16
    assert (await capabilities.collect(s))["agents"]["agent_a"] is False  # and it notices when it goes away again
