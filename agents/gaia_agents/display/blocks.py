"""Deterministic display construction: headline, <=3 notes, charts, badges, follow-ups -- all from tool results and
per-language templates. No LLM text and no LLM arithmetic ever reaches these fields."""

from __future__ import annotations

from datetime import datetime, timezone

from ..data import sensors as S
from ..tools.base import ToolContext
from . import i18n

MAX_NOTES = 3


def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _fmt(sensor: str, stat: str, v: float | None) -> str:
    spec = S.SENSORS.get(sensor)
    dec = spec.decimals if spec else 1
    if stat == "mean" or stat == "std":
        return i18n.fmt_num(v, 1)
    if stat == "count":
        return i18n.fmt_num(v, 0)
    return i18n.fmt_num(v, max(dec, 1) if (spec and dec) else 1, trim=True)


def _unit(sensor: str) -> str:
    return S.unit_for(sensor)


def _group_observations(ctx: ToolContext) -> dict[tuple[str, str], dict[str, dict]]:
    groups: dict[tuple[str, str], dict[str, dict]] = {}
    for o in ctx.observations:
        if o["basis"] == "coverage":
            continue
        groups.setdefault((o["source_call"], o["sensor"]), {})[o["stat"]] = o
    return groups


def build_candidates(ctx: ToolContext, lang: str) -> list[dict]:
    """Fact candidates ordered by priority. Each: {p, short, detail, full}."""
    lang = i18n.norm_lang(lang)
    tz, now = ctx.tz, ctx.now
    cands: list[dict] = []
    ranges = ctx.extra.get("ranges", {})

    for (call_id, sensor), stats in _group_observations(ctx).items():
        name = i18n.sensor_name(lang, sensor)
        unit = _unit(sensor)
        period = i18n.period_label(lang, ranges.get(call_id), tz)
        if "latest" in stats:
            o = stats["latest"]
            band = S.band_for(sensor, o["value"])
            blabel = i18n.band_label(lang, band.key if band else None)
            clock = i18n.fmt_clock(_dt(o["end"]), tz, now)
            kw = dict(sensor=name, value=_fmt(sensor, "latest", o["value"]), unit=unit, time=clock)
            text = i18n.t(lang, "latest", band=blabel, **kw) if blabel else i18n.t(lang, "latest_noband", **kw)
            cands.append({"p": 10, "short": text, "detail": None, "full": text})
        elif "mean" in stats and "min" in stats and "max" in stats:
            m, lo, hi = stats["mean"], stats["min"], stats["max"]
            cnt = int(stats["count"]["value"]) if "count" in stats and stats["count"]["value"] is not None else m["count"]
            short = i18n.t(lang, "single_stat", sensor=name, period=period, stat=i18n.t(lang, "stat_mean"),
                           value=_fmt(sensor, "mean", m["value"]), unit=unit)
            detail = i18n.t(lang, "range_count", sensor=name, min=_fmt(sensor, "min", lo["value"]),
                            max=_fmt(sensor, "max", hi["value"]), unit=unit, count=cnt)
            full = i18n.t(lang, "mean_range", sensor=name, period=period, mean=_fmt(sensor, "mean", m["value"]),
                          min=_fmt(sensor, "min", lo["value"]), max=_fmt(sensor, "max", hi["value"]), unit=unit,
                          count=cnt)
            cands.append({"p": 10, "short": short, "detail": detail, "full": full})
        else:
            for st, o in stats.items():
                if st in ("mean", "min", "max", "count", "std", "first", "last"):
                    text = i18n.t(lang, "single_stat", sensor=name, period=period,
                                  stat=i18n.t(lang, f"stat_{st}"), value=_fmt(sensor, st, o["value"]),
                                  unit="" if st == "count" else unit)
                    cands.append({"p": 11, "short": text, "detail": None, "full": text})
                    break

    for nd in ctx.extra.get("no_data", []):
        name = i18n.sensor_name(lang, nd["sensor"])
        period = i18n.period_label(lang, nd.get("range"), tz)
        why = nd.get("why")
        text = (i18n.t(lang, "no_data_reason", sensor=name, period=period, reason=i18n.status_label(lang, why))
                if why else i18n.t(lang, "no_data", sensor=name, period=period))
        cands.append({"p": 12, "short": text, "detail": None, "full": text})

    for cc in ctx.extra.get("coverage_calls", []):
        for sensor, segs in cc["segments"].items():
            bad = [s for s in segs if s["status"] != "recorded"]
            if not bad:
                continue
            longest = max(bad, key=lambda s: _dt(s["end"]) - _dt(s["start"]))
            span = f"{i18n.fmt_clock(_dt(longest['start']), tz, now)}–{i18n.fmt_clock(_dt(longest['end']), tz, now)}"
            text = i18n.t(lang, "cov_segment", sensor=i18n.sensor_name(lang, sensor),
                          status=i18n.status_label(lang, longest["status"]), span=span)
            cands.append({"p": 20, "short": text, "detail": None, "full": text})

    w = ctx.extra.get("weather")
    if w and w.get("days"):
        d0 = w["days"][0]
        text = i18n.t(lang, "weather_today", min=i18n.fmt_num(d0["tmin"], 0), max=i18n.fmt_num(d0["tmax"], 0),
                      p=i18n.fmt_num(d0.get("rain_prob") or 0, 0))
        cands.append({"p": 15, "short": text, "detail": None, "full": text})
        total = sum(float(d.get("rain_mm") or 0) for d in w["days"])
        if total >= 1:
            t2 = i18n.t(lang, "weather_rain", mm=i18n.fmt_num(total, 0), n=len(w["days"]))
            cands.append({"p": 16, "short": t2, "detail": None, "full": t2})

    shops = ctx.extra.get("shops")
    if shops:
        text = i18n.t(lang, "shops_nearest", name=shops[0]["name"], km=i18n.fmt_num(shops[0]["km"], 1, trim=True))
        cands.append({"p": 18, "short": text, "detail": None, "full": text})

    sess = ctx.extra.get("sessions")
    if sess is not None and sess:
        total = sum(s["minutes"] for s in sess)
        period = i18n.period_label(lang, ctx.extra.get("sessions_range"), tz)
        text = i18n.t(lang, "sessions", n=len(sess), minutes=i18n.fmt_num(total, 0), period=period)
        cands.append({"p": 25, "short": text, "detail": None, "full": text})

    hits = ctx.extra.get("knowledge_hits", 0)
    if hits:
        text = i18n.t(lang, "knowledge_found", n=hits)
        cands.append({"p": 30, "short": text, "detail": None, "full": text})

    cands.sort(key=lambda c: c["p"])  # stable: tool order preserved within a priority
    return cands


