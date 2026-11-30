# Measured Results (Integrated Baseline & Live Hardware / LAN Verification)

All entries below were observed directly from codebase test suites, live PostgreSQL + llama.cpp services, CUDA Hybrid Agent B execution, and physical ESP32-CAM/Nano rover + Android APK sessions over Wi-Fi LAN.

## 1. Automated & Integration Test Suites (Verified After Consolidation)
- **Backend (`backend/.venv` pytest + PostgreSQL `pgvector`):** **131 passed** across 12 test files (`test_admin`, `test_auth`, `test_chat`, `test_coverage_events`, `test_diagnoses`, `test_embeddings`, `test_ingestion`, `test_notes_home_system`, `test_rover_api`, `test_scenario`, `test_security_migrations`, `test_simulator`).
- **Agents (`agents/.venv` pytest + PostgreSQL RLS views):** **267 passed** across 14 test files (including `test_hybrid_agent_b`, `test_unified_agent_a`, `test_provider_db` with `app.current_farm_id` `set_config` isolation checks).
- **Mobile Application (`frontend` `flutter test` + `flutter analyze`):** **137 passed** across 10 test files, zero analyzer issues (`GAIA-Rover-Android-APK.zip` built cleanly).
- **Combined automated total:** **535 automated tests passed** (plus **18** DB provider checks & **28** live HTTP integration checks).

## 2. Live Model, Retrieval & End-to-End LAN Measurements (29–30 Nov 2026)
- **EmbeddingGemma-300M-Q8_0 (`127.0.0.1:11436`):** L2-normalized 768-dimensional vectors across all **17/17** development chunks in `gaia_dev`; cosine similarity self-rank **1.0000**.
- **Agent A Policy RAG (`Qwen3-VL-4B-Instruct-Q4_K_M`, `-ngl 0`, `:11435`, live Android APK over LAN):**
  - Prompt: `"any latest policy related to onions?"`
  - Latency: **34.3 s** total (`policy_search`: **7,890 ms**), citing **4 official sources** (`desagri.gov.in`, `pmindia.gov.in`, `pib.gov.in`, `apeda.gov.in`) summarizing Operation Greens norms.
- **Agent A Weather Tool Honesty (live Android APK):** **47.4 s**, returned `weather: unavailable · 4 ms · location unknown` cleanly without fabrication.
- **Agent A Multilingual Marathi Round-Trip:** Marathi Devanagari query answered with `[General] [Translated]` badges; Details logged `translation.provider = qwen, translated_in = true`; Marathi localized UI verified (`"language": "mr"`).
- **Hybrid Agent B Standalone CUDA Run (`ConvNeXt-Tiny` 169-class `T=1.1943` + `Qwen3-VL-2B-Instruct-bnb-4bit` QLoRA v2 on RTX 3050 4 GB VRAM):**
  - Sample: `tomato_early_blight_test.jpg` -> **`Tomato___Early_Blight`**, confidence **0.99**, total latency **57.1 s** (`hybrid_mode="hybrid"`).
- **Hybrid Agent B Co-Resident Phone Upload Guardrail (`Screenshot_20261130-012428` / `012534`):**
  - When `Qwen3-VL-4B` chat server stayed resident on 4 GB VRAM / Windows commit limit, `HybridVisionEngine` enforced pre-flight guard `hybrid_vision_unavailable:insufficient_commit_memory`, returned honest `30%` `uncertain` retake guidance (**131.6 s**), and still attached exact PostgreSQL `windows_weighted` telemetry (`280 ms`, Temp mean `28.46°C` n=321, Humidity `51.2%` n=316, Soil `3.83%` n=249, MQ6 `570.0 ADC`) plus **5 university extension citations** (`2,495 ms`).
- **Physical Rover + LAN APK Telemetry:** Live ESP32-CAM QVGA frames, `1 Hz` DHT11/Soil/MQ-6 ingestion (`28.2–29.0°C`, `49–52% RH`, `0.0–38.8%` soil, `570 ADC` MQ-6), switch cards, live HC-SR04 obstacle banners (`11 cm`, `15 cm`, `39 cm` red; `45 cm` amber caution), and virtual joystick UI verified live.
