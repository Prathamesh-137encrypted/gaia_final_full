"""The real langchain-openai path against a stubbed OpenAI-compatible (llama-server) endpoint."""

import json

import httpx
import pytest
from langchain_core.messages import AIMessage
from langchain_openai import ChatOpenAI

from gaia_agents.llm.base import ProviderError, map_exception, strip_thinking
from gaia_agents.llm.gemini import GeminiProvider
from gaia_agents.llm.llamacpp import LlamaCppProvider

from .conftest import make_settings, mock_client_factory

TOOLS = [{"type": "function", "function": {"name": "farm_telemetry_query", "description": "d",
                                            "parameters": {"type": "object", "properties": {"sensor": {"type": "string"}}}}}]
MESSAGES = [
    {"role": "system", "content": "sys"},
    {"role": "user", "content": "avg humidity?"},
    {"role": "assistant", "content": "", "tool_calls": [{"id": "call_1", "type": "function",
                                                         "function": {"name": "farm_telemetry_query",
                                                                      "arguments": json.dumps({"sensor": "humidity"})}}]},
    {"role": "tool", "tool_call_id": "call_1", "name": "farm_telemetry_query", "content": '{"mean": 65.8}'},
]


def completion(message: dict) -> dict:
    return {"id": "x", "object": "chat.completion", "created": 1, "model": "m",
            "choices": [{"index": 0, "finish_reason": "stop", "message": message}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8}}


def provider_with(handler, **kw) -> LlamaCppProvider:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    def factory(json_mode, temperature, max_tokens):
        extra = {"model_kwargs": {"response_format": {"type": "json_object"}}} if json_mode else {}
        return ChatOpenAI(base_url="http://llm.test/v1", api_key="sk-secret-key", model="m", temperature=temperature,
                          max_tokens=max_tokens, max_retries=0, http_async_client=http, **extra)

    return LlamaCppProvider("http://llm.test/v1", "m", llm_factory=factory, **kw)


async def test_tool_call_roundtrip_through_openai_wire_format():
    seen = {}

    def handler(req: httpx.Request):
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json=completion({
            "role": "assistant", "content": "<think>plan</think>",
            "tool_calls": [{"id": "call_9", "type": "function", "function": {
                "name": "farm_telemetry_query", "arguments": json.dumps({"sensor": "temperature", "stat": "max"})}}]}))

    res = await provider_with(handler).chat(MESSAGES, tools=TOOLS)
    body = seen["body"]
    assert body["tools"][0]["function"]["name"] == "farm_telemetry_query"
    roles = [m["role"] for m in body["messages"]]
    assert roles == ["system", "user", "assistant", "tool"]
    assert body["messages"][2]["tool_calls"][0]["function"]["name"] == "farm_telemetry_query"
    assert json.loads(body["messages"][2]["tool_calls"][0]["function"]["arguments"]) == {"sensor": "humidity"}
    assert body["messages"][3]["tool_call_id"] == "call_1"
    assert res.content == "" and [(c.id, c.name, c.args) for c in res.tool_calls] == [
        ("call_9", "farm_telemetry_query", {"sensor": "temperature", "stat": "max"})]
    assert res.usage.get("total_tokens") == 8


async def test_json_mode_sets_response_format_and_text_is_cleaned():
    seen = {}

    def handler(req):
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json=completion({"role": "assistant", "content": '<think>x</think>{"groups": []}'}))

    res = await provider_with(handler).chat([{"role": "user", "content": "q"}], json_mode=True)
    assert seen["body"]["response_format"] == {"type": "json_object"} and "tools" not in seen["body"]
    assert res.content == '{"groups": []}'


