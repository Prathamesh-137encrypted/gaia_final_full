"""Rover -> backend (the tested firmware contract; routes are ``/api/...``, NOT ``/api/v1``). CONTRACTS.md section 4.

The Nano's flat frame is translated into the colleague's ``TelemetryBatchIn`` and handed to the colleague's own
``TelemetryIngestionService`` (validation, dedup, dirty windows, heartbeats, quality statuses all stay theirs).
What this adapter adds, because the firmware contract needs it:

* flat-int response ``{"ok":true,"stored":N,"mq5":0|1,"mq6":0|1,"soil":0|1}`` = the desired switch state,
  derived from the colleague's software collection config (the app edits that config);
* MQ warm-up (``MQ_WARMUP_SECONDS``, default 120 s after the device reports the heater enabled);
* soil: raw ADC -> percentage with per-device dry/wet calibration, stored only while the soil toggle is on;
* live-only values (distance / obstacle / drive state) kept in memory, never stored;
* unknown JSON keys are ignored; the device LAN IP is recorded on every device request.
"""

from __future__ import annotations

import math
import threading
from datetime import datetime, timedelta
from pathlib import Path

import sqlalchemy as sa
from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from app.container import Container
from app.infrastructure.database.models import Device
from app.ingestion.telemetry import ReadingIn, RoverStateIn, TelemetryBatchIn, TelemetryIngestionService
from app.processing.collection import SensorCollectionService
from app.processing.coverage import CoverageService

from .deps import LIVE, device_auth, get_container, get_db
from .models import CompatCameraCommand
from .security import ensure_utc, iso, utcnow
from .settings import get_compat_settings

router = APIRouter(prefix="/api", tags=["compat-device"])

COMMAND_TTL = timedelta(seconds=120)
COVERAGE_REFRESH_EVERY = timedelta(seconds=60)
_latest_low: dict[str, tuple[bytes, datetime]] = {}
_last_coverage: dict[str, datetime] = {}
_lock = threading.Lock()


def _num(v) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def soil_percent(raw: float, dry: float, wet: float) -> float:
    if dry == wet:
        return 0.0
    return max(0.0, min(100.0, (dry - raw) / (dry - wet) * 100.0))


def desired_switches(session: Session, device: Device) -> dict[str, bool]:
    flags = SensorCollectionService(session).get_current_config(device)["sensor_collection"]
    return {"mq5": bool(flags.get("mq5")), "mq6": bool(flags.get("mq6")), "soil_moisture": bool(flags.get("soil_moisture"))}


def switches_response(desired: dict[str, bool]) -> dict[str, int]:
    return {"mq5": int(desired["mq5"]), "mq6": int(desired["mq6"]), "soil": int(desired["soil_moisture"])}


def mq_state(device: Device) -> dict:
    return dict((device.current_state or {}).get("compat_mq") or {})


def process_frame(session: Session, container: Container, device: Device, body: dict, now: datetime | None = None) -> dict:
    cfg = get_compat_settings()
    now = ensure_utc(now or utcnow()).replace(microsecond=0)
    desired = desired_switches(session, device)
    state = dict(device.current_state or {})

    seq = body.get("seq")
    seq_i = int(seq) if isinstance(seq, (int, float)) and not isinstance(seq, bool) else None
    if seq_i is not None and state.get("compat_last_seq") == seq_i:
        device.last_seen_at = now
        return {"ok": True, "stored": 0, "duplicate": True, **switches_response(desired)}

    # --- MQ heater bookkeeping (device-reported enable flags + warm-up) --------------------------------
    mq = mq_state(device)
    for t in ("mq5", "mq6"):
        rep = body.get(f"{t}_enabled")
        if isinstance(rep, bool):
            prev = mq.get(t) or {}
            if rep and not prev.get("reported"):
                mq[t] = {"reported": True, "since": now.isoformat()}
            elif not rep:
                mq[t] = {"reported": False, "since": None}
    warm = timedelta(seconds=cfg.mq_warmup_seconds)

    values: dict[str, float | None] = {}
    t_c, h = _num(body.get("temp_c")), _num(body.get("humidity_pct"))
    if t_c is not None:
        values["temperature"] = t_c
    if h is not None:
        values["humidity"] = h
    for t in ("mq5", "mq6"):
        info = mq.get(t) or {}
        since = info.get("since")
        raw = _num(body.get(f"{t}_raw"))
        if info.get("reported") and since and raw is not None and now >= ensure_utc(datetime.fromisoformat(since)) + warm:
            values[t] = raw
    soil_raw = _num(body.get("soil_raw"))
    if desired["soil_moisture"] and soil_raw is not None and 0 <= soil_raw <= 1023:
        dry = float(state.get("soil_dry_raw") or cfg.soil_dry_raw)
        wet = float(state.get("soil_wet_raw") or cfg.soil_wet_raw)
        values["soil_moisture_adc"] = soil_raw
        values["soil_moisture"] = soil_percent(soil_raw, dry, wet)

    drive_l, drive_r = _num(body.get("drive_l")), _num(body.get("drive_r"))
    moving = bool((drive_l or 0) != 0 or (drive_r or 0) != 0)

    stored = 0
    if values:
        batch = TelemetryBatchIn(
            device_id=device.external_device_id,
            readings=[ReadingIn(ts=now, values=values, state=RoverStateIn(moving=moving))],
        )
        result = TelemetryIngestionService(session, container.settings).ingest_batch(
            device=device, batch=batch, received_at=now
        )
        stored = result.accepted
    else:  # nothing to store: the colleague service is still told, so the heartbeat bucket is recorded
        TelemetryIngestionService(session, container.settings).ingest_batch(
            device=device,
            batch=TelemetryBatchIn(device_id=device.external_device_id, readings=[]),
            received_at=now,
        )

    state = dict(device.current_state or {})
    state["compat_mq"] = mq
    state["compat_last_seq"] = seq_i
    device.current_state = state
    device.last_seen_at = now

    obstacle = _num(body.get("obstacle"))
    LIVE[device.id] = {
        "distance_cm": _num(body.get("distance_cm")),
        "frame_at": iso(now),
        "obstacle": bool(obstacle) if obstacle is not None else None,
        "drive_l": int(drive_l) if drive_l is not None else None,
        "drive_r": int(drive_r) if drive_r is not None else None,
        "driving": moving,
    }

    # The colleague refreshes coverage on every batch; at 1 frame/s that is far too heavy, so throttle it.
    with _lock:
        last = _last_coverage.get(device.id)
        due = last is None or now - last >= COVERAGE_REFRESH_EVERY
        if due:
            _last_coverage[device.id] = now
    if due:
        CoverageService(session).refresh_device_coverage(device=device)

    return {"ok": True, "stored": stored, **switches_response(desired)}


