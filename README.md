# GAIA - an end-to-end agentic AI application for farmers

Three independent parts, built from `docs/CONTRACTS.md` (the single interface contract):

| Folder | What | Runs on |
|---|---|---|
| `agents/` | two stateless REST agents (LangGraph), 12 typed tools, Qwen3-VL via llama.cpp with Gemini fallback, translation pipeline, display blocks | the agents machine (models hosted there) |
| `backend/` | FastAPI: accounts and admin-approved OTP, rover ingestion, windows/coverage/sessions/chunks, PostgreSQL + pgvector, embedding endpoint, agents gateway | your machine |
| `frontend/` | Flutter Android app: sign-up/sign-in, Home, Ask, Diagnose, Rover (joystick, obstacle alerts), Profile, Admin; 5 languages | the phone |
| `firmware/` | Nano and ESP32-CAM sketches (from the tested sketches; drive code NOT yet run on hardware) | the rover |
| `deliverables/` | project report (LaTeX), poster (LaTeX), measured results, notes | - |
| `docs/` | `CONTRACTS.md`, [`FRONTEND_INTEGRATION.md`](docs/FRONTEND_INTEGRATION.md), `integration_checks/` | - |

```
Rover --telemetry--> BACKEND <--REST/SSE-- Flutter app --drive (direct, port 82)--> Rover
                      |  ^
        REST + key    v  | /internal/v1/embed
                    AGENTS --> Qwen3-VL-4B (llama.cpp/Ollama) / Gemini fallback + Hybrid Agent B (ConvNeXt + QLoRA); reads 5 RLS-scoped DB views
```

## Run (Python 3.13.7; details in `backend/README.md`, `agents/README.md`, `docs/FRONTEND_INTEGRATION.md`)
1. Backend machine: PostgreSQL + pgvector (`.\scripts\dev_postgres.ps1 -Action start`, native or Docker), `.venv\Scripts\alembic upgrade head`, `.venv\Scripts\python -m scripts.init_db`, embedding model (`scripts/start_embedding.ps1`), `uvicorn app.main:app --port 8000`.
2. Agents machine (Python 3.13): install `requirements.txt` (+ `requirements-hybrid.txt` for CUDA/QLoRA Agent B), `scripts\start_llama.ps1` (defaults to `-GpuLayers 0` on 4 GB VRAM hosts), `scripts\start_agents.ps1`, `scripts\status.ps1`.
3. Phone & submodule recovery: see `docs/FRONTEND_INTEGRATION.md`; rover: flash `firmware/` (see `firmware/README.md`).

## Status (verified on Python 3.13.7 + RTX 3050 4 GB Laptop)
Backend tests, Agents tests (including Ollama/hybrid/RLS suites), `integration_views.py`, `integration_http.py`, live `Backend -> Agent A (Qwen3-VL-4B -ngl 0) -> Postgres`, and live `Backend -> Agent B (ConvNeXt-Tiny + Qwen3-VL-2B QLoRA CUDA)` all verified against isolated Docker PostgreSQL (`gaia-unified-postgres:54329`).
**Remaining external dependencies:** live Flutter Android app build/E2E (awaiting nested `frontend/` repo URL/bundle), live Gemini/Bhashini cloud API credentials, real ESP32/Nano hardware drive testing, and native-speaker review of hi/mr/ta/kn templates.