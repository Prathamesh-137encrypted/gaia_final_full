"""App-facing data endpoints (CONTRACTS.md section 5): home, series, rover, notes.

Everything is computed from the colleague's tables; switch changes go through the colleague's own
``SensorCollectionService.update_collection`` so the audit trail, coverage and agent views stay consistent.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.container import Container
from app.infrastructure.database.models import Device, Diagnosis, Farm, FarmDocument, User
from app.knowledge import KnowledgeStore
from app.processing.collection import SensorCollectionService

from .deps import LIVE, current_account, farm_device, get_container, get_db, last_ip, require_device, user_farm
from .device_routes import COMMAND_TTL, desired_switches, latest_preview, mq_state
from .models import CompatAccount, CompatCameraCommand
from .queries import (
    BUCKET,
    HOME_SENSORS,
    STORED_SENSORS,
    RangeError,
    band_for,
    bucketize,
    coverage_segments,
    ensure_aggregated,
    fetch_windows,
    fmt_unit,
    get_tz,
    latest_values,
    open_session,
    parse_range,
    pick_bucket_seconds,
    weighted_stats,
)
from .security import control_key, ensure_utc, iso, utcnow
from .settings import get_compat_settings

router = APIRouter(prefix="/api/v1", tags=["compat-app"])
CONTROL_WINDOW = timedelta(minutes=2)

UA = tuple[User, CompatAccount]


def _online(device: Device | None, now: datetime) -> bool:
    return bool(
        device is not None
        and device.last_seen_at
        and now - ensure_utc(device.last_seen_at) <= timedelta(seconds=get_compat_settings().online_seconds)
    )


# --------------------------------------------------------------------- home
def _note(tiles: list[dict], has_device: bool) -> dict | None:
    by = {t["sensor"]: t for t in tiles}
    for s in ("mq5", "mq6"):
        if s in by and by[s]["band"]["key"] == "high":
            return {"key": "gas_high", "params": {"sensor": s, "value": round(by[s]["value"])}}
    if "soil_moisture" in by and by["soil_moisture"]["band"]["key"] == "dry":
        return {"key": "soil_dry", "params": {"value": round(by["soil_moisture"]["value"], 1)}}
    if "humidity" in by and by["humidity"]["band"]["key"] == "very_humid":
        return {"key": "humidity_high", "params": {"value": round(by["humidity"]["value"], 1)}}
    if "temperature" in by and by["temperature"]["band"]["key"] in ("hot", "very_hot"):
        return {"key": "heat", "params": {"value": round(by["temperature"]["value"], 1)}}
    if tiles:
        return {"key": "all_good", "params": {}}
    return {"key": "no_recent_data", "params": {}} if has_device else None


@router.get("/home")
def home(ua: UA = Depends(current_account), db: Session = Depends(get_db), container: Container = Depends(get_container)):
    user, _ = ua
    ensure_aggregated(container)
    farm = user_farm(db, user)
    device = farm_device(db, farm)
    now = utcnow()
    wmin = container.settings.sensor_window_minutes
    tiles: list[dict] = []
    rover = {"online": False, "last_seen": None, "session_open": False, "device_id": None}
    if device is not None:
        sess_open, _started = open_session(db, device, now)
        rover = {
            "online": _online(device, now),
            "last_seen": iso(device.last_seen_at),
            "session_open": sess_open,
            "device_id": device.external_device_id,
        }
        latest = latest_values(db, farm.id, HOME_SENSORS, now - timedelta(hours=24))
        for sensor in HOME_SENSORS:
            if sensor not in latest:
                continue
            value, ts = latest[sensor]
            wins = fetch_windows(db, farm.id, sensor, now - timedelta(hours=24), now, wmin, now)
            trend = [{"t": iso(p["t"]), "v": round(p["mean"], 2)} for p in bucketize(wins, 3600)]
            tiles.append(
                {"sensor": sensor, "value": round(value, 2), "unit": fmt_unit(sensor), "ts": iso(ts), "band": band_for(sensor, value), "trend": trend}
            )
    counts = {
        "notes": db.scalar(
            sa.select(sa.func.count()).select_from(FarmDocument).where(FarmDocument.farm_id == farm.id, FarmDocument.kind == "note")
        )
        or 0,
        "diagnoses": db.scalar(sa.select(sa.func.count()).select_from(Diagnosis).where(Diagnosis.farm_id == farm.id)) or 0,
    }
    return {"rover": rover, "tiles": tiles, "any_data": bool(tiles), "note": _note(tiles, device is not None), "counts": counts}


@router.get("/sensors/{sensor}/series")
def series(
    sensor: str,
    range: str = "last_hours:6",
    ua: UA = Depends(current_account),
    db: Session = Depends(get_db),
    container: Container = Depends(get_container),
):
    if sensor not in STORED_SENSORS:
        raise HTTPException(404, "unknown_sensor")
    user, _ = ua
    ensure_aggregated(container)
    farm = user_farm(db, user)
    tz = get_tz(farm.timezone)
    try:
        start, end = parse_range(range, tz)
    except RangeError as exc:
        raise HTTPException(422, str(exc)) from None
    now = utcnow()
    wmin = container.settings.sensor_window_minutes
    wins = [w for w in fetch_windows(db, farm.id, sensor, start, end, wmin, now) if w.start >= start - timedelta(minutes=wmin)]
    stats = weighted_stats(wins)
    points = [
        {"t": iso(p["t"]), "mean": round(p["mean"], 3), "min": p["min"], "max": p["max"], "n": p["n"]}
        for p in bucketize(wins, pick_bucket_seconds(start, end, wmin))
    ]
    device = farm_device(db, farm)
    cov = (
        [{"start": iso(c["start"]), "end": iso(c["end"]), "status": c["status"]} for c in coverage_segments(db, device, sensor, start, end, wmin, now)]
        if device is not None
        else []
    )
    return {
        "sensor": sensor,
        "unit": fmt_unit(sensor),
        "points": points,
        "coverage": cov,
        "stats": {k: (round(v, 3) if isinstance(v, float) else v) for k, v in stats.items()}
        if stats
        else {"mean": None, "min": None, "max": None, "count": 0},
    }


# -------------------------------------------------------------------- rover
class SwitchesIn(BaseModel):
    soil_moisture: bool | None = None
    mq5: bool | None = None
    mq6: bool | None = None


def rover_status(db: Session, container: Container, user: User, farm: Farm, device: Device) -> dict:
    cfg = get_compat_settings()
    now = utcnow()
    online = _online(device, now)
    sess_open, started = open_session(db, device, now)
    desired = desired_switches(db, device)
    mq = mq_state(device)
    warm = timedelta(seconds=cfg.mq_warmup_seconds)
    switches: dict[str, dict] = {}
    for t in ("soil_moisture", "mq5", "mq6"):
        reported, warming_until = None, None
        if t == "soil_moisture":
            reported = desired[t]  # backend-side flag: effective immediately
        else:
            info = mq.get(t) or {}
            reported = info.get("reported")
            since = info.get("since")
            if reported and since:
                until = ensure_utc(datetime.fromisoformat(since)) + warm
                warming_until = iso(until) if until > now else None
        switches[t] = {"desired": desired[t], "reported": reported, "warming_until": warming_until}
    latest = latest_values(db, farm.id, STORED_SENSORS, now - timedelta(minutes=5))
    live = LIVE.get(device.id) or {}
    ip, ip_at = last_ip(device)
    control = None
    # the control key is only returned to the farm owner, and only while the device was seen recently
    if ip and ip_at and now - ip_at <= CONTROL_WINDOW:
        control = {"url": f"http://{ip}:82", "key": control_key(device.external_device_id)}
    return {
        "online": online,
        "last_seen": iso(device.last_seen_at),
        "device_id": device.external_device_id,
        "session": {"open": True, "started_at": iso(started)} if sess_open else None,
        "switches": switches,
        "last_values": {k: round(v[0], 3) for k, v in latest.items()},
        "last_values_at": iso(max((v[1] for v in latest.values()), default=None)),
        "distance_cm": live.get("distance_cm") if online else None,
        "obstacle": (bool(live["obstacle"]) if online and live.get("obstacle") is not None else None),
        "driving": bool(live.get("driving")) if online else False,
        "control": control,
    }


@router.get("/rover/status")
def get_status(ua: UA = Depends(current_account), db: Session = Depends(get_db), container: Container = Depends(get_container)):
    user, _ = ua
    farm = user_farm(db, user)
    out = rover_status(db, container, user, farm, require_device(db, farm))
    db.commit()
    return out


@router.post("/rover/switches")
def post_switches(
    body: SwitchesIn,
    ua: UA = Depends(current_account),
    db: Session = Depends(get_db),
    container: Container = Depends(get_container),
):
    user, _ = ua
    farm = user_farm(db, user)
    device = require_device(db, farm)
    wanted = {t: getattr(body, t) for t in body.model_fields_set if getattr(body, t) is not None}
    if wanted:
        SensorCollectionService(db).update_collection(
            device=device, sensors=wanted, event_source="mobile_app", actor_user_id=user.id
        )
    db.commit()
    return rover_status(db, container, user, farm, device)


@router.get("/rover/preview")
def preview(ua: UA = Depends(current_account), db: Session = Depends(get_db), container: Container = Depends(get_container)):
    user, _ = ua
    device = require_device(db, user_farm(db, user))
    hit = latest_preview(container, device)
    if hit is None:
        raise HTTPException(404, "no_preview")
    data, ts = hit
    return Response(data, media_type="image/jpeg", headers={"X-Captured-At": iso(ts) or "", "Cache-Control": "no-store"})


@router.post("/rover/capture")
def capture(ua: UA = Depends(current_account), db: Session = Depends(get_db)):
    user, _ = ua
    device = require_device(db, user_farm(db, user))
    cmd = CompatCameraCommand(device_id=device.id, requested_at=utcnow())
    db.add(cmd)
    db.commit()
    return {"request_id": cmd.id}


def owned_command(db: Session, user: User, request_id: int) -> CompatCameraCommand:
    device = require_device(db, user_farm(db, user))
    cmd = db.get(CompatCameraCommand, request_id)
    if cmd is None or cmd.device_id != device.id:
        raise HTTPException(404, "not_found")
    return cmd


@router.get("/rover/capture/{request_id}")
def capture_status(request_id: int, ua: UA = Depends(current_account), db: Session = Depends(get_db)):
    cmd = owned_command(db, ua[0], request_id)
    if cmd.completed_at is not None:
        status = "ready"
    elif utcnow() - ensure_utc(cmd.requested_at) > COMMAND_TTL:
        status = "expired"
    else:
        status = "pending"
    return {"status": status}


@router.get("/rover/capture/{request_id}/image")
def capture_image(request_id: int, ua: UA = Depends(current_account), db: Session = Depends(get_db)):
    cmd = owned_command(db, ua[0], request_id)
    if cmd.completed_at is None or not cmd.image_path:
        raise HTTPException(404, "not_ready")
    return FileResponse(cmd.image_path, media_type="image/jpeg")


# -------------------------------------------------------------------- notes
class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


def _note_item(d: FarmDocument) -> dict:
    # The colleague stack has no translation adapter: the original text is also what gets indexed (see COMPAT_CHANGES.md).
    return {"id": d.id, "text": d.content, "text_en": d.content, "lang": d.language, "created_at": iso(d.created_at)}


@router.post("/notes", status_code=201)
def create_note(
    body: NoteIn,
    ua: UA = Depends(current_account),
    db: Session = Depends(get_db),
    container: Container = Depends(get_container),
):
    user, _ = ua
    farm = user_farm(db, user)
    text = body.text.strip()
    doc = FarmDocument(
        farm_id=farm.id,
        user_id=user.id,
        kind="note",
        title=(text[:60] or "Note"),
        language=user.preferred_language,
        content=text,
    )
    db.add(doc)
    db.flush()
    chunk_ids = KnowledgeStore(db, container.embedder).index_document_text(
        farm_id=farm.id,
        plot_id=None,
        source_type="farm_note",
        source_id=doc.id,
        title=doc.title,
        content=doc.content,
        language=doc.language,
        meta={"document_id": doc.id, "kind": "note"},
    )
    doc.chunk_count = len(chunk_ids)
    db.commit()
    return _note_item(doc)


@router.get("/notes")
def list_notes(ua: UA = Depends(current_account), db: Session = Depends(get_db)):
    farm = user_farm(db, ua[0])
    rows = db.scalars(
        sa.select(FarmDocument)
        .where(FarmDocument.farm_id == farm.id, FarmDocument.kind == "note")
        .order_by(FarmDocument.created_at.desc())
        .limit(100)
    )
    return [_note_item(n) for n in rows]


_ = BUCKET
