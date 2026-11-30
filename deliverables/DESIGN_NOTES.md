# GAIA — design notes for the report/poster writers

Read this FIRST, then verify every technical claim against the real code in `E:\GAIA-FInal\{backend,agents,frontend,firmware,docs}`
(`docs/CONTRACTS.md` is the authoritative interface spec; each component has a README and DEVIATIONS.md).
Never invent results. Facts marked **UNVERIFIED** must be described as designed/implemented but not yet verified.

## Project identity
- Title (editable macro): *GAIA: An End-to-End Agentic AI Application for Assisting Farmers to Intelligently Manage Their Farming Work*.
- Institute: Pimpri Chinchwad College of Engineering (PCCOE), an autonomous institute, Pune. Dept. of Computer Science and Engineering (AI & ML).
  Course: Multidisciplinary Minor (MDM) in Generative AI, capstone project, Academic Year 2026-27 (Semester I). Group ID **Grp_Cap_20**.
- Team: Atharv Harianand Rao (PRN 123B1B024), Prathamesh Vikas Jadhav (123B1B045), Kareena Jahangirdar (123B1B048), Harshal Narendra Patil (123B1B055).
- Guide: Dr. Sonal Gore. HoD: Dr. Anuradha Thakare. Director: Dr. G. N. Kulkarni.
- Approved synopsis abstract (paraphrase, do not copy verbatim): smallholder farmers lose 20-40 % of yield to diseases, pests and nutrient deficiency that are detected late;
  existing tools (e.g. Plantix) are reactive (farmer must notice, photograph and submit); nothing combines visual diagnosis with a conversational assistant grounded in the
  farm's own logged sensor data. The synopsis proposed two independent GenAI pipelines (A: RAG chat over the farmer's sensor log; B: single-VLM-call diagnosis + web retrieval)
  fed by a rover, linked only by a one-way write into a shared knowledge store, with explicit confidence caveats.
- **What changed since the synopsis (explain this honestly in the report):** the two fixed pipelines were replaced by an **agent ecosystem** (two REST-exposed agents,
  a shared tool registry, planner + tool-calling loop). Rover now also **drives** (2 BO motors, joystick). Multi-farmer **authentication with admin-approved OTP**. **Five languages**.
  Local-first LLM (Qwen3-VL-4B via llama.cpp) with Gemini fallback.

## Agenda / what we do / how
Rover carries sensors + camera; the app lets the farmer drive it, switch sensors on/off, ask questions, and diagnose crop photos. A backend ingests, validates, aggregates and stores
telemetry in PostgreSQL (+pgvector) and builds retrievable knowledge. Agents (separate machine, local models) answer from exact SQL numbers, retrieved knowledge, and the web,
in the farmer's language, showing little text: headline, up to 3 notes, charts, badges; everything verbose behind a **Details** button.

