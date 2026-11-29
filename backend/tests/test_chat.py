"""Chat gateway: trusted context, persistence (original + English + display), history, SSE relay, failure modes."""

import json

import sqlalchemy as sa

from app.db.models import ChatMessage, ChatSession

from .helpers import register, sample_chat_response


def chat(client, reg, message="what is my soil moisture?", session_id=None, path="/api/v1/chat"):
    body = {"message": message}
    if session_id:
        body["session_id"] = session_id
    return client.post(path, json=body, headers=reg["headers"])


def parse_sse(text: str) -> list[tuple[str, dict]]:
    out = []
    for block in text.strip().split("\n\n"):
        ev = data = None
        for line in block.splitlines():
            if line.startswith("event:"):
                ev = line[6:].strip()
            elif line.startswith("data:"):
                data = json.loads(line[5:].strip())
        if ev:
            out.append((ev, data))
    return out


def test_chat_roundtrip_persists_both_messages(client, db, agents):
    reg = register(client, phone="9600000001", username="chat1", language="mr")
    r = chat(client, reg, "माझ्या मातीतील ओलावा किती आहे?")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["display"]["headline"] == "Soil moisture averaged 40.7%"
    assert body["session_id"] and body["message_id"]
    msgs = list(db.scalars(sa.select(ChatMessage).order_by(ChatMessage.id)))
    assert [m.role for m in msgs] == ["user", "assistant"]
    assert msgs[0].content == "माझ्या मातीतील ओलावा किती आहे?"  # original language kept
    assert msgs[0].content_en == "EN:माझ्या मातीतील ओलावा किती आहे?"  # English version from the agent
    assert msgs[1].content_en == "Soil moisture averaged 40.7%." and msgs[1].display["badges"] == ["farm_data"]
    assert msgs[1].meta["observations"][0]["value"] == 40.7333 and msgs[1].meta["details"]["provider"]["name"] == "llamacpp"
    assert db.scalars(sa.select(ChatSession)).one().title.startswith("माझ्या")


def test_agent_receives_trusted_context_and_service_key(client, db, agents):
    reg = register(client, phone="9600000002", username="chat2", language="hi")
    client.patch("/api/v1/me", headers=reg["headers"], json={"farm": {"state": "Maharashtra", "district": "Pune",
                                                                      "lat": 18.52, "lon": 73.85}})
    chat(client, reg, "hello")
    call = agents.calls_to("/internal/v1/agent-a/chat")[0]
    assert call["headers"]["authorization"] == "Bearer test-service-key"
    p = call["json"]
    farm = db.scalar(sa.text("SELECT id FROM farms"))
    assert p["context"]["farm_id"] == farm and p["context"]["user_id"] == reg["user"]["id"]
    assert p["context"]["farm"] == {"name": "Ramesh Patil's farm", "state": "Maharashtra", "district": "Pune",
                                    "timezone": "Asia/Kolkata", "lat": 18.52, "lon": 73.85}
    assert p["context"]["language"] == "hi" and p["language"] == "hi" and p["message"] == "hello"
    assert p["context"]["request_id"] == p["request_id"] and p["history"] == []
    assert "mode" not in p  # no mode switch: the agent decides which tools to use


def test_history_uses_english_texts_and_is_capped(client, db, agents):
    reg = register(client, phone="9600000003", username="chat3")
    first = chat(client, reg, "first question").json()
    sid = first["session_id"]
    chat(client, reg, "second question", sid)
    h = agents.calls_to("/internal/v1/agent-a/chat")[1]["json"]["history"]
    assert h == [{"role": "user", "content": "EN:first question"},
                 {"role": "assistant", "content": "Soil moisture averaged 40.7%."}]
    for i in range(8):
        chat(client, reg, f"q{i}", sid)
    last = agents.calls_to("/internal/v1/agent-a/chat")[-1]["json"]["history"]
    assert len(last) == 12 and last[-1]["role"] == "assistant"  # last 6 turns (12 messages)


