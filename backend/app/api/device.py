"""Rover -> backend (tested firmware contract; routes are /api/..., NOT /api/v1). docs/CONTRACTS.md section 4."""

from __future__ import annotations

import threading
from datetime import timedelta
from pathlib import Path

import sqlalchemy as sa
from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core.timeutil import utcnow
from ..db.models import CameraCommand, Device
from ..db.session import get_db
from ..ingestion.telemetry import process_frame
from .deps import device_auth

router = APIRouter(prefix="/api", tags=["device"])

COMMAND_TTL = timedelta(seconds=120)
_latest_low: dict[str, tuple[bytes, object]] = {}
_lock = threading.Lock()


def capture_dir(device_id: str) -> Path:
    p = get_settings().data_dir / "captures" / device_id
    p.mkdir(parents=True, exist_ok=True)
    return p


def latest_preview(device_id: str) -> tuple[bytes, object] | None:
    with _lock:
        hit = _latest_low.get(device_id)
    if hit:
        return hit
    f = capture_dir(device_id) / "latest_low.jpg"
    if f.exists():
        from datetime import datetime, timezone
        return f.read_bytes(), datetime.fromtimestamp(f.stat().st_mtime, timezone.utc)
    return None


def _is_jpeg(data: bytes) -> bool:
    return len(data) > 4 and data[:3] == b"\xff\xd8\xff"


def _check_image(data: bytes) -> None:
    if not _is_jpeg(data):
        raise HTTPException(415, "expected_jpeg")
    if len(data) > get_settings().max_upload_mb * 1024 * 1024:
        raise HTTPException(413, "too_large")


@router.post("/telemetry")
def telemetry(body: dict = Body(...), device: Device = Depends(device_auth), db: Session = Depends(get_db)):
    """Unknown JSON keys are ignored; obstacle/drive_*/distance_cm stay in the live status only."""
    result = process_frame(db, device, body)
    db.commit()
    return result


@router.post("/camera/low")
async def camera_low(request: Request, device: Device = Depends(device_auth), db: Session = Depends(get_db)):
    data = await request.body()
    _check_image(data)
    now = utcnow()
    with _lock:
        _latest_low[device.id] = (data, now)

    def _save() -> None:
        (capture_dir(device.id) / "latest_low.jpg").write_bytes(data)
        db.commit()  # persists last_ip

    await run_in_threadpool(_save)
    return {"ok": True, "bytes": len(data)}


@router.get("/camera/command", response_class=PlainTextResponse)
def camera_command(device: Device = Depends(device_auth), db: Session = Depends(get_db)):
    cmd = db.scalars(
        sa.select(CameraCommand).where(
            CameraCommand.device_id == device.id, CameraCommand.completed_at.is_(None),
            CameraCommand.requested_at >= utcnow() - COMMAND_TTL)
        .order_by(CameraCommand.id).limit(1)
    ).first()
    db.commit()
    return str(cmd.id if cmd else 0)


@router.post("/camera/high")
async def camera_high(request: Request, request_id: int, device: Device = Depends(device_auth),
                      db: Session = Depends(get_db)):
    data = await request.body()
    _check_image(data)

    def _save() -> dict:
        cmd = db.get(CameraCommand, request_id)
        if cmd is None or cmd.device_id != device.id:
            raise HTTPException(404, "unknown_request")
        path = capture_dir(device.id) / f"{cmd.id}.jpg"
        path.write_bytes(data)
        cmd.completed_at, cmd.image_path = utcnow(), str(path)
        db.commit()
        return {"ok": True, "request_id": cmd.id, "bytes": len(data)}

    return await run_in_threadpool(_save)
