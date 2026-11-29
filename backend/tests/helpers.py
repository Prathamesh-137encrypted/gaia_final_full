"""Test helpers: fake agents server, registration flow, frame feeding, the worked example scenario."""

from __future__ import annotations

import io
import json
import re
from datetime import datetime, timedelta, timezone

import httpx
from PIL import Image

from app.gateway.agents import AgentsClient

UTC = timezone.utc
# 28 Nov 2026 07:00 IST == 01:30 UTC (the worked example from the design discussion)
BASE = datetime(2026, 11, 28, 1, 30, 0, tzinfo=UTC)
SERVICE_KEY = "test-service-key"


def sample_chat_response(request_id: str = "r1", english_message: str = "q", language: str = "en") -> dict:
    return {
        "request_id": request_id, "status": "ok", "reason": None, "language": language,
        "display": {"headline": "Soil moisture averaged 40.7%", "notes": ["Range 38.5-42.5%"], "charts": [],
                    "badges": ["farm_data"], "advice": "Irrigate lightly.", "follow_ups": []},
        "observations": [{"id": "o1", "sensor": "soil_moisture", "stat": "mean", "value": 40.7333, "unit": "%",
                          "count": 6, "basis": "windows_weighted", "start": None, "end": None, "source_call": "tc_1"}],
        "coverage": [], "sources": [], "answer_text": "Soil moisture averaged 40.7%. Irrigate lightly.",
        "details": {"trace": [], "provider": {"name": "llamacpp", "model": "qwen", "fallback_used": False},
                    "english_message": english_message, "english_answer": "Soil moisture averaged 40.7%.",
                    "latency_ms": 12, "warnings": []},
    }


def sample_diagnosis_response(request_id: str = "r1") -> dict:
    out = sample_chat_response(request_id)
    out["display"]["headline"] = "Possible early blight"
    out["visual"] = {"is_plant": True, "plant": "tomato", "health_status": "unhealthy",
                     "diagnosis": "early blight", "issue_categories": ["fungal"],
                     "evidence": ["concentric brown lesions", "yellow halo"], "assumptions": [], "severity": "moderate",
                     "confidence": 0.7, "image_quality": "good", "differential": []}
    out["environment"] = {"observations": [], "coverage": [], "note": "context only"}
    out["research"] = {"remedies": [], "verification": [], "sources": []}
    return out


class FakeAgents:
    """An in-process stand-in for the agents service (httpx.MockTransport)."""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.mode = "ok"  # ok | down | timeout | invalid | http500
        self.chat_response: dict | None = None
        self.diagnose_response: dict | None = None
        self.translate_map: dict[str, str] | None = {}
        self.capabilities_body: dict = {"status": "ready", "agents": {"agent_a": True, "agent_b": True}}

    def client(self) -> AgentsClient:
        return AgentsClient("http://agents", SERVICE_KEY, timeout=5, transport=httpx.MockTransport(self.handler))

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body = request.read()
        rec = {"path": path, "headers": dict(request.headers), "body": body}
        self.calls.append(rec)
        if self.mode == "down":
            raise httpx.ConnectError("refused", request=request)
        if self.mode == "timeout":
            raise httpx.ReadTimeout("slow", request=request)
        if request.headers.get("authorization") != f"Bearer {SERVICE_KEY}":
            return httpx.Response(401, json={"detail": "bad key"})
        if self.mode == "http500":
            return httpx.Response(500, json={"detail": "boom"})
        if path == "/capabilities":
            return httpx.Response(200, json=self.capabilities_body)
        if path == "/internal/v1/translate":
            payload = json.loads(body)
            if self.translate_map is None:
                return httpx.Response(503, json={"detail": "translation_unavailable"})
            texts = [self.translate_map.get(t, f"EN:{t}") for t in payload["texts"]]
            return httpx.Response(200, json={"texts": texts, "provider": "fake", "detected": payload["source"]})
        if path == "/internal/v1/agent-a/chat":
            payload = json.loads(body)
            rec["json"] = payload
            if self.mode == "invalid":
                return httpx.Response(200, json={"status": "ok", "display": "not-an-object"})
            resp = self.chat_response or sample_chat_response(payload["request_id"], f"EN:{payload['message']}",
                                                              payload["language"])
            if "text/event-stream" in request.headers.get("accept", ""):
                sse = (f"event: stage\ndata: {json.dumps({'name': 'planning', 'label': 'Planning'})}\n\n"
                       f"event: stage\ndata: {json.dumps({'name': 'writing', 'label': 'Writing'})}\n\n"
                       f"event: final\ndata: {json.dumps(resp)}\n\n")
                return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=sse.encode())
            return httpx.Response(200, json=resp)
        if path == "/internal/v1/agent-b/diagnose":
            m = re.search(rb'name="payload"\r\n\r\n(.*?)\r\n--', body, re.S)
            payload = json.loads(m.group(1)) if m else {}
            rec["json"] = payload
            rec["has_image"] = b'name="image"' in body
            if self.mode == "invalid":
                return httpx.Response(200, json={"nonsense": True})
            return httpx.Response(200, json=self.diagnose_response or sample_diagnosis_response(payload.get("request_id", "r")))
        return httpx.Response(404)

    def calls_to(self, path: str) -> list[dict]:
        return [c for c in self.calls if c["path"] == path]


