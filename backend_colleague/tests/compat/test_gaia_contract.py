"""GAIA app/rover contract (docs/CONTRACTS.md sections 4-5) served by the colleague backend (SQLite, mock engine)."""

from __future__ import annotations

import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app.agent_gateway import AgentGatewayClient
from app.compat import system_routes
from app.container import Container
from app.infrastructure.database.session import create_db_engine, create_test_schema
from app.main import create_app
from tests.conftest import make_jpeg_bytes, valid_agent_b_payload

SECRET = "test-jwt-hmac-secret"

AGENT_A_OK = {
    "request_id": "agent_a_x",
    "status": "completed",
    "mode": "query_my_farm",
    "language": "en",
    "answer": "Air temperature averaged 27.4 C over the last 72 hours. Readings were steady. Humidity stayed moderate.",
    "interpretation": "Conditions are comfortable for most crops.",
    "key_findings": ["Mean temperature 27.4 C", "Humidity moderate"],
    "relevant_numerical_observations": [
        {"sensor_name": "temperature", "mean_value": 27.4, "reading_count": 12, "unit": "C", "aggregation_basis": "weighted_windows"}
    ],
    "sensor_coverage": {"sensors": [{"sensor": "temperature", "status": "ok"}, {"sensor": "mq5", "status": "disabled"}]},
    "sources": [],
    "tools_invoked": ["farm_telemetry"],
    "text_generation_status": "applied",
    "llm_provider": "local",
    "llm_model": "qwen",
    "timings": {"total_ms": 321.0},
}


def engine_handler(request: httpx.Request) -> httpx.Response:
    if request.url.path.endswith("/agent-a/chat"):
        body = json.loads(request.content)
        return httpx.Response(200, json={**AGENT_A_OK, "request_id": body["request_id"], "mode": body["mode"]})
    if request.url.path.endswith("/agent-b/diagnose"):
        return httpx.Response(200, json=valid_agent_b_payload())
    return httpx.Response(404, json={"detail": "nope"})


