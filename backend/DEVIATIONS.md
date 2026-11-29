# Deviations from docs/CONTRACTS.md (backend)

Smallest changes, each with the reason. Nothing in the contract was left unimplemented.

**Schema additions (contract tables otherwise as specified)**
- `devices.last_seq`, `devices.live` (jsonb): duplicate-frame detection and the live status (`distance_cm`, `obstacle`, `drive_l`,
  `drive_r`, `driving`, last frame time). The contract says these live in an in-memory status; they are kept in a JSON column on
  the device row so they survive a restart. They are never written to `sensor_readings`.
- `devices.last_ip`, `devices.last_ip_at`: required by the drive-extras update (recorded on every authenticated device request).
- `otp_requests.consumed_at`: makes the setup token single-use. `otp_requests.user_id` is nullable so a reset request for a phone
  without an account is indistinguishable from a real one (it can never be completed; the admin sees it as "(no account)").
- `diagnoses.request` (jsonb): the exact payload sent to Agent B, so the background job needs no other input.
- `users.username` is NULL until a signup is completed (pending users have no username yet); uniqueness is on `lower(username)`.
- Schema upgrades are an idempotent list in `app/db/init.py` (`UPGRADES`), not Alembic (as decided).

**Interpretations where the contract is open**
- `GET /rover/status.last_values` is `{sensor: number}` for stored sensors with a reading in the last 5 minutes, plus
  `last_values_at` (ISO time of the newest). `distance_cm`/`obstacle` are `null` when the rover is offline; `driving` is `false`.
- `GET /home`: adds `any_data` (the "plus a flag"); `trend` = hourly weighted means over 24 h; note keys:
  `gas_high{sensor,value}`, `soil_dry{value}`, `humidity_high{value}`, `heat{value}`, `all_good`, `no_recent_data`, or `null` (no rover).
- `POST /api/telemetry` returns an extra `"duplicate":true` when the same `seq` repeats (still flat ints for the ESP32).
- `history` sent to agents = last 12 chat messages (6 turns), English texts (`content_en`, else the original).
- Only `ok`/`partial` agent answers are stored as assistant messages; `unavailable`/`error` are returned (HTTP 200, with
  `message_id: null`) but not persisted. The user's own message is always persisted.
- Population standard deviation in `agent_sensor_windows_v.std_value`.
- Coverage is computed only for 5-min buckets inside rover sessions (span = first frame .. last frame + 1 s); `expected` counts the
  seconds in that span where the sensor was eligible (on and past warm-up). A silent bucket inside a session is `offline`.
- Single rover per farm: app endpoints use the farm's oldest device.
- Daily chunks are built from local 00:05 for the previous day and rebuilt until local 02:00 (late data); sessions get a chunk after
  the 10-minute gap once all their windows are aggregated.
- The app creates the DB schema at startup when `GAIA_ENV != prod` (idempotent); in prod run `python -m scripts.init_db`.

**Environment**
- Tests need a real Postgres + pgvector (default: the dev cluster, database `gaia_test`, or `TEST_DATABASE_URL`). `pgserver` has no
  Python 3.14 build, so `scripts/dev_postgres.ps1` runs a throwaway cluster from the installed PostgreSQL binaries instead.
- Not verified here: the `llamacpp` embedding provider against a real llama-server (no llama.cpp or GGUF on this machine). It is
  covered by contract tests with a mock OpenAI-compatible server only.
