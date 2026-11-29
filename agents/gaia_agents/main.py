"""GAIA agents service (FastAPI, :8010).  Run:  uvicorn gaia_agents.main:app --host 0.0.0.0 --port 8010"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from . import __version__
from .api.routes import router
from .config import Settings, get_settings
from .container import Services, build_services


def create_app(settings: Settings | None = None, services: Services | None = None) -> FastAPI:
    settings = settings or get_settings()
    services = services or build_services(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        services.provider.close()

    app = FastAPI(title="GAIA Agents", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None,
                  openapi_url=None)
    app.state.services = services
    app.include_router(router)
    return app


app = create_app()
