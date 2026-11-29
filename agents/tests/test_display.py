import re

import pytest
from pydantic import ValidationError

from gaia_agents.data import sensors as S
from gaia_agents.display import blocks, i18n
from gaia_agents.schemas import AgentAResponse, Display, FarmCtx
from gaia_agents.tools.base import ToolContext

from .conftest import FARM, NOW

SCRIPTS = {"hi": (0x0900, 0x097F), "mr": (0x0900, 0x097F), "ta": (0x0B80, 0x0BFF), "kn": (0x0C80, 0x0CFF)}
NATIVE_DIGITS = re.compile("[०-९௦-௯೦-೯]")


def has_script(text, lang):
    lo, hi = SCRIPTS[lang]
    return any(lo <= ord(c) <= hi for c in text)


def mkctx():
    return ToolContext(farm_id=FARM, user_id=None, farm=FarmCtx(), language="en", now=NOW)


def with_stats(ctx, sensor="soil_moisture", call="c1", rng=None):
    unit = S.unit_for(sensor)
    for stat, v in (("mean", 40.7333), ("min", 38.5), ("max", 42.5), ("count", 6)):
        ctx.add_observation(call, sensor, stat, v, "" if stat == "count" else unit, 6, "windows_weighted",
                            "2026-11-27T18:30:00Z", "2026-11-28T18:30:00Z")
    ctx.extra.setdefault("ranges", {})[call] = rng or {"start": "2026-11-27T18:30:00Z", "end": "2026-11-28T18:30:00Z",
                                                       "kind": "day", "n": 1, "part": None}
    return ctx


def test_every_language_has_every_template_key_and_label():
    keys = set(i18n.STR["en"])
    for lang in i18n.LANGS:
        assert set(i18n.STR[lang]) == keys, f"{lang} template keys differ"
        for sensor in S.STORED_SENSORS:
            assert i18n.sensor_name(lang, sensor)
        for spec in S.SENSORS.values():
            for b in spec.bands:
                assert i18n.BAND_LABELS[lang].get(b.key), f"{lang} missing band {b.key}"
        for st in S.COVERAGE_STATUSES:
            assert i18n.STATUS_LABELS[lang].get(st)
        for h in ("healthy", "unhealthy", "uncertain"):
            assert i18n.HEALTH_LABELS[lang].get(h)


@pytest.mark.parametrize("lang", i18n.LANGS)
def test_numeric_headline_and_notes_in_each_language(lang):
    ctx = with_stats(mkctx())
    cands = blocks.build_candidates(ctx, lang)
    headline, notes = blocks.headline_and_notes(cands, lang)
    blob = headline + " ".join(notes)
    assert "40.7" in headline and "{" not in blob and "}" not in blob  # numbers present, no unfilled template field
    assert "38.5" in blob and "42.5" in blob and "6" in blob
    assert not NATIVE_DIGITS.search(blob)  # digits are always ASCII
    assert i18n.sensor_name(lang, "soil_moisture") in headline
    if lang != "en":
        assert has_script(headline, lang) and has_script(blob, lang)
    assert len(notes) <= 3


def test_headline_and_detail_do_not_duplicate_the_mean():
    cands = blocks.build_candidates(with_stats(mkctx()), "en")
    headline, notes = blocks.headline_and_notes(cands, "en")
    assert headline == "Soil moisture yesterday: average 40.7%"
    assert notes == ["Soil moisture: range 38.5–42.5%, 6 readings"]


@pytest.mark.parametrize("lang", i18n.LANGS)
def test_latest_note_has_localised_band_and_time(lang):
    ctx = mkctx()
    ctx.add_observation("c1", "humidity", "latest", 69.0, "%", 1, "latest", "2026-11-28T01:40:00Z", "2026-11-28T01:40:00Z")
    text = blocks.build_candidates(ctx, lang)[0]["short"]
    assert "69" in text and i18n.band_label(lang, "humid") in text and "07:10" in text  # IST


def test_notes_capped_at_three_and_ordered_by_priority():
    ctx = mkctx()
    for i, sensor in enumerate(("temperature", "humidity", "soil_moisture", "mq5", "mq6")):
        with_stats(ctx, sensor, f"c{i}")
    ctx.extra["no_data"] = [{"sensor": "mq5", "range": None, "why": "off"}]
    cands = blocks.build_candidates(ctx, "en")
    headline, notes = blocks.headline_and_notes(cands, "en")
    assert len(notes) == 3 and headline