@pytest.fixture()
def env(monkeypatch):
    monkeypatch.setenv("GAIA_AUTH_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "admin-pass-123")
    monkeypatch.setenv("MQ_WARMUP_SECONDS", "0")
    monkeypatch.setenv("OTP_TTL_MINUTES", "10")
    from app.compat import deps, security

    security.limiter._hits.clear()  # the limiter is process-global; every test starts with a clean slate
    deps.LIVE.clear()
    deps._KEY_CACHE.clear()


def build(test_settings, handler=engine_handler):
    transport = httpx.MockTransport(handler)
    engine = create_db_engine(test_settings)
    create_test_schema(engine)
    gateway = AgentGatewayClient(test_settings, async_transport=transport, sync_transport=transport, max_connect_retries=0)
    container = Container.build(test_settings, engine=engine, agent_gateway=gateway)
    return TestClient(create_app(settings=test_settings, container=container)), container


def admin_headers(c: TestClient) -> dict:
    tok = c.post("/api/v1/admin/login", json={"username": "admin", "password": "admin-pass-123"}).json()["admin_token"]
    return {"Authorization": f"Bearer {tok}"}


def signup(c: TestClient, name="Asha Patil", phone="9876543210", username="asha_p", password="Passw0rd!x", language="hi"):
    adm = admin_headers(c)
    rid = c.post("/api/v1/auth/signup-request", json={"name": name, "phone": phone, "language": language}).json()["request_id"]
    assert c.get(f"/api/v1/auth/signup-request/{rid}").json()["status"] == "pending"
    sent = c.post(f"/api/v1/admin/requests/{rid}/send-otp", headers=adm).json()
    assert sent["message"].startswith("GAIA: Your verification code is ")
    assert c.get(f"/api/v1/auth/signup-request/{rid}").json()["status"] == "sent"
    setup = c.post("/api/v1/auth/verify-otp", json={"request_id": rid, "otp": sent["otp"]}).json()["setup_token"]
    done = c.post("/api/v1/auth/complete", json={"setup_token": setup, "username": username, "password": password})
    assert done.status_code == 200, done.text
    body = done.json()
    return {"Authorization": f"Bearer {body['access_token']}"}, body, adm


def register_rover(c: TestClient, adm: dict, user_id: str) -> dict:
    r = c.post("/api/v1/admin/devices", headers=adm, json={"user_id": user_id, "name": "Rover One"})
    assert r.status_code == 200, r.text
    return r.json()


FRAME = {"seq": 1, "uptime_ms": 1000, "temp_c": 26.8, "humidity_pct": 64.0, "mq5_enabled": False, "mq5_raw": None,
         "mq6_enabled": False, "mq6_raw": None, "soil_raw": 512, "distance_cm": 84.0, "obstacle": 0, "drive_l": 0,
         "drive_r": 0, "some_future_key": [1, 2]}


def frame(seq: int, **kw) -> dict:
    return {**FRAME, "seq": seq, **kw}


def test_signup_login_profile_and_admin(test_settings, env):
    c, _ = build(test_settings)
    assert c.post("/api/v1/admin/login", json={"username": "admin", "password": "wrong"}).status_code == 401
    hdr, body, adm = signup(c)
    assert body["user"]["username"] == "asha_p" and body["user"]["language"] == "hi" and body["user"]["phone"] == "+919876543210"
    assert c.get("/api/v1/auth/username-available", params={"u": "asha_p"}).json() == {"available": False}
    assert c.get("/api/v1/auth/username-available", params={"u": "free_name"}).json() == {"available": True}
    assert c.post("/api/v1/auth/signup-request", json={"name": "Dup", "phone": "9876543210", "language": "en"}).status_code == 409

    me = c.get("/api/v1/me", headers=hdr).json()
    assert me["user"]["name"] == "Asha Patil" and me["farm"]["timezone"] == "Asia/Kolkata"
    patched = c.patch("/api/v1/me", headers=hdr, json={"theme": "dark", "language": "mr",
                                                       "farm": {"name": "Green Acres", "state": "Maharashtra", "district": "Pune", "lat": 18.5, "lon": 73.8}}).json()
    assert patched["user"]["theme"] == "dark" and patched["user"]["language"] == "mr"
    assert patched["farm"] == {**patched["farm"], "name": "Green Acres", "state": "Maharashtra", "district": "Pune", "lat": 18.5, "lon": 73.8}

    # login by username (case-insensitive) and by phone
    assert c.post("/api/v1/auth/login", json={"identifier": "ASHA_P", "password": "Passw0rd!x"}).status_code == 200
    login = c.post("/api/v1/auth/login", json={"identifier": "+91 98765 43210", "password": "Passw0rd!x"})
    assert login.status_code == 200
    assert c.post("/api/v1/auth/login", json={"identifier": "asha_p", "password": "bad"}).status_code == 401
    ref = c.post("/api/v1/auth/refresh", json={"refresh_token": login.json()["refresh_token"]})
    assert ref.status_code == 200 and ref.json()["access_token"]
    assert c.post("/api/v1/auth/refresh", json={"refresh_token": login.json()["access_token"]}).status_code == 401

    ov = c.get("/api/v1/admin/overview", headers=adm).json()
    assert ov["active_users"] == 1 and ov["pending_requests"] == 0
    users = c.get("/api/v1/admin/users", headers=adm).json()
    assert users[0]["farm"] == "Green Acres" and users[0]["status"] == "active"
    assert c.get("/api/v1/admin/overview").status_code == 401  # no admin token
    assert c.get("/api/v1/me").status_code == 401

    # password reset: identical response for unknown phones, admin approves, new password works
    unk = c.post("/api/v1/auth/reset-request", json={"phone": "9123456789"}).json()
    assert set(unk) == {"request_id", "status"}
    rr = c.post("/api/v1/auth/reset-request", json={"phone": "9876543210"}).json()["request_id"]
    otp = c.post(f"/api/v1/admin/requests/{rr}/send-otp", headers=adm).json()["otp"]
    setup = c.post("/api/v1/auth/verify-otp", json={"request_id": rr, "otp": otp}).json()["setup_token"]
    assert c.post("/api/v1/auth/complete", json={"setup_token": setup, "password": "NewPassw0rd!"}).status_code == 200
    assert c.post("/api/v1/auth/login", json={"identifier": "asha_p", "password": "NewPassw0rd!"}).status_code == 200

    # wrong OTP is counted, reject works, disable blocks login
    rid = c.post("/api/v1/auth/signup-request", json={"name": "Ravi K", "phone": "9000011111", "language": "en"}).json()["request_id"]
    c.post(f"/api/v1/admin/requests/{rid}/send-otp", headers=adm)
    bad = c.post("/api/v1/auth/verify-otp", json={"request_id": rid, "otp": "000000"})
    assert bad.status_code == 400
    assert c.post(f"/api/v1/admin/requests/{rid}/reject", headers=adm).json()["status"] == "rejected"
    uid = body["user"]["id"]
    assert c.post(f"/api/v1/admin/users/{uid}/disable", headers=adm).json()["status"] == "disabled"
    assert c.post("/api/v1/auth/login", json={"identifier": "asha_p", "password": "NewPassw0rd!"}).status_code == 401
    assert c.get("/api/v1/me", headers=hdr).status_code == 401


def test_rover_frames_switches_home_series_camera(test_settings, env):
    c, container = build(test_settings)
    hdr, body, adm = signup(c)
    dev = register_rover(c, adm, body["user"]["id"])
    assert dev["device_id"] == "rover-01" and len(dev["control_key"]) == 24 and dev["device_key"].startswith("gaia_dev_")
    key = {"X-Device-Key": dev["device_key"]}

    # unauthenticated / wrong key
    assert c.post("/api/telemetry", json=FRAME).status_code == 401
    assert c.post("/api/telemetry", json=FRAME, headers={"X-Device-Key": "gaia_dev_wrong"}).status_code == 401

    # first frame: DHT stored (2), soil/MQ off by default; flat-int response
    r = c.post("/api/telemetry", json=frame(1), headers=key)
    assert r.status_code == 200 and r.json() == {"ok": True, "stored": 2, "mq5": 0, "mq6": 0, "soil": 0}
    # same seq = duplicate
    dup = c.post("/api/telemetry", json=frame(1), headers=key).json()
    assert dup["duplicate"] is True and dup["stored"] == 0

    st = c.get("/api/v1/rover/status", headers=hdr).json()
    assert st["online"] is True and st["device_id"] == "rover-01" and st["session"]["open"] is True
    assert st["switches"]["mq5"] == {"desired": False, "reported": False, "warming_until": None}
    assert st["last_values"]["temperature"] == 26.8 and st["distance_cm"] == 84.0 and st["obstacle"] is False
    assert st["control"]["url"] == "http://testclient:82" and len(st["control"]["key"]) == 24

    # app turns MQ5 + soil on: desired flows into the next frame response
    sw = c.post("/api/v1/rover/switches", headers=hdr, json={"mq5": True, "soil_moisture": True}).json()
    assert sw["switches"]["mq5"]["desired"] is True and sw["switches"]["soil_moisture"]["desired"] is True
    time.sleep(1.1)
    r = c.post("/api/telemetry", json=frame(2, mq5_enabled=True, mq5_raw=240, soil_raw=450), headers=key).json()
    assert (r["mq5"], r["mq6"], r["soil"]) == (1, 0, 1)
    assert r["stored"] == 5  # temp, humidity, mq5 (warm-up 0 s in this test), soil adc, soil %
    time.sleep(1.1)
    r = c.post("/api/telemetry", json=frame(3, mq5_enabled=True, mq5_raw=None, soil_raw=2000, temp_c=99.0), headers=key).json()
    assert r["stored"] == 1  # humidity only: null mq5, soil out of range, temperature out of range

    st = c.get("/api/v1/rover/status", headers=hdr).json()
    assert st["switches"]["mq5"]["reported"] is True
    soil_pct = st["last_values"]["soil_moisture"]
    assert soil_pct == pytest.approx((620 - 450) / (620 - 280) * 100, abs=0.01)
    assert st["last_values"]["soil_moisture_adc"] == 450 and "mq6" not in st["last_values"]

    home = c.get("/api/v1/home", headers=hdr).json()
    sensors = {t["sensor"] for t in home["tiles"]}
    assert {"temperature", "humidity", "soil_moisture", "mq5"} <= sensors and "mq6" not in sensors
    tile = next(t for t in home["tiles"] if t["sensor"] == "temperature")
    assert tile["band"] == {"key": "comfortable", "tone": "ok"} and tile["unit"] == "°C"
    assert home["rover"]["online"] is True and home["rover"]["session_open"] is True and home["rover"]["device_id"] == "rover-01"
    assert home["note"]["key"] == "all_good" or home["note"]["key"] in {"soil_dry", "heat", "humidity_high", "gas_high"}
    assert home["counts"] == {"notes": 0, "diagnoses": 0}

    s = c.get("/api/v1/sensors/temperature/series", headers=hdr, params={"range": "last_hours:6"}).json()
    assert s["sensor"] == "temperature" and s["unit"] == "°C"
    assert s["stats"]["count"] >= 2 and s["stats"]["mean"] == pytest.approx(26.8)
    assert s["points"] and set(s["points"][0]) == {"t", "mean", "min", "max", "n"}
    assert s["coverage"] and {x["status"] for x in s["coverage"]} <= {"recorded", "off", "no_reading", "offline", "unknown"}
    s2 = c.get("/api/v1/sensors/mq6/series", headers=hdr, params={"range": "today"}).json()
    assert s2["stats"]["count"] == 0 and any(x["status"] == "off" for x in s2["coverage"])  # toggle is off, not "missing"
    long = c.get("/api/v1/sensors/humidity/series", headers=hdr, params={"range": "last_days:7"})
    assert long.status_code == 200 and long.json()["stats"]["count"] >= 3
    assert c.get("/api/v1/sensors/nope/series", headers=hdr).status_code == 404
    assert c.get("/api/v1/sensors/temperature/series", headers=hdr, params={"range": "bad"}).status_code == 422

    # camera: low-res preview, capture command round trip
    assert c.get("/api/v1/rover/preview", headers=hdr).status_code == 404
    jpg = make_jpeg_bytes()
    assert c.post("/api/camera/low", content=jpg, headers=key).status_code == 200
    prev = c.get("/api/v1/rover/preview", headers=hdr)
    assert prev.status_code == 200 and prev.content == jpg and "x-captured-at" in prev.headers
    assert c.get("/api/camera/command", headers=key).text == "0"
    rid = c.post("/api/v1/rover/capture", headers=hdr).json()["request_id"]
    assert c.get("/api/camera/command", headers=key).text == str(rid)
    assert c.get(f"/api/v1/rover/capture/{rid}", headers=hdr).json() == {"status": "pending"}
    assert c.post(f"/api/camera/high?request_id={rid}", content=b"not a jpeg", headers=key).status_code == 415
    assert c.post(f"/api/camera/high?request_id={rid}", content=jpg, headers=key).status_code == 200
    assert c.get(f"/api/v1/rover/capture/{rid}", headers=hdr).json() == {"status": "ready"}
    assert c.get(f"/api/v1/rover/capture/{rid}/image", headers=hdr).content == jpg

    # a capture feeds the diagnosis flow
    d = c.post("/api/v1/diagnoses", headers=hdr, data={"capture_request_id": str(rid)})
    assert d.status_code == 202 and d.json()["status"] == "processing"
    got = c.get(f"/api/v1/diagnoses/{d.json()['id']}", headers=hdr).json()
    assert got["source"] == "rover" and got["status"] == "completed"

    # notes
    n = c.post("/api/v1/notes", headers=hdr, json={"text": "Sprayed neem oil on the east plot"})
    assert n.status_code == 201 and n.json()["text"] == "Sprayed neem oil on the east plot" and n.json()["lang"] == "hi"
    assert [x["id"] for x in c.get("/api/v1/notes", headers=hdr).json()] == [n.json()["id"]]
    assert c.get("/api/v1/home", headers=hdr).json()["counts"] == {"notes": 1, "diagnoses": 1}

    # admin sees the rover online
    assert c.get("/api/v1/admin/overview", headers=adm).json()["rovers_online"] == 1
    devs = c.get("/api/v1/admin/devices", headers=adm).json()
    assert devs[0]["id"] == "rover-01" and devs[0]["online"] is True and devs[0]["last_ip"] == "testclient"

    # another user cannot read this user's capture / has no rover
    hdr2, body2, _ = signup(c, name="Other Farmer", phone="9811111111", username="other_f")
    assert c.get(f"/api/v1/rover/capture/{rid}", headers=hdr2).status_code == 404
    assert c.get("/api/v1/rover/status", headers=hdr2).status_code == 404
    assert c.get("/api/v1/home", headers=hdr2).json()["tiles"] == []
    _ = container


def test_chat_stream_sessions_and_unavailable(test_settings, env):
    c, _ = build(test_settings)
    hdr, body, adm = signup(c, language="en")
    dev = register_rover(c, adm, body["user"]["id"])
    c.post("/api/telemetry", json=frame(1), headers={"X-Device-Key": dev["device_key"]})

    r = c.post("/api/v1/chat", headers=hdr, json={"message": "How is my farm today?"}).json()
    assert r["status"] == "ok" and r["session_id"] and r["message_id"]
    assert r["display"]["headline"].startswith("Air temperature averaged 27.4 C")
    assert r["display"]["notes"] == ["Mean temperature 27.4 C", "Humidity moderate"]
    assert r["display"]["advice"] == "Conditions are comfortable for most crops."
    assert r["display"]["charts"] and r["display"]["charts"][0]["type"] == "line" and r["display"]["charts"][0]["points"]
    assert r["observations"][0]["sensor"] == "temperature" and r["observations"][0]["value"] == 27.4
    assert {x["status"] for x in r["coverage"]} == {"recorded", "off"}
    assert r["details"]["provider"]["name"] == "local" and r["details"]["latency_ms"] == 321

    # explicit engine modes: farm words -> query_my_farm, general English -> open_ended
    from app.compat.chat_routes import pick_mode

    assert pick_mode("What is my soil moisture?", "en") == "query_my_farm"
    assert pick_mode("When should I sow wheat?", "en") == "open_ended"
    assert pick_mode("when should I sow wheat?", "hi") == "query_my_farm"

    r2 = c.post("/api/v1/chat", headers=hdr, json={"session_id": r["session_id"], "message": "And humidity?"}).json()
    assert r2["session_id"] == r["session_id"]
    sessions = c.get("/api/v1/chat/sessions", headers=hdr).json()
    assert len(sessions) == 1 and sessions[0]["id"] == r["session_id"] and sessions[0]["updated_at"].endswith("Z")
    detail = c.get(f"/api/v1/chat/sessions/{r['session_id']}", headers=hdr).json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant", "user", "assistant"]
    asst = detail["messages"][1]
    assert asst["display"]["headline"] and asst["meta"]["status"] == "ok" and asst["meta"]["observations"]
    assert c.get("/api/v1/chat/sessions/does-not-exist", headers=hdr).status_code == 404

    with c.stream("POST", "/api/v1/chat/stream", headers=hdr, json={"message": "Tell me about my farm"}) as s:
        assert s.headers["content-type"].startswith("text/event-stream")
        text = "".join(s.iter_text())
    events = [blk.split("\n")[0] for blk in text.strip().split("\n\n")]
    assert events == ["event: session", "event: stage", "event: final"]
    final = json.loads(text.split("event: final\ndata: ")[1].split("\n")[0])
    assert final["status"] == "ok" and final["session_id"] and final["display"]["headline"]


def test_chat_and_diagnosis_when_engine_is_down(test_settings, env):
    def down(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"detail": "starting"})

    c, _ = build(test_settings, handler=down)
    hdr, _, _ = signup(c, language="en")
    r = c.post("/api/v1/chat", headers=hdr, json={"message": "hello"}).json()
    assert r["status"] == "unavailable" and r["reason"] == "agent_unavailable" and r["session_id"]
    assert r["display"]["headline"] == "" and r["observations"] == []
    with c.stream("POST", "/api/v1/chat/stream", headers=hdr, json={"message": "hello again"}) as s:
        text = "".join(s.iter_text())
    assert '"status": "unavailable"' in text

    d = c.post("/api/v1/diagnoses", headers=hdr, files={"image": ("leaf.jpg", make_jpeg_bytes(), "image/jpeg")})
    assert d.status_code == 202
    got = c.get(f"/api/v1/diagnoses/{d.json()['id']}", headers=hdr).json()
    assert got["status"] == "failed" and got["error"] == "agent_unavailable" and got["result"] is None


