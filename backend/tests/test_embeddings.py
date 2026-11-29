import json
import math
from datetime import timedelta

import httpx
import pytest
import sqlalchemy as sa

from app.config import Settings
from app.db.models import KnowledgeChunk
from app.knowledge.embeddings import (
    EmbeddingError, FakeEmbedder, LlamaCppEmbedder, NotConfigured, get_embedder, reset_embedder,
)
from app.knowledge.store import MAX_ATTEMPTS, embed_pending, requeue_failed, upsert_chunk
from app.core.timeutil import utcnow

from .helpers import BASE, register

SERVICE = {"Authorization": "Bearer test-service-key"}


def settings(**kw) -> Settings:
    base = dict(gaia_env="test", embedding_provider="llamacpp", embedding_base_url="http://emb/v1",
                embedding_model="gemma-test", embedding_dim=768)
    base.update(kw)
    return Settings(**base)


def norm(v):
    return math.sqrt(sum(x * x for x in v))


# ---- providers ---------------------------------------------------------------------

def test_fake_embedder_is_deterministic_normalized_768d():
    f = FakeEmbedder(settings(embedding_provider="fake"))
    a, b = f.embed(["soil moisture low"], "query")[0], f.embed(["soil moisture low"], "document")[0]
    assert a == b and len(a) == 768 and norm(a) == pytest.approx(1.0)
    near = f.embed(["soil moisture is low today"], "query")[0]
    far = f.embed(["gas leak near the biogas unit"], "query")[0]
    cos = lambda x, y: sum(p * q for p, q in zip(x, y))
    assert cos(a, near) > cos(a, far)


def test_fake_embedder_refused_in_prod():
    with pytest.raises(NotConfigured):
        FakeEmbedder(settings(gaia_env="prod", embedding_provider="fake"))
    reset_embedder()
    assert get_embedder(settings(gaia_env="prod", embedding_provider="fake")) is None


def test_llamacpp_provider_prefixes_normalizes_and_orders():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read())
        seen["url"], seen["body"] = str(request.url), body
        vecs = [[3.0, 4.0] + [0.0] * 766, [0.0, 0.0, 2.0] + [0.0] * 765][: len(body["input"])]
        data = [{"index": i, "embedding": v} for i, v in enumerate(vecs)][::-1]  # out of order on purpose
        return httpx.Response(200, json={"data": data})

    s = settings(embedding_doc_prefix="DOC: ", embedding_query_prefix="Q: ")
    emb = LlamaCppEmbedder(s, httpx.Client(transport=httpx.MockTransport(handler)))
    out = emb.embed(["alpha", "beta"], "document")
    assert seen["url"] == "http://emb/v1/embeddings"
    assert seen["body"] == {"model": "gemma-test", "input": ["DOC: alpha", "DOC: beta"]}
    assert out[0][:2] == pytest.approx([0.6, 0.8]) and out[1][2] == pytest.approx(1.0)
    emb.embed(["gamma"], "query")
    assert seen["body"]["input"] == ["Q: gamma"]


def test_llamacpp_dimension_mismatch_and_server_errors():
    def short(request):
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [1.0, 2.0]}]})

    emb = LlamaCppEmbedder(settings(), httpx.Client(transport=httpx.MockTransport(short)))
    with pytest.raises(EmbeddingError, match="dimension"):
        emb.embed(["x"], "query")

    def boom(request):
        return httpx.Response(500, json={})

    emb = LlamaCppEmbedder(settings(), httpx.Client(transport=httpx.MockTransport(boom)))
    with pytest.raises(EmbeddingError):
        emb.embed(["x"], "query")

    def down(request):
        raise httpx.ConnectError("refused", request=request)

    emb = LlamaCppEmbedder(settings(), httpx.Client(transport=httpx.MockTransport(down)))
    h = emb.health()
    assert h == {"configured": True, "available": False, "model": "gemma-test", "dim": 768}


def test_not_configured_without_base_url():
    reset_embedder()
    assert get_embedder(settings(embedding_base_url=None)) is None


# ---- upsert + worker ----------------------------------------------------------------

class Flaky:
    model, dim = "flaky", 768

    def __init__(self, fail=True):
        self.fail, self.calls = fail, 0

    def embed(self, texts, kind):
        self.calls += 1
        if self.fail:
            raise EmbeddingError("down")
        return [[1.0] + [0.0] * 767 for _ in texts]


def make_chunk(db, farm_id, text="hello", sid="note:1"):
    return upsert_chunk(db, farm_id=farm_id, source_type="farm_note", source_id=sid, title="t", content=text)


def farm_id(client, db):
    reg = register(client, phone="9400000001", username="emb1")
    return db.scalar(sa.text("SELECT id FROM farms"))


