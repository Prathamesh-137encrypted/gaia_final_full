-- Fixture schema mirroring docs/CONTRACTS.md section 3 (only what the agent views need).
-- The real schema is owned by the backend; this exists so agents can be tested against a real Postgres.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE sensor_readings (
    id          bigserial PRIMARY KEY,
    farm_id     uuid NOT NULL,
    device_id   text NOT NULL,
    sensor      text NOT NULL,
    ts          timestamptz NOT NULL,
    value       double precision NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (device_id, sensor, ts)
);
CREATE INDEX ix_sr_farm_sensor_ts ON sensor_readings (farm_id, sensor, ts);

CREATE TABLE sensor_windows (
    farm_id      uuid NOT NULL,
    device_id    text NOT NULL,
    sensor       text NOT NULL,
    window_start timestamptz NOT NULL,
    window_end   timestamptz NOT NULL,
    count        bigint NOT NULL,
    sum_value    double precision NOT NULL,
    sum_sq       double precision NOT NULL,
    min_value    double precision NOT NULL,
    max_value    double precision NOT NULL,
    first_value  double precision NOT NULL,
    last_value   double precision NOT NULL,
    first_ts     timestamptz NOT NULL,
    last_ts      timestamptz NOT NULL,
    min_ts       timestamptz NOT NULL,
    max_ts       timestamptz NOT NULL,
    updated_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (device_id, sensor, window_start)
);

CREATE TABLE sensor_coverage (
    farm_id      uuid NOT NULL,
    device_id    text NOT NULL,
    sensor       text NOT NULL,
    bucket_start timestamptz NOT NULL,
    status       text NOT NULL,
    readings     integer NOT NULL DEFAULT 0,
    expected     integer NOT NULL DEFAULT 0,
    updated_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (device_id, sensor, bucket_start)
);

CREATE TABLE rover_sessions (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    farm_id      uuid NOT NULL,
    device_id    text NOT NULL,
    started_at   timestamptz NOT NULL,
    last_data_at timestamptz,
    ended_at     timestamptz,
    status       text NOT NULL,
    summary      jsonb NOT NULL DEFAULT '{}',
    chunk_id     uuid
);

CREATE TABLE knowledge_chunks (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    farm_id        uuid NOT NULL,
    source_type    text NOT NULL,
    source_id      text NOT NULL,
    chunk_index    integer NOT NULL DEFAULT 0,
    title          text NOT NULL,
    content        text NOT NULL,
    content_original text,
    lang           text NOT NULL DEFAULT 'en',
    embedding      vector(768),
    embed_model    text NOT NULL DEFAULT 'test-embed',
    embed_status   text NOT NULL DEFAULT 'done',
    time_start     timestamptz,
    time_end       timestamptz,
    meta           jsonb NOT NULL DEFAULT '{}',
    content_hash   text NOT NULL DEFAULT '',
    tsv            tsvector GENERATED ALWAYS AS (to_tsvector('english', coalesce(title, '') || ' ' || content)) STORED,
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_kc_tsv ON knowledge_chunks USING gin (tsv);

-- A table that agents must never be able to read (stands in for users/otp tables).
CREATE TABLE users (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), name text, phone text, password_hash text);
INSERT INTO users (name, phone, password_hash) VALUES ('Secret Farmer', '+919999999999', 'x');

-- ---- the five approved views (live, not materialized, no PII, tenant-scoped when reader role is used) --
CREATE VIEW agent_raw_telemetry_v AS
    SELECT farm_id, device_id, sensor, ts, value FROM sensor_readings
    WHERE (current_user NOT IN ('gaia_agent_reader', 'gaia_agents_test_reader')
           OR farm_id::text = NULLIF(current_setting('app.current_farm_id', true), ''));

CREATE VIEW agent_sensor_windows_v AS
    SELECT farm_id, device_id, sensor, window_start, window_end, count, sum_value,
           sum_value / NULLIF(count, 0) AS mean_value, min_value, max_value,
           sqrt(greatest(sum_sq / NULLIF(count, 0) - power(sum_value / NULLIF(count, 0), 2), 0)) AS std_value,
           first_value, last_value, first_ts, last_ts, min_ts, max_ts
    FROM sensor_windows
    WHERE (current_user NOT IN ('gaia_agent_reader', 'gaia_agents_test_reader')
           OR farm_id::text = NULLIF(current_setting('app.current_farm_id', true), ''));

CREATE VIEW agent_sensor_coverage_v AS
    SELECT farm_id, device_id, sensor, bucket_start, status, readings, expected FROM sensor_coverage
    WHERE (current_user NOT IN ('gaia_agent_reader', 'gaia_agents_test_reader')
           OR farm_id::text = NULLIF(current_setting('app.current_farm_id', true), ''));

CREATE VIEW agent_rover_sessions_v AS
    SELECT farm_id, device_id, started_at, last_data_at, ended_at, status FROM rover_sessions
    WHERE (current_user NOT IN ('gaia_agent_reader', 'gaia_agents_test_reader')
           OR farm_id::text = NULLIF(current_setting('app.current_farm_id', true), ''));

CREATE VIEW agent_knowledge_chunks_v AS
    SELECT id, farm_id, source_type, source_id, title, content, lang, embedding, embed_model, time_start, time_end,
           meta, created_at, tsv
    FROM knowledge_chunks
    WHERE (current_user NOT IN ('gaia_agent_reader', 'gaia_agents_test_reader')
           OR farm_id::text = NULLIF(current_setting('app.current_farm_id', true), ''));

-- ---- read-only role -----------------------------------------------------------------------------------
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'gaia_agents_test_reader') THEN
        CREATE ROLE gaia_agents_test_reader LOGIN PASSWORD 'readerpw' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;
    END IF;
END $$;
ALTER ROLE gaia_agents_test_reader SET statement_timeout = '5s';
ALTER ROLE gaia_agents_test_reader SET default_transaction_read_only = on;
ALTER ROLE gaia_agents_test_reader CONNECTION LIMIT 5;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM gaia_agents_test_reader;
GRANT USAGE ON SCHEMA public TO gaia_agents_test_reader;
GRANT SELECT ON agent_raw_telemetry_v, agent_sensor_windows_v, agent_sensor_coverage_v, agent_rover_sessions_v,
                agent_knowledge_chunks_v TO gaia_agents_test_reader;
