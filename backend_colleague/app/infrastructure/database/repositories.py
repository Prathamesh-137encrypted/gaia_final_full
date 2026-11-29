"""Repository implementations isolating SQL persistence from API handlers and domain services."""

from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.infrastructure.database.base import utcnow
from app.infrastructure.database.models import (
    AgentJob,
    AssistantMessage,
    AssistantSession,
    Device,
    Diagnosis,
    Farm,
    FarmMembership,
    MediaAsset,
    NotificationRecord,
    Plot,
    RoverMission,
    SensorReading,
    SensorWindow,
    User,
)


class UserRepository:
    def __init__(self, session: Session) -> None:
        self.s = session

    def get(self, user_id: str) -> User | None:
        return self.s.get(User, user_id)

    def get_by_email(self, email: str) -> User | None:
        return self.s.scalar(sa.select(User).where(User.email == email.strip().lower()))

    def get_by_subject(self, subject: str) -> User | None:
        return self.s.scalar(sa.select(User).where(User.external_subject == subject))

    def create(
        self,
        *,
        email: str,
        display_name: str,
        preferred_language: str = "en",
        external_subject: str | None = None,
        user_id: str | None = None,
    ) -> User:
        kwargs: dict = {
            "email": email.strip().lower(),
            "display_name": display_name.strip(),
            "preferred_language": preferred_language,
            "external_subject": external_subject,
        }
        if user_id:
            kwargs["id"] = user_id
        user = User(**kwargs)
        self.s.add(user)
        self.s.flush()
        return user


class FarmRepository:
    def __init__(self, session: Session) -> None:
        self.s = session

    def get(self, farm_id: str) -> Farm | None:
        return self.s.get(Farm, farm_id)

    def list_for_user(self, user_id: str) -> list[tuple[Farm, str]]:
        rows = self.s.execute(
            sa.select(Farm, FarmMembership.role)
            .join(FarmMembership, FarmMembership.farm_id == Farm.id)
            .where(FarmMembership.user_id == user_id, FarmMembership.is_active.is_(True))
            .order_by(Farm.created_at.asc())
        ).all()
        return [(row[0], row[1]) for row in rows]

    def get_membership(self, user_id: str, farm_id: str) -> FarmMembership | None:
        return self.s.scalar(
            sa.select(FarmMembership).where(
                FarmMembership.user_id == user_id,
                FarmMembership.farm_id == farm_id,
                FarmMembership.is_active.is_(True),
            )
        )

    def create_with_owner(
        self,
        *,
        owner_user_id: str,
        name: str,
        region: str = "Maharashtra, India",
        latitude: float | None = None,
        longitude: float | None = None,
        timezone: str = "Asia/Kolkata",
        meta: dict | None = None,
        farm_id: str | None = None,
    ) -> tuple[Farm, FarmMembership]:
        farm_kwargs: dict = {
            "name": name.strip(),
            "region": region.strip(),
            "latitude": latitude,
            "longitude": longitude,
            "timezone": timezone,
            "meta": dict(meta or {}),
        }
        if farm_id:
            farm_kwargs["id"] = farm_id
        farm = Farm(**farm_kwargs)
        self.s.add(farm)
        self.s.flush()
        membership = FarmMembership(
            user_id=owner_user_id,
            farm_id=farm.id,
            role="farm_owner",
            is_active=True,
        )
        self.s.add(membership)
        self.s.flush()
        return farm, membership

    def add_membership(self, *, user_id: str, farm_id: str, role: str) -> FarmMembership:
        m = FarmMembership(user_id=user_id, farm_id=farm_id, role=role, is_active=True)
        self.s.add(m)
        self.s.flush()
        return m


