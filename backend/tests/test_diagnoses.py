import sqlalchemy as sa
from datetime import timedelta

from app.api.diagnoses import mark_interrupted
from app.core.timeutil import utcnow
from app.db.models import Diagnosis, KnowledgeChunk

from .helpers import add_device, device_headers, jpeg_bytes, png_bytes, register, sample_diagnosis_response


def upload(client, reg, data=None, name="leaf.jpg", ctype="image/jpeg", **form):
    files = {"image": (name, data if data is not None else jpeg_bytes(), ctype)}
    return client.post("/api/v1/diagnoses", headers=reg["headers"], files=files, data=form)


def test_diagnosis_flow_stores_result_and_chunk(client, db, agents):
    reg = register(client, phone="9700000001", username="diag1", language="hi")
    r = upload(client, reg, crop_hint="tomato", lat="18.52", lon="73.85", actions="diagnosis,farm_context")
    assert r.status_code == 202 and r.json()["status"] == "processing"
    did = r.json()["id"]
    got = client.get(f"/api/v1/diagnoses/{did}", headers=reg["headers"]).json()
    assert got["status"] == "completed" and got["source"] == "phone" and got["crop_hint"] == "tomato"
    assert got["result"]["visual"]["diagnosis"] == "early blight" and got["result"]["display"]["headline"]
    assert got["completed_at"]

    calls = agents.calls_to("/internal/v1/agent-b/diagnose")
    assert len(calls) == 1 and calls[0]["has_image"] is True  # exactly one GPU job
    p = calls[0]["json"]
    assert p["language"] == "hi" and p["crop_hint"] == "tomato" and p["actions"] == ["diagnosis", "farm_context"]
    assert p["gps"] == {"lat": 18.52, "lon": 73.85}
    assert p["context"]["user_id"] == reg["user"]["id"] and p["context"]["farm"]["timezone"] == "Asia/Kolkata"
    assert calls[0]["headers"]["authorization"] == "Bearer test-service-key"

    chunk = db.scalars(sa.select(KnowledgeChunk).where(KnowledgeChunk.source_type == "diagnosis")).one()
    assert chunk.source_id == f"diagnosis:{did}" and chunk.lang == "en"
    assert "Possible diagnosis from a crop photo" in chunk.content and "early blight on tomato" in chunk.content
    assert "concentric brown lesions" in chunk.content and "Confidence (rough, uncalibrated): 0.70." in chunk.content
    assert "temperature" not in chunk.content.lower()  # visual evidence stays separate from sensor context
    assert chunk.embed_status == "pending" and chunk.time_start is not None

    lst = client.get("/api/v1/diagnoses", headers=reg["headers"]).json()
    assert lst[0]["id"] == did and lst[0]["health_status"] == "unhealthy" and lst[0]["headline"] == "Possible early blight"
    img = client.get(f"/api/v1/diagnoses/{did}/image", headers=reg["headers"])
    assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg"


def test_png_is_accepted(client, agents):
    reg = register(client, phone="9700000002", username="diag2")
    r = upload(client, reg, png_bytes(), "leaf.png", "image/png")
    assert r.status_code == 202
    assert client.get(f"/api/v1/diagnoses/{r.json()['id']}/image", headers=reg["headers"]).headers["content-type"] == "image/png"


def test_validation_errors(client, agents):
    reg = register(client, phone="9700000003", username="diag3")
    assert client.post("/api/v1/diagnoses", headers=reg["headers"]).status_code == 422
    assert upload(client, reg, b"this is not an image").status_code == 415
    assert upload(client, reg, actions="diagnosis,hack").status_code == 422
    assert upload(client, reg, jpeg_bytes(), actions="").status_code in (202, 422)
    assert client.post("/api/v1/diagnoses", files={"image": ("a.jpg", jpeg_bytes(), "image/jpeg")}).status_code == 401
    assert agents.calls_to("/internal/v1/agent-b/diagnose") == [] or len(agents.calls_to("/internal/v1/agent-b/diagnose")) <= 1


def test_oversized_upload_rejected(client, agents, monkeypatch):
    from app.config import reset_settings
    monkeypatch.setenv("MAX_UPLOAD_MB", "0")
    reset_settings()
    try:
        reg = register(client, phone="9700000004", username="diag4")
        assert upload(client, reg).status_code == 413
    finally:
        monkeypatch.undo()
        reset_settings()


