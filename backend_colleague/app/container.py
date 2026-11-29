"""Application dependency injection container and background worker orchestration."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from app.agent_gateway import AgentGatewayClient
from app.config import Settings, get_settings
from app.domain.auth import CompositeUserAuthProvider, UserAuthProvider
from app.infrastructure.database.repositories import DiagnosisRepository
from app.infrastructure.database.session import (
    create_db_engine,
    create_test_schema,
    make_session_factory,
)
from app.infrastructure.messaging import InAppNotificationProvider, NotificationProvider
from app.infrastructure.providers import TextGenerationProvider, build_text_provider
from app.infrastructure.storage import LocalPrivateMediaStorage, MediaStorageProvider
from app.ingestion.device_auth import DeviceAuthenticator
from app.knowledge.embeddings import EmbeddingProvider, build_embedding_provider
from app.processing.aggregation import AggregationService
from app.processing.embedding_jobs import EmbeddingJobProcessor
from app.workers import (
    AgentWorkerTask,
    AggregationWorkerTask,
    EmbeddingWorkerTask,
    MediaWorkerTask,
    NotificationWorkerTask,
    PeriodicWorker,
)

log = logging.getLogger(__name__)


@dataclass
class Container:
    """Wires infrastructure providers, domain services, and bounded background workers."""

    settings: Settings
    engine: sa.Engine
    session_factory: sessionmaker[Session]
    storage: MediaStorageProvider
    embedder: EmbeddingProvider
    llm: TextGenerationProvider
    user_auth: UserAuthProvider
    device_auth: DeviceAuthenticator
    agent_gateway: AgentGatewayClient
    notification_provider: NotificationProvider
    aggregation: AggregationService
    embedding_jobs: EmbeddingJobProcessor
    _workers: list[PeriodicWorker] = field(default_factory=list, repr=False)

    @classmethod
    def build(
        cls,
        settings: Settings | None = None,
        *,
        engine: sa.Engine | None = None,
        storage: MediaStorageProvider | None = None,
        embedder: EmbeddingProvider | None = None,
        llm: TextGenerationProvider | None = None,
        agent_gateway: AgentGatewayClient | None = None,
        notification_provider: NotificationProvider | None = None,
    ) -> Container:
        cfg = settings or get_settings()
        db_engine = engine or create_db_engine(cfg)
        if db_engine.dialect.name == "sqlite":
            # Only ephemeral SQLite tests auto-create metadata; PostgreSQL is owned by Alembic.
            create_test_schema(db_engine)
        session_factory = make_session_factory(db_engine)

        media_storage = storage or LocalPrivateMediaStorage(cfg.media_storage_path)
        resolved_embedder = embedder or build_embedding_provider(cfg)
        resolved_llm = llm or build_text_provider(cfg)
        gateway = agent_gateway or AgentGatewayClient(cfg)
        notif_prov = notification_provider or InAppNotificationProvider()

        aggregation = AggregationService(
            session_factory=session_factory,
            embedder=resolved_embedder,
            llm=resolved_llm,
            settings=cfg,
        )
        embedding_jobs = EmbeddingJobProcessor(
            session_factory=session_factory,
            embedder=resolved_embedder,
            settings=cfg,
        )

        return cls(
            settings=cfg,
            engine=db_engine,
            session_factory=session_factory,
            storage=media_storage,
            embedder=resolved_embedder,
            llm=resolved_llm,
            user_auth=CompositeUserAuthProvider(cfg),
            device_auth=DeviceAuthenticator(cfg),
            agent_gateway=gateway,
            notification_provider=notif_prov,
            aggregation=aggregation,
            embedding_jobs=embedding_jobs,
        )

    def start_background(self) -> None:
        """Recover interrupted jobs and start bounded workers when scheduler is enabled."""
        with self.session_factory() as s:
            recovered_diag = DiagnosisRepository(s).recover_interrupted_jobs()
            s.commit()
        recovered_emb = self.embedding_jobs.recover_stale_locks()
        if recovered_diag or recovered_emb:
            log.warning(
                "Recovered interrupted jobs on startup: diagnosis=%d embedding=%d",
                recovered_diag,
                recovered_emb,
            )

        if not self.settings.scheduler_enabled or self._workers:
            return

        agent_task = AgentWorkerTask(
            session_factory=self.session_factory,
            storage=self.storage,
            gateway=self.agent_gateway,
            embedder=self.embedder,
            settings=self.settings,
        )
        media_task = MediaWorkerTask(session_factory=self.session_factory, storage=self.storage)
        notif_task = NotificationWorkerTask(
            session_factory=self.session_factory, provider=self.notification_provider
        )
        self._workers = [
            PeriodicWorker(
                AggregationWorkerTask(self.aggregation),
                interval_seconds=self.settings.aggregation_sync_seconds,
            ),
            PeriodicWorker(
                EmbeddingWorkerTask(self.embedding_jobs),
                interval_seconds=self.settings.aggregation_sync_seconds,
            ),
            PeriodicWorker(agent_task, interval_seconds=5),
            PeriodicWorker(media_task, interval_seconds=10),
            PeriodicWorker(notif_task, interval_seconds=10),
        ]
        for w in self._workers:
            w.start()

    def stop_background(self) -> None:
        for w in self._workers:
            w.stop()
        self._workers.clear()
