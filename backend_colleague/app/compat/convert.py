"""Pure converters: colleague engine responses -> the GAIA app's display contract.

The colleague engine answers with prose (``answer``), ``key_findings`` and numeric observations. The app wants a
short display block (headline, <=3 notes, <=2 charts, badges, one advice), observations, coverage, sources and a
verbose ``details`` block behind a button. Nothing here calls the network or the database; charts get their data
through the ``chart_points`` callback supplied by the route.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

_SENT_SPLIT = re.compile(r"(?<=[.!?।])\s+")
STATUS_MAP = {"completed": "ok", "partial": "partial", "unavailable": "unavailable", "error": "error"}
SENSOR_LABELS = {
    "temperature": "Air temperature",
    "humidity": "Relative humidity",
    "soil_moisture": "Soil moisture",
    "mq5": "MQ5 gas index",
    "mq6": "MQ6 gas index",
}
CHART_SENSORS = ("temperature", "humidity", "soil_moisture", "mq5", "mq6")
CoveragePoints = Callable[[str], list[dict]]


def sentences(text: str) -> list[str]:
    text = (text or "").strip()
    return [s.strip() for s in _SENT_SPLIT.split(text) if s.strip()] if text else []


def _clip(s: str, n: int) -> str:
    s = s.strip()
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def empty_display() -> dict:
    return {"headline": "", "notes": [], "charts": [], "badges": [], "advice": None, "follow_ups": []}


def unavailable_response(reason: str, request_id: str | None = None, language: str = "en") -> dict:
    return {
        "request_id": request_id,
        "status": "unavailable",
        "reason": reason,
        "language": language,
        "display": empty_display(),
        "observations": [],
        "coverage": [],
        "sources": [],
        "answer_text": "",
        "details": {"trace": [], "provider": None, "warnings": [reason], "latency_ms": 0},
    }


def _num(v: Any) -> float | None:
    try:
        return None if v is None or isinstance(v, bool) else float(v)
    except (TypeError, ValueError):
        return None


def observations_out(raw: list[dict]) -> list[dict]:
    out = []
    for i, o in enumerate(raw or []):
        name = str(o.get("sensor_name") or o.get("sensor") or "")
        mean, last = _num(o.get("mean_value")), _num(o.get("last_value"))
        value, stat = (mean, "mean") if mean is not None else (_num(o.get("value")), "latest")
        if value is None and last is not None:
            value, stat = last, "latest"
        out.append(
            {
                "id": f"o{i + 1}",
                "sensor": name,
                "stat": stat,
                "value": value,
                "unit": o.get("unit"),
                "count": o.get("reading_count"),
                "basis": o.get("aggregation_basis"),
                "start": o.get("window_start") or o.get("recorded_at"),
                "end": None,
            }
        )
    return out


def coverage_out(cov: Any) -> list[dict]:
    """Best-effort: accept a list of {sensor,status,...} or a dict holding such a list (shape depends on the engine tool)."""
    items: list = []
    if isinstance(cov, list):
        items = cov
    elif isinstance(cov, dict):
        for key in ("sensors", "items", "coverage", "per_sensor", "spans"):
            if isinstance(cov.get(key), list):
                items = cov[key]
                break
        else:
            items = [{"sensor": k, **v} for k, v in cov.items() if isinstance(v, dict) and "status" in v]
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        sensor = it.get("sensor") or it.get("sensor_name")
        status = str(it.get("status") or it.get("raw_status") or "unknown")
        if status in ("ok",):
            status = "recorded"
        elif status in ("disabled",):
            status = "off"
        elif status in ("invalid",):
            status = "no_reading"
        if status not in ("recorded", "off", "no_reading", "offline", "unknown"):
            status = "unknown"
        if sensor:
            out.append(
                {
                    "sensor": str(sensor),
                    "status": status,
                    "start": it.get("start") or it.get("window_start"),
                    "end": it.get("end") or it.get("window_end"),
                    "readings": it.get("readings"),
                    "expected": it.get("expected"),
                }
            )
    return out


def sources_out(raw: list[dict]) -> list[dict]:
    return [
        {
            "id": str(s.get("source_id") or f"s{i + 1}"),
            "kind": s.get("source_type") or "web",
            "title": s.get("title") or s.get("domain") or "source",
            "url": s.get("url"),
            "domain": s.get("domain"),
            "as_of": s.get("published_at"),
        }
        for i, s in enumerate(raw or [])
    ]


def trace_out(raw: list[dict]) -> list[dict]:
    out = []
    for i, t in enumerate(raw or []):
        summary = t.get("purpose_code") or ""
        if t.get("reason_code"):
            summary = f"{summary}: {t['reason_code']}" if summary else str(t["reason_code"])
        out.append(
            {
                "call_id": f"c{i + 1}",
                "tool": t.get("tool_name"),
                "status": t.get("status"),
                "ms": int(t["duration_ms"]) if _num(t.get("duration_ms")) is not None else None,
                "summary": summary or None,
                "args": {},
            }
        )
    return out


def charts_for(observations: list[dict], chart_points: CoveragePoints | None) -> list[dict]:
    if chart_points is None:
        return []
    charts, seen = [], set()
    for o in observations:
        s = o["sensor"]
        if s in seen or s not in CHART_SENSORS:
            continue
        pts = chart_points(s)
        if not pts:
            continue
        seen.add(s)
        charts.append(
            {
                "id": f"ch_{s}",
                "type": "line",
                "title": SENSOR_LABELS.get(s, s),
                "sensor": s,
                "unit": o.get("unit"),
                "source_call": None,
                "points": pts,
            }
        )
        if len(charts) >= 2:
            break
    return charts


def agent_a_to_app(resp: dict, *, chart_points: CoveragePoints | None = None) -> dict:
    """AgentAChatResponse (dict) -> normalised app response (without session_id / message_id)."""
    status = STATUS_MAP.get(resp.get("status", ""), "error")
    answer = str(resp.get("answer") or "")
    sents = sentences(answer)
    findings = [str(x) for x in (resp.get("key_findings") or []) if str(x).strip()]
    headline = _clip(sents[0], 160) if sents else ""
    notes = [_clip(f, 200) for f in findings[:3]] or [_clip(s, 200) for s in sents[1:4]]
    interp = str(resp.get("interpretation") or "").strip()
    advice = _clip(interp, 240) if interp and interp != headline else None
    obs = observations_out(resp.get("relevant_numerical_observations") or [])
    reason = resp.get("error_code")
    if status in ("unavailable", "error") and not reason:
        reason = "text_generation_unavailable" if resp.get("text_generation_status") == "unavailable" else "agent_error"
    timings = resp.get("timings") or {}
    display = {
        "headline": headline,
        "notes": notes,
        "charts": charts_for(obs, chart_points),
        "badges": [],
        "advice": advice,
        "follow_ups": [],
    }
    return {
        "request_id": resp.get("request_id"),
        "status": status,
        "reason": reason,
        "language": resp.get("language", "en"),
        "display": display,
        "observations": obs,
        "coverage": coverage_out(resp.get("sensor_coverage")),
        "sources": sources_out(resp.get("sources") or []),
        "answer_text": answer,
        "details": {
            "trace": trace_out(resp.get("execution_trace") or []),
            "provider": {
                "name": resp.get("llm_provider"),
                "model": resp.get("llm_model"),
                "fallback_used": bool(resp.get("fallback_used")),
                "reason": resp.get("fallback_reason"),
            },
            "planner": {"groups": list(resp.get("tools_invoked") or [])},
            "translation": {"status": resp.get("translation_status", "not_requested")},
            "latency_ms": int(timings.get("total_ms", 0) or 0),
            "warnings": list(resp.get("warnings") or []),
            "english_message": None,
            "english_answer": None,
        },
    }


def agent_b_to_result(detail: dict) -> dict:
    """AgentBExecutionResponse (dict, as stored in ``diagnoses.detailed_response``) -> app ``DiagnosisResult``."""
    canon = detail.get("canonical_diagnosis") or {}
    over = detail.get("overview") or {}
    status = {"partial": "partial", "failed": "error"}.get(detail.get("status", ""), "ok")
    evidence = [str(x) for x in (canon.get("visible_evidence") or [])][:3]
    highlights = [str(x) for x in (over.get("treatment_highlights") or [])]
    retake = [str(x) for x in (over.get("recommended_capture") or canon.get("recommended_capture") or [])]
    plant, condition = canon.get("plant") or over.get("plant") or "", canon.get("condition") or over.get("condition") or ""
    summary_sents = sentences(str(over.get("summary") or ""))
    if detail.get("status") == "needs_retake":
        headline, notes = "Photo is not clear enough to judge", retake[:3]
    elif detail.get("status") == "not_plant" or canon.get("is_plant") is False:
        headline, notes = "No plant found in this photo", retake[:3]
    else:
        headline = _clip(summary_sents[0], 160) if summary_sents else _clip(f"{plant}: {condition}".strip(": "), 160)
        notes = evidence or [_clip(s, 200) for s in summary_sents[1:4]]
    advice = _clip(highlights[0], 240) if highlights else None
    env = detail.get("farm_context") or {}
    env_note = env.get("summary") if isinstance(env.get("summary"), str) else None
    conf = _num(canon.get("confidence"))
    visual = {
        "is_plant": bool(canon.get("is_plant", True)),
        "plant": plant or None,
        "health_status": canon.get("health_status", "uncertain"),
        "diagnosis": canon.get("possible_diagnosis") or condition or None,
        "evidence": evidence,
        "severity": "unknown",
        "confidence": (conf / 100.0 if conf is not None and conf > 1.0 else conf),
        "image_quality": canon.get("image_quality"),
    }
    return {
        "status": status,
        "reason": None if status == "ok" else detail.get("stage"),
        "display": {
            "headline": headline,
            "notes": notes[:3],
            "charts": [],
            "badges": [str(visual["health_status"])],
            "advice": advice,
            "follow_ups": [],
        },
        "visual": visual,
        "environment": {
            "observations": observations_out(env.get("observations") or []) if isinstance(env.get("observations"), list) else [],
            "coverage": coverage_out(env.get("coverage_and_quality") or env.get("coverage")),
            "note": env_note,
        },
        "research": {"sources": sources_out(detail.get("sources") or [])},
        "details": {
            "trace": trace_out(detail.get("tool_trace") or []),
            "provider": {"name": "agent_b", "model": None, "fallback_used": False, "reason": None},
            "planner": {"groups": list((detail.get("tool_summary") or {}).get("succeeded") or [])},
            "translation": {"status": detail.get("translation_status", "not_requested")},
            "latency_ms": int((detail.get("timings") or {}).get("total_ms", 0) or 0),
            "warnings": list(detail.get("warnings") or []),
            "english_message": None,
            "english_answer": None,
        },
    }


def readiness_to_caps(ready: dict | None) -> dict:
    """Engine ``GET /readiness`` -> the flat-ish document the app's status sheet understands."""
    if not ready:
        return {}
    llm, farm = ready.get("text_llm") or {}, ready.get("farm_data") or {}
    prov = ready.get("providers") or {}
    vision = ready.get("vision") or {}
    caps: dict[str, Any] = {
        "status": ready.get("status"),
        "llm": {
            "primary": {"configured": bool(llm.get("primary_configured")), "available": bool(llm.get("primary_available"))},
            "fallback": {"configured": bool(llm.get("fallback_configured")), "available": bool(llm.get("fallback_available"))},
        },
        "vision": bool(vision.get("ready")),
        "farm_db": bool(farm.get("connected")),
        "embeddings": bool(farm.get("semantic_search_ready")),
        "web_search": bool(prov.get("web_search")),
        "translation": bool(prov.get("translation")),
        "weather": bool(prov.get("weather")),
        "nearby_shops": bool(prov.get("nearby_agri_shops")),
    }
    return caps