class PlotRepository:
    def __init__(self, session: Session) -> None:
        self.s = session

    def get(self, plot_id: str) -> Plot | None:
        return self.s.get(Plot, plot_id)

    def get_for_farm(self, farm_id: str, plot_id: str) -> Plot | None:
        return self.s.scalar(sa.select(Plot).where(Plot.id == plot_id, Plot.farm_id == farm_id))

    def list_for_farm(self, farm_id: str) -> list[Plot]:
        return list(
            self.s.scalars(
                sa.select(Plot).where(Plot.farm_id == farm_id).order_by(Plot.created_at.asc())
            ).all()
        )

    def create(
        self,
        *,
        farm_id: str,
        name: str,
        crop_name: str | None = None,
        area_ha: float | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
        meta: dict | None = None,
        plot_id: str | None = None,
    ) -> Plot:
        kwargs: dict = {
            "farm_id": farm_id,
            "name": name.strip(),
            "crop_name": crop_name.strip() if crop_name else None,
            "area_ha": area_ha,
            "latitude": latitude,
            "longitude": longitude,
            "meta": dict(meta or {}),
        }
        if plot_id:
            kwargs["id"] = plot_id
        plot = Plot(**kwargs)
        self.s.add(plot)
        self.s.flush()
        return plot


class DeviceRepository:
    def __init__(self, session: Session) -> None:
        self.s = session

    def get(self, device_id: str) -> Device | None:
        return self.s.get(Device, device_id)

    def get_by_identifier(self, identifier: str) -> Device | None:
        return self.s.scalar(
            sa.select(Device).where(
                sa.or_(Device.id == identifier, Device.external_device_id == identifier)
            )
        )

    def get_for_farm(self, farm_id: str, device_id: str) -> Device | None:
        return self.s.scalar(
            sa.select(Device).where(
                Device.farm_id == farm_id,
                sa.or_(Device.id == device_id, Device.external_device_id == device_id),
            )
        )

    def list_for_farm(self, farm_id: str) -> list[Device]:
        return list(
            self.s.scalars(
                sa.select(Device).where(Device.farm_id == farm_id).order_by(Device.created_at.asc())
            ).all()
        )

    def get_mission_for_farm(self, farm_id: str, mission_id: str) -> RoverMission | None:
        return self.s.scalar(
            sa.select(RoverMission).where(
                RoverMission.id == mission_id, RoverMission.farm_id == farm_id
            )
        )


class TelemetryQueryRepository:
    def __init__(self, session: Session) -> None:
        self.s = session

    def latest_per_sensor(
        self,
        *,
        farm_id: str,
        plot_id: str | None = None,
        device_id: str | None = None,
    ) -> list[SensorReading]:
        subq = sa.select(
            SensorReading.sensor_name,
            sa.func.max(SensorReading.recorded_at).label("max_ts"),
        ).where(SensorReading.farm_id == farm_id, SensorReading.quality_status == "ok")
        if plot_id is not None:
            subq = subq.where(SensorReading.plot_id == plot_id)
        if device_id is not None:
            subq = subq.where(SensorReading.device_id == device_id)
        subq = subq.group_by(SensorReading.sensor_name).subquery()

        stmt = sa.select(SensorReading).join(
            subq,
            sa.and_(
                SensorReading.sensor_name == subq.c.sensor_name,
                SensorReading.recorded_at == subq.c.max_ts,
            ),
        ).where(SensorReading.farm_id == farm_id, SensorReading.quality_status == "ok")
        if plot_id is not None:
            stmt = stmt.where(SensorReading.plot_id == plot_id)
        if device_id is not None:
            stmt = stmt.where(SensorReading.device_id == device_id)
        return list(self.s.scalars(stmt.order_by(SensorReading.sensor_name.asc())).all())

    def query_raw(
        self,
        *,
        farm_id: str,
        plot_id: str | None = None,
        device_id: str | None = None,
        sensor_name: str | None = None,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[SensorReading], int]:
        conds = [SensorReading.farm_id == farm_id]
        if plot_id is not None:
            conds.append(SensorReading.plot_id == plot_id)
        if device_id is not None:
            conds.append(SensorReading.device_id == device_id)
        if sensor_name is not None:
            conds.append(SensorReading.sensor_name == sensor_name)
        if start_time is not None:
            conds.append(SensorReading.recorded_at >= start_time)
        if end_time is not None:
            conds.append(SensorReading.recorded_at <= end_time)

        total = int(self.s.scalar(sa.select(sa.func.count()).select_from(SensorReading).where(*conds)) or 0)
        rows = list(
            self.s.scalars(
                sa.select(SensorReading)
                .where(*conds)
                .order_by(SensorReading.recorded_at.desc(), SensorReading.id.desc())
                .limit(limit)
                .offset(offset)
            ).all()
        )
        return rows, total

    def query_windows(
        self,
        *,
        farm_id: str,
        plot_id: str | None = None,
        device_id: str | None = None,
        sensor_name: str | None = None,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        limit: int = 200,
        offset: int = 0,
    ) -> tuple[list[SensorWindow], int]:
        conds = [SensorWindow.farm_id == farm_id]
        if plot_id is not None:
            conds.append(SensorWindow.plot_id == plot_id)
        if device_id is not None:
            conds.append(SensorWindow.device_id == device_id)
        if sensor_name is not None:
            conds.append(SensorWindow.sensor_name == sensor_name)
        if start_time is not None:
            conds.append(SensorWindow.window_end > start_time)
        if end_time is not None:
            conds.append(SensorWindow.window_start < end_time)

        total = int(self.s.scalar(sa.select(sa.func.count()).select_from(SensorWindow).where(*conds)) or 0)
        rows = list(
            self.s.scalars(
                sa.select(SensorWindow)
                .where(*conds)
                .order_by(SensorWindow.window_start.desc())
                .limit(limit)
                .offset(offset)
            ).all()
        )
        return rows, total