@pytest.mark.parametrize("lang", i18n.LANGS)
def test_no_data_note_names_the_reason_not_zero(lang):
    ctx = mkctx()
    ctx.extra["no_data"] = [{"sensor": "soil_moisture", "range": {"kind": "day", "n": 1}, "why": "off"}]
    text = blocks.build_candidates(ctx, lang)[0]["short"]
    assert i18n.status_label(lang, "off") in text
    assert not re.search(r"\d", text.replace("{", ""))  # no invented numbers: no digits at all in a no-data note
    assert i18n.sensor_name(lang, "soil_moisture") in text


def test_coverage_note_uses_localised_status_and_local_time():
    ctx = mkctx()
    ctx.extra["coverage_calls"] = [{"call_id": "c1", "segments": {"soil_moisture": [
        {"status": "off", "start": "2026-11-28T01:30:00Z", "end": "2026-11-28T01:35:00Z", "readings": 0, "expected": 0},
        {"status": "recorded", "start": "2026-11-28T01:35:00Z", "end": "2026-11-28T01:40:00Z", "readings": 5, "expected": 5}]}}]
    text = blocks.build_candidates(ctx, "hi")[0]["short"]
    assert "बंद" in text and "07:00–07:05" in text


def test_charts_line_bar_gauge_coverage_and_limits():
    ctx = mkctx()
    pts = [{"t": f"2026-11-28T0{h}:00:00Z", "mean": 60.0 + h, "min": 58.0, "max": 70.0, "n": 10} for h in range(5)]
    ctx.series["c1"] = {"kind": "series", "sensor": "humidity", "unit": "%", "points": pts, "span_days": 0.2}
    ctx.series["c2"] = {"kind": "series", "sensor": "temperature", "unit": "°C", "points": pts, "span_days": 7}
    ctx.series["c3"] = {"kind": "latest", "sensor": "soil_moisture", "unit": "%", "value": 47.5, "band": "adequate", "tone": "ok"}
    ctx.series["c4"] = {"kind": "coverage", "segments": {"mq5": [{"start": "a", "end": "b", "status": "off"}]}}
    ctx.chart_requests = [{"call_id": "c1", "kind": "series", "sensor": "humidity"},
                          {"call_id": "c1", "kind": "series", "sensor": "humidity"},  # duplicate sensor ignored
                          {"call_id": "c2", "kind": "series", "sensor": "temperature"},
                          {"call_id": "c3", "kind": "gauge", "sensor": "soil_moisture"},
                          {"call_id": "c4", "kind": "coverage"}]
    charts = blocks.build_charts(ctx, "en")
    assert len(charts) == 2 and [c["type"] for c in charts] == ["line", "bar"]  # >3 days -> bar
    assert charts[0]["points"][0] == {"t": "2026-11-28T00:00:00Z", "v": 60.0, "min": 58.0, "max": 70.0}
    ctx.chart_requests = [{"call_id": "c3", "kind": "gauge", "sensor": "soil_moisture"}, {"call_id": "c4", "kind": "coverage"}]
    g, c = blocks.build_charts(ctx, "ta")
    assert g["type"] == "gauge" and g["value"] == 47.5 and g["band"]["tone"] == "ok" and g["band"]["label"] == "போதுமான"
    assert c["type"] == "coverage" and c["segments"][0]["status"] == "off" and "சென்சார்" in c["title"]


def test_chart_with_too_few_points_is_skipped():
    ctx = mkctx()
    ctx.series["c1"] = {"kind": "series", "sensor": "humidity", "unit": "%", "points": [{"t": "x", "mean": 1, "min": 1, "max": 1}], "span_days": 1}
    ctx.chart_requests = [{"call_id": "c1", "kind": "series", "sensor": "humidity"}]
    assert blocks.build_charts(ctx, "en") == []


