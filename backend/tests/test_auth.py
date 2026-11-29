from datetime import timedelta

import sqlalchemy as sa

from app.db.models import Farm, OtpRequest, User
from app.core.timeutil import utcnow

from .helpers import admin_headers, register


def test_full_signup_flow_creates_active_user_and_farm(client, db):
    reg = register(client, name="Ramesh Patil", phone="98765 43210", username="Ramesh_P", language="mr")
    assert reg["user"]["username"] == "Ramesh_P"
    assert reg["user"]["phone"] == "+919876543210"
    assert reg["user"]["language"] == "mr"
    farm = db.scalars(sa.select(Farm)).one()
    assert farm.owner_user_id == reg["user"]["id"] and farm.timezone == "Asia/Kolkata"
    me = client.get("/api/v1/me", headers=reg["headers"]).json()
    assert me["farm"]["id"] == farm.id and me["user"]["theme"] == "system"


def test_status_polling_and_otp_is_stored_hashed(client, db):
    r = client.post("/api/v1/auth/signup-request", json={"name": "Sita Devi", "phone": "9123456780", "language": "hi"})
    rid = r.json()["request_id"]
    assert client.get(f"/api/v1/auth/signup-request/{rid}").json()["status"] == "pending"
    s = client.post(f"/api/v1/admin/requests/{rid}/send-otp", headers=admin_headers(client)).json()
    assert client.get(f"/api/v1/auth/signup-request/{rid}").json()["status"] == "sent"
    assert s["message"] == (f"GAIA: Your verification code is {s['otp']}. Valid for 10 minutes. Do not share it.")
    req = db.get(OtpRequest, rid)
    assert req.otp_hash and s["otp"] not in req.otp_hash and len(req.otp_hash) == 64


def test_wrong_otp_locks_after_five_attempts_and_resend_resets(client, db):
    r = client.post("/api/v1/auth/signup-request", json={"name": "Anil Kumar", "phone": "9000000001", "language": "en"})
    rid = r.json()["request_id"]
    ah = admin_headers(client)
    otp = client.post(f"/api/v1/admin/requests/{rid}/send-otp", headers=ah).json()["otp"]
    wrong = "000000" if otp != "000000" else "111111"
    for i in range(5):
        resp = client.post("/api/v1/auth/verify-otp", json={"request_id": rid, "otp": wrong})
        assert resp.status_code == 400
        assert resp.json()["detail"]["attempts_left"] == 4 - i
    assert client.post("/api/v1/auth/verify-otp", json={"request_id": rid, "otp": otp}).status_code == 429
    new = client.post(f"/api/v1/admin/requests/{rid}/send-otp", headers=ah).json()["otp"]  # resend regenerates
    assert client.post("/api/v1/auth/verify-otp", json={"request_id": rid, "otp": new}).status_code == 200


def test_expired_otp_and_unsent_request(client, db):
    r = client.post("/api/v1/auth/signup-request", json={"name": "Anil Kumar", "phone": "9000000002", "language": "en"})
    rid = r.json()["request_id"]
    assert client.post("/api/v1/auth/verify-otp", json={"request_id": rid, "otp": "123456"}).status_code == 400
    otp = client.post(f"/api/v1/admin/requests/{rid}/send-otp", headers=admin_headers(client)).json()["otp"]
    req = db.get(OtpRequest, rid)
    req.expires_at = utcnow() - timedelta(minutes=1)
    db.commit()
    assert client.get(f"/api/v1/auth/signup-request/{rid}").json()["status"] == "expired"
    assert client.post("/api/v1/auth/verify-otp", json={"request_id": rid, "otp": otp}).status_code == 410


def test_username_rules_uniqueness_and_password_length(client):
    register(client, phone="9000000003", username="Farmer1")
    assert client.get("/api/v1/auth/username-available?u=farmer1").json()["available"] is False  # case-insensitive
    assert client.get("/api/v1/auth/username-available?u=1farmer").json() == {"available": False, "reason": "invalid"}
    assert client.get("/api/v1/auth/username-available?u=newname").json()["available"] is True

    r = client.post("/api/v1/auth/signup-request", json={"name": "Other One", "phone": "9000000004", "language": "en"})
    rid = r.json()["request_id"]
    otp = client.post(f"/api/v1/admin/requests/{rid}/send-otp", headers=admin_headers(client)).json()["otp"]
    token = client.post("/api/v1/auth/verify-otp", json={"request_id": rid, "otp": otp}).json()["setup_token"]
    assert client.post("/api/v1/auth/complete", json={"setup_token": token, "username": "9bad", "password": "longenough1"}).status_code == 422
    assert client.post("/api/v1/auth/complete", json={"setup_token": token, "username": "FARMER1", "password": "longenough1"}).status_code == 409
    assert client.post("/api/v1/auth/complete", json={"setup_token": token, "username": "okname", "password": "short"}).status_code == 422
    ok = client.post("/api/v1/auth/complete", json={"setup_token": token, "username": "okname", "password": "longenough1"})
    assert ok.status_code == 200
    # setup token is single use
    assert client.post("/api/v1/auth/complete", json={"setup_token": token, "username": "again1", "password": "longenough1"}).status_code == 400


def test_signup_for_registered_phone_conflicts(client):
    register(client, phone="9000000005", username="first1")
    r = client.post("/api/v1/auth/signup-request", json={"name": "Dup Phone", "phone": "+91 90000 00005", "language": "en"})
    assert r.status_code == 409


