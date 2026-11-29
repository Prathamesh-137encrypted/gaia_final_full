"""Output guardrails for LLM-written text (advice): numbers must match authoritative tool results; no exact pesticide
doses; MQ values never in ppm. Conflicting sentences are dropped (the numeric notes come from templates anyway)."""

from __future__ import annotations

import json
import re
from typing import Iterable

_NUM = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)(\s?(?:%|°\s?[CF]|mm|cm|km|kg|ml|ha|ppm|adc|m|g|l)(?![A-Za-z]))?", re.I)
_HARDWARE = re.compile(r"\b(?:MQ-?\d+|DHT\d+)\b", re.I)
_DOSE = re.compile(r"\d+(?:\.\d+)?\s?(?:ml|g|kg|l|litres?|liters?|ppm)\s?(?:/|per)\s?(?:l|litres?|liters?|acre|ha|"
                   r"hectare|plant|tank|pump)\b", re.I)
_SENT_SPLIT = re.compile(r"(?<=[.!?।])\s+|\n+")
_ID_NUM = re.compile(r"\b(?:20\d{2}-\d{2}-\d{2}|[WPK]\d+|o\d+)\b")


def numbers_in(text: str) -> list[tuple[float, bool]]:
    """[(value, strict)] -- strict if the number has a unit/percent or a decimal point."""
    cleaned = _ID_NUM.sub(" ", _HARDWARE.sub(" ", text))
    out = []
    for m in _NUM.finditer(cleaned):
        out.append((float(m.group(1)), bool(m.group(2)) or "." in m.group(1)))
    return out


def allowed_numbers(sources: Iterable[str]) -> set[float]:
    allowed: set[float] = set()
    for s in sources:
        for v, _ in numbers_in(s):
            allowed.add(v)
    return allowed


def numbers_from_values(values: Iterable[float | int | None]) -> set[float]:
    return {float(v) for v in values if v is not None}


def _matches(x: float, allowed: set[float]) -> bool:
    for a in allowed:
        if abs(x - a) <= 0.05:
            return True
        if float(x).is_integer() and round(a) == x:  # "about 41%" for 40.73
            return True
        if round(a, 1) == round(x, 1):
            return True
    return False


def sentence_ok(sentence: str, allowed: set[float]) -> tuple[bool, str | None]:
    if _DOSE.search(sentence):
        return False, "exact_dose"
    if re.search(r"\bmq-?\d", sentence, re.I) and re.search(r"\bppm\b", sentence, re.I):
        return False, "mq_ppm"
    for value, strict in numbers_in(sentence):
        if not strict and value <= 31:  # days, counts, frequencies
            continue
        if not _matches(value, allowed):
            return False, f"unverified_number:{value:g}"
    return True, None


def sanitize_advice(text: str, allowed: set[float]) -> tuple[str, list[str]]:
    """Keep only sentences whose numbers are backed by tool results. Returns (clean_text, removed_reasons)."""
    kept, removed = [], []
    for sent in _SENT_SPLIT.split(text.strip()):
        s = sent.strip()
        if not s:
            continue
        ok, why = sentence_ok(s, allowed)
        (kept if ok else removed).append(s if ok else f"{why}")
    return " ".join(kept).strip(), removed


def truncate_sentences(text: str, limit: int = 280) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    out = ""
    for sent in _SENT_SPLIT.split(text):
        cand = f"{out} {sent}".strip()
        if len(cand) > limit:
            break
        out = cand
    if out:
        return out
    cut = text[: limit - 1].rsplit(" ", 1)[0]
    return cut.rstrip(",;:") + "…"


def numbers_for_ctx(ctx, user_message: str = "") -> set[float]:
    """Allowed numbers: every number in tool results this turn, observation values, and the user's own message."""
    texts = [user_message]
    vals: list[float | None] = []
    for c in ctx.calls:
        if c.result is not None:
            texts.append(json.dumps(c.result.data, default=str))
    for o in ctx.observations:
        vals.append(o.get("value"))
        vals.append(o.get("count"))
    return allowed_numbers(texts) | numbers_from_values(vals)
