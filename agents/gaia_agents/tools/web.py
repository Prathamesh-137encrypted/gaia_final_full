"""web_search, policy_search, remedy_research, treatment_verification.

Privacy: outbound queries are sanitized (no phone numbers, e-mails, ids, fine coordinates). Only a state name is added
for policy searches. ``policy_search`` is a thin wrapper over the same search backend with an official-domain
allowlist, recency preference and required source/as_of.
"""

from __future__ import annotations

import asyncio
import re
from datetime import date, datetime, timezone
from typing import Protocol
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, Field

from ..config import Settings
from .base import Tool, ToolContext, ToolResult

POLICY_ALLOW_SUFFIXES = (".gov.in", ".nic.in", "pib.gov.in", "myscheme.gov.in", "india.gov.in")
INSTITUTIONAL_HINTS = (".gov.in", ".nic.in", ".ac.in", ".edu", ".gov", "icar", "fao.org", "cabi.org", "extension",
                       "krishi", "agri", "tnau", "iari", "kvk", "nih.gov", "who.int")
POLICY_DISCLAIMER = ("Policies, eligibility and amounts change. Do not state eligibility or amounts as certain; "
                     "tell the farmer to confirm at the official source linked.")

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"(?<!\d)(?:\+?\d[\s-]?){7,}(?!\d)")
_COORD = re.compile(r"-?\d{1,3}\.\d{3,}")
_UUID = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
_LONGNUM = re.compile(r"\b\d{6,}\b")


def sanitize_query(q: str, max_len: int = 200) -> str:
    q = _EMAIL.sub(" ", q)
    q = _UUID.sub(" ", q)
    q = _PHONE.sub(" ", q)
    q = _COORD.sub(" ", q)
    q = _LONGNUM.sub(" ", q)
    return re.sub(r"\s+", " ", q).strip()[:max_len]