@router.post("/telemetry")
def telemetry(
    body: dict = Body(...),
    device: Device = Depends(device_auth),
    session: Session = Depends(get_db),
    container: Container = Depends(get_container),
):
    """Unknown JSON keys are ignored; obstacle/drive_*/distance_cm stay in the live status only."""
    result = process_frame(session, container, device, body)
    session.commit()
    return result


# ------------------------------------------------------------------ camera
def capture_dir(container: Container, device: Device) -> Path:
    p = Path(container.settings.media_storage_path) / "compat_captures" / device.external_device_id
    p.mkdir(parents=True, exist_ok=True)
    return p


def latest_preview(container: Container, device: Device) -> tuple[bytes, datetime] | None:
    with _lock:
        hit = _latest_low.get(device.id)
    if hit:
        return hit
    f = capture_dir(container, device) / "latest_low.jpg"
    if f.exists():
        from datetime import timezone

        return f.read_bytes(), datetime.fromtimestamp(f.stat().st_mtime, timezone.utc)
    return None


def _check_image(data: bytes) -> None:
    if not (len(data) > 4 and data[:3] == b"\xff\xd8\xff"):
        raise HTTPException(415, "expected_jpeg")
    if len(data) > get_compat_settings().max_upload_mb * 1024 * 1024:
        raise HTTPException(413, "too_large")


@router.post("/camera/low")
async def camera_low(
    request: Request,
    device: Device = Depends(device_auth),
    session: Session = Depends(get_db),
    container: Container = Depends(get_container),
):
    data = await request.body()
    _check_image(data)
    now = utcnow()
    with _lock:
        _latest_low[device.id] = (data, now)

    def _save() -> None:
        (capture_dir(container, device) / "latest_low.jpg").write_bytes(data)
        session.commit()  # persists last_ip

    await run_in_threadpool(_save)
    return {"ok": True, "bytes": len(data)}


@router.get("/camera/command", response_class=PlainTextResponse)
def camera_command(device: Device = Depends(device_auth), session: Session = Depends(get_db)):
    cmd = session.scalars(
        sa.select(CompatCameraCommand)
        .where(
            CompatCameraCommand.device_id == device.id,
            CompatCameraCommand.completed_at.is_(None),
            CompatCameraCommand.requested_at >= utcnow() - COMMAND_TTL,
        )
        .order_by(CompatCameraCommand.id)
        .limit(1)
    ).first()
    session.commit()
    return str(cmd.id if cmd else 0)


@router.post("/camera/high")
async def camera_high(
    request: Request,
    request_id: int,
    device: Device = Depends(device_auth),
    session: Session = Depends(get_db),
    container: Container = Depends(get_container),
):
    data = await request.body()
    _check_image(data)

    def _save() -> dict:
        cmd = session.get(CompatCameraCommand, request_id)
        if cmd is None or cmd.device_id != device.id:
            raise HTTPException(404, "unknown_request")
        path = capture_dir(container, device) / f"{cmd.id}.jpg"
        path.write_bytes(data)
        cmd.completed_at, cmd.image_path = utcnow(), str(path)
        session.commit()
        return {"ok": True, "request_id": cmd.id, "bytes": len(data)}

    return await run_in_threadpool(_save)
