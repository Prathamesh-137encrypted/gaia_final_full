"""Assembles every compat router. Mounted in ``app.main`` BEFORE the colleague's own routers so these paths win
(``/api/v1/diagnoses`` ... are re-implemented in GAIA-contract form; everything else is additive)."""

from __future__ import annotations

from fastapi import FastAPI

from . import accounts, admin, app_routes, chat_routes, device_routes, diag_routes, system_routes

ROUTERS = (
    device_routes.router,  # /api/telemetry, /api/camera/*   (rover firmware, X-Device-Key)
    accounts.router,       # /api/v1/auth/*, /api/v1/me
    admin.router,          # /api/v1/admin/*
    app_routes.router,     # /api/v1/home, /sensors/*/series, /rover/*, /notes
    chat_routes.router,    # /api/v1/chat/*
    diag_routes.router,    # /api/v1/diagnoses*  (overrides the colleague's farm_id-based diagnosis routes)
    system_routes.router,  # /api/v1/capabilities
)


def mount_compat(app: FastAPI) -> None:
    for r in ROUTERS:
        app.include_router(r)
