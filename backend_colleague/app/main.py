"""GAIA Backend FastAPI application entrypoint.

Run:
  uvicorn app.main:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.errors import register_exception_handlers
from app.api.routes import (
    assistant,
    authentication,
    devices,
    diagnoses,
    farmers,
    farms,
    health,
    knowledge,
    media,
    plots,
    telemetry,
)
from app.config import Settings, get_settings
from app.container import Container
from app.infrastructure.logging import configure_logging


def create_app(
    *,
    settings: Settings | None = None,
    container: Container | None = None,
) -> FastAPI:
    cfg = settings or (container.settings if container else get_settings())
    configure_logging(cfg.log_level)

    @asynccontextmanager
    async def lifespan(fastapi_app: FastAPI):
        app_container = container or Container.build(cfg)
        fastapi_app.state.container = app_container
        app_container.start_background()
        try:
            yield
        finally:
            app_container.stop_background()

    app = FastAPI(
        title="GAIA Agricultural Backend API",
        version=__version__,
        description=(
            "Standalone agricultural data, IoT ingestion, sensor aggregation, "
            "knowledge storage, and application gateway service for GAIA."
        ),
        lifespan=lifespan,
    )

    if container is not None:
        app.state.container = container

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    register_exception_handlers(app)

    # GAIA-contract compatibility layer (additive; see COMPAT_CHANGES.md). Mounted first so its paths take precedence.
    from app.compat.routes import mount_compat

    mount_compat(app)

    for router_mod in (
        health,
        authentication,
        farmers,
        farms,
        plots,
        devices,
        telemetry,
        media,
        knowledge,
        diagnoses,
        assistant,
    ):
        app.include_router(router_mod.router, prefix="/api/v1")

    return app


def get_app() -> FastAPI:
    return create_app()


app = create_app()


if __name__ == "__main__":
    import uvicorn

    cfg = get_settings()
    uvicorn.run("app.main:create_app", factory=True, host=cfg.gaia_host, port=cfg.gaia_port)