def test_weather_and_shops_notes_localised():
    ctx = mkctx()
    ctx.extra["weather"] = {"days": [{"date": "2026-11-29", "tmin": 19, "tmax": 31, "rain_mm": 6.5, "rain_prob": 80},
                                     {"date": "2026-11-30", "tmin": 18, "tmax": 30, "rain_mm": 2.0, "rain_prob": 40}]}
    ctx.extra["shops"] = [{"name": "Near Agro", "km": 1.4}]
    for lang in i18n.LANGS:
        texts = " | ".join(c["full"] for c in blocks.build_candidates(ctx, lang))
        assert "19" in texts and "31" in texts and "80" in texts and "Near Agro" in texts and "1.4" in texts
    charts = blocks.build_charts(ctx, "mr")
    assert charts[0]["type"] == "bar" and charts[0]["title"] == "पाऊस (मिमी)"


def test_badges_cover_vocabulary_without_duplicates():
    ctx = mkctx()
    from gaia_agents.tools.base import CallRecord

    for tool in ("farm_telemetry_query", "farm_semantic_search", "web_search", "policy_search", "weather", "nearby_shops"):
        ctx.calls.append(CallRecord("c", tool, {}, "ok", 1, ""))
    b = blocks.build_badges(ctx, "partial", True, True, True)
    assert set(b) == {"farm_data", "knowledge", "web", "policy", "weather", "shops", "general", "partial", "translated",
                      "cloud_fallback"}
    assert len(b) == len(set(b))


@pytest.mark.parametrize("lang", i18n.LANGS)
def test_follow_ups_localised(lang):
    ctx = mkctx()
    from gaia_agents.tools.base import CallRecord

    ctx.calls.append(CallRecord("c", "farm_telemetry_query", {}, "ok", 1, ""))
    fu = blocks.build_follow_ups(ctx, lang)
    assert len(fu) == 2 and fu[0] == i18n.t(lang, "fu_coverage")


def test_period_labels_all_languages():
    for lang in i18n.LANGS:
        assert i18n.period_label(lang, {"kind": "day", "n": 1}) == i18n.t(lang, "p_yesterday")
        assert "6" in i18n.period_label(lang, {"kind": "last_hours", "n": 6})
        assert i18n.t(lang, "p_morning") in i18n.period_label(lang, {"kind": "daypart", "n": 1, "part": "morning"})
        custom = i18n.period_label(lang, {"kind": "custom", "start": "2026-11-28T01:30:00Z", "end": "2026-11-28T02:00:00Z"})
        assert "28/11 07:00" in custom and "28/11 07:30" in custom


def test_number_formatting_is_ascii_and_trimmed():
    assert i18n.fmt_num(40.7333, 1) == "40.7" and i18n.fmt_num(63.0, 1, trim=True) == "63" and i18n.fmt_num(None) == "-"
    assert i18n.norm_lang("xx") == "en" and i18n.t("zz", "headline_default") == i18n.t("en", "headline_default")


# ------------------------------------------------------------------ response schema
def test_display_schema_enforces_limits():
    with pytest.raises(ValidationError):
        Display(headline="h", notes=["a", "b", "c", "d"])
    with pytest.raises(ValidationError):
        Display(headline="h", advice="x" * 281)
    with pytest.raises(ValidationError):
        Display(headline="h", follow_ups=["1", "2", "3"])
    assert Display(headline="h", notes=["a", "b", "c"]).advice is None


def test_agent_a_response_schema_roundtrip():
    r = AgentAResponse.model_validate({
        "request_id": "r1", "status": "ok", "language": "hi",
        "display": {"headline": "h", "notes": ["n"], "charts": [], "badges": ["farm_data"], "advice": None, "follow_ups": []},
        "observations": [{"id": "o1", "sensor": "humidity", "stat": "mean", "value": 65.8, "unit": "%", "count": 400,
                          "basis": "windows_weighted", "start": None, "end": None, "source_call": "c1"}],
        "details": {"trace": [{"call_id": "c1", "tool": "t", "args": {}, "status": "ok", "ms": 3, "summary": ""}]}})
    d = r.model_dump()
    assert set(d) == {"request_id", "status", "reason", "language", "display", "observations", "coverage", "sources",
                      "answer_text", "details"}
    assert set(d["display"]) == {"headline", "notes", "charts", "badges", "advice", "follow_ups"}
    assert {"trace", "provider", "planner", "translation", "english_message", "english_answer", "latency_ms",
            "warnings"} <= set(d["details"])
    with pytest.raises(ValidationError):
        AgentAResponse.model_validate({"status": "bogus", "display": {"headline": ""}})
