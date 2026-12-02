import asyncio
import json
from datetime import timedelta

import httpx
import pytest
from pydantic import BaseModel

from gaia_agents.container import build_services
from gaia_agents.data.provider import PostgresViewProvider
from gaia_agents.llm.base import ChatResult
from gaia_agents.schemas import FarmCtx
from gaia_agents.tools.base import Tool, ToolContext, ToolRegistry, ToolResult
from gaia_agents.tools.second_opinion import make_second_opinion_tool
from gaia_agents.tools.weather import Geo, make_weather_tools
from gaia_agents.tools.web import extract_date, is_official, make_web_tools, sanitize_query

from .conftest import (FARM, NOW, T0, FakeEmbedder, FakeSearch, ScriptedLLM, jpeg_bytes, make_services, make_settings,
                       mock_client_factory)

RNG = {"start": "2026-11-28T01:30:00Z", "end": "2026-11-28T01:40:00Z"}


def mkctx(**farm) -> ToolContext:
    return ToolContext(farm_id=FARM, user_id="u1", farm=FarmCtx(**farm), language="en", now=NOW)


@pytest.fixture
def services(provider):
    return make_services(provider, ScriptedLLM())


def test_tool_specs_are_flat_json_schemas(services):
    for spec in services.registry.specs(exclude_groups=()):
        text = json.dumps(spec)
        assert "$ref" not in text and "$defs" not in text, spec["function"]["name"]
    tele = next(s for s in services.registry.specs() if s["function"]["name"] == "farm_telemetry_query")
    props = tele["function"]["parameters"]["properties"]
    assert props["range"]["properties"]["token"] and set(props["stat"]["enum"]) >= {"mean", "latest", "series"}


async def run(services, ctx, name, args, cid="c1", groups=None):
    return await services.registry.execute(ctx, name, args, cid, allowed_groups=groups)


# ------------------------------------------------------------------ registry
def test_registry_exposes_every_contract_tool_with_schema(services):
    names = set(services.registry.names())
    assert names == {"farm_telemetry_query", "farm_coverage", "farm_semantic_search", "farm_context", "rover_sessions",
                     "web_search", "policy_search", "remedy_research", "treatment_verification", "weather",
                     "nearby_shops", "gemini_second_opinion"}
    specs = services.registry.specs()
    assert "gemini_second_opinion" not in {s["function"]["name"] for s in specs}  # Agent B only
    for s in specs:
        fn = s["function"]
        assert fn["description"] and fn["parameters"]["type"] == "object"
    assert {s["function"]["name"] for s in services.registry.specs(["weather"])} == {"weather"}


# ------------------------------------------------------------------ telemetry
async def test_telemetry_mean_is_weighted_and_recorded_as_observations(services):
    ctx = mkctx()
    res = await run(services, ctx, "farm_telemetry_query", {"sensor": "humidity", "stat": "mean", "range": RNG})
    assert res.status == "ok" and res.data["count"] == 400 and res.data["mean"] == 65.8
    obs = {o["stat"]: o for o in ctx.observations}
    assert obs["mean"]["value"] == 65.8 and obs["mean"]["basis"] == "windows_weighted" and obs["count"]["value"] == 400
    assert obs["min"]["value"] == 63.0 and obs["max"]["value"] == 71.0 and obs["mean"]["unit"] == "%"
    assert ctx.farm_data_used is True and ctx.calls[0].tool == "farm_telemetry_query"
    assert ctx.chart_requests and ctx.series["c1"]["kind"] == "series"


async def test_sensor_alias_and_resolution_raw(services):
    ctx = mkctx()
    res = await run(services, ctx, "farm_telemetry_query",
                    {"sensor": "temp", "range": {"start": "2026-11-28T01:30:00Z", "end": "2026-11-28T01:35:00Z"},
                     "resolution": "raw", "show_chart": False})
    assert res.data["sensor"] == "temperature" and res.data["count"] == 300 and res.data["basis"] == "raw"
    assert not ctx.chart_requests


async def test_latest_reading_has_band_and_gauge(services):
    ctx = mkctx()
    ctx.now = T0 + timedelta(minutes=30)
    res = await run(services, ctx, "farm_telemetry_query", {"sensor": "soil_moisture", "stat": "latest"})
    assert res.data["latest"]["value"] == 47.5 and res.data["latest"]["band"] == "adequate"
    assert ctx.chart_requests[0]["kind"] == "gauge"


