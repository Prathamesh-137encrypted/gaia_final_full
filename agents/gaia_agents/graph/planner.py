"""Planner: decides which tool GROUPS a question needs (no mode switch -- one question can need several).

LLM structured output (JSON) + deterministic keyword backstops; if the LLM's plan is unreadable the agent falls back to
the keyword groups, or to ALL groups when nothing matches. An unavailable LLM propagates (LLMUnavailable)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from ..llm.router import LLMRouter

GROUPS = ("farm", "web", "policy", "weather", "shops")

_KEYWORDS: dict[str, list[str]] = {
    "farm": [r"soil", r"moisture", r"humid", r"temperature", r"\btemp\b", r"rover", r"sensor", r"\bmq-?[56]\b",
             r"methane", r"gas index", r"my farm", r"my field", r"my plot", r"my readings?", r"my notes?",
             r"i noted", r"readings?", r"switched off", r"\bdiagnos"],
    "policy": [r"polic(?:y|ies)", r"scheme", r"subsid", r"\bmsp\b", r"minimum support price", r"insurance",
               r"pmfby", r"pm[- ]?kisan", r"kisan credit", r"\bloan", r"government"],
    "weather": [r"weather", r"forecast", r"\brain", r"monsoon", r"will it rain"],
    "shops": [r"\bshops?\b", r"\bstores?\b", r"dealer", r"where can i (?:buy|get)", r"\bnearby\b", r"near me"],
    "web": [r"\bprice", r"market rate", r"\bnews\b", r"how (?:to|do i)", r"\btreat", r"\bpests?\b", r"fertili[sz]er",
            r"best practice", r"which crop", r"\bvariety\b"],
}
_COMPILED = {g: [re.compile(p, re.I) for p in pats] for g, pats in _KEYWORDS.items()}


def keyword_groups(text: str) -> list[str]:
    return [g for g in GROUPS if any(rx.search(text) for rx in _COMPILED[g])]


@dataclass
class Plan:
    groups: list[str]
    reason: str = ""
    source: str = "llm"  # llm | keywords | all | none
    route: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"groups": self.groups, "reason": self.reason, "source": self.source}


SYSTEM = (
    "You route a farmer's question to tool groups. Groups: farm (the farmer's OWN rover sensor data, sensor on/off "
    "history, rover sessions, farm notes and past diagnoses), web (general farming knowledge, pests, treatments, "
    "prices, news), policy (government schemes, subsidies, MSP, insurance), weather (forecast), shops (nearby agri "
    "input shops). A question may need several groups. Reply with ONLY JSON: "
    '{"groups": ["farm", ...], "reason": "<short>"}. Use [] for greetings or questions answerable from general '
    "knowledge without tools."
)


def _parse(text: str) -> dict | None:
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    candidates = [text]
    m = re.search(r"\{.*\}", text, re.S)
    if m:
        candidates.append(m.group(0))
    for candidate in candidates:
        try:
            obj = json.loads(candidate)
            if isinstance(obj, dict):
                return obj
        except ValueError:
            continue
    return None


async def plan(router: LLMRouter, message: str, history: list[dict]) -> Plan:
    kw = keyword_groups(message)
    msgs = [{"role": "system", "content": SYSTEM}]
    for h in history[-4:]:
        msgs.append({"role": h["role"], "content": h["content"][:400]})
    msgs.append({"role": "user", "content": message})
    result, meta = await router.chat(msgs, json_mode=True, temperature=0.0, max_tokens=150)
    obj = _parse(result.content)
    if obj is None or not isinstance(obj.get("groups"), list):
        if kw:
            return Plan(kw, "planner output unreadable; keyword groups", "keywords", meta.as_dict())
        return Plan(list(GROUPS), "planner output unreadable; all tools", "all", meta.as_dict())
    llm_groups = [g for g in obj["groups"] if g in GROUPS]
    groups = [g for g in GROUPS if g in llm_groups or g in kw]  # keyword backstops are additive
    source = "llm" if groups == llm_groups else "llm+keywords"
    if not groups:
        return Plan([], str(obj.get("reason", ""))[:120], "none", meta.as_dict())
    return Plan(groups, str(obj.get("reason", ""))[:120], source, meta.as_dict())
