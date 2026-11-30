"""PostgresViewProvider: read-only access to the five approved views.

Rules enforced here (docs/CONTRACTS.md section 3):
  * ONLY these views are ever queried: agent_raw_telemetry_v, agent_sensor_windows_v, agent_sensor_coverage_v,
    agent_rover_sessions_v, agent_knowledge_chunks_v.
  * SQL text comes from fixed templates in this file; every value is a bound parameter. The model never writes SQL.
  * ``farm_id`` is always supplied by trusted code (the request context), never by model output.
  * Averages over windows are ``SUM(sum_value) / SUM(count)`` -- never an average of window means.
  * Missing data is never zero-filled.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any

import sqlalchemy as sa
from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError

from ..config import Settings
from .timeutil import RangeError, ceil_bucket, iso

APPROVED_VIEWS = (
    "agent_raw_telemetry_v",
    "agent_sensor_windows_v",
    "agent_sensor_coverage_v",
    "agent_rover_sessions_v",
    "agent_knowledge_chunks_v",
)
BUCKET_MINUTES = 5
_NICE_BUCKETS = (10, 30, 60, 300, 900, 1800, 3600, 7200, 14400, 21600, 43200, 86400)
_ORIGIN = datetime(2000, 1, 1, tzinfo=timezone.utc)


class FarmDataUnavailable(RuntimeError):
    """Database unreachable / not configured."""


class FarmDataError(RuntimeError):
    """Query failed (timeout, permission, invalid)."""


def _wrap(exc: Exception) -> Exception:
    msg = str(getattr(exc, "orig", exc)).lower()
    if isinstance(exc, (OperationalError, InterfaceError)) and "statement timeout" not in msg and "canceling" not in msg:
        return FarmDataUnavailable("farm_db_unavailable")
    if "statement timeout" in msg or "canceling statement" in msg:
        return FarmDataError("query_timeout")
    if "permission denied" in msg:
        return FarmDataError("permission_denied")
    return FarmDataError("query_failed")


def choose_bucket(span_seconds: float, min_bucket: int, target_points: int = 120) -> int:
    want = max(min_bucket, span_seconds / target_points)
    for b in _NICE_BUCKETS:
        if b >= want and b >= min_bucket:
            return b
    return _NICE_BUCKETS[-1]


def _f(v: Any) -> float | None:
    return None if v is None else float(v)


# ---------------------------------------------------------------------------
# Fixed SQL templates
# ---------------------------------------------------------------------------
_SQL_WIN_AGG = sa.text(
    """
    SELECT COALESCE(SUM("count"), 0)::bigint AS n,
           SUM(sum_value) AS s,
           SUM("count" * (COALESCE(std_value, 0) * COALESCE(std_value, 0) + mean_value * mean_value)) AS ss,
           MIN(min_value) AS mn, MAX(max_value) AS mx,
           MAX(window_end) AS last_end
    FROM agent_sensor_windows_v
    WHERE farm_id = :farm_id AND sensor = :sensor AND window_start >= :a AND window_end <= :z
    """
)
_SQL_WIN_FIRST = sa.text(
    """SELECT "first_value" AS v, first_ts AS ts FROM agent_sensor_windows_v
       WHERE farm_id = :farm_id AND sensor = :sensor AND window_start >= :a AND window_end <= :z
       ORDER BY window_start ASC, first_ts ASC LIMIT 1"""
)
_SQL_WIN_LAST = sa.text(
    """SELECT "last_value" AS v, last_ts AS ts FROM agent_sensor_windows_v
       WHERE farm_id = :farm_id AND sensor = :sensor AND window_start >= :a AND window_end <= :z
       ORDER BY window_start DESC, last_ts DESC LIMIT 1"""
)
_SQL_WIN_MIN = sa.text(
    """SELECT min_value AS v, min_ts AS ts FROM agent_sensor_windows_v
       WHERE farm_id = :farm_id AND sensor = :sensor AND window_start >= :a AND window_end <= :z
       ORDER BY min_value ASC, window_start ASC LIMIT 1"""
)
_SQL_WIN_MAX = sa.text(
    """SELECT max_value AS v, max_ts AS ts FROM agent_sensor_windows_v
       WHERE farm_id = :farm_id AND sensor = :sensor AND window_start >= :a AND window_end <= :z
       ORDER BY max_value DESC, window_start ASC LIMIT 1"""
)
# all ranges are half-open [a, z), consistent with 5-minute windows [window_start, window_end)
_RAW_WHERE_HEAD = "farm_id = :farm_id AND sensor = :sensor AND ts >= :a AND ts < :z"
_RAW_WHERE_TAIL = "farm_id = :farm_id AND sensor = :sensor AND ts >= :a AND ts < :z"


def _raw_sql(where: str) -> dict[str, sa.TextClause]:
    return {
        "agg": sa.text(
            f"SELECT COUNT(*)::bigint AS n, SUM(value) AS s, SUM(value * value) AS ss, MIN(value) AS mn, "
            f"MAX(value) AS mx FROM agent_raw_telemetry_v WHERE {where}"
        ),
        "first": sa.text(f"SELECT value AS v, ts FROM agent_raw_telemetry_v WHERE {where} ORDER BY ts ASC LIMIT 1"),
        "last": sa.text(f"SELECT value AS v, ts FROM agent_raw_telemetry_v WHERE {where} ORDER BY ts DESC LIMIT 1"),
        "min": sa.text(f"SELECT value AS v, ts FROM agent_raw_telemetry_v WHERE {where} ORDER BY value ASC, ts ASC LIMIT 1"),
        "max": sa.text(f"SELECT value AS v, ts FROM agent_raw_telemetry_v WHERE {where} ORDER BY value DESC, ts ASC LIMIT 1"),
    }


_RAW_HEAD = _raw_sql(_RAW_WHERE_HEAD)
_RAW_TAIL = _raw_sql(_RAW_WHERE_TAIL)

_SQL_SERIES_WIN = sa.text(
    """
    SELECT date_bin(make_interval(secs => :bucket), window_start, :origin) AS t,
           SUM("count")::bigint AS n, SUM(sum_value) AS s, MIN(min_value) AS mn, MAX(max_value) AS mx
    FROM agent_sensor_windows_v
    WHERE farm_id = :farm_id AND sensor = :sensor AND window_start >= :a AND window_end <= :z
    GROUP BY 1 ORDER BY 1 LIMIT :cap
    """
)
_SQL_SERIES_RAW = sa.text(
    """
    SELECT date_bin(make_interval(secs => :bucket), ts, :origin) AS t,
           COUNT(*)::bigint AS n, SUM(value) AS s, MIN(value) AS mn, MAX(value) AS mx
    FROM agent_raw_telemetry_v
    WHERE farm_id = :farm_id AND sensor = :sensor AND ts >= :a AND ts < :z
    GROUP BY 1 ORDER BY 1 LIMIT :cap
    """
)
_SQL_LATEST_RAW = sa.text(
    """SELECT ts, value FROM agent_raw_telemetry_v
       WHERE farm_id = :farm_id AND sensor = :sensor AND ts >= :since
       ORDER BY ts DESC LIMIT 1"""
)
_SQL_LATEST_WIN = sa.text(
    """SELECT last_ts AS ts, "last_value" AS value FROM agent_sensor_windows_v
       WHERE farm_id = :farm_id AND sensor = :sensor
       ORDER BY window_start DESC LIMIT 1"""
)
_SQL_RAW_ROWS = sa.text(
    """SELECT ts, value FROM agent_raw_telemetry_v
       WHERE farm_id = :farm_id AND sensor = :sensor AND ts >= :a AND ts < :z
       ORDER BY ts ASC LIMIT :cap"""
)
_SQL_COVERAGE = sa.text(
    """SELECT sensor, bucket_start, status, readings, expected FROM agent_sensor_coverage_v
       WHERE farm_id = :farm_id AND sensor = ANY(:sensors) AND bucket_start >= :a AND bucket_start < :z
       ORDER BY sensor, bucket_start LIMIT :cap"""
)
_SQL_SESSIONS = sa.text(
    """SELECT device_id, started_at, last_data_at, ended_at, status FROM agent_rover_sessions_v
       WHERE farm_id = :farm_id AND started_at < :z AND COALESCE(ended_at, last_data_at, started_at) >= :a
       ORDER BY started_at DESC LIMIT 50"""
)
_CHUNK_COLS = (
    "id::text AS id, source_type, source_id, title, content, lang, time_start, time_end, created_at, embed_model"
)


def _knowledge_filters(source_types: list[str] | None, start: datetime | None, end: datetime | None) -> tuple[str, dict]:
    frag, params = "", {}
    if source_types:
        frag += " AND source_type = ANY(:stypes)"
        params["stypes"] = list(source_types)
    if start is not None:
        frag += " AND COALESCE(time_end, time_start, created_at) >= :t0"
        params["t0"] = start
    if end is not None:
        frag += " AND COALESCE(time_start, created_at) <= :t1"
        params["t1"] = end
    return frag, params


class PostgresViewProvider:
    def __init__(self, settings: Settings, engine: sa.Engine | None = None):
        self._settings = settings
        self._engine = engine
        self.row_cap = settings.db_row_cap

    # -- lifecycle -----------------------------------------------------------
    @property
    def configured(self) -> bool:
        return self._engine is not None or bool(self._settings.sqlalchemy_db_url)

    @property
    def engine(self) -> sa.Engine:
        if self._engine is None:
            url = self._settings.sqlalchemy_db_url
            if not url:
                raise FarmDataUnavailable("farm_db_not_configured")
            self._engine = sa.create_engine(
                url,
                pool_size=max(1, self._settings.db_pool_size),
                max_overflow=2,
                pool_timeout=5,
                pool_pre_ping=True,
                connect_args={
                    "connect_timeout": 5,
                    "options": f"-c statement_timeout={int(self._settings.db_statement_timeout_ms)} "
                               f"-c default_transaction_read_only=on",
                },
            )
        return self._engine

    def close(self) -> None:
        if self._engine is not None:
            self._engine.dispose()

    def _run(self, fn, farm_id: str | None = None):
        try:
            with self.engine.connect() as conn:
                try:
                    if farm_id:
                        conn.execute(
                            sa.text("SELECT set_config('app.current_farm_id', :fid, true)"),
                            {"fid": str(farm_id)},
                        )
                    return fn(conn)
                finally:
                    conn.rollback()
        except (FarmDataUnavailable, FarmDataError, RangeError):
            raise
        except DBAPIError as exc:
            raise _wrap(exc) from exc
        except sa.exc.SQLAlchemyError as exc:  # pool timeout etc.
            raise FarmDataUnavailable("farm_db_unavailable") from exc

    # -- health ----------------------------------------------------------------
    def ping(self) -> bool:
        try:
            return bool(self._run(lambda c: c.execute(sa.text("SELECT 1")).scalar() == 1))
        except Exception:
            return False

    def views_ready(self) -> dict[str, bool]:
        out: dict[str, bool] = {}
        for v in APPROVED_VIEWS:  # fixed constant names only
            try:
                self._run(lambda c, v=v: c.execute(sa.text(f"SELECT 1 FROM {v} LIMIT 0")))
                out[v] = True
            except Exception:
                out[v] = False
        return out

    # -- statistics ---------------------------------------------------------------
    @staticmethod
    def _merge(segments: list[dict]) -> dict:
        segs = [s for s in segments if s and s["n"] > 0]
        if not segs:
            return {"count": 0, "sum": None, "mean": None, "min": None, "max": None, "std": None,
                    "first": None, "last": None, "min_ts": None, "max_ts": None}
        n = sum(s["n"] for s in segs)
        total = sum(s["s"] for s in segs)
        ss = sum(s["ss"] for s in segs)
        mean = total / n
        var = max(0.0, ss / n - mean * mean)
        mn = min(segs, key=lambda s: s["min"][0])
        mx = max(segs, key=lambda s: s["max"][0])
        first = min(segs, key=lambda s: s["first"][1])
        last = max(segs, key=lambda s: s["last"][1])
        return {
            "count": int(n), "sum": total, "mean": mean, "min": mn["min"][0], "max": mx["max"][0],
            "std": math.sqrt(var),
            "first": {"value": first["first"][0], "ts": iso(first["first"][1])},
            "last": {"value": last["last"][0], "ts": iso(last["last"][1])},
            "min_ts": iso(mn["min"][1]) if mn["min"][1] else None,
            "max_ts": iso(mx["max"][1]) if mx["max"][1] else None,
        }

    def _raw_segment(self, conn, sql: dict, farm_id: str, sensor: str, a: datetime, z: datetime) -> dict | None:
        p = {"farm_id": farm_id, "sensor": sensor, "a": a, "z": z}
        agg = conn.execute(sql["agg"], p).mappings().one()
        if not agg["n"]:
            return None
        first = conn.execute(sql["first"], p).mappings().one()
        last = conn.execute(sql["last"], p).mappings().one()
        mn = conn.execute(sql["min"], p).mappings().one()
        mx = conn.execute(sql["max"], p).mappings().one()
        return {
            "n": int(agg["n"]), "s": float(agg["s"]), "ss": float(agg["ss"]),
            "min": (float(mn["v"]), mn["ts"]), "max": (float(mx["v"]), mx["ts"]),
            "first": (float(first["v"]), first["ts"]), "last": (float(last["v"]), last["ts"]),
        }

    def window_stats(self, farm_id: str, sensor: str, start: datetime, end: datetime,
                     resolution: str = "auto") -> dict:
        """Exact statistics over the half-open range [start, end).

        ``auto``/``window``: closed 5-minute windows fully inside the range (weighted by count) plus raw readings for
        the partial edges and the still-open window. ``raw``: only raw readings (retention-limited).
        """
        def go(conn):
            if resolution == "raw":
                seg = self._raw_segment(conn, _RAW_TAIL, farm_id, sensor, start, end)
                out = self._merge([seg] if seg else [])
                out["basis"] = "raw"
                out["windows"] = 0
                return out
            a = ceil_bucket(start, BUCKET_MINUTES)
            segments: list[dict] = []
            win_n = 0
            tail_from = a
            if a < end:
                p = {"farm_id": farm_id, "sensor": sensor, "a": a, "z": end}
                agg = conn.execute(_SQL_WIN_AGG, p).mappings().one()
                if agg["n"]:
                    win_n = int(agg["n"])
                    first_row = conn.execute(_SQL_WIN_FIRST, p).mappings().one()
                    last_row = conn.execute(_SQL_WIN_LAST, p).mappings().one()
                    mn = conn.execute(_SQL_WIN_MIN, p).mappings().one()
                    mx = conn.execute(_SQL_WIN_MAX, p).mappings().one()
                    segments.append({
                        "n": win_n, "s": float(agg["s"]), "ss": float(agg["ss"]),
                        "min": (float(mn["v"]), mn["ts"]), "max": (float(mx["v"]), mx["ts"]),
                        "first": (float(first_row["v"]), first_row["ts"]),
                        "last": (float(last_row["v"]), last_row["ts"]),
                    })
                    tail_from = agg["last_end"]
            head_end = min(a, end)
            if start < head_end:
                seg = self._raw_segment(conn, _RAW_HEAD, farm_id, sensor, start, head_end)
                if seg:
                    segments.append(seg)
            if tail_from <= end:
                seg = self._raw_segment(conn, _RAW_TAIL, farm_id, sensor, tail_from, end)
                if seg:
                    segments.append(seg)
            out = self._merge(segments)
            raw_n = out["count"] - win_n
            out["basis"] = "windows_weighted" if raw_n == 0 else ("raw" if win_n == 0 else "mixed")
            out["windows"] = win_n
            return out

        return self._run(go, farm_id=farm_id)

    def series(self, farm_id: str, sensor: str, start: datetime, end: datetime, resolution: str = "auto") -> dict:
        """Bucketed series (<= ~120 points): windows binned, plus raw for the open tail."""
        span = (end - start).total_seconds()
        use_raw_only = resolution == "raw"  # auto/window = hybrid (closed windows + raw edges), never raw-only
        bucket = choose_bucket(span, 10 if use_raw_only else (60 if span <= 3600 else BUCKET_MINUTES * 60))

        def go(conn):
            buckets: dict[datetime, dict] = {}

            def add(rows):
                for r in rows:
                    cur = buckets.setdefault(r["t"], {"n": 0, "s": 0.0, "mn": None, "mx": None})
                    cur["n"] += int(r["n"])
                    cur["s"] += float(r["s"])
                    cur["mn"] = float(r["mn"]) if cur["mn"] is None else min(cur["mn"], float(r["mn"]))
                    cur["mx"] = float(r["mx"]) if cur["mx"] is None else max(cur["mx"], float(r["mx"]))

            tail_from = start
            if not use_raw_only:
                a = ceil_bucket(start, BUCKET_MINUTES)
                if a < end:
                    rows = conn.execute(_SQL_SERIES_WIN, {"farm_id": farm_id, "sensor": sensor, "a": a, "z": end,
                                                          "bucket": float(bucket), "origin": _ORIGIN,
                                                          "cap": self.row_cap}).mappings().all()
                    add(rows)
                    last_end = conn.execute(_SQL_WIN_AGG, {"farm_id": farm_id, "sensor": sensor, "a": a, "z": end}
                                            ).mappings().one()["last_end"]
                    tail_from = last_end or a
                    head = conn.execute(_SQL_SERIES_RAW, {"farm_id": farm_id, "sensor": sensor, "a": start,
                                                          "z": a, "bucket": float(bucket),
                                                          "origin": _ORIGIN, "cap": self.row_cap}).mappings().all()
                    add(head)
                else:
                    tail_from = start
            rows = conn.execute(_SQL_SERIES_RAW, {"farm_id": farm_id, "sensor": sensor, "a": tail_from, "z": end,
                                                  "bucket": float(bucket), "origin": _ORIGIN,
                                                  "cap": self.row_cap}).mappings().all()
            add(rows)
            points = [
                {"t": iso(t), "mean": round(b["s"] / b["n"], 4), "min": b["mn"], "max": b["mx"], "n": b["n"]}
                for t, b in sorted(buckets.items()) if b["n"] > 0
            ]
            return {"bucket_seconds": bucket, "points": points}

        return self._run(go, farm_id=farm_id)

    def latest(self, farm_id: str, sensor: str, now: datetime | None = None, lookback_days: int = 30) -> dict | None:
        now = now or datetime.now(timezone.utc)

        def go(conn):
            raw = conn.execute(_SQL_LATEST_RAW, {"farm_id": farm_id, "sensor": sensor,
                                                 "since": now - timedelta(days=lookback_days)}).mappings().first()
            win = conn.execute(_SQL_LATEST_WIN, {"farm_id": farm_id, "sensor": sensor}).mappings().first()
            cands = [(r["ts"], float(r["value"]), src) for r, src in ((raw, "raw"), (win, "window")) if r]
            if not cands:
                return None
            ts, val, src = max(cands, key=lambda c: c[0])
            return {"value": val, "ts": iso(ts), "source": src}

        return self._run(go, farm_id=farm_id)

    def raw_rows(self, farm_id: str, sensor: str, start: datetime, end: datetime, limit: int | None = None) -> list[dict]:
        cap = min(limit or self.row_cap, self.row_cap)

        def go(conn):
            rows = conn.execute(_SQL_RAW_ROWS, {"farm_id": farm_id, "sensor": sensor, "a": start, "z": end,
                                                "cap": cap}).mappings().all()
            return [{"ts": iso(r["ts"]), "value": float(r["value"])} for r in rows]

        return self._run(go, farm_id=farm_id)

    # -- coverage -----------------------------------------------------------------
    def coverage_buckets(self, farm_id: str, sensors: list[str], start: datetime, end: datetime) -> list[dict]:
        cap = 20000

        def go(conn):
            rows = conn.execute(_SQL_COVERAGE, {"farm_id": farm_id, "sensors": list(sensors), "a": start, "z": end,
                                                "cap": cap}).mappings().all()
            if len(rows) >= cap:
                raise RangeError("coverage range too large; narrow the period")
            return [dict(r) for r in rows]

        return self._run(go, farm_id=farm_id)

    @staticmethod
    def coverage_segments(rows: list[dict], bucket_minutes: int = BUCKET_MINUTES) -> dict[str, list[dict]]:
        """Collapse consecutive same-status buckets into segments per sensor. Gaps stay gaps (no zero-fill)."""
        step = timedelta(minutes=bucket_minutes)
        out: dict[str, list[dict]] = {}
        for r in rows:
            segs = out.setdefault(r["sensor"], [])
            b = r["bucket_start"]
            if segs and segs[-1]["status"] == r["status"] and segs[-1]["_end_dt"] == b:
                s = segs[-1]
                s["_end_dt"] = b + step
                s["readings"] += int(r["readings"] or 0)
                s["expected"] += int(r["expected"] or 0)
            else:
                segs.append({"status": r["status"], "_start_dt": b, "_end_dt": b + step,
                             "readings": int(r["readings"] or 0), "expected": int(r["expected"] or 0)})
        for segs in out.values():
            for s in segs:
                s["start"] = iso(s.pop("_start_dt"))
                s["end"] = iso(s.pop("_end_dt"))
        return out

    # -- sessions -----------------------------------------------------------------
    def sessions(self, farm_id: str, start: datetime, end: datetime) -> list[dict]:
        def go(conn):
            rows = conn.execute(_SQL_SESSIONS, {"farm_id": farm_id, "a": start, "z": end}).mappings().all()
            out = []
            for r in rows:
                last = r["ended_at"] or r["last_data_at"] or r["started_at"]
                out.append({
                    "device_id": r["device_id"], "started_at": iso(r["started_at"]),
                    "last_data_at": iso(r["last_data_at"]) if r["last_data_at"] else None,
                    "ended_at": iso(r["ended_at"]) if r["ended_at"] else None, "status": r["status"],
                    "minutes": round(max(0.0, (last - r["started_at"]).total_seconds() / 60.0), 1),
                })
            return out

        return self._run(go, farm_id=farm_id)

    # -- knowledge ----------------------------------------------------------------
    @staticmethod
    def _chunk(r) -> dict:
        return {
            "id": r["id"], "source_type": r["source_type"], "source_id": r["source_id"], "title": r["title"],
            "content": r["content"], "lang": r["lang"],
            "time_start": iso(r["time_start"]) if r["time_start"] else None,
            "time_end": iso(r["time_end"]) if r["time_end"] else None,
        }

    def knowledge_lexical(self, farm_id: str, query: str, source_types: list[str] | None = None,
                          start: datetime | None = None, end: datetime | None = None, k: int = 8) -> list[dict]:
        frag, params = _knowledge_filters(source_types, start, end)
        sql = sa.text(
            f"SELECT {_CHUNK_COLS}, ts_rank(tsv, q) AS score "
            f"FROM agent_knowledge_chunks_v, websearch_to_tsquery('english', :q) AS q "
            f"WHERE farm_id = :farm_id AND tsv @@ q{frag} ORDER BY score DESC, created_at DESC LIMIT :k"
        )

        def go(conn):
            rows = conn.execute(sql, {"farm_id": farm_id, "q": query, "k": min(k, 20), **params}).mappings().all()
            return [{**self._chunk(r), "score": float(r["score"])} for r in rows]

        return self._run(go, farm_id=farm_id)

    def knowledge_vector(self, farm_id: str, qvec: list[float], source_types: list[str] | None = None,
                         start: datetime | None = None, end: datetime | None = None, k: int = 8,
                         embed_model: str | None = None) -> list[dict]:
        frag, params = _knowledge_filters(source_types, start, end)
        if embed_model:
            frag += " AND embed_model = :em"
            params["em"] = embed_model
        sql = sa.text(
            f"SELECT {_CHUNK_COLS}, 1 - (embedding <=> CAST(:qvec AS vector)) AS score "
            f"FROM agent_knowledge_chunks_v WHERE farm_id = :farm_id AND embedding IS NOT NULL{frag} "
            f"ORDER BY embedding <=> CAST(:qvec AS vector) LIMIT :k"
        )
        vec = "[" + ",".join(f"{float(x):.7g}" for x in qvec) + "]"

        def go(conn):
            rows = conn.execute(sql, {"farm_id": farm_id, "qvec": vec, "k": min(k, 20), **params}).mappings().all()
            return [{**self._chunk(r), "score": float(r["score"])} for r in rows]

        return self._run(go, farm_id=farm_id)

    def knowledge_in_period(self, farm_id: str, source_types: list[str], start: datetime, end: datetime,
                            k: int = 8) -> list[dict]:
        frag, params = _knowledge_filters(source_types, start, end)
        sql = sa.text(
            f"SELECT {_CHUNK_COLS} FROM agent_knowledge_chunks_v WHERE farm_id = :farm_id{frag} "
            f"ORDER BY COALESCE(time_start, created_at) DESC LIMIT :k"
        )

        def go(conn):
            rows = conn.execute(sql, {"farm_id": farm_id, "k": min(k, 20), **params}).mappings().all()
            return [self._chunk(r) for r in rows]

        return self._run(go, farm_id=farm_id)

    def knowledge_recent(self, farm_id: str, source_types: list[str], k: int = 5) -> list[dict]:
        sql = sa.text(
            f"SELECT {_CHUNK_COLS} FROM agent_knowledge_chunks_v WHERE farm_id = :farm_id AND source_type = ANY(:st) "
            f"ORDER BY COALESCE(time_start, created_at) DESC LIMIT :k"
        )

        def go(conn):
            rows = conn.execute(sql, {"farm_id": farm_id, "st": list(source_types), "k": min(k, 20)}).mappings().all()
            return [self._chunk(r) for r in rows]

        return self._run(go, farm_id=farm_id)

    def lexical_ready(self) -> bool:
        try:
            self._run(lambda c: c.execute(sa.text("SELECT 1 FROM agent_knowledge_chunks_v LIMIT 0")))
            return True
        except Exception:
            return False
