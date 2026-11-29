"""Background worker processing queued Backend-to-Agent B diagnosis jobs."""

from __future__ import annotations

import logging
from datetime import timedelta

import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from app.agent_gateway import (
    AgentGatewayClient,
    AgentGatewayError,
    DiagnosisOrchestrator,
    InternalDiagnosisMetadata,
)
from app.config import Settings
from app.infrastructure.database.base import utcnow
from app.infrastructure.database.models import AgentJob, Diagnosis, MediaAsset
from app.infrastructure.storage import MediaStorageProvider
from app.knowledge.embeddings import EmbeddingProvider
from app.workers.base import WorkerTask

log = logging.getLogger(__name__)


class AgentWorkerTask(WorkerTask):
    name = "agent-jobs"

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        storage: MediaStorageProvider,
        gateway: AgentGatewayClient,
        embedder: EmbeddingProvider,
        settings: Settings,
    ) -> None:
        self.session_factory = session_factory
        self.storage = storage
        self.gateway = gateway
        self.embedder = embedder
        self.settings = settings

    def recover_stale(self, stale_after_minutes: int = 10) -> int:
        cutoff = utcnow() - timedelta(minutes=stale_after_minutes)
        with self.session_factory() as s:
            res = s.execute(
                sa.update(AgentJob)
                .where(
                    AgentJob.job_type == "agent_b_diagnose",
                    AgentJob.status == "processing",
                    AgentJob.locked_at < cutoff,
                )
                .values(
                    status="failed",
                    last_error="Stale agent job lock recovered after worker timeout/restart.",
                    locked_by=None,
                    locked_at=None,
                    updated_at=utcnow(),
                )
            )
            s.commit()
            return int(res.rowcount or 0)

    def run_once(self) -> dict:
        self.recover_stale()
        with self.session_factory() as s:
            job = s.scalar(
                sa.select(AgentJob)
                .where(AgentJob.job_type == "agent_b_diagnose", AgentJob.status == "pending")
                .order_by(AgentJob.created_at.asc())
                .limit(1)
            )
            if job is None:
                return {"processed": 0}

            job.status = "processing"
            job.locked_by = "agent-worker"
            job.locked_at = utcnow()
            job.attempts += 1
            diag = s.get(Diagnosis, job.diagnosis_id) if job.diagnosis_id else None
            asset = s.get(MediaAsset, job.media_id) if job.media_id else None
            if diag is None or asset is None:
                job.status = "failed"
                job.last_error = "Diagnosis or media asset missing."
                s.commit()
                return {"processed": 1, "status": "failed"}

            diag.status = "processing"
            diag.stage = "submitted"
            s.commit()

            orch = DiagnosisOrchestrator(
                session=s,
                storage=self.storage,
                gateway=self.gateway,
                embedder=self.embedder,
                settings=self.settings,
            )
            try:
                raw_bytes = self.storage.read_bytes(key=asset.storage_key)
                meta = InternalDiagnosisMetadata.model_validate((job.payload or {}).get("metadata") or {})
                resp = self.gateway.diagnose_sync(
                    image_bytes=raw_bytes,
                    filename=asset.original_filename or f"{asset.id}.jpg",
                    mime_type=asset.mime_type,
                    metadata=meta,
                )
                orch.apply_agent_response(diag=diag, response=resp)
                job.status = "completed"
                job.locked_by = None
                job.locked_at = None
                s.commit()
                return {"processed": 1, "status": resp.status}
            except (AgentGatewayError, Exception) as exc:
                s.rollback()
                diag_db = s.get(Diagnosis, job.diagnosis_id)
                job_db = s.get(AgentJob, job.id)
                if diag_db:
                    orch.mark_failed(diag=diag_db, error=exc)
                if job_db:
                    job_db.status = "failed"
                    job_db.locked_by = None
                    job_db.locked_at = None
                    job_db.last_error = str(exc)[:500]
                s.commit()
                return {"processed": 1, "status": "failed"}
