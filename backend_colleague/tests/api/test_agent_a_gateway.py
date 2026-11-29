"""Backend Agent A gateway, session persistence, RBAC, and unavailable TextLLM tests."""

from __future__ import annotations

import json

import httpx
from fastapi.testclient import TestClient

from app.agent_gateway import AgentGatewayClient
from app.container import Container
from app.infrastructure.database.session import create_db_engine, create_test_schema
from app.main import create_app
from tests.conftest import valid_agent_a_payload


def _build_client(test_settings, *, handler):
    engine = create_db_engine(test_settings)
    create_test_schema(engine)
    transport = httpx.MockTransport(handler)
    gateway = AgentGatewayClient(
        test_settings,
        async_transport=transport,
        sync_transport=transport,
        max_connect_retries=0,
    )
    container = Container.build(test_settings, engine=engine, agent_gateway=gateway)
    app = create_app(settings=test_settings, container=container)
    return TestClient(app), container


def test_agent_a_gateway_auth_rbac_history_persistence_and_unavailable(test_settings) -> None:
    seen_requests: list[dict] = []
    mode_state = {"mode": "ok"}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/internal/v1/agent-a/chat"
        assert request.headers["Authorization"] == "Bearer test-engine-token"
        assert request.headers["X-GAIA-Service-Token"] == "test-engine-token"
        body = json.loads(request.content.decode("utf-8"))
        seen_requests.append(body)
        if mode_state["mode"] == "unavailable":
            return httpx.Response(
                200,
                json=valid_agent_a_payload(
                    request_id=body["request_id"],
                    session_id=body["session_id"],
                    language=body["language"],
                    status="unavailable",
                    answer="Text generation model is unavailable (text_llm_not_configured).",
                    unavailable_integrations=["text_llm"],
                ),
            )
        return httpx.Response(
            200,
            json=valid_agent_a_payload(
                request_id=body["request_id"],
                session_id=body["session_id"],
                mode=body["mode"],
                language=body["language"],
            ),
        )

    client, container = _build_client(test_settings, handler=handler)

    try:
        # 1. Unauthenticated request blocked cleanly
        assert client.post("/api/v1/assistant/chat", json={"message": "Hello"}).status_code == 401

        tok_owner = client.post(
            "/api/v1/auth/dev-token",
            json={"email": "owner_a@farm.local", "display_name": "Owner A", "preferred_language": "mr"},
        ).json()["access_token"]
        tok_other = client.post(
            "/api/v1/auth/dev-token",
            json={"email": "other_a@farm.local", "display_name": "Other A"},
        ).json()["access_token"]
        hdr_owner = {"Authorization": f"Bearer {tok_owner}"}
        hdr_other = {"Authorization": f"Bearer {tok_other}"}

        farm = client.post(
            "/api/v1/farms",
            headers=hdr_owner,
            json={"name": "Demo Sahyadri", "latitude": 18.52, "longitude": 73.85},
        ).json()
        farm_id = farm["id"]
        plot = client.post(
            f"/api/v1/farms/{farm_id}/plots",
            headers=hdr_owner,
            json={"name": "North Cotton", "crop_name": "Cotton"},
        ).json()
        plot_id = plot["id"]

        # 2. Cross-user unauthorized farm_id rejected with 403 before calling Engine
        forbidden = client.post(
            "/api/v1/assistant/chat",
            headers=hdr_other,
            json={"farm_id": farm_id, "message": "What was the average soil moisture yesterday?"},
        )
        assert forbidden.status_code == 403
        assert seen_requests == []

        # 3. Turn 1: Authorized Query My Farm in Marathi
        r1 = client.post(
            "/api/v1/assistant/chat",
            headers=hdr_owner,
            json={
                "farm_id": farm_id,
                "plot_id": plot_id,
                "mode": "query_my_farm",
                "language": "mr",
                "message": "What was the average soil moisture yesterday?",
            },
        )
        assert r1.status_code == 200
        b1 = r1.json()
        sess_id = b1["session_id"]
        assert b1["response"]["status"] == "completed"
        assert seen_requests[0]["trusted_context"]["farm_id"] == farm_id
        assert seen_requests[0]["trusted_context"]["farm_authorized"] is True
        assert seen_requests[0]["trusted_context"]["registered_farm_location"]["latitude"] == 18.52
        assert seen_requests[0]["conversation_history"] == []

        # 4. Turn 2: Same session persists and passes bounded conversation_history to stateless Engine
        r2 = client.post(
            "/api/v1/assistant/chat",
            headers=hdr_owner,
            json={
                "session_id": sess_id,
                "mode": "open_ended",
                "language": "en",
                "message": "Should I irrigate today given that average?",
            },
        )
        assert r2.status_code == 200
        assert len(seen_requests[1]["conversation_history"]) == 2
        assert seen_requests[1]["conversation_history"][0]["role"] == "user"
        assert seen_requests[1]["conversation_history"][1]["role"] == "assistant"

        # 5. Cross-user access to owner's session blocked (400/404)
        assert client.get(f"/api/v1/assistant/sessions/{sess_id}", headers=hdr_other).status_code == 404
        assert (
            client.post(
                "/api/v1/assistant/chat",
                headers=hdr_other,
                json={"session_id": sess_id, "message": "Hijack session"},
            ).status_code
            == 400
        )

        # 6. Persisted session & message history readable by owner
        hist = client.get(f"/api/v1/assistant/sessions/{sess_id}", headers=hdr_owner)
        assert hist.status_code == 200
        assert len(hist.json()["messages"]) == 4

        # 7. When TextLLM is unconfigured on Engine, Engine returns status="unavailable" cleanly and Backend persists it
        mode_state["mode"] = "unavailable"
        r3 = client.post(
            "/api/v1/assistant/chat",
            headers=hdr_owner,
            json={"session_id": sess_id, "mode": "query_my_farm", "message": "Summarize humidity"},
        )
        assert r3.status_code == 200
        assert r3.json()["response"]["status"] == "unavailable"
        assert "text_llm" in r3.json()["response"]["unavailable_integrations"]
    finally:
        container.engine.dispose()