def headline_and_notes(cands: list[dict], lang: str) -> tuple[str, list[str]]:
    if not cands:
        return "", []
    first = cands[0]
    notes: list[str] = []
    if first["detail"]:
        notes.append(first["detail"])
    for c in cands[1:]:
        notes.append(c["full"])
    return first["short"], notes[:MAX_NOTES]


def _round(v, d=2):
    return None if v is None else round(float(v), d)


def build_charts(ctx: ToolContext, lang: str) -> list[dict]:
    lang = i18n.norm_lang(lang)
    charts: list[dict] = []
    seen_sensors: set[str] = set()
    for req in ctx.chart_requests:
        if len(charts) >= 2:
            break
        data = ctx.series.get(req["call_id"])
        if not data:
            continue
        kind = req["kind"]
        if kind in ("series", "gauge"):
            sensor = req["sensor"]
            if sensor in seen_sensors:
                continue
            title = i18n.sensor_name(lang, sensor)
            if kind == "series":
                pts = [{"t": p["t"], "v": _round(p["mean"]), "min": _round(p["min"]), "max": _round(p["max"])}
                       for p in data.get("points", []) if p.get("mean") is not None]
                if len(pts) < 2:
                    continue
                charts.append({"id": f"c{len(charts) + 1}", "type": "bar" if data.get("span_days", 0) > 3 else "line",
                               "title": title, "sensor": sensor, "unit": data["unit"], "source_call": req["call_id"],
                               "points": pts})
            else:
                spec = S.SENSORS.get(sensor)
                band = {"key": data.get("band"), "label": i18n.band_label(lang, data.get("band")),
                        "tone": data.get("tone") or "info", "min": spec.valid_min if spec else 0,
                        "max": spec.valid_max if spec else 100}
                charts.append({"id": f"c{len(charts) + 1}", "type": "gauge", "title": title, "sensor": sensor,
                               "unit": data["unit"], "source_call": req["call_id"], "value": _round(data["value"]),
                               "band": band})
            seen_sensors.add(sensor)
        elif kind == "coverage":
            segs_by = data.get("segments", {})
            worst = max(segs_by, key=lambda s: sum(1 for x in segs_by[s] if x["status"] != "recorded"), default=None)
            if worst is None:
                continue
            segs = [{"start": s["start"], "end": s["end"], "status": s["status"]} for s in segs_by[worst]]
            charts.append({"id": f"c{len(charts) + 1}", "type": "coverage",
                           "title": f"{i18n.t(lang, 'chart_coverage')} – {i18n.sensor_name(lang, worst)}",
                           "sensor": worst, "source_call": req["call_id"], "segments": segs})
    w = ctx.extra.get("weather")
    if len(charts) < 2 and w and w.get("days") and sum(float(d.get("rain_mm") or 0) for d in w["days"]) > 0:
        pts = [{"t": f"{d['date']}T00:00:00Z", "v": _round(d.get("rain_mm") or 0)} for d in w["days"]]
        if len(pts) >= 2:
            charts.append({"id": f"c{len(charts) + 1}", "type": "bar", "title": i18n.t(lang, "chart_rain"),
                           "unit": "mm", "points": pts})
    return charts


