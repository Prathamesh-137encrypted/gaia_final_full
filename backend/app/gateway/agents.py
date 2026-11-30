"""HTTP client for the agents service (service key, timeouts, SSE relay, response validation)."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator

import httpx

from ..config import get_settings

OK_STATUSES = {"ok", "partial"}
ALL_STATUSES = {"ok", "partial", "unavailable", "error"}


class AgentError(Exception):
    def __init__(self, reason: str, detail: str | None = None):
        super().__init__(reason)
        self.reason = reason
        self.detail = detail


def empty_display() -> dict:
    return {"headline": "", "notes": [], "charts": [], "badges": [], "advice": None, "follow_ups": []}


def unavailable_response(reason: str, request_id: str | None = None, language: str = "en") -> dict:
    return {
        "request_id": request_id, "status": "unavailable", "reason": reason, "language": language,
        "display": empty_display(), "observations": [], "coverage": [], "sources": [], "answer_text": "",
        "details": {"trace": [], "provider": None, "warnings": [reason], "latency_ms": 0},
    }


def validate_response(data: object) -> dict:
    """Minimal structural validation of an agent response; normalises optional blocks."""
    if not isinstance(data, dict):
        raise AgentError("invalid_agent_response", "not an object")
    if data.get("status") not in ALL_STATUSES:
        raise AgentError("invalid_agent_response", "bad status")
    disp = data.get("display")
    if not isinstance(disp, dict):
        raise AgentError("invalid_agent_response", "display missing")
    base = empty_display()
    for k in ("notes", "charts", "badges", "follow_ups"):
        v = disp.get(k, base[k])
        if not isinstance(v, list):
            raise AgentError("invalid_agent_response", f"display.{k} not a list")
        base[k] = v
    if not isinstance(disp.get("headline", ""), str):
        raise AgentError("invalid_agent_response", "headline not a string")
    base["headline"] = disp.get("headline", "")
    base["advice"] = disp.get("advice")
    out = dict(data)
    out["display"] = base
    for k, default in (("observations", []), ("coverage", []), ("sources", [])):
        out[k] = data.get(k) if isinstance(data.get(k), list) else default
    out.setdefault("answer_text", "")
    out["details"] = data.get("details") if isinstance(data.get("details"), dict) else {}
    return out


def _parse_sse(lines: Iterator[str]) -> Iterator[tuple[str, dict]]:
    event, data_lines = "message", []
    for line in lines:
        if line == "":
            if data_lines:
                try:
                    yield event, json.loads("\n".join(data_lines))
                except ValueError:
                    yield "error", {"reason": "invalid_sse_payload"}
            event, data_lines = "message", []
        elif line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
    if data_lines:
        try:
            yield event, json.loads("\n".join(data_lines))
        except ValueError:
            yield "error", {"reason": "invalid_sse_payload"}


class AgentsClient:
    def __init__(self, base_url: str, key: str, timeout: float = 240.0, transport: httpx.BaseTransport | None = None):
        self.base = base_url.rstrip("/")
        self.key = key
        self.timeout = httpx.Timeout(timeout, connect=5.0)
        self._client = httpx.Client(transport=transport, timeout=self.timeout)
        self._cap: tuple[float, dict] | None = None
        self._lock = threading.Lock()

    def _headers(self, request_id: str | None = None, **extra: str) -> dict:
        hdrs = {"Authorization": f"Bearer {self.key}", "X-GAIA-Service-Token": self.key, **extra}
        if request_id:
            hdrs["X-Request-Id"] = request_id
        return hdrs

    def _wrap(self, exc: Exception) -> AgentError:
        if isinstance(exc, httpx.TimeoutException):
            return AgentError("agent_timeout")
        return AgentError("agents_unreachable", type(exc).__name__)

    def _json(self, r: httpx.Response) -> dict:
        if r.status_code in (401, 403):
            raise AgentError("agent_auth_failed")
        if r.status_code >= 400:
            raise AgentError(f"agent_http_{r.status_code}")
        try:
            return r.json()
        except ValueError as exc:
            raise AgentError("invalid_agent_response", "not json") from exc

    def chat(self, payload: dict) -> dict:
        try:
            r = self._client.post(f"{self.base}/internal/v1/agent-a/chat", json=payload,
                                  headers=self._headers(request_id=payload.get("request_id"),
                                                        Accept="application/json"))
        except httpx.HTTPError as exc:
            raise self._wrap(exc) from exc
        return validate_response(self._json(r))

    def chat_stream(self, payload: dict) -> Iterator[tuple[str, dict]]:
        try:
            with self._client.stream("POST", f"{self.base}/internal/v1/agent-a/chat", json=payload,
                                     headers=self._headers(request_id=payload.get("request_id"),
                                                           Accept="text/event-stream")) as r:
                if r.status_code in (401, 403):
                    raise AgentError("agent_auth_failed")
                if r.status_code >= 400:
                    raise AgentError(f"agent_http_{r.status_code}")
                ctype = r.headers.get("content-type", "")
                if "event-stream" not in ctype:  # agent answered with plain JSON
                    r.read()
                    yield "final", validate_response(r.json())
                    return
                for event, data in _parse_sse(r.iter_lines()):
                    if event == "final":
                        yield "final", validate_response(data)
                    else:
                        yield event, data
        except httpx.HTTPError as exc:
            raise self._wrap(exc) from exc

    def diagnose(self, image: bytes, filename: str, content_type: str, payload: dict) -> dict:
        try:
            r = self._client.post(
                f"{self.base}/internal/v1/agent-b/diagnose",
                files={"image": (filename, image, content_type)}, data={"payload": json.dumps(payload)},
                headers=self._headers(request_id=payload.get("request_id")))
        except httpx.HTTPError as exc:
            raise self._wrap(exc) from exc
        return validate_response(self._json(r))

    def translate(self, texts: list[str], source: str, target: str) -> dict | None:
        try:
            r = self._client.post(f"{self.base}/internal/v1/translate",
                                  json={"texts": texts, "source": source, "target": target},
                                  headers=self._headers(), timeout=httpx.Timeout(30.0, connect=3.0))
            if r.status_code >= 400:
                return None
            data = r.json()
            return data if isinstance(data.get("texts"), list) and len(data["texts"]) == len(texts) else None
        except (httpx.HTTPError, ValueError):
            return None

    def capabilities(self) -> dict:
        """Agents readiness; cached for 10 s. Never raises: unreachable agents are reported, not fatal."""
        with self._lock:
            if self._cap and time.monotonic() - self._cap[0] < 10:
                return self._cap[1]
        try:
            r = self._client.get(f"{self.base}/capabilities", headers=self._headers(),
                                 timeout=httpx.Timeout(6.0, connect=2.0))
            if r.status_code >= 400:
                res = {"reachable": False, "error": f"http_{r.status_code}"}
            else:
                res = {"reachable": True, "capabilities": r.json()}
        except (httpx.HTTPError, ValueError) as exc:
            res = {"reachable": False, "error": type(exc).__name__}
        with self._lock:
            self._cap = (time.monotonic(), res)
        return res


_client: AgentsClient | None = None


def get_agents_client() -> AgentsClient:
    global _client
    if _client is None:
        s = get_settings()
        _client = AgentsClient(s.agents_base_url, s.agents_service_key, s.agent_request_timeout_s)
    return _client


def reset_agents_client() -> None:
    global _client
    _client = None