@pytest.mark.parametrize("args,reason", [
    ({"sensor": "users"}, "invalid_arguments"),
    ({"sensor": "humidity'; DROP TABLE sensor_readings; --"}, "invalid_arguments"),
    ({"sensor": "humidity", "stat": "median"}, "invalid_arguments"),
    ({"sensor": "humidity", "stat": "mean; SELECT 1"}, "invalid_arguments"),
    ({"sensor": "humidity", "resolution": "all"}, "invalid_arguments"),
    ({"sensor": "humidity", "range": "forever"}, "invalid_range"),
    ({"sensor": "humidity", "range": "last_days:365"}, "invalid_range"),
    ({"sensor": "humidity", "range": {"start": "2026-01-01T00:00:00Z", "end": "2026-11-28T00:00:00Z"}}, "invalid_range"),
    ({"sensor": "humidity", "range": {}}, "invalid_arguments"),
    ({"farm_id": "other", "sensor": "humidity"}, None),  # extra keys are ignored, never used as farm scope
])
async def test_bad_arguments_rejected_before_any_sql(services, args, reason):
    ctx = mkctx()
    res = await run(services, ctx, "farm_telemetry_query", args)
    if reason:
        assert res.ok is False and res.reason == reason and not ctx.observations
    else:  # farm_id passed by the "model" must not change scope
        assert ctx.farm_id == FARM and res.data.get("count") != 50


async def test_range_as_plain_string_is_accepted(services):
    res = await run(services, mkctx(), "farm_telemetry_query", {"sensor": "humidity", "range": "last_hours:6"})
    assert res.reason in (None, "no_readings")  # token string coerced to {"token": ...}


async def test_unknown_tool_and_group_restriction(services):
    assert (await run(services, mkctx(), "drop_database", {})).reason == "unknown_or_unavailable_tool"
    res = await run(services, mkctx(), "farm_telemetry_query", {"sensor": "humidity"}, groups=["web"])
    assert res.reason == "unknown_or_unavailable_tool"


async def test_no_data_explains_why_instead_of_zero(services):
    ctx = mkctx()
    res = await run(services, ctx, "farm_telemetry_query", {"sensor": "mq5", "range": RNG})
    assert res.status == "no_data" and res.data["count"] == 0 and "mean" not in res.data
    assert res.data["why_missing"] == "off"  # switched off by the farmer, not "missing"/zero
    assert not ctx.observations and ctx.extra["no_data"][0]["why"] == "off"


async def test_duplicate_call_not_reexecuted(services):
    ctx = mkctx()
    a = await run(services, ctx, "farm_telemetry_query", {"sensor": "humidity", "range": RNG}, "c1")
    b = await run(services, ctx, "farm_telemetry_query", {"sensor": "humidity", "range": RNG}, "c2")
    assert a.data["count"] == 400 and "already executed" in b.data["note"]
    assert len([o for o in ctx.observations if o["stat"] == "mean"]) == 1


async def test_tool_timeout_and_crash_are_contained():
    class A(BaseModel):
        x: int = 1

    async def slow(ctx, a, cid):
        await asyncio.sleep(1)

    async def boom(ctx, a, cid):
        raise RuntimeError("password=hunter2 failed")

    reg = ToolRegistry([Tool("slow", "web", "d", A, slow, timeout_s=0.05), Tool("boom", "web", "d", A, boom)])
    ctx = mkctx()
    assert (await reg.execute(ctx, "slow", {}, "1")).reason == "tool_timeout"
    r = await reg.execute(ctx, "boom", {}, "2")
    assert r.reason == "tool_failed" and "hunter2" not in r.summary  # secrets scrubbed from errors


async def test_db_down_gives_unavailable_status():
    p = PostgresViewProvider(make_settings(farm_database_url="postgresql://x:y@127.0.0.1:1/none"))
    s = make_services(p, ScriptedLLM())
    ctx = mkctx()
    res = await s.registry.execute(ctx, "farm_telemetry_query", {"sensor": "humidity", "range": RNG}, "c1")
    assert res.status == "unavailable" and res.reason == "farm_db_unavailable"
    p.close()


