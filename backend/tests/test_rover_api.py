"""App-facing rover endpoints + the device camera routes (preview, capture, switches, drive-control info)."""

from datetime import timedelta

import sqlalchemy as sa

from app.api.rover import rover_status
from app.core.security import control_key
from app.core.timeutil import utcnow
from app.db.models import CameraCommand, Device, Farm, User

from .helpers import add_device, device_headers, frame, jpeg_bytes, png_bytes, register


def setup(client, phone="9500000001", username="rov1"):
    reg = register(client, phone=phone, username=username)
    dev = add_device(client, reg)
    return reg, dev


def post_frame(client, dev, seq=1, **kw):
    r = client.post("/api/telemetry", json=frame(seq, **kw), headers=device_headers(dev))
    assert r.status_code == 200, r.text
    return r.json()


def status(client, reg):
    r = client.get("/api/v1/rover/status", headers=reg["headers"])
    assert r.status_code == 200, r.text
    return r.json()


def test_status_requires_auth_and_a_device(client):
    reg = register(client, phone="9500000002", username="nodev")
    assert client.get("/api/v1/rover/status").status_code == 401
    r = client.get("/api/v1/rover/status", headers=reg["headers"])
    assert r.status_code == 404 and r.json()["detail"] == "no_device"


def test_status_before_any_frame(client):
    reg, dev = setup(client)
    s = status(client, reg)
    assert s["online"] is False and s["last_seen"] is None and s["device_id"] == dev["device_id"]
    assert s["session"] is None and s["control"] is None and s["distance_cm"] is None
    assert s["driving"] is False and s["obstacle"] is None and s["last_values"] == {}
    assert {k: v["desired"] for k, v in s["switches"].items()} == {"soil_moisture": False, "mq5": False, "mq6": False}


def test_status_after_telemetry_includes_drive_extras_and_control(client):
    import json

    reg, dev = setup(client)
    post_frame(client, dev, 1, obstacle=1, drive_l=120, drive_r=120)
    s = status(client, reg)
    assert s["online"] is True and s["session"]["open"] is True
    assert s["distance_cm"] == 84.0 and s["obstacle"] is True and s["driving"] is True
    assert s["last_values"]["temperature"] == 26.8 and s["last_values"]["humidity"] == 64.0
    assert "mq5" not in s["last_values"] and s["last_values_at"] is not None
    # Control key and internal rover URL must NEVER be sent to Flutter client endpoints.
    assert s["control"] == {"available": True, "via": "backend"}
    assert dev["control_key"] not in json.dumps(s)
    post_frame(client, dev, 2, obstacle=0, drive_l=0, drive_r=0)
    s2 = status(client, reg)
    assert s2["obstacle"] is False and s2["driving"] is False


