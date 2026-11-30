# GAIA Frontend Integration Contract & Submodule Recovery

## 1. Orphaned `frontend/` Submodule Status & Recovery

In the upstream repository (`main`), `frontend` is tracked as an orphaned gitlink (`160000`, pinned at commit `985fc3b3493324dffb60f6add464e2f901ee327f`) with an empty directory and no `.gitmodules` mapping. Do **not** remove the gitlink (`git rm frontend`) unless intentionally abandoning that pinned Flutter commit.

Once the Flutter repository URL or Git bundle is supplied:

```powershell
# Register the missing .gitmodules entry without disturbing the pinned commit:
git config -f .gitmodules submodule.frontend.path frontend
git config -f .gitmodules submodule.frontend.url <FLUTTER_REPO_URL_OR_BUNDLE>
git submodule sync frontend
git submodule update --init --recursive frontend
```

Until that nested repository is attached locally, Backend and Agentic Engine integration and verification proceed independently without blocking on Flutter.

## 2. Backend HTTP & SSE Surface Consumed by Flutter (`:8000`)

Flutter communicates exclusively with **GAIA Backend (`:8000`)** (never directly with `:8010`, PostgreSQL, or model servers), plus direct LAN control (`http://<rover-ip>:82`) discovered via `/api/v1/rover/status`:

- **System & Readiness:** `GET /api/v1/health`, `GET /api/v1/capabilities`
- **Auth & Profile:** `POST /api/v1/auth/signup-request`, `GET /api/v1/auth/signup-request/{id}`, `POST /api/v1/auth/verify-otp`, `POST /api/v1/auth/complete`, `POST /api/v1/auth/login`, `POST /api/v1/auth/refresh`, `POST /api/v1/auth/reset-request`, `GET /api/v1/me`, `PATCH /api/v1/me`
- **Admin:** `POST /api/v1/admin/login`, `GET /api/v1/admin/overview`, `GET /api/v1/admin/requests`, `POST /api/v1/admin/requests/{id}/send-otp`, `POST /api/v1/admin/requests/{id}/reject`, `GET /api/v1/admin/users`, `POST /api/v1/admin/users/{id}/disable`, `POST /api/v1/admin/devices`
- **Home, Telemetry & Rover:** `GET /api/v1/home`, `GET /api/v1/sensors/{sensor}/series`, `GET /api/v1/rover/status`, `POST /api/v1/rover/toggle`, `POST /api/v1/rover/capture`, `GET /api/v1/rover/preview`
- **Agent A Chat:** `POST /api/v1/chat`, `POST /api/v1/chat/stream` (SSE events: `session`, `stage`, `final`, `error`), `GET /api/v1/chat/sessions`, `GET /api/v1/chat/sessions/{id}`
- **Agent B Crop Diagnosis:** `POST /api/v1/diagnoses` (multipart `image` or `capture_request_id`, optional `crop_hint`, `lat`, `lon`, `actions`, optional `Idempotency-Key` request header to deduplicate retries), `GET /api/v1/diagnoses`, `GET /api/v1/diagnoses/{id}`, `GET /api/v1/diagnoses/{id}/image`
- **Farm Notes:** `GET /api/v1/notes`, `POST /api/v1/notes`

## 3. Backward-Compatible Diagnosis `visual` Schema Extensions

Existing Flutter parsers reading `result.display` and `result.visual` (`is_plant`, `plant`, `health_status`, `diagnosis`, `issue_categories`, `evidence`, `assumptions`, `severity`, `confidence`, `image_quality`, `differential`) continue to work unchanged. When the trained Hybrid Agent B pipeline runs (`GAIA_VISION_MODE=hybrid_local` or `auto` with checkpoints configured), `result.visual` additionally populates optional fields (defaulting safely when absent):

- `raw_observations`: `{leaf_shape, lesion_color, lesion_texture_and_elevation, pattern_location}` grounded directly from pixels before diagnosis.
- `top_candidates`: Top-k calibrated Stage-1 ConvNeXt candidates (`class_id`, `plant`, `condition`, `health_status`, `probability`).
- `is_confused`: `true` when top-1/top-2 probability margin `< 0.20` (causes `health_status="uncertain"`).
- `uncertainty_reason`: Short explanation when quality gate fails, top-1 `< 0.70`, or `is_confused=true`.
- `recommended_capture`: Concrete retake angle/lighting instructions surfaced in `display.follow_ups` / `visual`.
- `hybrid_mode`: `"hybrid"` or `"vlm_only_degraded"` (or `null` when using `llamacpp_vlm` without hybrid wrapper).
