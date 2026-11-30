"""Agent B -- Visual Agronomy.

LangGraph pipeline: validate_image -> classify (optional ConvNeXt hook) -> vlm (strict JSON, 1 self-repair) ->
decide (uncertainty evaluation) -> second_opinion (Gemini, image only, optional) -> context (farm_context, only when
useful and requested) -> research (remedy_research + verification, only when requested) -> compose (+translate).

Visual evidence and environmental context are kept strictly separate; context never claims to prove a cause.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, TypedDict

from langgraph.graph import END, StateGraph

from ..container import Services
from ..display import blocks, guardrails, i18n
from ..llm.router import LLMUnavailable
from ..schemas import AgentBResponse, DiagnosePayload, Visual
from ..tools.base import ToolContext
from ..vision import vlm
from ..vision.hybrid_engine import HybridVisionUnavailable


class BState(TypedDict, total=False):
    prepared: Any
    classifier_hint: str | None
    classifier_info: dict
    hybrid_extra: dict
    visual: dict
    route: dict
    decision: dict
    remedies: list
    verification: list
    context_ok: bool
    research_ok: bool
    second_ok: bool
    response: dict


@dataclass
class BRun:
    services: Services
    payload: DiagnosePayload
    image: bytes
    ctx: ToolContext
    t0: float = field(default_factory=time.perf_counter)


def _details(run: BRun, state: BState, extra: dict | None = None, route: dict | None = None) -> dict:
    ctx = run.ctx
    route = route or state.get("route") or {}
    return {
        "trace": [{"call_id": c.call_id, "tool": c.tool, "args": c.args, "status": c.status, "ms": c.ms,
                   "summary": c.summary} for c in ctx.calls],
        "provider": {"name": route.get("name"), "model": route.get("model"),
                     "fallback_used": bool(route.get("fallback_used")), "reason": route.get("reason"),
                     "skipped": route.get("skipped", [])},
        "planner": {"groups": [], "source": "agent_b_pipeline"},
        "translation": {"provider": None, "source_lang": "en", "translated_in": False, "translated_out": False},
        "english_message": None, "english_answer": None,
        "latency_ms": int((time.perf_counter() - run.t0) * 1000), "warnings": list(ctx.warnings),
        "extra": extra or {},
    }


def _error_response(run: BRun, state: BState, status: str, reason: str, headline_key: str) -> dict:
    lang = run.payload.language
    headline = i18n.t(lang, headline_key)
    return AgentBResponse.model_validate({
        "request_id": run.payload.request_id or run.payload.context.request_id, "status": status, "reason": reason,
        "language": lang,
        "display": {"headline": headline, "notes": [], "charts": [], "badges": [], "advice": None, "follow_ups": []},
        "visual": None, "details": _details(run, state),
    }).model_dump()


def build_graph():
    async def validate(state: BState, config) -> BState:
        run: BRun = config["configurable"]["run"]
        try:
            prepared = await asyncio.to_thread(vlm.prepare_image, run.image)
        except vlm.ImageRejected as exc:
            return {"response": _error_response(run, state, "error", f"image_rejected:{exc.code}", "image_rejected")}
        return {"prepared": prepared}

    def _use_hybrid(run: BRun) -> bool:
        mode = run.services.settings.vision_mode
        eng = run.services.hybrid_engine
        if mode == "llamacpp_vlm" or eng is None:
            return False
        if mode == "hybrid_local":
            return True
        return eng.configured

    async def classify(state: BState, config) -> BState:
        run: BRun = config["configurable"]["run"]
        if _use_hybrid(run):
            return {"classifier_hint": None, "classifier_info": {"enabled": True, "mode": "hybrid_stage1"}}
        clf = run.services.classifier
        if clf is None:
            return {"classifier_hint": None, "classifier_info": {"enabled": False,
                                                                 "reason": run.services.classifier_reason}}
        try:
            try:
                res = await asyncio.to_thread(clf.predict, state["prepared"].pil, run.payload.crop_hint)
            except TypeError:
                res = await asyncio.to_thread(clf.predict, state["prepared"].pil)
        except Exception:  # noqa: BLE001
            run.ctx.warn("classifier_failed")
            return {"classifier_hint": None, "classifier_info": {"enabled": True, "error": "predict_failed"}}
        hint = f"{res.label} (p={res.score:.2f})"
        info: dict[str, Any] = {
            "enabled": True,
            "name": clf.name,
            "label": res.label,
            "score": round(res.score, 3),
            "top": [(lbl, round(sc, 3)) for lbl, sc in res.top],
        }
        if getattr(res, "candidates", None):
            info["candidates"] = res.candidates
        return {"classifier_hint": hint, "classifier_info": info}

    async def vlm_node(state: BState, config) -> BState:
        run: BRun = config["configurable"]["run"]
        eng = run.services.hybrid_engine
        if _use_hybrid(run) and eng is not None:
            try:
                visual, h_extra = await eng.diagnose(state["prepared"].pil, run.payload.crop_hint)
                clf_info = {
                    "enabled": bool(h_extra.get("classifier_used")),
                    "mode": visual.hybrid_mode,
                    "top_candidates": visual.top_candidates,
                }
                return {
                    "visual": visual.model_dump(),
                    "route": h_extra.get("route", {"name": "hybrid_local"}),
                    "classifier_info": clf_info,
                    "hybrid_extra": h_extra,
                }
            except HybridVisionUnavailable as exc:
                run.ctx.warn(f"hybrid_vision_unavailable:{exc.code}")
                if run.services.settings.vision_mode == "hybrid_local":
                    return {
                        "response": _error_response(
                            run,
                            {"route": {"reason": exc.code}},
                            "unavailable",
                            "vision_model_unavailable",
                            "headline_unavailable",
                        )
                    }
        try:
            visual, route = await vlm.analyze(run.services.vision_router, state["prepared"], run.payload.crop_hint,
                                              state.get("classifier_hint"))
        except LLMUnavailable as exc:
            return {"response": _error_response(run, {"route": {"reason": ";".join(exc.reasons)[:200]}},
                                                "unavailable", "vision_model_unavailable", "headline_unavailable")}
        return {"visual": visual.model_dump(), "route": route}

    async def decide(state: BState, config) -> BState:
        run: BRun = config["configurable"]["run"]
        v = Visual.model_validate(state["visual"])
        actions = set(run.payload.actions)
        uncertain = (v.health_status == "uncertain" or v.confidence < 0.6 or v.image_quality == "poor"
                     or not v.is_plant)
        mode_allows_cloud = run.services.settings.llm_router_mode in ("primary_with_fallback", "fallback_only")
        decision = {
            "uncertain": uncertain,
            "need_context": "farm_context" in actions and v.is_plant and (v.health_status != "healthy" or uncertain),
            "need_research": "research" in actions and v.is_plant and v.health_status != "healthy",
            "need_second_opinion": bool(uncertain and v.is_plant and mode_allows_cloud and run.services.gemini
                                        and run.services.gemini.configured),
        }
        decision["context_skipped_reason"] = (
            None if decision["need_context"] or "farm_context" not in actions else "photo looks healthy and clear")
        return {"decision": decision}

    async def second_opinion(state: BState, config) -> BState:
        run: BRun = config["configurable"]["run"]
        if not state["decision"]["need_second_opinion"]:
            return {"second_ok": False}
        res = await run.services.registry.execute(run.ctx, "gemini_second_opinion", {}, "so1")
        return {"second_ok": res.status == "ok"}

    async def context(state: BState, config) -> BState:
        run: BRun = config["configurable"]["run"]
        if not state["decision"]["need_context"]:
            return {"context_ok": False}
        res = await run.services.registry.execute(
            run.ctx, "farm_context", {"focus": "period", "range": {"token": "last_hours:6"}}, "fc1")
        return {"context_ok": res.status == "ok"}

    async def research(state: BState, config) -> BState:
        run: BRun = config["configurable"]["run"]
        ctx = run.ctx
        v = Visual.model_validate(state["visual"])
        if not state["decision"]["need_research"]:
            return {"research_ok": False, "remedies": [], "verification": []}
        condition = (v.diagnosis or "").replace("Possible ", "").strip() or f"{v.plant or 'plant'} leaf problem"
        crop = v.plant or run.payload.crop_hint
        res = await run.services.registry.execute(ctx, "remedy_research", {"condition": condition, "crop": crop},
                                                  "rr1")
        if res.status != "ok":
            return {"research_ok": False, "remedies": [], "verification": []}
        remedies = await _extract_remedies(run, condition, crop, res.data.get("results", []), state)
        verification: list[dict] = []
        if remedies:
            vres = await run.services.registry.execute(
                ctx, "treatment_verification",
                {"condition": condition, "crop": crop, "treatment": remedies[0]["text"][:100]}, "tv1")
            if vres.status in ("ok", "no_data"):
                verification = [{"treatment": remedies[0]["text"], "verdict": vres.data.get("verdict"),
                                 "sources": [s.get("source") for s in vres.data.get("supporting", [])]}]
        return {"research_ok": True, "remedies": remedies, "verification": verification}

    async def compose(state: BState, config) -> BState:
        run: BRun = config["configurable"]["run"]
        ctx, lang = run.ctx, run.payload.language
        v = Visual.model_validate(state["visual"])
        decision = state["decision"]
        remedies = state.get("remedies", [])
        plant = v.plant or run.payload.crop_hint or i18n.plant_fallback(lang)

        # --- English advice (then validated + translated) -------------------------------------
        if not v.is_plant:
            advice_en = "This does not look like a plant photo. Please take a clear, close photo of the affected leaf."
        elif decision["uncertain"]:
            advice_en = ("The result is uncertain. Retake a sharp close-up of the leaf in daylight, and ask your "
                         "local agriculture extension officer if the problem spreads.")
            if v.recommended_capture:
                advice_en = f"{advice_en} {v.recommended_capture[0]}"
        elif v.health_status == "healthy":
            advice_en = "No clear problem is visible. Keep monitoring the crop regularly."
        else:
            parts = [f"{v.diagnosis}." if v.diagnosis else "A problem may be present."]
            if remedies:
                parts.append("Options reported by sources: " + "; ".join(r["text"].rstrip(".") for r in remedies[:2]) + ".")
            parts.append("Confirm with your local extension service before treating.")
            advice_en = " ".join(parts)
        allowed = guardrails.numbers_for_ctx(ctx, run.payload.crop_hint or "")
        advice_en, removed = guardrails.sanitize_advice(advice_en, allowed)
        for r in removed:
            ctx.warn(f"advice_sentence_removed:{r}")

        # --- translate LLM-derived text only ----------------------------------------------------
        evidence = [e for e in v.evidence[:2]]
        texts = [advice_en, *evidence]
        tr_info = {"provider": None, "translated_out": False, "warning": None}
        out_texts = texts
        if lang != "en" and any(texts):
            out_texts, tr_info = await run.services.translator.from_english(texts, lang, [plant] if v.plant else [])
            if tr_info.get("warning"):
                ctx.warn(tr_info["warning"])
        advice = guardrails.truncate_sentences(out_texts[0], 280) if out_texts and out_texts[0] else None
        ev_out = out_texts[1:]

        # --- deterministic display --------------------------------------------------------------
        pct = int(round(v.confidence * 100))
        headline = i18n.t(lang, "diag_status", plant=plant, health=i18n.health_label(lang, v.health_status))
        notes = [i18n.t(lang, "diag_confidence", pct=pct)]
        env_cands = blocks.build_candidates(ctx, lang) if state.get("context_ok") else []
        if state.get("context_ok"):
            if env_cands:
                notes.append(env_cands[0]["short"])
            notes.append(i18n.t(lang, "diag_env"))
        else:
            notes.extend(ev_out[:2])
        tone = "ok" if v.confidence >= 0.75 else ("warn" if v.confidence >= 0.5 else "bad")
        charts = [{"id": "c1", "type": "gauge", "title": i18n.t(lang, "chart_confidence"), "unit": "%",
                   "value": float(pct), "band": {"key": "confidence", "label": None, "tone": tone, "min": 0, "max": 100}}]
        route = state.get("route") or {}
        cloud = bool(route.get("fallback_used")) or bool(state.get("second_ok"))
        badges = ["ai_vision"]
        if state.get("context_ok"):
            badges.append("farm_data")
        if state.get("research_ok"):
            badges.append("web")
        if lang != "en" and tr_info.get("translated_out"):
            badges.append("translated")
        if cloud:
            badges.append("cloud_fallback")
        if decision.get("need_context") and not state.get("context_ok"):
            badges.append("partial")
        follow = []
        if not v.is_plant or decision["uncertain"]:
            follow.append(i18n.t(lang, "fu_recapture"))
            if v.recommended_capture and lang == "en":
                follow.append(v.recommended_capture[0][:120])
        elif v.health_status == "unhealthy":
            follow.append(i18n.t(lang, "fu_remedy"))
        display = {"headline": headline, "notes": notes[:3], "charts": charts, "badges": badges, "advice": advice,
                   "follow_ups": follow[:2]}
        env = {"observations": blocks.observation_models(ctx), "coverage": ctx.coverage,
               "note": i18n.t(lang, "diag_env") if state.get("context_ok") else ""}
        research = {"remedies": remedies, "verification": state.get("verification", []),
                    "sources": ctx.sources}
        extra_meta: dict[str, Any] = {
            "decision": decision, "classifier": state.get("classifier_info"),
            "image": {"width": state["prepared"].width, "height": state["prepared"].height,
                      "sharpness": state["prepared"].sharpness, "brightness": state["prepared"].brightness,
                      "quality": state["prepared"].quality},
            "second_opinion": ctx.extra.get("second_opinion"),
            "route_extra": {k: route.get(k) for k in ("repaired", "parse_failed") if route.get(k)},
        }
        if state.get("hybrid_extra"):
            extra_meta["hybrid"] = state["hybrid_extra"]
        details = _details(run, state, extra_meta)
        details["english_answer"] = advice_en or None
        details["translation"] = {"provider": tr_info.get("provider"), "source_lang": "en", "translated_in": False,
                                  "translated_out": bool(tr_info.get("translated_out"))}
        resp = AgentBResponse.model_validate({
            "request_id": run.payload.request_id or run.payload.context.request_id, "status": "ok", "reason": None,
            "language": lang, "display": display, "visual": v.model_dump(), "environment": env,
            "research": research, "details": details})
        return {"response": resp.model_dump()}

    def stop_if_done(nxt: str):
        return lambda s: END if s.get("response") else nxt

    g = StateGraph(BState)
    for name, fn in (("validate", validate), ("classify", classify), ("vlm", vlm_node), ("decide", decide),
                     ("second_opinion", second_opinion), ("context", context), ("research", research),
                     ("compose", compose)):
        g.add_node(name, fn)
    g.set_entry_point("validate")
    g.add_conditional_edges("validate", stop_if_done("classify"), {"classify": "classify", END: END})
    g.add_edge("classify", "vlm")
    g.add_conditional_edges("vlm", stop_if_done("decide"), {"decide": "decide", END: END})
    g.add_edge("decide", "second_opinion")
    g.add_edge("second_opinion", "context")
    g.add_edge("context", "research")
    g.add_edge("research", "compose")
    g.add_edge("compose", END)
    return g.compile()


async def _extract_remedies(run: BRun, condition: str, crop: str | None, results: list[dict],
                            state: BState) -> list[dict]:
    """Summarise source snippets into <=3 short management options (LLM), keeping only options tied to a real
    source id and dropping exact doses."""
    if not results:
        return []
    ctx = run.ctx
    snippets = "\n".join(f"[{r['source']}] {r['title']}: {r['snippet']}" for r in results[:5])
    msgs = [{"role": "system", "content": "You summarise agricultural extension sources. Reply with ONLY JSON."},
            {"role": "user", "content": (
                f"Condition: {condition}. Crop: {crop or 'unknown'}.\nSources:\n{snippets}\n\n"
                'List up to 3 management options mentioned in the sources as short phrases (max 12 words), NO doses '
                'or quantities. JSON: {"remedies": [{"text": "...", "source": "W1"}]}. Use only source ids shown.')}]
    try:
        res, meta = await run.services.router.chat(msgs, json_mode=True, farm_data_used=ctx.farm_data_used,
                                                   temperature=0.0, max_tokens=300)
    except LLMUnavailable:
        ctx.warn("remedies_unavailable")
        return []
    try:
        txt = re.sub(r"<think>.*?</think>", "", res.content, flags=re.S)
        m = re.search(r"\{.*\}", txt, re.S)
        arr = json.loads(m.group(0)).get("remedies", []) if m else []
    except (ValueError, AttributeError):
        ctx.warn("remedies_unreadable")
        return []
    ids = {s["id"] for s in ctx.sources}
    out = []
    for r in arr[:3]:
        text, src = str(r.get("text", "")).strip(), str(r.get("source", "")).strip()
        if not text or src not in ids:
            continue
        ok, _ = guardrails.sentence_ok(text, set())
        if ok:
            out.append({"text": text, "source": src})
    return out


_GRAPH = None


def get_graph():
    global _GRAPH
    if _GRAPH is None:
        _GRAPH = build_graph()
    return _GRAPH


async def run_agent_b(services: Services, payload: DiagnosePayload, image: bytes, now: datetime | None = None) -> dict:
    c = payload.context
    ctx = ToolContext(farm_id=c.farm_id, user_id=c.user_id, farm=c.farm, language=payload.language,
                      request_id=payload.request_id or c.request_id, now=now or datetime.now(timezone.utc),
                      gps=(payload.gps.lat, payload.gps.lon) if payload.gps else None, image=image)
    run = BRun(services, payload, image, ctx)
    try:
        out = await get_graph().ainvoke({}, config={"configurable": {"run": run}, "recursion_limit": 40})
        return out["response"]
    except Exception:  # noqa: BLE001
        return _error_response(run, {}, "error", "internal_error", "headline_error")
