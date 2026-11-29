"""Authenticated HTTP client communicating with the standalone GAIA Agentic Engine."""

from __future__ import annotations

import json
import logging
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.agent_gateway.schemas import (
    AgentAChatRequest,
    AgentAChatResponse,
    AgentBExecutionResponse,
    InternalDiagnosisMetadata,
)
from app.config import Settings

log = logging.getLogger(__name__)
ModelT = TypeVar("ModelT", bound=BaseModel)


class AgentGatewayError(RuntimeError):
    """Base error raised for Agentic Engine communication failures."""

    def __init__(self, message: str, *, code: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


class AgentGatewayConfigError(AgentGatewayError):
    def __init__(self, message: str) -> None:
        super().__init__(message, code="agent_gateway_not_configured", status_code=503)


class AgentTimeoutError(AgentGatewayError):
    def __init__(self, message: str) -> None:
        super().__init__(message, code="agent_timeout", status_code=504)


class AgentUnavailableError(AgentGatewayError):
    def __init__(self, message: str, *, status_code: int = 503) -> None:
        super().__init__(message, code="agent_unavailable", status_code=status_code)


class AgentInvalidResponseError(AgentGatewayError):
    def __init__(self, message: str) -> None:
        super().__init__(message, code="invalid_agent_response", status_code=502)


class AgentGatewayClient:
    """Bounded, idempotency-aware client for Agentic Engine Agent B and Agent A routes.

    Important safety policy:
    - Never blindly retries after ``ReadTimeout`` or HTTP 5xx once a request was transmitted,
      preventing duplicate GPU inference or redundant text LLM calls.
    - Retries are restricted strictly to pre-request connection failures.
    """

    DIAGNOSE_PATH = "/internal/v1/agent-b/diagnose"
    AGENT_A_CHAT_PATH = "/internal/v1/agent-a/chat"

    def __init__(
        self,
        settings: Settings,
        *,
        async_transport: httpx.AsyncBaseTransport | None = None,
        sync_transport: httpx.BaseTransport | None = None,
        max_connect_retries: int = 1,
    ) -> None:
        self.settings = settings
        self._async_transport = async_transport
        self._sync_transport = sync_transport
        self._max_connect_retries = max(0, max_connect_retries)

    def _require_configured(self) -> tuple[str, str]:
        base_url = (self.settings.agent_engine_url or "").strip().rstrip("/")
        token = (self.settings.agent_engine_auth_token or "").strip()
        if not base_url or not token:
            raise AgentGatewayConfigError(
                "GAIA_AGENT_ENGINE_URL and GAIA_AGENT_ENGINE_AUTH_TOKEN must be configured."
            )
        return base_url, token

    def _timeout(self) -> httpx.Timeout:
        return httpx.Timeout(
            connect=self.settings.agent_connect_timeout_seconds,
            read=self.settings.agent_timeout_seconds,
            write=30.0,
            pool=5.0,
        )

    def _headers(self, token: str, request_id: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {token}",
            "X-GAIA-Service-Token": token,
            "X-GAIA-Caller": "gaia-backend",
            "X-Request-Id": request_id,
        }

    def _parse_response(self, resp: httpx.Response, model_cls: type[ModelT]) -> ModelT:
        if resp.status_code in {400, 413, 422}:
            detail = self._extract_detail(resp)
            raise AgentGatewayError(
                f"Agentic Engine rejected request ({resp.status_code}): {detail}",
                code="agent_rejected_input",
                status_code=resp.status_code,
            )
        if resp.status_code in {401, 403, 503}:
            detail = self._extract_detail(resp)
            raise AgentUnavailableError(
                f"Agentic Engine unavailable or auth mismatch ({resp.status_code}): {detail}",
                status_code=503,
            )
        if resp.status_code >= 500:
            detail = self._extract_detail(resp)
            raise AgentUnavailableError(
                f"Agentic Engine internal failure ({resp.status_code}): {detail}",
                status_code=502,
            )
        if resp.status_code != 200:
            raise AgentInvalidResponseError(
                f"Unexpected status {resp.status_code} from Agentic Engine."
            )

        try:
            data = resp.json()
            return model_cls.model_validate(data)
        except (ValueError, ValidationError) as exc:
            raise AgentInvalidResponseError(
                f"Agentic Engine returned invalid {model_cls.__name__} payload: {exc}"
            ) from exc

    @staticmethod
    def _extract_detail(resp: httpx.Response) -> str:
        try:
            body = resp.json()
            if isinstance(body, dict) and "detail" in body:
                return str(body["detail"])[:240]
        except ValueError:
            log.debug("Non-JSON error detail from Agentic Engine status=%s", resp.status_code)
        return resp.text[:240]

    async def _post_async(
        self,
        *,
        path: str,
        request_id: str,
        model_cls: type[ModelT],
        post_kwargs: dict,
    ) -> ModelT:
        base_url, token = self._require_configured()
        headers = self._headers(token, request_id)

        last_connect_exc: Exception | None = None
        async with httpx.AsyncClient(
            base_url=base_url,
            timeout=self._timeout(),
            transport=self._async_transport,
        ) as client:
            for attempt in range(self._max_connect_retries + 1):
                try:
                    resp = await client.post(path, headers=headers, **post_kwargs)
                    return self._parse_response(resp, model_cls)
                except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                    last_connect_exc = exc
                    if attempt < self._max_connect_retries:
                        log.warning(
                            "Agentic Engine connection failed (attempt %d); retrying: %s",
                            attempt + 1,
                            exc,
                        )
                        continue
                    raise AgentUnavailableError(
                        f"Could not connect to Agentic Engine at {base_url}: {exc}"
                    ) from exc
                except (httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout) as exc:
                    raise AgentTimeoutError(
                        f"Agentic Engine timed out after {self.settings.agent_timeout_seconds}s: {exc}"
                    ) from exc
                except httpx.HTTPError as exc:
                    raise AgentUnavailableError(f"Agentic Engine transport error: {exc}") from exc

        raise AgentUnavailableError(f"Agentic Engine unreachable: {last_connect_exc}")

    def _post_sync(
        self,
        *,
        path: str,
        request_id: str,
        model_cls: type[ModelT],
        post_kwargs: dict,
    ) -> ModelT:
        base_url, token = self._require_configured()
        headers = self._headers(token, request_id)

        with httpx.Client(
            base_url=base_url,
            timeout=self._timeout(),
            transport=self._sync_transport,
        ) as client:
            for attempt in range(self._max_connect_retries + 1):
                try:
                    resp = client.post(path, headers=headers, **post_kwargs)
                    return self._parse_response(resp, model_cls)
                except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                    if attempt < self._max_connect_retries:
                        continue
                    raise AgentUnavailableError(
                        f"Could not connect to Agentic Engine at {base_url}: {exc}"
                    ) from exc
                except (httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout) as exc:
                    raise AgentTimeoutError(
                        f"Agentic Engine timed out after {self.settings.agent_timeout_seconds}s: {exc}"
                    ) from exc
                except httpx.HTTPError as exc:
                    raise AgentUnavailableError(f"Agentic Engine transport error: {exc}") from exc

        raise AgentUnavailableError("Agentic Engine unreachable")

    async def diagnose(
        self,
        *,
        image_bytes: bytes,
        filename: str,
        mime_type: str,
        metadata: InternalDiagnosisMetadata,
    ) -> AgentBExecutionResponse:
        meta_json = json.dumps(metadata.model_dump(mode="json"), separators=(",", ":"))
        return await self._post_async(
            path=self.DIAGNOSE_PATH,
            request_id=metadata.request_id,
            model_cls=AgentBExecutionResponse,
            post_kwargs={"files": {"image": (filename, image_bytes, mime_type)}, "data": {"metadata": meta_json}},
        )

    def diagnose_sync(
        self,
        *,
        image_bytes: bytes,
        filename: str,
        mime_type: str,
        metadata: InternalDiagnosisMetadata,
    ) -> AgentBExecutionResponse:
        meta_json = json.dumps(metadata.model_dump(mode="json"), separators=(",", ":"))
        return self._post_sync(
            path=self.DIAGNOSE_PATH,
            request_id=metadata.request_id,
            model_cls=AgentBExecutionResponse,
            post_kwargs={"files": {"image": (filename, image_bytes, mime_type)}, "data": {"metadata": meta_json}},
        )

    async def chat_agent_a(self, request: AgentAChatRequest) -> AgentAChatResponse:
        return await self._post_async(
            path=self.AGENT_A_CHAT_PATH,
            request_id=request.request_id,
            model_cls=AgentAChatResponse,
            post_kwargs={"json": request.model_dump(mode="json")},
        )

    def chat_agent_a_sync(self, request: AgentAChatRequest) -> AgentAChatResponse:
        return self._post_sync(
            path=self.AGENT_A_CHAT_PATH,
            request_id=request.request_id,
            model_cls=AgentAChatResponse,
            post_kwargs={"json": request.model_dump(mode="json")},
        )

    async def check_health(self) -> dict:
        base_url = (self.settings.agent_engine_url or "").strip().rstrip("/")
        if not base_url:
            return {"configured": False, "reachable": False}
        try:
            async with httpx.AsyncClient(
                base_url=base_url,
                timeout=httpx.Timeout(connect=2.0, read=5.0, write=2.0, pool=2.0),
                transport=self._async_transport,
            ) as client:
                r = await client.get("/health")
                return {
                    "configured": True,
                    "reachable": r.status_code == 200,
                    "status_code": r.status_code,
                    "body": r.json() if r.status_code == 200 else None,
                }
        except (httpx.HTTPError, ValueError) as exc:
            return {"configured": True, "reachable": False, "error": str(exc)}