def test_control_key_is_stable_and_derived_not_stored(client, db):
    reg, dev = setup(client)
    post_frame(client, dev, 1)
    assert status(client, reg)["control"] == {"available": True, "via": "backend"}
    assert control_key(dev["device_id"]) == dev["control_key"] == control_key(dev["device_id"])
    cols = [c[0] for c in db.execute(sa.text(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'devices'"))]
    assert not any("control" in c for c in cols)  # derived, not stored


def test_control_is_null_when_the_device_was_not_seen_for_two_minutes(client, db):
    reg, dev = setup(client)
    post_frame(client, dev, 1)
    assert status(client, reg)["control"] is not None
    db.execute(sa.update(Device).where(Device.id == dev["device_id"]).values(last_ip_at=utcnow() - timedelta(minutes=3)))
    db.commit()
    s = status(client, reg)
    assert s["control"] is None
    # any device request (even a camera command poll) refreshes the IP record
    assert client.get("/api/camera/command", headers=device_headers(dev)).status_code == 200
    assert status(client, reg)["control"] == {"available": True, "via": "backend"}


def test_control_key_only_for_the_farm_owner(client, db):
    reg, dev = setup(client)
    post_frame(client, dev, 1)
    other = register(client, name="Other Farmer", phone="9500000003", username="other1")
    # another farmer's endpoint never exposes this rover (and has none of their own)
    assert client.get("/api/v1/rover/status", headers=other["headers"]).status_code == 404
    farm = db.scalars(sa.select(Farm).where(Farm.owner_user_id == reg["user"]["id"])).one()
    device = db.get(Device, dev["device_id"])
    other_user = db.get(User, other["user"]["id"])
    owner = db.get(User, reg["user"]["id"])
    assert rover_status(db, owner, farm, device)["control"] == {"available": True, "via": "backend"}
    assert rover_status(db, other_user, farm, device)["control"] is None  # defence in depth


def test_switches_flow_to_the_device_response(client):
    reg, dev = setup(client)
    r = client.post("/api/v1/rover/switches", headers=reg["headers"], json={"mq5": True, "soil_moisture": True})
    assert r.status_code == 200
    sw = r.json()["switches"]
    assert sw["mq5"]["desired"] is True and sw["mq5"]["reported"] is None  # waits for the Nano's report
    assert sw["soil_moisture"]["desired"] is True and sw["soil_moisture"]["reported"] is True  # backend-only: immediate
    assert sw["mq6"]["desired"] is False
    out = post_frame(client, dev, 1, mq5_en=True, mq5=300)
    assert (out["mq5"], out["mq6"], out["soil"]) == (1, 0, 1)
    s = status(client, reg)
    assert s["switches"]["mq5"]["reported"] is True and s["switches"]["mq5"]["warming_until"] is not None
    assert client.post("/api/v1/rover/switches", headers=reg["headers"], json={"mq5": False}).json()["switches"]["mq5"]["desired"] is False
    assert post_frame(client, dev, 2, mq5_en=True)["mq5"] == 0  # the device is told to switch off
    assert client.post("/api/v1/rover/switches", headers=reg["headers"], json={"mq5": "maybe"}).status_code == 422


def test_preview_upload_and_fetch(client):
    reg, dev = setup(client)
    assert client.get("/api/v1/rover/preview", headers=reg["headers"]).status_code == 404
    img = jpeg_bytes()
    assert client.post("/api/camera/low", content=img).status_code == 401
    assert client.post("/api/camera/low", content=b"not a jpeg", headers=device_headers(dev)).status_code == 415
    assert client.post("/api/camera/low", content=img, headers=device_headers(dev)).status_code == 200
    r = client.get("/api/v1/rover/preview", headers=reg["headers"])
    assert r.status_code == 200 and r.content == img and r.headers["content-type"] == "image/jpeg"
    assert r.headers["x-captured-at"].endswith("Z")
    assert client.get("/api/v1/rover/preview").status_code == 401


def test_preview_survives_a_restart_via_disk(client):
    from app.api import device as device_api
    reg, dev = setup(client)
    img = jpeg_bytes(color=(1, 2, 3))
    client.post("/api/camera/low", content=img, headers=device_headers(dev))
    device_api._latest_low.clear()  # simulate a process restart: memory is gone, disk remains
    assert client.get("/api/v1/rover/preview", headers=reg["headers"]).content == img


def test_capture_command_flow(client, db):
    reg, dev = setup(client)
    dh = device_headers(dev)
    assert client.get("/api/camera/command", headers=dh).text == "0"
    rid = client.post("/api/v1/rover/capture", headers=reg["headers"]).json()["request_id"]
    assert client.get(f"/api/v1/rover/capture/{rid}", headers=reg["headers"]).json() == {"status": "pending"}
    assert client.get(f"/api/v1/rover/capture/{rid}/image", headers=reg["headers"]).status_code == 404
    assert client.get("/api/camera/command", headers=dh).text == str(rid)  # polled until completed
    assert client.get("/api/camera/command", headers=dh).text == str(rid)
    img = jpeg_bytes((120, 90))
    assert client.post(f"/api/camera/high?request_id={rid + 99}", content=img, headers=dh).status_code == 404
    assert client.post(f"/api/camera/high?request_id={rid}", content=img, headers=dh).status_code == 200
    assert client.get("/api/camera/command", headers=dh).text == "0"
    assert client.get(f"/api/v1/rover/capture/{rid}", headers=reg["headers"]).json() == {"status": "ready"}
    got = client.get(f"/api/v1/rover/capture/{rid}/image", headers=reg["headers"])
    assert got.status_code == 200 and got.content == img


def test_capture_expires_and_is_private(client, db):
    reg, dev = setup(client)
    rid = client.post("/api/v1/rover/capture", headers=reg["headers"]).json()["request_id"]
    db.execute(sa.update(CameraCommand).where(CameraCommand.id == rid).values(requested_at=utcnow() - timedelta(minutes=5)))
    db.commit()
    assert client.get(f"/api/v1/rover/capture/{rid}", headers=reg["headers"]).json() == {"status": "expired"}
    assert client.get("/api/camera/command", headers=device_headers(dev)).text == "0"  # expired commands are not served
    other = register(client, name="Other Farmer", phone="9500000009", username="other2")
    add_device(client, other)
    assert client.get(f"/api/v1/rover/capture/{rid}", headers=other["headers"]).status_code == 404


def test_camera_high_rejects_non_jpeg(client):
    reg, dev = setup(client)
    rid = client.post("/api/v1/rover/capture", headers=reg["headers"]).json()["request_id"]
    assert client.post(f"/api/camera/high?request_id={rid}", content=png_bytes(), headers=device_headers(dev)).status_code == 415


def test_rover_proxy_drive_stop_config_state_and_security(client, db):
    import json
    import httpx
    from app.api.rover import _valid_rover_host, set_rover_http_client

    reg, dev = setup(client, phone="9500000010", username="proxy1")
    other = register(client, name="Other", phone="9500000011", username="proxy2")
    add_device(client, other)  # other farmer has a DIFFERENT rover

    # Without authentication -> 401
    assert client.post("/api/v1/rover/drive", json={"throttle": 0.5, "steer": 0.0}).status_code == 401
    assert client.post("/api/v1/rover/stop").status_code == 401
    assert client.get("/api/v1/rover/state").status_code == 401

    # Before telemetry (no last_ip) -> 409 unavailable
    assert client.post("/api/v1/rover/drive", headers=reg["headers"], json={"throttle": 0.5, "steer": 0.0}).status_code == 409

    post_frame(client, dev, 1)
    # Set a realistic LAN IP for the farmer's rover
    db.execute(sa.update(Device).where(Device.id == dev["device_id"]).values(last_ip="192.168.0.123"))
    db.commit()

    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append((req.method, str(req.url), req.headers.get("X-Control-Key"), req.read().decode()))
        if req.url.path == "/api/state":
            return httpx.Response(200, json={"distance_cm": 31.5, "obstacle": False, "driving": True, "left": 80, "right": 80, "age_ms": 40})
        if req.url.path == "/api/config":
            return httpx.Response(200, json={"ok": True, "obstacle_cm": 35})
        return httpx.Response(200, json={"ok": True})

    set_rover_http_client(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    try:
        r_drive = client.post("/api/v1/rover/drive", headers=reg["headers"], json={"throttle": 0.6, "steer": -0.25})
        assert r_drive.status_code == 200 and r_drive.json() == {"ok": True}
        assert seen[-1][0] == "POST" and seen[-1][1] == "http://192.168.0.123:82/api/drive"
        assert seen[-1][2] == dev["control_key"]
        assert json.loads(seen[-1][3]) == {"throttle": 0.6, "steer": -0.25}

        r_stop = client.post("/api/v1/rover/stop", headers=reg["headers"])
        assert r_stop.status_code == 200 and seen[-1][1] == "http://192.168.0.123:82/api/stop"
        assert seen[-1][2] == dev["control_key"]

        r_cfg = client.post("/api/v1/rover/config", headers=reg["headers"], json={"obstacle_cm": 35})
        assert r_cfg.status_code == 200 and json.loads(seen[-1][3]) == {"obstacle_cm": 35}

        r_state = client.get("/api/v1/rover/state", headers=reg["headers"])
        assert r_state.status_code == 200 and r_state.json()["distance_cm"] == 31.5

        # Validation: out-of-range inputs rejected with 422
        assert client.post("/api/v1/rover/drive", headers=reg["headers"], json={"throttle": 2.0, "steer": 0}).status_code == 422
        assert client.post("/api/v1/rover/config", headers=reg["headers"], json={"obstacle_cm": 2}).status_code == 422

        # Other farmer never reaches dev's IP
        assert client.post("/api/v1/rover/stop", headers=other["headers"]).status_code == 409

        # SSRF protection: loopback / link-local metadata / public IPs are rejected even if stored as last_ip
        assert _valid_rover_host("192.168.0.123") == "192.168.0.123"
        for unsafe_ip in ("127.0.0.1", "169.254.169.254", "0.0.0.0", "8.8.8.8", "::1"):
            assert _valid_rover_host(unsafe_ip) is None
            db.execute(sa.update(Device).where(Device.id == dev["device_id"]).values(last_ip=unsafe_ip))
            db.commit()
            assert client.post("/api/v1/rover/stop", headers=reg["headers"]).status_code == 409
    finally:
        set_rover_http_client(None)


def test_rover_proxy_timeout_and_unreachable_do_not_leak_keys(client, db):
    import httpx
    from app.api.rover import set_rover_http_client

    reg, dev = setup(client, phone="9500000012", username="proxy3")
    post_frame(client, dev, 1)
    db.execute(sa.update(Device).where(Device.id == dev["device_id"]).values(last_ip="192.168.0.124"))
    db.commit()

    def timeout_handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=req)

    set_rover_http_client(httpx.AsyncClient(transport=httpx.MockTransport(timeout_handler)))
    try:
        r = client.post("/api/v1/rover/stop", headers=reg["headers"])
        assert r.status_code == 504 and r.json()["detail"] == "rover_timeout"
        assert dev["control_key"] not in r.text
    finally:
        set_rover_http_client(None)

    def down_handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=req)

    set_rover_http_client(httpx.AsyncClient(transport=httpx.MockTransport(down_handler)))
    try:
        r = client.get("/api/v1/rover/state", headers=reg["headers"])
        assert r.status_code == 502 and r.json()["detail"] == "rover_unreachable"
        assert dev["control_key"] not in r.text
    finally:
        set_rover_http_client(None)
