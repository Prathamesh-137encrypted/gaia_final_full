import json

import pytest

from gaia_agents.display.guardrails import (allowed_numbers, numbers_from_values, sanitize_advice, sentence_ok,
                                            truncate_sentences)
from gaia_agents.graph import planner
from gaia_agents.llm.base import ChatResult
from gaia_agents.llm.router import LLMRouter, LLMUnavailable

from .conftest import ScriptedLLM


def _router(planner_out=None, healthy=True):
    llm = ScriptedLLM(planner=[ChatResult(planner_out)] if planner_out is not None else [], healthy=healthy)
    return LLMRouter(llm, None, "primary_only")


# ------------------------------------------------------------------ keywords + planner
@pytest.mark.parametrize("text,expected", [
    ("What was my average soil moisture yesterday?", ["farm"]),
    ("Is there any subsidy for drip irrigation?", ["policy"]),
    ("Will it rain tomorrow?", ["weather"]),
    ("Where can I buy fertilizer near me?", ["web", "shops"]),
    ("Is my soil moisture ok for tomatoes, and any insurance schemes?", ["farm", "policy"]),
    ("hello", []),
])
def test_keyword_groups(text, expected):
    assert planner.keyword_groups(text) == expected


async def test_plan_uses_llm_groups_and_adds_keyword_backstops():
    p = await planner.plan(_router('{"groups": ["farm"], "reason": "sensor question"}'),
                           "Check my soil moisture and any insurance scheme", [])
    assert p.groups == ["farm", "policy"] and p.source == "llm+keywords"  # LLM missed policy; keywords add it


async def test_plan_mixed_question_keeps_both_groups():
    p = await planner.plan(_router('{"groups": ["farm", "policy"], "reason": "both"}'), "q about stuff", [])
    assert p.groups == ["farm", "policy"] and p.source == "llm"


async def test_plan_empty_for_greeting():
    p = await planner.plan(_router('{"groups": [], "reason": "greeting"}'), "hello there", [])
    assert p.groups == [] and p.source == "none"


async def test_unreadable_plan_falls_back_to_keywords_then_all_tools():
    p = await planner.plan(_router("sorry I cannot"), "my humidity readings", [])
    assert p.groups == ["farm"] and p.source == "keywords"
    p2 = await planner.plan(_router("gibberish"), "tell me something interesting", [])
    assert p2.source == "all" and set(p2.groups) == set(planner.GROUPS)


async def test_invalid_groups_are_dropped():
    p = await planner.plan(_router('{"groups": ["farm", "database", "rm -rf"], "reason": "x"}'), "soil check", [])
    assert p.groups == ["farm"]


async def test_planner_propagates_llm_unavailable():
    with pytest.raises(LLMUnavailable):
        await planner.plan(_router(None, healthy=False), "my soil", [])


async def test_planner_output_with_thinking_tags_and_fences():
    p = await planner.plan(_router('<think>hmm</think>```json\n{"groups":["weather"],"reason":"r"}\n```'), "x", [])
    assert p.groups == ["weather"]


# ------------------------------------------------------------------ numeric guardrail
ALLOWED = allowed_numbers([json.dumps({"mean": 40.7333, "min": 38.5, "max": 42.5, "count": 6})])


def test_conflicting_number_is_removed_but_rounding_is_ok():
    """The observed bug: the model said 41.4% while the authoritative mean was 40.7333%."""
    ok, why = sentence_ok("Soil moisture averaged 41.4% yesterday.", ALLOWED)
    assert not ok and why.startswith("unverified_number")
    assert sentence_ok("Soil moisture averaged about 41% yesterday.", ALLOWED)[0]  # integer rounding of 40.73
    assert sentence_ok("Soil moisture averaged 40.7% yesterday.", ALLOWED)[0]
    assert sentence_ok("The range was 38.5 to 42.5%.", ALLOWED)[0]


def test_small_unitless_counts_allowed_but_unitful_numbers_must_match():
    assert sentence_ok("Water 2 times a week for 3 weeks.", set())[0]
    assert not sentence_ok("Keep humidity at 55% for best results.", ALLOWED)[0]
    assert not sentence_ok("Temperature will reach 34 °C.", ALLOWED)[0]


def test_exact_doses_and_mq_ppm_always_removed():
    assert sentence_ok("Spray 500 ml per litre of water.", {500.0})[1] == "exact_dose"
    assert sentence_ok("Use 2 g/l of copper oxychloride.", {2.0})[1] == "exact_dose"
    assert sentence_ok("MQ5 reads 300 ppm.", {300.0})[1] == "mq_ppm"


def test_hardware_names_and_ids_are_not_treated_as_numbers():
    assert sentence_ok("MQ6 and DHT11 readings look normal [W2].", set())[0]


def test_sanitize_advice_keeps_only_verified_sentences():
    text = "Your soil seems adequate. It averaged 41.4%. Consider light irrigation soon."
    clean, removed = sanitize_advice(text, ALLOWED)
    assert clean == "Your soil seems adequate. Consider light irrigation soon." and len(removed) == 1


def test_numbers_from_values_and_truncate():
    assert numbers_from_values([1, None, 2.5]) == {1.0, 2.5}
    long = "First sentence here. " * 30
    out = truncate_sentences(long, 100)
    assert len(out) <= 100 and out.endswith(".")
    assert len(truncate_sentences("x" * 500, 50)) <= 50
    assert truncate_sentences("short", 280) == "short"
