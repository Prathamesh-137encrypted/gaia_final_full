"""Agent A end to end: scripted LLM + REAL Postgres views + stub HTTP."""

import json

import pytest

from gaia_agents.graph.agent_a import run_agent_a
from gaia_agents.llm.base import ChatResult, ProviderError
from gaia_agents.schemas import AgentAResponse, ChatRequest
from gaia_agents.translate.service import TranslationService

from .conftest import (FARM, NOW, FakeEmbedder, FakeSearch, ScriptedLLM, make_services, make_settings, tool_call)

RNG = {"start": "2026-11-28T01:30:00Z", "end": "2026-11-28T01:40:00Z"}
HUM = {"sensor": "humidity", "stat": "mean", "range": RNG}
PLAN_FARM = ChatResult('{"groups": ["farm"], "reason": "sensor question"}')


def req(message="What was my average humidity?", language="en", history=None, **farm):
    return ChatRequest.model_validate({
        "request_id": "r1", "message": message, "language": language, "history": history or [],
        "context": {"farm_id": FARM, "user_id": "u1", "language": language,
                    "farm": {"name": "Test farm", "state": "Maharashtra", "district": "Pune", **farm}}})


def calls(*cs):
    return ChatResult("", tool_calls=list(cs))


class StubAdapter:
    def __init__(self, name="azure", prefix="HI:"):
        self.name, self.prefix, self.log = name, prefix, []

    def available(self):
        return True

    async def translate(self, texts, source, target):
        self.log.append((source, target, list(texts)))
        if target == "en":
            return ["What was my average humidity?" for _ in texts], source
        return [self.prefix + t for t in texts], None


async def test_farm_question_end_to_end(provider):
    llm = ScriptedLLM(planner=[PLAN_FARM], chat=[
        calls(tool_call("farm_telemetry_query", HUM)),
        ChatResult("Humidity looks comfortable for most crops. It averaged 66.5% overall. Keep watching for leaf wetness.")])
    out = await run_agent_a(make_services(provider, llm), req(), now=NOW)
    r = AgentAResponse.model_validate(out)
    assert r.status == "ok" and r.reason is None and r.request_id == "r1"
    assert r.display.headline == "Humidity 28/11 07:00 to 28/11 07:10: average 65.8%"
    assert r.display.notes[0] == "Humidity: range 63–71%, 400 readings"
    mean = next(o for o in r.observations if o.stat == "mean")
    assert mean.value == 65.8 and mean.count == 400 and mean.basis == "windows_weighted" and mean.source_call == "call_1"
    # the model's invented/conflicting number never reaches the farmer; the verified sentences survive
    assert "66.5" not in (r.display.advice or "") and "66.5" not in r.answer_text
    assert r.display.advice and "comfortable" in r.display.advice and len(r.display.advice) <= 280
    assert "farm_data" in r.display.badges and "general" not in r.display.badges
    assert r.display.charts and r.display.charts[0].type == "line" and r.display.charts[0].sensor == "humidity"
    assert any(w.startswith("advice_sentence_removed") for w in r.details.warnings)
    assert [t.tool for t in r.details.trace] == ["farm_telemetry_query"] and r.details.trace[0].status == "ok"
    assert r.details.planner["groups"] == ["farm"] and r.details.provider["name"] == "llamacpp"
    assert r.details.english_message == "What was my average humidity?" and r.details.latency_ms >= 0
    assert r.answer_text.splitlines()[0] == r.display.headline


async def test_llm_only_gets_authoritative_numbers_and_tools_for_planned_groups(provider):
    llm = ScriptedLLM(planner=[PLAN_FARM], chat=[calls(tool_call("farm_telemetry_query", HUM)), ChatResult("Fine.")])
    await run_agent_a(make_services(provider, llm), req(), now=NOW)
    first = llm.calls[1]  # call 0 is the planner
    assert {t["function"]["name"] for t in first["tools"]} == {"farm_telemetry_query", "farm_coverage", "farm_semantic_search",
                                                               "farm_context", "rover_sessions"}  # farm group only
    tool_msg = next(m for m in llm.calls[2]["messages"] if m["role"] == "tool")
    payload = json.loads(tool_msg["content"])
    assert payload["mean"] == 65.8 and payload["count"] == 400 and "never recompute" in payload["note"]
    assert "Test farm" in llm.calls[1]["messages"][0]["content"] or "Pune" in llm.calls[1]["messages"][0]["content"]


