# GAIA — shared contracts (authoritative)

Three independent components inside one unified workspace: `agents/`, `backend/`, `frontend/` (+ `firmware/`, `docs/`). See also [`FRONTEND_INTEGRATION.md`](FRONTEND_INTEGRATION.md).
Every component MUST follow this document. If something here is wrong or impossible, make the smallest change,
record it in the component's `DEVIATIONS.md`, and keep going.

```
ESP32+Nano ──► BACKEND :8000 ◄── Flutter (Android)
                 │  ▲  └─ owns Postgres(+pgvector), embedding model (llama.cpp :11436), sessions, auth, admin
   REST+service key │  │ POST /internal/v1/embed
                 ▼  │
              AGENTS :8010 ──► llama.cpp chat :11435 (Qwen3-VL-4B GGUF, primary) ─ Gemini (fallback)
                 └── reads Postgres DIRECTLY, read-only role, 5 views only
```

Languages: `en hi mr ta kn`. Digits are always ASCII (display-only native digits are a later feature).
Times: ISO-8601 UTC strings on the wire (`2026-11-28T01:30:00Z`); farm timezone default `Asia/Kolkata`.
IDs: users/farms/chunks/diagnoses/chats = UUID strings; devices = text (`rover-01`).

## 1. Environment variables

**backend/.env** — `GAIA_ENV` (dev|test|prod), `DATABASE_URL` (`postgresql+psycopg://postgres@127.0.0.1:54329/gaia_dev` in dev),
`JWT_SECRET`, `ADMIN_USERNAME`, `ADMIN_PASSWORD_HASH` (argon2; `ADMIN_PASSWORD` plaintext accepted only if hash unset),
`AGENTS_BASE_URL` (`http://127.0.0.1:8010`), `AGENTS_SERVICE_KEY`, `AGENT_REQUEST_TIMEOUT_S=240`,
`EMBEDDING_PROVIDER` (`llamacpp`|`fake` — `fake` ONLY allowed when `GAIA_ENV=test`/dev seeding, never prod),
`EMBEDDING_BASE_URL` (`http://127.0.0.1:11436/v1`), `EMBEDDING_MODEL`, `EMBEDDING_DIM=768`,
`EMBEDDING_DOC_PREFIX`, `EMBEDDING_QUERY_PREFIX` (defaults for EmbeddingGemma: doc `title: none | text: `,
query `task: search result | query: `), `DEVICE_REQUIRE_KEY=true`, `DEFAULT_DEVICE_ID` (used only if key not required),
`MQ_WARMUP_SECONDS=120`, `SESSION_GAP_MINUTES=10`, `WINDOW_MINUTES=5`, `WINDOW_GRACE_SECONDS=90`,
`RAW_RETENTION_DAYS=30`, `DATA_DIR=./data`, `FARM_TIMEZONE=Asia/Kolkata`, `OTP_TTL_MINUTES=10`, `CORS_ORIGINS=*`.

**agents/.env** — `GAIA_SERVICE_KEY` (== backend `AGENTS_SERVICE_KEY`), `GAIA_FARM_DATABASE_URL`
(read-only role DSN), `GAIA_BACKEND_URL` (for `/internal/v1/embed`), `GAIA_LLM_ROUTER_MODE`
(`primary_with_fallback`|`primary_only`|`fallback_only`|`none`), `GAIA_LLM_PRIMARY_BASE_URL`
(`http://127.0.0.1:11435/v1`), `GAIA_LLM_PRIMARY_MODEL`, `GAIA_GEMINI_API_KEY`, `GAIA_GEMINI_MODEL`
(NOT hard-coded; verify against the model list), `GAIA_GEMINI_ALLOW_FARM_CONTEXT=false`,
`GAIA_TRANSLATE_PROVIDERS` (ordered, e.g. `gemini,azure`; a provider whose key is missing/commented out is skipped),
`AZURE_TRANSLATOR_KEY`, `AZURE_TRANSLATOR_REGION`, `GOOGLE_TRANSLATE_API_KEY`, `BHASHINI_USER_ID`,
`BHASHINI_API_KEY`, `GAIA_SEARCH_PROVIDER` (`ddgs`|`tavily`), `TAVILY_API_KEY`,
`GAIA_VISION_CLASSIFIER_PATH` (optional ConvNeXt checkpoint; unset = disabled), `GAIA_REQUEST_TIMEOUT_S`.

