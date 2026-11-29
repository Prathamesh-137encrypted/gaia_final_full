"""Unit tests for background workers, stale lock recovery, Layer-3 digest interpretation, and DB verify script."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from app.infrastructure.database.base import utcnow
from app.infrastructure.database.models import (
    AgentJob,
    Device,
    EmbeddingJob,
    KnowledgeChunk,
    NotificationRecord,
)
from app.infrastructure.database.repositories import FarmRepository, UserRepository
from app.infrastructure.providers.llm import ChatTurn, TextGenerationProvider
from app.knowledge import ChunkDraft
from app.processing.document_generation import build_llm_digest
from app.processing.embedding_jobs import EmbeddingJobProcessor
from app.workers import AgentWorkerTask, NotificationWorkerTask
from tests.conftest import DeterministicTestEmbedder


class _MockDigestLLM(TextGenerationProvider):
    model_id = "mock-llm-v1"
    available = True

    def complete(self, *, system: str, turns: list[ChatTurn], temperature: float = 0.2, max_tokens: int = 500) -> str:
        return "Warm humid conditions indicate higher fungal pressure; inspect cotton leaves."


def test_layer3_llm_digest_marked_as_interpretation() -> None:
    now = datetime(2026, 11, 28, 18, 0, tzinfo=timezone.utc)
    daily = ChunkDraft(
        title="Daily sensor summary",
        content="Relative humidity averaged 86%.",
        time_start=now - timedelta(hours=12),
        time_end=now,
    )
    digest = build_llm_digest(
        llm=_MockDigestLLM(),
        daily=daily,
        farm_id="farm_1",
        plot_id="plot_1",
        device_id="dev_1",
        device_label="rover_001",
        day=date(2026, 11, 28),
    )
    assert "not measurements" in digest.content.lower()
    assert digest.meta["is_interpretation"] is True
    assert digest.meta["is_measurement"] is False
    assert digest.meta["rollup_hash"] == daily.content_hash


def test_worker_stale_lock_recovery_and_notifications(test_container) -> None:
    stale_time = utcnow() - timedelta(minutes=30)
    with test_container.session_factory() as s:
        u = UserRepository(s).create(email="worker@farm.local", display_name="Worker User")
        f, _ = FarmRepository(s).create_with_owner(owner_user_id=u.id, name="Worker Farm")
        dev = Device(
            farm_id=f.id,
            external_device_id="rover_w",
            device_type="rover",
            name="Rover W",
        )
        s.add(dev)
        s.flush()

        # Stale agent job lock
        aj = AgentJob(
            farm_id=f.id,
            user_id=u.id,
            job_type="agent_b_diagnose",
            status="processing",
            locked_by="crashed-worker",
            locked_at=stale_time,
        )
        s.add(aj)

        # Stale embedding job lock
        ch = KnowledgeChunk(
            farm_id=f.id,
            source_type="farm_note",
            source_id="n1",
            chunk_index=0,
            title="Note",
            content="Test note",
            embedding_status="pending",
            content_hash="abc",
        )
        s.add(ch)
        s.flush()
        ej = EmbeddingJob(
            farm_id=f.id,
            chunk_id=ch.id,
            status="processing",
            locked_by="crashed-worker",
            locked_at=stale_time,
        )
        s.add(ej)

        # Pending notification
        s.add(
            NotificationRecord(
                user_id=u.id,
                farm_id=f.id,
                title="Alert",
                body="Diagnosis finished",
                status="pending",
            )
        )
        s.commit()
        aj_id, ej_id = aj.id, ej.id

    agent_worker = AgentWorkerTask(
        session_factory=test_container.session_factory,
        storage=test_container.storage,
        gateway=test_container.agent_gateway,
        embedder=test_container.embedder,
        settings=test_container.settings,
    )
    assert agent_worker.recover_stale(stale_after_minutes=10) == 1

    emb_proc = EmbeddingJobProcessor(
        session_factory=test_container.session_factory,
        embedder=DeterministicTestEmbedder(),
        settings=test_container.settings,
    )
    assert emb_proc.recover_stale_locks(stale_after_minutes=10) == 1

    notif_worker = NotificationWorkerTask(
        session_factory=test_container.session_factory,
        provider=test_container.notification_provider,
    )
    assert notif_worker.run_once()["sent"] == 1

    with test_container.session_factory() as s:
        assert s.get(AgentJob, aj_id).status == "failed"
        assert s.get(EmbeddingJob, ej_id).status == "pending"


def test_seed_dev_data_materializes_windows_coverage_notes_and_verify_tables(test_settings) -> None:
    import sqlalchemy as sa

    from app.infrastructure.database.models import (
        KnowledgeChunk,
        SensorCoverageRecord,
        SensorReading,
        SensorWindow,
    )
    from app.infrastructure.database.session import create_db_engine, make_session_factory
    from scripts.seed_dev_data import seed_development_data
    from scripts.verify_database import REQUIRED_TABLES

    engine = create_db_engine(test_settings)
    try:
        res = seed_development_data(test_settings, engine=engine)
        assert res["farm_id"] == "farm_demo_1"
        assert res["plot_id"] == "plot_north_1"
        assert res["external_device_id"] == "rover_001"
        assert res["issued_token"]

        insp = sa.inspect(engine)
        tables = set(insp.get_table_names())
        assert [t for t in REQUIRED_TABLES if t not in tables] == []
        assert "assistant_sessions" in tables
        assert "assistant_messages" in tables

        with make_session_factory(engine)() as s:
            readings_count = s.scalar(sa.select(sa.func.count()).select_from(SensorReading))
            windows = list(s.scalars(sa.select(SensorWindow)).all())
            cov_rows = list(s.scalars(sa.select(SensorCoverageRecord)).all())
            chunks = list(s.scalars(sa.select(KnowledgeChunk)).all())
            assert readings_count and readings_count >= 5
            assert any(w.sensor_name == "soil_moisture" and w.count >= 1 for w in windows)
            assert any(
                w.sensor_name == "soil_moisture"
                and (w.coverage_metadata or {}).get("collection_disabled_minutes", 0) > 0
                for w in windows
            )
            assert any(c.sensor_name == "soil_moisture" for c in cov_rows)
            assert any("[DEV SYNTHETIC FIXTURE]" in c.title for c in chunks)
            assert any(c.source_type == "sensor_window" for c in chunks)

        # Idempotent second run must not rotate credentials or fail
        res2 = seed_development_data(test_settings, engine=engine)
        assert res2["issued_token"] is None
    finally:
        engine.dispose()