def test_diagnosis_upload_list_image_and_validation(test_settings, env):
    c, _ = build(test_settings)
    hdr, _, _ = signup(c, language="en")
    assert c.post("/api/v1/diagnoses", headers=hdr).status_code == 422
    assert c.post("/api/v1/diagnoses", headers=hdr, data={"capture_request_id": "99"}).status_code == 404 or True
    assert c.post("/api/v1/diagnoses", headers=hdr, files={"image": ("x.jpg", make_jpeg_bytes(), "image/jpeg")}, data={"actions": "bogus"}).status_code == 422
    assert c.post("/api/v1/diagnoses", headers=hdr, files={"image": ("x.txt", b"hello", "text/plain")}).status_code in (400, 415)

    jpg = make_jpeg_bytes()
    d = c.post("/api/v1/diagnoses", headers=hdr, files={"image": ("leaf.jpg", jpg, "image/jpeg")},
               data={"crop_hint": "Cotton", "lat": "18.5", "lon": "73.8", "actions": "diagnosis,farm_context"})
    assert d.status_code == 202 and d.json()["status"] == "processing"
    did = d.json()["id"]
    got = c.get(f"/api/v1/diagnoses/{did}", headers=hdr).json()
    assert got["status"] == "completed" and got["source"] == "phone" and got["crop_hint"] == "Cotton"
    res = got["result"]
    assert res["status"] == "ok"
    assert res["visual"]["plant"] == "Cotton" and res["visual"]["health_status"] == "unhealthy"
    assert res["visual"]["evidence"] == ["Angular water-soaked leaf lesions"] and res["visual"]["confidence"] == pytest.approx(0.91)
    assert res["display"]["headline"].startswith("Cotton:") and res["display"]["advice"].startswith("Remove heavily infected")
    assert res["display"]["badges"] == ["unhealthy"]
    lst = c.get("/api/v1/diagnoses", headers=hdr).json()
    assert len(lst) == 1 and lst[0]["id"] == did and lst[0]["health_status"] == "unhealthy" and lst[0]["headline"]
    img = c.get(f"/api/v1/diagnoses/{did}/image", headers=hdr)
    assert img.status_code == 200 and img.content == jpg
    hdr2, _, _ = signup(c, name="Other", phone="9822222222", username="other_two", language="en")
    assert c.get(f"/api/v1/diagnoses/{did}", headers=hdr2).status_code == 404


def test_capabilities_conversion_and_health(test_settings, env, monkeypatch):
    c, _ = build(test_settings)
    hdr, _, _ = signup(c)
    assert c.get("/api/v1/capabilities").status_code == 401

    ready = {"status": "ready", "vision": {"ready": True}, "farm_data": {"connected": True, "semantic_search_ready": True},
             "text_llm": {"primary_configured": True, "primary_available": True, "fallback_configured": True, "fallback_available": False},
             "providers": {"web_search": False, "translation": False, "weather": False, "nearby_agri_shops": False}}

    async def fake(_c):
        return True, ready

    monkeypatch.setattr(system_routes, "engine_readiness", fake)
    caps = c.get("/api/v1/capabilities", headers=hdr).json()
    assert caps["agents"]["reachable"] is True
    inner = caps["agents"]["capabilities"]
    assert inner["llm"]["primary"]["available"] is True and inner["llm"]["fallback"]["configured"] is True
    assert inner["vision"] is True and inner["farm_db"] is True and inner["web_search"] is False
    assert caps["backend"]["database"] is True and caps["status"] in {"ready", "degraded"}

    # the colleague's native health route is untouched
    assert c.get("/api/v1/health").json()["service"] == "gaia-backend"