async def test_multimodal_message_is_forwarded_as_image_url_part():
    seen = {}

    def handler(req):
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json=completion({"role": "assistant", "content": "{}"}))

    msgs = [{"role": "user", "content": [{"type": "text", "text": "look"},
                                         {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AAAA"}}]}]
    await provider_with(handler).chat(msgs, json_mode=True)
    parts = seen["body"]["messages"][0]["content"]
    assert parts[0]["type"] == "text" and parts[1]["type"] == "image_url"
    assert parts[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


@pytest.mark.parametrize("status,code", [(401, "auth_error"), (403, "auth_error"), (429, "rate_limited"),
                                         (404, "model_not_found"), (500, "provider_error")])
async def test_http_errors_become_safe_codes_without_leaking_the_key(status, code):
    p = provider_with(lambda req: httpx.Response(status, json={"error": {"message": "bad key sk-secret-key at http://llm.test"}}))
    with pytest.raises(ProviderError) as ei:
        await p.chat([{"role": "user", "content": "q"}])
    assert ei.value.code == code and "sk-secret-key" not in str(ei.value) and "llm.test" not in str(ei.value)


async def test_timeouts_and_connection_errors_mapped():
    def timeout(req):
        raise httpx.ReadTimeout("slow", request=req)

    def refused(req):
        raise httpx.ConnectError("refused", request=req)

    with pytest.raises(ProviderError) as e1:
        await provider_with(timeout).chat([{"role": "user", "content": "q"}])
    assert e1.value.code == "timeout"
    with pytest.raises(ProviderError) as e2:
        await provider_with(refused).chat([{"role": "user", "content": "q"}])
    assert e2.value.code == "connection_error"


async def test_llamacpp_health_probe_variants():
    ok = LlamaCppProvider("http://llm.test/v1", "m", client_factory=mock_client_factory(
        lambda r: httpx.Response(200, json={"status": "ok"})))
    assert await ok.health() is True
    fallback = LlamaCppProvider("http://llm.test/v1", "m", client_factory=mock_client_factory(
        lambda r: httpx.Response(404) if r.url.path == "/health" else httpx.Response(200, json={"data": []})))
    assert await fallback.health() is True  # servers without /health: /v1/models
    loading = LlamaCppProvider("http://llm.test/v1", "m", client_factory=mock_client_factory(lambda r: httpx.Response(503)))
    assert await loading.health() is False

    def down(req):
        raise httpx.ConnectError("x", request=req)

    assert await LlamaCppProvider("http://llm.test/v1", "m", client_factory=mock_client_factory(down)).health() is False


def test_from_settings_uses_vlm_override():
    s = make_settings(llm_primary_base_url="http://a/v1", llm_primary_model="A", vlm_base_url="http://b/v1", vlm_model="B")
    assert LlamaCppProvider.from_settings(s).base_url == "http://a/v1"
    v = LlamaCppProvider.from_settings(s, vision=True)
    assert (v.base_url, v.model) == ("http://b/v1", "B")


# ------------------------------------------------------------------ gemini
class FakeLC:
    def __init__(self, msg, record):
        self.msg, self.record = msg, record

    def bind_tools(self, tools):
        self.record["tools"] = tools
        return self

    async def ainvoke(self, messages):
        self.record["messages"] = messages
        return self.msg


async def test_gemini_provider_uses_configured_model_and_never_hardcodes_one():
    rec = {}
    g = GeminiProvider("key", "model-from-env", llm_factory=lambda **kw: FakeLC(AIMessage(content="hi", tool_calls=[
        {"name": "weather", "args": {"days": 2}, "id": "t1"}]), rec))
    assert g.configured and g.model == "model-from-env" and g.is_cloud
    res = await g.chat([{"role": "user", "content": "q"}], tools=TOOLS)
    assert res.content == "hi" and res.tool_calls[0].args == {"days": 2} and rec["tools"] == TOOLS
    assert GeminiProvider("key", None).configured is False and GeminiProvider(None, "m").configured is False
    with pytest.raises(ProviderError) as ei:
        await GeminiProvider(None, None).chat([{"role": "user", "content": "q"}])
    assert ei.value.code == "not_configured"


async def test_gemini_errors_are_safe_codes():
    class Boom:
        def bind_tools(self, t):
            return self

        async def ainvoke(self, m):
            raise RuntimeError("403 API key AIzaSECRET invalid for https://generativelanguage.googleapis.com")

    g = GeminiProvider("AIzaSECRET", "m", llm_factory=lambda **kw: Boom())
    with pytest.raises(ProviderError) as ei:
        await g.chat([{"role": "user", "content": "q"}])
    assert ei.value.code == "auth_error" and "AIza" not in str(ei.value)


def test_map_exception_and_strip_thinking():
    assert map_exception(RuntimeError("model not found 404"), "x").code == "model_not_found"
    assert map_exception(RuntimeError("Resource_Exhausted quota"), "x").code == "rate_limited"
    assert map_exception(ValueError("weird"), "x").code == "provider_error"
    assert strip_thinking("<think>a\nb</think>  answer ") == "answer"