class MediaRepository:
    def __init__(self, session: Session) -> None:
        self.s = session

    def get(self, media_id: str) -> MediaAsset | None:
        return self.s.get(MediaAsset, media_id)

    def get_for_farm(self, farm_id: str, media_id: str) -> MediaAsset | None:
        return self.s.scalar(
            sa.select(MediaAsset).where(MediaAsset.id == media_id, MediaAsset.farm_id == farm_id)
        )

    def list_for_farm(self, farm_id: str, *, limit: int = 50, offset: int = 0) -> list[MediaAsset]:
        return list(
            self.s.scalars(
                sa.select(MediaAsset)
                .where(MediaAsset.farm_id == farm_id)
                .order_by(MediaAsset.created_at.desc())
                .limit(limit)
                .offset(offset)
            ).all()
        )


class DiagnosisRepository:
    def __init__(self, session: Session) -> None:
        self.s = session

    def get(self, diagnosis_id: str) -> Diagnosis | None:
        return self.s.get(Diagnosis, diagnosis_id)

    def get_for_farm(self, farm_id: str, diagnosis_id: str) -> Diagnosis | None:
        return self.s.scalar(
            sa.select(Diagnosis).where(Diagnosis.id == diagnosis_id, Diagnosis.farm_id == farm_id)
        )

    def get_by_idempotency_key(self, user_id: str, farm_id: str, idempotency_key: str) -> Diagnosis | None:
        return self.s.scalar(
            sa.select(Diagnosis).where(
                Diagnosis.user_id == user_id,
                Diagnosis.farm_id == farm_id,
                Diagnosis.idempotency_key == idempotency_key,
            )
        )

    def list_for_farm(
        self,
        farm_id: str,
        *,
        plot_id: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Diagnosis], int]:
        conds = [Diagnosis.farm_id == farm_id]
        if plot_id is not None:
            conds.append(Diagnosis.plot_id == plot_id)
        total = int(self.s.scalar(sa.select(sa.func.count()).select_from(Diagnosis).where(*conds)) or 0)
        rows = list(
            self.s.scalars(
                sa.select(Diagnosis)
                .where(*conds)
                .order_by(Diagnosis.created_at.desc())
                .limit(limit)
                .offset(offset)
            ).all()
        )
        return rows, total

    def recover_interrupted_jobs(self) -> int:
        res_jobs = self.s.execute(
            sa.update(AgentJob)
            .where(AgentJob.status == "processing")
            .values(
                status="failed",
                last_error="Interrupted by server restart before completion; resubmit safely.",
                updated_at=utcnow(),
            )
        )
        self.s.execute(
            sa.update(Diagnosis)
            .where(Diagnosis.status == "processing")
            .values(
                status="failed",
                stage="failed",
                error_code="interrupted_restart",
                error_message="Diagnosis execution interrupted by server restart.",
                updated_at=utcnow(),
            )
        )
        return int(res_jobs.rowcount or 0)


