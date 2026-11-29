# Database Schema, Read-Only Views & Multilingual Retrieval

## 0. Verified Runtime & Docker Environment

- **Docker Compose Service**: `postgres` (`container_name: gaia-backend-postgres`) in [docker-compose.yml](../docker-compose.yml)
- **Image Tag**: `pgvector/pgvector:pg16`
- **Database / Schema**: `gaia_backend` / `public`
- **Persistent Volume**: `gaia_backend_gaia_pgdata` (`/var/lib/postgresql/data`)
- **Port Binding**: `127.0.0.1:${POSTGRES_PORT:-5432}:5432` (defaults to `5432`; set `POSTGRES_PORT=5434` in gitignored `.env` if host port `5432` is already occupied)
- **Verified PostgreSQL Version**: `PostgreSQL 16.15` (Debian `16.15-1.pgdg12+2`, x86_64)
- **Verified Extensions**: `vector` (`0.8.6`), `pg_trgm` (`1.6`), `plpgsql`
- **Schema Totals (`alembic upgrade head`)**: `24` tables (`alembic_version` + `23` application/assistant tables), `4` read-only views, `71` indexes in `public` (including `ix_knowledge_fts_simple`, `ix_knowledge_fts_english`, `ix_knowledge_content_trgm`), `61` foreign keys

## 1. Tables Owned by GAIA Backend

Managed exclusively by Alembic ([0001_initial_schema.py](../app/infrastructure/database/migrations/versions/0001_initial_schema.py), [0002_sensor_collection_events.py](../app/infrastructure/database/migrations/versions/0002_sensor_collection_events.py), and [0003_agent_a_conversations_and_views.py](../app/infrastructure/database/migrations/versions/0003_agent_a_conversations_and_views.py) revision `0003_agent_a_conversations`):

- **Multi-Farm Domain**: `users`, `farms`, `farm_memberships` (`uq_farm_membership_user_farm`), `plots`, `devices` (includes `collection_control_enabled_at` activation boundary for pre-feature legacy compatibility), `rover_missions`.
- **IoT Telemetry & Processing**: `telemetry_batches`, `sensor_readings`, `sensor_state_events` (stores `previous_state`, `event_source`, `sequence_no` and effective `recorded_at` timestamps for software collection auditing), `rover_heartbeats`, `dirty_windows`, `sensor_windows`, `sensor_daily`, `sensor_coverage_records`.
- **Knowledge & Embeddings**: `knowledge_chunks` (pgvector `embedding`), `farm_documents`, `embedding_jobs`.
- **Media, Diagnoses & Assistant History**: `media_assets`, `diagnoses`, `agent_jobs`, `notifications`, `assistant_sessions`, `assistant_messages`.

### Embedding Column Dimension Policy

When `GAIA_EMBEDDING_DIMENSIONS` is unset during `alembic upgrade head`, `knowledge_chunks.embedding` is provisioned as unfixed `vector` (valid in pgvector) and HNSW index creation is deferred until the final embedding dimension is chosen and applied via migration.

## 2. Four Read-Only Agentic Engine Views

Created by Alembic (`app/infrastructure/database/views.py`):

1. `agent_raw_telemetry_v` — `id`, `farm_id`, `plot_id`, `device_id`, `mission_id`, `sensor_name`, `recorded_at`, `received_at`, `value`, `unit`, `quality_status`, `calibration_version`, `calibration_metadata`
2. `agent_sensor_windows_v` — `id`, `farm_id`, `plot_id`, `device_id`, `sensor_name`, `window_start`, `window_end`, `count`, `min_value`, `max_value`, `avg_value`, `std_value`, `first_value`, `last_value`, `min_ts`, `max_ts`, `unit`, `quality_status`, `coverage_metadata`
3. `agent_sensor_coverage_v` — `farm_id`, `plot_id`, `device_id`, `sensor_name`, `status` (`ok`/`offline`/`disabled`/`no_reading`/`invalid`/`unknown`), `raw_status`, `last_seen_at`, `completeness_pct`, `missing_count`, `disabled`, `disabled_count`, `offline_windows`, `window_time`
4. `agent_knowledge_chunks_v` — `id`, `farm_id`, `plot_id`, `source_type`, `source_id`, `title`, `content`, `language`, `embedding`, `embedding_model`, `embedding_version`, `embedding_dimensions`, `time_start`, `time_end`, `metadata`

## 3. View Ownership, Row-Level Security & Trust Boundary Caveat

- `scripts/provision_agent_reader.sql` creates `gaia_agent_reader` (`NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS`, `CONNECTION LIMIT 16`, `default_transaction_read_only = on`, `statement_timeout = 5000ms`) with `SELECT` granted **only** on the four `agent_*_v` views (`REVOKE ALL` on `public` tables/sequences/functions and `CREATE` revoked from `PUBLIC`).
- **Owner-Based View Permissions**: All four `agent_*_v` views are owned by `gaia_backend` with `reloptions = NULL` (ordinary owner-based permissions rather than `security_invoker`). Therefore `gaia_agent_reader` can `SELECT` from the four views without receiving direct privileges on underlying base tables (`sensor_readings`, `users`, etc. reject `gaia_agent_reader` with `InsufficientPrivilege`).
- Inside each view's `WHERE` clause (`current_user <> 'gaia_agent_reader' OR farm_id = NULLIF(current_setting('app.current_farm_id', true), '')`) and defense-in-depth base-table RLS policies, `current_user` evaluates as `'gaia_agent_reader'` per-transaction, returning `0` rows unless `app.current_farm_id` is explicitly set.
- **Security Caveat**: A custom PostgreSQL session variable (`app.current_farm_id`, `app.current_plot_id`) set via `set_config` is **not** an independent cryptographic authorization mechanism. Any caller possessing `gaia_agent_reader` credentials could call `set_config`. Keep `gaia_agent_reader` credentials restricted to the private Backend ↔ Engine boundary over TLS and never expose them to mobile/browser clients.

## 4. Multilingual Retrieval Evaluation (`en`, `mr`, `hi`, `ta`, `kn`)

- **English (`en`)**: Full PostgreSQL `english` snowball stemmer GIN index + `simple` GIN index + `pg_trgm` + pgvector.
- **Marathi (`mr`), Hindi (`hi`), Tamil (`ta`), Kannada (`kn`)**: PostgreSQL does **not** ship native snowball stemmers for Indic languages. `HybridSearchService` and the PostgreSQL schema explicitly use `simple` Unicode whitespace tokenization + `pg_trgm` trigram similarity (`gin_trgm_ops`) alongside pgvector semantic search, and disclose `stemmer_available: false` in search metadata rather than pretending English-only FTS works for Indic scripts.