def test_timeout_marks_failed_and_is_never_resubmitted(client, db, agents):
    reg = register(client, phone="9700000005", username="diag5")
    agents.mode = "timeout"
    did = upload(client, reg).json()["id"]
    got = client.get(f"/api/v1/diagnoses/{did}", headers=reg["headers"]).json()
    assert got["status"] == "failed" and got["error"] == "agent_timeout" and got["result"] is None
    assert len(agents.calls_to("/internal/v1/agent-b/diagnose")) == 1  # no automatic duplicate GPU job
    # re-running the worker for a finished job is a no-op (status guard)
    from app.api.diagnoses import run_diagnosis
    agents.mode = "ok"
    run_diagnosis(did, agents.client())
    assert len(agents.calls_to("/internal/v1/agent-b/diagnose")) == 1
    assert client.get(f"/api/v1/diagnoses/{did}", headers=reg["headers"]).json()["status"] == "failed"


def test_agent_unavailable_result_is_a_failure_not_a_diagnosis(client, db, agents):
    reg = register(client, phone="9700000006", username="diag6")
    resp = sample_diagnosis_response()
    resp.update({"status": "unavailable", "reason": "vision_model_unavailable"})
    agents.diagnose_response = resp
    did = upload(client, reg).json()["id"]
    got = client.get(f"/api/v1/diagnoses/{did}", headers=reg["headers"]).json()
    assert got["status"] == "failed" and got["error"] == "vision_model_unavailable"
    assert db.scalar(sa.select(sa.func.count()).select_from(KnowledgeChunk)) == 0  # nothing stored as knowledge


def test_invalid_agent_response_fails_cleanly(client, db, agents):
    reg = register(client, phone="9700000007", username="diag7")
    agents.mode = "invalid"
    did = upload(client, reg).json()["id"]
    got = client.get(f"/api/v1/diagnoses/{did}", headers=reg["headers"]).json()
    assert got["status"] == "failed" and got["error"] == "invalid_agent_response"


def test_not_a_plant_result_is_stored_without_inventing_a_diagnosis(client, db, agents):
    reg = register(client, phone="9700000008", username="diag8")
    resp = sample_diagnosis_response()
    resp["visual"].update({"is_plant": False, "plant": None, "diagnosis": None, "health_status": "uncertain"})
    agents.diagnose_response = resp
    upload(client, reg)
    chunk = db.scalars(sa.select(KnowledgeChunk)).one()
    assert "not recognised as a plant" in chunk.content


def test_ownership(client, agents):
    a = register(client, phone="9700000009", username="diag9")
    b = register(client, name="Other Person", phone="9700000010", username="diag10")
    did = upload(client, a).json()["id"]
    assert client.get(f"/api/v1/diagnoses/{did}", headers=b["headers"]).status_code == 404
    assert client.get(f"/api/v1/diagnoses/{did}/image", headers=b["headers"]).status_code == 404
    assert client.get("/api/v1/diagnoses", headers=b["headers"]).json() == []


def test_diagnose_from_a_rover_capture(client, db, agents):
    reg = register(client, phone="9700000011", username="diag11")
    dev = add_device(client, reg)
    dh = device_headers(dev)
    rid = client.post("/api/v1/rover/capture", headers=reg["headers"]).json()["request_id"]
    r = client.post("/api/v1/diagnoses", headers=reg["headers"], data={"capture_request_id": str(rid)})
    assert r.status_code == 404 and r.json()["detail"] == "capture_not_ready"  # the rover has not uploaded yet
    client.post(f"/api/camera/high?request_id={rid}", content=jpeg_bytes((80, 60)), headers=dh)
    r = client.post("/api/v1/diagnoses", headers=reg["headers"], data={"capture_request_id": str(rid), "crop_hint": "cotton"})
    assert r.status_code == 202
    got = client.get(f"/api/v1/diagnoses/{r.json()['id']}", headers=reg["headers"]).json()
    assert got["source"] == "rover" and got["status"] == "completed"
    assert agents.calls_to("/internal/v1/agent-b/diagnose")[-1]["has_image"] is True


def test_interrupted_jobs_are_failed_on_startup_not_resubmitted(client, db, agents):
    reg = register(client, phone="9700000012", username="diag12")
    did = upload(client, reg).json()["id"]
    d = db.get(Diagnosis, did)
    d.status, d.result, d.created_at = "processing", None, utcnow() - timedelta(minutes=30)
    fresh = Diagnosis(farm_id=d.farm_id, user_id=d.user_id, image_path=d.image_path, sha256="x", status="processing")
    db.add(fresh)
    db.commit()
    calls_before = len(agents.calls_to("/internal/v1/agent-b/diagnose"))
    assert mark_interrupted(db) == 1
    db.commit()
    db.refresh(d)
    db.refresh(fresh)
    assert d.status == "failed" and d.error == "interrupted" and fresh.status == "processing"
    assert len(agents.calls_to("/internal/v1/agent-b/diagnose")) == calls_before
