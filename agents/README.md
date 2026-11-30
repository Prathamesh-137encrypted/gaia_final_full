# GAIA agents

Two stateless REST agents behind one FastAPI service (port **8010**), built to run on a separate machine from the
backend, next to the local models:

| Agent | Endpoint | What it does |
|---|---|---|
| **A – Farm Assistant** | `POST /internal/v1/agent-a/chat` (JSON, or SSE with `Accept: text/event-stream`) | One question box, no mode switch. The agent decides which tools to use (the farmer's own sensor data, coverage, notes, web, government policies, weather, nearby shops – or several in one turn). |
| **B – Visual Agronomy** | `POST /internal/v1/agent-b/diagnose` (multipart: `image` + `payload` JSON) | Photo → VLM diagnosis (phrased as a possibility), uncertainty check, optional farm context + remedy research. Visual evidence and environmental context stay separate. |
| Translation | `POST /internal/v1/translate` | Pluggable translation (Azure / Google / Bhashini / Gemini / local Qwen) with number-safe placeholders. |
| Health | `GET /health` (open), `GET /readiness`, `GET /capabilities` | Truthful per-capability readiness. |

All endpoints except `/health` require `Authorization: Bearer <GAIA_SERVICE_KEY>`. The exact request/response bodies
are in [`../docs/CONTRACTS.md`](../docs/CONTRACTS.md) §6.

## How it works (short)

```
translate-in → plan (which tool groups?) → LLM ⇄ tools (typed calls, validated) → deterministic display → translate-out
```

* **The model never writes SQL.** It emits a typed tool call (`sensor`, `stat`, `range` …). Our code validates it
  against allow-lists, resolves tokens like `day:-1` to timestamps in the farm's timezone, takes `farm_id` from the
  backend's trusted request context, and runs a **fixed, parameterized** query against five read-only views.
* **Numbers are never LLM arithmetic.** Averages are `SUM(sum_value)/SUM(count)` over the 5-minute windows (plus raw
  readings for the open window). Headline, notes and charts are built by code from tool results, from per-language
  templates (en/hi/mr/ta/kn). The LLM only writes a short `advice`, which is number-checked (conflicting sentences are
  dropped), dose-filtered and then translated with numbers/units protected by `⟦n⟧` placeholders.
* **Missing data is explained, not zero-filled.** `off` (switched off by the farmer) ≠ `no_reading` ≠ `offline` ≠ `unknown`.
* **LLM routing:** Qwen3-VL (llama.cpp) first, Gemini as fallback (`GAIA_LLM_ROUTER_MODE`). Once farm data is in a turn,
  Gemini is never used (unless you set `GAIA_GEMINI_ALLOW_FARM_CONTEXT=true`). Health is cached ≤15 s, so the agents
  recover on their own when llama-server restarts. History and tool results survive a provider switch – no tool re-runs.
* **Graceful degradation:** tools ran but the LLM died → `status: partial` with the deterministic numbers and charts;
  embeddings not configured → keyword search still works and the answer is flagged `partial`; farm DB down →
  `unavailable` (diagnosis-only Agent B still works).

## Setup on another machine (Windows / PowerShell)

Requirements: Python **3.13** (`py -3.13`, verified with CUDA/QLoRA + LangGraph stack), network access to the backend machine (Postgres + REST), and local `llama-server.exe` (or Ollama) for Qwen3-VL-4B. On 4 GB VRAM laptops, run Agent A `llama-server` on CPU (`-GpuLayers 0`, default in `scripts\start_llama.ps1`) so GPU VRAM stays reserved for Hybrid Agent B (`ConvNeXt-Tiny` + `Qwen3-VL-2B-Instruct-bnb-4bit` QLoRA via a single GPU semaphore).

```powershell
cd agents
py -3.13 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\pip install -r requirements-hybrid.txt   # CUDA/QLoRA Hybrid Agent B dependencies
copy .env.example .env        # then edit .env  (set GAIA_SERVICE_KEY, GAIA_FARM_DATABASE_URL, hybrid paths)

# 1. Start Qwen3-VL-4B locally (auto-discovers GGUF in models\ or HuggingFace cache; defaults -GpuLayers 0)
.\scripts\start_llama.ps1
.\scripts\start_agents.ps1
.\scripts\status.ps1
.\scripts\stop.ps1 -Llama                 # stops only processes this folder started
```

Start order is not critical: if llama-server comes up later, Agent A becomes ready by itself within ~15 s.

### What you need from the backend owner

1. **`GAIA_SERVICE_KEY`** – the same value as the backend's `AGENTS_SERVICE_KEY`.
2. **`GAIA_FARM_DATABASE_URL`** – the DSN of the read-only role `gaia_agent_reader`. It can `SELECT` only
   `agent_raw_telemetry_v`, `agent_sensor_windows_v`, `agent_sensor_coverage_v`, `agent_rover_sessions_v`,
   `agent_knowledge_chunks_v` (statement timeout 5 s, read-only). Postgres must accept connections from this machine
   (`pg_hba.conf` entry + firewall rule on port 5432). Whoever holds this folder holds this credential: use the
   low-privilege role and rotate it afterwards.
3. **`GAIA_BACKEND_URL`** – for query embeddings only (`POST /internal/v1/embed`). The embedding model lives with the
   backend; the agents never carry or fall back to another embedding model.

### Optional configuration

* **Gemini fallback:** set `GAIA_GEMINI_API_KEY` and `GAIA_GEMINI_MODEL` (pick an id from Google's current model list –
  none is hard-coded). Verify with a real call; this build could not live-test Gemini.
* **Translation:** `GAIA_TRANSLATE_PROVIDERS=azure,google,gemini,qwen` is an ordered list; a provider whose key is
  missing (or commented out) is skipped. Without any provider, answers stay in English and carry a
  `translation_unavailable` warning. Free tiers (check current terms): Azure Translator F0 (2M chars/month), Google
  Cloud Translation (500k chars/month credit). Bhashini needs registration.
* **Search:** `GAIA_SEARCH_PROVIDER=ddgs` (keyless) or `tavily` + `TAVILY_API_KEY`.
* **ConvNeXt classifier (optional):** point `GAIA_VISION_CLASSIFIER_PATH` at a Hugging Face image-classification
  folder and `pip install torch transformers`. Its label is only passed to the VLM as a hint. Disabled by default.

## Tests

```powershell
.venv\Scripts\python -m pytest -q
```

The DB tests need a Postgres with pgvector. By default they use the dev cluster (`postgresql://postgres@127.0.0.1:54329`,
override with `GAIA_TEST_PG_ADMIN_DSN`), create their own throwaway database `gaia_agents_test` from
`tests/sql/schema.sql` (a fixture that mirrors the contract's tables + five views + a read-only role), and **skip**
cleanly if the cluster is unreachable. All LLM, embedding, search, translation and weather/shop traffic is stubbed.

## Known limits

* Local-model quality (Qwen3-VL-4B) for tool selection, Tamil/Kannada and numeric restraint is **unmeasured**; the
  guardrails (typed tools, template numbers, advice validation) exist because small models get these wrong.
* Native-language template wording (hi/mr/ta/kn) was written without a native review – have a speaker check it.
* The Bhashini adapter follows the public pipeline docs but is **not verified against the live service**.
* Weather (Open-Meteo) and shops (OpenStreetMap Overpass) are free public services: availability and OSM coverage of
  agri shops vary. Coordinates are rounded to ~1 km before leaving the machine.
* **Tenant isolation:** `PostgresViewProvider` sets transaction-scoped `SELECT set_config('app.current_farm_id', :farm_id, true)` on every read-only DB transaction and rolls back cleanly before returning pooled connections, failing closed (0 rows) if unset. Because the shared `gaia_agent_reader` role sets the GUC from Engine context, DB-level filtering is defense-in-depth rather than an independent boundary against a compromised Engine host.
* Fallback to Gemini sends the user's question (never sensor data) to Google; see their terms for free-tier data use.