def domain_of(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""


def is_official(url: str) -> bool:
    """Official Indian government domains: *.gov.in, *.nic.in (covers pib/myscheme/india.gov.in and state sites)."""
    d = domain_of(url)
    return d in ("gov.in", "nic.in") or d.endswith(".gov.in") or d.endswith(".nic.in")


def institutional_score(url: str) -> int:
    d = domain_of(url)
    return 2 if any(h in d for h in INSTITUTIONAL_HINTS) else 0


_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
_ISO_DATE = re.compile(r"\b(20\d{2})[-/](\d{1,2})[-/](\d{1,2})\b")
_DMY = re.compile(r"\b(\d{1,2})\s+([A-Za-z]{3,9})\.?,?\s+(20\d{2})\b")
_MDY = re.compile(r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(20\d{2})\b")


def extract_date(text: str) -> str | None:
    m = _ISO_DATE.search(text or "")
    try:
        if m:
            return date(int(m[1]), int(m[2]), int(m[3])).isoformat()
        m = _DMY.search(text or "")
        if m and m[2][:3].lower() in _MONTHS:
            return date(int(m[3]), _MONTHS[m[2][:3].lower()], int(m[1])).isoformat()
        m = _MDY.search(text or "")
        if m and m[1][:3].lower() in _MONTHS:
            return date(int(m[3]), _MONTHS[m[1][:3].lower()], int(m[2])).isoformat()
    except ValueError:
        return None
    return None


class SearchBackend(Protocol):
    name: str

    async def search(self, query: str, n: int = 5) -> list[dict]: ...

    def available(self) -> bool: ...


class DdgsBackend:
    name = "ddgs"

    def available(self) -> bool:
        try:
            import ddgs  # noqa: F401  (availability probe)
            return True
        except Exception:  # noqa: BLE001
            return False

    async def search(self, query: str, n: int = 5) -> list[dict]:
        def go():
            from ddgs import DDGS
            return list(DDGS().text(query, max_results=n))

        try:
            rows = await asyncio.to_thread(go)
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError("web search failed") from exc
        return [{"title": r.get("title", ""), "url": r.get("href") or r.get("url", ""),
                 "snippet": r.get("body") or r.get("snippet", "")} for r in rows]


class TavilyBackend:
    name = "tavily"

    def __init__(self, api_key: str | None, client_factory=None):
        self._key = api_key
        self._factory = client_factory

    def available(self) -> bool:
        return bool(self._key)

    async def search(self, query: str, n: int = 5) -> list[dict]:
        client = self._factory() if self._factory else httpx.AsyncClient(timeout=20.0)
        try:
            async with client as c:
                r = await c.post("https://api.tavily.com/search",
                                 json={"api_key": self._key, "query": query, "max_results": n})
            r.raise_for_status()
            data = r.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise RuntimeError("web search failed") from exc
        return [{"title": x.get("title", ""), "url": x.get("url", ""), "snippet": x.get("content", "")}
                for x in data.get("results", [])]


def build_search_backend(settings: Settings, client_factory=None) -> SearchBackend:
    if settings.search_provider == "tavily":
        return TavilyBackend(settings.tavily_api_key, client_factory)
    return DdgsBackend()


class WebArgs(BaseModel):
    query: str = Field(min_length=3, max_length=200, description="General web search query (English). Never include "
                                                                 "personal details.")


class PolicyArgs(BaseModel):
    query: str = Field(min_length=3, max_length=200, description="Policy / scheme / subsidy / MSP / insurance topic")
    topic: str | None = Field(default=None, max_length=60, description="Optional topic, e.g. 'crop insurance'")


class RemedyArgs(BaseModel):
    condition: str = Field(min_length=2, max_length=100, description="Disease, pest or deficiency (English)")
    crop: str | None = Field(default=None, max_length=60)


_DOSAGE_RE = re.compile(
    r"(\b\d+(?:\.\d+)?\s*(?:ml|l|litre|liter|g|gm|kg|ppm|%)\b|/l\b|/acre\b|/ha\b|per\s+(?:acre|hectare|litre|liter|tank))",
    re.I,
)


class VerifyArgs(BaseModel):

    condition: str = Field(min_length=2, max_length=100)
    crop: str | None = Field(default=None, max_length=60)
    treatment: str = Field(min_length=2, max_length=120, description="Treatment/remedy to verify")


def _rank(hits: list[dict]) -> list[dict]:
    seen: set[str] = set()
    uniq = []
    for h in hits:
        u = h.get("url", "")
        if u and u not in seen:
            seen.add(u)
            uniq.append(h)
    return sorted(uniq, key=lambda h: -institutional_score(h.get("url", "")))


def make_web_tools(search: SearchBackend) -> list[Tool]:
    def record(ctx: ToolContext, hits: list[dict], kind: str, as_of_default: str | None = None) -> list[dict]:
        out = []
        known = {s["url"]: s for s in ctx.sources if s.get("url")}
        for h in hits:
            u = h["url"]
            if u in known:
                sid = known[u]["id"]
            else:
                sid = ctx.next_src_id(kind)
                ctx.sources.append({"id": sid, "kind": kind, "title": h["title"][:160], "url": u,
                                    "domain": domain_of(u), "as_of": h.get("as_of") or as_of_default})
            out.append({"source": sid, "title": h["title"][:160], "url": u, "domain": domain_of(u),
                        "snippet": h["snippet"][:320], "as_of": h.get("as_of") or as_of_default,
                        "institutional": institutional_score(u) > 0})
        return out

    async def safe_search(ctx: ToolContext, query: str, n: int = 6) -> list[dict] | None:
        try:
            return await search.search(sanitize_query(query), n)
        except Exception:  # noqa: BLE001
            ctx.warn("web_search_unavailable")
            return None

    async def web(ctx: ToolContext, a: WebArgs, call_id: str) -> ToolResult:
        if not search.available():
            return ToolResult(ok=False, status="unavailable", reason="web_search_not_configured",
                              data={"error": "web search not configured"}, summary="web search unavailable")
        hits = await safe_search(ctx, a.query)
        if hits is None:
            return ToolResult(ok=False, status="unavailable", reason="web_search_unavailable",
                              data={"error": "web search failed"}, summary="web search failed")
        if not hits:
            return ToolResult(status="no_data", reason="no_results", data={"results": []}, summary="no results")
        res = record(ctx, _rank(hits)[:5], "web")
        return ToolResult(data={"results": res, "note": "cite source ids; prefer institutional sources"},
                          summary=f"{len(res)} web results")

    async def policy(ctx: ToolContext, a: PolicyArgs, call_id: str) -> ToolResult:
        if not search.available():
            return ToolResult(ok=False, status="unavailable", reason="web_search_not_configured",
                              data={"error": "web search not configured"}, summary="policy search unavailable")
        state = (ctx.farm.state or "").strip()
        base = " ".join(x for x in (a.topic, a.query, state, "India agriculture scheme") if x)
        queries = [f"{base} site:gov.in", f"{base} site:nic.in", base]
        official: list[dict] = []
        any_search_ok = False
        for q in queries:
            hits = await safe_search(ctx, q)
            if hits is None:
                continue
            any_search_ok = True
            official += [h for h in hits if is_official(h["url"])]
            if len({h["url"] for h in official}) >= 3:
                break
        if not any_search_ok:
            return ToolResult(ok=False, status="unavailable", reason="web_search_unavailable",
                              data={"error": "web search failed"}, summary="policy search failed")
        retrieved = datetime.now(timezone.utc).date().isoformat()
        if not official:
            return ToolResult(status="no_data", reason="no_official_source_found",
                              data={"results": [], "disclaimer": POLICY_DISCLAIMER,
                                    "note": "no official government source found; do not guess; tell the farmer to "
                                            "check the agriculture department or myscheme.gov.in"},
                              summary="no official source found")
        for h in official:
            h["as_of"] = extract_date(f"{h['title']} {h['snippet']}")
        ranked = sorted(_rank(official), key=lambda h: (h.get("as_of") is None, -(int(h["as_of"].replace("-", "")) if h.get("as_of") else 0)))
        res = record(ctx, ranked[:4], "policy", as_of_default=retrieved)
        for r in res:
            r["as_of_kind"] = "published" if any(h["url"] == r["url"] and h.get("as_of") for h in ranked) else "retrieved"
        return ToolResult(data={"results": res, "state": state or None, "retrieved_on": retrieved,
                                "disclaimer": POLICY_DISCLAIMER}, summary=f"{len(res)} official policy sources")

    async def remedy(ctx: ToolContext, a: RemedyArgs, call_id: str) -> ToolResult:
        if not search.available():
            return ToolResult(ok=False, status="unavailable", reason="web_search_not_configured",
                              data={"error": "web search not configured"}, summary="remedy research unavailable")
        crop = f" {a.crop}" if a.crop else ""
        hits = await safe_search(ctx, f"{a.condition}{crop} symptoms treatment management extension")
        if hits is None:
            return ToolResult(ok=False, status="unavailable", reason="web_search_unavailable",
                              data={"error": "web search failed"}, summary="remedy research failed")
        if not hits:
            return ToolResult(status="no_data", reason="no_results", data={"results": []}, summary="no results")
        res = record(ctx, _rank(hits)[:5], "web")
        ctx.extra.setdefault("remedy_results", []).extend(res)
        return ToolResult(data={"condition": a.condition, "crop": a.crop, "results": res,
                                "note": "no exact pesticide doses; defer to product label and local extension "
                                        "services; phrase as possibilities"},
                          summary=f"{len(res)} remedy sources")

    async def verify(ctx: ToolContext, a: VerifyArgs, call_id: str) -> ToolResult:
        if not search.available():
            return ToolResult(ok=False, status="unavailable", reason="web_search_not_configured",
                              data={"error": "web search not configured"}, summary="verification unavailable")
        crop = f" {a.crop}" if a.crop else ""
        hits = await safe_search(ctx, f"{a.treatment} for {a.condition}{crop} effectiveness safety")
        if hits is None:
            return ToolResult(ok=False, status="unavailable", reason="web_search_unavailable",
                              data={"error": "web search failed"}, summary="verification failed")
        tokens = [w for w in re.findall(r"[a-z]{4,}", a.treatment.lower())]
        cond_tokens = [w for w in re.findall(r"[a-z]{4,}", a.condition.lower())]
        supporting = [h for h in _rank(hits)
                      if tokens and any(t in (h["title"] + " " + h["snippet"]).lower() for t in tokens)
                      and (not cond_tokens or any(t in (h["title"] + " " + h["snippet"]).lower() for t in cond_tokens))]
        res = record(ctx, supporting[:3], "web")
        verdict = "mentioned_in_sources" if res else "not_found_in_sources"
        has_dosage = bool(_DOSAGE_RE.search(a.treatment))
        cautions = [
            "Follow product label pre-harvest interval (PHI), protective gear, and crop-stage restrictions.",
            "Consult local KVK or agricultural extension officer before applying chemical pesticides.",
        ]
        if has_dosage:
            cautions.insert(0, "Input mentions specific chemical dosage/concentration; verify rate on the registered label.")
            ctx.warn("treatment_verification_dosage_unverified")
        ctx.extra.setdefault("verification", []).append({"treatment": a.treatment, "verdict": verdict,
                                                         "sources": [r["source"] for r in res],
                                                         "dosage_flagged": has_dosage})
        return ToolResult(data={"treatment": a.treatment, "verdict": verdict, "supporting": res,
                                "dosage_flagged": has_dosage, "safety_cautions": cautions,
                                "note": "search-based check only; not a safety guarantee; verify product label, PHI, and KVK guidance; no doses"},
                          summary=f"{a.treatment}: {verdict}")

    return [
        Tool("web_search", "web", (
            "General web search for agricultural questions that are not about the farmer's own sensor data "
            "(crop practices, pests, prices, news). Returns sources to cite."), WebArgs, web, 30.0),
        Tool("policy_search", "policy", (
            "Find the latest government agricultural policies, schemes, subsidies, MSP and insurance from OFFICIAL "
            "sources (gov.in, nic.in, myscheme.gov.in). Always returns source + as_of date; never assert "
            "eligibility or amounts as certain."), PolicyArgs, policy, 45.0),
        Tool("remedy_research", "web", (
            "Research symptoms and treatment/management options for a crop disease, pest or deficiency from "
            "institutional sources."), RemedyArgs, remedy, 30.0),
        Tool("treatment_verification", "web", (
            "Check whether a proposed treatment is mentioned by reputable sources for a condition and crop "
            "(search-based; not a safety guarantee)."), VerifyArgs, verify, 30.0),
    ]