def jpeg_bytes(size: tuple[int, int] = (64, 48), color=(30, 140, 60)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="JPEG")
    return buf.getvalue()


def png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), (200, 10, 10)).save(buf, format="PNG")
    return buf.getvalue()


# ---- registration through the real API ---------------------------------------

def admin_headers(client) -> dict:
    r = client.post("/api/v1/admin/login", json={"username": "admin", "password": "admin-pass"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['admin_token']}"}


def register(client, name="Ramesh Patil", phone="9876543210", username="ramesh", password="s3cretpass",
             language="en") -> dict:
    """Run the full admin-approved signup. Returns {headers, user, tokens, request_id, otp}."""
    r = client.post("/api/v1/auth/signup-request", json={"name": name, "phone": phone, "language": language})
    assert r.status_code == 200, r.text
    rid = r.json()["request_id"]
    ah = admin_headers(client)
    s = client.post(f"/api/v1/admin/requests/{rid}/send-otp", headers=ah)
    assert s.status_code == 200, s.text
    otp = s.json()["otp"]
    v = client.post("/api/v1/auth/verify-otp", json={"request_id": rid, "otp": otp})
    assert v.status_code == 200, v.text
    c = client.post("/api/v1/auth/complete", json={"setup_token": v.json()["setup_token"], "username": username,
                                                  "password": password})
    assert c.status_code == 200, c.text
    tokens = c.json()
    return {"headers": {"Authorization": f"Bearer {tokens['access_token']}"}, "user": tokens["user"],
            "tokens": tokens, "request_id": rid, "otp": otp, "admin": ah}


def add_device(client, reg: dict, name="Rover 1") -> dict:
    r = client.post("/api/v1/admin/devices", headers=reg["admin"], json={"user_id": reg["user"]["id"], "name": name})
    assert r.status_code == 200, r.text
    return r.json()


def backdate_device(db, device_id: str, ts: datetime | None = None) -> None:
    """Historical fixtures: move the device's creation (and its initial 'off' switch events) back in time."""
    import sqlalchemy as sa
    ts = ts or (BASE - timedelta(days=1))
    db.execute(sa.text("UPDATE devices SET created_at = :t WHERE id = :d"), {"t": ts, "d": device_id})
    db.execute(sa.text("UPDATE sensor_state_events SET ts = :t WHERE device_id = :d"), {"t": ts, "d": device_id})
    db.commit()


def device_headers(dev: dict) -> dict:
    return {"X-Device-Key": dev["device_key"]}


# ---- frame feeding --------------------------------------------------------------

def frame(seq: int, temp=26.8, hum=64.0, mq5=None, mq6=None, soil=512, dist=84.0, mq5_en=False, mq6_en=False, **extra):
    d = {"seq": seq, "uptime_ms": seq * 1000, "temp_c": temp, "humidity_pct": hum, "mq5_enabled": mq5_en,
         "mq5_raw": mq5, "mq6_enabled": mq6_en, "mq6_raw": mq6, "soil_raw": soil, "distance_cm": dist}
    d.update(extra)
    return d


def worked_example(db, device_id: str, base: datetime = BASE) -> None:
    """The scenario from the design discussion (28 Nov 2026, 07:00 IST):
    MQ6 powered at start (2 min warm-up), MQ5 off, soil toggle off until 07:06:00, Wi-Fi gap 07:05:00-07:08:20.
    Humidity: bucket 1 = 300 readings (2x63, 237x64, 61x66; mean 64.4), bucket 2 = 100 readings (mean 70.0)."""
    from app.db.models import Device
    from app.ingestion.telemetry import process_frame, set_desired

    device = db.get(Device, device_id)
    set_desired(db, device, "mq6", True, base - timedelta(seconds=1))
    hum1 = [63.0] * 2 + [64.0] * 237 + [66.0] * 61
    hum2 = [69.0] * 20 + [70.0] * 60 + [71.0] * 20
    seq = 0
    for i in range(300):
        seq += 1
        mq = 205 + (i % 17)
        process_frame(db, device, frame(seq, temp=26.8 + (i % 7) * 0.1, hum=hum1[i], mq6=mq, mq6_en=True),
                      base + timedelta(seconds=i))
    set_desired(db, device, "soil_moisture", True, base + timedelta(seconds=360))
    for j in range(100):
        seq += 1
        i = 500 + j
        process_frame(db, device, frame(seq, temp=26.8 + (i % 7) * 0.1, hum=hum2[j], mq6=205 + (i % 17), mq6_en=True,
                                        soil=450), base + timedelta(seconds=i))
    db.commit()