def build_badges(ctx: ToolContext, status: str, translated: bool, fallback_used: bool, used_general: bool) -> list[str]:
    badges: list[str] = []
    tools = {c.tool for c in ctx.calls if c.status in ("ok", "no_data")}
    if tools & {"farm_telemetry_query", "farm_coverage", "farm_context", "rover_sessions"}:
        badges.append("farm_data")
    if "farm_semantic_search" in tools:
        badges.append("knowledge")
    if tools & {"web_search", "remedy_research", "treatment_verification"}:
        badges.append("web")
    if "policy_search" in tools:
        badges.append("policy")
    if "weather" in tools:
        badges.append("weather")
    if "nearby_shops" in tools:
        badges.append("shops")
    if used_general:
        badges.append("general")
    if status == "partial" or ctx.extra.get("lexical_only") or any("embedding" in w for w in ctx.warnings):
        badges.append("partial")
    if translated:
        badges.append("translated")
    if fallback_used:
        badges.append("cloud_fallback")
    return list(dict.fromkeys(badges))


def build_follow_ups(ctx: ToolContext, lang: str) -> list[str]:
    tools = {c.tool for c in ctx.calls if c.status in ("ok", "no_data")}
    out: list[str] = []
    if "farm_telemetry_query" in tools and "farm_coverage" not in tools:
        out.append(i18n.t(lang, "fu_coverage"))
    if "farm_telemetry_query" in tools:
        out.append(i18n.t(lang, "fu_week"))
    if tools & {"farm_telemetry_query", "farm_context"} and "weather" not in tools:
        out.append(i18n.t(lang, "fu_weather"))
    return out[:2]


def observation_models(ctx: ToolContext) -> list[dict]:
    return [o for o in ctx.observations if o["basis"] != "coverage"]


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
