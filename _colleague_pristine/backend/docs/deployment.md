# Deployment Guide (Windows & Production Hardening)

## 1. Local Development Startup (Windows PowerShell)

Terminal 1 — Start PostgreSQL + pgvector:

```powershell
cd GAIA-Backend
docker compose up -d postgres
```

Terminal 2 — Migrate, seed, and start GAIA Backend (`:8000`):

```powershell
cd GAIA-Backend
$env:GAIA_DATABASE_URL = "postgresql+psycopg://USER:PASSWORD@localhost:5432/gaia_backend"
$env:GAIA_AUTH_TOKEN_SECRET = "<replace-with-random-dev-secret>"
$env:GAIA_AGENT_ENGINE_URL = "http://127.0.0.1:8010"
$env:GAIA_AGENT_ENGINE_AUTH_TOKEN = "<replace-with-shared-service-token>"

.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe scripts\seed_dev_data.py
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Terminal 3 — Start GAIA Agentic Engine (`GAIA-Agentic-Engine`, `:8010`):

```powershell
cd ..\GAIA-Agentic-Engine
$env:GAIA_SERVICE_AUTH_TOKEN = "<replace-with-shared-service-token>"
.\venv\Scripts\python.exe -m gaia_vlm.serve
```

## 2. Production Security Checklist

- Set `GAIA_ENV=production` (forcibly disables `GAIA_DEV_AUTH_ENABLED` and `/api/v1/auth/dev-token`).
- Keep `GAIA_DEVICE_AUTH_ENABLED=true`.
- Use TLS (`?sslmode=require`) for PostgreSQL connections and never bind PostgreSQL port `5432` to `0.0.0.0`.
- Terminate HTTPS in front of FastAPI (`GAIA_CORS_ORIGINS` set to explicit app origins, never `*` with credentials).
- Keep `GAIA_MEDIA_STORAGE_PATH` outside any web static mount; serve authorized media only through `/api/v1/farms/{farm_id}/media/{media_id}/content` and `/api/v1/diagnoses/{diagnosis_id}/image`.
- Replace the in-process `PeriodicWorker` loops with durable external workers when scaling beyond single-instance prototype load.