# ------------------------------------------------------------------ coverage
async def test_coverage_preserves_distinct_statuses(services):
    ctx = mkctx()
    res = await run(services, ctx, "farm_coverage", {"sensors": ["soil_moisture", "mq5", "temperature", "mq6"],
                                                      "range": {"start": "2026-11-28T01:30:00Z", "end": "2026-11-28T01:55:00Z"}})
    sensors = res.data["sensors"]
    assert set(sensors["soil_moisture"]["bucket_counts"]) == {"off", "recorded"}
    assert sensors["mq5"]["bucket_counts"] == {"off": 1, "unknown": 1}
    assert "offline" in sensors["temperature"]["bucket_counts"]
    assert "no_reading" in sensors["mq6"]["bucket_counts"]
    statuses = {c["status"] for c in ctx.coverage}
    assert {"off", "recorded", "offline", "no_reading", "unknown"} <= statuses
    assert ctx.chart_requests[0]["kind"] == "coverage" and "never treat absent data as zero" in res.data["note"]


async def test_coverage_with_no_rows_is_unknown_not_off(services):
    ctx = mkctx()
    res = await run(services, ctx, "farm_coverage", {"sensors": ["mq5"], "range": {
        "start": "2026-11-20T00:00:00Z", "end": "2026-11-20T06:00:00Z"}})
    assert res.data["sensors"]["mq5"]["no_coverage_rows"] is True
    assert ctx.coverage[0]["status"] == "unknown"


# ------------------------------------------------------------------ semantic search
async def test_semantic_search_fuses_vector_and_lexical_with_rrf(provider):
    s = make_services(provider, ScriptedLLM(), embedder=FakeEmbedder(vec_index=2))
    ctx = mkctx()
    res = await run(s, ctx, "farm_semantic_search", {"query": "early blight tomato"})
    top = res.data["results"][0]
    assert top["type"] == "diagnosis" and set(top["matched_by"]) == {"vector", "lexical"}
    assert res.partial is False and res.data["retrieval"] == "hybrid"
    assert any(src["kind"] == "knowledge" for src in ctx.sources)
    assert top["score"] == pytest.approx(2 / 61, abs=1e-4)  # rank 1 in both lists: 1/(60+1) twice


async def test_semantic_search_degrades_to_lexical_when_embedder_unconfigured(provider):
    emb = FakeEmbedder(available=False, reason="embedding_model_not_configured")
    s = make_services(provider, ScriptedLLM(), embedder=emb)
    ctx = mkctx()
    res = await run(s, ctx, "farm_semantic_search", {"query": "watered eastern field"})
    assert res.partial is True and res.data["retrieval"] == "lexical_only" and res.data["results"]
    assert res.data["unavailable_components"] == ["vector"] and "embedding_model_not_configured" in ctx.warnings
    # SQL telemetry keeps working independently of embeddings
    t = await run(s, ctx, "farm_telemetry_query", {"sensor": "humidity", "range": RNG}, "c2")
    assert t.status == "ok"


async def test_semantic_search_reports_unavailable_reason_when_nothing_matches(provider):
    s = make_services(provider, ScriptedLLM(), embedder=FakeEmbedder(available=False, reason="embedding_model_not_configured"))
    res = await run(s, mkctx(), "farm_semantic_search", {"query": "zzzzqqq nothing"})
    assert res.status == "no_data" and res.reason == "embedding_model_not_configured" and res.partial


async def test_semantic_search_filters_and_validation(provider):
    s = make_services(provider, ScriptedLLM(), embedder=FakeEmbedder(vec_index=1))
    res = await run(s, mkctx(), "farm_semantic_search", {"query": "irrigation", "source_types": ["diagnosis"]})
    assert all(r["type"] == "diagnosis" for r in res.data["results"])
    bad = await run(s, mkctx(), "farm_semantic_search", {"query": "x", "source_types": ["users"]})
    assert bad.reason == "invalid_arguments"
    assert (await run(s, mkctx(), "farm_semantic_search", {"query": "ok", "top_k": 99})).reason == "invalid_arguments"