## 2. Sensors, toggles, coverage

Stored sensor keys: `temperature` (°C), `humidity` (%), `soil_moisture` (%), `soil_moisture_adc` (ADC),
`mq5` (ADC), `mq6` (ADC). `distance_cm` is NOT stored (live status only). MQ values are relative indices, never ppm.
Valid ranges: temperature −10..60, humidity 0..100, soil % 0..100, ADC/mq 0..1023.
Interpretation bands (labels used by notes/UI): temperature <10 cold, 10–18 cool, 18–32 comfortable, 32–38 hot, ≥38 very hot;
humidity <30 very dry air, 30–60 moderate, 60–85 humid, ≥85 very humid; soil <25 dry, 25–60 adequate, 60–80 moist, ≥80 saturated;
mq <300 baseline, 300–500 elevated, ≥500 high.

Toggles: `soil_moisture` (powers `soil_moisture`+`soil_moisture_adc`; backend-side "probe in soil" flag),
`mq5`, `mq6` (MOSFET power via Nano). DHT11 (`temperature`,`humidity`) is always on.
Soil %: `clamp((dry − raw)/(dry − wet) × 100, 0, 100)`, per-device `soil_dry_raw`=620, `soil_wet_raw`=280.

Coverage statuses per (sensor, 5-min bucket): `recorded`, `off`, `no_reading`, `offline`, `unknown`.
`off` = toggle off for the whole bucket; `recorded` = ≥1 stored reading; `offline` = no heartbeat in bucket;
`no_reading` = eligible but nothing valid (warm-up, null); `unknown` = no switch information.
`expected` = seconds in the bucket the sensor was eligible (on and past warm-up); `readings` = stored count.

## 3. Database (owned by backend; created by `backend/scripts/init_db.py`, idempotent)

Extensions: `vector`, `pg_trgm`. Timestamps are `timestamptz`.

- `users(id, name, username UNIQUE lower, phone UNIQUE E.164, password_hash, language, theme[system|light|dark], status[pending|active|rejected|disabled], created_at, activated_at)`
- `otp_requests(id, user_id, phone, purpose[signup|reset], status[pending|sent|verified|expired|rejected], otp_hash, expires_at, attempts, created_at, sent_at, verified_at)`
- `farms(id, owner_user_id, name, state, district, timezone, lat, lon)`
- `devices(id text, farm_id, name, key_hash, soil_dry_raw, soil_wet_raw, last_seen, created_at)`
- `device_switches(device_id, toggle, desired bool, desired_at, reported bool NULL, reported_at, enabled_since NULL)`
- `sensor_state_events(id, device_id, toggle, state[on|off], ts, source[app|device])`
- `sensor_readings(id bigserial, farm_id, device_id, sensor, ts, value, received_at)` UNIQUE(device_id,sensor,ts)
- `sensor_windows(farm_id, device_id, sensor, window_start, window_end, count, sum_value, sum_sq, min_value, max_value, first_value, last_value, first_ts, last_ts, min_ts, max_ts, updated_at)` UNIQUE(device_id,sensor,window_start)
- `dirty_windows(device_id, window_start, marked_at)`
- `sensor_coverage(farm_id, device_id, sensor, bucket_start, status, readings, expected, updated_at)` PK(device_id,sensor,bucket_start)
- `rover_heartbeats(device_id, bucket_start, last_seen, frames)`
- `rover_sessions(id, farm_id, device_id, started_at, last_data_at, ended_at NULL, status[open|closed], summary jsonb, chunk_id NULL)`
- `knowledge_chunks(id, farm_id, source_type, source_id, chunk_index, title, content, content_original, lang, embedding vector(768) NULL, embed_model, embed_status[pending|done|failed], time_start, time_end, meta jsonb, content_hash, tsv tsvector (generated, 'english'), created_at, updated_at)`
  `source_type` ∈ `sensor_session|sensor_window|sensor_daily|sensor_event|diagnosis|farm_note|document`. HNSW index (`vector_cosine_ops`) + GIN on `tsv`. `content` is ALWAYS English.
  `source_id` is deterministic: `session:<id>`, `daily:<farm>:<YYYY-MM-DD>`, `window:<device>:<start>`, `event:<device>:<sensor>:<ts>`, `diagnosis:<id>`, `note:<id>`.
