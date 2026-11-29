"""Seed a DEMO farmer with ~3 days of clearly-labelled SYNTHETIC rover data (never real measurements).

    .venv\\Scripts\\python -m scripts.seed_dev [--days 3] [--step 10] [--real-embeddings]

Creates: farmer `demo` / `demo1234`, farm "Demo Farm (SYNTHETIC DATA)", rover `rover-01` (its device key is printed),
morning + evening rover sessions per day, a gas spike (day -2 evening), a humid spell and a Wi-Fi gap (day -1 morning),
then runs aggregation, coverage, session/daily chunks and embeddings (fake embedder unless --real-embeddings).
Re-running replaces the previous synthetic data of the demo farm. Refuses to run with GAIA_ENV=prod.
"""

from __future__ import annotations

import argparse
import math
import os
import sys
from datetime import datetime, timedelta

# the fake embedder is allowed for dev seeding only; decided before settings are first read
if "--real-embeddings" not in sys.argv:
    os.environ["EMBEDDING_PROVIDER"] = "fake"

import sqlalchemy as sa  # noqa: E402

from app import scheduler  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.core.security import control_key, hash_device_key, hash_password, new_device_key  # noqa: E402
from app.core.timeutil import get_tz, local_day_bounds, utcnow  # noqa: E402
from app.db.init import init_database  # noqa: E402
from app.db.models import (  # noqa: E402
    Device, DeviceSwitch, DirtyWindow, Farm, FarmNote, KnowledgeChunk, RoverHeartbeat, RoverSession,
    SensorCoverage, SensorReading, SensorStateEvent, SensorWindow, User,
)
from app.db.session import SessionLocal, get_engine  # noqa: E402
from app.ingestion.telemetry import init_device_switches, process_frame, set_desired  # noqa: E402
from app.knowledge.chunks import build_daily_chunk, build_note_chunk  # noqa: E402

PHONE = "+919999900001"


def get_or_create_user(db) -> User:
    user = db.scalars(sa.select(User).where(User.phone == PHONE)).first()
    if user is None:
        user = User(name="Demo Farmer", phone=PHONE, language="en", theme="system", status="active")
        db.add(user)
    user.username, user.password_hash = "demo", hash_password("demo1234")
    user.status, user.activated_at = "active", utcnow()
    db.flush()
    farm = db.scalars(sa.select(Farm).where(Farm.owner_user_id == user.id)).first()
    if farm is None:
        farm = Farm(owner_user_id=user.id, name="Demo Farm (SYNTHETIC DATA)", timezone=get_settings().farm_timezone)
        db.add(farm)
    farm.state, farm.district, farm.lat, farm.lon = "Maharashtra", "Pune", 18.52, 73.86
    db.flush()
    return user


def wipe_synthetic(db, farm: Farm, device_id: str) -> None:
    for model in (SensorReading, SensorWindow, SensorCoverage):
        db.execute(sa.delete(model).where(model.farm_id == farm.id))
    db.execute(sa.delete(KnowledgeChunk).where(KnowledgeChunk.farm_id == farm.id))
    db.execute(sa.delete(RoverSession).where(RoverSession.farm_id == farm.id))
    db.execute(sa.delete(FarmNote).where(FarmNote.farm_id == farm.id))
    for model in (DirtyWindow, RoverHeartbeat, SensorStateEvent):
        db.execute(sa.delete(model).where(model.device_id == device_id))


def get_or_create_device(db, farm: Farm, start: datetime) -> tuple[Device, str]:
    device_id = "rover-01"
    device = db.get(Device, device_id)
    if device is not None and device.farm_id != farm.id:
        device_id = "rover-demo"
        device = db.get(Device, device_id)
    key = new_device_key()
    if device is None:
        device = Device(id=device_id, farm_id=farm.id, name="Demo rover", key_hash=hash_device_key(key), created_at=start)
        db.add(device)
        db.flush()
    else:
        device.key_hash = hash_device_key(key)
    wipe_synthetic(db, farm, device.id)
    device.created_at, device.last_seq = start, None
    db.execute(sa.delete(DeviceSwitch).where(DeviceSwitch.device_id == device.id))
    db.flush()
    init_device_switches(db, device)
    return device, key


def wave(t_s: float, lo: float, hi: float, period_s: float, phase: float = 0.0) -> float:
    return lo + (hi - lo) * (0.5 + 0.5 * math.sin(2 * math.pi * t_s / period_s + phase))


