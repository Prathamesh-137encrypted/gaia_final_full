-- Defense-in-depth Row-Level Security (RLS) policies on the 5 agent-exposed base tables.
-- Fail closed for `gaia_agent_reader` unless `app.current_farm_id` matches `farm_id`.
-- Honest security boundary note: `app.current_farm_id` is a client-controlled transaction GUC on a
-- shared `gaia_agent_reader` DB role, so it is defense-in-depth rather than an independent isolation
-- boundary against a compromised Agentic Engine host.

ALTER TABLE sensor_readings ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS p_agent_reader_farm_isolation ON sensor_readings;
CREATE POLICY p_agent_reader_farm_isolation ON sensor_readings
  FOR ALL TO PUBLIC
  USING (current_user <> 'gaia_agent_reader' OR farm_id::text = NULLIF(current_setting('app.current_farm_id', true), ''))
  WITH CHECK (current_user <> 'gaia_agent_reader');

ALTER TABLE sensor_windows ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS p_agent_reader_farm_isolation ON sensor_windows;
CREATE POLICY p_agent_reader_farm_isolation ON sensor_windows
  FOR ALL TO PUBLIC
  USING (current_user <> 'gaia_agent_reader' OR farm_id::text = NULLIF(current_setting('app.current_farm_id', true), ''))
  WITH CHECK (current_user <> 'gaia_agent_reader');

ALTER TABLE sensor_coverage ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS p_agent_reader_farm_isolation ON sensor_coverage;
CREATE POLICY p_agent_reader_farm_isolation ON sensor_coverage
  FOR ALL TO PUBLIC
  USING (current_user <> 'gaia_agent_reader' OR farm_id::text = NULLIF(current_setting('app.current_farm_id', true), ''))
  WITH CHECK (current_user <> 'gaia_agent_reader');

ALTER TABLE rover_sessions ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS p_agent_reader_farm_isolation ON rover_sessions;
CREATE POLICY p_agent_reader_farm_isolation ON rover_sessions
  FOR ALL TO PUBLIC
  USING (current_user <> 'gaia_agent_reader' OR farm_id::text = NULLIF(current_setting('app.current_farm_id', true), ''))
  WITH CHECK (current_user <> 'gaia_agent_reader');

ALTER TABLE knowledge_chunks ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS p_agent_reader_farm_isolation ON knowledge_chunks;
CREATE POLICY p_agent_reader_farm_isolation ON knowledge_chunks
  FOR ALL TO PUBLIC
  USING (current_user <> 'gaia_agent_reader' OR farm_id::text = NULLIF(current_setting('app.current_farm_id', true), ''))
  WITH CHECK (current_user <> 'gaia_agent_reader');