- `farm_notes(id, farm_id, user_id, text_original, lang, text_en, created_at)`
- `diagnoses(id, farm_id, user_id, image_path, sha256, source[phone|rover], crop_hint, language, status[processing|completed|failed], result jsonb, error, created_at, completed_at, chunk_id, idempotency_key)` with partial unique index `(user_id, farm_id, idempotency_key)`.
- `chat_sessions(id, user_id, farm_id, title, created_at, updated_at)`, `chat_messages(id, session_id, role[user|assistant], content, content_en, display jsonb, meta jsonb, created_at)`
- `camera_commands(id serial, device_id, requested_at, completed_at, image_path)`

### Views read by agents (live, NOT materialized; no PII; all carry `farm_id`)
- `agent_raw_telemetry_v(farm_id, device_id, sensor, ts, value)`
- `agent_sensor_windows_v(farm_id, device_id, sensor, window_start, window_end, count, sum_value, mean_value, min_value, max_value, std_value, first_value, last_value, first_ts, last_ts, min_ts, max_ts)`
- `agent_sensor_coverage_v(farm_id, device_id, sensor, bucket_start, status, readings, expected)`
- `agent_rover_sessions_v(farm_id, device_id, started_at, last_data_at, ended_at, status)`
- `agent_knowledge_chunks_v(id, farm_id, source_type, source_id, title, content, lang, embedding, embed_model, time_start, time_end, meta, created_at, tsv)`

Role `gaia_agent_reader` (created by `backend/scripts/provision_agent_reader.sql`, password from env at init time):
`SELECT` on those 5 views only, nothing on base tables, `NOBYPASSRLS`, `statement_timeout=5s`, `default_transaction_read_only=on`, `CONNECTION LIMIT 5`.
Tenant filtering via transaction-scoped `SELECT set_config('app.current_farm_id', :farm_id, true)` in both the 5 views and base-table RLS policies (`views.sql`, `rls.sql`); fails closed (0 rows) when unset. Note: because the Engine connects via one shared role, client-controlled GUC `app.current_farm_id` is defense-in-depth rather than an independent boundary against a compromised Engine host.
Schema migrations: Alembic baseline (`backend/alembic.ini`, `backend/app/db/migrations/`) owns all 18 tables + views + RLS.
Averages over windows are always `SUM(sum_value)/SUM(count)` (never an average of means).

## 4. Rover → backend (tested firmware contract; routes are `/api/...`, NOT `/api/v1`)