async def test_mixed_question_uses_farm_and_policy_tools_together(provider):
    hits = [{"title": "PM-KISAN", "url": "https://pmkisan.gov.in/", "snippet": "Income support. 12 March 2025."}]
    llm = ScriptedLLM(planner=[ChatResult('{"groups": ["farm", "policy"], "reason": "both"}')], chat=[
        calls(tool_call("farm_telemetry_query", HUM, "a"), tool_call("policy_search", {"query": "income support"}, "b")),
        ChatResult("Conditions are fine. Please confirm scheme details at the official site.")])
    out = await run_agent_a(make_services(provider, llm, search=FakeSearch(hits)),
                            req("Is my humidity OK and is there an income support scheme?"), now=NOW)
    assert out["status"] == "ok"
    assert {"farm_data", "policy"} <= set(out["display"]["badges"])
    assert [s["kind"] for s in out["sources"]] == ["policy"] and out["sources"][0]["as_of"] == "2025-03-12"
    assert [t["tool"] for t in out["details"]["trace"]] == ["farm_telemetry_query", "policy_search"]


async def test_general_question_uses_no_tools_and_is_marked_general(provider):
    llm = ScriptedLLM(planner=[ChatResult('{"groups": [], "reason": "greeting"}')],
                      chat=[ChatResult("Mulching helps keep soil moist. Water early in the morning.")])
    out = await run_agent_a(make_services(provider, llm), req("Hi, how can I keep my plants healthy in summer?"), now=NOW)
    assert out["status"] == "ok" and out["display"]["badges"] == ["general"]
    assert llm.calls[1]["tools"] is None and out["details"]["trace"] == []
    assert out["display"]["headline"] == "Here is what I found" and "Mulching" in out["display"]["advice"]


async def test_no_data_flows_through_coverage_reason_not_zero(provider):
    args = {"sensor": "mq5", "stat": "mean", "range": RNG}
    llm = ScriptedLLM(planner=[PLAN_FARM], chat=[calls(tool_call("farm_telemetry_query", args)),
                                                 ChatResult("The MQ5 sensor was switched off then, so there is no data.")])
    out = await run_agent_a(make_services(provider, llm), req("MQ5 readings?"), now=NOW)
    assert out["status"] == "ok" and out["observations"] == []
    assert "switched off" in out["display"]["headline"] and "MQ5" in out["display"]["headline"]
    assert out["details"]["trace"][0]["status"] == "no_data"


async def test_invalid_tool_call_from_model_is_contained(provider):
    bad = {"sensor": "users; DROP TABLE sensor_readings", "stat": "mean"}
    llm = ScriptedLLM(planner=[PLAN_FARM], chat=[calls(tool_call("farm_telemetry_query", bad)),
                                                 calls(tool_call("farm_telemetry_query", HUM, "c2")), ChatResult("Done.")])
    out = await run_agent_a(make_services(provider, llm), req(), now=NOW)
    assert [t["status"] for t in out["details"]["trace"]] == ["error", "ok"]
    assert out["observations"] and out["status"] == "ok"
    with provider.engine.connect() as c:  # nothing was altered
        import sqlalchemy as sa
        c.execute(sa.text("SELECT set_config('app.current_farm_id', :f, true)"), {"f": FARM})
        assert c.execute(sa.text("SELECT count(*) FROM agent_raw_telemetry_v")).scalar() > 0
        c.rollback()


async def test_tool_round_budget_is_enforced(provider):
    loop = [calls(tool_call("farm_telemetry_query", {**HUM, "stat": s}, f"c{i}")) for i, s in
            enumerate(["mean", "min", "max", "count", "std", "first", "last"])]
    llm = ScriptedLLM(planner=[PLAN_FARM], chat=loop)
    settings = make_settings(max_tool_rounds=2)
    out = await run_agent_a(make_services(provider, llm, settings=settings), req(), now=NOW)
    assert out["status"] == "ok" and len(llm.calls) <= 1 + 2 + 1  # planner + 2 tool rounds + forced final
    assert llm.calls[-1]["tools"] is None