def test_stream_relays_stages_and_persists(client, db, agents):
    reg = register(client, phone="9600000004", username="chat4")
    r = chat(client, reg, "stream me", path="/api/v1/chat/stream")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(r.text)
    names = [e for e, _ in events]
    assert names == ["session", "stage", "stage", "final"]
    assert [d["name"] for e, d in events if e == "stage"] == ["planning", "writing"]
    final = events[-1][1]
    assert final["status"] == "ok" and final["session_id"] == events[0][1]["session_id"] and final["message_id"]
    assert db.scalar(sa.select(sa.func.count()).select_from(ChatMessage)) == 2
    assert agents.calls_to("/internal/v1/agent-a/chat")[0]["headers"]["accept"] == "text/event-stream"


def test_agents_down_returns_unavailable_without_fake_answer(client, db, agents):
    reg = register(client, phone="9600000005", username="chat5")
    agents.mode = "down"
    r = chat(client, reg)
    assert r.status_code == 200
    b = r.json()
    assert b["status"] == "unavailable" and b["reason"] == "agents_unreachable" and b["message_id"] is None
    assert b["display"]["headline"] == "" and b["display"]["notes"] == []
    assert [m.role for m in db.scalars(sa.select(ChatMessage))] == ["user"]  # the user's message is kept
    s = chat(client, reg, path="/api/v1/chat/stream")
    events = parse_sse(s.text)
    assert events[-1][0] == "final" and events[-1][1]["reason"] == "agents_unreachable"


def test_timeout_invalid_and_http_errors_are_mapped(client, db, agents):
    reg = register(client, phone="9600000006", username="chat6")
    for mode, reason in (("timeout", "agent_timeout"), ("invalid", "invalid_agent_response"), ("http500", "agent_http_500")):
        agents.mode = mode
        b = chat(client, reg).json()
        assert b["status"] == "unavailable" and b["reason"] == reason, mode


def test_agent_reported_unavailable_is_not_stored_as_an_answer(client, db, agents):
    reg = register(client, phone="9600000007", username="chat7")
    resp = sample_chat_response()
    resp.update({"status": "unavailable", "reason": "text_llm_unavailable"})
    agents.chat_response = resp
    b = chat(client, reg).json()
    assert b["status"] == "unavailable" and b["reason"] == "text_llm_unavailable" and b["message_id"] is None
    resp.update({"status": "partial", "reason": "text_llm_unavailable"})
    b = chat(client, reg, "again").json()
    assert b["status"] == "partial" and b["message_id"]  # partial answers (numbers without prose) are kept


def test_sessions_list_detail_and_ownership(client, db, agents):
    a = register(client, phone="9600000008", username="chat8")
    b = register(client, name="Other Person", phone="9600000009", username="chat9")
    sid = chat(client, a, "my first question").json()["session_id"]
    lst = client.get("/api/v1/chat/sessions", headers=a["headers"]).json()
    assert [s["id"] for s in lst] == [sid] and lst[0]["title"] == "my first question"
    d = client.get(f"/api/v1/chat/sessions/{sid}", headers=a["headers"]).json()
    assert [m["role"] for m in d["messages"]] == ["user", "assistant"]
    assert d["messages"][1]["display"]["headline"] and d["messages"][1]["observations"]
    assert client.get(f"/api/v1/chat/sessions/{sid}", headers=b["headers"]).status_code == 404
    assert chat(client, b, "intrude", session_id=sid).status_code == 404
    assert client.get("/api/v1/chat/sessions", headers=b["headers"]).json() == []
    assert client.get("/api/v1/chat/sessions/nope", headers=a["headers"]).status_code == 404


def test_chat_requires_auth_and_valid_body(client):
    assert client.post("/api/v1/chat", json={"message": "hi"}).status_code == 401
    reg = register(client, phone="9600000010", username="chat10")
    assert client.post("/api/v1/chat", json={"message": ""}, headers=reg["headers"]).status_code == 422
