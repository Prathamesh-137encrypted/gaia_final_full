# GAIA — Execution Guide

Everything you need to run GAIA: commands, every variable you must set (especially for the AI models), what to change before a real
demo, how to verify each step, and what to do when something fails. All commands are **Windows PowerShell** unless noted.

> **Honest status.** The backend (125 tests), agents (255 tests) and app (137 tests) pass their automated tests, and the parts were checked together
> (18 + 28 integration checks). **Not yet verified:** a live Qwen/Gemini run, translation providers, web/weather/shop services over the internet, the APK build,
> the SMS launch on a phone, compiling the firmware and running the drive code on the rover. Section 14 lists what to check first.

---

## 0. Contents

1. [Architecture and ports](#1-architecture-and-ports)
2. [Fast path: demo on ONE machine, no rover, no models](#2-fast-path-demo-on-one-machine-no-rover-no-models)
3. [Prerequisites per machine](#3-prerequisites-per-machine)
4. [Machine 1 — Backend (your PC)](#4-machine-1--backend-your-pc)
5. [Letting the agents machine reach PostgreSQL](#5-letting-the-agents-machine-reach-postgresql)
6. [Machine 2 — Agents and the AI models](#6-machine-2--agents-and-the-ai-models)
7. [AI model configuration reference (what to put in `.env`)](#7-ai-model-configuration-reference)
8. [Machine 3 — The Android app](#8-machine-3--the-android-app)
9. [First-run walkthrough (accounts, admin, OTP, rover registration)](#9-first-run-walkthrough)
10. [The rover (firmware)](#10-the-rover-firmware)
11. [Running without the rover (simulator)](#11-running-without-the-rover-simulator)
12. [Verification checklist and smoke tests](#12-verification-checklist-and-smoke-tests)
13. [Daily operation: start, stop, logs, reset](#13-daily-operation)
14. [Changes you must make / things to verify first](#14-changes-you-must-make--things-to-verify-first)
15. [Troubleshooting](#15-troubleshooting)
16. [Production hardening checklist](#16-production-hardening-checklist)
17. [Complete environment-variable reference](#17-complete-environment-variable-reference)

---

## 1. Architecture and ports

```
 Rover (ESP32-CAM + Nano) ── telemetry/JPEGs ──►  BACKEND  :8000  ◄── REST/SSE ── Android app
        ▲                                          │   ▲   (PostgreSQL + pgvector, embedding model :11436)
        └────── joystick proxy (:82, server key) ──┘   │
                                                   ▼   │ /internal/v1/embed
                                                 AGENTS :8010 ──► llama.cpp :11435 (Qwen3-VL-4B)   ──► Gemini (optional fallback)
                                                    └── reads PostgreSQL :5432 through 5 read-only views
```

| Port | Service | Machine | Notes |
|---|---|---|---|
| 5432 | PostgreSQL (your real instance) | backend PC | must be reachable from the agents machine (§5) |
| 54329 | throwaway **dev** PostgreSQL (`backend\.devpg`) | backend PC | optional, localhost only, no password |
| 8000 | GAIA backend (FastAPI) | backend PC | phone, rover and agents reach it |
| 11436 | embedding model server (llama.cpp) | backend PC | local only |
| 8010 | GAIA agents (FastAPI) | agents PC | backend calls it |
| 11435 | chat/vision model server (llama.cpp, Qwen3-VL) | agents PC | local to the agents |
| 80 / 81 / 82 | rover: diagnostics page / MJPEG stream / **drive control** | rover | Backend proxies drive commands to `:82` |

Two shared secrets must match across machines:

| Backend `.env` | Agents `.env` | Purpose |
|---|---|---|
| `AGENTS_SERVICE_KEY` | `GAIA_SERVICE_KEY` | backend ↔ agents authentication (also used for `/internal/v1/embed`) |
| `AGENT_READER_PASSWORD` | password inside `GAIA_FARM_DATABASE_URL` | the read-only database role `gaia_agent_reader` |

---

## 2. Fast path: demo on ONE machine, no rover, no models

Goal: see the whole system working in about 15 minutes on your laptop with synthetic data. The assistant will answer *"unavailable"* until you add a
model (§6); everything else (login, admin, OTP, home tiles, charts, rover simulator) works.

```powershell
# --- 1. throwaway PostgreSQL (uses your installed PG binaries; never touches your real databases)
cd E:\GAIA-FInal\backend
.\scripts\dev_postgres.ps1 -Action start      # if the prompt seems to hang, Ctrl+C then run:  -Action status

# --- 2. backend environment
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env
notepad .env        # set at least:  JWT_SECRET=<long random>   ADMIN_USERNAME=admin   ADMIN_PASSWORD=adminpass
                    #                EMBEDDING_PROVIDER=fake     (development only: deterministic fake vectors)

# --- 3. database schema, views, read-only role, demo data
.venv\Scripts\python -m scripts.init_db
.venv\Scripts\python -m scripts.seed_dev      # prints the demo rover's DEVICE KEY - copy it

# --- 4. start the backend (new window or leave running)
.venv\Scripts\uvicorn app.main:app --host 0.0.0.0 --port 8000

# --- 5. simulated rover (second window)
cd E:\GAIA-FInal\backend
.venv\Scripts\python -m scripts.rover_simulator --base-url http://127.0.0.1:8000 --device-key <DEVICE_KEY> --scenario normal

# --- 6. the app on an Android emulator (third window; needs the Android toolchain, see §8)
cd E:\GAIA-FInal\frontend
flutter pub get
flutter run
```

Log in with **username `demo` / password `demo1234`** (synthetic seed data). Admin panel: app bar → Admin → `admin` / the `ADMIN_PASSWORD` you set.
The emulator reaches the backend at `http://10.0.2.2:8000` (the app's default). On a real phone set the server address (§8.3).

---

## 3. Prerequisites per machine

| Machine | Install |
|---|---|
| **Backend PC** | Python 3.14 (tested; 3.12+ should work, unverified). PostgreSQL 18 **with pgvector** (`CREATE EXTENSION vector;` must work — pgvector 0.8.6 was tested on PG18). Git optional. For the embedding model: `llama-server.exe` from <https://github.com/ggml-org/llama.cpp/releases> and an embedding GGUF (§4.5). |
| **Agents PC** | Python 3.14, `llama-server.exe` (same release page), ~4 GB free RAM/VRAM for the Qwen3-VL-4B Q4_K_M model (GPU recommended; CPU works but is slow), network access to the backend PC on ports **8000** and **5432**, internet if you use Gemini/translation/web search. |
| **Phone / dev PC for the app** | Flutter 3.35 + Dart 3.9, Android SDK, **JDK 17** (see §8.1 — `JAVA_HOME` currently points to a missing folder on the development laptop), an Android phone with USB debugging, on the same Wi-Fi as the backend and the rover. |
| **Rover** | Arduino IDE with the Arduino-ESP32 core 3.x and the *DHT sensor library*; USB-serial programmer for the ESP32-CAM; USB cable for the Nano. |

---

## 4. Machine 1 — Backend (your PC)

### 4.1 PostgreSQL

**Option A — your real PostgreSQL (port 5432), recommended for the 3-machine demo**

```powershell
# create the database as the postgres superuser (you'll be asked for its password)
& "E:\Program Files\PostgreSQL\18\bin\psql.exe" -h 127.0.0.1 -U postgres -c "CREATE DATABASE gaia;"
& "E:\Program Files\PostgreSQL\18\bin\psql.exe" -h 127.0.0.1 -U postgres -d gaia -c "CREATE EXTENSION IF NOT EXISTS vector;" -c "CREATE EXTENSION IF NOT EXISTS pg_trgm;"
```
If `CREATE EXTENSION vector` fails with *"could not open extension control file"*, pgvector is not installed for PG 18 — install a pgvector build for your PostgreSQL version first.
`DATABASE_URL=postgresql+psycopg://postgres:<PASSWORD>@127.0.0.1:5432/gaia`

**Option B — throwaway dev cluster (port 54329, no password, localhost only)**
```powershell
cd E:\GAIA-FInal\backend
.\scripts\dev_postgres.ps1 -Action start      # first run: initdb, start, create gaia_dev + gaia_test, enable extensions
.\scripts\dev_postgres.ps1 -Action status
.\scripts\dev_postgres.ps1 -Action stop
```
`DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:54329/gaia_dev`. The agents machine **cannot** reach this cluster unless you also change its `listen_addresses`/`pg_hba.conf`;
use Option A for a real multi-machine demo.

### 4.2 Python environment and `.env`

```powershell
cd E:\GAIA-FInal\backend
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env
notepad .env
```

Generate the **admin password hash** (preferred over a plain password):
```powershell
.venv\Scripts\python -c "from argon2 import PasswordHasher as P; print(P().hash('YourStrongAdminPassword'))"
```
Put the output in `.env` inside **single quotes** (it contains `$`):  `ADMIN_PASSWORD_HASH='$argon2id$v=19$...'` and leave `ADMIN_PASSWORD=` empty.

Generate random secrets:
```powershell
.venv\Scripts\python -c "import secrets; print(secrets.token_urlsafe(48))"      # JWT_SECRET, AGENTS_SERVICE_KEY, AGENT_READER_PASSWORD
```

**Example `backend\.env` for the 3-machine demo** (values in `<...>` are yours):
```ini
GAIA_ENV=dev                                  # use prod only for a real deployment (§16)
DATABASE_URL=postgresql+psycopg://postgres:<PG_PASSWORD>@127.0.0.1:5432/gaia
AGENT_READER_PASSWORD=<random-password-for-the-read-only-role>
JWT_SECRET=<48+ random characters>
ADMIN_USERNAME=admin
ADMIN_PASSWORD_HASH='<argon2 hash from above>'
OTP_TTL_MINUTES=10

AGENTS_BASE_URL=http://<AGENTS_PC_IP>:8010
AGENTS_SERVICE_KEY=<random key — same value as GAIA_SERVICE_KEY on the agents PC>
AGENT_REQUEST_TIMEOUT_S=240

EMBEDDING_PROVIDER=llamacpp                   # fake = deterministic test vectors, development only
EMBEDDING_BASE_URL=http://127.0.0.1:11436/v1
EMBEDDING_MODEL=embeddinggemma-300m           # must equal the -Alias of start_embedding.ps1
EMBEDDING_DIM=768
EMBEDDING_DOC_PREFIX="title: none | text: "
EMBEDDING_QUERY_PREFIX="task: search result | query: "

DEVICE_REQUIRE_KEY=true
MQ_WARMUP_SECONDS=120
SESSION_GAP_MINUTES=10
WINDOW_MINUTES=5
WINDOW_GRACE_SECONDS=90
RAW_RETENTION_DAYS=30
FARM_TIMEZONE=Asia/Kolkata
SCHEDULER_ENABLED=true
```
Keep the two embedding prefixes **quoted** — the trailing space matters.

### 4.3 Create the schema, views and the read-only role

```powershell
.venv\Scripts\python -m scripts.init_db                              # uses AGENT_READER_PASSWORD from .env
# or:  .venv\Scripts\python -m scripts.init_db --reader-password "<password>"
```
It is idempotent: it creates the extensions, 18 tables, indexes (HNSW + GIN), the five `agent_*_v` views and the role `gaia_agent_reader`
(SELECT on those views only, 5 s statement timeout, read-only transactions, 5 connections). Re-run it after changing the reader password.

### 4.4 Optional: demo data

```powershell
.venv\Scripts\python -m scripts.seed_dev                  # 3 days of SYNTHETIC data, fake embeddings, prints the device key
.venv\Scripts\python -m scripts.seed_dev --days 2 --step 5
.venv\Scripts\python -m scripts.seed_dev --real-embeddings   # use the configured embedding server (start it first, §4.5)
```
Creates farmer **`demo` / `demo1234`**, a farm, rover `rover-01` and synthetic data with a gas spike and a Wi-Fi gap. The data is clearly synthetic; do not present it as field data.

### 4.5 The embedding model (hosted with the backend)

1. Download a llama.cpp release (`llama-server.exe`) and an embedding GGUF, for example **EmbeddingGemma-300M** from the Hugging Face repo `ggml-org/embeddinggemma-300M-GGUF`
   (pick a `Q8_0` or `Q4_0` file). Nothing is downloaded automatically.
2. Start it in **its own window** (the script runs in the foreground):
```powershell
cd E:\GAIA-FInal\backend
.\scripts\start_embedding.ps1 -Model C:\models\embeddinggemma-300M-Q8_0.gguf -LlamaServer C:\llama.cpp\llama-server.exe
# defaults: -Port 11436  -Alias embeddinggemma-300m  -Ctx 2048   (llama-server --embeddings)
```
3. In `.env`: `EMBEDDING_PROVIDER=llamacpp`, `EMBEDDING_BASE_URL=http://127.0.0.1:11436/v1`, `EMBEDDING_MODEL=embeddinggemma-300m`, `EMBEDDING_DIM=768`, and the two prefixes above.
4. **If you change the embedding model** (or switch from `fake` to a real model), re-embed existing chunks:
```powershell
& "E:\Program Files\PostgreSQL\18\bin\psql.exe" -h 127.0.0.1 -U postgres -d gaia -c "UPDATE knowledge_chunks SET embed_status='pending', embedding=NULL;"
```
The scheduler then re-embeds them within a few minutes. Vectors from different models are never mixed (each chunk stores its model name; the agents only compare vectors of the same model).
The model must output **768** dimensions (EmbeddingGemma does); the backend refuses any other size.

### 4.6 Start the backend

```powershell
cd E:\GAIA-FInal\backend
.venv\Scripts\uvicorn app.main:app --host 0.0.0.0 --port 8000
```
Check: <http://localhost:8000/api/v1/health> → `{"status":"ok"}`. Interactive API docs: <http://localhost:8000/docs>.
The background scheduler (windows, coverage, sessions, chunks, embeddings, daily rollup) starts automatically (`SCHEDULER_ENABLED=true`, the default).

### 4.7 Windows firewall (phone, rover and agents must reach the backend)

Run **PowerShell as Administrator**:
```powershell
New-NetFirewallRule -DisplayName "GAIA backend 8000" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow -Profile Private
ipconfig        # note your Wi-Fi IPv4 address = <BACKEND_IP> (used by the phone, the rover sketch and the agents' GAIA_BACKEND_URL)
```
Make sure the Wi-Fi network is marked **Private** (Windows blocks inbound connections on "Public" networks).

---

## 5. Letting the agents machine reach PostgreSQL

Skip this section if the agents run on the same machine as PostgreSQL (use `127.0.0.1`). Otherwise, on the **backend PC** (Option A database on port 5432):

1. **Listen on the network** — edit `E:\Program Files\PostgreSQL\18\data\postgresql.conf`:
   ```
   listen_addresses = '*'          # or your PC's Wi-Fi IP
   ```
2. **Allow only the agents machine to log in as the reader role** — add to `E:\Program Files\PostgreSQL\18\data\pg_hba.conf` (use the agents PC's real IP):
   ```
   host    gaia    gaia_agent_reader    <AGENTS_PC_IP>/32    scram-sha-256
   ```
3. **Restart PostgreSQL** (Services → *postgresql-x64-18* → Restart, or `pg_ctl restart`).
4. **Firewall** (PowerShell as Administrator), restricted to the agents machine:
   ```powershell
   New-NetFirewallRule -DisplayName "GAIA Postgres for agents" -Direction Inbound -Protocol TCP -LocalPort 5432 -RemoteAddress <AGENTS_PC_IP> -Action Allow -Profile Private
   ```
5. **Test from the agents PC** (requires `psql`, or use Python):
   ```powershell
   psql "postgresql://gaia_agent_reader:<AGENT_READER_PASSWORD>@<BACKEND_IP>:5432/gaia" -c "SELECT count(*) FROM agent_sensor_windows_v;"
   psql "postgresql://gaia_agent_reader:<AGENT_READER_PASSWORD>@<BACKEND_IP>:5432/gaia" -c "SELECT * FROM users LIMIT 1;"     # must say: permission denied
   ```
The first must work, the second **must be refused**. Whoever holds the agents folder also holds this credential — use only this low-privilege role and rotate the password afterwards.

---

## 6. Machine 2 — Agents and the AI models

### 6.1 Python environment

```powershell
cd E:\GAIA-FInal\agents
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env
notepad .env                     # see §7 for the AI-model variables
```

### 6.2 Download the model files (≈3 GB; only when you run this)

```powershell
pip install -U "huggingface_hub[cli]"
.\scripts\setup_models.ps1 -ListOnly          # shows the files in the repo; confirm a *Q4_K_M*.gguf and an mmproj*.gguf exist
.\scripts\setup_models.ps1                    # downloads into agents\models\
# other repo / quantisation:   .\scripts\setup_models.ps1 -Repo <hf-repo> -Quant Q4_K_M
```
The default repo name `Qwen/Qwen3-VL-4B-Instruct-GGUF` is **unverified** — GGUF repositories move. If the script cannot find files, download two files manually from the model page into `agents\models\`:
the **Q4_K_M `.gguf`** of Qwen3-VL-4B-Instruct and its **`mmproj*.gguf`** (the vision projector, needed for photo diagnosis). Do not alter weights or quantisation.

### 6.3 Start the model server (llama.cpp)

```powershell
.\scripts\start_llama.ps1 -LlamaServer "C:\llama.cpp\llama-server.exe"             # GPU: all layers (-GpuLayers 99)
.\scripts\start_llama.ps1 -LlamaServer "C:\llama.cpp\llama-server.exe" -GpuLayers 0   # CPU only (slow, works)
# options: -Model <gguf> -MmProj <gguf> -Port 11435 -Context 8192 -WaitSeconds 180
```
It starts `llama-server` hidden with `--jinja` (native tool calling) and `--mmproj` (vision), writes `.run\llama.pid` and `.run\llama.log(.err)`, and waits for `/health`.
Equivalent manual command:
```powershell
C:\llama.cpp\llama-server.exe -m agents\models\<Qwen3-VL-4B-Instruct-Q4_K_M>.gguf --mmproj agents\models\<mmproj>.gguf --host 127.0.0.1 --port 11435 --jinja -c 8192 -ngl 99
```
Check: `curl.exe http://127.0.0.1:11435/health` → `{"status":"ok"}`.
(If the model server runs on a *different* machine than the agents, use `--host 0.0.0.0` and point `GAIA_LLM_PRIMARY_BASE_URL` at it.)

### 6.4 Start the agents

```powershell
.\scripts\start_agents.ps1                    # background; PID in .run\agents.pid, log in .run\agents.log
.\scripts\start_agents.ps1 -Foreground        # run in this window (see errors live)
# options: -Port 8010 -BindHost 0.0.0.0
.\scripts\status.ps1                          # concise status, never prints keys
.\scripts\stop.ps1                            # stop the agents; add -Llama to also stop llama-server (only processes this folder started)
```
Start order is not critical: if llama-server comes up later, Agent A becomes ready by itself within ~15 seconds.
Manual alternative: `.venv\Scripts\python -m uvicorn gaia_agents.main:app --host 0.0.0.0 --port 8010`

### 6.5 Check

```powershell
$K = "<GAIA_SERVICE_KEY>"
curl.exe http://localhost:8010/health                                         # open endpoint: {"status":"ok",...}
curl.exe -H "Authorization: Bearer $K" http://localhost:8010/capabilities     # JSON: llm.primary.available, farm_db.connected, embeddings...
curl.exe http://localhost:8010/capabilities                                   # must be 401
```
Expected for a healthy install: `llm.primary.available=true`, `farm_db.connected=true`, `telemetry_sql=true`, `embeddings.available=true` (needs the backend + embedding server), `vision.available=true`.

---

## 7. AI model configuration reference

All of these go in **`agents\.env`** (read at start-up; restart the agents after editing). Lines starting with `#` are ignored — **comment/uncomment keys to switch a provider off/on**.

### 7.1 Primary model — local Qwen3-VL via llama.cpp (chat, tool calling, vision)

| Variable | Default | What to set |
|---|---|---|
| `GAIA_LLM_PRIMARY_BASE_URL` | `http://127.0.0.1:11435/v1` | address of `llama-server` (OpenAI-compatible `/v1`) |
| `GAIA_LLM_PRIMARY_MODEL` | `Qwen3-VL-4B-Instruct-Q4_K_M` | only a label for llama-server; any string works |
| `GAIA_LLM_PRIMARY_API_KEY` | `sk-no-key` | leave as is unless you start llama-server with `--api-key` |
| `GAIA_LLM_TIMEOUT_S` | `180` | raise on slow CPUs (e.g. `400`) |
| `GAIA_LLM_HEALTH_TTL_S` | `15` | how often model health is re-checked (auto-recovery) |
| `GAIA_VLM_BASE_URL`, `GAIA_VLM_MODEL` | *(unset → same as primary)* | optional separate server for photo diagnosis |

### 7.2 Fallback model — Google Gemini (optional)

| Variable | What to set |
|---|---|
| `GAIA_GEMINI_API_KEY` | your key from Google AI Studio. **Never paste it into chat/source code/Git.** |
| `GAIA_GEMINI_MODEL` | an exact model id that exists for your key. **There is no default** — the code never hard-codes a model. |
| `GAIA_GEMINI_ALLOW_FARM_CONTEXT` | `false` (default): once any farm data is in a turn, Gemini is never called. `true` allows farm numbers to reach Google — see the privacy note below. |

List the models available to your key to pick a valid id (the endpoint is Google's public REST API; confirm in Google's current docs if it changes):
```powershell
$env:G = Read-Host "Gemini key"        # typed locally, not stored
Invoke-RestMethod "https://generativelanguage.googleapis.com/v1beta/models?key=$env:G" | Select -Expand models | Select name,displayName
Remove-Item Env:G
```
Use the `name` without the `models/` prefix as `GAIA_GEMINI_MODEL`.

**Privacy rule of the design:** farm questions (anything that used the farm tools) are *never* sent to Gemini unless you set `GAIA_GEMINI_ALLOW_FARM_CONTEXT=true`. The photo second opinion sends the **image only**. Free-tier Gemini terms may let the provider use prompts to improve its products — do not enable farm-context for real farmers' data without understanding that.

### 7.3 Choosing how the two models are used — `GAIA_LLM_ROUTER_MODE`

| Mode | Behaviour | Use when |
|---|---|---|
| `primary_with_fallback` *(default)* | Qwen first; Gemini only if Qwen is down **and** the turn has no farm data | normal; requires the Gemini variables for the fallback to work |
| `primary_only` | Qwen only | fully local, no cloud at all |
| `fallback_only` | Gemini only | no local GPU; farm questions will be *unavailable* unless `GAIA_GEMINI_ALLOW_FARM_CONTEXT=true` |
| `none` | no model | testing the "unavailable" behaviour |

Recommended starting point: `primary_with_fallback` with the Gemini variables **left commented out** (= effectively local-only), then add Gemini when you want a backup.
Which model should be primary is a matter for a small test set with known answers — the router makes it a one-line change.

### 7.4 Translation — `GAIA_TRANSLATE_PROVIDERS` (ordered; a provider without its key is skipped)

```ini
GAIA_TRANSLATE_PROVIDERS=azure,google,gemini,qwen
# Azure AI Translator (free tier F0 exists; check current limits)
AZURE_TRANSLATOR_KEY=<key>
AZURE_TRANSLATOR_REGION=<region, e.g. centralindia>
# Google Cloud Translation
GOOGLE_TRANSLATE_API_KEY=<key>
# Bhashini (add "bhashini" to the list above to use it; needs registration)
BHASHINI_USER_ID=<id>
BHASHINI_API_KEY=<key>
# "gemini" reuses GAIA_GEMINI_API_KEY / GAIA_GEMINI_MODEL; "qwen" reuses the local llama-server
GAIA_TRANSLATE_CACHE_TTL_S=21600
```
How it works: English passes through; Hindi/Marathi/Tamil/Kannada is translated to English before the agent runs, and the short advice text is translated back. Numbers, units and names are protected by placeholders and
**numeric notes never go through translation** (they come from templates). If every provider fails, the answer is given in English with a warning. Quickest zero-cost start: `GAIA_TRANSLATE_PROVIDERS=qwen`
(works for Hindi/Marathi reasonably; weaker for Tamil/Kannada) or add a Gemini key and use `gemini,qwen`.
Quick test:
```powershell
curl.exe -X POST http://localhost:8010/internal/v1/translate -H "Authorization: Bearer <KEY>" -H "Content-Type: application/json" -d "{\"texts\":[\"आज माती किती ओलसर आहे?\"],\"source\":\"auto\",\"target\":\"en\"}"
```

### 7.5 Web search, policy, weather, shops

| Variable | Default | Notes |
|---|---|---|
| `GAIA_SEARCH_PROVIDER` | `ddgs` | keyless DuckDuckGo library (works without a key; rate limits apply). `tavily` + `TAVILY_API_KEY` for a keyed provider. |
| `TAVILY_API_KEY` | – | only if `GAIA_SEARCH_PROVIDER=tavily` |
| *(none)* | – | **Weather** uses Open-Meteo and **nearby shops** uses OpenStreetMap Overpass: no keys, internet required. |

`policy_search`, `weather` and `nearby_shops` need the farm's **state/district and latitude/longitude** — set them in the app: Profile → farm details (or `PATCH /api/v1/me`).

### 7.6 Optional image classifier (ConvNeXt hook)

`GAIA_VISION_CLASSIFIER_PATH=<folder of a Hugging Face image-classification checkpoint>` and `pip install torch transformers` in the agents venv. Disabled when unset (default). The earlier ConvNeXt checkpoints are **not** part of this project folder.

### 7.7 Limits

`GAIA_TOOL_TIMEOUT_S=45`, `GAIA_MAX_TOOL_ROUNDS=4`, `GAIA_REQUEST_TIMEOUT_S=240`, `GAIA_MAX_UPLOAD_MB=12`, `GAIA_DB_STATEMENT_TIMEOUT_MS=5000`, `GAIA_DB_POOL_SIZE=3`, `GAIA_DB_ROW_CAP=2000`.
On a CPU-only machine raise `GAIA_LLM_TIMEOUT_S` and `GAIA_TOOL_TIMEOUT_S`, and make sure the backend's `AGENT_REQUEST_TIMEOUT_S` is larger than the agents' `GAIA_REQUEST_TIMEOUT_S`.

### 7.8 Example `agents\.env`

```ini
GAIA_SERVICE_KEY=<same random key as the backend's AGENTS_SERVICE_KEY>
GAIA_FARM_DATABASE_URL=postgresql+psycopg://gaia_agent_reader:<AGENT_READER_PASSWORD>@<BACKEND_IP>:5432/gaia
GAIA_BACKEND_URL=http://<BACKEND_IP>:8000

GAIA_LLM_ROUTER_MODE=primary_with_fallback
GAIA_LLM_PRIMARY_BASE_URL=http://127.0.0.1:11435/v1
GAIA_LLM_PRIMARY_MODEL=Qwen3-VL-4B-Instruct-Q4_K_M
GAIA_LLM_TIMEOUT_S=180
# GAIA_GEMINI_API_KEY=
# GAIA_GEMINI_MODEL=
GAIA_GEMINI_ALLOW_FARM_CONTEXT=false

GAIA_TRANSLATE_PROVIDERS=gemini,qwen
GAIA_SEARCH_PROVIDER=ddgs
```

---

## 8. Machine 3 — The Android app

### 8.1 One-time toolchain setup (needed to build/run on a phone)

```powershell
flutter doctor -v                          # shows what is missing
```
The development laptop's `JAVA_HOME` points to a missing folder (`E:\java`), which breaks Android builds. Fix: install **Android Studio** (it bundles a JDK 17) or a JDK 17, then either
```powershell
flutter config --jdk-dir "C:\Program Files\Android\Android Studio\jbr"       # your actual JDK folder
# or set JAVA_HOME for your user:  [Environment]::SetEnvironmentVariable("JAVA_HOME","C:\Program Files\Android\Android Studio\jbr","User")
flutter doctor --android-licenses          # accept the Android SDK licenses
```
Enable **Developer options → USB debugging** on the phone, connect it, and confirm with `flutter devices`.

### 8.2 Run and test

```powershell
cd E:\GAIA-FInal\frontend
flutter pub get
flutter analyze                            # expected: No issues found
flutter test                               # expected: 137 tests pass
flutter run -d <device-id> --dart-define=GAIA_BASE_URL=http://<BACKEND_IP>:8000   # debug build on physical phone
flutter build apk --release                # → build\app\outputs\flutter-apk\app-release.apk  (strict HTTPS by default)
```

### 8.3 Point the app at your backend

Build-time option: pass `--dart-define=GAIA_BASE_URL=http://<BACKEND_IP>:8000` (e.g. `http://192.168.0.247:8000`).
Or on the **sign-in screen** open the server-address sheet (settings control on that screen) and enter `http://<BACKEND_IP>:8000`.
Defaults: Android emulator `http://10.0.2.2:8000` (already the default). The phone and the backend must be on the same private Wi-Fi network; plain HTTP is permitted in **debug** builds only (`android/app/src/debug/AndroidManifest.xml`), while release builds keep Android HTTPS cleartext protections strict. Run `backend\scripts\configure_lan_firewall.ps1 -SetPrivate` from an elevated PowerShell prompt to open TCP `8000` on the Private profile only.

### 8.4 Admin SMS (Android only)

When the admin presses **Send OTP**, the app opens the phone's default SMS app with the number and message prefilled; **tap Send**. The phone needs a SIM and a default SMS app. If it cannot open, the panel says so and keeps the request pending ("resend" generates a new code).

---

## 9. First-run walkthrough

1. **Start** Postgres → embedding server (optional) → backend → llama-server → agents (§4–§6). Check `/api/v1/capabilities` (Home → system-status chips in the app).
2. **Sign up a farmer** in the app: *Sign up* → name, phone, **language** → "waiting for approval".
3. **Approve as admin** (app bar → *Admin* → admin username/password from `backend\.env`): *Pending requests* → **Send OTP** → SMS app opens → tap send.
4. The farmer enters the **6-digit code** (valid 10 minutes, 5 attempts), chooses a **username** (starts with a letter) and a **password** → logged in. Forgot-password reuses the same flow.
5. **Register the rover** (Admin → *Register rover* → pick the farmer, name it). The panel shows **two keys once**: the **device key** (rover → backend) and the **control key** (phone → rover driving). Copy both (reveal/copy buttons).
6. Put both keys into the rover sketch (§10), flash it, power the rover on the same Wi-Fi. Within seconds the Home tab shows the rover online and the Rover tab shows the camera preview.
7. In the app set **Profile → farm details** (state, district, latitude, longitude) so weather, policy and shop tools work, and choose language/theme.
8. In the **Rover tab**: switch **MQ5/MQ6** on (wait 120 s warm-up) and the **Soil** switch **on only when the probe is in the soil**.
9. **Ask tab**: try *"What was my average soil moisture yesterday?"*, *"Is there any subsidy for drip irrigation?"*, *"Will it rain tomorrow?"*. **Diagnose tab**: photograph a leaf.

---

## 10. The rover (firmware)

> The sensor/camera code comes from your tested sketches. **The edited sketches have not been compiled here and the drive code has never run on hardware.** Follow the bring-up order at the end of this section.

Files: `firmware\nano_controller\nano_controller.ino`, `firmware\esp32cam_rover\esp32cam_rover.ino`, and `firmware\README.md`.

### 10.1 Arduino IDE setup
- Install the **Arduino-ESP32 core 3.x** (Boards Manager: "esp32 by Espressif") and the **DHT sensor library** (Adafruit; install its dependency "Adafruit Unified Sensor" if asked).
- Nano: Board *Arduino Nano*, processor *ATmega328P (Old Bootloader)* if upload fails with the new one.
- ESP32-CAM: Board **AI Thinker ESP32-CAM**, **PSRAM: Enabled**; if the sketch is too large choose Partition Scheme *Huge APP (3MB No OTA)*.

### 10.2 Edit the constants

**Nano** (`nano_controller.ino`, top): confirm the motor pins match your wiring (my assumption):
```
ENA=D5  IN1=D4  IN2=D8   |   ENB=D9  IN3=D12  IN4=A5      LEFT_INVERT / RIGHT_INVERT = flip a motor that spins backwards
```
Remove the ENA/ENB jumpers on the L298N; power the motors from their own battery; join all grounds.

**ESP32-CAM** (`esp32cam_rover.ino`, top):
```cpp
const char* WIFI_SSID        = "<your Wi-Fi or hotspot name>";
const char* WIFI_PASSWORD    = "<password>";
const char* BACKEND_BASE_URL = "http://<BACKEND_IP>:8000";     // the backend PC's Wi-Fi IPv4 address, NOT 127.0.0.1
const char* DEVICE_KEY       = "<device key from Admin → Register rover>";
const char* CONTROL_KEY      = "<control key from Admin → Register rover>";
```
Wiring: Nano D11(TX) → 1k/2k divider → ESP32 GPIO13(RX); ESP32 GPIO14(TX) → Nano D10(RX); common GND. **No microSD card** (GPIO13/14 are shared).

### 10.3 Flash
- **Nano:** connect USB, select the port, Upload.
- **ESP32-CAM:** connect the USB-serial adapter (5 V, GND, TX→U0R, RX→U0T), **short GPIO0 to GND**, press reset, Upload, then **remove the GPIO0 jumper** and press reset.
- Serial Monitor at **115200** baud. Expected: `Camera initialized in RGB565 mode`, `Frame buffers: 1`, `Wi-Fi connected`, `Telemetry POST HTTP code: 200`, `Drive control server started on port 82`, and **no** `FB-SIZE` messages.

### 10.4 Bring-up order (do not skip)
1. **Compile both sketches** — send me any error verbatim.
2. **Nano alone on USB, wheels lifted**, Serial Monitor at 115200 with "Newline": send `D120,120` (both wheels forward), then `S`. Wrong direction → flip `LEFT_INVERT`/`RIGHT_INVERT`.
3. Stop sending after `D120,120` → motors must stop after ≈0.7 s (failsafe).
4. Hold a hand 15 cm in front, send `D120,120` → forward refused; send `OBS=30` and repeat; reverse must still work.
5. **ESP32 + Nano together:** `curl.exe -H "X-Control-Key: <control key>" http://<ROVER_IP>:82/api/state`, then
   `curl.exe -X POST -H "X-Control-Key: <control key>" -H "Content-Type: application/json" -d "{\"throttle\":0.5,\"steer\":0}" http://<ROVER_IP>:82/api/drive`. A wrong key must return 401.
6. Switch MQ-5 on from the app; the Nano's reported flag changes and readings are stored after the 120 s warm-up.
7. Drive from the app; release the joystick or close the app → the rover must stop within ≈0.5 s.

The rover's IP is shown in the serial log; the backend also records it (the app learns it from `/rover/status`).

---

## 11. Running without the rover (simulator)

Posts frames like the firmware, honours the switch state the backend returns (including MQ warm-up), answers capture requests and uploads sample JPEGs.
```powershell
cd E:\GAIA-FInal\backend
.venv\Scripts\python -m scripts.rover_simulator --base-url http://127.0.0.1:8000 --device-key <DEVICE_KEY>
# options: --hz 1.0   --duration 600 (seconds, 0 = until Ctrl-C)   --scenario normal|gas|dry   --image path\to\leaf.jpg
```
Use `--scenario gas` to produce a gas spike (an *event* chunk and a Home gas note), `--scenario dry` for dry soil. The device key of the seeded rover is printed by `seed_dev`; for a new rover use Admin → Register rover.
The simulator cannot test driving, the obstacle stop or the real camera.

---

## 12. Verification checklist and smoke tests

### 12.1 Automated tests
```powershell
cd E:\GAIA-FInal\backend   ; .venv\Scripts\python -m pytest -q     # 125 pass; needs PostgreSQL + pgvector (dev cluster or TEST_DATABASE_URL)
cd E:\GAIA-FInal\agents    ; .venv\Scripts\python -m pytest -q     # 255 pass; DB tests use the backend dev cluster on :54329
cd E:\GAIA-FInal\frontend  ; flutter analyze ; flutter test        # no issues; 137 pass
```

### 12.2 Integration scripts (real database / real HTTP servers)
```powershell
# agents' real provider vs the backend's real views (needs the dev cluster seeded; ground truth recomputed from raw rows)
cd E:\GAIA-FInal\agents ; .venv\Scripts\python ..\docs\integration_checks\integration_views.py       # expect: 18/18 checks passed
# real HTTP servers (start backend :8000 and agents :8010 first with matching keys; edit the key/URLs at the top of the script)
cd E:\GAIA-FInal\agents ; .venv\Scripts\python ..\docs\integration_checks\integration_http.py          # expect: 28/28 checks passed
```
The scripts contain development defaults (reader password `gaia_reader_dev`, admin `admin`/`adminpass`, key `integration-test-key`); adjust them if your `.env` differs.

### 12.3 Manual smoke tests (PowerShell)
```powershell
$B = "http://<BACKEND_IP>:8000" ; $A = "http://<AGENTS_IP>:8010" ; $K = "<AGENTS_SERVICE_KEY>"

# backend alive, then login as the demo farmer
Invoke-RestMethod "$B/api/v1/health"
$tok = (Invoke-RestMethod -Method Post "$B/api/v1/auth/login" -ContentType application/json -Body '{"identifier":"demo","password":"demo1234"}').access_token
$H = @{ Authorization = "Bearer $tok" }

Invoke-RestMethod "$B/api/v1/home" -Headers $H | ConvertTo-Json -Depth 6                 # tiles + note
Invoke-RestMethod "$B/api/v1/sensors/humidity/series?range=last_days:3" -Headers $H | ConvertTo-Json -Depth 4
Invoke-RestMethod "$B/api/v1/capabilities" -Headers $H | ConvertTo-Json -Depth 8        # backend + agents readiness

# embedding endpoint (service key): expect dim 768
Invoke-RestMethod -Method Post "$B/internal/v1/embed" -Headers @{Authorization="Bearer $K"} -ContentType application/json -Body '{"texts":["soil moisture"],"kind":"query"}' | Select model,dim

# ask the assistant through the backend (can take tens of seconds on CPU)
Invoke-RestMethod -Method Post "$B/api/v1/chat" -Headers $H -ContentType application/json -TimeoutSec 400 `
  -Body '{"message":"What was my average humidity yesterday?"}' | ConvertTo-Json -Depth 10
# streamed version (stage events):  curl.exe -N -X POST "$B/api/v1/chat/stream" -H "Authorization: Bearer $tok" -H "Content-Type: application/json" -d "{\"message\":\"hello\"}"
```
**Expected without a model:** `status = unavailable`, `reason = text_llm_unavailable`, no numbers. **Expected with the model running:** `status = ok`, a `display` block with a headline, notes, a chart and badges, and `observations` whose numbers match the database.

### 12.4 What "healthy" looks like
Home → system-status chips all green: Agents, Backend DB, Embeddings, Qwen, Database, Search (needs embeddings), Web, Translate, Weather, Shops (Gemini only if configured).

---

## 13. Daily operation

**Start order (any order works, this is the cleanest):** PostgreSQL → embedding server → backend → llama-server → agents → app → rover.

```powershell
# backend PC
cd E:\GAIA-FInal\backend
.\scripts\start_embedding.ps1 -Model <gguf> -LlamaServer <exe>        # own window
.venv\Scripts\uvicorn app.main:app --host 0.0.0.0 --port 8000          # own window
# agents PC
cd E:\GAIA-FInal\agents
.\scripts\start_llama.ps1 -LlamaServer <exe> ; .\scripts\start_agents.ps1 ; .\scripts\status.ps1
```
**Stop:** `Ctrl+C` in the backend and embedding windows; `.\scripts\stop.ps1 -Llama` on the agents PC; `.\scripts\dev_postgres.ps1 -Action stop` for the dev cluster.

**Logs:** agents `agents\.run\agents.log`, `llama.log`, `llama.log.err`; backend prints to its console; rover serial monitor at 115200.

**Reset the dev database** (destroys the dev data): stop the backend, `.\scripts\dev_postgres.ps1 -Action stop`, delete `backend\.devpg`, then start it again and re-run `init_db` and `seed_dev`.
**Change the read-only role password:** edit `AGENT_READER_PASSWORD`, re-run `python -m scripts.init_db`, update `GAIA_FARM_DATABASE_URL` on the agents PC, restart the agents.
**Re-embed everything** after changing the embedding model: the `UPDATE knowledge_chunks ...` statement in §4.5.
**Delete a rover/user:** Admin panel (disable user); there is no hard-delete UI.

---

## 14. Changes you must make / things to verify first

| # | Item | Why / what to do |
|---|---|---|
| 1 | **Motor pins** `D5, D4, D8, D9, D12, A5` in `nano_controller.ino` | They are my assumption (they avoid every pin used by your tested wiring). Change to match the real wiring. |
| 2 | **Compile both sketches** and run the §10.4 bring-up | The extended firmware was never compiled; the drive code never ran on the rover. |
| 3 | **`JAVA_HOME` / Android SDK** | Needed for `flutter run` / `flutter build apk` (§8.1). |
| 4 | **Model repo + files** | `Qwen/Qwen3-VL-4B-Instruct-GGUF` is unverified; confirm with `setup_models.ps1 -ListOnly`; you need the Q4_K_M GGUF **and** the mmproj file. |
| 5 | **`GAIA_GEMINI_MODEL`** | No default; set an id from your key's model list, or leave Gemini off. |
| 6 | **Real embedding model** | Replace `EMBEDDING_PROVIDER=fake` (dev only) by a real server (§4.5) before demonstrating semantic search; re-embed afterwards. |
| 7 | **Secrets** | Set strong `JWT_SECRET`, `AGENTS_SERVICE_KEY`, `AGENT_READER_PASSWORD`, `ADMIN_PASSWORD_HASH`; delete `seed_dev` demo account (`demo`/`demo1234`) for real use. |
| 8 | **Network** | Firewall rules (8000 inbound; 5432 only from the agents PC), `listen_addresses`, `pg_hba.conf`; all devices on one Private Wi-Fi/hotspot. |
| 9 | **Farm profile** | Set state/district/latitude/longitude in the app for weather, shops and policy tools. |
| 10 | **Translation provider** | Add at least one (`gemini`, `azure`, `google`) or `qwen`; test with the §7.4 command. Hindi/Marathi/Tamil/Kannada UI text was machine-drafted — have native speakers review it. |
| 11 | **Live-model checks** | Run the §12.3 chat question, a farm question, a policy question and a photo diagnosis once; the live behaviour of Qwen tool calling is the main unverified risk. |
| 12 | **Report and poster** | Compile `deliverables\GAIA_report_overleaf.zip` / `GAIA_poster_overleaf.zip` on Overleaf (they were only statically checked), add the images listed in `report_latex\IMAGES_TO_ADD.md` and `poster_latex\README.md`, fill the yellow placeholders. |

---

## 15. Troubleshooting

| Symptom | Likely cause → fix |
|---|---|
| `pip install` fails on Python 3.14 for a package | use the pinned `requirements.txt`; if a wheel is missing, try Python 3.12 in a fresh venv (unverified) |
| `uvicorn` not recognised | run via the venv: `.venv\Scripts\uvicorn ...` or `.venv\Scripts\python -m uvicorn ...` |
| `init_db`: *could not open extension control file "vector"* | pgvector is not installed for this PostgreSQL version |
| `init_db`: *permission denied to create extension* | use the `postgres` superuser in `DATABASE_URL` |
| `AGENT_READER_PASSWORD is required in prod` | set it in `.env` (required when `GAIA_ENV=prod`) |
| Backend starts but Home shows no data | the rover/simulator is not posting; check the device key and `DEVICE_REQUIRE_KEY`; check the scheduler is on (`SCHEDULER_ENABLED=true`) |
| Windows/chunks never appear | scheduler off, or the rover has been silent; windows close 5 min + 90 s after the data |
| `/api/telemetry` → **401** | wrong `DEVICE_KEY` in the sketch (use the key shown at registration) |
| Agents `/capabilities` → **503** | `GAIA_SERVICE_KEY` not set in `agents\.env` |
| Backend chat → `agents_unreachable` | wrong `AGENTS_BASE_URL`, agents not running, firewall on port 8010, or key mismatch (401) |
| `farm_db.connected=false` | wrong `GAIA_FARM_DATABASE_URL`, `listen_addresses`/`pg_hba.conf`/firewall (§5), wrong reader password |
| `permission denied` when the agents query | `init_db` not run after creating the views, or you used a different role |
| `embeddings.available=false` / answers flagged *partial* | embedding server not running, `EMBEDDING_MODEL` ≠ server alias, wrong dimension, or the agents cannot reach the backend (`GAIA_BACKEND_URL`) |
| Semantic search returns nothing after switching embedding models | chunks still hold the old model's vectors → re-embed (§4.5) |
| `llm.primary.available=false` | llama-server not running/healthy; check `agents\.run\llama.log.err`; wrong `GAIA_LLM_PRIMARY_BASE_URL`; missing mmproj |
| Answers take very long or time out | CPU inference: use `-GpuLayers 99` on a GPU, raise `GAIA_LLM_TIMEOUT_S` and `GAIA_TOOL_TIMEOUT_S`; keep the backend's `AGENT_REQUEST_TIMEOUT_S` larger |
| Tool calls ignored / garbled | llama-server must run with `--jinja`; try a larger model; the planner narrows tools but a 4B model can still err |
| Gemini fallback never used on farm questions | **by design** (privacy block) unless `GAIA_GEMINI_ALLOW_FARM_CONTEXT=true` |
| Gemini error `model_not_found` | `GAIA_GEMINI_MODEL` is not valid for your key (§7.2 list) |
| Translation shows English / a warning | no provider key configured, or the placeholder check failed for all providers |
| Diagnose says unavailable | the vision model/mmproj is not loaded, or the farm DB is down for context (diagnosis alone should still work) |
| Weather/shops say unavailable | farm location not set, or no internet |
| `flutter build apk` fails with Java errors | `JAVA_HOME` (§8.1) |
| App cannot reach the backend | wrong address in the app's server sheet; phone on a different Wi-Fi; backend firewall; Wi-Fi marked Public on the backend PC |
| Admin "Send OTP" does not open SMS | no default SMS app/SIM; the panel shows an error — use resend or enter the code shown for manual sending |
| OTP expired / locked | codes last 10 min and allow 5 attempts; press resend in the admin panel (it generates a new code) |
| Joystick does nothing | the phone is not on the rover's network, wrong control key (401), or `control` is null (no rover frame in the last 2 min) |
| Rover refuses to go forward | obstacle flag set (< stop distance); back away, or change the stop distance in the Rover settings sheet |
| Camera shows stripes / `FB-SIZE` | use the provided sketch (fixed QVGA RGB565, one frame buffer); do not change the frame size after init |
| MQ values missing | warm-up (120 s) not finished, or the switch is off |
| Soil values missing | the **soil switch** is off (it means "probe is in the soil") |
| Temperature/humidity missing | DHT11 read failed (null); check D2 wiring |
| Motors run full speed / wrong direction | remove ENA/ENB jumpers; flip `LEFT_INVERT`/`RIGHT_INVERT` |

---

## 16. Production hardening checklist

- `GAIA_ENV=prod` (disables the fake embedder and automatic schema creation; run `python -m scripts.init_db` yourself).
- Long random `JWT_SECRET`; `ADMIN_PASSWORD_HASH` (not `ADMIN_PASSWORD`); strong `AGENTS_SERVICE_KEY` and `AGENT_READER_PASSWORD`; remove the demo user.
- PostgreSQL: `pg_hba.conf` limited to the agents machine for `gaia_agent_reader`; consider TLS; firewall 5432 to that single address.
- Keys travel in HTTP headers on your local network. For anything beyond a prototype put the services behind TLS (reverse proxy) and a VPN.
- Known accepted limit: the agents' farm filter is enforced in code, not by the database — a compromised agents machine could read all farms' views. Use per-farm credentials or a service in front of the database for hard isolation.
- Keep `GAIA_GEMINI_ALLOW_FARM_CONTEXT=false` unless you accept that farm numbers go to Google.
- Never commit `.env` files (they are git-ignored); rotate keys that were ever pasted anywhere.

---

## 17. Complete environment-variable reference

### 17.1 Backend (`backend\.env`)

| Variable | Default | Purpose |
|---|---|---|
| `GAIA_ENV` | `dev` | `dev` / `test` / `prod` |
| `DATABASE_URL` | dev cluster DSN | `postgresql+psycopg://user:pass@host:5432/db` |
| `AGENT_READER_PASSWORD` | dev default `gaia_reader_dev` (required in prod) | password of role `gaia_agent_reader` |
| `JWT_SECRET` | dev placeholder | signs tokens and derives the rover control key |
| `ADMIN_USERNAME` | `admin` | admin login |
| `ADMIN_PASSWORD_HASH` | – | argon2 hash (preferred) |
| `ADMIN_PASSWORD` | – | plain fallback, used only if no hash |
| `OTP_TTL_MINUTES` | `10` | code lifetime |
| `AGENTS_BASE_URL` | `http://127.0.0.1:8010` | agent service address |
| `AGENTS_SERVICE_KEY` | – | must equal the agents' `GAIA_SERVICE_KEY` |
| `AGENT_REQUEST_TIMEOUT_S` | `240` | gateway timeout |
| `EMBEDDING_PROVIDER` | `llamacpp` | `llamacpp` or `fake` (dev/tests only) |
| `EMBEDDING_BASE_URL` | `http://127.0.0.1:11436/v1` | embedding server |
| `EMBEDDING_MODEL` | `embeddinggemma-300m` | must equal the server alias |
| `EMBEDDING_DIM` | `768` | enforced |
| `EMBEDDING_DOC_PREFIX` / `EMBEDDING_QUERY_PREFIX` | EmbeddingGemma task prefixes | quote them (trailing space) |
| `DEVICE_REQUIRE_KEY` | `true` | require the device key header |
| `DEFAULT_DEVICE_ID` | – | dev fallback device when no key is required |
| `MQ_WARMUP_SECONDS` | `120` | gas readings stored only after this |
| `SESSION_GAP_MINUTES` | `10` | silence that ends a session |
| `WINDOW_MINUTES` / `WINDOW_GRACE_SECONDS` | `5` / `90` | window size and grace |
| `RAW_RETENTION_DAYS` | `30` | raw readings kept |
| `FARM_TIMEZONE` | `Asia/Kolkata` | default farm time zone |
| `SCHEDULER_ENABLED` / `SCHEDULER_INTERVAL_SECONDS` | `true` / `60` | background loop |
| `DATA_DIR` | `./data` | uploads, captures |
| `CORS_ORIGINS` | `*` | allowed origins |
| `CHAT_HISTORY_MESSAGES` | `12` | messages sent to the agents as history |
| `MAX_UPLOAD_MB` | `12` | image upload limit |

### 17.2 Agents (`agents\.env`)

| Variable | Default | Purpose |
|---|---|---|
| `GAIA_SERVICE_KEY` | – (required) | bearer key for every endpoint except `/health` |
| `GAIA_FARM_DATABASE_URL` | – | read-only role DSN (five views only) |
| `GAIA_BACKEND_URL` | – | backend address, used only for query embeddings |
| `GAIA_LLM_ROUTER_MODE` | `primary_with_fallback` | `primary_with_fallback` / `primary_only` / `fallback_only` / `none` |
| `GAIA_LLM_PRIMARY_BASE_URL` | `http://127.0.0.1:11435/v1` | llama-server |
| `GAIA_LLM_PRIMARY_MODEL` | `Qwen3-VL-4B-Instruct-Q4_K_M` | label |
| `GAIA_LLM_PRIMARY_API_KEY` | `sk-no-key` | only if llama-server uses `--api-key` |
| `GAIA_LLM_TIMEOUT_S` / `GAIA_LLM_HEALTH_TTL_S` | `180` / `15` | model timeout / health cache |
| `GAIA_VLM_BASE_URL` / `GAIA_VLM_MODEL` | – | optional separate vision server |
| `GAIA_GEMINI_API_KEY` / `GAIA_GEMINI_MODEL` | – | optional fallback (no default model) |
| `GAIA_GEMINI_ALLOW_FARM_CONTEXT` | `false` | allow farm data to reach Gemini |
| `GAIA_TRANSLATE_PROVIDERS` | `azure,google,gemini,qwen` | ordered; providers without keys are skipped |
| `AZURE_TRANSLATOR_KEY` / `AZURE_TRANSLATOR_REGION` | – | Azure translator |
| `GOOGLE_TRANSLATE_API_KEY` | – | Google Cloud Translation |
| `BHASHINI_USER_ID` / `BHASHINI_API_KEY` | – | Bhashini (add `bhashini` to the list) |
| `GAIA_TRANSLATE_CACHE_TTL_S` | `21600` | translation cache |
| `GAIA_SEARCH_PROVIDER` / `TAVILY_API_KEY` | `ddgs` / – | web search |
| `GAIA_VISION_CLASSIFIER_PATH` | – | optional image-classifier checkpoint folder |
| `GAIA_REQUEST_TIMEOUT_S` / `GAIA_TOOL_TIMEOUT_S` / `GAIA_MAX_TOOL_ROUNDS` | `240` / `45` / `4` | limits |
| `GAIA_MAX_UPLOAD_MB` | `12` | photo size limit |
| `GAIA_DB_STATEMENT_TIMEOUT_MS` / `GAIA_DB_POOL_SIZE` / `GAIA_DB_ROW_CAP` | `5000` / `3` / `2000` | database safety limits |

### 17.3 Rover (edited in the sketch)
`WIFI_SSID`, `WIFI_PASSWORD`, `BACKEND_BASE_URL`, `DEVICE_KEY`, `CONTROL_KEY` (ESP32-CAM); motor pin `#define`s and `LEFT_INVERT` / `RIGHT_INVERT` (Nano).

---

*Related files:* `README.md` (overview), `docs/CONTRACTS.md` (every endpoint and JSON shape), `backend/README.md`, `agents/README.md`, `firmware/README.md`,
`deliverables/RESULTS_MEASURED.md` (what was measured), `deliverables/README.md` (report and poster).
