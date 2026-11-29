"""Notification provider abstraction and database-backed outbox dispatch."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod

from app.infrastructure.database.models import NotificationRecord

log = logging.getLogger(__name__)


class NotificationProvider(ABC):
    @abstractmethod
    def send(self, notification: NotificationRecord) -> None:
        """Deliver a notification record via external/push channel."""


class InAppNotificationProvider(NotificationProvider):
    """Default local prototype provider recording delivery without external push credentials."""

    def send(self, notification: NotificationRecord) -> None:
        log.info(
            "In-app notification recorded: id=%s user=%s farm=%s title=%s",
            notification.id,
            notification.user_id,
            notification.farm_id,
            notification.title,
        )
