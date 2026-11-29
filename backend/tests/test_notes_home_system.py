"""Notes, home tiles, sensor series, health and capabilities."""

import sqlalchemy as sa
from datetime import timedelta

from app.core.timeutil import utcnow
from app.db.models import Device, KnowledgeChunk
from app.ingestion.telemetry import process_frame, set_desired

from .helpers import add_device, device_headers, frame, register


# ---- notes ------------------------------------------------------------------------------------------

def test_note_translated_to_english_and_chunked(client, db, agents):
    reg = register(client, phone="9800000001", username="note1", language="mr")
    original = "आज पूर्वेकडील भागाला पाणी दिले."
    agents.translate_map = {original: "Watered the eastern part today."}
    r = client.post("/api/v1/notes", headers=reg["headers"], json={"text": original})
    assert r.status_code == 201 and r.json()["text"] == original and r.json()["text_en"] == "Watered the eastern part today."
    call = agents.calls_to("/internal/v1/translate")[0]
    assert call["headers"]["authorization"] == "Bearer test-service-key"
    import json
    assert json.loads(call["body"]) == {"texts": [original], "source": "auto", "target": "en"}
    chunk = db.scalars(sa.select(KnowledgeChunk)).one()
    assert chunk.source_type == "farm_note" and chunk.content == "Watered the eastern part today."  # English is embedded
    assert chunk.content_original == original and chunk.lang == "mr" and chunk.embed_status == "pending"
    assert client.get("/api/v1/notes", headers=reg["headers"]).json()[0]["text"] == original


def test_note_falls_back_to_original_when_translation_unavailable(client, db, agents):
    reg = register(client, phone="9800000002", username="note2", language="ta")
    agents.translate_map = None  # translate endpoint answers 503
    r = client.post("/api/v1/notes", headers=reg["headers"], json={"text": "தண்ணீர் பாய்ச்சினேன்"})
    assert r.status_code == 201 and r.json()["text_en"] == "தண்ணீர் பாய்ச்சினேன்"
    agents.mode = "down"
    r = client.post("/api/v1/notes", headers=reg["headers"], json={"text": "second note"})
    assert r.status_code == 201 and r.json()["text_en"] == "second note"


def test_english_notes_skip_translation(client, db, agents):
    reg = register(client, phone="9800000003", username="note3", language="en")
    client.post("/api/v1/notes", headers=reg["headers"], json={"text": "Sprayed neem oil."})
    assert agents.calls_to("/internal/v1/translate") == []
    chunk = db.scalars(sa.select(KnowledgeChunk)).one()
    assert chunk.content == "Sprayed neem oil." and chunk.content_original is None
    assert client.post("/api/v1/notes", headers=reg["headers"], json={"text": ""}).status_code == 422


# ---- home + series ------------------------------------------------------------------------------------

def feed_recent(db, device, minutes=30, step=10, hum=90.0, mq6=600, soil=552, temp=27.0):
    t0 = utcnow() - timedelta(minutes=minutes)
    set_desired(db, device, "mq6", True, t0 - timedelta(seconds=1))
    set_desired(db, device, "soil_moisture", True, t0 - timedelta(seconds=1))
    n = minutes * 60 // step
    for i in range(n):
        process_frame(db, device, frame(i + 1, temp=temp, hum=hum, mq6=mq6, mq6_en=True, soil=soil),
                      t0 + timedelta(seconds=i * step))
    db.commit()
    return n


def test_home_without_device_and_without_data(client, db):
    reg = register(client, phone="9800000004", username="home1")
    h = client.get("/api/v1/home", headers=reg["headers"]).json()
    assert h["rover"]["device_id"] is None and h["tiles"] == [] and h["note"] is None and h["any_data"] is False
    assert h["counts"] == {"notes": 0, "diagnoses": 0}
    add_device(client, reg)
    h = client.get("/api/v1/home", headers=reg["headers"]).json()
    assert h["note"] == {"key": "no_recent_data", "params": {}} and h["rover"]["online"] is False


def test_home_tiles_bands_trend_and_priority_note(client, db):
    reg = register(client, phone="9800000005", username="home2")
    dev = add_device(client, reg)
    device = db.get(Device, dev["device_id"])
    feed_recent(db, device)
    h = client.get("/api/v1/home", headers=reg["headers"]).json()
    tiles = {t["sensor"]: t for t in h["tiles"]}
    assert set(tiles) == {"temperature", "humidity", "soil_moisture", "mq6"}  # no MQ5 data => no tile
    assert tiles["humidity"]["value"] == 90.0 and tiles["humidity"]["band"] == {"key": "very_humid", "tone": "bad"}
    assert tiles["temperature"]["band"] == {"key": "comfortable", "tone": "ok"}
    assert tiles["soil_moisture"]["value"] == 20.0 and tiles["soil_moisture"]["band"] == {"key": "dry", "tone": "warn"}
    assert tiles["mq6"]["value"] == 600.0 and tiles["mq6"]["band"] == {"key": "high", "tone": "bad"}
    assert tiles["humidity"]["unit"] == "%" and tiles["humidity"]["ts"].endswith("Z")
    assert tiles["humidity"]["trend"] and set(tiles["humidity"]["trend"][0]) == {"t", "v"}
    assert all(p["v"] == 90.0 for p in tiles["humidity"]["trend"])
    assert h["note"] == {"key": "gas_high", "params": {"sensor": "mq6", "value": 600}}  # gas outranks the rest
    assert h["rover"]["device_id"] == dev["device_id"] and h["rover"]["session_open"] is True and h["any_data"] is True


