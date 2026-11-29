# IoT Telemetry, Device Events & Media Ingestion Contract

## 1. Telemetry Batch Endpoint

`POST /api/v1/telemetry` (requires `X-Device-Token` or `Authorization: Bearer <device_token>` when `GAIA_DEVICE_AUTH_ENABLED=true`).

### Request Payload

```json
{
  "device_id": "rover_001",
  "batch_id": "batch_001",
  "plot_id": null,
  "mission_id": null,
  "sent_uptime_ms": 120000,
  "sensor_switches": {"dht11": true},
  "readings": [
    {
      "ts": "2026-11-28T10:00:00Z",
      "uptime_ms": 120000,
      "values": {
        "temperature": 28.5,
        "humidity": 72.0,
        "soil_moisture": 41.0,
        "mq5": 120,
        "mq6": 95,
        "distance_cm": 140.0
      },
      "state": {"moving": false, "soil_valid": true}
    }
  ]
}
```

> **Legacy Transition Note:** If older rover firmware still emits `arm_deployed` / `armdeployed`, the Backend ignores it without persisting it or using it in any validation decision. Mechanical arm deployment is no longer part of telemetry acceptance.

### Timestamp Normalization Rules

1. Explicit `ts` (ISO-8601 datetime or epoch seconds/milliseconds) >= `2020-01-01T00:00:00Z` and <= `received_at + 5 minutes`.
2. Uptime reconstruction when `uptime_ms` and `sent_uptime_ms` are supplied (`received_at - (sent_uptime_ms - uptime_ms)`).
3. Live fallback to `received_at` when both `ts` and `uptime_ms` are omitted.

### Duplicate Protection

- Batch-level idempotency via unique `(device_id, batch_id)` in `telemetry_batches`.
- Observation-level idempotency via unique `(device_id, sensor_name, recorded_at)` in `sensor_readings` (`ON CONFLICT DO NOTHING RETURNING id`).

## 2. Centralized Sensor Registry (`app/domain/sensors/registry.py`)

| Canonical Key | Hardware | Unit | Valid Range | Calibration Semantics | RAG |
|---|---|---|---|---|---|
| `temperature` | DHT11 | `°C` | `-10..60` | `dht11-c-v1` (sensor native) | Yes |
| `humidity` | DHT11 | `%` | `0..100` | `dht11-rh-v1` (sensor native) | Yes |
| `soil_moisture` | Capacitive probe | `%` | `0..100` | Firmware calibrated `%` (software collection defaults OFF; filtered by collection state at `recorded_at`, plus `moving` / `soil_valid`) | Yes |
| `soil_moisture_adc` | Capacitive probe (raw) | `ADC` | `0..4095` | Raw uncalibrated ADC | Yes |
| `mq2` | MQ2 | `ADC` | `0..1023` | Raw 10-bit ADC relative index (never auto-converted to ppm) | Yes |
| `mq5` | MQ5 | `ADC` | `0..1023` | Raw 10-bit ADC relative index (never auto-converted to ppm) | Yes |
| `mq6` | MQ6 | `ADC` | `0..1023` | Raw 10-bit ADC relative index (never auto-converted to ppm) | Yes |
| `distance_cm` | HC-SR04 ultrasonic | `cm` | `0..500` | `hcsr04-cm-v1` | No |
| `battery_v` | Voltage divider | `V` | `0..30` | `vdiv-volts-v1` (supported from reference protocol) | No |

## 3. Software-Controlled Sensor Collection & Mobile API

- `GET /api/v1/farms/{farm_id}/devices/{device_id}/sensor-collection`: returns current software collection flags (`soil_moisture`, `mq5`, `mq6`) and transition audit metadata.
- `PATCH /api/v1/farms/{farm_id}/devices/{device_id}/sensor-collection`: updates Backend collection toggles for software-controlled sensors (`soil_moisture` defaults to `false`; `mq5` and `mq6` default to `true`), records deduplicated transition events in `sensor_state_events` with server-generated `effective_at`, `previous_state`, `event_source`, and `sequence_no`.
- Ingestion evaluates each reading against the collection state effective **at the reading's resolved `recorded_at` timestamp** (preserving historical delayed readings captured while collection was ON and discarding readings captured while OFF without storing zeros or null rows).
- **Historical Compatibility Boundary (`devices.collection_control_enabled_at`)**: Pre-existing devices migrated via `0002` receive an activation timestamp so telemetry captured prior to activation preserves legacy ingestion semantics and is never retroactively discarded by `soil_moisture.default_enabled=False`. Newly registered devices receive explicit initial `SensorStateEvent` rows (`soil_moisture: off`, `mq5: on`, `mq6: on`, `event_source: "system_init"`).
- Coverage and aggregation distinguish `recorded`, `off`, `no_reading`, `offline`, `invalid`, and `unknown`, computing coverage percentages strictly over enabled periods.

## 4. Device Heartbeat & Sensor State Events

- `POST /api/v1/devices/{device_id}/heartbeat`: tracks `last_seen_at`, `connection_status`, `uptime_ms`, `battery_pct`, `battery_v`, `firmware_version`, and `rover_state`.
- `POST /api/v1/devices/{device_id}/sensor-events`: records `on`, `off`, `no_reading`, `offline`, `unknown`, `invalid` transitions without synthesizing numeric zeros. Mobile-managed software toggles cannot be overridden by rover switch reports.

## 5. Media Ingestion

- `POST /api/v1/media`: multipart `file` + `farm_id` + optional `plot_id`, `device_id`, `mission_id`, `captured_at`.
- Validates file signatures strictly from magic bytes (JPEG `\xff\xd8\xff`, PNG `\x89PNG\r\n\x1a\n`, MP4 `ftyp` brands).
- Enforces separate configurable size limits (`GAIA_MAX_IMAGE_UPLOAD_MB`, `GAIA_MAX_VIDEO_UPLOAD_MB`).
- Persists binary payloads privately via `MediaStorageProvider`; enqueues video jobs (`media_video_process`) in `agent_jobs`.