def test_login_by_username_or_phone_with_generic_errors(client):
    register(client, phone="9876500001", username="Kisan01", password="goodpassword")
    for ident in ("kisan01", "KISAN01", "9876500001", "+919876500001", "+91 98765 00001"):
        r = client.post("/api/v1/auth/login", json={"identifier": ident, "password": "goodpassword"})
        assert r.status_code == 200, ident
        assert r.json()["user"]["username"] == "Kisan01"
    wrong = client.post("/api/v1/auth/login", json={"identifier": "kisan01", "password": "nope-nope"})
    unknown = client.post("/api/v1/auth/login", json={"identifier": "ghost", "password": "nope-nope"})
    unknown_phone = client.post("/api/v1/auth/login", json={"identifier": "9111111111", "password": "nope-nope"})
    assert wrong.status_code == unknown.status_code == unknown_phone.status_code == 401
    assert wrong.json() == unknown.json() == unknown_phone.json() == {"detail": "invalid_credentials"}


def test_login_rate_limit(client):
    register(client, phone="9876500002", username="limited1", password="goodpassword")
    for _ in range(10):
        assert client.post("/api/v1/auth/login", json={"identifier": "limited1", "password": "wrongpass1"}).status_code == 401
    assert client.post("/api/v1/auth/login", json={"identifier": "limited1", "password": "goodpassword"}).status_code == 429


def test_refresh_and_auth_required(client):
    reg = register(client, phone="9876500003", username="refresh1")
    assert client.get("/api/v1/me").status_code == 401
    assert client.get("/api/v1/me", headers={"Authorization": "Bearer garbage"}).status_code == 401
    new = client.post("/api/v1/auth/refresh", json={"refresh_token": reg["tokens"]["refresh_token"]})
    assert new.status_code == 200
    assert client.get("/api/v1/me", headers={"Authorization": f"Bearer {new.json()['access_token']}"}).status_code == 200
    # an access token is not a refresh token
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": reg["tokens"]["access_token"]}).status_code == 401


def test_reset_flow_identical_responses_and_password_change(client, db):
    reg = register(client, phone="9876500004", username="reset1", password="oldpassword1")
    known = client.post("/api/v1/auth/reset-request", json={"phone": "9876500004"})
    unknown = client.post("/api/v1/auth/reset-request", json={"phone": "9876599999"})
    assert known.status_code == unknown.status_code == 200
    assert set(known.json()) == set(unknown.json()) == {"request_id", "status"}
    assert known.json()["status"] == unknown.json()["status"] == "pending"
    assert client.get(f"/api/v1/auth/signup-request/{unknown.json()['request_id']}").json()["status"] == "pending"

    rid = known.json()["request_id"]
    otp = client.post(f"/api/v1/admin/requests/{rid}/send-otp", headers=reg["admin"]).json()["otp"]
    token = client.post("/api/v1/auth/verify-otp", json={"request_id": rid, "otp": otp}).json()["setup_token"]
    done = client.post("/api/v1/auth/complete", json={"setup_token": token, "password": "brandnewpass1"})
    assert done.status_code == 200 and done.json()["user"]["username"] == "reset1"
    assert client.post("/api/v1/auth/login", json={"identifier": "reset1", "password": "oldpassword1"}).status_code == 401
    assert client.post("/api/v1/auth/login", json={"identifier": "reset1", "password": "brandnewpass1"}).status_code == 200

    # a reset for a phone without an account can never be completed
    rid2 = unknown.json()["request_id"]
    otp2 = client.post(f"/api/v1/admin/requests/{rid2}/send-otp", headers=reg["admin"]).json()["otp"]
    token2 = client.post("/api/v1/auth/verify-otp", json={"request_id": rid2, "otp": otp2}).json()["setup_token"]
    assert client.post("/api/v1/auth/complete", json={"setup_token": token2, "password": "whatever123"}).status_code == 400


def test_profile_patch_language_theme_farm(client):
    reg = register(client, phone="9876500005", username="profile1")
    r = client.patch("/api/v1/me", headers=reg["headers"], json={
        "language": "ta", "theme": "dark", "farm": {"state": "Maharashtra", "district": "Pune", "lat": 18.5, "lon": 73.8}})
    assert r.status_code == 200
    body = r.json()
    assert body["user"]["language"] == "ta" and body["user"]["theme"] == "dark"
    assert body["farm"]["state"] == "Maharashtra" and body["farm"]["lat"] == 18.5
    assert client.patch("/api/v1/me", headers=reg["headers"], json={"language": "xx"}).status_code == 422
    assert client.patch("/api/v1/me", headers=reg["headers"], json={"theme": "neon"}).status_code == 422
    again = client.get("/api/v1/me", headers=reg["headers"]).json()
    assert again["user"]["language"] == "ta"


def test_invalid_signup_inputs(client):
    assert client.post("/api/v1/auth/signup-request", json={"name": "A", "phone": "9000000009", "language": "en"}).status_code == 422
    assert client.post("/api/v1/auth/signup-request", json={"name": "Valid Name", "phone": "123", "language": "en"}).status_code == 422
    assert client.post("/api/v1/auth/signup-request", json={"name": "Valid Name", "phone": "9000000009", "language": "fr"}).status_code == 422


def test_rejected_request_cannot_be_completed(client, db):
    r = client.post("/api/v1/auth/signup-request", json={"name": "Nope Nope", "phone": "9000000010", "language": "en"})
    rid = r.json()["request_id"]
    ah = admin_headers(client)
    assert client.post(f"/api/v1/admin/requests/{rid}/reject", headers=ah).status_code == 200
    assert client.post(f"/api/v1/admin/requests/{rid}/send-otp", headers=ah).status_code in (200, 409)
    assert db.scalars(sa.select(User).where(User.phone == "+919000000010")).one().status in ("rejected", "pending")
    assert client.post("/api/v1/auth/login", json={"identifier": "9000000010", "password": "whatever12"}).status_code == 401