def test_home_note_all_good(client, db):
    reg = register(client, phone="9800000006", username="home3")
    device = db.get(Device, add_device(client, reg)["device_id"])
    feed_recent(db, device, minutes=5, hum=50.0, mq6=200, soil=450, temp=25.0)
    h = client.get("/api/v1/home", headers=reg["headers"]).json()
    assert h["note"] == {"key": "all_good", "params": {}}


def test_series_weighted_stats_points_and_coverage(client, db):
    reg = register(client, phone="9800000007", username="ser1")
    dev = add_device(client, reg)
    device = db.get(Device, dev["device_id"])
    n = feed_recent(db, device, minutes=30, step=10, hum=80.0)
    r = client.get("/api/v1/sensors/humidity/series?range=last_hours:1", headers=reg["headers"])
    assert r.status_code == 200
    s = r.json()
    assert s["sensor"] == "humidity" and s["unit"] == "%"
    assert s["stats"] == {"mean": 80.0, "min": 80.0, "max": 80.0, "count": n}
    assert s["points"] and all(set(p) == {"t", "mean", "min", "max", "n"} for p in s["points"])
    assert sum(p["n"] for p in s["points"]) == n
    # coverage appears once windows are closed by the scheduler
    from app import scheduler
    scheduler.run_once(now=utcnow() + timedelta(hours=1), embed=False)
    s = client.get("/api/v1/sensors/humidity/series?range=last_hours:2", headers=reg["headers"]).json()
    assert s["coverage"] and {c["status"] for c in s["coverage"]} == {"recorded"}
    assert set(s["coverage"][0]) == {"start", "end", "status"}


def test_series_validation_and_empty(client, db):
    reg = register(client, phone="9800000008", username="ser2")
    add_device(client, reg)
    assert client.get("/api/v1/sensors/pressure/series", headers=reg["headers"]).status_code == 404
    assert client.get("/api/v1/sensors/distance_cm/series", headers=reg["headers"]).status_code == 404  # never stored
    assert client.get("/api/v1/sensors/humidity/series?range=whenever", headers=reg["headers"]).status_code == 422
    assert client.get("/api/v1/sensors/humidity/series?range=last_days:200", headers=reg["headers"]).status_code == 422
    empty = client.get("/api/v1/sensors/humidity/series?range=day:-1", headers=reg["headers"]).json()
    assert empty["points"] == [] and empty["stats"] == {"mean": None, "min": None, "max": None, "count": 0}
    for tok in ("today", "last_hours:6", "last_days:7", "day:0", "day:-3"):
        assert client.get(f"/api/v1/sensors/soil_moisture/series?range={tok}", headers=reg["headers"]).status_code == 200


def test_home_and_series_require_auth(client):
    assert client.get("/api/v1/home").status_code == 401
    assert client.get("/api/v1/sensors/humidity/series").status_code == 401


# ---- system ---------------------------------------------------------------------------------------------

def test_health_needs_no_auth(client):
    for path in ("/api/v1/health", "/health"):
        assert client.get(path).json() == {"status": "ok", "database": True}


def test_capabilities_merge_backend_and_agents(client, agents):
    assert client.get("/api/v1/capabilities").status_code == 401
    reg = register(client, phone="9800000009", username="cap1")
    agents.capabilities_body = {"status": "ready", "agents": {"agent_a": True, "agent_b": True},
                                "llm": {"router_mode": "primary_with_fallback"}}
    r = client.get("/api/v1/capabilities", headers=reg["headers"])
    assert r.status_code == 200
    b = r.json()
    assert b["status"] == "ready"
    assert b["backend"]["database"] is True
    assert b["backend"]["embeddings"] == {"configured": True, "available": True, "model": "fake-hash-768", "dim": 768}
    assert b["agents"]["reachable"] is True and b["agents"]["capabilities"]["agents"]["agent_a"] is True
    assert b["backend"]["scheduler"]["running"] is False


def test_capabilities_when_agents_are_down_reports_instead_of_crashing(client, agents):
    reg = register(client, phone="9800000010", username="cap2")
    agents.mode = "down"
    from app.gateway import agents as gw
    r = client.get("/api/v1/capabilities", headers=reg["headers"])
    assert r.status_code == 200
    b = r.json()
    assert b["agents"]["reachable"] is False and "error" in b["agents"]
    assert b["status"] == "degraded" and b["backend"]["database"] is True


def test_capabilities_degraded_when_agents_report_not_ready(client, agents):
    reg = register(client, phone="9800000011", username="cap3")
    agents.capabilities_body = {"status": "degraded", "agents": {"agent_a": False, "agent_b": True}}
    assert client.get("/api/v1/capabilities", headers=reg["headers"]).json()["status"] == "degraded"


def test_scheduler_run_once_is_idempotent_and_isolated(client, db):
    from app import scheduler
    out = scheduler.run_once(embed=False)
    assert out["windows"] == 0 and out["session_chunks"] == 0 and out["sessions_closed"] == 0
    assert scheduler.state()["last_run"] is not None
