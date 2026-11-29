"""weather (Open-Meteo, keyless) and nearby_shops (OpenStreetMap Overpass). Coordinates are rounded to ~1 km before
leaving the machine."""

from __future__ import annotations

import math
from typing import Callable

import httpx
from pydantic import BaseModel, Field

from .base import Tool, ToolContext, ToolResult

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
OVERPASS_STATUS_URL = "https://overpass-api.de/api/status"


class WeatherArgs(BaseModel):
    days: int = Field(default=3, ge=1, le=5, description="Forecast days (1-5)")


class ShopsArgs(BaseModel):
    kind: str = Field(default="any", pattern="^(any|seeds|fertilizer|pesticide|equipment)$",
                      description="Type of agri input shop (hint)")
    radius_km: float = Field(default=15.0, ge=1.0, le=50.0)


def _round(v: float) -> float:
    return round(float(v), 2)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(a))


class Geo:
    """Resolve coordinates: GPS/farm lat-lon first, else geocode the district/state (flagged approximate)."""

    def __init__(self, client_factory: Callable[[], httpx.AsyncClient] | None = None):
        self._factory = client_factory

    def client(self) -> httpx.AsyncClient:
        return self._factory() if self._factory else httpx.AsyncClient(timeout=15.0)

    async def locate(self, ctx: ToolContext) -> tuple[float, float, bool] | None:
        if ctx.gps:
            return _round(ctx.gps[0]), _round(ctx.gps[1]), False
        if ctx.farm.lat is not None and ctx.farm.lon is not None:
            return _round(ctx.farm.lat), _round(ctx.farm.lon), False
        place = ", ".join(x for x in (ctx.farm.district, ctx.farm.state) if x)
        if not place:
            return None
        name = ctx.farm.district or ctx.farm.state
        try:
            async with self.client() as c:
                r = await c.get(GEOCODE_URL, params={"name": name, "count": 1, "language": "en",
                                                     "format": "json", "countryCode": "IN"})
            r.raise_for_status()
            res = (r.json().get("results") or [None])[0]
        except (httpx.HTTPError, ValueError):
            return None
        if not res:
            return None
        return _round(res["latitude"]), _round(res["longitude"]), True


def make_weather_tools(geo: Geo) -> list[Tool]:
    async def weather(ctx: ToolContext, a: WeatherArgs, call_id: str) -> ToolResult:
        loc = await geo.locate(ctx)
        if loc is None:
            return ToolResult(ok=False, status="unavailable", reason="location_unknown",
                              data={"error": "farm location unknown; ask the farmer to set state/district"},
                              summary="location unknown")
        lat, lon, approx = loc
        try:
            async with geo.client() as c:
                r = await c.get(FORECAST_URL, params={
                    "latitude": lat, "longitude": lon, "timezone": ctx.tz, "forecast_days": a.days,
                    "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max",
                    "current": "temperature_2m,relative_humidity_2m,precipitation"})
            r.raise_for_status()
            j = r.json()
        except (httpx.HTTPError, ValueError):
            ctx.warn("weather_unavailable")
            return ToolResult(ok=False, status="unavailable", reason="weather_unavailable",
                              data={"error": "weather service unavailable"}, summary="weather unavailable")
        d = j.get("daily", {})
        days = []
        for i, day in enumerate(d.get("time", [])[: a.days]):
            days.append({"date": day, "tmin": d["temperature_2m_min"][i], "tmax": d["temperature_2m_max"][i],
                         "rain_mm": d["precipitation_sum"][i], "rain_prob": d["precipitation_probability_max"][i]})
        if not days:
            return ToolResult(status="no_data", reason="no_forecast", data={}, summary="no forecast")
        ctx.extra["weather"] = {"days": days, "approximate_location": approx, "current": j.get("current")}
        return ToolResult(data={"forecast": days, "current": j.get("current"), "approximate_location": approx,
                                "source": "Open-Meteo"}, summary=f"{len(days)}-day forecast")

    async def shops(ctx: ToolContext, a: ShopsArgs, call_id: str) -> ToolResult:
        loc = await geo.locate(ctx)
        if loc is None:
            return ToolResult(ok=False, status="unavailable", reason="location_unknown",
                              data={"error": "location unknown; GPS or farm location needed"}, summary="location unknown")
        lat, lon, approx = loc
        R = int(a.radius_km * 1000)
        q = (f'[out:json][timeout:20];(node["shop"="agrarian"](around:{R},{lat},{lon});'
             f'way["shop"="agrarian"](around:{R},{lat},{lon});'
             f'node["shop"="garden_centre"](around:{R},{lat},{lon});'
             f'node["shop"="farm"](around:{R},{lat},{lon}););out center 40;')
        try:
            async with geo.client() as c:
                r = await c.post(OVERPASS_URL, data={"data": q})
            r.raise_for_status()
            els = r.json().get("elements", [])
        except (httpx.HTTPError, ValueError):
            ctx.warn("shops_unavailable")
            return ToolResult(ok=False, status="unavailable", reason="shops_unavailable",
                              data={"error": "shop search unavailable"}, summary="shop search unavailable")
        out = []
        for e in els:
            elat = e.get("lat") or (e.get("center") or {}).get("lat")
            elon = e.get("lon") or (e.get("center") or {}).get("lon")
            if elat is None or elon is None:
                continue
            tags = e.get("tags", {})
            out.append({"name": tags.get("name") or tags.get("shop", "shop"), "type": tags.get("shop"),
                        "km": round(haversine_km(lat, lon, elat, elon), 1), "lat": round(elat, 4),
                        "lon": round(elon, 4), "phone": tags.get("phone"), "hours": tags.get("opening_hours")})
        out.sort(key=lambda x: x["km"])
        out = out[:8]
        if not out:
            return ToolResult(status="no_data", reason="no_shops_found",
                              data={"shops": [], "approximate_location": approx,
                                    "note": "OpenStreetMap coverage of agri shops is incomplete"},
                              summary="no shops found")
        ctx.extra["shops"] = out
        return ToolResult(data={"shops": out, "kind_hint": a.kind, "approximate_location": approx,
                                "source": "OpenStreetMap (coverage may be incomplete)"},
                          summary=f"{len(out)} shops, nearest {out[0]['km']} km")

    return [
        Tool("weather", "weather", (
            "Weather forecast (up to 5 days) for the farm location: temperature, rain amount and chance. Keyless "
            "Open-Meteo."), WeatherArgs, weather, 25.0),
        Tool("nearby_shops", "shops", (
            "Find nearby agricultural input shops (seeds, fertilizer, pesticide, equipment) from OpenStreetMap "
            "around the farm/GPS location."), ShopsArgs, shops, 30.0),
    ]
