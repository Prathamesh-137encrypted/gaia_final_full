# GAIA Backend — Standalone Agricultural Data, IoT Ingestion & Knowledge Platform

> **Ownership:** **GAIA Backend** owns PostgreSQL (`16` + `pgvector` + `pg_trgm`), Alembic migrations, farmer/RBAC authentication, multi-farm/plot/device CRUD, telemetry ingestion, 15-minute window & daily rollups, private media storage, conversation/session persistence, and all user/frontend-facing `/api/v1/...` APIs.  
> **Paired Agentic Engine (`GAIA-Agentic-Engine`)** remains an independently deployed stateless service on `:8010` owning Agent A (`Qwen3` + `Gemini`), Agent B (`ConvNeXt-Tiny` + `Qwen3-VL-2B`), and allowlisted tool orchestration.

---

## 1. Architecture & Shared Documentation

```text
Frontend / Mobile App ──(public REST + Bearer Token)──▶ GAIA Backend (:8000)
                                                          ├── PostgreSQL 16 + pgvector (:5432 / :5434)
                                                          ├── Private Media Storage (./storage/media)
                                                          └── AgentGatewayClient (X-GAIA-Service-Token)
                                                                  │
                                                                  ▼
                                                          GAIA Agentic Engine (:8010)
```

- [docs/API_AND_INTEGRATION_CONTRACT.md](docs/API_AND_INTEGRATION_CONTRACT.md) — Complete implemented Backend + Engine endpoint specs & Pydantic schemas
- [docs/FRONTEND_INTEGRATION.md](docs/FRONTEND_INTEGRATION.md) — Authoritative guide for frontend developers (always call Backend, never Engine or Postgres directly)
- [docs/architecture.md](docs/architecture.md) — Modular monolith layer responsibilities
- [docs/database_schema.md](docs/database_schema.md) — PostgreSQL + `pgvector` tables, indexes, and four read-only `agent_*_v` views
- [docs/agent_integration.md](docs/agent_integration.md) — Gateway retry policy & restricted `gaia_agent_reader` setup
- [docs/ingestion_contract.md](docs/ingestion_contract.md) — IoT rover telemetry batch, software collection toggles, and media validation contract
- [docs/deployment.md](docs/deployment.md) — Startup checklist and production hardening

---

## 2. Directory Structure

```text
GAIA-Backend/
├── app/
│   ├── agent_gateway/            # AgentGatewayClient, AssistantOrchestrator, DiagnosisOrchestrator, schemas
│   ├── api/                      # FastAPI /api/v1 routes, dependencies, error handlers, Pydantic schemas
│   ├── domain/                   # User auth/RBAC, sensor registry, timezone helpers
│   ├── infrastructure/
│   │   ├── database/             # SQLAlchemy models, Alembic migrations, views, repositories, sessions
│   │   ├── logging/              # Structured JSON logging
│   │   ├── messaging/            # Notification delivery abstraction
│   │   ├── providers/            # Optional Layer-3 LLM digest provider interface
│   │   └── storage/              # Private MediaStorageProvider (local storage backend)
│   ├── ingestion/                # Device auth, timestamp normalization, batch telemetry & magic-byte media
│   ├── knowledge/                # Chunker, EmbeddingProvider, KnowledgeStore, HybridSearchService (RRF)
│   ├── processing/               # 15m window aggregation, 5m coverage, daily rollups, deterministic docs
│   ├── workers/                  # Periodic background workers (aggregation, embedding, agent, media, notif)
│   ├── config.py
│   ├── container.py
│   └── main.py                   # FastAPI entrypoint (create_app)
├── docs/
├── scripts/
│   ├── provision_agent_reader.sql  # Restricted SELECT-only PostgreSQL role for Agentic Engine
│   ├── seed_dev_data.py            # Deterministic SYNTHETIC dev fixture data ([DEV SYNTHETIC FIXTURE])
│   └── verify_database.py          # Schema, extensions & view verification helper
├── tests/                        # Unit, API/RBAC/gateway, and opt-in PostgreSQL integration tests
├── .env.example                  # Placeholder configuration (zero real secrets)
├── alembic.ini
├── docker-compose.yml            # PostgreSQL 16 + pgvector:pg16 container definition
├── requirements.txt
└── requirements-dev.txt
```

