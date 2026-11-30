"""GAIA backend (FastAPI :8000)."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import scheduler
from .api import admin, auth, chat, device, diagnoses, home, me, notes, rover, system
from .config import get_settings, validate_production_secrets
from .db.init import init_database
from .db.session import get_engine, session_scope

log = logging.getLogger("gaia")


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    if s.is_prod:
        validate_production_secrets(s)
    s.ensure_dirs()
    if not s.is_prod:
        await asyncio.to_thread(init_database, get_engine())
    try:
        with session_scope() as db:
            n = diagnoses.mark_interrupted(db)
            if n:
                log.warning("marked %d interrupted diagnosis job(s) failed (not resubmitted)", n)
    except Exception:  # noqa: BLE001
        log.exception("startup cleanup failed")
    stop, task = asyncio.Event(), None
    if s.scheduler_enabled:
        task = asyncio.create_task(scheduler.loop(stop))
    try:
        yield
    finally:
        stop.set()
        if task is not None:
            await task


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="GAIA backend", version="1.0.0", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=s.cors_list, allow_methods=["*"], allow_headers=["*"],
                       expose_headers=["X-Captured-At"])
    for r in (system.router, auth.router, me.router, admin.router, home.router, rover.router, chat.router,
              diagnoses.router, notes.router, device.router):
        app.include_router(r)
    return app


app = create_app()
