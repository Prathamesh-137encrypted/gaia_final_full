"""API & Agent Gateway tests covering auth, telemetry, media signatures, and diagnosis orchestration."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
from fastapi.testclient import TestClient

from app.agent_gateway import AgentGatewayClient
from app.container import Container
from app.infrastructure.database.session import create_db_engine, create_test_schema
from app.main import create_app
from app.workers import AgentWorkerTask, MediaWorkerTask
from tests.conftest import make_jpeg_bytes, make_png_bytes, valid_agent_b_payload


def _build_client(test_settings, *, transport: httpx.MockTransport | None = None):
    engine = create_db_engine(test_settings)
    create_test_schema(engine)
    gateway = AgentGatewayClient(
        test_settings,
        async_transport=transport,
        sync_transport=transport,
        max_connect_retries=0,
    )
    container = Container.build(test_settings, engine=engine, agent_gateway=gateway)
    app = create_app(settings=test_settings, container=container)
    return TestClient(app), container


def test_end_to_end_farm_device_telemetry_media_and_rbac(test_settings) -> None:
    client, _ = _build_client(test_settings)

    # 1. Health & sensor registry
    assert client.get("/api/v1/health").status_code == 200
    sensors = client.get("/api/v1/sensors").json()
    assert any(s["key"] == "mq5" and s["unit"] == "ADC" for s in sensors)

    # 2. Authenticate Farmer A and Farmer B via dev-token
    tok_a = client.post(
        "/api/v1/auth/dev-token",
        json={"email": "owner@farm.local", "display_name": "Owner", "preferred_language": "mr"},
    ).json()["access_token"]
    tok_b = client.post(
        "/api/v1/auth/dev-token",
        json={"email": "stranger@farm.local", "display_name": "Stranger"},
    ).json()["access_token"]
    hdr_a = {"Authorization": f"Bearer {tok_a}"}
    hdr_b = {"Authorization": f"Bearer {tok_b}"}

    # 3. Create Farm, Plot, and Register Rover (receiving one-time device token)
    farm = client.post(
        "/api/v1/farms",
        headers=hdr_a,
        json={"name": "Green Valley", "latitude": 18.52, "longitude": 73.85, "timezone": "Asia/Kolkata"},
    ).json()
    farm_id = farm["id"]

    plot = client.post(
        f"/api/v1/farms/{farm_id}/plots",
        headers=hdr_a,
        json={"name": "Plot 1", "crop_name": "Cotton"},
    ).json()
    plot_id = plot["id"]

    dev = client.post(
        f"/api/v1/farms/{farm_id}/devices",
        headers=hdr_a,
        json={"external_device_id": "rover_001", "name": "Rover 001", "default_plot_id": plot_id},
    ).json()
    device_token = dev["device_token"]

    # Unauthorized Farmer B cannot access Farm A's plots/telemetry/collection toggles
    assert client.get(f"/api/v1/farms/{farm_id}/plots", headers=hdr_b).status_code == 403
    assert client.get(f"/api/v1/farms/{farm_id}/telemetry", headers=hdr_b).status_code == 403
    assert client.get(f"/api/v1/farms/{farm_id}/devices/{dev['id']}/sensor-collection", headers=hdr_b).status_code == 403
    assert (
        client.patch(
            f"/api/v1/farms/{farm_id}/devices/{dev['id']}/sensor-collection",
            headers=hdr_b,
            json={"sensors": {"soil_moisture": True}},
        ).status_code
        == 403
    )

    # Default sensor collection has soil_moisture=False, mq5=True, mq6=True
    coll_get = client.get(f"/api/v1/farms/{farm_id}/devices/{dev['id']}/sensor-collection", headers=hdr_a)
    assert coll_get.status_code == 200
    assert coll_get.json()["sensor_collection"] == {"soil_moisture": False, "mq5": True, "mq6": True}

    # 4. Device authentication required for telemetry & heartbeat
    payload = {
        "device_id": "rover_001",
        "batch_id": "api_batch_1",
        "readings": [
            {
                "ts": datetime(2026, 11, 28, 10, 0, 0, tzinfo=timezone.utc).isoformat(),
                "values": {"temperature": 28.5, "humidity": 72.0, "soil_moisture": 41.0, "mq5": 120, "mq6": 95},
            }
        ],
    }
    assert client.post("/api/v1/telemetry", json=payload).status_code == 401
    assert client.post("/api/v1/telemetry", headers={"X-Device-Token": "wrong"}, json=payload).status_code == 401

    # Soil moisture is initially disabled, so only 4 sensors are stored while soil_moisture is discarded
    t_resp = client.post("/api/v1/telemetry", headers={"X-Device-Token": device_token}, json=payload)
    assert t_resp.status_code == 200
    assert t_resp.json()["accepted"] == 4
    assert t_resp.json()["discarded_disabled"] == 1

    # Enable soil_moisture collection via mobile endpoint, then send another soil_moisture reading
    coll_patch = client.patch(
        f"/api/v1/farms/{farm_id}/devices/{dev['id']}/sensor-collection",
        headers=hdr_a,
        json={"sensors": {"soil_moisture": True}},
    )
    assert coll_patch.status_code == 200
    assert coll_patch.json()["sensor_collection"]["soil_moisture"] is True
    assert coll_patch.json()["status"] == "updated"

    t_resp_2 = client.post(
        "/api/v1/telemetry",
        headers={"X-Device-Token": device_token},
        json={
            "device_id": "rover_001",
            "batch_id": "api_batch_2",
            "readings": [
                {
                    "ts": (
                        datetime.fromisoformat(coll_patch.json()["effective_at"]) + timedelta(seconds=1)
                    ).isoformat(),
                    "values": {"soil_moisture": 41.0},
                    "state": {"moving": False, "soil_valid": True},
                }
            ],
        },
    )
    assert t_resp_2.status_code == 200
    assert t_resp_2.json()["accepted"] == 1

    hb_resp = client.post(
        "/api/v1/devices/rover_001/heartbeat",
        headers={"X-Device-Token": device_token},
        json={"connection_status": "online", "battery_pct": 91.0, "uptime_ms": 60000},
    )
    assert hb_resp.status_code == 200

    # Farm telemetry & history endpoints return latest + partial-open summary
    tel_get = client.get(f"/api/v1/farms/{farm_id}/telemetry?hours=720", headers=hdr_a)
    assert tel_get.status_code == 200
    assert len(tel_get.json()["latest"]) == 5

    hist_raw = client.get(f"/api/v1/farms/{farm_id}/history?mode=raw", headers=hdr_a)
    assert hist_raw.status_code == 200
    assert hist_raw.json()["pagination"]["total"] == 5

    # 5. Media ingestion validates magic-byte file signature (rejects spoofed .jpg)
    bad_media = client.post(
        "/api/v1/media",
        headers=hdr_a,
        files={"file": ("spoof.jpg", b"<html>not-a-jpeg-file</html>", "image/jpeg")},
        data={"farm_id": farm_id},
    )
    assert bad_media.status_code == 415

    good_media = client.post(
        "/api/v1/media",
        headers=hdr_a,
        files={"file": ("leaf.png", make_png_bytes(), "application/octet-stream")},
        data={"farm_id": farm_id, "plot_id": plot_id},
    )
    assert good_media.status_code == 201
    media_id = good_media.json()["id"]
    assert good_media.json()["mime_type"] == "image/png"

    # Authorized download works; stranger blocked
    assert client.get(f"/api/v1/farms/{farm_id}/media/{media_id}/content", headers=hdr_a).status_code == 200
    assert client.get(f"/api/v1/farms/{farm_id}/media/{media_id}/content", headers=hdr_b).status_code == 403

    # Video upload queues background job
    mp4_stub = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom"
    vid = client.post(
        "/api/v1/media",
        headers=hdr_a,
        files={"file": ("clip.mp4", mp4_stub, "video/mp4")},
        data={"farm_id": farm_id},
    )
    assert vid.status_code == 201
    assert vid.json()["processing_status"] == "pending"
    media_worker = MediaWorkerTask(session_factory=_.session_factory, storage=_.storage)
    assert media_worker.run_once()["status"] == "completed"
    _.engine.dispose()


def test_diagnosis_gateway_success_partial_idempotency_and_failures(test_settings) -> None:
    calls = {"count": 0, "mode": "ok"}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        assert request.url.path == "/internal/v1/agent-b/diagnose"
        assert request.headers["Authorization"] == "Bearer test-engine-token"
        mode = calls["mode"]
        if mode == "timeout":
            raise httpx.ReadTimeout("Engine GPU inference timed out", request=request)
        if mode == "unavailable":
            return httpx.Response(503, json={"detail": "Engine unavailable"})
        if mode == "invalid_json":
            return httpx.Response(200, content=b"{broken-json")
        if mode == "partial":
            return httpx.Response(
                200,
                json=valid_agent_b_payload(
                    request_id="diag_partial",
                    status="partial",
                    warnings=["weather unavailable"],
                    unavailable_tools=["weather"],
                ),
            )
        return httpx.Response(200, json=valid_agent_b_payload(request_id="diag_ok", language="mr"))

    client, container = _build_client(test_settings, transport=httpx.MockTransport(handler))

    tok_a = client.post("/api/v1/auth/dev-token", json={"email": "diag_a@farm.local"}).json()["access_token"]
    tok_b = client.post("/api/v1/auth/dev-token", json={"email": "diag_b@farm.local"}).json()["access_token"]
    hdr_a = {"Authorization": f"Bearer {tok_a}"}
    hdr_b = {"Authorization": f"Bearer {tok_b}"}
    farm = client.post(
        "/api/v1/farms",
        headers=hdr_a,
        json={"name": "Diag Farm", "latitude": 19.0, "longitude": 74.0},
    ).json()
    farm_id = farm["id"]
    plot = client.post(
        f"/api/v1/farms/{farm_id}/plots",
        headers=hdr_a,
        json={"name": "Block 1", "crop_name": "Cotton"},
    ).json()

    # 1. Successful diagnosis + idempotency key deduplication
    calls["mode"] = "ok"
    r1 = client.post(
        "/api/v1/diagnoses",
        headers={**hdr_a, "Idempotency-Key": "idem-1"},
        files={"image": ("leaf.jpg", make_jpeg_bytes(), "image/jpeg")},
        data={"farm_id": farm_id, "plot_id": plot["id"], "language": "mr"},
    )
    assert r1.status_code == 200
    d_id = r1.json()["id"]
    assert r1.json()["status"] == "completed"
    assert r1.json()["canonical_diagnosis"]["condition"] == "Bacterial Blight"
    assert calls["count"] == 1

    # Resubmitting with same Idempotency-Key returns stored record without calling Engine again
    r1_dup = client.post(
        "/api/v1/diagnoses",
        headers={**hdr_a, "Idempotency-Key": "idem-1"},
        files={"image": ("leaf.jpg", make_jpeg_bytes(), "image/jpeg")},
        data={"farm_id": farm_id, "plot_id": plot["id"], "language": "mr"},
    )
    assert r1_dup.status_code == 200
    assert r1_dup.json()["id"] == d_id
    assert calls["count"] == 1

    # Overview & Details endpoints + cross-farm isolation
    ov = client.get(f"/api/v1/diagnoses/{d_id}", headers=hdr_a)
    assert ov.status_code == 200
    assert "canonical_diagnosis" not in ov.json()
    det = client.get(f"/api/v1/diagnoses/{d_id}/details", headers=hdr_a)
    assert det.status_code == 200
    assert det.json()["canonical_diagnosis"]["plant"] == "Cotton"
    assert client.get(f"/api/v1/diagnoses/{d_id}", headers=hdr_b).status_code == 403

    # 2. Partial response persisted accurately
    calls["mode"] = "partial"
    r_part = client.post(
        "/api/v1/diagnoses",
        headers=hdr_a,
        files={"image": ("leaf.jpg", make_jpeg_bytes(), "image/jpeg")},
        data={"farm_id": farm_id},
    )
    assert r_part.status_code == 200
    assert r_part.json()["status"] == "partial"
    assert r_part.json()["detailed_response"]["unavailable_tools"] == ["weather"]

    # 3. ReadTimeout must NOT blindly retry (calls count rises by exactly 1) and returns 504
    prev_calls = calls["count"]
    calls["mode"] = "timeout"
    r_to = client.post(
        "/api/v1/diagnoses",
        headers=hdr_a,
        files={"image": ("leaf.jpg", make_jpeg_bytes(), "image/jpeg")},
        data={"farm_id": farm_id},
    )
    assert r_to.status_code == 504
    assert calls["count"] == prev_calls + 1

    # 4. Agent 503 unavailable -> 503
    calls["mode"] = "unavailable"
    r_unavail = client.post(
        "/api/v1/diagnoses",
        headers=hdr_a,
        files={"image": ("leaf.jpg", make_jpeg_bytes(), "image/jpeg")},
        data={"farm_id": farm_id},
    )
    assert r_unavail.status_code == 503

    # 5. Invalid JSON response -> 502
    calls["mode"] = "invalid_json"
    r_inv = client.post(
        "/api/v1/diagnoses",
        headers=hdr_a,
        files={"image": ("leaf.jpg", make_jpeg_bytes(), "image/jpeg")},
        data={"farm_id": farm_id},
    )
    assert r_inv.status_code == 502

    # 6. Async job submission (202) + AgentWorkerTask execution
    calls["mode"] = "ok"
    r_async = client.post(
        "/api/v1/diagnoses?async_mode=true",
        headers=hdr_a,
        files={"image": ("leaf.jpg", make_jpeg_bytes(), "image/jpeg")},
        data={"farm_id": farm_id, "language": "en"},
    )
    assert r_async.status_code == 202
    async_id = r_async.json()["id"]
    assert r_async.json()["status"] == "queued"

    worker = AgentWorkerTask(
        session_factory=container.session_factory,
        storage=container.storage,
        gateway=container.agent_gateway,
        embedder=container.embedder,
        settings=container.settings,
    )
    w_res = worker.run_once()
    assert w_res["processed"] == 1
    assert w_res["status"] == "completed"
    assert client.get(f"/api/v1/diagnoses/{async_id}", headers=hdr_a).json()["status"] == "completed"
    container.engine.dispose()
