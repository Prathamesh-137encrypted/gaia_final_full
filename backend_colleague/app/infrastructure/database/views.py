"""Read-only PostgreSQL view definitions and RLS policy SQL for Agentic Engine integration.

The four views decouple the Agentic Engine (`PostgresFarmDataProvider` in P:\\gaia) from
internal Backend table layout while projecting exact canonical columns and enforcing
session-scoped farm/plot filtering.
"""

from __future__ import annotations

AGENT_RAW_TELEMETRY_VIEW_SQL = """
CREATE OR REPLACE VIEW agent_raw_telemetry_v AS
SELECT
    sr.id,
    sr.farm_id,
    sr.plot_id,
    sr.device_id,
    sr.mission_id,
    sr.sensor_name,
    sr.recorded_at,
    sr.received_at,
    sr.value,
    sr.unit,
    sr.quality_status,
    sr.calibration_version,
    sr.metadata AS calibration_metadata
FROM sensor_readings sr
WHERE
    (
        current_user <> 'gaia_agent_reader'
        OR sr.farm_id = NULLIF(current_setting('app.current_farm_id', true), '')
    )
    AND (
        NULLIF(current_setting('app.current_plot_id', true), '') IS NULL
        OR sr.plot_id = NULLIF(current_setting('app.current_plot_id', true), '')
    );
"""

AGENT_SENSOR_WINDOWS_VIEW_SQL = """
CREATE OR REPLACE VIEW agent_sensor_windows_v AS
SELECT
    sw.id,
    sw.farm_id,
    sw.plot_id,
    sw.device_id,
    sw.sensor_name,
    sw.window_start,
    sw.window_end,
    sw.count,
    sw.min_value,
    sw.max_value,
    sw.avg_value,
    sw.std_value,
    sw.first_value,
    sw.last_value,
    sw.min_ts,
    sw.max_ts,
    sw.unit,
    sw.quality_status,
    sw.coverage_metadata
FROM sensor_windows sw
WHERE
    (
        current_user <> 'gaia_agent_reader'
        OR sw.farm_id = NULLIF(current_setting('app.current_farm_id', true), '')
    )
    AND (
        NULLIF(current_setting('app.current_plot_id', true), '') IS NULL
        OR sw.plot_id = NULLIF(current_setting('app.current_plot_id', true), '')
    );
"""

AGENT_SENSOR_COVERAGE_VIEW_SQL = """
CREATE OR REPLACE VIEW agent_sensor_coverage_v AS
SELECT
    sc.farm_id,
    sc.plot_id,
    sc.device_id,
    sc.sensor_name,
    sc.status,
    sc.raw_status,
    sc.last_seen_at,
    sc.completeness_pct,
    sc.missing_count,
    sc.disabled,
    sc.disabled_count,
    sc.offline_windows,
    sc.window_time
FROM sensor_coverage_records sc
WHERE
    (
        current_user <> 'gaia_agent_reader'
        OR sc.farm_id = NULLIF(current_setting('app.current_farm_id', true), '')
    )
    AND (
        NULLIF(current_setting('app.current_plot_id', true), '') IS NULL
        OR sc.plot_id = NULLIF(current_setting('app.current_plot_id', true), '')
    );
"""

AGENT_KNOWLEDGE_CHUNKS_VIEW_SQL = """
CREATE OR REPLACE VIEW agent_knowledge_chunks_v AS
SELECT
    kc.id,
    kc.farm_id,
    kc.plot_id,
    kc.source_type,
    kc.source_id,
    kc.title,
    kc.content,
    kc.embedding,
    kc.embedding_model,
    kc.embedding_version,
    kc.time_start,
    kc.time_end,
    kc.metadata,
    kc.language,
    kc.embedding_dimensions
FROM knowledge_chunks kc
WHERE
    (
        current_user <> 'gaia_agent_reader'
        OR kc.farm_id = NULLIF(current_setting('app.current_farm_id', true), '')
    )
    AND (
        NULLIF(current_setting('app.current_plot_id', true), '') IS NULL
        OR kc.plot_id = NULLIF(current_setting('app.current_plot_id', true), '')
    );
"""

ALL_AGENT_VIEW_STATEMENTS = (
    AGENT_RAW_TELEMETRY_VIEW_SQL,
    AGENT_SENSOR_WINDOWS_VIEW_SQL,
    AGENT_SENSOR_COVERAGE_VIEW_SQL,
    AGENT_KNOWLEDGE_CHUNKS_VIEW_SQL,
)

DROP_AGENT_VIEWS_SQL = """
DROP VIEW IF EXISTS agent_knowledge_chunks_v;
DROP VIEW IF EXISTS agent_sensor_coverage_v;
DROP VIEW IF EXISTS agent_sensor_windows_v;
DROP VIEW IF EXISTS agent_raw_telemetry_v;
"""

TENANT_RLS_POLICIES_SQL = """
ALTER TABLE sensor_readings ENABLE ROW LEVEL SECURITY;
ALTER TABLE sensor_windows ENABLE ROW LEVEL SECURITY;
ALTER TABLE sensor_coverage_records ENABLE ROW LEVEL SECURITY;
ALTER TABLE knowledge_chunks ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS gaia_tenant_isolation_sensor_readings ON sensor_readings;
CREATE POLICY gaia_tenant_isolation_sensor_readings ON sensor_readings
    FOR SELECT
    USING (
        current_user <> 'gaia_agent_reader'
        OR (
            farm_id = NULLIF(current_setting('app.current_farm_id', true), '')
            AND (
                NULLIF(current_setting('app.current_plot_id', true), '') IS NULL
                OR plot_id = NULLIF(current_setting('app.current_plot_id', true), '')
            )
        )
    );

DROP POLICY IF EXISTS gaia_tenant_isolation_sensor_windows ON sensor_windows;
CREATE POLICY gaia_tenant_isolation_sensor_windows ON sensor_windows
    FOR SELECT
    USING (
        current_user <> 'gaia_agent_reader'
        OR (
            farm_id = NULLIF(current_setting('app.current_farm_id', true), '')
            AND (
                NULLIF(current_setting('app.current_plot_id', true), '') IS NULL
                OR plot_id = NULLIF(current_setting('app.current_plot_id', true), '')
            )
        )
    );

DROP POLICY IF EXISTS gaia_tenant_isolation_sensor_coverage ON sensor_coverage_records;
CREATE POLICY gaia_tenant_isolation_sensor_coverage ON sensor_coverage_records
    FOR SELECT
    USING (
        current_user <> 'gaia_agent_reader'
        OR (
            farm_id = NULLIF(current_setting('app.current_farm_id', true), '')
            AND (
                NULLIF(current_setting('app.current_plot_id', true), '') IS NULL
                OR plot_id = NULLIF(current_setting('app.current_plot_id', true), '')
            )
        )
    );

DROP POLICY IF EXISTS gaia_tenant_isolation_knowledge_chunks ON knowledge_chunks;
CREATE POLICY gaia_tenant_isolation_knowledge_chunks ON knowledge_chunks
    FOR SELECT
    USING (
        current_user <> 'gaia_agent_reader'
        OR (
            farm_id = NULLIF(current_setting('app.current_farm_id', true), '')
            AND (
                NULLIF(current_setting('app.current_plot_id', true), '') IS NULL
                OR plot_id = NULLIF(current_setting('app.current_plot_id', true), '')
            )
        )
    );
"""