class NotificationRepository:
    def __init__(self, session: Session) -> None:
        self.s = session

    def enqueue(
        self,
        *,
        user_id: str,
        farm_id: str,
        title: str,
        body: str,
        diagnosis_id: str | None = None,
        channel: str = "in_app",
        meta: dict | None = None,
    ) -> NotificationRecord:
        rec = NotificationRecord(
            user_id=user_id,
            farm_id=farm_id,
            diagnosis_id=diagnosis_id,
            channel=channel,
            title=title[:200],
            body=body,
            status="pending",
            meta=dict(meta or {}),
        )
        self.s.add(rec)
        self.s.flush()
        return rec


class AssistantSessionRepository:
    """Backend-owned Agent A session and message history persistence."""

    def __init__(self, session: Session) -> None:
        self.s = session

    def get_session_for_user(self, *, session_id: str, user_id: str) -> AssistantSession | None:
        return self.s.scalar(
            sa.select(AssistantSession).where(
                AssistantSession.id == session_id,
                AssistantSession.user_id == user_id,
            )
        )

    def list_sessions_for_user(self, *, user_id: str, limit: int = 30) -> list[AssistantSession]:
        return list(
            self.s.scalars(
                sa.select(AssistantSession)
                .where(AssistantSession.user_id == user_id)
                .order_by(AssistantSession.updated_at.desc())
                .limit(limit)
            ).all()
        )

    def create_session(
        self,
        *,
        user_id: str,
        farm_id: str | None,
        plot_id: str | None,
        mode: str,
        language: str,
        title: str,
        session_id: str | None = None,
    ) -> AssistantSession:
        kwargs: dict = {
            "user_id": user_id,
            "farm_id": farm_id,
            "plot_id": plot_id,
            "mode": mode,
            "language": language,
            "title": title[:200],
        }
        if session_id:
            kwargs["id"] = session_id
        sess = AssistantSession(**kwargs)
        self.s.add(sess)
        self.s.flush()
        return sess

    def list_messages(self, *, session_id: str, limit: int = 40) -> list[AssistantMessage]:
        return list(
            self.s.scalars(
                sa.select(AssistantMessage)
                .where(AssistantMessage.session_id == session_id)
                .order_by(AssistantMessage.created_at.asc(), AssistantMessage.id.asc())
                .limit(limit)
            ).all()
        )

    def append_message(
        self,
        *,
        session_obj: AssistantSession,
        user_id: str,
        farm_id: str | None,
        agent_request_id: str,
        role: str,
        mode: str,
        language: str,
        content: str,
        status: str = "completed",
        text_generation_status: str | None = None,
        structured_response: dict | None = None,
        warnings: list[str] | None = None,
    ) -> AssistantMessage:
        msg = AssistantMessage(
            session_id=session_obj.id,
            user_id=user_id,
            farm_id=farm_id,
            agent_request_id=agent_request_id,
            role=role,
            mode=mode,
            language=language,
            content=content,
            status=status,
            text_generation_status=text_generation_status,
            structured_response=structured_response,
            warnings=list(warnings or []),
        )
        self.s.add(msg)
        session_obj.updated_at = utcnow()
        self.s.flush()
        return msg
