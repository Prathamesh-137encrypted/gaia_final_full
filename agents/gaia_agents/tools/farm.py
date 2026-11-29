"""Farm tools: typed args -> validated -> fixed-template SQL over the five approved views.

The model chooses a tool and fills arguments; it never writes SQL. ``farm_id`` and the timezone come from the trusted
request context. Numbers returned are authoritative: the model must quote them, never recompute them.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from ..data import sensors as S
from ..data.embedder import BackendEmbedder, EmbeddingUnavailable
from ..data.provider import FarmDataError, FarmDataUnavailable, PostgresViewProvider
from ..data.timeutil import RangeError, clip_to_now, iso, parse_iso, resolve_range
from .base import Tool, ToolContext, ToolResult

SensorName = str


class RangeSpec(BaseModel):
    """A time range: a token (resolved in code) or an explicit start/end."""

    token: str | None = Field(default=None, description=(
        "now | today | day:-1 (yesterday) | last_hours:6 | last_days:7 | daypart:-1:morning "
        "(morning|afternoon|evening|night)"))
    start: str | None = Field(default=None, description="ISO-8601 start (only with end)")
    end: str | None = Field(default=None, description="ISO-8601 end (only with start)")

    @model_validator(mode="before")
    @classmethod
    def _coerce(cls, v):
        if isinstance(v, str):
            return {"token": v}
        return v

    @model_validator(mode="after")
    def _need_one(self):
        if not self.token and not (self.start and self.end):
            raise ValueError("range needs a token or both start and end")
        return self

    def as_spec(self) -> dict:
        return {"token": self.token} if self.token else {"start": self.start, "end": self.end}


def _check_sensor(v: Any) -> str:
    key = S.normalize_sensor(v)
    if key is None:
        raise ValueError(f"unknown sensor {v!r}; allowed: {', '.join(S.STORED_SENSORS)}")
    return key


class TelemetryArgs(BaseModel):
    sensor: str = Field(description=f"One of: {', '.join(S.STORED_SENSORS)}")
    stat: Literal["mean", "min", "max", "count", "std", "first", "last", "latest", "series"] = Field(
        default="mean", description="mean/min/max/count/std/first/last over the range, latest reading, or series")
    range: RangeSpec = Field(default_factory=lambda: RangeSpec(token="today"),
                             description="Time range token or start/end")
    resolution: Literal["auto", "window", "raw"] = Field(
        default="auto", description="auto=5-minute windows plus raw edges (exact); raw=individual readings only")
    show_chart: bool = Field(default=True, description="Attach a chart for this sensor to the answer")

    @field_validator("sensor")
    @classmethod
    def _sensor(cls, v):
        return _check_sensor(v)


class CoverageArgs(BaseModel):
    sensors: list[str] | None = Field(default=None, description="Sensors to check; omit for all")
    range: RangeSpec = Field(default_factory=lambda: RangeSpec(token="today"))
    show_chart: bool = Field(default=True, description="Attach a status strip chart")

    @field_validator("sensors")
    @classmethod
    def _sensors(cls, v):
        return None if not v else [_check_sensor(s) for s in v][:6]


class SemanticArgs(BaseModel):
    query: str = Field(min_length=2, max_length=300, description="What to look for in the farm's own records (English)")
    source_types: list[str] | None = Field(default=None, description=f"Optional filter: {', '.join(S.SOURCE_TYPES)}")
    range: RangeSpec | None = Field(default=None, description="Optional time filter")
    top_k: int = Field(default=5, ge=1, le=8)

    @field_validator("source_types")
    @classmethod
    def _stypes(cls, v):
        if not v:
            return None
        bad = [x for x in v if x not in S.SOURCE_TYPES]
        if bad:
            raise ValueError(f"unknown source_types {bad}")
        return v


class ContextArgs(BaseModel):
    focus: Literal["diagnosis", "period", "latest"] = Field(
        description="diagnosis: conditions around a past diagnosis; period: stats for a range; latest: current state")
    range: RangeSpec | None = Field(default=None, description="For focus=period")
    around: str | None = Field(default=None, description="ISO time to centre on (focus=diagnosis); default: the most recent diagnosis")
    sensors: list[str] | None = Field(default=None, description="Subset of sensors; omit for the main ones")
    window_minutes: int = Field(default=60, ge=10, le=720, description="Half-width around `around`")

    @field_validator("sensors")
    @classmethod
    def _sensors(cls, v):
        return None if not v else [_check_sensor(s) for s in v][:6]


class SessionsArgs(BaseModel):
    range: RangeSpec = Field(default_factory=lambda: RangeSpec(token="last_days:7"))


MAIN_SENSORS = ["temperature", "humidity", "soil_moisture", "mq5", "mq6"]


def _r(v: float | None, d: int = 4) -> float | None:
    return None if v is None else round(float(v), d)


def _db_failure(exc: Exception) -> ToolResult:
    if isinstance(exc, FarmDataUnavailable):
        return ToolResult(ok=False, status="unavailable", reason="farm_db_unavailable",
                          summary="farm database unavailable", data={"error": "farm database unavailable"})
    if isinstance(exc, FarmDataError):
        return ToolResult(ok=False, status="error", reason=str(exc), summary=f"query failed: {exc}",
                          data={"error": f"query failed: {exc}"})
    if isinstance(exc, RangeError):
        return ToolResult(ok=False, status="error", reason="invalid_range", summary=str(exc),
                          data={"error": str(exc)})
    raise exc


def make_farm_tools(provider: PostgresViewProvider, embedder: BackendEmbedder) -> list[Tool]:
    def run(fn, *a, **kw):
        return asyncio.to_thread(fn, *a, **kw)

    def resolve(ctx: ToolContext, rng: RangeSpec):
        r = resolve_range(rng.as_spec(), ctx.tz, ctx.now)
        return clip_to_now(r, ctx.now)

    async def coverage_for(ctx: ToolContext, sensors: list[str], start: datetime, end: datetime):
        rows = await run(provider.coverage_buckets, ctx.farm_id, sensors, start, end)
        return PostgresViewProvider.coverage_segments(rows)

    def reason_from_coverage(segs: list[dict]) -> str | None:
        """Why there is no data: the dominant non-recorded status (never 'zero')."""
        tally: dict[str, int] = {}
        for s in segs:
            if s["status"] != "recorded":
                tally[s["status"]] = tally.get(s["status"], 0) + 1
        return max(tally, key=tally.get) if tally else None

    # ------------------------------------------------------------------ telemetry
    async def telemetry(ctx: ToolContext, a: TelemetryArgs, call_id: str) -> ToolResult:
        try:
            rng = resolve(ctx, a.range)
            unit = S.unit_for(a.sensor)
            rdict = rng.as_dict()
            ctx.extra.setdefault("ranges", {})[call_id] = rdict
            if a.stat == "latest":
                latest = await run(provider.latest, ctx.farm_id, a.sensor, ctx.now)
                if latest is None:
                    segs = (await coverage_for(ctx, [a.sensor], ctx.now - timedelta(hours=6), ctx.now)).get(a.sensor, [])
                    return ToolResult(status="no_data", reason="no_readings",
                                      data={"sensor": a.sensor, "unit": unit,
                                            "why_missing": reason_from_coverage(segs)},
                                      summary=f"no {a.sensor} readings")
                band = S.band_for(a.sensor, latest["value"])
                ctx.add_observation(call_id, a.sensor, "latest", latest["value"], unit, 1, "latest",
                                    latest["ts"], latest["ts"])
                ctx.series[call_id] = {"sensor": a.sensor, "unit": unit, "kind": "latest", "value": latest["value"],
                                       "band": band.key if band else None, "tone": band.tone if band else None,
                                       "ts": latest["ts"]}
                if a.show_chart:
                    ctx.chart_requests.append({"call_id": call_id, "kind": "gauge", "sensor": a.sensor})
                return ToolResult(data={"sensor": a.sensor, "unit": unit, "stat": "latest",
                                        "latest": {"value": _r(latest["value"]), "ts": latest["ts"],
                                                   "band": band.key if band else None},
                                        "note": "quote values exactly as given"},
                                  summary=f"latest {a.sensor}={_r(latest['value'], 2)}{unit}")

            stats = await run(provider.window_stats, ctx.farm_id, a.sensor, rng.start, rng.end, a.resolution)
            start_s, end_s = iso(rng.start), iso(rng.end)
            if stats["count"] == 0:
                segs = (await coverage_for(ctx, [a.sensor], rng.start, rng.end)).get(a.sensor, [])
                why = reason_from_coverage(segs)
                ctx.extra.setdefault("no_data", []).append({"sensor": a.sensor, "range": rdict, "why": why})
                return ToolResult(status="no_data", reason="no_readings",
                                  data={"sensor": a.sensor, "unit": unit, "range": rdict, "count": 0,
                                        "why_missing": why,
                                        "note": "no readings in this period; do not assume zero"},
                                  summary=f"no {a.sensor} readings in range (why: {why or 'unknown'})")
            basis = stats["basis"]
            for stat_name in ("mean", "min", "max", "count", "std"):
                val = stats["count"] if stat_name == "count" else stats[stat_name]
                ctx.add_observation(call_id, a.sensor, stat_name, val, "" if stat_name == "count" else unit,
                                    stats["count"], basis, start_s, end_s)
            for stat_name in ("first", "last"):
                ctx.add_observation(call_id, a.sensor, stat_name, stats[stat_name]["value"], unit, stats["count"],
                                    basis, start_s, end_s)
            ctx.extra.setdefault("telemetry", []).append(
                {"call_id": call_id, "sensor": a.sensor, "stat": a.stat, "range": rdict, "stats": stats})
            # series for charts (not returned to the LLM to save tokens)
            if a.show_chart or a.stat == "series":
                try:
                    ser = await run(provider.series, ctx.farm_id, a.sensor, rng.start, rng.end, a.resolution)
                    ctx.series[call_id] = {"sensor": a.sensor, "unit": unit, "kind": "series",
                                           "points": ser["points"], "bucket_seconds": ser["bucket_seconds"],
                                           "span_days": rng.span.total_seconds() / 86400}
                    if a.show_chart:
                        ctx.chart_requests.append({"call_id": call_id, "kind": "series", "sensor": a.sensor})
                except (FarmDataError, FarmDataUnavailable):
                    ctx.warn("chart_series_unavailable")
            data = {
                "sensor": a.sensor, "unit": unit, "range": rdict, "basis": basis, "count": stats["count"],
                "mean": _r(stats["mean"]), "min": _r(stats["min"]), "max": _r(stats["max"]),
                "std": _r(stats["std"]), "first": {**stats["first"], "value": _r(stats["first"]["value"])},
                "last": {**stats["last"], "value": _r(stats["last"]["value"])},
                "min_at": stats["min_ts"], "max_at": stats["max_ts"],
                "note": ("mean is the exact count-weighted mean of the raw readings; quote these numbers exactly, "
                         "never recompute or round differently"),
            }
            if a.stat == "series":
                ser = ctx.series.get(call_id, {}).get("points", [])
                data["series_points"] = len(ser)
            return ToolResult(data=data, summary=(
                f"{a.sensor}: n={stats['count']} mean={_r(stats['mean'], 2)} min={_r(stats['min'], 2)} "
                f"max={_r(stats['max'], 2)} ({basis})"))
        except (RangeError, FarmDataError, FarmDataUnavailable) as exc:
            return _db_failure(exc)

    # ------------------------------------------------------------------ coverage
    async def coverage(ctx: ToolContext, a: CoverageArgs, call_id: str) -> ToolResult:
        try:
            rng = resolve(ctx, a.range)
            sensors = a.sensors or list(S.STORED_SENSORS)
            segs_by = await coverage_for(ctx, sensors, rng.start, rng.end)
            report: dict[str, Any] = {}
            for sensor in sensors:
                segs = segs_by.get(sensor, [])
                totals: dict[str, int] = {}
                for s in segs:
                    totals[s["status"]] = totals.get(s["status"], 0) + 1
                report[sensor] = {
                    "bucket_counts": totals,
                    "segments": segs[:12],
                    "truncated": len(segs) > 12,
                    "meaning": {"off": "switched off by the farmer (not a fault)",
                                "no_reading": "on, but nothing valid (warming up / null)",
                                "offline": "rover not connected", "unknown": "no switch information",
                                "recorded": "readings were stored"},
                    "no_coverage_rows": not segs,
                }
                for s in segs:
                    ctx.coverage.append({"sensor": sensor, "status": s["status"], "start": s["start"],
                                         "end": s["end"], "readings": s["readings"], "expected": s["expected"]})
                if not segs:
                    ctx.coverage.append({"sensor": sensor, "status": "unknown", "start": iso(rng.start),
                                         "end": iso(rng.end), "readings": 0, "expected": 0})
            ctx.series[call_id] = {"kind": "coverage", "range": rng.as_dict(), "segments": segs_by,
                                   "sensors": sensors}
            ctx.extra.setdefault("coverage_calls", []).append({"call_id": call_id, "range": rng.as_dict(),
                                                              "sensors": sensors, "segments": segs_by})
            if a.show_chart and any(s["status"] != "recorded" for segs in segs_by.values() for s in segs):
                ctx.chart_requests.append({"call_id": call_id, "kind": "coverage"})
            return ToolResult(data={"range": rng.as_dict(), "sensors": report,
                                    "note": "off != missing != offline; never treat absent data as zero"},
                              summary=f"coverage for {len(sensors)} sensors")
        except (RangeError, FarmDataError, FarmDataUnavailable) as exc:
            return _db_failure(exc)

    # ------------------------------------------------------------------ semantic search
    async def semantic(ctx: ToolContext, a: SemanticArgs, call_id: str) -> ToolResult:
        try:
            start = end = None
            if a.range:
                r = resolve(ctx, a.range)
                start, end = r.start, r.end
            k = a.top_k
            lexical = await run(provider.knowledge_lexical, ctx.farm_id, a.query, a.source_types, start, end, k * 2)
            vector: list[dict] = []
            unavailable: str | None = None
            try:
                qvec = await embedder.embed_query(a.query)
                vector = await run(provider.knowledge_vector, ctx.farm_id, qvec, a.source_types, start, end, k * 2)
            except EmbeddingUnavailable as exc:
                unavailable = exc.reason
            fused: dict[str, dict] = {}
            for name, lst in (("vector", vector), ("lexical", lexical)):
                for rank, item in enumerate(lst, start=1):
                    cur = fused.setdefault(item["id"], {**item, "matched_by": [], "rrf": 0.0})
                    cur["rrf"] += 1.0 / (60 + rank)
                    cur["matched_by"].append(name)
            ranked = sorted(fused.values(), key=lambda x: -x["rrf"])[:k]
            partial = unavailable is not None
            if partial:
                ctx.warn(unavailable)
            if not ranked:
                return ToolResult(status="no_data", reason=unavailable or "no_matches", partial=partial,
                                  data={"results": [], "retrieval": "lexical_only" if partial else "hybrid",
                                        "unavailable_components": ["vector"] if partial else []},
                                  summary="no matching farm records")
            results = []
            for it in ranked:
                sid = ctx.next_src_id("knowledge")
                ctx.sources.append({"id": sid, "kind": "knowledge", "title": it["title"], "url": None,
                                    "domain": None, "as_of": it.get("time_start")})
                results.append({"source": sid, "type": it["source_type"], "title": it["title"],
                                "content": it["content"][:600], "time_start": it["time_start"],
                                "time_end": it["time_end"], "matched_by": it["matched_by"],
                                "score": round(it["rrf"], 5)})
            ctx.extra["knowledge_hits"] = ctx.extra.get("knowledge_hits", 0) + len(results)
            return ToolResult(partial=partial, reason=unavailable,
                              data={"results": results, "retrieval": "lexical_only" if partial else "hybrid",
                                    "unavailable_components": ["vector"] if partial else [],
                                    "note": "records are AI-built summaries/notes; numbers in them are not "
                                            "authoritative -- use farm_telemetry_query for exact values"},
                              summary=f"{len(results)} records ({'lexical only' if partial else 'hybrid'})")
        except (RangeError, FarmDataError, FarmDataUnavailable) as exc:
            return _db_failure(exc)

    # ------------------------------------------------------------------ sessions
    async def sessions(ctx: ToolContext, a: SessionsArgs, call_id: str) -> ToolResult:
        try:
            rng = resolve(ctx, a.range)
            rows = await run(provider.sessions, ctx.farm_id, rng.start, rng.end)
            ctx.extra["sessions"] = rows
            ctx.extra["sessions_range"] = rng.as_dict()
            return ToolResult(status="ok" if rows else "no_data", reason=None if rows else "no_sessions",
                              data={"range": rng.as_dict(), "sessions": rows, "count": len(rows),
                                    "total_minutes": round(sum(r["minutes"] for r in rows), 1)},
                              summary=f"{len(rows)} rover sessions")
        except (RangeError, FarmDataError, FarmDataUnavailable) as exc:
            return _db_failure(exc)

    # ------------------------------------------------------------------ context (composes the others)
    async def context(ctx: ToolContext, a: ContextArgs, call_id: str) -> ToolResult:
        try:
            sensors = a.sensors or MAIN_SENSORS
            out: dict[str, Any] = {"latest_measurements": [], "statistical_summaries": [],
                                   "historical_diagnoses": [], "coverage": [], "partial": []}
            if a.focus == "latest":
                for sensor in sensors:
                    latest = await run(provider.latest, ctx.farm_id, sensor, ctx.now)
                    if latest:
                        band = S.band_for(sensor, latest["value"])
                        unit = S.unit_for(sensor)
                        ctx.add_observation(call_id, sensor, "latest", latest["value"], unit, 1, "latest",
                                            latest["ts"], latest["ts"])
                        out["latest_measurements"].append({"sensor": sensor, "unit": unit, "ts": latest["ts"],
                                                           "value": _r(latest["value"]),
                                                           "band": band.key if band else None})
                    else:
                        out["latest_measurements"].append({"sensor": sensor, "value": None, "note": "no recent reading"})
                rng_start, rng_end = ctx.now - timedelta(hours=2), ctx.now
            else:
                if a.focus == "diagnosis":
                    centre = None
                    if a.around:
                        centre = parse_iso(a.around)
                    else:
                        recent = await run(provider.knowledge_recent, ctx.farm_id, ["diagnosis"], 3)
                        out["historical_diagnoses"] = [
                            {"title": c["title"], "content": c["content"][:400], "time": c["time_start"],
                             "kind": "historical AI diagnosis (not a measurement)"} for c in recent]
                        if recent and recent[0]["time_start"]:
                            centre = parse_iso(recent[0]["time_start"])
                    if centre is None:
                        return ToolResult(status="no_data", reason="no_diagnosis_found",
                                          data=out, summary="no diagnosis to centre on")
                    half = timedelta(minutes=a.window_minutes)
                    rng_start, rng_end = centre - half, min(centre + half, ctx.now)
                else:
                    if a.range is None:
                        return ToolResult(ok=False, status="error", reason="invalid_arguments",
                                          summary="focus=period needs a range", data={"error": "range required"})
                    r = resolve(ctx, a.range)
                    rng_start, rng_end = r.start, r.end
                    ctx.extra.setdefault("ranges", {})[call_id] = r.as_dict()
                if a.focus == "diagnosis":
                    ctx.extra.setdefault("ranges", {})[call_id] = {"start": iso(rng_start), "end": iso(rng_end),
                                                                  "kind": "custom", "n": None, "part": None}
                for sensor in sensors:
                    st = await run(provider.window_stats, ctx.farm_id, sensor, rng_start, rng_end, "auto")
                    unit = S.unit_for(sensor)
                    if st["count"]:
                        for stat_name in ("mean", "min", "max"):
                            ctx.add_observation(call_id, sensor, stat_name, st[stat_name], unit, st["count"],
                                                st["basis"], iso(rng_start), iso(rng_end))
                        ctx.add_observation(call_id, sensor, "count", st["count"], "", st["count"], st["basis"],
                                            iso(rng_start), iso(rng_end))
                        out["statistical_summaries"].append(
                            {"sensor": sensor, "unit": unit, "count": st["count"], "mean": _r(st["mean"]),
                             "min": _r(st["min"]), "max": _r(st["max"]), "basis": st["basis"],
                             "kind": "deterministic statistic over stored readings"})
                    else:
                        out["statistical_summaries"].append({"sensor": sensor, "count": 0, "note": "no readings"})
            segs_by = await coverage_for(ctx, sensors, rng_start, rng_end)
            for sensor, segs in segs_by.items():
                for s in segs:
                    ctx.coverage.append({"sensor": sensor, "status": s["status"], "start": s["start"],
                                         "end": s["end"], "readings": s["readings"], "expected": s["expected"]})
                    if s["status"] != "recorded":
                        out["coverage"].append({"sensor": sensor, **{k: s[k] for k in ("status", "start", "end")}})
            ctx.extra["context_window"] = {"start": iso(rng_start), "end": iso(rng_end), "focus": a.focus}
            out["window"] = {"start": iso(rng_start), "end": iso(rng_end)}
            out["note"] = ("measurements and statistical summaries are real data; historical diagnoses are AI "
                           "records; environmental context never proves the cause of a disease")
            return ToolResult(data=out, summary=f"context ({a.focus}) over {len(sensors)} sensors")
        except (RangeError, FarmDataError, FarmDataUnavailable) as exc:
            return _db_failure(exc)

    T = 45.0
    return [
        Tool("farm_telemetry_query", "farm", (
            "Exact statistics from the farmer's own rover sensors (temperature, humidity, soil_moisture, "
            "soil_moisture_adc, mq5, mq6) over a time range: mean/min/max/count/std/first/last, the latest reading, "
            "or a series. ALWAYS use this for any number about the farm; never guess. MQ values are relative gas "
            "indices, not ppm."), TelemetryArgs, telemetry, T),
        Tool("farm_coverage", "farm", (
            "Explains WHY readings are missing: per sensor, which periods were recorded, switched off by the "
            "farmer (off), warming up/null (no_reading), rover disconnected (offline) or unknown. Use for 'was the "
            "sensor on?' or when a query returns no data."), CoverageArgs, coverage, T),
        Tool("farm_semantic_search", "farm", (
            "Search the farm's own written records: rover session/daily summaries, event notes, past diagnoses and "
            "the farmer's notes (hybrid vector + keyword). Use for 'what did I note', 'any unusual gas readings', "
            "'past disease'. Not for exact numbers."), SemanticArgs, semantic, T),
        Tool("farm_context", "farm", (
            "Combined farm context: focus=latest (current readings), focus=period (stats for a range) or "
            "focus=diagnosis (conditions around a past diagnosis). Keeps measurements, statistics and historical "
            "AI diagnoses separate."), ContextArgs, context, 60.0),
        Tool("rover_sessions", "farm", (
            "List the periods when the rover was active (start, end, minutes). Use for 'did I run the rover "
            "on Tuesday'."), SessionsArgs, sessions, T),
    ]