`POST /api/telemetry` header `X-Device-Key`, JSON exactly as the Nano emits:
`{"seq":101,"uptime_ms":101000,"temp_c":26.8,"humidity_pct":64.0,"mq5_enabled":false,"mq5_raw":null,"mq6_enabled":true,"mq6_raw":212,"soil_raw":512,"distance_cm":84.0}`
Response (flat ints so the ESP32 can parse without a JSON lib): `{"ok":true,"stored":4,"mq5":0,"mq6":1,"soil":0}`
= desired switch state. ESP32 forwards changes to the Nano as `MQ5=1\n` / `MQ6=0\n`.
Filter rules: DHT stored if not null/in range; `mq5`/`mq6` stored only if reported enabled AND now ≥ `enabled_since`+warm-up AND raw not null;
soil stored only if soil toggle desired=on (store `soil_moisture_adc`=raw and `soil_moisture`=%); distance never stored;
timestamps = backend receive time (second resolution); same `seq` as previous = duplicate; device-reported MQ flag changes create `sensor_state_events` and reset `enabled_since`.
Every accepted frame updates `rover_heartbeats`/`rover_sessions` even if no sensor value is stored.
**Drive extras (added after the first contract):** the Nano now also appends `"obstacle":0|1,"drive_l":int,"drive_r":int` to each telemetry frame.
The backend MUST ignore unknown JSON keys (never reject a frame because of extra keys), keep `obstacle`/`drive_l`/`drive_r`/`distance_cm` ONLY in the live in-memory status (not stored in readings),
and record the device's LAN IP on every device request (`devices.last_ip` = `request.client.host`, `last_ip_at`).
**Driving goes through the authenticated Backend proxy** (`POST /api/v1/rover/drive|stop|config`, `GET /api/v1/rover/state`); Flutter never receives or sends `X-Control-Key` or `X-Device-Key`.
On the ESP32 side, its local control task listens on `http://<rover_ip>:82` (requiring header `X-Control-Key` injected server-side by Backend):
`POST /api/drive {"throttle":-1..1,"steer":-1..1}` or `{"left":-230..230,"right":-230..230}` (resend every 100–150 ms while held; the ESP32 stops after 500 ms of silence and the Nano after 700 ms),
`POST /api/stop`, `POST /api/config {"obstacle_cm":5..100}`, `GET /api/state` → `{"distance_cm":84.0|null,"obstacle":false,"driving":false,"left":0,"right":0,"age_ms":120}`.
The Nano itself stops forward motion when `distance_cm < obstacle_cm` (default 20) with no Wi-Fi involved; the app only displays it.
`control_key` = first 24 hex chars of `HMAC-SHA256(JWT_SECRET, "control:" + device_id)` (derived, not stored server-side); only the admin provisioning response returns it once for flashing firmware.
`POST /api/camera/low` (image/jpeg body, preview, keep latest in memory+disk), `GET /api/camera/command` → `text/plain` request id or `0`,
`POST /api/camera/high?request_id=N` (image/jpeg) completes the capture command. Same `X-Device-Key` header.

## 5. Backend public API for Flutter (`/api/v1`, JSON, `Authorization: Bearer <access>` unless noted)

