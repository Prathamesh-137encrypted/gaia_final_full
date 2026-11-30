"""Integration check: the AGENTS' real provider (read-only role) against the BACKEND's real views and seeded data.

Ground truth is computed independently from the raw sensor_readings table as the superuser.
"""
import datetime as dt
import json
import os
from pathlib import Path
import sys

os.environ.setdefault(
    "GAIA_FARM_DATABASE_URL",
    "postgresql+psycopg://gaia_agent_reader:gaia_reader_dev@127.0.0.1:54329/gaia_dev",
)
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agents"))

import sqlalchemy as sa
from gaia_agents.config import Settings
from gaia_agents.data.provider import PostgresViewProvider

results = []


def check(name, ok, detail=""):
    results.append((name, ok, detail))
    print(("PASS " if ok else "FAIL ") + name + (f"  -- {detail}" if detail else ""))


su = sa.create_engine("postgresql+psycopg://postgres@127.0.0.1:54329/gaia_dev")
with su.connect() as c:
    farm = str(c.execute(sa.text("select id from farms order by created_at limit 1") if False else sa.text("select id from farms limit 1")).scalar())
    lo, hi = c.execute(sa.text("select min(ts), max(ts) from sensor_readings")).one()

prov = PostgresViewProvider(Settings())
check("provider configured", prov.configured)
check("reader connection ping", prov.ping())
vr = prov.views_ready()
check("all 5 views readable by the reader role", all(vr.values()) and len(vr) >= 5, json.dumps(vr))

# ---- exact statistics vs independent ground truth (humidity, soil_moisture, mq6) over the whole seeded period
start = lo.replace(minute=(lo.minute // 5) * 5, second=0, microsecond=0)
end = hi + dt.timedelta(seconds=1)
for sensor in ("humidity", "temperature", "soil_moisture", "mq6"):
    with su.connect() as c:
        t = c.execute(sa.text(
            "select count(*) n, avg(value) m, min(value) lo, max(value) hi from sensor_readings "
            "where farm_id=:f and sensor=:s and ts>=:a and ts<:z"), {"f": farm, "s": sensor, "a": start, "z": end}).one()
    got = prov.window_stats(farm, sensor, start, end)
    ok = (got["count"] == t.n and abs(got["mean"] - float(t.m)) < 1e-6 and abs(got["min"] - float(t.lo)) < 1e-9 and abs(got["max"] - float(t.hi)) < 1e-9)
    check(f"{sensor}: agents stats == raw ground truth", ok,
          f"n={got['count']}/{t.n} mean={got['mean']:.4f}/{float(t.m):.4f} min={got['min']}/{t.lo} max={got['max']}/{t.hi} basis={got.get('basis')}")

# ---- latest, series, coverage, sessions
lat = prov.latest(farm, "humidity", now=end)
check("latest humidity returned", lat is not None, str(lat)[:90])
ser = prov.series(farm, "humidity", start, end)
check("series returns points", bool(ser.get("points")), f"{len(ser.get('points', []))} points")
cov = prov.coverage_buckets(farm, ["soil_moisture", "mq5", "mq6", "humidity"], start, end)
statuses = sorted({r["status"] for r in cov})
check("coverage buckets returned with known statuses", bool(cov) and set(statuses) <= {"recorded", "off", "no_reading", "offline", "unknown"}, f"{len(cov)} rows, statuses={statuses}")
sess = prov.sessions(farm, start, end)
check("rover sessions returned", len(sess) >= 1, f"{len(sess)} sessions")

# ---- knowledge: lexical search over the chunks the backend built
check("lexical search ready", prov.lexical_ready())
hits = prov.knowledge_lexical(farm, "humidity gas soil moisture", None, None, None, 5)
check("lexical search returns chunks", len(hits) >= 1, "; ".join(h.get("title", "")[:40] for h in hits[:3]))
rec = prov.knowledge_recent(farm, ["sensor_session", "sensor_daily"], 3)
check("recent session/daily chunks returned", len(rec) >= 1, f"{len(rec)} chunks")

# ---- vector path: a chunk's own embedding must retrieve that chunk first (cosine ~1.0) through the view
with su.connect() as c:
    row = c.execute(sa.text("select id::text, embedding::text, embed_model from knowledge_chunks where farm_id=:f and embedding is not null limit 1"), {"f": farm}).one()
qvec = [float(x) for x in row[1].strip("[]").split(",")]
vh = prov.knowledge_vector(farm, qvec, None, None, None, 3, row[2])
check("vector search through the view ranks the identical chunk first", bool(vh) and str(vh[0]["id"]) == row[0] and vh[0]["score"] > 0.999, f"dim={len(qvec)} top_score={vh[0]['score']:.4f}" if vh else "no hits")

# ---- isolation & RLS: reader cannot read base tables, write, or read without app.current_farm_id
rd = sa.create_engine(os.environ["GAIA_FARM_DATABASE_URL"])
with rd.connect() as c:
    for stmt, label in (("select * from users limit 1", "reader cannot read users table"),
                        ("select * from sensor_readings limit 1", "reader cannot read base sensor_readings")):
        try:
            c.execute(sa.text(stmt)); c.rollback(); check(label, False, "unexpectedly allowed")
        except Exception as e:  # noqa: BLE001
            c.rollback(); check(label, "permission denied" in str(e).lower(), "permission denied")
    try:
        c.execute(sa.text("delete from agent_raw_telemetry_v")); check("reader cannot write through a view", False)
    except Exception as e:  # noqa: BLE001
        c.rollback(); check("reader cannot write through a view", True, type(e).__name__)
    unset_cnt = c.execute(sa.text("select count(*) from agent_raw_telemetry_v")).scalar()
    check("reader without app.current_farm_id gets 0 rows (fail closed)", unset_cnt == 0, f"count={unset_cnt}")
    c.rollback()
    c.execute(sa.text("select set_config('app.current_farm_id', :f, true)"), {"f": farm})
    scoped_cnt = c.execute(sa.text("select count(*) from agent_raw_telemetry_v")).scalar()
    check("reader with app.current_farm_id gets farm rows", scoped_cnt > 0, f"count={scoped_cnt}")
    c.rollback()

failed = [r for r in results if not r[1]]
print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
sys.exit(1 if failed else 0)

