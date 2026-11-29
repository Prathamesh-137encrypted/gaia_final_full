# GAIA rover firmware

Built from the sketches you **tested on hardware** (`References/working_rover_test_codes`), with a minimal set of changes.

```
Nano: DHT11 (D2) · MQ5 (A0) · MQ6 (A1) · soil probe (A2) · HC-SR04 (A3/A4) · MOSFET gates MQ5=D6, MQ6=D7 (P-MOSFET: LOW = ON)
  │ UART 9600 (Nano D11 TX → ESP GPIO13, ESP GPIO14 → Nano D10 RX, common GND)
ESP32-CAM: Wi-Fi station · MJPEG :81/stream · /capture · uploads to the GAIA backend
```

## Flashing

| Sketch | Board | Notes |
|---|---|---|
| `nano_controller/nano_controller.ino` | Arduino Nano | Needs the `DHT sensor library`. Identical to the tested sketch (only a stray text line at the top removed). |
| `esp32cam_rover/esp32cam_rover.ino` | AI-Thinker ESP32-CAM, PSRAM enabled, Arduino-ESP32 core 3.x | Set `WIFI_SSID`, `WIFI_PASSWORD`, `BACKEND_BASE_URL` (the backend PC's LAN IP, port 8000) and `DEVICE_KEY`. |

`DEVICE_KEY`: in the app open **Admin → Register rover**, pick the farmer, copy the key (shown once) into the sketch.
GPIO13/14 overlap with the microSD slot; do not use an SD card with this wiring.

## What changed vs the tested ESP32 sketch

1. **`X-Device-Key` header** on telemetry, image uploads and the capture-command poll (backend identifies the rover/farm).
2. **Backend port 8000** (FastAPI) instead of the old Flask 5000. Routes are unchanged: `/api/telemetry`, `/api/camera/low`, `/api/camera/high`, `/api/camera/command`.
3. **Switch control.** The telemetry response is flat JSON, e.g. `{"ok":true,"stored":4,"mq5":0,"mq6":1,"soil":0}`.
   The ESP32 reads `mq5` / `mq6` and compares them with the `mq5_enabled` / `mq6_enabled` flags the Nano reports,
   then sends `MQ5=1` / `MQ5=0` / `MQ6=1` / `MQ6=0` over UART when they differ (at most one command per 2 s).
   This is self-healing: if the Nano reboots (MQ off), the next frame re-applies the desired state.
   `soil` is handled in the backend ("probe in soil" flag), so the Nano needs no change for it.

4. **Drive control server on port 82** (own FreeRTOS task, so camera/telemetry uploads never delay the joystick) — see below.
5. **Fast distance line.** While moving, the Nano sends `{"t":"d",...}` every 250 ms; the ESP32 uses it locally for `/api/state` and does **not** forward it.

Camera settings (fixed 320×240 RGB565, software JPEG, 1 frame buffer) are exactly as tested — do not change the frame size after init.

## Driving (2 BO motors on an L298N)

```
L298N   ENA → Nano D5 (PWM)   IN1 → D4    IN2 → D8     left motor  on OUT1/OUT2
        ENB → Nano D9 (PWM)   IN3 → D12   IN4 → A5     right motor on OUT3/OUT4
```
**These pins are my assumption (they avoid every pin already used by your tested wiring). Change the `MOTOR_*` defines at the top of
`nano_controller.ino` to match what you actually wired.** If a motor spins the wrong way, flip `LEFT_INVERT` / `RIGHT_INVERT`.

- Remove the ENA/ENB jumpers on the L298N, otherwise the motors always run at full speed.
- Power the motors from their own battery and join the grounds (Nano GND = L298N GND = battery −). Never power motors from the Nano.
- Motor current spikes add noise to the analog sensors (soil, MQ). Readings while driving can be noisy; the app shows soil/gas best when parked.

**Safety (all on the Nano, no Wi-Fi needed):** forward motion is cut when the distance is under 20 cm (changeable 5–100 cm from the app;
reverse and turning in place stay allowed); motors stop 700 ms after the last command; the ESP32 adds its own 500 ms stop;
speed is capped at 230/255 and ramps up gently, stopping is immediate. An obstacle stop does **not** resume by itself — the farmer drives again.
The distance sensor reports "no echo" as `null` (nothing within ~4 m *or* a sensor fault); that is treated as clear.

**Control API (phone → ESP32 directly, `http://<rover-ip>:82`, header `X-Control-Key`)**

| Method | Path | Body | Notes |
|---|---|---|---|
| POST | `/api/drive` | `{"throttle":-1..1,"steer":-1..1}` or `{"left":-230..230,"right":-230..230}` | resend every 100–150 ms while the joystick is held |
| POST | `/api/stop` | – | |
| POST | `/api/config` | `{"obstacle_cm":20}` | 5–100 |
| GET | `/api/state` | – | `{"distance_cm":84.0,"obstacle":false,"driving":false,"left":0,"right":0,"age_ms":120}` |

The phone must be on the same Wi-Fi as the rover (driving does not go through the backend; telemetry is too slow for a joystick).
`CONTROL_KEY` in the ESP32 sketch must equal the **control key** the admin panel shows when the rover is registered. It travels over plain HTTP
on your Wi-Fi like the other rover traffic — fine for a prototype, not for a hostile network.

## Not verified

These sketches were edited without an Arduino toolchain, so **they have not been compiled here, and the drive code has never run on hardware**.
Please test in this order: (1) Nano alone on USB with wheels lifted — send `D120,120`, `S`, `OBS=30` in the Serial Monitor (line ending: Newline)
and confirm direction, the 700 ms failsafe and the obstacle cut; (2) the ESP32 + Nano together, `GET /api/state`, then `/api/drive` with `curl`;
(3) the app. Send me any compile error or odd behaviour verbatim.
