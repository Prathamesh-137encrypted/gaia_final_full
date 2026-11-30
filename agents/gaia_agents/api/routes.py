"""HTTP surface. All endpoints except /health require `Authorization: Bearer <GAIA_SERVICE_KEY>`."""

from __future__ import annotations

import asyncio
import hmac
import json
from typing import AsyncIterator

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import ValidationError

from .. import __version__, capabilities
from ..container import Services
from ..display import i18n
from ..graph.agent_a import run_agent_a
from ..graph.agent_b import run_agent_b
from ..schemas import ChatRequest, DiagnosePayload, TranslateRequest, TranslateResponse
from ..translate.detect import detect

router = APIRouter()


def get_services(request: Request) -> Services:
    return request.app.state.services


async def require_key(request: Request, services: Services = Depends(get_services)) -> None:
    key = services.settings.service_key
    if not key:
        raise HTTPException(503, "service_key_not_configured")
    auth = request.headers.get("authorization", "")
    svc_hdr = request.headers.get("x-gaia-service-token")
    scheme, _, bearer_tok = auth.partition(" ")
    if auth and scheme.lower() != "bearer":
        raise HTTPException(401, "invalid_service_key", headers={"WWW-Authenticate": "Bearer"})
    has_bearer = scheme.lower() == "bearer" and bool(bearer_tok.strip())
    has_svc = svc_hdr is not None and bool(svc_hdr.strip())
    if not has_bearer and not has_svc:
        raise HTTPException(401, "invalid_service_key", headers={"WWW-Authenticate": "Bearer"})
    if has_bearer and not hmac.compare_digest(bearer_tok.strip().encode(), key.encode()):
        raise HTTPException(401, "invalid_service_key", headers={"WWW-Authenticate": "Bearer"})
    if has_svc and not hmac.compare_digest(svc_hdr.strip().encode(), key.encode()):
        raise HTTPException(401, "invalid_service_key", headers={"WWW-Authenticate": "Bearer"})


@router.get("/health")
async def health() -> dict:
    return {"status": "ok", "version": __version__}


@router.get("/readiness", dependencies=[Depends(require_key)])
async def readiness(services: Services = Depends(get_services)) -> dict:
    return await capabilities.readiness(services)


@router.get("/capabilities", dependencies=[Depends(require_key)])
async def caps(services: Services = Depends(get_services)) -> dict:
    return await capabilities.collect(services)


def _timeout_response(lang: str, rid: str | None) -> dict:
    from ..schemas import AgentAResponse

    return AgentAResponse.model_validate({
        "request_id": rid, "status": "error", "reason": "timeout", "language": lang,
        "display": {"headline": i18n.t(lang, "headline_error")}, "answer_text": i18n.t(lang, "headline_error"),
        "details": {"warnings": ["timeout"]}}).model_dump()


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.post("/internal/v1/agent-a/chat", dependencies=[Depends(require_key)])
async def agent_a_chat(req: ChatRequest, request: Request, services: Services = Depends(get_services)):
    timeout = services.settings.request_timeout_s
    rid = req.request_id or req.context.request_id or request.headers.get("x-request-id")
    if "text/event-stream" not in request.headers.get("accept", ""):
        try:
            result = await asyncio.wait_for(run_agent_a(services, req), timeout)
        except asyncio.TimeoutError:
            result = _timeout_response(req.language, rid)
        headers = {"X-Request-Id": rid} if rid else {}
        return JSONResponse(result, headers=headers)

    async def stream() -> AsyncIterator[str]:
        queue: asyncio.Queue = asyncio.Queue()

        async def emit(name: str, label: str) -> None:
            await queue.put(("stage", {"name": name, "label": label}))

        async def work() -> dict:
            try:
                return await asyncio.wait_for(run_agent_a(services, req, emit), timeout)
            except asyncio.TimeoutError:
                return _timeout_response(req.language, rid)

        task = asyncio.create_task(work())
        try:
            while True:
                try:
                    event, data = await asyncio.wait_for(queue.get(), 0.1)
                    yield _sse(event, data)
                except asyncio.TimeoutError:
                    if task.done() and queue.empty():
                        break
            result = task.result()
            if result.get("status") == "error":
                yield _sse("error", {"reason": result.get("reason") or "error"})
            else:
                yield _sse("final", result)
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.post("/internal/v1/agent-b/diagnose", dependencies=[Depends(require_key)])
async def agent_b_diagnose(image: UploadFile = File(...), payload: str = Form(...),
                           services: Services = Depends(get_services)):
    try:
        body = DiagnosePayload.model_validate(json.loads(payload))
    except (ValueError, ValidationError) as exc:
        detail = "invalid_payload" if isinstance(exc, ValueError) and not isinstance(exc, ValidationError) \
            else "invalid_payload: " + "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:4])
        raise HTTPException(422, detail) from None
    limit = services.settings.max_upload_mb * 1024 * 1024
    data = await image.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, "image_too_large")
    try:
        result = await asyncio.wait_for(run_agent_b(services, body, data), services.settings.request_timeout_s)
    except asyncio.TimeoutError:
        from ..schemas import AgentBResponse

        result = AgentBResponse.model_validate({
            "request_id": body.request_id, "status": "error", "reason": "timeout", "language": body.language,
            "display": {"headline": i18n.t(body.language, "headline_error")},
            "details": {"warnings": ["timeout"]}}).model_dump()
    headers = {"X-Request-Id": body.request_id} if body.request_id else {}
    return JSONResponse(result, headers=headers)


@router.post("/internal/v1/translate", response_model=TranslateResponse, dependencies=[Depends(require_key)])
async def translate(req: TranslateRequest, services: Services = Depends(get_services)) -> TranslateResponse:
    tr = services.translator
    source = req.source
    detected: str | None = None
    if source == "auto":
        det = detect(" ".join(req.texts), req.target if req.target in ("hi", "mr") else "hi")
        detected = det.lang
        source = det.lang or "auto"
        if det.is_english:
            source, detected = "en", "en"
    elif source not in i18n.LANGS:
        raise HTTPException(422, "unsupported_source_language")
    if source == req.target:
        return TranslateResponse(texts=req.texts, provider=None, detected=detected or source)
    out = await tr.translate(req.texts, source, req.target, req.protect)
    return TranslateResponse(texts=out.texts, provider=out.provider, detected=detected or out.detected,
                             warning=out.warning)