# ------------------------------------------------------------------ context + sessions
async def test_farm_context_diagnosis_combines_records_stats_and_coverage(provider):
    s = make_services(provider, ScriptedLLM())
    ctx = mkctx()
    res = await run(s, ctx, "farm_context", {"focus": "diagnosis", "sensors": ["humidity", "soil_moisture", "mq5"]})
    d = res.data
    assert d["historical_diagnoses"][0]["kind"].startswith("historical AI diagnosis")
    sums = {x["sensor"]: x for x in d["statistical_summaries"]}
    assert sums["humidity"]["count"] > 0 and sums["mq5"]["count"] == 0  # real stats vs "no readings"
    assert d["latest_measurements"] == [] and "never proves" in d["note"]
    assert any(c["sensor"] == "mq5" and c["status"] == "off" for c in d["coverage"])
    assert ctx.extra["ranges"]["c1"]["kind"] == "custom"


async def test_farm_context_latest_and_period(provider):
    s = make_services(provider, ScriptedLLM())
    ctx = mkctx()
    ctx.now = T0 + timedelta(minutes=30)
    res = await run(s, ctx, "farm_context", {"focus": "latest", "sensors": ["soil_moisture", "mq5"]})
    vals = {m["sensor"]: m for m in res.data["latest_measurements"]}
    assert vals["soil_moisture"]["value"] == 47.5 and vals["mq5"]["value"] is None
    bad = await run(s, mkctx(), "farm_context", {"focus": "period"}, "c2")
    assert bad.ok is False
    ok = await run(s, mkctx(), "farm_context", {"focus": "period", "range": RNG, "sensors": ["humidity"]}, "c3")
    assert ok.data["statistical_summaries"][0]["mean"] == 65.8


async def test_rover_sessions(services):
    ctx = mkctx()
    res = await run(services, ctx, "rover_sessions", {"range": {"start": "2026-11-28T00:00:00Z", "end": "2026-11-28T03:00:00Z"}})
    assert res.data["count"] == 1 and res.data["total_minutes"] == 20.0


# ------------------------------------------------------------------ web / policy
def test_query_sanitisation_strips_personal_details():
    q = sanitize_query("call me +91 98765 43210 or a.b@x.com at 18.52043, 73.85674 for 123456789 scheme")
    for bad in ("98765", "a.b@x.com", "18.52043", "73.85674", "123456789"):
        assert bad not in q
    assert "scheme" in q


def test_official_domains_and_date_extraction():
    assert is_official("https://pib.gov.in/x") and is_official("https://agri.maharashtra.gov.in/a")
    assert is_official("https://agricoop.nic.in/y") and not is_official("https://evilgov.in.example.com")
    assert not is_official("https://news.com/gov.in")
    assert extract_date("Notified on 12 March 2025 by the ministry") == "2025-03-12"
    assert extract_date("updated 2026-11-02") == "2026-11-02"
    assert extract_date("March 5, 2024") == "2024-03-05" and extract_date("no date") is None


HITS = [
    {"title": "PM-KISAN scheme", "url": "https://pmkisan.gov.in/", "snippet": "Income support. Updated 12 March 2025."},
    {"title": "Blog about subsidy", "url": "https://blog.example.com/s", "snippet": "random blog"},
    {"title": "State agri dept", "url": "https://krishi.maharashtra.gov.in/x", "snippet": "scheme details"},
]


async def test_policy_search_filters_to_official_sources_with_as_of_and_disclaimer():
    search = FakeSearch(HITS)
    tools = {t.name: t for t in make_web_tools(search)}
    ctx = mkctx(state="Maharashtra")
    reg = ToolRegistry(list(tools.values()))
    res = await reg.execute(ctx, "policy_search", {"query": "farmer income support"}, "p1")
    urls = [r["url"] for r in res.data["results"]]
    assert urls and all(is_official(u) for u in urls) and "blog.example.com" not in " ".join(urls)
    assert res.data["results"][0]["as_of"] == "2025-03-12" and res.data["results"][0]["as_of_kind"] == "published"
    assert "confirm" in res.data["disclaimer"].lower()
    assert any("Maharashtra" in q for q in search.queries) and any(s["kind"] == "policy" for s in ctx.sources)


async def test_policy_search_without_official_source_says_so():
    reg = ToolRegistry(make_web_tools(FakeSearch([HITS[1]])))
    res = await reg.execute(mkctx(), "policy_search", {"query": "some subsidy"}, "p1")
    assert res.status == "no_data" and res.reason == "no_official_source_found" and "do not guess" in res.data["note"]


