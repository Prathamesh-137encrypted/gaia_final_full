"""Tool framework: typed args, validated execution, per-tool timeouts, trace records, shared turn state."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from pydantic import BaseModel, ValidationError

from ..schemas import FarmCtx

FARM_TOOLS = {"farm_telemetry_query", "farm_coverage", "farm_semantic_search", "farm_context", "rover_sessions"}


class ToolResult(BaseModel):
    ok: bool = True
    status: str = "ok"  # ok | no_data | unavailable | error
    reason: str | None = None
    data: dict[str, Any] = {}
    summary: str = ""
    partial: bool = False

    def for_llm(self, max_chars: int = 6000) -> str:
        """Compact JSON given back to the model (authoritative values; it must quote, not compute)."""
        payload = {"status": self.status, "reason": self.reason, "partial": self.partial, **self.data}
        text = json.dumps(payload, ensure_ascii=False, default=str, separators=(",", ":"))
        if len(text) > max_chars:
            text = text[: max_chars - 40] + '..."truncated":true}'
        return text


@dataclass
class CallRecord:
    call_id: str
    tool: str
    args: dict
    status: str
    ms: int
    summary: str
    result: ToolResult | None = None


@dataclass
class ToolContext:
    """Trusted per-request state. farm_id/timezone come from the backend, never from model output."""

    farm_id: str
    user_id: str | None
    farm: FarmCtx
    language: str
    request_id: str | None = None
    now: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    gps: tuple[float, float] | None = None
    image: bytes | None = None  # Agent B only (used by gemini_second_opinion)
    image_mime: str = "image/jpeg"

    # turn state ------------------------------------------------------------
    farm_data_used: bool = False
    calls: list[CallRecord] = field(default_factory=list)
    observations: list[dict] = field(default_factory=list)
    coverage: list[dict] = field(default_factory=list)
    sources: list[dict] = field(default_factory=list)
    series: dict[str, dict] = field(default_factory=dict)  # call_id -> chart source data
    chart_requests: list[dict] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    _cache: dict[str, str] = field(default_factory=dict)
    _obs_n: int = 0
    _src_n: int = 0

    @property
    def tz(self) -> str:
        return self.farm.timezone or "Asia/Kolkata"

    def next_obs_id(self) -> str:
        self._obs_n += 1
        return f"o{self._obs_n}"

    def next_src_id(self, kind: str) -> str:
        self._src_n += 1
        return f"{'W' if kind == 'web' else 'P' if kind == 'policy' else 'K'}{self._src_n}"

    def warn(self, w: str) -> None:
        if w not in self.warnings:
            self.warnings.append(w)

    def add_observation(self, call_id: str, sensor: str, stat: str, value: float | None, unit: str,
                        count: int | None, basis: str, start: str | None, end: str | None) -> dict:
        obs = {"id": self.next_obs_id(), "sensor": sensor, "stat": stat,
               "value": None if value is None else round(float(value), 4), "unit": unit, "count": count,
               "basis": basis, "start": start, "end": end, "source_call": call_id}
        self.observations.append(obs)
        return obs


ToolFn = Callable[[ToolContext, BaseModel, str], Awaitable[ToolResult]]


@dataclass
class Tool:
    name: str
    group: str  # farm | web | policy | weather | shops | vision
    description: str
    args_model: type[BaseModel]
    fn: ToolFn
    timeout_s: float = 45.0

    def spec(self) -> dict:
        """OpenAI-style tool spec with $ref/$defs inlined (small local models and Gemini's converter cope better)."""
        schema = inline_refs(self.args_model.model_json_schema())
        return {"type": "function", "function": {"name": self.name, "description": self.description,
                                                 "parameters": schema}}


def inline_refs(schema: dict) -> dict:
    defs = schema.get("$defs", {})

    def walk(node):
        if isinstance(node, dict):
            if "$ref" in node:
                target = defs.get(node["$ref"].rsplit("/", 1)[-1], {})
                merged = {**walk(target), **{k: v for k, v in node.items() if k != "$ref"}}
                return walk(merged) if "$ref" in merged else merged
            return {k: walk(v) for k, v in node.items() if k not in ("$defs", "title")}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node

    out = walk(schema)
    out.setdefault("type", "object")
    return out


def _canon(args: dict) -> str:
    return hashlib.sha1(json.dumps(args, sort_keys=True, default=str).encode()).hexdigest()


_SECRET_RE = re.compile(r"(?i)(api[_-]?key|authorization|bearer|password|secret|token)\s*[:=]\s*\S+")


def safe_error(exc: Exception) -> str:
    return _SECRET_RE.sub(r"\1=***", str(exc))[:200]


class ToolRegistry:
    def __init__(self, tools: list[Tool]):
        self._tools = {t.name: t for t in tools}

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return list(self._tools)

    def groups(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for t in self._tools.values():
            out.setdefault(t.group, []).append(t.name)
        return out

    def specs(self, groups: list[str] | None = None, exclude_groups: tuple[str, ...] = ("vision",)) -> list[dict]:
        return [t.spec() for t in self._tools.values()
                if t.group not in exclude_groups and (groups is None or t.group in groups)]

    async def execute(self, ctx: ToolContext, name: str, raw_args: dict | str | None, call_id: str,
                      allowed_groups: list[str] | None = None) -> ToolResult:
        """Validate args, enforce timeout, record the call. Never raises."""
        t0 = time.perf_counter()
        tool = self._tools.get(name)
        args_for_trace: dict = {}
        result: ToolResult
        try:
            if tool is None or (allowed_groups is not None and tool.group not in allowed_groups
                                and tool.group != "vision"):
                result = ToolResult(ok=False, status="error", reason="unknown_or_unavailable_tool",
                                    summary=f"tool {name!r} is not available")
            else:
                if isinstance(raw_args, str):
                    try:
                        raw_args = json.loads(raw_args) if raw_args.strip() else {}
                    except json.JSONDecodeError:
                        raw_args = {}
                raw_args = raw_args or {}
                args_for_trace = dict(raw_args) if isinstance(raw_args, dict) else {}
                key = f"{name}:{_canon(args_for_trace)}"
                if key in ctx._cache:  # identical call already executed this turn: never re-run
                    cached = ctx._cache[key]
                    result = ToolResult(status="ok", data={"note": "identical call already executed; reuse the "
                                                                   "earlier result", "earlier_call": cached},
                                        summary="duplicate call skipped")
                else:
                    try:
                        parsed = tool.args_model.model_validate(raw_args)
                    except ValidationError as exc:
                        msgs = "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()[:4])
                        result = ToolResult(ok=False, status="error", reason="invalid_arguments",
                                            summary=f"invalid arguments: {msgs}"[:300],
                                            data={"error": f"invalid arguments: {msgs}"[:300]})
                    else:
                        try:
                            result = await asyncio.wait_for(tool.fn(ctx, parsed, call_id), timeout=tool.timeout_s)
                            ctx._cache[key] = call_id
                        except asyncio.TimeoutError:
                            result = ToolResult(ok=False, status="error", reason="tool_timeout",
                                                summary=f"{name} timed out", data={"error": "tool timed out"})
                        except Exception as exc:  # noqa: BLE001 -- tool errors must not crash the agent
                            result = ToolResult(ok=False, status="error", reason="tool_failed",
                                                summary=safe_error(exc), data={"error": safe_error(exc)})
        except Exception as exc:  # noqa: BLE001
            result = ToolResult(ok=False, status="error", reason="tool_failed", summary=safe_error(exc))
        ms = int((time.perf_counter() - t0) * 1000)
        if tool is not None and tool.group == "farm" and result.status in ("ok", "no_data"):
            ctx.farm_data_used = True
        ctx.calls.append(CallRecord(call_id, name, args_for_trace, result.status, ms, result.summary[:240], result))
        return result
