# GAIA backend

FastAPI (:8000) + PostgreSQL/pgvector. It owns users, farms, the rover telemetry pipeline, the knowledge store, chat history,
the embedding model, the admin panel API and the gateway to the agents. Contract: [`../docs/CONTRACTS.md`](../docs/CONTRACTS.md).
Differences and interpretations: [`DEVIATIONS.md`](DEVIATIONS.md).

```
ESP32+Nano ──► /api/telemetry, /api/camera/*          Flutter ──► /api/v1/*
                    │                                              │
             filter · store · windows · coverage · sessions · chunks · embeddings (async)
                    │                                              │
        Postgres (backend = only writer) ◄── 5 read-only views ── agents machine (gaia_agent_reader)
                                       └── POST /internal/v1/embed ◄── agents (query embeddings)
```

## Quick start (Windows, PowerShell, Python 3.13)

```powershell
cd backend
py -3.13 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env                        # then edit: JWT_SECRET, ADMIN_*, AGENTS_SERVICE_KEY, AGENT_READER_PASSWORD, DATABASE_URL

.\scripts\dev_postgres.ps1 -Action start      # isolated dev cluster on 127.0.0.1:54329 (native Postgres or Docker pgvector/pg16)
.venv\Scripts\alembic upgrade head            # Alembic baseline schema (18 tables, views, RLS)
.venv\Scripts\python -m scripts.init_db       # ensures views + least-privilege NOBYPASSRLS gaia_agent_reader role
.venv\Scripts\python -m scripts.seed_dev      # optional: demo farmer + synthetic data (prints the device key)
.venv\Scripts\uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Docs: <http://localhost:8000/docs>. `GET /api/v1/health` needs no auth. With `SCHEDULER_ENABLED=true` a 60 s background loop
closes windows, writes coverage, closes sessions, builds chunks and embeds them.

To use your own PostgreSQL (with pgvector) set `DATABASE_URL=postgresql+psycopg://user:pass@host:5432/gaia` and run `init_db`.

### Rover without hardware
```powershell
.venv\Scripts\python -m scripts.rover_simulator --device-key <KEY> --scenario normal   # normal | gas | dry
```
It posts the exact Nano JSON, polls `/api/camera/command`, uploads previews/captures and obeys the switch state the backend returns.

## Admin and OTP (SMS) flow

1. Farmer submits name + phone + language (`POST /auth/signup-request`) → request is `pending`; the app polls
   `GET /auth/signup-request/{id}`.
2. Admin screen (in the Flutter app; credentials from `.env`, checked here): `POST /admin/login` → token; `GET /admin/requests?status=pending`.
3. **Send OTP**: `POST /admin/requests/{id}/send-otp` generates a NEW 6-digit OTP (resend = call again), stores only its HMAC,
   sets the status `sent` and returns `{otp, message, phone, expires_at}`. `message` is the static template
   `GAIA: Your verification code is 123456. Valid for 10 minutes. Do not share it.`
4. The admin app opens the phone's SMS app pre-filled: `sms:<phone>?body=<url-encoded message>` (Android, `url_launcher`); the admin taps Send.
5. Farmer enters the OTP (`POST /auth/verify-otp`, 5 attempts, 10 min TTL) → `setup_token` → `POST /auth/complete {username, password}` →
   tokens. The farm is created on activation. Password reset uses the same flow (`/auth/reset-request`) and answers identically
   whether or not the phone has an account.
6. Login: `POST /auth/login {identifier, password}` where identifier is the username (case-insensitive, starts with a letter) or the phone.

Admin: `GET /admin/overview` (active users, pending requests, rovers online), `GET /admin/users`, `POST /admin/users/{id}/disable`,
`POST /admin/requests/{id}/reject`, `POST /admin/devices {user_id, name}` → `{device_id, device_key, control_key}`
(the device key is shown once and stored hashed; `control_key` = first 24 hex of HMAC-SHA256(JWT_SECRET, "control:"+device_id), derived).
Generate an argon2 hash for `ADMIN_PASSWORD_HASH`: `python -c "from argon2 import PasswordHasher as P; print(P().hash('pw'))"`.

## Rover contract (`/api/...`, header `X-Device-Key`)

- `POST /api/telemetry` — the Nano's JSON; unknown keys are ignored; response `{"ok":true,"stored":4,"mq5":0,"mq6":1,"soil":0}` = desired switches.
  Stored only when valid: DHT always; MQ5/MQ6 when the Nano reports the MOSFET on **and** warm-up (`MQ_WARMUP_SECONDS`) has passed;
  soil only while the app's "probe in soil" toggle is on (raw ADC and calibrated %); `distance_cm`, `obstacle`, `drive_l`, `drive_r` are
  live status only. The device LAN IP is recorded on every request (`devices.last_ip`).
