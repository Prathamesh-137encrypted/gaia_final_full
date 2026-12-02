"""Direct Sarvam AI Bulbul TTS endpoint and capabilities tests."""

from __future__ import annotations

import base64
import json

import httpx

from app.tts import SarvamTTS, set_tts
from tests.helpers import register


def test_tts_requires_auth(client):
    r = client.post("/api/v1/tts", json={"text": "Hello"})
    assert r.status_code == 401


def test_tts_returns_503_when_not_configured(client):
    reg = register(client)
    set_tts(None)
    r = client.post("/api/v1/tts", json={"text": "Soil moisture is adequate."}, headers=reg["headers"])
    assert r.status_code == 503 and r.json()["detail"] == "tts_not_configured"


def test_tts_synthesizes_wav_in_user_or_requested_language(client):
    reg = register(client, language="mr")
    captured: list[dict] = []
    wav = b"RIFF\x24\x00\x00\x00WAVEfmt "

    def handler(req: httpx.Request) -> httpx.Response:
        captured.append({
            "url": str(req.url),
            "key": req.headers.get("api-subscription-key"),
            "body": json.loads(req.content),
        })
        return httpx.Response(200, json={"request_id": "req-1", "audios": [base64.b64encode(wav).decode()]})

    set_tts(SarvamTTS("sk_test_key", model="bulbul:v3", speaker="shubh",
                      client=httpx.Client(transport=httpx.MockTransport(handler))))

    r1 = client.post("/api/v1/tts", json={"text": "  नमस्कार शेतकरी  "}, headers=reg["headers"])
    assert r1.status_code == 200
    assert r1.headers["content-type"].startswith("audio/wav")
    assert r1.content == wav
    assert captured[0]["url"] == "https://api.sarvam.ai/text-to-speech"
    assert captured[0]["key"] == "sk_test_key"
    assert captured[0]["body"] == {
        "text": "नमस्कार शेतकरी",
        "target_language_code": "mr-IN",
        "model": "bulbul:v3",
        "speaker": "shubh",
    }

    r2 = client.post("/api/v1/tts", json={"text": "Weather looks clear.", "language": "hi"}, headers=reg["headers"])
    assert r2.status_code == 200
    assert captured[1]["body"]["target_language_code"] == "hi-IN"


def test_tts_maps_upstream_errors_and_reports_capabilities(client):
    reg = register(client)

    def fail_handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(502, json={"error": "upstream"})

    svc = SarvamTTS("sk_test_key", client=httpx.Client(transport=httpx.MockTransport(fail_handler)))
    set_tts(svc)

    cap = client.get("/api/v1/capabilities", headers=reg["headers"]).json()
    assert cap["backend"]["tts"] == {
        "configured": True, "available": True, "provider": "sarvam", "model": "bulbul:v3",
    }

    r = client.post("/api/v1/tts", json={"text": "Hello"}, headers=reg["headers"])
    assert r.status_code == 502 and r.json()["detail"] == "tts_http_502"