---

## 3. Prerequisites & Installation

1. **Python:** `3.11+` (verified on Python `3.13.7`)
2. **PostgreSQL 16 + `pgvector` + `pg_trgm`:** Docker Desktop / Compose (`pgvector/pgvector:pg16` in [docker-compose.yml](docker-compose.yml)) or native PostgreSQL `16+` with `pgvector`

### Python Environment Setup

```powershell
git clone <GAIA-Backend-repo-url> GAIA-Backend
cd GAIA-Backend

python -m venv .venv
.\.venv\Scripts\Activate.ps1

pip install -r requirements.txt
# For tests and linting:
pip install -r requirements-dev.txt
```

### Environment Configuration

```powershell
Copy-Item .env.example .env
```

Edit `.env` (gitignored; **never commit real credentials**):
- `GAIA_DATABASE_URL`: PostgreSQL SQLAlchemy DSN (`postgresql+psycopg://USER:PASSWORD@127.0.0.1:5432/gaia_backend`)
- `GAIA_AUTH_TOKEN_SECRET`: random HMAC signing secret for bearer sessions
- `GAIA_AGENT_ENGINE_URL`: e.g. `http://127.0.0.1:8010`
- `GAIA_AGENT_ENGINE_AUTH_TOKEN`: high-entropy shared token matching `GAIA_SERVICE_AUTH_TOKEN` in **GAIA Agentic Engine**
- `GAIA_CORS_ORIGINS`: JSON array of allowed frontend origins (e.g. `["http://localhost:3000","http://localhost:5173"]`)

---

## 4. Database Setup, Migrations & Synthetic Dev Seeding

> Always create the database and run Alembic migrations **before** starting FastAPI.

### 1. Start PostgreSQL + pgvector

```powershell
docker compose up -d postgres
docker compose ps postgres
```

*(If port `5432` is already in use on your machine, set `POSTGRES_PORT=5434` in `.env` and match the port in `GAIA_DATABASE_URL`.)*

### 2. Run Alembic Migrations & Verify Schema

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe scripts\verify_database.py
```

This creates all `24` tables (including `alembic_version`), `vector` and `pg_trgm` extensions, FTS/trigram indexes, and the four read-only views (`agent_raw_telemetry_v`, `agent_sensor_windows_v`, `agent_sensor_coverage_v`, `agent_knowledge_chunks_v`).

### 3. Provision Restricted Engine Reader Role

Replace `<CHANGE_ME_STRONG_READONLY_PASSWORD>` before running as PostgreSQL admin:

```powershell
(Get-Content scripts\provision_agent_reader.sql -Raw).Replace('<CHANGE_ME_STRONG_READONLY_PASSWORD>', '<readonly_password>') |
  docker exec -i gaia-backend-postgres psql -U <postgres_user> -d gaia_backend -v ON_ERROR_STOP=1
```

### 4. Seed Synthetic Development Fixtures (Dev/Test Only)

```powershell
.\.venv\Scripts\python.exe scripts\seed_dev_data.py
```

- Strictly blocked outside `GAIA_ENV=development|test`.
- Populates synthetic farmer (`farmer@example.local` / `dev_farmer_1`), farm (`farm_demo_1`), plots (`plot_north_1`, `plot_south_2`), rover (`rover_001`), telemetry, coverage windows, and knowledge notes explicitly tagged with `[DEV SYNTHETIC FIXTURE]`. Prints the one-time dev device token.

---

## 5. Starting FastAPI, Health Check & Authentication

```powershell
.\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000
```

- **Health Check (`GET http://127.0.0.1:8000/api/v1/health`):** returns `status="ok"`, `database.connected=true`, embedding readiness, `agent_engine` reachability, and pending window count.
- **OpenAPI / Swagger UI:** `http://127.0.0.1:8000/docs`
- **Authentication:**
  - In `GAIA_ENV=development|test`, obtain a signed bearer token via `POST /api/v1/auth/dev-token` (`{"email": "farmer@example.local"}`) and pass `Authorization: Bearer <access_token>`.
  - `POST /api/v1/auth/dev-token` and `X-Dev-User-*` headers are forcibly disabled whenever `GAIA_ENV` is not `development` or `test`.

