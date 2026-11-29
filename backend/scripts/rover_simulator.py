"""Rover simulator: speaks the same HTTP contract as the tested ESP32 + Nano firmware (no hardware needed).

    .venv\\Scripts\\python -m scripts.rover_simulator --device-key <KEY> [--base-url http://127.0.0.1:8000]
                                                       [--hz 1] [--duration 0] [--image leaf.jpg]

 * POST /api/telemetry once per frame, with the Nano's JSON (seq, uptime_ms, temp_c, humidity_pct, mq5/mq6 enabled+raw,
   soil_raw, distance_cm, plus obstacle / drive_l / drive_r). The response tells the "Nano" which MOSFETs to power
   (mq5 / mq6 / soil), exactly like the real firmware forwards them.
 * POST /api/camera/low every 1.2 s (small preview JPEG).
 * GET /api/camera/command every 1 s; when a capture was requested, POST /api/camera/high?request_id=N.
The backend timestamps frames at second resolution, so keep --hz <= 1 (faster frames in the same second are dropped).
"""

from __future__ import annotations

import argparse
import io
import math
import random
import time
from dataclasses import dataclass, field

import httpx


@dataclass
class NanoSim:
    """The Arduino Nano: sensors + MOSFET switches + a 1 s telemetry frame."""

    seed: int | None = None
    seq: int = 0
    t0: float = field(default_factory=time.monotonic)
    mq5_on: bool = False
    mq6_on: bool = False
    soil_in_ground: bool = False
    scenario: str = "normal"  # normal | gas | dry

    def __post_init__(self) -> None:
        self.rng = random.Random(self.seed)

    def apply_switches(self, response: dict) -> None:
        """The ESP32 forwards the backend's desired switch state to the Nano as MQ5=1 / MQ6=0 commands."""
        if "mq5" in response:
            self.mq5_on = bool(response["mq5"])
        if "mq6" in response:
            self.mq6_on = bool(response["mq6"])
        if "soil" in response:
            self.soil_in_ground = bool(response["soil"])

    def frame(self, now: float | None = None) -> dict:
        now = time.monotonic() if now is None else now
        s = now - self.t0
        self.seq += 1
        temp = 27.0 + 2.5 * math.sin(s / 300.0) + self.rng.uniform(-0.2, 0.2)
        hum = 62.0 + 6.0 * math.sin(s / 420.0 + 1) + self.rng.uniform(-0.6, 0.6)
        mq = 205 + 12 * math.sin(s / 90.0) + self.rng.uniform(-3, 3)
        if self.scenario == "gas" and (s % 240) > 180:
            mq += 340  # a periodic gas spike
        soil = (552 if self.scenario == "dry" else 450) + self.rng.uniform(-5, 5)
        return {
            "seq": self.seq, "uptime_ms": int(s * 1000),
            "temp_c": round(temp, 1), "humidity_pct": round(hum, 1),
            "mq5_enabled": self.mq5_on, "mq5_raw": round(mq * 0.9) if self.mq5_on else None,
            "mq6_enabled": self.mq6_on, "mq6_raw": round(mq) if self.mq6_on else None,
            "soil_raw": round(soil), "distance_cm": round(60 + 25 * math.sin(s / 20.0), 1),
            "obstacle": 0, "drive_l": 0, "drive_r": 0,
        }


def sample_jpeg(width: int, height: int, label: str) -> bytes:
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (width, height))
    px = img.load()
    for y in range(height):
        for x in range(width):
            px[x, y] = (int(40 + 80 * x / width), int(120 + 100 * y / height), int(50 + 30 * (x + y) / (width + height)))
    ImageDraw.Draw(img).text((6, 6), label, fill=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=80)
    return buf.getvalue()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-url", default="http://127.0.0.1:8000")
    ap.add_argument("--device-key", required=True)
    ap.add_argument("--hz", type=float, default=1.0, help="telemetry frames per second (<= 1)")
    ap.add_argument("--duration", type=float, default=0, help="seconds to run (0 = until Ctrl-C)")
    ap.add_argument("--image", default=None, help="JPEG used for capture requests (default: generated)")
    ap.add_argument("--scenario", choices=["normal", "gas", "dry"], default="normal")
    args = ap.parse_args()

    headers = {"X-Device-Key": args.device_key}
    nano = NanoSim(scenario=args.scenario)
    high = open(args.image, "rb").read() if args.image else None
    sent = failed = captures = 0
    t_end = time.monotonic() + args.duration if args.duration else None
    next_frame = next_low = next_cmd = time.monotonic()
    print(f"simulating a rover against {args.base_url} (Ctrl-C to stop)")
    with httpx.Client(base_url=args.base_url, headers=headers, timeout=5.0) as http:
        try:
            while t_end is None or time.monotonic() < t_end:
                now = time.monotonic()
                try:
                    if now >= next_frame:
                        next_frame = now + 1.0 / max(args.hz, 0.01)
                        r = http.post("/api/telemetry", json=nano.frame())
                        if r.status_code == 200:
                            nano.apply_switches(r.json())
                            sent += 1
                            if sent % 10 == 1:
                                b = r.json()
                                print(f"frame {nano.seq}: stored={b['stored']} switches mq5={b['mq5']} mq6={b['mq6']} soil={b['soil']}")
                        else:
                            failed += 1
                            print(f"telemetry rejected: HTTP {r.status_code} {r.text[:80]}")
                    if now >= next_low:
                        next_low = now + 1.2
                        http.post("/api/camera/low", content=sample_jpeg(160, 120, f"GAIA sim #{nano.seq}"),
                                  headers={**headers, "Content-Type": "image/jpeg"})
                    if now >= next_cmd:
                        next_cmd = now + 1.0
                        rid = int(http.get("/api/camera/command").text.strip() or 0)
                        if rid > 0:
                            img = high or sample_jpeg(320, 240, f"GAIA capture {rid}")
                            http.post(f"/api/camera/high?request_id={rid}", content=img,
                                      headers={**headers, "Content-Type": "image/jpeg"})
                            captures += 1
                            print(f"capture {rid} uploaded")
                except httpx.HTTPError as exc:
                    failed += 1
                    print(f"connection problem: {type(exc).__name__}")
                    time.sleep(1.0)
                time.sleep(0.05)
        except KeyboardInterrupt:
            pass
    print(f"done: {sent} frames sent, {failed} failures, {captures} captures")


if __name__ == "__main__":
    main()