def test_upsert_is_idempotent_and_resets_on_change(client, db):
    fid = farm_id(client, db)
    ch = make_chunk(db, fid)
    assert ch.embed_status == "pending"
    assert embed_pending(db, Flaky(fail=False)) == 1
    db.commit()
    assert db.get(KnowledgeChunk, ch.id).embed_status == "done"
    again = make_chunk(db, fid)  # same content: untouched, NOT re-embedded
    assert again.id == ch.id and again.embed_status == "done" and again.embedding is not None
    prov = Flaky(fail=False)
    assert embed_pending(db, prov) == 0 and prov.calls == 0
    changed = make_chunk(db, fid, text="hello world")
    assert changed.embed_status == "pending" and changed.embedding is None and changed.embed_model == ""
    assert db.scalar(sa.select(sa.func.count()).select_from(KnowledgeChunk)) == 1


def test_worker_backoff_then_failed_then_requeue(client, db):
    fid = farm_id(client, db)
    ch = make_chunk(db, fid)
    db.commit()
    prov = Flaky(fail=True)
    now = utcnow()
    assert embed_pending(db, prov, now) == 0
    db.refresh(ch)
    assert ch.embed_status == "pending" and ch.meta["_embed_attempts"] == 1 and "_embed_retry_at" in ch.meta
    assert embed_pending(db, prov, now) == 0 and prov.calls == 1  # backoff: not retried before its time
    t = now
    for _ in range(MAX_ATTEMPTS):
        t += timedelta(hours=2)
        embed_pending(db, prov, t)
    db.refresh(ch)
    assert ch.embed_status == "failed"
    assert requeue_failed(db) == 1
    db.refresh(ch)
    assert ch.embed_status == "pending" and "_embed_attempts" not in ch.meta
    ok = Flaky(fail=False)
    assert embed_pending(db, ok, t + timedelta(hours=3)) == 1
    db.refresh(ch)
    assert ch.embed_status == "done" and ch.embed_model == "flaky"


def test_no_provider_means_nothing_embedded(client, db):
    fid = farm_id(client, db)
    make_chunk(db, fid)
    assert embed_pending(db, None) == 0


# ---- internal endpoints --------------------------------------------------------------

def test_embed_endpoint_requires_service_key(client):
    body = {"texts": ["hello"], "kind": "query"}
    assert client.post("/internal/v1/embed", json=body).status_code == 401
    assert client.post("/internal/v1/embed", json=body, headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/internal/v1/embed/health").status_code == 401


def test_embed_endpoint_returns_normalized_768d(client):
    r = client.post("/internal/v1/embed", json={"texts": ["soil moisture", "gas"], "kind": "document"}, headers=SERVICE)
    assert r.status_code == 200
    body = r.json()
    assert body["model"] == "fake-hash-768" and body["dim"] == 768 and len(body["embeddings"]) == 2
    assert all(len(v) == 768 and norm(v) == pytest.approx(1.0) for v in body["embeddings"])
    h = client.get("/internal/v1/embed/health", headers=SERVICE).json()
    assert h == {"configured": True, "available": True, "model": "fake-hash-768", "dim": 768}


def test_embed_endpoint_validation(client):
    assert client.post("/internal/v1/embed", json={"texts": [], "kind": "query"}, headers=SERVICE).status_code == 422
    assert client.post("/internal/v1/embed", json={"texts": ["x"] * 65, "kind": "query"}, headers=SERVICE).status_code == 422
    assert client.post("/internal/v1/embed", json={"texts": ["x"], "kind": "weird"}, headers=SERVICE).status_code == 422
    assert client.post("/internal/v1/embed", json={"texts": ["x" * 8001], "kind": "query"}, headers=SERVICE).status_code == 413


def test_embed_endpoint_not_configured_and_provider_failure(client, monkeypatch):
    import app.api.system as system
    monkeypatch.setattr(system, "get_embedder", lambda: None)
    r = client.post("/internal/v1/embed", json={"texts": ["x"], "kind": "query"}, headers=SERVICE)
    assert r.status_code == 503 and r.json()["detail"] == "embedding_model_not_configured"
    assert client.get("/internal/v1/embed/health", headers=SERVICE).json()["configured"] is False

    class Broken:
        model, dim = "b", 768

        def embed(self, texts, kind):
            raise EmbeddingError("server down")

        def health(self):
            return {"configured": True, "available": False, "model": "b", "dim": 768}

    monkeypatch.setattr(system, "get_embedder", lambda: Broken())
    r = client.post("/internal/v1/embed", json={"texts": ["x"], "kind": "query"}, headers=SERVICE)
    assert r.status_code == 502
