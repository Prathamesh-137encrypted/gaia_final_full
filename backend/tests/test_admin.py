import pytest

from app.config import reset_settings
from app.core.security import control_key, hash_password

from .helpers import add_device, admin_headers, register


def test_admin_login_and_token_required(client):
    assert client.get("/api/v1/admin/overview").status_code == 401
    assert client.get("/api/v1/admin/overview", headers={"Authorization": "Bearer nope"}).status_code == 401
    bad = client.post("/api/v1/admin/login", json={"username": "admin", "password": "wrong"})
    assert bad.status_code == 401
    assert client.post("/api/v1/admin/login", json={"username": "admin", "password": "admin-pass"}).status_code == 200


def test_user_token_is_not_an_admin_token(client):
    reg = register(client, phone="9000011111", username="notadmin1")
    assert client.get("/api/v1/admin/overview", headers=reg["headers"]).status_code == 401


def test_admin_lockout_after_five_failures(client):
    for _ in range(5):
        assert client.post("/api/v1/admin/login", json={"username": "admin", "password": "x"}).status_code == 401
    r = client.post("/api/v1/admin/login", json={"username": "admin", "password": "admin-pass"})
    assert r.status_code == 429 and r.json()["detail"] == "locked"


def test_admin_login_with_argon2_hash(client, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password("hashed-pass"))
    monkeypatch.setenv("ADMIN_PASSWORD", "")
    reset_settings()
    try:
        assert client.post("/api/v1/admin/login", json={"username": "admin", "password": "admin-pass"}).status_code == 401
        assert client.post("/api/v1/admin/login", json={"username": "admin", "password": "hashed-pass"}).status_code == 200
        assert client.post("/api/v1/admin/login", json={"username": "other", "password": "hashed-pass"}).status_code == 401
    finally:
        monkeypatch.undo()
        reset_settings()


def test_admin_not_configured(client, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", "")
    reset_settings()
    try:
        assert client.post("/api/v1/admin/login", json={"username": "admin", "password": ""}).status_code == 503
    finally:
        monkeypatch.undo()
        reset_settings()


def test_overview_requests_users_and_disable(client):
    ah = admin_headers(client)
    assert client.get("/api/v1/admin/overview", headers=ah).json() == {
        "active_users": 0, "pending_requests": 0, "rovers_online": 0}
    reg = register(client, name="Active One", phone="9000011112", username="active1")
    client.post("/api/v1/auth/signup-request", json={"name": "Pending Two", "phone": "9000011113", "language": "hi"})
    ov = client.get("/api/v1/admin/overview", headers=ah).json()
    assert ov["active_users"] == 1 and ov["pending_requests"] == 1

    pending = client.get("/api/v1/admin/requests?status=pending", headers=ah).json()
    assert len(pending) == 1
    assert pending[0]["name"] == "Pending Two" and pending[0]["phone"] == "+919000011113"
    assert pending[0]["purpose"] == "signup" and pending[0]["language"] == "hi" and pending[0]["status"] == "pending"
    assert client.get("/api/v1/admin/requests?status=bogus", headers=ah).status_code == 422
    allrows = client.get("/api/v1/admin/requests?status=all", headers=ah).json()
    assert {r["status"] for r in allrows} == {"verified", "pending"}

    sent = client.post(f"/api/v1/admin/requests/{pending[0]['id']}/send-otp", headers=ah)
    assert sent.status_code == 200
    assert len(client.get("/api/v1/admin/requests?status=sent", headers=ah).json()) == 1
    assert client.get("/api/v1/admin/requests?status=pending", headers=ah).json() == []

    users = client.get("/api/v1/admin/users", headers=ah).json()
    assert {u["username"] for u in users} == {"active1", None}
    uid = reg["user"]["id"]
    assert client.post(f"/api/v1/admin/users/{uid}/disable", headers=ah).status_code == 200
    assert client.post("/api/v1/auth/login", json={"identifier": "active1", "password": "s3cretpass"}).status_code == 401
    assert client.get("/api/v1/me", headers=reg["headers"]).status_code == 401  # tokens stop working too


def test_reject_request(client):
    ah = admin_headers(client)
    r = client.post("/api/v1/auth/signup-request", json={"name": "Reject Me", "phone": "9000011114", "language": "en"})
    rid = r.json()["request_id"]
    assert client.post(f"/api/v1/admin/requests/{rid}/reject", headers=ah).json()["status"] == "rejected"
    assert client.get(f"/api/v1/auth/signup-request/{rid}").json()["status"] == "rejected"
    assert client.post("/api/v1/admin/requests/does-not-exist/reject", headers=ah).status_code == 404


def test_register_device_returns_keys_and_stable_control_key(client):
    reg = register(client, phone="9000011115", username="owner1")
    dev = add_device(client, reg, "North rover")
    assert dev["device_id"] == "rover-01"
    assert len(dev["device_key"]) >= 24
    assert dev["control_key"] == control_key("rover-01") and len(dev["control_key"]) == 24
    int(dev["control_key"], 16)  # hex
    second = add_device(client, reg, "Second")
    assert second["device_id"] == "rover-02" and second["control_key"] != dev["control_key"]
    assert control_key("rover-01") == control_key("rover-01")  # derived, stable
    listed = client.get("/api/v1/admin/devices", headers=reg["admin"]).json()
    assert [d["id"] for d in listed] == ["rover-01", "rover-02"] and listed[0]["owner"] == "Ramesh Patil"
    assert "device_key" not in listed[0] and "key_hash" not in listed[0]


def test_register_device_for_unknown_user(client):
    ah = admin_headers(client)
    r = client.post("/api/v1/admin/devices", headers=ah, json={"user_id": "nope", "name": "x"})
    assert r.status_code == 404
