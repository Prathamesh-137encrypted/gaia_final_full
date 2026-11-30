"""Tests for unified Agent A additions: Ollama adapter, <think>/<tool_call> parsing, dosage guardrails, headers."""

from __future__ import annotations

import json

import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from gaia_agents.container import build_services
from gaia_agents.llm.base import ProviderError, from_langchain_result, strip_thinking
from gaia_agents.llm.ollama import OllamaProvider
from gaia_agents.main import create_app
from gaia_agents.tools.base import ToolRegistry
from gaia_agents.tools.web import make_web_tools

from .conftest import FARM, FakeSearch, ScriptedLLM, jpeg_bytes, make_services, make_settings, mock_client_factory
from .test_agent_a import HUM, PLAN_FARM, calls
from .test_agent_b import HEALTHY
from .test_tools import mkctx


def test_strip_thinking_and_recover_tool_calls():
    assert strip_thinking("<think>plan step 1</think>Final answer") == "Final answer"
    assert strip_thinking("Visible answer<think>truncated thought") == "Visible answer"

    msg = AIMessage(content='<think>choose tool</think><tool_call>{"name": "weather", "arguments": {"days": 3}}</tool_call>')
    res = from_langchain_result(msg)
    assert res.content == ""
    assert [(tc.name, tc.args) for tc in res.tool_calls] == [("weather", {"days": 3})]


async def test_ollama_provider_health_tools_and_thinking():
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3:4b"}]})
        if req.url.path == "/api/chat":
            seen["body"] = json.loads(req.content)
            return httpx.Response(
                200,
                json={
                    "message": {
                        "role": "assistant",
                        "content": "<think>internal reasoning</think>",
                        "tool_calls": [
                            {"id": "oc1", "function": {"name": "farm_telemetry_query", "arguments": {"sensor": "humidity"}}}
                        ],
                    },
                    "prompt_eval_count": 10,
                    "eval_count": 4,
                },
            )
        return httpx.Response(404)

    p = OllamaProvider(
        "http://127.0.0.1:11434",
        "qwen3:4b",
        client_factory=mock_client_factory(handler),
    )
    assert await p.health() is True
    res = await p.chat([{"role": "user", "content": "humidity?"}], tools=[{"type": "function", "function": {"name": "farm_telemetry_query"}}])
    assert seen["body"]["think"] is False
    assert seen["body"]["stream"] is False
    assert res.content == ""
    assert [(c.id, c.name, c.args) for c in res.tool_calls] == [("oc1", "farm_telemetry_query", {"sensor": "humidity"})]
    assert res.usage["total_tokens"] == 14


async def test_ollama_provider_loopback_policy_and_error_mapping():
    remote = OllamaProvider("https://remote.example.com", "qwen3:4b", local_only=True)
    assert remote.configured is False and await remote.health() is False

    err_p = OllamaProvider(
        "http://127.0.0.1:11434",
        "missing:tag",
        client_factory=mock_client_factory(lambda _r: httpx.Response(404, json={"error": "model not found"})),
    )
    with pytest.raises(ProviderError) as ei:
        await err_p.chat([{"role": "user", "content": "hi"}])
    assert ei.value.code == "model_not_found"


def test_container_selects_ollama_primary_when_configured(provider):
    s = make_settings(llm_primary_provider="ollama", ollama_model="qwen3:4b")
    svc = build_services(s, provider=provider)
    assert svc.router.primary is not None and svc.router.primary.name == "ollama"


async def test_treatment_verification_flags_dosage_and_phi_kvk():
    hits = [
        {"title": "Copper spray guide - TNAU", "url": "https://tnau.ac.in/cu",
         "snippet": "Copper oxychloride spray manages early blight in tomato."},
    ]
    reg = ToolRegistry(make_web_tools(FakeSearch(hits)))
    ctx = mkctx()
    res = await reg.execute(
        ctx,
        "treatment_verification",
        {"condition": "early blight", "crop": "tomato", "treatment": "Copper oxychloride 3 g/l spray"},
        "v1",
    )
    assert res.data["dosage_flagged"] is True
    assert "treatment_verification_dosage_unverified" in ctx.warnings
    assert any("KVK" in c for c in res.data["safety_cautions"])


def test_service_token_header_and_request_id_propagation(provider):
    from .conftest import tool_call

    llm = ScriptedLLM(planner=[PLAN_FARM], chat=[calls(tool_call("farm_telemetry_query", HUM)), ScriptedLLM().chat_queue or []])
    # Rebuild cleanly with explicit chat reply
    from gaia_agents.llm.base import ChatResult

    llm = ScriptedLLM(planner=[PLAN_FARM], chat=[calls(tool_call("farm_telemetry_query", HUM)), ChatResult("Looks fine.")])
    svc = make_services(provider, llm)
    c = TestClient(create_app(svc.settings, svc))

    assert c.get("/readiness", headers={"X-GAIA-Service-Token": "test-key"}).status_code == 200
    assert c.get("/readiness", headers={"X-GAIA-Service-Token": "wrong"}).status_code == 401
    assert c.get(
        "/readiness",
        headers={"Authorization": "Bearer test-key", "X-GAIA-Service-Token": "wrong"},
    ).status_code == 401

    r = c.post(
        "/internal/v1/agent-a/chat",
        headers={"X-GAIA-Service-Token": "test-key"},
        json={
            "request_id": "req-agent-a-123",
            "message": "What was my average humidity?",
            "language": "en",
            "history": [],
            "context": {"farm_id": FARM, "farm": {"state": "Maharashtra", "district": "Pune"}},
        },
    )
    assert r.status_code == 200 and r.headers.get("x-request-id") == "req-agent-a-123"

    llm_b = ScriptedLLM(planner=[ChatResult(json.dumps(HEALTHY))])
    c_b = TestClient(create_app(svc.settings, make_services(provider, llm_b)))
    rb = c_b.post(
        "/internal/v1/agent-b/diagnose",
        headers={"X-GAIA-Service-Token": "test-key"},
        files={"image": ("leaf.jpg", jpeg_bytes((640, 480)), "image/jpeg")},
        data={"payload": json.dumps({"request_id": "req-b-456", "language": "en", "actions": ["diagnosis"], "context": {"farm_id": FARM}})},
    )
    assert rb.status_code == 200 and rb.headers.get("x-request-id") == "req-b-456"
