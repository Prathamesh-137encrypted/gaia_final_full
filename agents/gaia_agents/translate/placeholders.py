"""Placeholder protection: numbers, units, sensor names and given terms (crops, chemicals) are swapped for opaque
``⟦n⟧`` markers before translation and restored afterwards. Every marker must survive exactly once, otherwise the
translation is rejected and the next provider is tried."""

from __future__ import annotations

import re
from dataclasses import dataclass

_UNIT = r"(?:°\s?[CF]|%|mm|cm|km|kg|ml|ha|acres?|ppm|ADC|m|g|l)"
_NUMBER = rf"\d+(?:[.,]\d+)*(?:\s?{_UNIT}(?![A-Za-z]))?"
_HARDWARE = r"\b(?:MQ-?\d+|DHT\d+|ADC)\b"

_MARK = "⟦{}⟧"
_MARK_RE = re.compile(r"⟦\s*(\d+)\s*⟧")
_DOUBLE_BRACKET_RE = re.compile(r"\[\[\s*(\d+)\s*\]\]")


@dataclass
class Protected:
    text: str
    mapping: dict[int, str]


def protect(text: str, terms: list[str] | tuple[str, ...] = ()) -> Protected:
    mapping: dict[int, str] = {}
    parts = [re.escape(t) for t in sorted({t.strip() for t in terms if t and t.strip()}, key=len, reverse=True)]
    pattern = "|".join([f"(?<![A-Za-z])(?:{'|'.join(parts)})(?![A-Za-z])"] * bool(parts) + [_HARDWARE, _NUMBER])
    rx = re.compile(pattern, re.I)

    def repl(m: re.Match) -> str:
        n = len(mapping) + 1
        mapping[n] = m.group(0)
        return _MARK.format(n)

    return Protected(rx.sub(repl, text), mapping)


@dataclass
class Restored:
    text: str
    ok: bool
    missing: list[int]


def restore(translated: str, mapping: dict[int, str]) -> Restored:
    """Put the original tokens back. ``ok`` is False if any marker is missing, duplicated or unknown."""
    if not mapping:
        return Restored(translated, True, [])
    text = _DOUBLE_BRACKET_RE.sub(lambda m: _MARK.format(m.group(1)) if int(m.group(1)) in mapping else m.group(0),
                                  translated)
    text = _MARK_RE.sub(lambda m: _MARK.format(int(m.group(1))), text)
    missing = [n for n in mapping if text.count(_MARK.format(n)) != 1]
    unknown = [int(m.group(1)) for m in _MARK_RE.finditer(text) if int(m.group(1)) not in mapping]
    out = _MARK_RE.sub(lambda m: mapping.get(int(m.group(1)), ""), text)
    return Restored(out, not missing and not unknown, missing)