# ------------------------------------------------------------------ degradation + fallback + privacy
async def test_llm_fails_after_tools_returns_partial_with_deterministic_numbers(provider):
    llm = ScriptedLLM(planner=[PLAN_FARM], chat=[calls(tool_call("farm_telemetry_query", HUM)),
                                                 ProviderError("timeout", "llamacpp")])
    out = await run_agent_a(make_services(provider, llm, mode="primary_only"), req(), now=NOW)
    assert out["status"] == "partial" and out["reason"] == "text_llm_unavailable"
    assert "65.8%" in out["display"]["headline"] and out["observations"] and out["display"]["charts"]
    assert out["display"]["advice"] == "Explanation unavailable; showing recorded numbers only"
    assert "partial" in out["display"]["badges"] and "farm_data" in out["display"]["badges"]


async def test_llm_unavailable_from_start(provider):
    out = await run_agent_a(make_services(provider, ScriptedLLM(healthy=False), mode="primary_only"), req(), now=NOW)
    assert out["status"] == "unavailable" and out["reason"] == "text_llm_unavailable"
    assert out["display"]["headline"] == "The assistant is not available right now" and out["observations"] == []
    assert out["details"]["provider"]["reason"] == "llamacpp:unavailable"


async def test_gemini_fallback_for_general_question_when_qwen_down(provider):
    gem = ScriptedLLM("gemini", "g-model", True, planner=[ChatResult('{"groups": [], "reason": "general"}')],
                      chat=[ChatResult("Neem oil can help against aphids.")])
    out = await run_agent_a(make_services(provider, ScriptedLLM(healthy=False), gem), req("How do I control aphids?"), now=NOW)
    assert out["status"] == "ok" and "cloud_fallback" in out["display"]["badges"]
    assert out["details"]["provider"]["name"] == "gemini" and out["details"]["provider"]["fallback_used"] is True


async def test_gemini_never_sees_farm_data_so_partial_instead(provider):
    primary = ScriptedLLM(planner=[PLAN_FARM], chat=[calls(tool_call("farm_telemetry_query", HUM)),
                                                     ProviderError("timeout", "llamacpp")])
    gem = ScriptedLLM("gemini", "g-model", True, chat=[ChatResult("Humidity was 65.8 percent.")])
    out = await run_agent_a(make_services(provider, primary, gem), req(), now=NOW)
    assert gem.calls == []  # farm tool results were in the turn: cloud fallback blocked
    assert out["status"] == "partial" and "cloud_fallback" not in out["display"]["badges"]
    assert "gemini:cloud_blocked_farm_context" in out["details"]["provider"]["reason"]


async def test_gemini_may_see_farm_data_only_when_explicitly_allowed(provider):
    primary = ScriptedLLM(planner=[PLAN_FARM], chat=[calls(tool_call("farm_telemetry_query", HUM)),
                                                     ProviderError("timeout", "llamacpp")])
    gem = ScriptedLLM("gemini", "g-model", True, chat=[ChatResult("Looks comfortable.")])
    out = await run_agent_a(make_services(provider, primary, gem, allow_farm_cloud=True), req(), now=NOW)
    assert gem.calls and out["status"] == "ok" and "cloud_fallback" in out["display"]["badges"]
    # the tool was executed exactly once across the provider switch (history/tool results reused)
    assert len([c for c in out["details"]["trace"] if c["tool"] == "farm_telemetry_query"]) == 1
    assert any(m["role"] == "tool" for m in gem.calls[0]["messages"])


async def test_farm_db_down_with_working_llm_is_unavailable_not_invented(provider):
    from gaia_agents.data.provider import PostgresViewProvider

    bad = PostgresViewProvider(make_settings(farm_database_url="postgresql://x:y@127.0.0.1:1/none"))
    llm = ScriptedLLM(planner=[PLAN_FARM], chat=[calls(tool_call("farm_telemetry_query", HUM)),
                                                 ChatResult("Humidity was surely 80 percent.")])
    out = await run_agent_a(make_services(bad, llm), req(), now=NOW)
    assert out["status"] == "unavailable" and out["reason"] == "farm_db_unavailable"
    assert out["display"]["advice"] is None and out["observations"] == []  # the model's guess is discarded
    bad.close()


