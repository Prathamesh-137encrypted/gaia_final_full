"""Truthful readiness: each capability is reported separately. A DB connection alone never makes semantic search
ready; a running FastAPI process never makes an agent operational."""

from __future__ import annotations

import asyncio
import time

import httpx

from .container import Services
from .tools.weather import GEOCODE_URL, NOMINATIM_STATUS_URL, OSM_HEADERS, OVERPASS_STATUS_URL

_PROBE_TTL = 60.0
_probe_cache: dict[str, tuple[float, bool]] = {}


async def _probe(services: Services, key: str,
                 probes: list[tuple[str, dict | None, dict[str, str] | None]]) -> bool:
    now = time.monotonic()
    hit = _probe_cache.get(key)
    if hit and now - hit[0] < _PROBE_TTL:
        return hit[1]
    ok = False
    for url, params, headers in probes:
        try:
            client = services.geo.client() if services.geo else httpx.AsyncClient(timeout=4.0)
            async with client as c:
                r = await c.get(url, params=params, headers=headers, timeout=3.0)
            if r.status_code == 200:
                ok = True
                break
        except Exception:  # noqa: BLE001
            continue
    _probe_cache[key] = (now, ok)
    return ok


def reset_probe_cache() -> None:
    _probe_cache.clear()


async def collect(services: Services) -> dict:
    s = services
    llm_task = asyncio.create_task(s.router.status())
    avail_task = asyncio.create_task(s.router.any_available(False))
    vision_task = asyncio.create_task(s.vision_router.any_available(False))
    emb_task = asyncio.create_task(s.embedder.health())
    weather_task = asyncio.create_task(_probe(s, "weather", [(GEOCODE_URL, {"name": "Pune", "count": 1}, None)]))
    shops_task = asyncio.create_task(_probe(s, "shops", [
        (OVERPASS_STATUS_URL, None, OSM_HEADERS),
        (NOMINATIM_STATUS_URL, {"format": "json"}, OSM_HEADERS),
    ]))
    connected = await asyncio.to_thread(s.provider.ping) if s.provider.configured else False
    views = await asyncio.to_thread(s.provider.views_ready) if connected else {}
    llm, any_llm, any_vision, emb = await llm_task, await avail_task, await vision_task, await emb_task
    weather_ok, shops_ok = await weather_task, await shops_task

    telemetry_sql = connected and all(views.get(v) for v in
                                      ("agent_raw_telemetry_v", "agent_sensor_windows_v", "agent_sensor_coverage_v"))
    lexical = connected and bool(views.get("agent_knowledge_chunks_v"))
    web_ok = bool(s.search.available())
    vprimary = s.vision_router.primary
    hybrid_status = s.hybrid_engine.status() if s.hybrid_engine else {"configured": False, "loaded": False}
    hybrid_ready = bool(hybrid_status.get("configured")) and s.settings.vision_mode != "llamacpp_vlm"
    agent_a = bool(any_llm)
    agent_b = bool(hybrid_ready or any_vision)
    status = "ready" if (agent_a and agent_b and connected) else ("degraded" if (agent_a or agent_b) else "down")
    return {
        "status": status,
        "agents": {"agent_a": agent_a, "agent_b": agent_b},
        "llm": llm,
        "vision": {
            "available": agent_b,
            "mode": s.settings.vision_mode,
            "model": hybrid_status.get("base_model") if hybrid_ready else (vprimary.model if vprimary else None),
            "hybrid": hybrid_status,
        },
        "farm_db": {"connected": connected},
        "telemetry_sql": bool(telemetry_sql),
        "embeddings": {"configured": bool(emb.get("configured")), "available": bool(emb.get("available")),
                       "model": emb.get("model"), "dim": emb.get("dim")},
        "lexical_search": bool(lexical),
        "semantic_search": bool(lexical and emb.get("available")),
        "web_search": {"available": web_ok, "provider": s.search.name},
        "policy_search": web_ok,
        "weather": bool(weather_ok),
        "nearby_shops": bool(shops_ok),
        "translation": {"available": s.translator.available, "provider": s.translator.provider_name},
        "classifier": {"enabled": s.classifier is not None, "reason": s.classifier_reason},
    }


async def readiness(services: Services) -> dict:
    caps = await collect(services)
    llm = caps["llm"]
    return {"status": caps["status"], "agents": caps["agents"],
            "primary_available": llm["primary"]["available"], "farm_connected": caps["farm_db"]["connected"],
            "gemini_key_present": llm["fallback"]["configured"]}
