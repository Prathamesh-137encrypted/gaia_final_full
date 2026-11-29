"""Shared tool registry used by both agents."""

from __future__ import annotations

from ..data.embedder import BackendEmbedder
from ..data.provider import PostgresViewProvider
from .base import ToolRegistry
from .farm import make_farm_tools
from .second_opinion import make_second_opinion_tool
from .weather import Geo, make_weather_tools
from .web import SearchBackend, make_web_tools


def build_registry(provider: PostgresViewProvider, embedder: BackendEmbedder, search: SearchBackend, geo: Geo,
                   gemini=None) -> ToolRegistry:
    tools = []
    tools += make_farm_tools(provider, embedder)
    tools += make_web_tools(search)
    tools += make_weather_tools(geo)
    tools.append(make_second_opinion_tool(gemini))
    return ToolRegistry(tools)
