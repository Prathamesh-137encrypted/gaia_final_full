"""Background maintenance: windows -> coverage -> events -> sessions -> chunks -> daily -> prune -> embed.

`run_once(now)` is synchronous and idempotent (used by the asyncio loop, tests and seeding).
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, time, timedelta

import sqlalchemy as sa
from sqlalchemy.orm import Session

from .config import get_settings
from .core.timeutil import ensure_utc, utcnow
from .db.models import Device, Farm, KnowledgeChunk, RoverSession, SensorReading, SensorWindow
from .db.session import session_scope
from .ingestion.aggregate import aggregate_bucket, clear_dirty, due_dirty_windows
from .ingestion.coverage import ensure_session_coverage, refresh_bucket
from .knowledge.chunks import build_daily_chunk, build_session_chunk, detect_events
from .knowledge.embeddings import get_embedder
from .knowledge.store import embed_pending

log = logging.getLogger("gaia.scheduler")

_state: dict = {"running": False, "last_run": None, "last_error": None, "last_prune": None}


def state() -> dict:
    return dict(_state)


def close_windows(db: Session, now: datetime, include_open: bool = False) -> int:
    n = 0
    for d in due_dirty_windows(db, now, include_open):
        device = db.get(Device, d.device_id)
        if device is not None:
            wins = aggregate_bucket(db, device, d.window_start)
            refresh_bucket(db, device, d.window_start)
            detect_events(db, device, wins)
            n += 1
        clear_dirty(db, d)
    return n


def close_idle_sessions(db: Session, now: datetime) -> int:
    gap = timedelta(minutes=get_settings().session_gap_minutes)
    n = 0
    for s in db.scalars(sa.select(RoverSession).where(RoverSession.status == "open")):
        if ensure_utc(now) - ensure_utc(s.last_data_at) > gap:
            s.status, s.ended_at = "closed", s.last_data_at
            n += 1
    return n


def build_pending_session_chunks(db: Session) -> int:
    n = 0
    rows = db.scalars(sa.select(RoverSession).where(RoverSession.status == "closed", RoverSession.chunk_id.is_(None)))
    for s in rows:
        if (s.summary or {}).get("chunked"):
            continue
        pending = db.scalar(sa.text(
            "SELECT count(*) FROM dirty_windows WHERE device_id = :d AND window_start >= :a AND window_start <= :b"),
            {"d": s.device_id, "a": s.started_at - timedelta(minutes=get_settings().window_minutes),
             "b": s.ended_at or s.last_data_at})
        if pending:
            continue  # wait until all of the session's windows are aggregated
        build_session_chunk(db, s)
        n += 1
    return n


def run_daily_chunks(db: Session, now: datetime) -> int:
    """Per farm, at local >= 00:05: the previous local day's chunk (rebuilt until local 02:00 for late data)."""
    from .core.timeutil import get_tz
    n = 0
    for farm in db.scalars(sa.select(Farm)):
        tz = get_tz(farm.timezone)
        local = ensure_utc(now).astimezone(tz)
        if local.time() < time(0, 5):
            continue
        target = local.date() - timedelta(days=1)
        exists = db.scalars(sa.select(KnowledgeChunk.id).where(
            KnowledgeChunk.farm_id == farm.id,
            KnowledgeChunk.source_id == f"daily:{farm.id}:{target.isoformat()}")).first()
        if exists and local.hour >= 2:
            continue
        if build_daily_chunk(db, farm, target):
            n += 1
    return n


def prune_raw(db: Session, now: datetime) -> int:
    s = get_settings()
    last = _state.get("last_prune")
    if last and ensure_utc(now) - last < timedelta(hours=1):
        return 0
    _state["last_prune"] = ensure_utc(now)
    cutoff = ensure_utc(now) - timedelta(days=s.raw_retention_days)
    return db.execute(sa.delete(SensorReading).where(SensorReading.ts < cutoff)).rowcount or 0


def run_once(now: datetime | None = None, include_open: bool = False, embed: bool = True) -> dict:
    """One maintenance pass. Each step is isolated so a failure never blocks the others."""
    now = ensure_utc(now or utcnow())
    result: dict = {}
    steps = [
        ("windows", lambda db: close_windows(db, now, include_open)),
        ("coverage", lambda db: ensure_session_coverage(db, now)),
        ("sessions_closed", lambda db: close_idle_sessions(db, now)),
        ("session_chunks", lambda db: build_pending_session_chunks(db)),
        ("daily_chunks", lambda db: run_daily_chunks(db, now)),
        ("pruned", lambda db: prune_raw(db, now)),
    ]
    if embed:
        steps.append(("embedded", lambda db: embed_pending(db, get_embedder(), now)))
    for name, fn in steps:
        try:
            with session_scope() as db:
                result[name] = fn(db)
        except Exception as exc:  # noqa: BLE001 - keep the loop alive
            log.exception("scheduler step %s failed", name)
            result[name] = f"error: {type(exc).__name__}"
            _state["last_error"] = f"{name}: {type(exc).__name__}"
    _state["last_run"] = now
    return result


async def loop(stop: asyncio.Event) -> None:
    interval = get_settings().scheduler_interval_seconds
    _state["running"] = True
    try:
        while not stop.is_set():
            await asyncio.to_thread(run_once)
            try:
                await asyncio.wait_for(stop.wait(), timeout=interval)
            except asyncio.TimeoutError:
                pass
    finally:
        _state["running"] = False
