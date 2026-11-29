# Measured results (everything here was actually executed; re-runnable)

Date of runs: 29 November 2026, Windows 11, Python 3.14, PostgreSQL 18 with pgvector 0.8.6 (throwaway dev cluster on port 54329).

## Automated test suites
| Component | Command | Result |
|---|---|---|
| Backend | `cd backend; .venv\Scripts\python -m pytest -q` | **125 passed** in 116 s (real PostgreSQL test database, fake agents server) — re-run after the scheduler-default fix |
| Agents | `cd agents; .venv\Scripts\python -m pytest -q` | **255 passed** in ~100 s (real-Postgres tests of the views and a read-only role; stubbed LLM/HTTP) — run by the builder |
| Frontend | `flutter analyze` / `flutter test` | **no issues / 137 tests passed** (127 from the builder + 10 added after the integration review below) |

## Integration check 1: agents' real provider vs the backend's real views (`docs/integration_checks/integration_views.py`)
Read-only role `gaia_agent_reader`; backend-seeded SYNTHETIC data (5,559 readings, 189 windows, 19 chunks, 7 sessions). Ground truth recomputed from `sensor_readings` as superuser.
**18/18 checks passed**: all five views readable; humidity n=1357 mean 68.4380 min 55 max 89; temperature n=1357 mean 26.8127; soil_moisture n=542 mean 42.2043;
mq6 n=1257 mean 206.3373 — agents' statistics equal the raw ground truth exactly (basis `mixed` = closed windows + raw edges, or `windows_weighted`);
latest value, series (7 points), coverage (204 buckets: recorded / off / no_reading), 7 sessions, lexical search over chunks, vector search through the view
(a chunk's own 768-d embedding ranks first, cosine 1.0000); the reader is refused on base tables (`permission denied`) and on writes.

## Integration check 2: real HTTP servers, app-style client -> backend :8000 -> agents :8010 (`docs/integration_checks/integration_http.py`)
No LLM and no translation provider on this machine (honestly reported). **28 checks, all printed PASS, none failed**:
agents `/health` open; `/capabilities` 401 without key, with key `farm_db.connected=true`, `telemetry_sql=true`, local LLM `available=false`, translation `available=false`;
backend login (username + password), generic 401 on bad credentials, `/me`, `/home` (5 tiles), `/sensors/humidity/series` (stats count 1329, mean 68.463), `/rover/status` (`control` block present, null while offline),
merged `/capabilities` (status `degraded`), `/internal/v1/embed` 401 without key and a 768-d vector with key,
**chat through backend -> agents returned `status=unavailable`, `reason=text_llm_unavailable` with no observations and no invented numbers**,
admin login (wrong password 401), admin overview, farmer token refused on admin API, and the full sign-up flow: request -> admin Send OTP (static message) -> wrong OTP rejected (400) -> correct OTP -> setup token ->
complete (language kept) -> login by phone and by username.
(The script's final summary line crashed on a summing bug in the script itself, fixed afterwards; all 28 individual lines printed PASS.)

## Defect found by integration and fixed
`SCHEDULER_ENABLED` defaulted to false in code (true only in `.env.example`), so a backend started without `.env` never closed windows or built chunks. Default changed to true; the 125 backend tests (which set it to false explicitly) still pass.

## Defects found by integration review and fixed (frontend <-> backend; the app had only ever been tested against fakes)
1. **Home note keys.** The backend emits `gas_high` and `no_recent_data`; the app only mapped `gas_elevated` / `rover_idle`, so a gas alert (and the no-recent-data note) on the Home screen would have been silently hidden.
   Fixed in `frontend/lib/core/l10n_ext.dart`; new test `frontend/test/home_note_keys_test.dart` (every backend key renders in all 5 languages).
2. **System-status chips.** The backend returns `{status, backend:{...}, agents:{reachable, capabilities:{...}}}` but the app read `llm` / `farm_db` at the top level, so the chips were always empty.
   Fixed in `frontend/lib/features/home/home_page.dart` (`capabilityChips`); new test `frontend/test/capability_chips_test.dart`.
3. Checked and consistent: every endpoint path the app calls exists on the backend (36 paths); login/me/home/series/coverage/rover-status/admin-list/chat-session response keys match the app's parsers.

## Code size (lines, `wc -l`)
Backend `app` 3,824 Python; backend `scripts` 375; backend tests 2,169. Agents package 5,294; agents tests 2,626. Flutter `lib` 15,313 Dart in 54 files (including generated localisation files); Flutter tests 2,491.
Test counts per file (collected by pytest): backend admin 9, auth 13, chat 9, coverage_events 11, diagnoses 11, embeddings 12, ingestion 14, notes_home_system 14, rover_api 12, scenario 18, simulator 2;
agents agent_a 19, agent_b 18, api 26, config 6, display 32, llm_providers 14, planner_guardrails 19, provider_db 24, router 15, timeutil 18, tools 42, translate 22.

## NOT verified (and why)
Live llama-server/Qwen3-VL tool calling and vision; Gemini; Azure/Google/Bhashini translation; DuckDuckGo/Open-Meteo/Overpass over the network; the `llamacpp` embedding provider against a real server;
APK build, SMS launch, haptics, camera and secure storage on a phone; firmware compile and every drive/obstacle behaviour on the rover; native-speaker review of hi/mr/ta/kn text;
LaTeX compilation of this report/poster (no TeX engine could be run here; checked with `deliverables/tools/latex_lint.py` only).
