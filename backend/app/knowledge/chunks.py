"""Template-built English knowledge chunks (no LLM). docs/CONTRACTS.md section 7."""

from __future__ import annotations

import statistics
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core.sensors import GAS_SENSORS, SENSORS, fmt_num
from ..core.timeutil import ensure_utc, floor_bucket, get_tz, iso, local_day_bounds
from ..db.models import (
    Device, Diagnosis, Farm, FarmNote, KnowledgeChunk, RoverSession, SensorCoverage, SensorStateEvent, SensorWindow,
)
from .store import upsert_chunk

LABEL = {
    "temperature": "Air temperature", "humidity": "Humidity", "soil_moisture": "Soil moisture",
    "mq5": "MQ5 gas index", "mq6": "MQ6 gas index",
}
OFF_NAME = {"soil_moisture": "Soil probe", "mq5": "MQ5", "mq6": "MQ6"}
TEXT_SENSORS = ("temperature", "humidity", "soil_moisture", "mq5", "mq6")


# ---- formatting helpers ----------------------------------------------------

def hm(dt: datetime, tz: ZoneInfo) -> str:
    return ensure_utc(dt).astimezone(tz).strftime("%H:%M")


def date_str(dt: datetime, tz: ZoneInfo) -> str:
    d = ensure_utc(dt).astimezone(tz)
    return f"{d.day} {d:%b} {d.year}"


def tzname(dt: datetime, tz: ZoneInfo) -> str:
    return ensure_utc(dt).astimezone(tz).tzname() or "local"


def rng(lo: float, hi: float, decimals: int) -> str:
    return f"{fmt_num(lo, decimals)}–{fmt_num(hi, decimals)}"


def band_text(sensor: str, value: float) -> str:
    b = SENSORS[sensor].band_for(value)
    return b.key.replace("_", " ") if b else ""


def farm_tz(db: Session, farm_id: str) -> ZoneInfo:
    farm = db.get(Farm, farm_id)
    return get_tz(farm.timezone if farm else get_settings().farm_timezone)


# ---- window summaries --------------------------------------------------------

def window_summary(db: Session, *, farm_id: str | None = None, device_id: str | None = None,
                   start: datetime, end: datetime) -> dict[str, dict]:
    q = sa.select(
        SensorWindow.sensor,
        sa.func.sum(SensorWindow.count),
        sa.func.sum(SensorWindow.sum_value),
        sa.func.min(SensorWindow.min_value),
        sa.func.max(SensorWindow.max_value),
        sa.func.min(SensorWindow.first_ts),
        sa.func.max(SensorWindow.last_ts),
    ).where(SensorWindow.window_start >= floor_bucket(start, get_settings().window_minutes),
            SensorWindow.window_start < end)
    if device_id:
        q = q.where(SensorWindow.device_id == device_id)
    if farm_id:
        q = q.where(SensorWindow.farm_id == farm_id)
    out: dict[str, dict] = {}
    for sensor, n, total, lo, hi, first_ts, last_ts in db.execute(q.group_by(SensorWindow.sensor)):
        if not n:
            continue
        sub = sa.select(SensorWindow.min_ts, SensorWindow.max_ts, SensorWindow.min_value, SensorWindow.max_value).where(
            SensorWindow.sensor == sensor, SensorWindow.window_start >= floor_bucket(start, get_settings().window_minutes),
            SensorWindow.window_start < end)
        if device_id:
            sub = sub.where(SensorWindow.device_id == device_id)
        if farm_id:
            sub = sub.where(SensorWindow.farm_id == farm_id)
        rows = list(db.execute(sub))
        min_ts = min(rows, key=lambda r: r[2])[0]
        max_ts = max(rows, key=lambda r: r[3])[1]
        out[sensor] = {"n": int(n), "mean": float(total) / int(n), "min": float(lo), "max": float(hi),
                       "min_ts": min_ts, "max_ts": max_ts, "first_ts": first_ts, "last_ts": last_ts}
    return out