def run_session(db, device: Device, start: datetime, minutes: int, step: int, day_index: int, kind: str) -> int:
    """One rover session. kind: morning (soil probe in the ground after 15 min) | evening (MQ5 also on)."""
    end = start + timedelta(minutes=minutes)
    set_desired(db, device, "mq6", True, start - timedelta(seconds=1))
    if kind == "evening":
        set_desired(db, device, "mq5", True, start - timedelta(seconds=1))
    soil_on_at = start + timedelta(minutes=15)
    soil_raw_base = {0: 480, 1: 440, 2: 520}.get(day_index % 3, 480)
    gap = (start + timedelta(minutes=20), start + timedelta(minutes=23, seconds=30)) \
        if (day_index == 2 and kind == "morning") else None  # Wi-Fi gap on day -1 morning
    humid = (start + timedelta(minutes=5), start + timedelta(minutes=20)) \
        if (day_index == 2 and kind == "morning") else None
    spike = (start + timedelta(minutes=12), start + timedelta(minutes=16)) \
        if (day_index == 1 and kind == "evening") else None  # gas spike on day -2 evening
    t, seq, frames, soil_on = start, 0, 0, False
    while t < end:
        if not soil_on and kind == "morning" and t >= soil_on_at:
            set_desired(db, device, "soil_moisture", True, t)
            soil_on = True
        if gap and gap[0] <= t < gap[1]:
            t += timedelta(seconds=step)
            continue
        s = (t - start).total_seconds()
        base_t = 22.0 if kind == "morning" else 29.0
        temp = wave(s, base_t, base_t + 3.0, 1800, day_index) + (day_index * 0.4)
        hum = wave(s, 70 if kind == "morning" else 55, 78 if kind == "morning" else 62, 1500, 1 + day_index)
        if humid and humid[0] <= t < humid[1]:
            hum = 87.0 + 2.0 * math.sin(s / 40.0)
        mq6 = 200 + 12 * math.sin(s / 90.0)
        if spike and spike[0] <= t < spike[1]:
            mq6 = 540 + 40 * math.sin(s / 20.0)
        mq5 = 180 + 9 * math.sin(s / 70.0)
        soil = soil_raw_base + 6 * math.sin(s / 200.0)
        seq += 1
        process_frame(db, device, {
            "seq": seq, "uptime_ms": seq * step * 1000, "temp_c": round(temp, 1), "humidity_pct": round(hum, 1),
            "mq5_enabled": kind == "evening", "mq5_raw": round(mq5) if kind == "evening" else None,
            "mq6_enabled": True, "mq6_raw": round(mq6), "soil_raw": round(soil), "distance_cm": 80.0,
        }, t)
        frames += 1
        t += timedelta(seconds=step)
    # session over: the app switches everything off and the Nano reports it with one last frame
    for tog in ("mq5", "mq6", "soil_moisture"):
        set_desired(db, device, tog, False, end)
    seq += 1
    process_frame(db, device, {"seq": seq, "temp_c": None, "humidity_pct": None, "mq5_enabled": False,
                               "mq5_raw": None, "mq6_enabled": False, "mq6_raw": None, "soil_raw": 0,
                               "distance_cm": None}, end)
    db.commit()
    return frames


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=3)
    ap.add_argument("--step", type=int, default=10, help="seconds between synthetic frames (real rover: 1)")
    ap.add_argument("--real-embeddings", action="store_true", help="use the configured embedding server")
    args = ap.parse_args()
    s = get_settings()
    if s.is_prod:
        sys.exit("refusing to seed synthetic data with GAIA_ENV=prod")
    init_database(get_engine())
    tz = get_tz(s.farm_timezone)
    now = utcnow()
    today = now.astimezone(tz).date()
    first_day = today - timedelta(days=args.days)
    start_utc = local_day_bounds(first_day, tz)[0] - timedelta(days=1)

    with SessionLocal() as db:
        user = get_or_create_user(db)
        farm = db.scalars(sa.select(Farm).where(Farm.owner_user_id == user.id)).one()
        device, key = get_or_create_device(db, farm, start_utc)
        db.commit()
        total = 0
        for i in range(args.days):
            day = first_day + timedelta(days=i)
            a, _ = local_day_bounds(day, tz)
            for kind, offset in (("morning", timedelta(hours=6, minutes=30)), ("evening", timedelta(hours=17))):
                mins = 45 if kind == "morning" else 30
                total += run_session(db, device, a + offset, mins, args.step, i, kind)
            print(f"  seeded {day} (synthetic)")
        db.expire_all()
        print(f"{total} synthetic frames processed; aggregating ...")

        result = scheduler.run_once(now=now, embed=False)  # windows, coverage, sessions, session chunks
        farm = db.scalars(sa.select(Farm).where(Farm.id == farm.id)).one()
        for i in range(args.days):
            build_daily_chunk(db, farm, first_day + timedelta(days=i))
        notes = [("[demo note] Irrigated the east block this morning.", first_day + timedelta(days=1)),
                 ("[demo note] Noticed yellowing on lower tomato leaves near the gate.", first_day + timedelta(days=2))]
        for text, day in notes:
            n = FarmNote(farm_id=farm.id, user_id=user.id, text_original=text, text_en=text, lang="en",
                         created_at=local_day_bounds(day, tz)[0] + timedelta(hours=10))
            db.add(n)
            db.flush()
            build_note_chunk(db, n)
        db.flush()
        for ch in db.scalars(sa.select(KnowledgeChunk).where(KnowledgeChunk.farm_id == farm.id)):
            ch.meta = {**(ch.meta or {}), "synthetic": True}
        db.commit()
        result["embedded"] = scheduler.run_once(now=now, embed=True)["embedded"]
        chunks = dict(db.execute(sa.select(KnowledgeChunk.source_type, sa.func.count())
                                 .where(KnowledgeChunk.farm_id == farm.id).group_by(KnowledgeChunk.source_type)).all())
        pending = db.scalar(sa.select(sa.func.count()).select_from(KnowledgeChunk).where(
            KnowledgeChunk.farm_id == farm.id, KnowledgeChunk.embed_status != "done"))
        print("maintenance:", result)
        print("chunks:", chunks, "| not yet embedded:", pending)
        print("\n=== DEMO ACCOUNT (all data is SYNTHETIC) ===")
        print("  username: demo      password: demo1234")
        print(f"  device id: {device.id}")
        print(f"  DEVICE KEY (X-Device-Key, shown once): {key}")
        print(f"  CONTROL KEY (X-Control-Key, derived):  {control_key(device.id)}")


if __name__ == "__main__":
    main()
