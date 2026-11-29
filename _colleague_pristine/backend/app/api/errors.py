"""Consistent JSON error formatting and exception handlers."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.agent_gateway.client import AgentGatewayError
from app.domain.auth import AuthenticationError, AuthorizationError
from app.ingestion.device_auth import DeviceAuthError
from app.ingestion.media import MediaValidationError


def error_payload(*, code: str, message: str, detail=None) -> dict:
    body: dict = {"error": {"code": code, "message": message}}
    if detail is not None:
        body["error"]["detail"] = detail
    return body


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AuthenticationError)
    async def _auth_error(_req: Request, exc: AuthenticationError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=error_payload(code="authentication_error", message=str(exc)),
        )

    @app.exception_handler(AuthorizationError)
    async def _authz_error(_req: Request, exc: AuthorizationError) -> JSONResponse:
        return JSONResponse(
            status_code=403,
            content=error_payload(code="forbidden", message=str(exc)),
        )

    @app.exception_handler(DeviceAuthError)
    async def _device_auth_error(_req: Request, exc: DeviceAuthError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=error_payload(code="device_auth_error", message=str(exc)),
        )

    @app.exception_handler(MediaValidationError)
    async def _media_error(_req: Request, exc: MediaValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=error_payload(code="media_validation_error", message=str(exc)),
        )

    @app.exception_handler(AgentGatewayError)
    async def _agent_error(_req: Request, exc: AgentGatewayError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=error_payload(code=exc.code, message=str(exc)),
        )

    @app.exception_handler(ValueError)
    async def _value_error(_req: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(
            status_code=400,
            content=error_payload(code="bad_request", message=str(exc)),
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_req: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=error_payload(
                code="validation_error",
                message="Request payload validation failed.",
                detail=exc.errors(),
            ),
        )

    @app.exception_handler(HTTPException)
    async def _http_error(_req: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=error_payload(code="http_error", message=str(exc.detail)),
        )