def sensor_sentence(sensor: str, st: dict, tz: ZoneInfo, extra: str = "") -> str:
    d = SENSORS[sensor].decimals
    mean = f"{st['mean']:.1f}"
    if sensor == "temperature":
        return f"Air temperature {rng(st['min'], st['max'], 1)}°C (mean {mean}°C, {st['n']} readings{extra})."
    if sensor == "humidity":
        return f"Humidity {rng(st['min'], st['max'], 1)}% (mean {mean}%, {st['n']} readings{extra})."
    if sensor == "soil_moisture":
        return f"Soil moisture mean {mean}% ({band_text(sensor, st['mean'])}), range {rng(st['min'], st['max'], 1)}%."
    # gas
    name = LABEL[sensor]
    band = band_text(sensor, st["max"])
    base = f"{name} {rng(st['min'], st['max'], d)} (relative index, not ppm), {band}"
    if band != "baseline":
        base += f", peak {fmt_num(st['max'], 0)} at {hm(st['max_ts'], tz)}"
    return base + "."


def off_sentences(db: Session, *, farm_id: str, start: datetime, end: datetime, present: set[str]) -> list[str]:
    out = []
    for toggle in ("mq5", "mq6", "soil_moisture"):
        if toggle in present:
            continue
        statuses = set(db.scalars(sa.select(SensorCoverage.status).where(
            SensorCoverage.farm_id == farm_id, SensorCoverage.sensor == toggle,
            SensorCoverage.bucket_start >= start, SensorCoverage.bucket_start < end).distinct()))
        if not statuses:
            out.append(f"{OFF_NAME[toggle]} off.")
        elif statuses == {"off"}:
            out.append(f"{OFF_NAME[toggle]} off.")
        else:
            out.append(f"{OFF_NAME[toggle]} on but no valid readings (warm-up or no signal).")
    return out


# ---- session + window chunks ------------------------------------------------

def _connection_gaps(db: Session, device_id: str, start: datetime, end: datetime, tz: ZoneInfo) -> str:
    rows = db.execute(sa.text(
        """SELECT prev_ts, ts FROM (
             SELECT ts, lag(ts) OVER (ORDER BY ts) AS prev_ts FROM sensor_readings
             WHERE device_id = :d AND sensor = 'humidity' AND ts >= :a AND ts <= :b) x
           WHERE ts - prev_ts > interval '60 seconds' ORDER BY ts LIMIT 3"""),
        {"d": device_id, "a": start, "b": end}).all()
    return "".join(f"; connection gap {hm(p, tz)}–{hm(t, tz)}" for p, t in rows)


def build_session_chunk(db: Session, sess: RoverSession) -> KnowledgeChunk | None:
    tz = farm_tz(db, sess.farm_id)
    start, end = ensure_utc(sess.started_at), ensure_utc(sess.ended_at or sess.last_data_at)
    summ = window_summary(db, device_id=sess.device_id, start=start, end=end + timedelta(seconds=1))
    sess.summary = {
        "chunked": True, "duration_s": int((end - start).total_seconds()),
        "sensors": {k: {"count": v["n"], "mean": round(v["mean"], 3), "min": v["min"], "max": v["max"]}
                    for k, v in summ.items()},
    }
    if not summ:
        return None
    parts = [f"Rover session, {date_str(start, tz)}, {hm(start, tz)}–{hm(end, tz)} {tzname(start, tz)}."]
    gaps = _connection_gaps(db, sess.device_id, start, end, tz)
    for sensor in TEXT_SENSORS:
        st = summ.get(sensor)
        if not st:
            continue
        if sensor == "soil_moisture":
            ev = db.scalars(sa.select(SensorStateEvent).where(
                SensorStateEvent.device_id == sess.device_id, SensorStateEvent.toggle == "soil_moisture",
                SensorStateEvent.state == "on", SensorStateEvent.ts >= start, SensorStateEvent.ts <= end)
                .order_by(SensorStateEvent.ts).limit(1)).first()
            when = f"switched on at {hm(ev.ts, tz)}" if ev else f"on from {hm(st['first_ts'], tz)}"
            parts.append(f"Soil probe {when}: soil moisture mean {st['mean']:.1f}% ({band_text(sensor, st['mean'])}).")
        else:
            parts.append(sensor_sentence(sensor, st, tz, gaps if sensor == "humidity" else ""))
    parts += off_sentences(db, farm_id=sess.farm_id, start=floor_bucket(start, get_settings().window_minutes),
                           end=end + timedelta(seconds=1), present=set(summ))
    ch = upsert_chunk(
        db, farm_id=sess.farm_id, source_type="sensor_session", source_id=f"session:{sess.id}",
        title=f"Rover session {hm(start, tz)}–{hm(end, tz)} ({start.astimezone(tz).day} {start.astimezone(tz):%b})",
        content=" ".join(parts), time_start=start, time_end=end,
        meta={"device": sess.device_id, "session_id": sess.id, "sensors": sorted(summ)})
    sess.chunk_id = ch.id
    if (end - start) > timedelta(minutes=30):
        build_window_chunks(db, sess, tz)
    return ch


