"""Shared fixtures: a throwaway Postgres database (gaia_agents_test) in the dev cluster, seeded with the
conversation's sample data, a read-only role, scripted fake LLMs, fake embedder/search, stub HTTP."""

from __future__ import annotations

import io
import math
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
import sqlalchemy as sa

from gaia_agents.config import Settings
from gaia_agents.container import Services, build_services
from gaia_agents.data.embedder import BackendEmbedder, EmbeddingUnavailable
from gaia_agents.data.provider import PostgresViewProvider
from gaia_agents.llm.base import ChatResult, ProviderError, ToolCall
from gaia_agents.llm.router import LLMRouter
from gaia_agents.tools.weather import Geo
from gaia_agents.translate.service import TranslationService

ADMIN_DSN = os.environ.get("GAIA_TEST_PG_ADMIN_DSN", "postgresql+psycopg://postgres@127.0.0.1:54329/template1")
TEST_DB = "gaia_agents_test"
HOST_PORT = ADMIN_DSN.split("@", 1)[1].rsplit("/", 1)[0]
OWNER_DSN = f"postgresql+psycopg://postgres@{HOST_PORT}/{TEST_DB}"
READER_DSN = f"postgresql+psycopg://gaia_agents_test_reader:readerpw@{HOST_PORT}/{TEST_DB}"

FARM = "11111111-1111-1111-1111-111111111111"
OTHER_FARM = "22222222-2222-2222-2222-222222222222"
DEV = "rover-01"
T0 = datetime(2026, 11, 28, 1, 30, tzinfo=timezone.utc)  # 07:00 IST
NOW = datetime(2026, 11, 28, 2, 0, tzinfo=timezone.utc)  # fixed "now" for deterministic token resolution


def unit_vec(i: int, dim: int = 768) -> list[float]:
    v = [0.0] * dim
    v[i] = 1.0
    return v


def vec_literal(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.6g}" for x in v) + "]"


def temp_value(i: int) -> float:
    return 26.0 + (i % 10) * 0.1


def make_settings(**kw) -> Settings:
    base = dict(service_key="test-key", farm_database_url=READER_DSN, backend_url="http://backend.test",
                llm_primary_base_url="http://llm.test/v1", llm_primary_model="fake-qwen",
                gemini_api_key=None, gemini_model=None, translate_providers="", search_provider="ddgs")
    base.update(kw)
    return Settings(_env_file=None, **base)


