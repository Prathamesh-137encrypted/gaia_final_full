"""Background worker for long-running uploaded video metadata inspection."""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from app.infrastructure.database.base import utcnow
from app.infrastructure.database.models import AgentJob, MediaAsset
from app.infrastructure.storage import MediaStorageProvider
from app.workers.base import WorkerTask


class MediaWorkerTask(WorkerTask):
    name = "media"

    def __init__(self, *, session_factory: sessionmaker[Session], storage: MediaStorageProvider) -> None:
        self.session_factory = session_factory
        self.storage = storage

    def run_once(self) -> dict:
        with self.session_factory() as s:
            job = s.scalar(
                sa.select(AgentJob)
                .where(AgentJob.job_type == "media_video_process", AgentJob.status == "pending")
                .order_by(AgentJob.created_at.asc())
                .limit(1)
            )
            if job is None:
                return {"processed": 0}
            job.status = "processing"
            job.locked_by = "media-worker"
            job.locked_at = utcnow()
            job.attempts += 1
            s.commit()

            asset = s.get(MediaAsset, job.media_id) if job.media_id else None
            if asset is None:
                job.status = "failed"
                job.last_error = "Media asset not found."
                s.commit()
                return {"processed": 1, "status": "failed"}

            try:
                data = self.storage.read_bytes(key=asset.storage_key)
                asset.processing_status = "completed"
                asset.meta = {**dict(asset.meta or {}), "verified_bytes": len(data)}
                job.status = "completed"
                job.locked_by = None
                job.locked_at = None
                s.commit()
                return {"processed": 1, "status": "completed"}
            except Exception as exc:
                asset.processing_status = "failed"
                job.status = "failed"
                job.last_error = str(exc)[:500]
                s.commit()
                return {"processed": 1, "status": "failed"}
