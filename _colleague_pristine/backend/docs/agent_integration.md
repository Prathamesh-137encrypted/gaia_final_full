# GAIA Backend ↔ GAIA Agentic Engine Integration Guide

## 1. HTTP Gateways (`AgentGatewayClient`)

The Backend calls the standalone Agentic Engine (`GAIA-Agentic-Engine` running `gaia_vlm.serve`) across two internal routes (see [API_AND_INTEGRATION_CONTRACT.md](API_AND_INTEGRATION_CONTRACT.md) and [FRONTEND_INTEGRATION.md](FRONTEND_INTEGRATION.md)):

1. **Agent B (Visual Diagnosis)**: `POST {GAIA_AGENT_ENGINE_URL}/internal/v1/agent-b/diagnose`
   - Multipart form-data (`image`: image bytes, `metadata`: JSON `InternalDiagnosisMetadata` with `TrustedBackendContext`).
   - Dispatched via `DiagnosisOrchestrator` and `AgentWorkerTask`.
2. **Agent A (Farm Assistant)**: `POST {GAIA_AGENT_ENGINE_URL}/internal/v1/agent-a/chat`
   - JSON body (`AgentAChatRequest` with `TrustedBackendContext` + bounded `conversation_history`).
   - Exposed to mobile clients behind `POST /api/v1/assistant/chat`, `GET /api/v1/assistant/sessions`, and `GET /api/v1/assistant/sessions/{session_id}` via `AssistantOrchestrator`, which persists `AssistantSession` and `AssistantMessage` turns in Backend DB after RBAC verification.

Common headers sent on every internal call:
- `Authorization: Bearer <GAIA_AGENT_ENGINE_AUTH_TOKEN>`
- `X-GAIA-Service-Token: <GAIA_AGENT_ENGINE_AUTH_TOKEN>`
- `X-GAIA-Caller: gaia-backend`
- `X-Request-Id: <agent_request_id>`

### Failure & Timeout Policy

- **Idempotency**: Backend checks `(user_id, farm_id, idempotency_key)` on `POST /api/v1/diagnoses` before calling the Engine.
- **No blind post-dispatch retries**: `AgentGatewayClient` never retries after `ReadTimeout` or HTTP 5xx once a request has been transmitted, preventing duplicate GPU runs behind `GAIA_GPU_CONCURRENCY=1`.

## 2. Agentic Engine Read-Only PostgreSQL Configuration

Configure the following environment variables in the Agentic Engine `.env` (gitignored, never commit real passwords) after running `alembic upgrade head` and `scripts/provision_agent_reader.sql`. Use the active PostgreSQL host port (`5432` default, or `POSTGRES_PORT` such as `5434` if `5432` is already allocated on the host):

```dotenv
GAIA_FARM_DATA_PROVIDER=postgres
GAIA_FARM_DATABASE_URL=postgresql+psycopg://gaia_agent_reader:<readonly_password>@127.0.0.1:<pg_port>/gaia_backend?sslmode=disable
GAIA_FARM_DB_ENABLE_RLS=true

# View 1: Raw Telemetry (public.agent_raw_telemetry_v)
GAIA_PG_TELEMETRY_VIEW=public.agent_raw_telemetry_v
GAIA_PG_TELEMETRY_FARM_COL=farm_id
GAIA_PG_TELEMETRY_PLOT_COL=plot_id
GAIA_PG_TELEMETRY_DEVICE_COL=device_id
GAIA_PG_TELEMETRY_SENSOR_COL=sensor_name
GAIA_PG_TELEMETRY_TIME_COL=recorded_at
GAIA_PG_TELEMETRY_VALUE_COL=value
GAIA_PG_TELEMETRY_UNIT_COL=unit
GAIA_PG_TELEMETRY_QUALITY_COL=quality_status
GAIA_PG_TELEMETRY_CALIBRATION_COL=calibration_version
GAIA_PG_TELEMETRY_METADATA_COL=calibration_metadata

# View 2: Precomputed Sensor Windows (public.agent_sensor_windows_v)
GAIA_PG_WINDOWS_VIEW=public.agent_sensor_windows_v
GAIA_PG_WINDOWS_FARM_COL=farm_id
GAIA_PG_WINDOWS_PLOT_COL=plot_id
GAIA_PG_WINDOWS_DEVICE_COL=device_id
GAIA_PG_WINDOWS_SENSOR_COL=sensor_name
GAIA_PG_WINDOWS_START_COL=window_start
GAIA_PG_WINDOWS_END_COL=window_end
GAIA_PG_WINDOWS_COUNT_COL=count
GAIA_PG_WINDOWS_MIN_COL=min_value
GAIA_PG_WINDOWS_MAX_COL=max_value
GAIA_PG_WINDOWS_AVG_COL=avg_value
GAIA_PG_WINDOWS_STD_COL=std_value
GAIA_PG_WINDOWS_FIRST_COL=first_value
GAIA_PG_WINDOWS_LAST_COL=last_value
GAIA_PG_WINDOWS_MIN_TS_COL=min_ts
GAIA_PG_WINDOWS_MAX_TS_COL=max_ts
GAIA_PG_WINDOWS_UNIT_COL=unit
GAIA_PG_WINDOWS_QUALITY_COL=quality_status
GAIA_PG_WINDOWS_METADATA_COL=coverage_metadata

# View 3: Sensor & Device Coverage (public.agent_sensor_coverage_v)
GAIA_PG_COVERAGE_VIEW=public.agent_sensor_coverage_v
GAIA_PG_COVERAGE_FARM_COL=farm_id
GAIA_PG_COVERAGE_PLOT_COL=plot_id
GAIA_PG_COVERAGE_DEVICE_COL=device_id
GAIA_PG_COVERAGE_SENSOR_COL=sensor_name
GAIA_PG_COVERAGE_STATUS_COL=status
GAIA_PG_COVERAGE_RAW_STATUS_COL=raw_status
GAIA_PG_COVERAGE_LAST_SEEN_COL=last_seen_at
GAIA_PG_COVERAGE_COMPLETENESS_COL=completeness_pct
GAIA_PG_COVERAGE_MISSING_COUNT_COL=missing_count
GAIA_PG_COVERAGE_DISABLED_COL=disabled
GAIA_PG_COVERAGE_DISABLED_COUNT_COL=disabled_count
GAIA_PG_COVERAGE_OFFLINE_WINDOWS_COL=offline_windows
GAIA_PG_COVERAGE_TIME_COL=window_time

# View 4: Knowledge Chunks with pgvector + FTS (public.agent_knowledge_chunks_v)
GAIA_PG_KNOWLEDGE_VIEW=public.agent_knowledge_chunks_v
GAIA_PG_KNOWLEDGE_ID_COL=id
GAIA_PG_KNOWLEDGE_FARM_COL=farm_id
GAIA_PG_KNOWLEDGE_PLOT_COL=plot_id
GAIA_PG_KNOWLEDGE_SOURCE_TYPE_COL=source_type
GAIA_PG_KNOWLEDGE_SOURCE_ID_COL=source_id
GAIA_PG_KNOWLEDGE_TITLE_COL=title
GAIA_PG_KNOWLEDGE_CONTENT_COL=content
GAIA_PG_KNOWLEDGE_LANGUAGE_COL=language
GAIA_PG_KNOWLEDGE_EMBEDDING_COL=embedding
GAIA_PG_KNOWLEDGE_EMBEDDING_MODEL_COL=embedding_model
GAIA_PG_KNOWLEDGE_EMBEDDING_VERSION_COL=embedding_version
GAIA_PG_KNOWLEDGE_EMBEDDING_DIMENSIONS_COL=embedding_dimensions
GAIA_PG_KNOWLEDGE_TIME_COL=time_start
GAIA_PG_KNOWLEDGE_TIME_END_COL=time_end
GAIA_PG_KNOWLEDGE_METADATA_COL=metadata
```

