import pytest

from gaia_agents.llm.base import ChatResult, ProviderError
from gaia_agents.llm.router import LLMRouter, LLMUnavailable

from .conftest import ScriptedLLM

MSGS = [{"role": "user", "content": "hi"}]


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


def _router(primary=None, fallback=None, mode="primary_with_fallback", allow=False, clock=None):
    return LLMRouter(primary, fallback, mode, allow, 15.0, clock or Clock())


async def test_primary_handles_request_and_fallback_untouched():
    p, g = ScriptedLLM(chat=[ChatResult("from qwen")]), ScriptedLLM("gemini", "g-model", True)
    res, meta = await _router(p, g).chat(MSGS)
    assert res.content == "from qwen" and meta.name == "llamacpp" and not meta.fallback_used and g.calls == []


async def test_falls_back_to_gemini_when_primary_down():
    p = ScriptedLLM(healthy=False)
    g = ScriptedLLM("gemini", "g-model", True, chat=[ChatResult("from gemini")])
    res, meta = await _router(p, g).chat(MSGS)
    assert res.content == "from gemini" and meta.fallback_used and "llamacpp" in meta.reason


async def test_primary_error_midway_falls_back_with_same_history():
    p = ScriptedLLM(chat=[ProviderError("timeout", "llamacpp")])
    g = ScriptedLLM("gemini", "g", True, chat=[ChatResult("g ok")])
    history = [{"role": "user", "content": "q"}, {"role": "assistant", "content": "", "tool_calls": [{"id": "1", "type": "function", "function": {"name": "t", "arguments": "{}"}}]},
               {"role": "tool", "tool_call_id": "1", "name": "t", "content": "{\"v\":1}"}]
    res, meta = await _router(p, g).chat(history, farm_data_used=False)
    assert meta.fallback_used and g.calls[0]["messages"] == history  # tool results carried over, nothing re-run


async def test_privacy_blocks_gemini_once_farm_data_in_turn():
    p, g = ScriptedLLM(healthy=False), ScriptedLLM("gemini", "g", True, chat=[ChatResult("leak")])
    with pytest.raises(LLMUnavailable) as ei:
        await _router(p, g).chat(MSGS, farm_data_used=True)
    assert g.calls == [] and any("cloud_blocked_farm_context" in r for r in ei.value.reasons)


async def test_privacy_override_flag_allows_gemini():
    p, g = ScriptedLLM(healthy=False), ScriptedLLM("gemini", "g", True, chat=[ChatResult("ok")])
    res, meta = await _router(p, g, allow=True).chat(MSGS, farm_data_used=True)
    assert res.content == "ok" and meta.fallback_used


async def test_both_unavailable_is_controlled_error():
    p, g = ScriptedLLM(healthy=False), ScriptedLLM("gemini", "g", True, healthy=False)
    with pytest.raises(LLMUnavailable) as ei:
        await _router(p, g).chat(MSGS)
    assert "llamacpp:unavailable" in ei.value.reasons and "gemini:unavailable" in ei.value.reasons


@pytest.mark.parametrize("mode,expect", [("primary_only", ["llamacpp"]), ("fallback_only", ["gemini"]),
                                         ("primary_with_fallback", ["llamacpp", "gemini"]), ("none", [])])
def test_modes_chain(mode, expect):
    r = _router(ScriptedLLM(), ScriptedLLM("gemini", "g", True), mode)
    assert [p.name for p, _ in r.chain()] == expect


async def test_none_mode_and_primary_only_never_use_gemini():
    with pytest.raises(LLMUnavailable) as ei:
        await _router(ScriptedLLM(), ScriptedLLM("gemini", "g", True), "none").chat(MSGS)
    assert ei.value.reasons == ["router_mode_none"]
    p, g = ScriptedLLM(healthy=False), ScriptedLLM("gemini", "g", True)
    with pytest.raises(LLMUnavailable):
        await _router(p, g, "primary_only").chat(MSGS)
    assert g.calls == []


async def test_unconfigured_gemini_is_skipped():
    g = ScriptedLLM("gemini", "g", True)
    g.configured_flag = False
    with pytest.raises(LLMUnavailable) as ei:
        await _router(ScriptedLLM(healthy=False), g).chat(MSGS)
    assert "gemini:not_configured" in ei.value.reasons


async def test_health_cached_then_recovers_after_ttl_without_restart():
    clock = Clock()
    p = ScriptedLLM(healthy=False)
    r = _router(p, None, clock=clock)
    with pytest.raises(LLMUnavailable):
        await r.chat(MSGS)
    p.healthy = True  # llama.cpp restarted
    with pytest.raises(LLMUnavailable):  # still within the 15 s cache window
        await r.chat(MSGS)
    clock.t += 16
    res, _ = await r.chat(MSGS)  # recovered automatically
    assert res.content == "OK"
    st = await r.status()
    assert st["primary"]["available"] is True


async def test_status_reports_modes_and_availability():
    r = _router(ScriptedLLM(healthy=False), ScriptedLLM("gemini", "gm", True), "primary_with_fallback")
    st = await r.status()
    assert st["router_mode"] == "primary_with_fallback" and st["primary"]["available"] is False
    assert st["fallback"] == {"name": "gemini", "model": "gm", "configured": True, "available": True}
    assert st["allow_farm_context_cloud"] is False
    assert await r.any_available() is True
    assert await r.any_available(farm_data_used=True) is False  # only cloud is left and it is blocked


async def test_error_messages_never_leak_provider_text():
    p = ScriptedLLM(chat=[ProviderError("auth_error", "llamacpp")])
    with pytest.raises(LLMUnavailable) as ei:
        await _router(p, None).chat(MSGS)
    assert ei.value.reasons == ["llamacpp:auth_error"]