# ----------------------------------------------------------------------------- database
def _seed(conn) -> None:
    ins_w = sa.text(
        "INSERT INTO sensor_windows (farm_id, device_id, sensor, window_start, window_end, count, sum_value, sum_sq,"
        " min_value, max_value, first_value, last_value, first_ts, last_ts, min_ts, max_ts) VALUES "
        "(:farm, :dev, :sensor, :ws, :we, :n, :s, :ss, :mn, :mx, :fv, :lv, :fts, :lts, :mnts, :mxts)")

    def window(farm, sensor, start, n, s, ss, mn, mx, fv, lv, dev=DEV):
        conn.execute(ins_w, dict(farm=farm, dev=dev, sensor=sensor, ws=start, we=start + timedelta(minutes=5), n=n,
                                 s=s, ss=ss, mn=mn, mx=mx, fv=fv, lv=lv, fts=start + timedelta(seconds=1),
                                 lts=start + timedelta(minutes=5) - timedelta(seconds=1),
                                 mnts=start + timedelta(seconds=30), mxts=start + timedelta(seconds=90)))

    # humidity: the conversation's example (windows only, NO raw): 300 @ 64.4 and 100 @ 70.0 -> weighted 65.8
    window(FARM, "humidity", T0, 300, 19320.0, 300 * (0.8 ** 2 + 64.4 ** 2), 63.0, 66.0, 64.0, 65.0)
    window(FARM, "humidity", T0 + timedelta(minutes=5), 100, 7000.0, 100 * (0.5 ** 2 + 70.0 ** 2), 69.0, 71.0, 69.5, 70.5)
    # soil moisture and mq6
    window(FARM, "soil_moisture", T0 + timedelta(minutes=5), 100, 5000.0, 100 * (0.9 ** 2 + 50.0 ** 2), 48.5, 51.5, 49.0, 51.0)
    window(FARM, "mq6", T0, 180, 38232.0, 180 * (4.0 ** 2 + 212.4 ** 2), 205.0, 221.0, 207.0, 215.0)
    # another farm's humidity (must never leak)
    window(OTHER_FARM, "humidity", T0, 50, 5000.0, 50 * 100.0 ** 2, 99.0, 101.0, 99.0, 101.0, dev="rover-99")

    # temperature: raw 1 Hz for 01:30:00-01:34:59 plus its window row computed from the same raw, plus extra raw
    raw = [(T0 + timedelta(seconds=i), temp_value(i)) for i in range(300)]
    vals = [v for _, v in raw]
    conn.execute(ins_w, dict(farm=FARM, dev=DEV, sensor="temperature", ws=T0, we=T0 + timedelta(minutes=5), n=300,
                             s=sum(vals), ss=sum(v * v for v in vals), mn=min(vals), mx=max(vals), fv=vals[0],
                             lv=vals[-1], fts=raw[0][0], lts=raw[-1][0], mnts=raw[0][0], mxts=raw[9][0]))
    extra = [(T0 + timedelta(seconds=300 + i), temp_value(300 + i)) for i in range(61)]  # 01:35:00..01:36:00
    ins_r = sa.text("INSERT INTO sensor_readings (farm_id, device_id, sensor, ts, value) VALUES (:f, :d, :s, :ts, :v)")
    conn.execute(ins_r, [dict(f=FARM, d=DEV, s="temperature", ts=ts, v=v) for ts, v in raw + extra])
    # humidity raw tail after the windows: 60 rows of 72.0 from 01:40:00
    conn.execute(ins_r, [dict(f=FARM, d=DEV, s="humidity", ts=T0 + timedelta(minutes=10, seconds=i), v=72.0)
                         for i in range(60)])
    # latest soil reading (raw, newer than any window)
    conn.execute(ins_r, [dict(f=FARM, d=DEV, s="soil_moisture", ts=T0 + timedelta(minutes=20), v=47.5)])

    cov = sa.text("INSERT INTO sensor_coverage (farm_id, device_id, sensor, bucket_start, status, readings, expected)"
                  " VALUES (:f, :d, :s, :b, :st, :r, :e)")
    rows = [
        ("soil_moisture", 0, "off", 0, 0), ("mq5", 0, "off", 0, 0), ("humidity", 0, "recorded", 300, 300),
        ("humidity", 5, "recorded", 100, 300), ("soil_moisture", 5, "recorded", 100, 240),
        ("mq6", 0, "recorded", 180, 180), ("mq5", 5, "unknown", 0, 0), ("temperature", 10, "offline", 0, 300),
        ("mq6", 5, "no_reading", 0, 120),
    ]
    conn.execute(cov, [dict(f=FARM, d=DEV, s=s, b=T0 + timedelta(minutes=m), st=st, r=r, e=e)
                       for s, m, st, r, e in rows])

    conn.execute(sa.text(
        "INSERT INTO rover_sessions (farm_id, device_id, started_at, last_data_at, ended_at, status) VALUES "
        "(:f, :d, :a, :b, :c, 'closed'), (:f, :d, :e, :e, NULL, 'open')"),
        dict(f=FARM, d=DEV, a=T0, b=T0 + timedelta(minutes=10), c=T0 + timedelta(minutes=20), e=T0 + timedelta(hours=24)))

    kc = sa.text(
        "INSERT INTO knowledge_chunks (farm_id, source_type, source_id, title, content, lang, embedding, embed_model,"
        " time_start, time_end) VALUES (:f, :st, :sid, :title, :content, 'en', CAST(:emb AS vector), 'test-embed',"
        " :ts, :te)")
    chunks = [
        (FARM, "sensor_session", "session:1", "Rover session 07:00-07:10",
         "Rover session, 28 Nov 2026, 07:00-07:10 IST. Humidity 63-71% (mean 65.8%, 400 readings; connection gap "
         "07:05-07:08). MQ6 gas index 205-221 (relative index, not ppm), baseline. Soil probe switched on at 07:06.",
         0, T0, T0 + timedelta(minutes=10)),
        (FARM, "farm_note", "note:1", "Irrigation note", "Watered the eastern part of the field today.", 1,
         T0 + timedelta(hours=1), None),
        (FARM, "diagnosis", "diagnosis:1", "Possible early blight on tomato",
         "Possible early blight on tomato leaf: concentric brown lesions with yellow halo on lower leaves.", 2,
         T0 + timedelta(minutes=6), T0 + timedelta(minutes=6)),
        (OTHER_FARM, "farm_note", "note:other", "Other farm secret", "Watered the eastern part secretly.", 0,
         T0, None),
    ]
    for farm, st, sid, title, content, idx, ts, te in chunks:
        conn.execute(kc, dict(f=farm, st=st, sid=sid, title=title, content=content, emb=vec_literal(unit_vec(idx)),
                              ts=ts, te=te))