Auth (no token): `POST /auth/signup-request {name, phone, language}` → `{request_id, status}`;
`GET /auth/signup-request/{id}` → `{status: pending|sent|verified|rejected|expired, expires_at}`;
`POST /auth/verify-otp {request_id, otp}` → `{setup_token}` (5 attempts max);
`POST /auth/complete {setup_token, username, password}` → `{access_token, refresh_token, user}` (username `^[A-Za-z][A-Za-z0-9_]{2,23}$`, unique, case-insensitive; password ≥ 8; for `reset` purpose username is ignored);
`GET /auth/username-available?u=`; `POST /auth/login {identifier, password}` (identifier = username or phone; generic error, rate-limited);
`POST /auth/refresh {refresh_token}`; `POST /auth/reset-request {phone}` → `{request_id, status}` (same polling/verify/complete flow; response never reveals whether the phone exists — it behaves identically).
Access JWT 60 min, refresh 30 days, HS256.
Profile: `GET /me`, `PATCH /me {name?, language?, theme?, farm?:{name,state,district,lat,lon}}` → `{user:{id,name,username,phone,language,theme}, farm:{id,name,state,district,timezone,lat,lon}}`.
Admin (token from admin login): `POST /admin/login {username,password}` → `{admin_token}` (lockout after 5 failures/15 min);
`GET /admin/overview` → `{active_users, pending_requests, rovers_online}`;
`GET /admin/requests?status=pending|sent|all` → `[{id,name,phone,purpose,language,status,created_at,sent_at,expires_at}]`;
`POST /admin/requests/{id}/send-otp` → `{otp, message, phone, expires_at}` (generates a NEW otp each call = resend, status→`sent`; message is the static template `GAIA: Your verification code is {otp}. Valid for {minutes} minutes. Do not share it.`);
`POST /admin/requests/{id}/reject`; `GET /admin/users`; `POST /admin/users/{id}/disable`;
`POST /admin/devices {user_id, name}` → `{device_id, device_key, control_key}` (device_key shown once; control_key is derived, see section 4); `GET /admin/devices`.
Home: `GET /home` → `{rover:{online,last_seen,session_open,device_id}, tiles:[{sensor,value,unit,ts,band:{key,tone:ok|warn|bad|info},trend:[{t,v}]}] (temperature,humidity,soil_moisture,mq5,mq6 — only sensors with data in last 24h, plus a flag),
note:{key,params}|null, counts:{notes,diagnoses}}`.
Series: `GET /sensors/{sensor}/series?range=last_hours:6|last_days:7|today|day:-1` → `{sensor,unit,points:[{t,mean,min,max,n}],coverage:[{start,end,status}],stats:{mean,min,max,count}}` (weighted stats from windows).
Rover: `GET /rover/status` → `{online,last_seen,device_id,session:{open,started_at}|null,switches:{soil_moisture|mq5|mq6:{desired,reported,warming_until}},last_values:{...},distance_cm,obstacle,driving,
control:{available:true,via:"backend"}|null}` (`control` is null when no frame/IP in the last 2 min; control keys and rover internal URLs are never returned on farmer endpoints);
`POST /rover/switches {soil_moisture?,mq5?,mq6?}`; `POST /rover/drive {throttle,steer}|{left,right}`; `POST /rover/stop`; `POST /rover/config {obstacle_cm:5..100}`; `GET /rover/state`; `GET /rover/preview` (image/jpeg, `X-Captured-At`; 404 if none);
`POST /rover/capture` → `{request_id}`; `GET /rover/capture/{id}` → `{status:pending|ready|expired}`; `GET /rover/capture/{id}/image`.
Chat: `POST /chat {session_id?, message}` → normalized agent response + `{session_id, message_id}`;
`POST /chat/stream` same body, SSE relaying agent events (`stage`, `final`, `error`) with `session` first;
`GET /chat/sessions`, `GET /chat/sessions/{id}`.
Diagnose: `POST /diagnoses` multipart `image` OR field `capture_request_id`; fields `crop_hint?`, `lat?`, `lon?`, `actions?` (default `diagnosis,farm_context,research`), optional `Idempotency-Key` header → `202 {id,status:"processing"}`; `GET /diagnoses/{id}`; `GET /diagnoses`; `GET /diagnoses/{id}/image`.
Notes: `POST /notes {text}`, `GET /notes`.
System: `GET /health` (no auth), `GET /capabilities` → backend + agents readiness merged for UI chips.
Internal (service key via `Authorization: Bearer <AGENTS_SERVICE_KEY>` or `X-GAIA-Service-Token`, plus `X-Request-Id` propagation): `POST /internal/v1/embed {texts:[str], kind:"query"|"document"}` → `{model,dim,embeddings}` (prefix applied server-side, L2-normalized, 768-d);
`GET /internal/v1/embed/health` → `{configured,available,model,dim}`.
Embeddings: chat models may fall back across providers, embeddings NEVER fall back to another model.

## 6. Agents API (service key `Authorization: Bearer <GAIA_SERVICE_KEY>` or `X-GAIA-Service-Token`)

**Context** (sent by backend, trusted — farm_id is never taken from model output):
`context:{request_id, farm_id, user_id, farm:{name,state,district,timezone,lat,lon}, language}`

