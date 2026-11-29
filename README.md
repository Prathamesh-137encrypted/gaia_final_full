# GAIA - an end-to-end agentic AI application for farmers

Three independent parts, built from `docs/CONTRACTS.md` (the single interface contract):

| Folder | What | Runs on |
|---|---|---|
| `agents/` | two stateless REST agents (LangGraph), 12 typed tools, Qwen3-VL via llama.cpp with Gemini fallback, translation pipeline, display blocks | the agents machine (models hosted there) |
| `backend/` | FastAPI: accounts and admin-approved OTP, rover ingestion, windows/coverage/sessions/chunks, PostgreSQL + pgvector, embedding endpoint, agents gateway | your machine |
| `frontend/` | Flutter Android app: sign-up/sign-in, Home, Ask, Diagnose, Rover (joystick, obstacle alerts), Profile, Admin; 5 languages | the phone |
| `firmware/` | Nano and ESP32-CAM sketches (from the tested sketches; drive code NOT yet run on hardware) | the rover |
| `deliverables/` | project report (LaTeX), poster (LaTeX), measured results, notes | - |
| `docs/` | `CONTRACTS.md`, `integration_checks/` | - |

```
Rover --telemetry--> BACKEND <--REST/SSE-- Flutter app --drive (direct, port 82)--> Rover
                      |  ^
        REST + key    v  | /internal/v1/embed
                    AGENTS --> llama.cpp (Qwen3-VL) / Gemini fallback;  reads 5 read-only DB views
```

## Run (details in each folder's README and in Appendix E of the report)
1. Backend machine: PostgreSQL + pgvector, `python -m scripts.init_db`, embedding model (`scripts/start_embedding.ps1`), `uvicorn app.main:app --port 8000`.
2. Agents machine: `scripts/setup_models.ps1`, `scripts/start_llama.ps1`, `scripts/start_agents.ps1`, `scripts/status.ps1`.
3. Phone: `flutter run` (needs the Android toolchain); rover: flash `firmware/` (see `firmware/README.md`).

## Status (measured on the development machine)
Backend 125 tests, agents 255 tests, app 137 tests (`flutter analyze` clean), plus integration checks (18 + 28) against real PostgreSQL and real HTTP servers. See `deliverables/RESULTS_MEASURED.md`.
**Not verified:** live Qwen/Gemini behaviour, translation providers, the APK build and on-device behaviour, compiling and running the firmware (drive code never run on the rover), native-speaker review of hi/mr/ta/kn text.