- `POST /api/camera/low`, `GET /api/camera/command`, `POST /api/camera/high?request_id=N`.
- Driving never goes through the backend: `GET /api/v1/rover/status` returns
  `control:{url:"http://<ip>:82", key}` (owner only, `null` if the device was not seen for 2 minutes) for the phone to talk to the ESP32 directly.

## Data model in one picture

`sensor_readings` (raw, 30 days) → `sensor_windows` (5 min: count, sum, sum_sq, min, max, first, last; merges exactly by count/sum) →
`sensor_coverage` (recorded / off / no_reading / offline / unknown, with readings vs expected seconds) → sessions (10 min silence closes
one) → chunks: `sensor_session`, `sensor_window` (30 min, long sessions), `sensor_daily` (local 00:05), `sensor_event` (gas high/spike,
very humid, heat, dry soil), `diagnosis`, `farm_note`. Chunk text is English, built from templates, hashed (`content_hash`) and
embedded asynchronously (retry with backoff; SQL and keyword search work without embeddings).

## Agents machine: read-only database access

The agents read through five live views only (`agent_raw_telemetry_v`, `agent_sensor_windows_v`, `agent_sensor_coverage_v`,
`agent_rover_sessions_v`, `agent_knowledge_chunks_v`) as role `gaia_agent_reader` (SELECT on those views, nothing else; 5 s statement
timeout; read-only transactions; 5 connections). Provision with `init_db` (set `AGENT_READER_PASSWORD`, required in prod). To allow the other machine:

1. `postgresql.conf`: `listen_addresses = '*'`
2. `pg_hba.conf`: `host  gaia  gaia_agent_reader  <agents-ip>/32  scram-sha-256` (reload)
3. Windows Firewall: allow inbound TCP 5432 from `<agents-ip>` only.
4. Agents `.env`: `GAIA_FARM_DATABASE_URL=postgresql+psycopg://gaia_agent_reader:<password>@<backend-ip>:5432/gaia`

Window means are always `SUM(sum_value)/SUM(count)`. The five agent views and underlying table RLS policies also enforce fail-closed `farm_id::text = NULLIF(current_setting('app.current_farm_id', true), '')` when queried as `gaia_agent_reader` (`NOBYPASSRLS`). Because all agent queries share one `gaia_agent_reader` DB role and rely on the Agentic Engine setting the transaction-scoped GUC, this is defense-in-depth rather than an independent isolation boundary against a compromised Engine host. Require TLS (`sslmode=verify-full` / VPN) and rotate `AGENT_READER_PASSWORD` in multi-machine deployments.

## Embedding model (hosted with the backend)

`scripts\start_embedding.ps1 -Model <gguf> -LlamaServer <llama-server.exe>` (EmbeddingGemma-300M GGUF from `ggml-org/embeddinggemma-300M-GGUF`;
nothing is downloaded for you) → `EMBEDDING_BASE_URL=http://127.0.0.1:11436/v1`. The backend exposes `POST /internal/v1/embed
{texts, kind: query|document}` and `GET /internal/v1/embed/health` (service key). Prefixes are applied here, vectors are L2-normalised and
must be 768-d. Embeddings never fall back to another model; `EMBEDDING_PROVIDER=fake` is refused when `GAIA_ENV=prod`.

## Tests

```powershell
.\scripts\dev_postgres.ps1 -Action start
.venv\Scripts\python -m pytest -q          # real Postgres (gaia_test), fake agents server; TEST_DATABASE_URL overrides
```
Covers auth/admin flows, ingestion filters (the worked example: soil off, MQ warm-up, NaN, duplicate seq, unknown keys), window maths
(400 readings → weighted mean 65.8, not 67.2), coverage statuses, sessions, chunk templates, view column contracts, reader-role
permissions, embedding providers/worker, rover/camera/drive-control endpoints, chat gateway + SSE, diagnoses, notes, home, series, capabilities.

## Conventions the Flutter app relies on

- Times are ISO UTC (`…Z`). `GET /home` note keys: `gas_high`, `soil_dry`, `humidity_high`, `heat`, `all_good`, `no_recent_data`.
- Band keys: temperature `cold|cool|comfortable|hot|very_hot`; humidity `very_dry_air|moderate|humid|very_humid`;
  soil `dry|adequate|moist|saturated`; gas `baseline|elevated|high`; tones `ok|warn|bad|info`.
- Agent responses are passed through (plus `session_id`, `message_id`). When the agents are unreachable the response is
  `status:"unavailable"` with `reason` (`agents_unreachable`, `agent_timeout`, `invalid_agent_response`, `agent_http_<n>`, …) and an empty display.

## Production notes

Set `GAIA_ENV=prod`, a long random `JWT_SECRET`, `ADMIN_PASSWORD_HASH`, `AGENT_READER_PASSWORD`, a real `AGENTS_SERVICE_KEY`; run `init_db`
yourself; terminate TLS in front of the app (the admin password and OTPs otherwise cross the LAN in clear text); restrict `/api/v1/admin/*`
to the LAN if possible. Rate limits and the admin lockout are in-memory (single process).