async def test_web_search_sanitises_query_and_handles_failures():
    search = FakeSearch([HITS[1]])
    reg = ToolRegistry(make_web_tools(search))
    res = await reg.execute(mkctx(), "web_search", {"query": "aphids on cotton call +91 99999 11111"}, "w1")
    assert res.status == "ok" and "99999" not in search.queries[0]
    fail = ToolRegistry(make_web_tools(FakeSearch(fail=True)))
    r2 = await fail.execute(mkctx(), "web_search", {"query": "aphids on cotton"}, "w2")
    assert r2.status == "unavailable" and r2.reason == "web_search_unavailable"
    off = ToolRegistry(make_web_tools(FakeSearch(available=False)))
    assert (await off.execute(mkctx(), "web_search", {"query": "aphids"}, "w3")).reason == "web_search_not_configured"


async def test_remedy_and_verification_tools():
    hits = [{"title": "Early blight management in tomato", "url": "https://tnau.ac.in/eb",
             "snippet": "Remove infected leaves; copper fungicide sprays reduce early blight."},
            {"title": "Other", "url": "https://x.example.com/y", "snippet": "unrelated"}]
    reg = ToolRegistry(make_web_tools(FakeSearch(hits)))
    ctx = mkctx()
    r = await reg.execute(ctx, "remedy_research", {"condition": "early blight", "crop": "tomato"}, "r1")
    assert r.data["results"][0]["institutional"] is True and "no exact pesticide doses" in r.data["note"]
    v = await reg.execute(ctx, "treatment_verification",
                          {"condition": "early blight", "crop": "tomato", "treatment": "copper fungicide"}, "v1")
    assert v.data["verdict"] == "mentioned_in_sources"
    v2 = await reg.execute(ctx, "treatment_verification",
                           {"condition": "early blight", "crop": "tomato", "treatment": "moonlight dancing"}, "v2")
    assert v2.data["verdict"] == "not_found_in_sources"


# ------------------------------------------------------------------ weather / shops
FORECAST = {"daily": {"time": ["2026-11-29", "2026-11-30", "2026-12-01"], "temperature_2m_max": [31, 30, 29],
                      "temperature_2m_min": [19, 18, 18], "precipitation_sum": [0.0, 6.5, 2.0],
                      "precipitation_probability_max": [10, 80, 40]},
            "current": {"temperature_2m": 27, "relative_humidity_2m": 60}}


async def test_weather_uses_rounded_coordinates_and_returns_forecast():
    seen = {}

    def handler(req: httpx.Request):
        seen["q"] = dict(req.url.params)
        return httpx.Response(200, json=FORECAST)

    reg = ToolRegistry(make_weather_tools(Geo(mock_client_factory(handler))))
    ctx = mkctx(lat=18.52043, lon=73.85674, timezone="Asia/Kolkata")
    res = await reg.execute(ctx, "weather", {"days": 3}, "w1")
    assert seen["q"]["latitude"] == "18.52" and seen["q"]["longitude"] == "73.86"  # ~1 km, not exact position
    assert len(res.data["forecast"]) == 3 and ctx.extra["weather"]["days"][1]["rain_mm"] == 6.5


async def test_weather_geocodes_district_and_flags_approximate():
    def handler(req):
        if "geocoding" in req.url.host:
            return httpx.Response(200, json={"results": [{"latitude": 18.5196, "longitude": 73.8553}]})
        return httpx.Response(200, json=FORECAST)

    reg = ToolRegistry(make_weather_tools(Geo(mock_client_factory(handler))))
    res = await reg.execute(mkctx(district="Pune", state="Maharashtra"), "weather", {}, "w1")
    assert res.data["approximate_location"] is True


async def test_weather_and_shops_unavailable_states():
    reg = ToolRegistry(make_weather_tools(Geo(mock_client_factory(lambda r: httpx.Response(500)))))
    assert (await reg.execute(mkctx(), "weather", {}, "w")).reason == "location_unknown"
    assert (await reg.execute(mkctx(lat=1.0, lon=1.0), "weather", {}, "w")).reason == "weather_unavailable"
    assert (await reg.execute(mkctx(lat=1.0, lon=1.0), "nearby_shops", {}, "s")).reason == "shops_unavailable"
    assert (await reg.execute(mkctx(lat=1.0, lon=1.0), "nearby_shops", {"radius_km": 999}, "s")).reason == "invalid_arguments"


