"""Provider-independent chat interface. Messages are plain OpenAI-style dicts, so conversation history and tool
results survive a provider switch unchanged (no tool is ever executed twice)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Protocol

_THINK_RE = re.compile(r"<think>.*?</think>", re.S | re.I)
_UNCLOSED_THINK_RE = re.compile(r"<think>.*$", re.S | re.I)
_TOOL_CALL_TAG_RE = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.S | re.I)


class ProviderError(Exception):
    """Safe error: only a short code, never provider text, URLs or keys."""

    def __init__(self, code: str, provider: str = ""):
        super().__init__(code)
        self.code = code
        self.provider = provider


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict


@dataclass
class ChatResult:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict = field(default_factory=dict)


class ChatProvider(Protocol):
    name: str
    model: str | None
    is_cloud: bool
    supports_vision: bool

    @property
    def configured(self) -> bool: ...

    async def health(self) -> bool: ...

    async def chat(self, messages: list[dict], tools: list[dict] | None = None, json_mode: bool = False,
                   temperature: float = 0.2, max_tokens: int = 1024) -> ChatResult: ...


def strip_thinking(text: str) -> str:
    cleaned = _THINK_RE.sub("", text or "")
    cleaned = _UNCLOSED_THINK_RE.sub("", cleaned)
    return cleaned.strip()


def parse_tool_arguments(raw_args: Any) -> dict:
    """Decode dict or JSON-string tool arguments safely into a dict."""
    if raw_args is None:
        return {}
    if isinstance(raw_args, dict):
        return dict(raw_args)
    if isinstance(raw_args, str):
        txt = raw_args.strip()
        if not txt:
            return {}
        try:
            decoded = json.loads(txt)
            if isinstance(decoded, dict):
                return decoded
        except ValueError:
            return {}
    return {}


def recover_tool_calls(text: str) -> tuple[str, list[ToolCall]]:
    """Recover textual <tool_call>{...}</tool_call> payloads sometimes emitted by Qwen templates."""
    if not text or "<tool_call>" not in text.lower():
        return text, []
    recovered: list[ToolCall] = []

    def _collect(m: re.Match) -> str:
        try:
            obj = json.loads(m.group(1))
        except ValueError:
            return m.group(0)
        if not isinstance(obj, dict) or not obj.get("name"):
            return m.group(0)
        recovered.append(
            ToolCall(
                id=f"call_{len(recovered)}",
                name=str(obj["name"]).strip(),
                args=parse_tool_arguments(obj.get("arguments")),
            )
        )
        return ""

    cleaned = _TOOL_CALL_TAG_RE.sub(_collect, text).strip()
    return cleaned, recovered


def content_to_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in content)
    return str(content or "")


def to_langchain_messages(messages: list[dict]):
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

    out = []
    for m in messages:
        role = m["role"]
        content = m.get("content", "")
        if role == "system":
            out.append(SystemMessage(content=content))
        elif role == "user":
            out.append(HumanMessage(content=content))
        elif role == "assistant":
            calls = []
            for c in m.get("tool_calls") or []:
                fn = c["function"]
                args = fn["arguments"]
                calls.append({"id": c["id"], "name": fn["name"],
                              "args": json.loads(args) if isinstance(args, str) and args else (args or {})})
            out.append(AIMessage(content=content or "", tool_calls=calls))
        elif role == "tool":
            out.append(ToolMessage(content=content, tool_call_id=m["tool_call_id"], name=m.get("name", "tool")))
    return out


def from_langchain_result(msg) -> ChatResult:
    calls = []
    for i, c in enumerate(getattr(msg, "tool_calls", None) or []):
        name = str(c.get("name") or "").strip()
        if not name:
            continue
        calls.append(ToolCall(id=c.get("id") or f"call_{i}", name=name, args=parse_tool_arguments(c.get("args"))))
    text = strip_thinking(content_to_text(msg.content))
    if not calls and text:
        text, calls = recover_tool_calls(text)
    usage = getattr(msg, "usage_metadata", None) or {}
    return ChatResult(content=text, tool_calls=calls, usage=dict(usage))


def map_exception(exc: Exception, provider: str) -> ProviderError:
    """Map arbitrary SDK exceptions to a safe code (never leak keys/URLs)."""
    name = type(exc).__name__.lower()
    text = str(exc).lower()
    if "timeout" in name or "timed out" in text:
        code = "timeout"
    elif any(k in text for k in ("401", "403", "api key", "api_key", "unauthor", "permission", "invalid_api")) \
            or "authentication" in name:
        code = "auth_error"
    elif "429" in text or "rate" in name or "quota" in text or "resource_exhausted" in text:
        code = "rate_limited"
    elif "404" in text or "not found" in text or "notfound" in name:
        code = "model_not_found"
    elif any(k in name for k in ("connect", "connection", "network")) or "connection" in text:
        code = "connection_error"
    else:
        code = "provider_error"
    return ProviderError(code, provider)