`POST /internal/v1/agent-a/chat` — NO mode switch; the agent decides which tools to use (farm, web, policy, weather, shops, or several).
Request: `{request_id, message, language, history:[{role:"user|assistant", content}] (English, ≤6 turns), context}`.
`Accept: text/event-stream` → SSE events `stage {name:"translating|planning|querying|searching|writing", label}`, `final {…response…}`, `error {reason}`; otherwise plain JSON.
Response:
```
{ request_id, status:"ok|partial|unavailable|error", reason:null|"text_llm_unavailable|embedding_model_not_configured|farm_db_unavailable|...", language,
  display:{ headline, notes:[≤3 short strings], charts:[Chart ≤2], badges:[...], advice:null|str(≤280 chars), follow_ups:[≤2] },
  observations:[{id,sensor,stat,value,unit,count,basis:"windows_weighted|raw|latest|coverage",start,end,source_call}],
  coverage:[{sensor,status,start,end,readings,expected}],
  sources:[{id,kind:"web|policy|knowledge",title,url,domain,as_of}],
  answer_text,   // plain text of everything shown, in user language (for Details/history)
  details:{ trace:[{call_id,tool,args,status,ms,summary}], provider:{name,model,fallback_used,reason}, planner:{groups:[...]},
            translation:{provider,source_lang,translated_in,translated_out}, english_message, english_answer, latency_ms, warnings:[] } }
```
`partial` = tools ran and produced numbers but the final LLM step failed → deterministic notes/charts still returned.
Badges vocabulary: `farm_data knowledge web policy weather shops general partial translated cloud_fallback ai_vision`.
Chart: `{id,type:"line|bar|coverage|gauge",title,sensor?,unit?,source_call?,points?:[{t,v,min?,max?}],segments?:[{start,end,status}],value?,band?}` — data is attached by CODE from tool results (the LLM only chooses which chart).
All numeric sentences in `display.notes/headline` come from deterministic per-language templates in code (en/hi/mr/ta/kn), never LLM prose; only `advice` is LLM text (translated, with numbers/units/crop/chemical names protected by placeholders).

Tools (typed args, validated, parameterized SQL on views, farm_id injected from context):
`farm_telemetry_query(sensor, stat∈{mean,min,max,count,std,first,last,latest,series}, range, resolution∈{auto,window,raw})`,
`farm_coverage(sensors?, range)`, `farm_semantic_search(query, source_types?, range?, top_k≤8)` (vector+lexical, RRF k=60),
`farm_context(focus∈{diagnosis,period,latest}, range?, around?, sensors?)`, `rover_sessions(range)`,
`web_search(query)`, `policy_search(query, topic?)` (wrapper over web search: official-domain allowlist `.gov.in nic.in pib.gov.in myscheme.gov.in` + state agri depts, recency preference, farm state added, source + as_of required, never asserts eligibility/amounts as certain),
`weather(days≤5)` (Open-Meteo, keyless), `nearby_shops(kind,radius_km)` (OpenStreetMap Overpass, needs lat/lon),
`remedy_research(condition,crop)`, `treatment_verification(condition,crop,treatment)`, `gemini_second_opinion(image)` (Agent B only, image only, never farm data).
Time `range` grammar: `{"token":"now|today|day:-K|last_hours:N|last_days:N|daypart:-K:morning|afternoon|evening|night"}` or `{"start":iso,"end":iso}`; resolved in code in the farm timezone; max span 90 days.
Privacy (per turn): once any farm tool result is in the turn, Gemini is never used (unless `GAIA_GEMINI_ALLOW_FARM_CONTEXT=true`); web queries are built without names, phone numbers, coordinates finer than district.