async def test_nearby_shops_sorted_by_distance():
    elements = [{"type": "node", "lat": 18.60, "lon": 73.90, "tags": {"name": "Far Agro", "shop": "agrarian"}},
                {"type": "node", "lat": 18.525, "lon": 73.86, "tags": {"name": "Near Agro", "shop": "agrarian"}}]
    reg = ToolRegistry(make_weather_tools(Geo(mock_client_factory(lambda r: httpx.Response(200, json={"elements": elements})))))
    ctx = mkctx(lat=18.52, lon=73.85)
    res = await reg.execute(ctx, "nearby_shops", {"kind": "seeds", "radius_km": 10}, "s1")
    assert [s["name"] for s in res.data["shops"]] == ["Near Agro", "Far Agro"] and res.data["shops"][0]["km"] < 2
    ctx_gps = mkctx()
    ctx_gps.gps = (18.52, 73.85)
    assert (await reg.execute(ctx_gps, "nearby_shops", {}, "s2")).status == "ok"


async def test_nearby_shops_falls_back_to_nominatim_when_overpass_502():
    def handler(req):
        if "overpass" in req.url.host:
            return httpx.Response(502, text="busy")
        q = req.url.params.get("q", "")
        if q == "[shop=agrarian]":
            return httpx.Response(200, json=[
                {"name": "", "display_name": "Kisan Krishi Kendra, Pune", "type": "agrarian",
                 "lat": "18.526", "lon": "73.858", "extratags": {"phone": "+91 9800000001", "opening_hours": "09:00-20:00"}},
                {"name": "Too Far Agro", "type": "agrarian", "lat": "19.500", "lon": "74.900", "extratags": {}},
            ])
        if q == "[shop=garden_centre]":
            return httpx.Response(200, json=[
                {"name": "Green Nursery", "type": "garden_centre", "lat": "18.550", "lon": "73.870", "extratags": {}},
            ])
        return httpx.Response(200, json=[])

    reg = ToolRegistry(make_weather_tools(Geo(mock_client_factory(handler))))
    res = await reg.execute(mkctx(lat=18.52, lon=73.85), "nearby_shops", {"radius_km": 10}, "s3")
    assert res.status == "ok" and "Nominatim" in res.data["source"]
    assert [s["name"] for s in res.data["shops"]] == ["Kisan Krishi Kendra", "Green Nursery"]
    assert res.data["shops"][0]["phone"] == "+91 9800000001" and res.data["shops"][0]["hours"] == "09:00-20:00"


# ------------------------------------------------------------------ gemini second opinion (image only)
class FakeGemini:
    name, model, is_cloud, supports_vision, configured = "gemini", "g", True, True, True

    def __init__(self):
        self.sent = []

    async def chat(self, messages, tools=None, json_mode=False, temperature=0.2, max_tokens=500):
        self.sent.append(messages)
        return ChatResult(content='{"plant": "tomato", "health_status": "unhealthy", "visible_symptoms": ["spots"]}')


async def test_second_opinion_sends_image_only_never_farm_data():
    g = FakeGemini()
    reg = ToolRegistry([make_second_opinion_tool(g)])
    ctx = mkctx(name="Secret Farm", district="Pune")
    ctx.image = jpeg_bytes()
    res = await reg.execute(ctx, "gemini_second_opinion", {}, "so1")
    assert res.status == "ok" and res.data["second_opinion"]["plant"] == "tomato"
    payload = json.dumps(g.sent)
    assert "Secret Farm" not in payload and "Pune" not in payload and FARM not in payload
    assert g.sent[0][0]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


async def test_second_opinion_requires_image_and_configuration():
    no_img = await ToolRegistry([make_second_opinion_tool(FakeGemini())]).execute(mkctx(), "gemini_second_opinion", {}, "1")
    assert no_img.reason == "no_image"
    ctx = mkctx()
    ctx.image = jpeg_bytes()
    off = await ToolRegistry([make_second_opinion_tool(None)]).execute(ctx, "gemini_second_opinion", {}, "2")
    assert off.status == "unavailable" and off.reason == "gemini_not_configured"
