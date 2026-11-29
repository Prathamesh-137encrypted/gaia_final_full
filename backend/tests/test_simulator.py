"""The rover simulator speaks the real contract: its frames are accepted and it honours the returned switches."""

from scripts.rover_simulator import NanoSim, sample_jpeg

from .helpers import add_device, device_headers, register


def test_simulator_frames_are_accepted_and_switches_are_honoured(client, db):
    reg = register(client, phone="9990000001", username="sim1")
    dev = add_device(client, reg)
    client.post("/api/v1/rover/switches", headers=reg["headers"], json={"mq6": True, "soil_moisture": True})
    nano = NanoSim(seed=1)
    for i in range(3):
        f = nano.frame(now=nano.t0 + i)
        r = client.post("/api/telemetry", json=f, headers=device_headers(dev))
        assert r.status_code == 200, r.text
        nano.apply_switches(r.json())
    assert nano.mq6_on is True and nano.mq5_on is False and nano.soil_in_ground is True
    f = nano.frame(now=nano.t0 + 10)
    assert f["mq6_enabled"] is True and f["mq6_raw"] is not None and f["mq5_raw"] is None
    assert set(f) >= {"seq", "uptime_ms", "temp_c", "humidity_pct", "mq5_enabled", "mq5_raw", "mq6_enabled",
                      "mq6_raw", "soil_raw", "distance_cm", "obstacle", "drive_l", "drive_r"}


def test_sample_jpeg_is_a_valid_jpeg(client, db):
    reg = register(client, phone="9990000002", username="sim2")
    dev = add_device(client, reg)
    data = sample_jpeg(160, 120, "x")
    assert client.post("/api/camera/low", content=data, headers=device_headers(dev)).status_code == 200
