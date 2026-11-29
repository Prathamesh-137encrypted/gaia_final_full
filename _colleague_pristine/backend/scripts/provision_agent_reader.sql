-- ============================================================================
-- GAIA Backend -> Agentic Engine Restricted Read-Only PostgreSQL Provisioning
-- ============================================================================
-- Run as a PostgreSQL database administrator (e.g., postgres superuser) AFTER
-- Alembic migrations (`alembic upgrade head`) have created tables and views.
-- NEVER execute this script from the ordinary Backend runtime application.
--
-- Replace '<CHANGE_ME_STRONG_READONLY_PASSWORD>' before execution.
-- ============================================================================

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'gaia_agent_reader') THEN
        CREATE ROLE gaia_agent_reader
            LOGIN
            PASSWORD '<CHANGE_ME_STRONG_READONLY_PASSWORD>'
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOINHERIT
            NOBYPASSRLS
            CONNECTION LIMIT 16;
    END IF;
END
$$;

-- Revoke default schema/table access to guarantee least-privilege isolation
REVOKE ALL ON SCHEMA public FROM gaia_agent_reader;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM gaia_agent_reader;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM gaia_agent_reader;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM gaia_agent_reader;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;

-- Allow schema lookup and SELECT ONLY on the four approved Agentic Engine views
GRANT USAGE ON SCHEMA public TO gaia_agent_reader;

GRANT SELECT ON agent_raw_telemetry_v TO gaia_agent_reader;
GRANT SELECT ON agent_sensor_windows_v TO gaia_agent_reader;
GRANT SELECT ON agent_sensor_coverage_v TO gaia_agent_reader;
GRANT SELECT ON agent_knowledge_chunks_v TO gaia_agent_reader;

-- Defense-in-depth default read-only transaction posture for this role
ALTER ROLE gaia_agent_reader SET default_transaction_read_only = on;
ALTER ROLE gaia_agent_reader SET statement_timeout = '5000ms';

-- ============================================================================
-- IMPORTANT SECURITY BOUNDARY CAVEAT:
-- The four views and RLS policies filter by current_setting('app.current_farm_id', true)
-- and current_setting('app.current_plot_id', true) set per-transaction by
-- PostgresFarmDataProvider in the Agentic Engine. Because any SQL client holding
-- the gaia_agent_reader credentials can invoke set_config('app.current_farm_id', ...),
-- a custom GUC session variable is NOT an independent cryptographic tenant boundary.
-- Keep gaia_agent_reader credentials private to the internal Agentic Engine over TLS,
-- and never expose PostgreSQL or gaia_agent_reader directly to mobile or web clients.
-- ============================================================================