@pytest.fixture(scope="session")
def pg_ready():
    """Create gaia_agents_test with schema + seed, or skip the DB tests if the dev cluster is unreachable."""
    try:
        admin = sa.create_engine(ADMIN_DSN, isolation_level="AUTOCOMMIT", connect_args={"connect_timeout": 3})
        with admin.connect() as c:
            c.execute(sa.text(f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '{TEST_DB}'"))
            c.execute(sa.text(f"DROP DATABASE IF EXISTS {TEST_DB}"))
            c.execute(sa.text(f"CREATE DATABASE {TEST_DB}"))
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"dev Postgres not reachable at {HOST_PORT} ({type(exc).__name__}); start backend/.devpg first")
    owner = sa.create_engine(OWNER_DSN)
    schema = (Path(__file__).parent / "sql" / "schema.sql").read_text(encoding="utf-8")
    with owner.begin() as conn:
        conn.exec_driver_sql(schema)
        _seed(conn)
    yield {"owner": owner, "reader_dsn": READER_DSN}
    owner.dispose()


@pytest.fixture
def provider(pg_ready):
    p = PostgresViewProvider(make_settings())
    yield p
    p.close()


# ----------------------------------------------------------------------------- fakes
class ScriptedLLM:
    """Fake provider. `planner` serves json_mode calls, `chat` serves everything else (queue of results/errors)."""

    def __init__(self, name="llamacpp", model="fake-qwen", is_cloud=False, healthy=True, planner=None, chat=None,
                 json_responses=None):
        self.name, self.model, self.is_cloud, self.supports_vision = name, model, is_cloud, True
        self.healthy = healthy
        self.planner = list(planner or [])
        self.chat_queue = list(chat or [])
        self.json_queue = list(json_responses or [])
        self.calls: list[dict] = []
        self.configured_flag = True

    @property
    def configured(self) -> bool:
        return self.configured_flag

    async def health(self) -> bool:
        return self.healthy

    async def chat(self, messages, tools=None, json_mode=False, temperature=0.2, max_tokens=1024):
        self.calls.append({"messages": [dict(m) for m in messages], "tools": tools, "json_mode": json_mode})
        if not self.healthy:
            raise ProviderError("connection_error", self.name)
        queue = self.json_queue if (json_mode and self.json_queue and not tools) else (
            self.planner if json_mode and self.planner else self.chat_queue)
        if not queue:
            return ChatResult(content="OK")
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        if callable(item):
            return item(messages, tools)
        return item


def tool_call(name: str, args: dict, cid: str = "call_1") -> ToolCall:
    return ToolCall(id=cid, name=name, args=args)


class FakeEmbedder(BackendEmbedder):
    def __init__(self, vec_index: int | None = 0, available: bool = True, reason: str = "embedding_unavailable"):
        super().__init__(make_settings())
        self.vec_index, self.available_flag, self.reason = vec_index, available, reason
        self.queries: list[str] = []

    async def embed_query(self, text: str) -> list[float]:
        self.queries.append(text)
        if not self.available_flag:
            raise EmbeddingUnavailable(self.reason)
        return unit_vec(self.vec_index or 0)

    async def health(self, ttl: float = 15.0) -> dict:
        return {"configured": self.available_flag or self.reason != "embedding_model_not_configured",
                "available": self.available_flag, "model": "test-embed" if self.available_flag else None,
                "dim": 768 if self.available_flag else None}


class FakeSearch:
    name = "fake"

    def __init__(self, hits=None, fail=False, available=True):
        self.hits, self.fail, self._available = hits or [], fail, available
        self.queries: list[str] = []

    def available(self) -> bool:
        return self._available

    async def search(self, query, n=5):
        self.queries.append(query)
        if self.fail:
            raise RuntimeError("boom")
        return list(self.hits)[:n]


def mock_client_factory(handler):
    return lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler), timeout=5.0)


def make_services(provider: PostgresViewProvider, primary: ScriptedLLM | None = None, fallback: ScriptedLLM | None = None,
                  mode: str = "primary_with_fallback", embedder=None, search=None, geo=None, translator=None,
                  allow_farm_cloud: bool = False, settings: Settings | None = None, hybrid_engine=None) -> Services:
    settings = settings or make_settings(llm_router_mode=mode)
    router = LLMRouter(primary, fallback, mode, allow_farm_cloud, health_ttl=15.0)
    return build_services(settings, provider=provider, embedder=embedder or FakeEmbedder(), router=router,
                          translator=translator or TranslationService(settings, adapters={}),
                          search=search or FakeSearch(), geo=geo or Geo(mock_client_factory(lambda r: httpx.Response(500))),
                          hybrid_engine=hybrid_engine)


def jpeg_bytes(size=(320, 240), seed=1, noise=True) -> bytes:
    import numpy as np
    from PIL import Image

    rng = np.random.default_rng(seed)
    arr = rng.integers(0, 255, (size[1], size[0], 3), dtype=np.uint8) if noise else np.full((size[1], size[0], 3), 120, np.uint8)
    arr[:, :, 1] = np.clip(arr[:, :, 1] // 2 + 90, 0, 255)
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, "JPEG", quality=90)
    return buf.getvalue()


def stat_ref(values: list[float]) -> dict:
    n = len(values)
    mean = sum(values) / n
    return {"n": n, "mean": mean, "min": min(values), "max": max(values),
            "std": math.sqrt(sum((v - mean) ** 2 for v in values) / n)}
