"""Background worker dispatching persisted NotificationRecords."""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from app.infrastructure.database.base import utcnow
from app.infrastructure.database.models import NotificationRecord
from app.infrastructure.messaging import NotificationProvider
from app.workers.base import WorkerTask


class NotificationWorkerTask(WorkerTask):
    name = "notifications"

    def __init__(self, *, session_factory: sessionmaker[Session], provider: NotificationProvider) -> None:
        self.session_factory = session_factory
        self.provider = provider

    def run_once(self) -> dict:
        sent = 0
        failed = 0
        with self.session_factory() as s:
            rows = list(
                s.scalars(
                    sa.select(NotificationRecord)
                    .where(NotificationRecord.status == "pending")
                    .order_by(NotificationRecord.created_at.asc())
                    .limit(50)
                ).all()
            )
            for rec in rows:
                try:
                    self.provider.send(rec)
                    rec.status = "sent"
                    rec.sent_at = utcnow()
                    sent += 1
                except Exception:
                    rec.status = "failed"
                    failed += 1
            s.commit()
        return {"sent": sent, "failed": failed}
