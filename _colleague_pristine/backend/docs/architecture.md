# GAIA Backend Architecture

## System Separation

| Layer / Responsibility | GAIA Backend (`GAIA-Backend`) | GAIA Agentic Engine (`GAIA-Agentic-Engine`) |
|---|---|---|
| Identity & RBAC | User auth, `FarmMembership` roles, device PBKDF2 credentials | Trusts `TrustedBackendContext` only |
| Farm Domain | Farms, plots, devices, missions | Read-only farm scope consumer |
| IoT Ingestion | Telemetry batches, validation, deduplication, heartbeats, switch events | None |
| Processing | 15-min window aggregation, coverage state machine, `sensor_daily`, deterministic docs | None |
| Knowledge & Embeddings | `KnowledgeStore`, configurable `EmbeddingProvider`, pgvector writes, FTS/RRF search | Query-time `QueryEmbedderProtocol` (exact model/version parity) |
| Database Ownership | Sole owner of PostgreSQL schema, pgvector DDL, Alembic migrations, 4 `agent_*_v` views | Read-only `SELECT` via `gaia_agent_reader` |
| Vision & Agronomic AI | `AgentGatewayClient` + persistent `diagnoses` / `agent_jobs` | `ConvNeXt-Tiny` + `Qwen3-VL-2B`, tools, translation, Gemini second opinion |

## Modular Monolith Layers

- `app/api/`: FastAPI route handlers and Pydantic schemas. Contains zero direct SQL queries or business logic.
- `app/domain/`: Framework-independent auth/RBAC, farm-local time utilities, and centralized sensor registry (`domain/sensors/registry.py`).
- `app/ingestion/`: Device token authentication, timestamp reconstruction, sensor normalization/validation, batch ingestion, and magic-byte media ingestion.
- `app/processing/`: Dirty-window aggregation (`AggregationService`), 5-minute coverage engine (`CoverageService`), daily rollups (`DailyRollupService`), Layer 1/2/3 document generation, and retryable `EmbeddingJobProcessor`.
- `app/knowledge/`: Recursive chunker, strict `EmbeddingProvider` contract, `KnowledgeStore`, and multilingual `HybridSearchService`.
- `app/agent_gateway/`: `AgentGatewayClient` (idempotency + non-retry on post-dispatch timeouts) and `DiagnosisOrchestrator`.
- `app/infrastructure/`: SQLAlchemy 2.x models/repositories, Alembic migrations, private `MediaStorageProvider`, notifications, optional Layer-3 LLM interface, and JSON structured logging.
- `app/workers/`: Bounded periodic workers replaceable by durable external job queues without changing domain logic.
