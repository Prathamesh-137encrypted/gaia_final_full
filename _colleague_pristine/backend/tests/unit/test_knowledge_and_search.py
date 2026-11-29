"""Unit tests for KnowledgeStore, embedding config enforcement, jobs, and multilingual hybrid search."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
import sqlalchemy as sa

from app.infrastructure.database.models import EmbeddingJob, KnowledgeChunk
from app.infrastructure.database.repositories import FarmRepository, UserRepository
from app.knowledge import (
    ChunkDraft,
    EmbeddingNotConfiguredError,
    HybridSearchService,
    KnowledgeStore,
    UnconfiguredEmbeddingProvider,
    tokenize_multilingual,
)
from app.processing.embedding_jobs import EmbeddingJobProcessor
from tests.conftest import DeterministicTestEmbedder


def test_unconfigured_embedder_leaves_chunks_awaiting_config_and_allows_lexical_search(test_container) -> None:
    unconf = UnconfiguredEmbeddingProvider(test_container.settings)
    assert unconf.is_configured is False
    with pytest.raises(EmbeddingNotConfiguredError):
        unconf.embed_query("cotton blight")

    with test_container.session_factory() as s:
        u = UserRepository(s).create(email="know@farm.local", display_name="Know User")
        f, _ = FarmRepository(s).create_with_owner(owner_user_id=u.id, name="Knowledge Farm")
        store = KnowledgeStore(s, unconf)

        ids = store.upsert_source(
            farm_id=f.id,
            plot_id=None,
            source_type="farm_note",
            source_id="note_1",
            drafts=[
                ChunkDraft(
                    title="Cotton scouting",
                    content="Observed angular leaf spots on cotton leaves after humid morning.",
                )
            ],
        )
        s.commit()
        assert len(ids) == 1
        ch = s.get(KnowledgeChunk, ids[0])
        assert ch.embedding is None
        assert ch.embedding_status == "awaiting_config"
        assert s.scalar(sa.select(sa.func.count()).select_from(EmbeddingJob)) == 1

        # Re-upserting unchanged content preserves existing chunk ID without duplicating jobs
        ids_again = store.upsert_source(
            farm_id=f.id,
            plot_id=None,
            source_type="farm_note",
            source_id="note_1",
            drafts=[
                ChunkDraft(
                    title="Cotton scouting",
                    content="Observed angular leaf spots on cotton leaves after humid morning.",
                )
            ],
        )
        assert ids_again == ids

        # Hybrid search runs lexical-only cleanly with explicit unconfigured warning
        resp = HybridSearchService(s, unconf).search(
            farm_id=f.id,
            query="angular leaf spots",
            language="en",
        )
        assert resp.vector_used is False
        assert resp.lexical_used is True
        assert any("embedding_model_not_configured" in w for w in resp.warnings)
        assert len(resp.results) == 1
        assert resp.results[0].id == ids[0]


def test_configured_embedder_backfill_hybrid_rrf_and_multilingual_tokens(test_container) -> None:
    # Verify Indic scripts (Marathi/Hindi/Tamil/Kannada) tokenize cleanly without ASCII-only stripping
    assert "कापूस" in tokenize_multilingual("कापूस पानांवर ठिपके", language="mr")
    assert "कपास" in tokenize_multilingual("कपास की पत्तियां", language="hi")
    assert "பருத்தி" in tokenize_multilingual("பருத்தி இலை நோய்", language="ta")
    assert "ಹತ್ತಿ" in tokenize_multilingual("ಹತ್ತಿ ಎಲೆ ರೋಗ", language="kn")

    # Configure compatible settings + deterministic test embedder
    cfg = test_container.settings.model_copy(
        update={
            "embedding_provider": "test_deterministic",
            "embedding_model": "test-embed",
            "embedding_version": "1.0",
            "embedding_dimensions": 8,
        }
    )
    embedder = DeterministicTestEmbedder(model="test-embed", version="1.0", dimensions=8)
    ok, reason, _ = embedder.validate_compatibility(cfg)
    assert ok is True and reason is None

    # Dimension mismatch caught explicitly
    bad_embedder = DeterministicTestEmbedder(model="test-embed", version="1.0", dimensions=16)
    ok_bad, reason_bad, _ = bad_embedder.validate_compatibility(cfg)
    assert ok_bad is False and reason_bad == "embedding_model_mismatch"

    with test_container.session_factory() as s:
        u = UserRepository(s).create(email="vec@farm.local", display_name="Vec User")
        f1, _ = FarmRepository(s).create_with_owner(owner_user_id=u.id, name="Farm 1")
        f2, _ = FarmRepository(s).create_with_owner(owner_user_id=u.id, name="Farm 2")

        # First store note unconfigured, then backfill with EmbeddingJobProcessor
        unconf = UnconfiguredEmbeddingProvider(cfg)
        store_unconf = KnowledgeStore(s, unconf)
        now = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
        store_unconf.upsert_source(
            farm_id=f1.id,
            plot_id=None,
            source_type="farm_note",
            source_id="mr_note",
            drafts=[
                ChunkDraft(
                    title="कापूस निरीक्षण",
                    content="कापूस पिकावर पाने पिवळी पडत आहेत",
                    language="mr",
                )
            ],
        )
        # Farm 2 document must never leak into Farm 1 searches
        KnowledgeStore(s, embedder).upsert_source(
            farm_id=f2.id,
            plot_id=None,
            source_type="diagnosis",
            source_id="f2_diag",
            drafts=[
                ChunkDraft(
                    title="Other farm cotton",
                    content="Cotton leaf blight on other farm",
                    time_start=now,
                    time_end=now,
                )
            ],
        )
        s.commit()

    proc = EmbeddingJobProcessor(session_factory=test_container.session_factory, embedder=embedder, settings=cfg)
    job_res = proc.process_batch(batch_size=10)
    assert job_res["embedded"] == 1
    assert job_res["failed"] == 0

    with test_container.session_factory() as s:
        resp = HybridSearchService(s, embedder).search(
            farm_id=f1.id,
            query="कापूस पाने",
            language="mr",
            time_start=now - timedelta(hours=1),
            time_end=now + timedelta(hours=1),
        )
        assert resp.vector_used is True
        assert resp.lexical_capability["stemmer_available"] is False
        assert len(resp.results) == 1
        assert resp.results[0].farm_id == f1.id
        assert resp.results[0].vector_similarity is not None
        assert resp.results[0].lexical_score is not None