## 3. Aligned Cross-Repo Integration Notes (`feat/backend-agent-integration`)

1. **Sensor Registry Alignment**: Both Engine (`gaia/tools/farm/telemetry_query.py`) and Backend (`app/domain/sensors/registry.py`) use the same 9 canonical sensors (`temperature`, `humidity`, `soil_moisture`, `soil_moisture_adc`, `mq2`, `mq5`, `mq6`, `distance_cm`, `battery_v`) plus aliases (`air_temperature`, `dht11_temperature`, `mq-5`, `mq_5`, `ultrasonic`, etc.).
2. **Precomputed Windows + Open-Tail Merging**: Engine reads `public.agent_sensor_windows_v` directly without requiring PostgreSQL 14 `date_bin()` and merges recent unclosed raw readings from `public.agent_raw_telemetry_v`.
3. **Multilingual Hybrid Search Parity**: Engine mirrors Backend's `'english'` snowball stemmer vs Unicode `'simple'` FTS + `pg_trgm` strategy and surfaces `stemmer_available: false` transparently when handling `mr`, `hi`, `ta`, or `kn`.
4. **Pending External Provider Keys**: Set matching `GAIA_EMBEDDING_MODEL`, `GAIA_EMBEDDING_VERSION`, `GAIA_EMBEDDING_DIMENSIONS`, `GAIA_EMBEDDING_DISTANCE`, `GAIA_EMBEDDING_NORMALIZE_L2`, `GAIA_EMBEDDING_LOWERCASE`, and `GAIA_EMBEDDING_QUERY_PREFIX` across both repositories once chosen (`embedding_model_not_configured` while unset), and configure `GAIA_TEXT_LLM_*` on the Engine to enable Agent A (`status="unavailable"` while unset).

## 4. Local Setup, Migration, Seed & Verification Commands

```powershell
# 1. Start PostgreSQL + pgvector container (GAIA-Backend)
$env:POSTGRES_PORT = "5432"  # Or 5434 if host port 5432 is already allocated
docker compose up -d postgres
docker compose ps postgres

# 2. Apply Alembic migrations (creates tables, indexes, views, RLS, and extensions: vector, pg_trgm)
.\.venv\Scripts\alembic.exe upgrade head

# 3. Provision least-privilege gaia_agent_reader role (substitute your password in memory; never commit secrets)
(Get-Content scripts\provision_agent_reader.sql -Raw).Replace('<CHANGE_ME_STRONG_READONLY_PASSWORD>', '<readonly_password>') |
  docker exec -i gaia-backend-postgres psql -U <postgres_user> -d gaia_backend -v ON_ERROR_STOP=1

# 4. Verify schema & seed synthetic dev fixture data
.\.venv\Scripts\python.exe scripts\verify_database.py
.\.venv\Scripts\python.exe scripts\seed_dev_data.py

# 5. Run Backend opt-in PostgreSQL integration test & Engine opt-in PostgreSQL tests
$env:GAIA_RUN_PG_INTEGRATION = "1"
$env:GAIA_DATABASE_URL = "postgresql+psycopg://<backend_user>:<backend_password>@127.0.0.1:5432/gaia_backend"
.\.venv\Scripts\python.exe -m pytest tests/integration/test_postgres_pgvector.py -v

# 6. Run Backend & Engine API servers (two terminals)
.\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000
# In GAIA-Agentic-Engine:
.\venv\Scripts\uvicorn.exe gaia_vlm.serve:app --env-file .env --host 127.0.0.1 --port 8010
```