def build_window_chunks(db: Session, sess: RoverSession, tz: ZoneInfo) -> int:
    start, end = ensure_utc(sess.started_at), ensure_utc(sess.ended_at or sess.last_data_at)
    cur = floor_bucket(start, 30)
    made = 0
    while cur <= end:
        nxt = cur + timedelta(minutes=30)
        summ = window_summary(db, device_id=sess.device_id, start=cur, end=nxt)
        if summ:
            parts = [f"{date_str(cur, tz)}, {hm(cur, tz)}–{hm(nxt, tz)} {tzname(cur, tz)}."]
            for sensor in TEXT_SENSORS:
                if sensor in summ:
                    parts.append(sensor_sentence(sensor, summ[sensor], tz))
            upsert_chunk(
                db, farm_id=sess.farm_id, source_type="sensor_window", source_id=f"window:{sess.device_id}:{iso(cur)}",
                title=f"Sensor window {hm(cur, tz)}–{hm(nxt, tz)}", content=" ".join(parts), time_start=cur,
                time_end=nxt, meta={"device": sess.device_id, "sensors": sorted(summ)})
            made += 1
        cur = nxt
    return made


# ---- daily chunk -------------------------------------------------------------

def build_daily_chunk(db: Session, farm: Farm, local_date) -> KnowledgeChunk | None:
    tz = get_tz(farm.timezone)
    a, b = local_day_bounds(local_date, tz)
    summ = window_summary(db, farm_id=farm.id, start=a, end=b)
    if not summ:
        return None
    sessions = list(db.scalars(sa.select(RoverSession).where(
        RoverSession.farm_id == farm.id, RoverSession.started_at < b,
        sa.func.coalesce(RoverSession.ended_at, RoverSession.last_data_at) >= a).order_by(RoverSession.started_at)))
    spans, total = [], 0
    for s in sessions:
        s0, s1 = max(ensure_utc(s.started_at), a), min(ensure_utc(s.ended_at or s.last_data_at), b)
        if s1 > s0:
            spans.append(f"{hm(s0, tz)}–{hm(s1, tz)}")
            total += int((s1 - s0).total_seconds())
    h, m = divmod(total // 60, 60)
    dur = f"{h} h {m} min" if h else f"{m} min"
    plural = "session" if len(spans) == 1 else "sessions"
    parts = [f"Daily summary, {date_str(a, tz)} ({tzname(a, tz)}). Rover ran {len(spans)} {plural}, total {dur} "
             f"({', '.join(spans)})."]
    for sensor in TEXT_SENSORS:
        st = summ.get(sensor)
        if not st:
            continue
        if sensor in ("temperature", "humidity"):
            unit = "°C" if sensor == "temperature" else "%"
            parts.append(f"{LABEL[sensor]} {rng(st['min'], st['max'], 1)}{unit} (mean {st['mean']:.1f}{unit}; "
                         f"lowest at {hm(st['min_ts'], tz)}, highest at {hm(st['max_ts'], tz)}).")
        elif sensor == "soil_moisture":
            parts.append(f"Soil moisture mean {st['mean']:.1f}% ({band_text(sensor, st['mean'])}), "
                         f"range {rng(st['min'], st['max'], 1)}%.")
        else:
            parts.append(sensor_sentence(sensor, st, tz))
    events = list(db.scalars(sa.select(KnowledgeChunk).where(
        KnowledgeChunk.farm_id == farm.id, KnowledgeChunk.source_type == "sensor_event",
        KnowledgeChunk.time_start >= a, KnowledgeChunk.time_start < b).order_by(KnowledgeChunk.time_start)))
    if events:
        parts.append("Events: " + "; ".join(e.title for e in events[:5]) + ".")
    parts += off_sentences(db, farm_id=farm.id, start=a, end=b, present=set(summ))
    return upsert_chunk(
        db, farm_id=farm.id, source_type="sensor_daily", source_id=f"daily:{farm.id}:{local_date.isoformat()}",
        title=f"Daily summary {local_date.day} {local_date:%b %Y}", content=" ".join(parts), time_start=a, time_end=b,
        meta={"date": local_date.isoformat(), "sensors": sorted(summ), "sessions": len(spans)})


# ---- event chunks ------------------------------------------------------------

def _recent_event(db: Session, farm_id: str, sensor: str, etype: str, ts: datetime, source_id: str) -> bool:
    rows = db.scalars(sa.select(KnowledgeChunk).where(
        KnowledgeChunk.farm_id == farm_id, KnowledgeChunk.source_type == "sensor_event",
        KnowledgeChunk.time_start >= ts - timedelta(minutes=30), KnowledgeChunk.time_start <= ts,
        KnowledgeChunk.source_id != source_id))
    return any((r.meta or {}).get("sensor") == sensor and (r.meta or {}).get("type") == etype for r in rows)


def detect_events(db: Session, device: Device, windows: list[SensorWindow]) -> list[KnowledgeChunk]:
    tz = farm_tz(db, device.farm_id)
    made: list[KnowledgeChunk] = []
    size = timedelta(minutes=get_settings().window_minutes)
    for w in windows:
        if w.count <= 0:
            continue
        sensor, mean = w.sensor, w.sum_value / w.count
        ws, we = ensure_utc(w.window_start), ensure_utc(w.window_end)
        etype = text = title = None
        if sensor in GAS_SENSORS:
            prev = [p.sum_value / p.count for p in db.scalars(sa.select(SensorWindow).where(
                SensorWindow.device_id == device.id, SensorWindow.sensor == sensor,
                SensorWindow.window_start < ws, SensorWindow.window_start >= ws - timedelta(minutes=60),
                SensorWindow.count >= 10)) if p.count]
            base = statistics.median(prev) if len(prev) >= 3 else None
            name = LABEL[sensor]
            if w.max_value >= 500:
                etype, kind = "gas_high", "high"
            elif base is not None and mean - base >= 100 and w.max_value >= 300:
                etype, kind = "gas_spike", "rose sharply"
            if etype:
                btxt = f", baseline about {fmt_num(base, 0)}" if base is not None else ""
                text = (f"Event, {date_str(ws, tz)} {hm(w.max_ts, tz)} {tzname(ws, tz)}: {name} {kind}, peak "
                        f"{fmt_num(w.max_value, 0)} (relative index, not ppm); window {hm(ws, tz)}–{hm(we, tz)} "
                        f"mean {fmt_num(mean, 0)}{btxt}.")
                title = f"{name} {kind} at {hm(w.max_ts, tz)}"
        elif sensor == "humidity" and mean >= 85:
            before = db.scalars(sa.select(SensorWindow).where(
                SensorWindow.device_id == device.id, SensorWindow.sensor == sensor,
                SensorWindow.window_start == ws - size)).first()
            if before and before.count and before.sum_value / before.count >= 85:
                etype = "very_humid"
                text = (f"Event, {date_str(ws, tz)} {hm(ws, tz)} {tzname(ws, tz)}: humidity stayed very high "
                        f"(mean {mean:.1f}%) for at least {2 * get_settings().window_minutes} minutes; "
                        f"fungal disease pressure rises in prolonged humid conditions.")
                title = f"Very humid air at {hm(ws, tz)}"
        elif sensor == "temperature" and w.max_value >= 38:
            etype = "heat"
            text = (f"Event, {date_str(ws, tz)} {hm(w.max_ts, tz)} {tzname(ws, tz)}: air temperature reached "
                    f"{w.max_value:.1f}°C (very hot); heat stress is possible.")
            title = f"Very hot at {hm(w.max_ts, tz)}"
        elif sensor == "soil_moisture" and mean < 25:
            a, b = local_day_bounds(ws.astimezone(tz).date(), tz)
            seen = db.scalars(sa.select(KnowledgeChunk).where(
                KnowledgeChunk.farm_id == device.farm_id, KnowledgeChunk.source_type == "sensor_event",
                KnowledgeChunk.time_start >= a, KnowledgeChunk.time_start < b)).all()
            if not any((r.meta or {}).get("type") == "soil_dry" for r in seen):
                etype = "soil_dry"
                text = (f"Event, {date_str(ws, tz)} {hm(ws, tz)} {tzname(ws, tz)}: soil moisture read dry "
                        f"(mean {mean:.1f}%); irrigation is likely needed soon.")
                title = f"Soil dry at {hm(ws, tz)}"
        if not etype:
            continue
        sid = f"event:{device.id}:{sensor}:{iso(ws)}"
        if _recent_event(db, device.farm_id, sensor, etype, ws, sid):
            continue
        made.append(upsert_chunk(
            db, farm_id=device.farm_id, source_type="sensor_event", source_id=sid, title=title, content=text,
            time_start=ws, time_end=we,
            meta={"device": device.id, "sensor": sensor, "type": etype, "window_start": iso(ws),
                  "value": round(w.max_value if sensor != "soil_moisture" else mean, 2)}))
    return made


# ---- diagnosis + note chunks -------------------------------------------------

def diagnosis_chunk_text(d: Diagnosis, tz: ZoneInfo) -> tuple[str, str]:
    r = d.result or {}
    v = r.get("visual") or {}
    when = f"{date_str(d.created_at, tz)} {hm(d.created_at, tz)} {tzname(d.created_at, tz)}"
    if v.get("is_plant") is False:
        return "Crop photo not recognised as a plant", f"Crop photo taken {when} was not recognised as a plant."
    plant = v.get("plant") or "an unidentified plant"
    diag = v.get("diagnosis") or "no clear diagnosis"
    hint = f" (crop hint: {d.crop_hint})" if d.crop_hint else ""
    parts = [f"Possible diagnosis from a crop photo taken {when}{hint}: {diag} on {plant}.",
             f"Health status: {v.get('health_status', 'uncertain')}."]
    ev = [e for e in (v.get("evidence") or []) if e][:3]
    if ev:
        parts.append("Visual evidence: " + "; ".join(ev) + ".")
    if v.get("severity") and v["severity"] != "unknown":
        parts.append(f"Severity: {v['severity']}.")
    if isinstance(v.get("confidence"), (int, float)):
        parts.append(f"Confidence (rough, uncalibrated): {float(v['confidence']):.2f}.")
    return f"Possible {diag} ({plant})", " ".join(parts)


def build_diagnosis_chunk(db: Session, d: Diagnosis) -> KnowledgeChunk:
    tz = farm_tz(db, d.farm_id)
    title, content = diagnosis_chunk_text(d, tz)
    ch = upsert_chunk(db, farm_id=d.farm_id, source_type="diagnosis", source_id=f"diagnosis:{d.id}", title=title,
                      content=content, time_start=d.created_at, time_end=d.created_at,
                      meta={"diagnosis_id": d.id, "source": d.source})
    d.chunk_id = ch.id
    return ch


def build_note_chunk(db: Session, n: FarmNote) -> KnowledgeChunk:
    title = (n.text_en.strip().splitlines() or ["Farm note"])[0][:60]
    return upsert_chunk(
        db, farm_id=n.farm_id, source_type="farm_note", source_id=f"note:{n.id}", title=f"Note: {title}",
        content=n.text_en, content_original=n.text_original if n.text_original != n.text_en else None, lang=n.lang,
        time_start=n.created_at, time_end=n.created_at, meta={"note_id": n.id})
