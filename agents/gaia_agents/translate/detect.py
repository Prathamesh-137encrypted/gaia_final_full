"""Local (offline, free) language detection by Unicode script plus an English heuristic.

Tamil and Kannada have their own scripts. Devanagari is Hindi or Marathi -- the farmer's profile language decides.
Latin text is English unless it looks like romanized/other language (then the translation provider auto-detects).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_RANGES = {
    "devanagari": (0x0900, 0x097F),
    "tamil": (0x0B80, 0x0BFF),
    "kannada": (0x0C80, 0x0CFF),
}
_EN_WORDS = set("""
a an the is are was were be been being am do does did have has had will would can could should shall may might must
i you he she it we they me my your his her its our their this that these those what which who whom whose when where why
how and or but if then else for of to in on at by with from into over under about as than so not no yes please
hello hi thanks thank help need want get show tell give make take see know think look find use
soil moisture humidity temperature rain weather crop crops leaf leaves plant plants farm field water irrigation yield
gas sensor sensors reading readings rover today yesterday tomorrow week month last hours hour day days average max
maximum min minimum latest policy scheme subsidy insurance price market disease pest fertilizer pesticide seed seeds
tomato cotton wheat rice maize potato onion much many more less high low good bad best near nearby shop shops
""".split())


@dataclass(frozen=True)
class Detection:
    lang: str | None  # ISO code, or None when unknown (provider should auto-detect)
    is_english: bool
    script: str  # latin | devanagari | tamil | kannada | mixed | none


def _script_counts(text: str) -> dict[str, int]:
    counts = {"latin": 0, "devanagari": 0, "tamil": 0, "kannada": 0, "other": 0}
    for ch in text:
        if not ch.isalpha():
            continue
        cp = ord(ch)
        for name, (lo, hi) in _RANGES.items():
            if lo <= cp <= hi:
                counts[name] += 1
                break
        else:
            if ch.isascii() or 0x00C0 <= cp <= 0x024F:
                counts["latin"] += 1
            else:
                counts["other"] += 1
    return counts


def english_ratio(text: str) -> float:
    toks = re.findall(r"[a-zA-Z']+", text.lower())
    if not toks:
        return 0.0
    return sum(1 for t in toks if t in _EN_WORDS) / len(toks)


def detect(text: str, profile_lang: str = "en") -> Detection:
    counts = _script_counts(text)
    total = sum(counts.values())
    if total == 0:  # digits / punctuation only
        return Detection("en", True, "none")
    script = max(counts, key=counts.get)
    non_latin = total - counts["latin"]
    if non_latin >= max(2, 0.3 * total):
        if script == "tamil":
            return Detection("ta", False, "tamil")
        if script == "kannada":
            return Detection("kn", False, "kannada")
        if script == "devanagari":
            return Detection(profile_lang if profile_lang in ("hi", "mr") else "hi", False, "devanagari")
        return Detection(None, False, "mixed")
    # Latin script
    if profile_lang == "en" or english_ratio(text) >= 0.2:
        return Detection("en", True, "latin")
    return Detection(None, False, "latin")
