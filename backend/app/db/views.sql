-- Agent-facing views (docs/CONTRACTS.md section 3). Live views, NOT materialized. No PII. All carry farm_id.
-- Tenant defense-in-depth: when queried as `gaia_agent_reader`, fail closed unless `app.current_farm_id` is set.
-- Note: Views omit security_invoker=true so `gaia_agent_reader` retains SELECT on the views without needing
-- direct SELECT privileges on underlying base tables; view predicates inspect `current_user` cleanly.
-- std_value is the population standard deviation computed from sum_value / sum_sq / count.

CREATE OR REPLACE VIEW agent_raw_telemetry_v AS
SELECT farm_id, device_id, sensor, ts, value
FROM sensor_readings
WHERE (current_user <> 'gaia_agent_reader' OR farm_id::text = NULLIF(current_setting('app.current_farm_id', true), ''));

CREATE OR REPLACE VIEW agent_sensor_windows_v AS
SELECT farm_id, device_id, sensor, window_start, window_end, count, sum_value,
       sum_value / NULLIF(count, 0) AS mean_value,
       min_value, max_value,
       sqrt(greatest(sum_sq / NULLIF(count, 0) - power(sum_value / NULLIF(count, 0), 2), 0)) AS std_value,
       first_value, last_value, first_ts, last_ts, min_ts, max_ts
FROM sensor_windows
WHERE (current_user <> 'gaia_agent_reader' OR farm_id::text = NULLIF(current_setting('app.current_farm_id', true), ''));

CREATE OR REPLACE VIEW agent_sensor_coverage_v AS
SELECT farm_id, device_id, sensor, bucket_start, status, readings, expected
FROM sensor_coverage
WHERE (current_user <> 'gaia_agent_reader' OR farm_id::text = NULLIF(current_setting('app.current_farm_id', true), ''));

CREATE OR REPLACE VIEW agent_rover_sessions_v AS
SELECT farm_id, device_id, started_at, last_data_at, ended_at, status
FROM rover_sessions
WHERE (current_user <> 'gaia_agent_reader' OR farm_id::text = NULLIF(current_setting('app.current_farm_id', true), ''));

CREATE OR REPLACE VIEW agent_knowledge_chunks_v AS
SELECT id, farm_id, source_type, source_id, title, content, lang, embedding, embed_model,
       time_start, time_end, meta, created_at, tsv
FROM knowledge_chunks
WHERE (current_user <> 'gaia_agent_reader' OR farm_id::text = NULLIF(current_setting('app.current_farm_id', true), ''));
