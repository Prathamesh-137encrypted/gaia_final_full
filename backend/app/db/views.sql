-- Agent-facing views (docs/CONTRACTS.md section 3). Live views, NOT materialized. No PII. All carry farm_id.
-- std_value is the population standard deviation computed from sum_value / sum_sq / count.

CREATE OR REPLACE VIEW agent_raw_telemetry_v AS
SELECT farm_id, device_id, sensor, ts, value
FROM sensor_readings;

CREATE OR REPLACE VIEW agent_sensor_windows_v AS
SELECT farm_id, device_id, sensor, window_start, window_end, count, sum_value,
       sum_value / NULLIF(count, 0) AS mean_value,
       min_value, max_value,
       sqrt(greatest(sum_sq / NULLIF(count, 0) - power(sum_value / NULLIF(count, 0), 2), 0)) AS std_value,
       first_value, last_value, first_ts, last_ts, min_ts, max_ts
FROM sensor_windows;

CREATE OR REPLACE VIEW agent_sensor_coverage_v AS
SELECT farm_id, device_id, sensor, bucket_start, status, readings, expected
FROM sensor_coverage;

CREATE OR REPLACE VIEW agent_rover_sessions_v AS
SELECT farm_id, device_id, started_at, last_data_at, ended_at, status
FROM rover_sessions;

CREATE OR REPLACE VIEW agent_knowledge_chunks_v AS
SELECT id, farm_id, source_type, source_id, title, content, lang, embedding, embed_model,
       time_start, time_end, meta, created_at, tsv
FROM knowledge_chunks;
