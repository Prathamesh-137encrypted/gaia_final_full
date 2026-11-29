"""Agent A -- Farm Assistant. One question box, NO mode switch: the agent decides which tool groups it needs.

LangGraph pipeline:  translate_in -> plan -> agent <-> tools -> compose -> translate_out
 * numbers/notes/charts come from tool results through deterministic templates;
 * the LLM only writes a short `advice` text, which is number-validated, dose-filtered and then translated.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, TypedDict

from langgraph.graph import END, StateGraph

from ..container import Services
from ..display import blocks, guardrails, i18n
from ..llm.router import LLMUnavailable
from ..schemas import AgentAResponse, ChatRequest
from ..tools.base import ToolContext
from . import planner

Emit = Callable[[str, str], Awaitable[None]]

STAGE_LABELS = {"translating": "Understanding your language", "planning": "Planning",
                "querying": "Reading your farm data", "searching": "Searching", "writing": "Writing the answer"}
GROUP_STAGE = {"farm": "querying", "web": "searching", "policy": "searching", "weather": "searching",
               "shops": "searching"}


class AState(TypedDict, total=False):
    english_message: str
    translation_in: dict
    plan: dict
    groups: list[str]
    messages: list[dict]
    rounds: int
    final_text: str
    llm_failed: bool
    llm_reasons: list[str]
    routes: list[dict]
    response: dict


@dataclass
class Run:
    services: Services
    req: ChatRequest
    ctx: ToolContext
    emit: Emit
    t0: float = field(default_factory=time.perf_counter)


def system_prompt(run: Run) -> str:
    farm = run.req.context.farm
    place = ", ".join(x for x in (farm.district, farm.state) if x) or "unknown"
    today = run.ctx.now.astimezone(i18n.ZoneInfo(run.ctx.tz)).strftime("%A %d %B %Y")
    return (
        "You are GAIA, a friendly, careful farm assistant for smallholder farmers in India. Today is "
        f"{today} (timezone {run.ctx.tz}). Farm location: {place}.\n"
        "RULES:\n"
        "1. For ANY number about the farmer's own farm (sensor readings, averages, counts, whether a sensor was on) you "
        "MUST call a farm tool. Never guess or calculate numbers yourself.\n"
        "2. You may call several tools in one turn (e.g. farm data AND policy/web) when the question needs both.\n"
        "3. Tool results are authoritative. Quote them exactly; do not recompute or re-round. If a tool says no data, "
        "say so and use farm_coverage to find out why -- never assume zero. 'off' means the farmer switched the "
        "sensor off; that is not a fault.\n"
        "4. MQ gas values are relative indices, never ppm. DHT11 is approximate.\n"
        "5. Diagnoses are possibilities. Do not give exact pesticide doses; defer to the product label and local "
        "extension services.\n"
        "6. For policies/schemes use only what policy_search returns, mention it may have changed, and tell the "
        "farmer to confirm at the official source. Do not state eligibility or amounts as certain.\n"
        "7. FINAL ANSWER: at most 3 short sentences of practical interpretation or advice in English. Do NOT repeat "
        "the sensor numbers (they are displayed separately). Do not use markdown or lists. Do not include URLs."
    )


async def _emit(run: Run, name: str) -> None:
    await run.emit(name, STAGE_LABELS[name])


def _history(run: Run) -> list[dict]:
    return [{"role": h.role, "content": h.content} for h in run.req.history]


def build_graph():
    """Compile once; per-request state travels via config['configurable']['run']."""

    async def translate_in(state: AState, config) -> AState:
        run: Run = config["configurable"]["run"]
        lang = run.req.language
        text = run.req.message
        from ..translate.detect import detect

        det = detect(text, lang)
        if not det.is_english:
            await _emit(run, "translating")
        english, info = await run.services.translator.to_english(text, lang)
        return {"english_message": english, "translation_in": info}

    async def plan_node(state: AState, config) -> AState:
        run: Run = config["configurable"]["run"]
        await _emit(run, "planning")
        hist = _history(run)
        try:
            p = await planner.plan(run.services.router, state["english_message"], hist)
        except LLMUnavailable as exc:
            return {"llm_failed": True, "llm_reasons": exc.reasons, "groups": [], "messages": [], "rounds": 0,
                    "plan": {"groups": [], "source": "unavailable", "reason": ""}, "routes": []}
        messages = [{"role": "system", "content": system_prompt(run)}, *hist,
                    {"role": "user", "content": state["english_message"]}]
        return {"groups": p.groups, "plan": p.as_dict(), "messages": messages, "rounds": 0, "routes": [p.route],
                "llm_failed": False}

    async def agent_node(state: AState, config) -> AState:
        run: Run = config["configurable"]["run"]
        ctx = run.ctx
        groups = state.get("groups", [])
        messages = list(state["messages"])
        rounds = state.get("rounds", 0)
        force_final = rounds >= run.services.settings.max_tool_rounds
        specs = run.services.registry.specs(groups) if groups and not force_final else None
        if force_final:
            messages.append({"role": "system", "content": "Tool budget is used up. Give the final answer now using "
                                                           "the tool results above."})
        elif rounds > 0:
            await _emit(run, "writing")
        try:
            result, meta = await run.services.router.chat(messages, tools=specs, farm_data_used=ctx.farm_data_used,
                                                          temperature=0.2, max_tokens=700)
        except LLMUnavailable as exc:
            return {"llm_failed": True, "llm_reasons": exc.reasons}
        routes = [*state.get("routes", []), meta.as_dict()]
        assistant: dict[str, Any] = {"role": "assistant", "content": result.content}
        calls = result.tool_calls[:4]
        if calls and not force_final:
            assistant["tool_calls"] = [{"id": c.id, "type": "function",
                                        "function": {"name": c.name, "arguments": _json(c.args)}} for c in calls]
            return {"messages": [*messages, assistant], "routes": routes, "final_text": ""}
        return {"messages": [*messages, assistant], "routes": routes, "final_text": result.content.strip()}

    async def tools_node(state: AState, config) -> AState:
        run: Run = config["configurable"]["run"]
        messages = list(state["messages"])
        last = messages[-1]
        for call in last.get("tool_calls", []):
            fn = call["function"]
            group = next((t.group for t in [run.services.registry.get(fn["name"])] if t), "farm")
            await _emit(run, GROUP_STAGE.get(group, "querying"))
            result = await run.services.registry.execute(run.ctx, fn["name"], fn["arguments"], call["id"],
                                                         allowed_groups=state.get("groups"))
            messages.append({"role": "tool", "tool_call_id": call["id"], "name": fn["name"],
                             "content": result.for_llm()})
        return {"messages": messages, "rounds": state.get("rounds", 0) + 1}

    def route_after_agent(state: AState) -> str:
        if state.get("llm_failed"):
            return "compose"
        last = state["messages"][-1]
        return "tools" if last.get("tool_calls") else "compose"

    async def compose(state: AState, config) -> AState:
        run: Run = config["configurable"]["run"]
        ctx, lang = run.ctx, run.req.language
        await _emit(run, "writing")
        english_message = state.get("english_message", run.req.message)
        llm_failed = bool(state.get("llm_failed"))
        raw = state.get("final_text", "") or ""

        allowed = guardrails.numbers_for_ctx(ctx, english_message)
        clean, removed = guardrails.sanitize_advice(raw, allowed) if raw else ("", [])
        for r in removed:
            ctx.warn(f"advice_sentence_removed:{r}")

        cands = blocks.build_candidates(ctx, lang)
        headline, notes = blocks.headline_and_notes(cands, lang)
        charts = blocks.build_charts(ctx, lang)

        farm_calls = [c for c in ctx.calls if c.tool.startswith("farm_") or c.tool == "rover_sessions"]
        farm_down = bool(farm_calls) and all(c.status == "unavailable" for c in farm_calls)
        any_data = bool(ctx.observations or ctx.extra.get("weather") or ctx.extra.get("shops")
                        or ctx.extra.get("sessions") or ctx.extra.get("knowledge_hits")
                        or any(c.status == "ok" and c.tool in ("web_search", "policy_search", "remedy_research")
                               for c in ctx.calls))
        status, reason = "ok", None
        if llm_failed:
            reason = "text_llm_unavailable"
            status = "partial" if (ctx.observations or cands) else "unavailable"
            clean = ""
        elif farm_down and not any_data:
            status, reason, clean = "unavailable", "farm_db_unavailable", ""
        elif any(w in ctx.warnings for w in ("embedding_model_not_configured", "embedding_unavailable")):
            reason = None  # lexical-only retrieval still worked: flagged via the 'partial' badge + warning

        if not headline:
            headline = i18n.t(lang, "headline_unavailable" if status == "unavailable" else "headline_default")
        return {"response": {"_clean": clean, "_headline": headline, "_notes": notes, "_charts": charts,
                             "_status": status, "_reason": reason, "_llm_failed": llm_failed,
                             "_cands": bool(cands)}}

    async def translate_out(state: AState, config) -> AState:
        run: Run = config["configurable"]["run"]
        ctx, lang = run.ctx, run.req.language
        r = state["response"]
        clean: str = r["_clean"]
        english_answer = clean
        tr_info = {"provider": None, "translated_out": False, "warning": None}
        advice_text = clean
        if clean and lang != "en":
            outs, tr_info = await run.services.translator.from_english([clean], lang)
            advice_text = outs[0]
            if tr_info.get("warning"):
                ctx.warn(tr_info["warning"])
        status, reason = r["_status"], r["_reason"]
        advice = guardrails.truncate_sentences(advice_text, 280) if advice_text else None
        if status == "partial":
            advice = i18n.t(lang, "partial_note")
        used_general = bool(clean) and not any(
            c.status == "ok" and c.tool not in ("farm_coverage",) for c in ctx.calls)
        routes = [x for x in state.get("routes", []) if x]
        fallback_used = any(x.get("fallback_used") for x in routes)
        tin = state.get("translation_in", {})
        translated = bool(tin.get("translated_in")) or bool(tr_info.get("translated_out"))
        badges = blocks.build_badges(ctx, status, translated, fallback_used, used_general)
        if "partial" not in badges and any(w.startswith("embedding") for w in ctx.warnings):
            badges.append("partial")
        notes = r["_notes"]
        display = {
            "headline": r["_headline"], "notes": notes, "charts": r["_charts"], "badges": badges,
            "advice": advice, "follow_ups": blocks.build_follow_ups(ctx, lang) if status in ("ok", "partial") else [],
        }
        answer_parts = [display["headline"], *notes, advice or ""]
        answer_text = "\n".join(p for p in answer_parts if p)
        last_route = routes[-1] if routes else {}
        provider = {"name": last_route.get("name"), "model": last_route.get("model"), "fallback_used": fallback_used,
                    "reason": next((x.get("reason") for x in routes if x.get("reason")), None),
                    "skipped": last_route.get("skipped", [])}
        if state.get("llm_failed"):
            provider["reason"] = ";".join(state.get("llm_reasons", []))[:200] or provider["reason"]
        details = {
            "trace": [{"call_id": c.call_id, "tool": c.tool, "args": c.args, "status": c.status, "ms": c.ms,
                       "summary": c.summary} for c in ctx.calls],
            "provider": provider, "planner": state.get("plan", {}),
            "translation": {"provider": tin.get("provider") or tr_info.get("provider"),
                            "source_lang": tin.get("source_lang"), "translated_in": bool(tin.get("translated_in")),
                            "translated_out": bool(tr_info.get("translated_out"))},
            "english_message": state.get("english_message"), "english_answer": english_answer or None,
            "latency_ms": int((time.perf_counter() - run.t0) * 1000), "warnings": list(ctx.warnings),
            "extra": {"retrieval": ctx.extra.get("retrieval"), "no_data": ctx.extra.get("no_data", [])},
        }
        resp = AgentAResponse.model_validate({
            "request_id": run.req.request_id or run.req.context.request_id, "status": status, "reason": reason,
            "language": lang, "display": display, "observations": blocks.observation_models(ctx),
            "coverage": ctx.coverage, "sources": ctx.sources, "answer_text": answer_text, "details": details,
        })
        return {"response": resp.model_dump()}

    g = StateGraph(AState)
    g.add_node("translate_in", translate_in)
    g.add_node("plan", plan_node)
    g.add_node("agent", agent_node)
    g.add_node("tools", tools_node)
    g.add_node("compose", compose)
    g.add_node("translate_out", translate_out)
    g.set_entry_point("translate_in")
    g.add_edge("translate_in", "plan")
    g.add_conditional_edges("plan", lambda s: "compose" if s.get("llm_failed") else "agent",
                            {"agent": "agent", "compose": "compose"})
    g.add_conditional_edges("agent", route_after_agent, {"tools": "tools", "compose": "compose"})
    g.add_edge("tools", "agent")
    g.add_edge("compose", "translate_out")
    g.add_edge("translate_out", END)
    return g.compile()


def _json(args: dict) -> str:
    import json

    return json.dumps(args, ensure_ascii=False)


_GRAPH = None


def get_graph():
    global _GRAPH
    if _GRAPH is None:
        _GRAPH = build_graph()
    return _GRAPH


def make_context(req: ChatRequest, now: datetime | None = None) -> ToolContext:
    c = req.context
    return ToolContext(farm_id=c.farm_id, user_id=c.user_id, farm=c.farm, language=req.language,
                       request_id=req.request_id or c.request_id, now=now or datetime.now(timezone.utc))


async def run_agent_a(services: Services, req: ChatRequest, emit: Emit | None = None,
                      now: datetime | None = None) -> dict:
    """Run Agent A for one request and return the AgentAResponse dict. Never raises."""
    async def noop(name: str, label: str) -> None:
        return None

    ctx = make_context(req, now)
    run = Run(services, req, ctx, emit or noop)
    try:
        out = await get_graph().ainvoke({}, config={"configurable": {"run": run},
                                                    "recursion_limit": 60})
        return out["response"]
    except Exception:  # noqa: BLE001 -- the endpoint must always answer with a safe error
        lang = req.language
        return AgentAResponse.model_validate({
            "request_id": req.request_id or req.context.request_id, "status": "error", "reason": "internal_error",
            "language": lang, "display": {"headline": i18n.t(lang, "headline_error"), "notes": [], "charts": [],
                                           "badges": [], "advice": None, "follow_ups": []},
            "answer_text": i18n.t(lang, "headline_error"),
            "details": {"warnings": ["internal_error"], "latency_ms": int((time.perf_counter() - run.t0) * 1000)},
        }).model_dump()
