-- Read-only role for the agents machine (docs/CONTRACTS.md section 3).
-- scripts/init_db.py replaces {{READER_PASSWORD}} with a safely quoted literal and runs this file.
-- To run it by hand with psql, replace {{READER_PASSWORD}} with a quoted password first.

DO $do$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'gaia_agent_reader') THEN
    CREATE ROLE gaia_agent_reader LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;
  END IF;
END
$do$;

ALTER ROLE gaia_agent_reader WITH LOGIN PASSWORD {{READER_PASSWORD}} CONNECTION LIMIT 5 NOBYPASSRLS;
ALTER ROLE gaia_agent_reader SET statement_timeout = '5s';
ALTER ROLE gaia_agent_reader SET default_transaction_read_only = on;
ALTER ROLE gaia_agent_reader SET idle_in_transaction_session_timeout = '10s';

-- Start from nothing, then grant SELECT on the five views only. No access to base tables.
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM gaia_agent_reader;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM gaia_agent_reader;
REVOKE CREATE ON SCHEMA public FROM gaia_agent_reader;
GRANT USAGE ON SCHEMA public TO gaia_agent_reader;

GRANT SELECT ON agent_raw_telemetry_v,
                agent_sensor_windows_v,
                agent_sensor_coverage_v,
                agent_rover_sessions_v,
                agent_knowledge_chunks_v
  TO gaia_agent_reader;