async def test_embeddings_missing_is_flagged_partial_but_answer_still_works(provider):
    args = {"query": "watered eastern field"}
    llm = ScriptedLLM(planner=[PLAN_FARM], chat=[calls(tool_call("farm_semantic_search", args)),
                                                 ChatResult("You noted watering the eastern part.")])
    emb = FakeEmbedder(available=False, reason="embedding_model_not_configured")
    out = await run_agent_a(make_services(provider, llm, embedder=emb), req("what did I note about watering?"), now=NOW)
    assert out["status"] == "ok" and "partial" in out["display"]["badges"] and "knowledge" in out["display"]["badges"]
    assert "embedding_model_not_configured" in out["details"]["warnings"] and out["sources"][0]["kind"] == "knowledge"


# ------------------------------------------------------------------ translation + history
async def test_hindi_flow_translates_in_and_out_but_numbers_come_from_templates(provider):
    adapter = StubAdapter()
    settings = make_settings(translate_providers="azure")
    tr = TranslationService(settings, adapters={"azure": adapter})
    llm = ScriptedLLM(planner=[PLAN_FARM], chat=[calls(tool_call("farm_telemetry_query", HUM)),
                                                 ChatResult("Humidity looks comfortable. Keep watching leaf wetness.")])
    out = await run_agent_a(make_services(provider, llm, translator=tr, settings=settings),
                            req("कल मेरी आर्द्रता कितनी थी?", "hi"), now=NOW)
    assert out["status"] == "ok" and out["language"] == "hi"
    assert out["details"]["english_message"] == "What was my average humidity?"
    assert out["details"]["translation"]["translated_in"] and out["details"]["translation"]["translated_out"]
    assert "आर्द्रता" in out["display"]["headline"] and "65.8" in out["display"]["headline"]  # localized template
    assert out["display"]["advice"].startswith("HI:Humidity looks comfortable")  # only advice goes via the translator
    sent = " ".join(" ".join(t) for _, _, t in adapter.log)
    assert "65.8" not in sent and "400" not in sent  # measured numbers never leave in translation requests
    assert "translated" in out["display"]["badges"]
    assert out["details"]["english_answer"].startswith("Humidity looks comfortable")


async def test_translation_unavailable_falls_back_to_english_advice(provider):
    llm = ScriptedLLM(planner=[ChatResult('{"groups": [], "reason": "x"}')], chat=[ChatResult("Mulch the soil.")])
    out = await run_agent_a(make_services(provider, llm), req("मिट्टी कैसे बचाएँ?", "hi"), now=NOW)
    assert out["display"]["advice"] == "Mulch the soil." and "translation_unavailable" in out["details"]["warnings"]


async def test_history_is_passed_to_the_model(provider):
    hist = [{"role": "user", "content": "How is humidity?"}, {"role": "assistant", "content": "It was fine."}]
    llm = ScriptedLLM(planner=[ChatResult('{"groups": [], "reason": ""}')], chat=[ChatResult("Sure.")])
    await run_agent_a(make_services(provider, llm), req("And yesterday?", history=hist), now=NOW)
    roles = [m["role"] for m in llm.calls[1]["messages"]]
    assert roles == ["system", "user", "assistant", "user"]


async def test_internal_failure_returns_safe_error(provider, monkeypatch):
    from gaia_agents.graph import agent_a

    async def boom(*a, **k):
        raise RuntimeError("secret internal detail")

    monkeypatch.setattr(agent_a.planner, "plan", boom)
    out = await run_agent_a(make_services(provider, ScriptedLLM()), req(), now=NOW)
    assert out["status"] == "error" and out["reason"] == "internal_error" and "secret" not in json.dumps(out)


async def test_stage_events_follow_the_contract_vocabulary(provider):
    stages = []

    async def emit(name, label):
        stages.append(name)

    llm = ScriptedLLM(planner=[PLAN_FARM], chat=[calls(tool_call("farm_telemetry_query", HUM)), ChatResult("ok.")])
    await run_agent_a(make_services(provider, llm), req(), emit=emit, now=NOW)
    assert stages[0] == "planning" and "querying" in stages and stages[-1] == "writing"
    assert set(stages) <= {"translating", "planning", "querying", "searching", "writing"}