## Three-machine deployment (to demonstrate separation)
1. **Agents machine** (someone else's PC, with GPU ideally): `agents/` FastAPI :8010, llama.cpp server :11435 (Qwen3-VL-4B-Instruct Q4_K_M GGUF + mmproj), optional Gemini fallback.
2. **Backend machine** (the team's PC): `backend/` FastAPI :8000, PostgreSQL + pgvector, embedding model server :11436 (llama.cpp `--embeddings`, e.g. EmbeddingGemma-300M GGUF), `/internal/v1/embed`.
3. **Phone**: Flutter app (Android only). Rover (ESP32-CAM + Nano) joins the same Wi-Fi/hotspot.
Agents read Postgres **directly through 5 live views with a read-only role**; the embedding model is hosted with the backend and exposed over REST for the agents' query embeddings.
Backend -> Agents: REST with service key + trusted context (farm_id, language, history). Phone -> rover: direct control channel on port 82 for joystick (telemetry loop is too slow).

## Hardware (from the sketches the team actually tested: `References/working_rover_test_codes`, now in `firmware/`)
- **Arduino Nano**: DHT11 on D2; MQ-5 on A0; MQ-6 on A1; soil probe on A2; HC-SR04 TRIG A3 / ECHO A4; MQ5 power gate D6, MQ6 power gate D7 (P-channel MOSFET, LOW = ON; sensors default OFF);
  SoftwareSerial D10 (RX) / D11 (TX) at 9600 to the ESP32; motor driver pins (ASSUMED, to be confirmed on the real wiring): ENA D5, IN1 D4, IN2 D8, ENB D9, IN3 D12, IN4 A5.
  Emits one JSON line per second: `{"seq","uptime_ms","temp_c","humidity_pct","mq5_enabled","mq5_raw","mq6_enabled","mq6_raw","soil_raw","distance_cm","obstacle","drive_l","drive_r"}`;
  null for invalid/off readings. Accepts `MQ5=1|0`, `MQ6=1|0`, `D<l>,<r>`, `S`, `OBS=<cm>`.
- **ESP32-CAM (AI-Thinker, OV2640-class sensor, PSRAM)**: UART1 GPIO13 RX (from Nano D11 via 1k/2k divider) / GPIO14 TX (to Nano D10), common GND. Wi-Fi station mode.
  Camera fixed at QVGA 320x240 RGB565 with software JPEG conversion (the sensor rejected hardware JPEG; changing frame size after init caused `FB-SIZE` buffer-mismatch corruption — a real
  debugging story from the team's testing, include it in the implementation/testing chapter as an engineering lesson); preview downsampled to 160x120; high-quality JPEG on request.
  Posts telemetry (`POST /api/telemetry`), uploads low-res preview every ~1.2 s (`/api/camera/low`), polls `GET /api/camera/command` and uploads a capture (`/api/camera/high?request_id=N`);
  local pages: `/` , `/data`, `/capture`, MJPEG `:81/stream`; control server `:82` (`/api/drive`, `/api/stop`, `/api/config`, `/api/state`, header `X-Control-Key`) in its own FreeRTOS task + watchdog.
- **Sensors**: DHT11 (temperature 0-50 C +-2 C, humidity 20-80 % +-5 %, always on); MQ-5 (LPG / natural gas / methane), MQ-6 (LPG / butane / propane) metal-oxide gas sensors (heater needs warm-up,
  power-hungry, so powered through MOSFETs and switched from the app; readings are RELATIVE indices, never ppm); soil moisture probe (analog; calibrated dry/wet raw values 620/280 -> percent;
  "on" means the probe is in the soil — a backend flag now, servo arm later); HC-SR04 ultrasonic (2-400 cm; used for obstacle alerts only, not stored).
- **Drive**: 2 BO motors via L298N (jumpers removed, PWM on ENA/ENB), separate motor battery, common ground. Safety on the Nano (not dependent on Wi-Fi): forward motion cut below 20 cm (default,
  5-100 configurable), 700 ms failsafe, ESP32 500 ms stop, soft-start ramp, PWM cap 230. **UNVERIFIED on hardware**: firmware has not been compiled or run on the rover.
- Unknown/not given by the team (use `\placeholder{...}` or "to be confirmed"): battery type/capacity, chassis dimensions/wheels, exact probe model, costs. Do not invent them.

## Ingestion and storage (backend)
- Filter rules per frame: DHT stored if valid; MQ stored only if the Nano reports it enabled AND warm-up (120 s) has passed; soil stored only when the soil toggle is on (raw ADC + calibrated %);
  distance never stored (live status only); duplicates dropped by `seq`; timestamps = backend receive time (no RTC); extra JSON keys ignored.
- Layers: raw readings (30 days) -> 5-minute windows (count, sum, sum of squares, min, max, first, last, timestamps) -> coverage buckets per sensor (recorded / off / no_reading / offline / unknown, with readings vs expected)
  -> rover sessions (a session ends after 10 min of silence) -> text chunks (English, template-built): session chunk, 30-min window text for long sessions, daily chunk at farm-local ~00:05,
  anomaly "event" chunks, diagnosis chunk, farmer note chunk (English translation embedded, original kept). Embeddings (768-d, cosine, HNSW + GIN full-text) are generated asynchronously; chunks without a vector
  stay searchable lexically. Unchanged `content_hash` is never re-embedded.
- Why: exact numbers come from SQL, never from an LLM; embeddings cope poorly with numbers, so they are used for meaning (sessions/days/events/notes/diagnoses). Averages across windows are
  `SUM(sum_value)/SUM(count)` — a naive average of window means gives the wrong answer.
- **Worked example for the report (28 Nov 2026, IST):** rover runs 07:00-07:10; MQ6 on at 07:00:00 (warming 2 min), MQ5 off, soil toggle off until 07:06:00; Wi-Fi gap 07:05:00-07:08:20.
  First frame `{"seq":101,"temp_c":26.8,"humidity_pct":64.0,"mq5_enabled":false,"mq5_raw":null,"mq6_enabled":true,"mq6_raw":212,"soil_raw":512,"distance_cm":84.0}` -> only temperature and humidity stored.
  Humidity windows: 07:00 -> count 300, sum 19320.0, min 63, max 66, mean 64.4; 07:05 -> count 100, sum 7000.0, min 69, max 71, mean 70.0. Weighted over 07:00-07:10: **n=400, mean 65.8, min 63, max 71**
  (naive mean of means 67.2 is wrong). Soil: raw 450 -> `(620-450)/340*100 = 50.0 %`. Coverage: soil 07:00 `off` (0/0); humidity 07:05 `recorded` 100/300 (Wi-Fi gap); soil 07:05 `recorded` 100/240.
  Session chunk text: "Rover session, 28 Nov 2026, 07:00-07:10 IST. Humidity 63-71% (mean 65.8%, 400 readings; connection gap 07:05-07:08). MQ6 gas index 205-221 (relative index, not ppm), baseline.
  Soil probe switched on at 07:06: soil moisture mean 50.0% (adequate). MQ5 off." (This data is a worked illustration, not a field measurement — say so.)
- Retrieval at question time: telemetry questions -> windows view (closed windows) + raw view (open window / high resolution); "was it off?" -> coverage view; meaning questions -> vector `<=>` + `tsvector`
  lexical, fused with Reciprocal Rank Fusion (k=60); multi-hop (e.g. conditions around a diagnosis) -> `farm_context` chains diagnosis chunk -> time window -> telemetry + coverage.

## Agents
- Two REST agents, stateless: **Agent A (farm assistant)** — no mode switch; the agent decides among farm tools / web / policy / weather / shops (or several in one turn);
  **Agent B (visual agronomy)** — image + optional farm context + research. LangGraph graphs: translate-in -> planner (structured output picks tool groups; keyword backstops) -> tool-calling loop (bounded rounds,
  per-tool timeouts) -> deterministic composition -> translate-out. Planner exists because a 4B model chooses poorly among ~10 tools.
- LLM routing: Qwen3-VL-4B (llama.cpp, OpenAI-compatible) primary, Gemini fallback; modes primary_with_fallback / primary_only / fallback_only / none; Gemini never receives farm data (per-turn privacy block,
  `GAIA_GEMINI_ALLOW_FARM_CONTEXT=false`); history/tool results preserved across a switch so tools are not re-run; health cached <=15 s and recovers automatically; if tools produced numbers but the final LLM step fails the reply is `partial` with deterministic notes/charts.
- Tools (typed args, validated, parameterized SQL from fixed templates, `farm_id` from trusted context, the LLM never writes SQL): `farm_telemetry_query`, `farm_coverage`, `farm_semantic_search`, `farm_context`, `rover_sessions`,
  `web_search` (DuckDuckGo via ddgs default, Tavily optional), `policy_search` (wrapper over web search: official-domain allowlist, recency, state added, source + as-of date, never states eligibility/amounts as certain),
  `weather` (Open-Meteo, keyless), `nearby_shops` (OpenStreetMap Overpass), `remedy_research`, `treatment_verification`, `gemini_second_opinion` (image only). Read the agents code for exact names/arguments.
- Presentation: numeric sentences come from deterministic per-language templates (en, hi, mr, ta, kn), charts are attached by code from tool results, badges say what was used (farm data / knowledge / web / policy / ...),
  only a short `advice` is LLM text. Numeric guardrail checks LLM text against observations. Translation: local Unicode-script detection; English passes through; pluggable adapters (azure, google, bhashini, gemini, qwen) chosen by an ordered
  env list; numbers/units/names protected by placeholders that must survive; fallback chain; English with a warning if all fail.
- Agent B: image quality/plant check, VLM (Qwen3-VL) strict JSON with one repair, optional ConvNeXt classifier hook (disabled unless a checkpoint path is set — the team's earlier checkpoints are NOT in this project),
  separate `visual` and `environment` blocks with "context, not causation", diagnoses phrased as possibilities, rough uncalibrated confidence. Responsible-AI points from the legacy design apply (MQ not ppm, no pesticide doses, cited sources).

## Security / accounts
- Login: username-or-phone + password. Sign-up: name + phone + language -> pending request -> **admin approves and presses Send OTP in the app's admin panel** -> backend returns OTP + fixed message -> the app opens the
  Android SMS app prefilled (`sms:` intent) and the admin taps send -> farmer enters OTP -> sets username (starts with a letter, unique) + password (argon2) -> JWT access (60 min) / refresh (30 days).
  OTP: hashed, 10-minute TTL, 5 attempts, resend regenerates. Reset password reuses the same flow. Admin credentials in the backend `.env` (hash), lockout after 5 failures/15 min, admin token kept in memory.
  Why this design: no paid SMS gateway, human vetting for a farmers-only app, Android-only prototype; DLT registration/third-party gateways were considered and left as a future driver.
- Database: agents use a read-only role limited to 5 views, no personal data in views, statement timeout 5 s, connection limit 5. **Honest limitation:** farm filtering for the agents is enforced in tool code, not by the database
  (direct DB credentials on the agents machine could read other farms' views) — documented as accepted for the demo.
- Rover: device key (hashed) for telemetry; HMAC-derived control key applied server-side by the Backend proxy (`X-Control-Key` never leaves to Flutter); admin registers rovers.

## App (Flutter, Android)
Sign in / Sign up (language picker) / waiting-for-approval / OTP / set credentials; tabs: **Home** (rover status, sensor tiles with sparklines and band chips, alerts/notes), **Ask** (streaming chat with stage chips, display blocks, Details),
**Diagnose** (photo or rover capture, hybrid result card + separated 6h telemetry chart), **Rover** (live preview, sensor switch cards with warm-up, capture, proxied joystick, STOP, obstacle banner and distance chip); **Profile** (name, username, phone, language, theme light/dark/system, farm);
**Admin** (active users, pending requests, Send OTP, users, register rover with masked device key). Static text via localization files for 5 languages (hi/mr/ta/kn agronomy terms benefit from native-speaker review); native digits are a future seam.
UI principle: minimal data — numbers, short text, graphs; verbose content only behind Details. LAN HTTP cleartext is enabled only in `src/debug/AndroidManifest.xml`, preserving release TLS.

## Verification status (consolidated baseline + live runs)
- Backend (`Python 3.13.7`): `pytest` passes **131 automated tests** across 12 files against PostgreSQL + `pgvector` (including Alembic baseline `0001_baseline_schema.py`, PostgreSQL RLS `rls.sql`, `NOBYPASSRLS`, `Idempotency-Key`, and authenticated LAN rover proxy `app/api/rover.py`).
- Agents (`Python 3.13.7`): `pytest` passes **267 automated tests** across 14 files (`test_hybrid_agent_b.py`, `test_unified_agent_a.py`, `test_provider_db.py` with `app.current_farm_id` RLS scoping, templates/guardrails, translation, router).
- Integration & Live Runs: 18 DB provider checks + 28 HTTP checks pass; verified live with `EmbeddingGemma-300M-Q8_0` (`:11436`, 17/17 768-d chunks), `Qwen3-VL-4B-Instruct` (`:11435`, `-ngl 0`, 34.3 s Policy RAG, 47.4 s Weather check, Marathi round-trip translation), and standalone CUDA Hybrid Agent B (`ConvNeXt-Tiny` + `Qwen3-VL-2B` QLoRA, 0.99 confidence, 57.1 s; safe 30 % co-resident commit-memory fallback 131.6 s).
- Frontend: `flutter analyze` clean and **137 automated tests** pass; Android APK (`GAIA-Rover-Android-APK.zip`) built and verified live on a physical Android phone over Wi-Fi LAN (`--dart-define=GAIA_BASE_URL=http://<LAN_IP>:8000`).
- Firmware: `nano_controller.ino` and `esp32cam_rover.ino` compiled, flashed, and verified live on assembled 2WD rover hardware (`4x18650`, `LM2596S` 5 V buck, `L298N`, `DHT11`, `MQ-5/6`, rear 2-prong soil probe, `HC-SR04`, `ESP32-CAM`) for live camera, telemetry, switches, obstacle tiers (11–45 cm), and joystick UI. (Timed wheel-lift failsafe bench logs, GSM carrier SMS dispatch, multi-week field endurance, and native-speaker ARB review remain open future work.)
- **Total automated suite: 535 passed (0 failed)**; live latency/output numbers cite observed runs in `deliverables/RESULTS_MEASURED.md`.
- The earlier legacy system (E:\GAIA_MDM-main) had a measured evaluation (ten-question RAG benchmark: planner/numeric recall/citation 100 % offline; local-LLM run with gemma4:e4b) — it may be cited as *legacy prototype* results only, clearly labelled as such.

## Report format rules (department)
A4; Times 12 pt; 1.5 spacing; chapter titles bold 14 pt capitals centred; section headings 12 pt bold capitals; figure captions below, table captions above (10 pt); IEEE references in order of first citation;
Roman page numbers up to the lists, Arabic from Chapter 1; black-and-white vector diagrams (TikZ). Sections: cover, certificate, acknowledgement, abstract, table of contents, abbreviations, nomenclature, list of figures, list of tables,
Chapters 1-8, references, appendices.