`POST /internal/v1/agent-b/diagnose` multipart: `image` (jpeg/png) + `payload` JSON string
`{request_id, language, crop_hint, actions:["diagnosis","farm_context","research"], gps:{lat,lon}|null, context}`.
Response: `{request_id,status,reason,language, display:{...same shape...},
 visual:{is_plant,plant,health_status:"healthy|unhealthy|uncertain",diagnosis,issue_categories:[],evidence:[],assumptions:[],severity:"low|moderate|high|unknown",confidence:0..1,image_quality:"good|fair|poor",differential:[],raw_observations?:{},top_candidates?:[],is_confused?:bool,uncertainty_reason?:str|null,recommended_capture?:[],hybrid_mode?:str|null},
 environment:{observations:[],coverage:[],note},   // context only; NEVER claims sensor conditions prove disease
 research:{remedies:[],verification:[],sources:[]}, details:{...as Agent A...}}`.
Diagnoses are always phrased as possibilities; confidence is a rough indicator. `GAIA_VISION_MODE=auto|hybrid_local|llamacpp_vlm` supports the trained ConvNeXt-Tiny (`169` Maharashtra classes, `T=1.1943`, `320x320`, crop-hint masking) + `Qwen3-VL-2B-Instruct-bnb-4bit` QLoRA pipeline (`raw_observations` first, `0.70` confidence & `0.20` confusion gates, single GPU semaphore) as well as local llama.cpp VLM fallback.

`POST /internal/v1/translate {texts:[str], source:"auto|<code>", target, protect?:[str]}` → `{texts:[str], provider, detected}`.
Pipeline: local Unicode-script detection (Tamil/Kannada unique; Devanagari → profile language hi/mr; Latin → English check); English passes through; else translate to English → agent → translate answer to profile language. Adapters (pluggable via `GAIA_TRANSLATE_PROVIDERS`): `azure google bhashini gemini qwen`. Placeholders `⟦n⟧` protect numbers/units/names; every placeholder must survive exactly once or the next provider is tried, finally English text is returned with a `translation_unavailable` warning.
`GET /readiness` → `{status:"ready|degraded|down", ...}`; `GET /capabilities`:
```
{status, agents:{agent_a,agent_b}, llm:{router_mode,primary:{name,model,available},fallback:{name,model,configured,available},allow_farm_context_cloud},
 vision:{available,model}, farm_db:{connected}, telemetry_sql, embeddings:{configured,available,model,dim}, lexical_search,
 web_search:{available,provider}, policy_search, weather, nearby_shops, translation:{available,provider} }
```
Agent A readiness must recover automatically when llama.cpp restarts (cache health ≤15 s). A DB connection alone never makes semantic search "ready".

## 7. Knowledge chunks (backend builds, templates only, English)

Jobs (asyncio background loop, every 60 s): close windows (`window_end + grace ≤ now`) → `sensor_windows` + `sensor_coverage`; anomaly check → `sensor_event` chunk;
close sessions after `SESSION_GAP_MINUTES` of silence → `rover_sessions` row closed + `sensor_session` chunk (+ 30-min `sensor_window` chunks for sessions > 30 min);
per farm at local ~00:05 → `sensor_daily` chunk for the previous local day (only if data) + prune raw older than `RAW_RETENTION_DAYS`;
embed worker: chunks with `embed_status=pending` → `/embed` provider, retry with backoff, SQL/lexical keep working. Unchanged `content_hash` is never re-embedded.
Example session chunk: "Rover session, 28 Nov 2026, 07:00–07:10 IST. Humidity 63–71% (mean 65.8%, 400 readings; connection gap 07:05–07:08). MQ6 gas index 205–221 (relative index, not ppm), baseline. Soil probe switched on at 07:06: soil moisture mean 50.0% (adequate). MQ5 off."
Diagnosis → `diagnosis` chunk (possible diagnosis, evidence, time = capture time). Notes → `farm_note` chunk (English translation embedded; original kept).

## 8. UI principles (all clients)

Minimal by default: headline + ≤3 quick notes + ≤1–2 charts + badges. Everything verbose (tool trace, raw numbers, sources, provider/fallback, latency, translation info, raw JSON) sits behind a **Details** button (bottom sheet). Admin screens follow the same rule.
Tabs: Home · Ask · Diagnose · Rover; Profile and Admin from the app bar. Android only.