---

## 6. Agent Gateway Integration & APIs

- **Agent A Chat (`POST /api/v1/assistant/chat`, `GET /api/v1/assistant/sessions`, `GET /api/v1/assistant/sessions/{id}`):** enforces RBAC (`require_farm_membership`), forwards `TrustedBackendContext` + bounded conversation history to Engine `POST /internal/v1/agent-a/chat`, and persists `AssistantSession` / `AssistantMessage` records.
- **Agent B Diagnosis (`POST /api/v1/diagnoses`, `GET /api/v1/diagnoses/{id}/details`):** stores validated uploaded image via `MediaStorageProvider`, prevents duplicate GPU runs via `Idempotency-Key` + no post-dispatch timeout retries, and forwards bytes to Engine `POST /internal/v1/agent-b/diagnose`.

See [docs/API_AND_INTEGRATION_CONTRACT.md](docs/API_AND_INTEGRATION_CONTRACT.md) and [docs/FRONTEND_INTEGRATION.md](docs/FRONTEND_INTEGRATION.md) for full request/response contracts and error codes.

---

## 7. Tests & Verification Matrix

| Suite / Command | Category | Requirements |
| --- | --- | --- |
| `.\.venv\Scripts\pytest.exe -v -rs` | **Unit, API & Mocked Gateway** (`20 passed, 1 opt-in skipped`) | Runs offline using ephemeral SQLite; zero external DB/LLM needed |
| `GAIA_RUN_PG_INTEGRATION=1 GAIA_DATABASE_URL="..." .\.venv\Scripts\pytest.exe tests/integration/test_postgres_pgvector.py -v` | **Live PostgreSQL + pgvector + RLS Integration** | Live PostgreSQL 16 + `pgvector` + `gaia_agent_reader` |
| `.\.venv\Scripts\ruff.exe check .` | **Lint** | `ruff` |

---

## 8. Verified Status & Known Limitations

- **Verified:** Backend unit/API/RBAC/gateway suite (`20 passed`), live PostgreSQL + pgvector views & RLS integration (`1 passed`), Ruff lint (`All checks passed!`), and live Backend $\rightarrow$ Engine Agent A chat + session persistence E2E all passed.
- **Pending Embedding Model (`embedding_model_not_configured`):** `GAIA_EMBEDDING_*` variables are intentionally blank until a production neural embedding model is chosen; lexical FTS + `pg_trgm` works immediately, while vector `semantic_search_ready` remains `false`.
- **Live Gemini API Verification:** Tested only in Engine mocked/router suites; live failover remains unverified until `GEMINI_API_KEY` is supplied on the Engine.
- **Live Agent B CUDA Inference:** In-process/API gateway contracts pass; live Engine CUDA loading of `Qwen3-VL-2B` hit a Windows host virtual-memory commit ceiling (`Event ID 2004` / `torch_cpu.dll`) on the reference 16 GB RAM host with concurrent WSL2/IDE workloads.
- **GUC Trust Boundary:** PostgreSQL `agent_*_v` view isolation uses `app.current_farm_id` session variables set by Engine transactions; treat `gaia_agent_reader` credentials strictly as private Backend $\leftrightarrow$ Engine secrets over TLS.

---

## 9. Troubleshooting

- **`GAIA_DATABASE_URL is not configured`**: Copy `.env.example` to `.env` and set a valid PostgreSQL DSN before running Alembic or FastAPI.
- **`Agentic Engine 503 / 504`**: Ensure **GAIA Agentic Engine** (`gaia_vlm.serve`) is running on `GAIA_AGENT_ENGINE_URL` and `GAIA_AGENT_ENGINE_AUTH_TOKEN` matches Engine `GAIA_SERVICE_AUTH_TOKEN`.
- **`401 Invalid device authentication credential`**: Device tokens are hashed with PBKDF2-HMAC-SHA256 and displayed once at creation/seeding time.
