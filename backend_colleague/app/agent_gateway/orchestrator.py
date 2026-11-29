"""Diagnosis orchestration: RBAC -> media storage -> Agent B execution -> persistence & indexing."""

from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from sqlalchemy.orm import Session

from app.agent_gateway.client import AgentGatewayClient, AgentGatewayError
from app.agent_gateway.schemas import (
    AgentBExecutionResponse,
    GeoPoint,
    InternalDiagnosisMetadata,
    LanguageCode,
    RequestedAction,
    TrustedBackendContext,
)
from app.config import Settings
from app.domain.auth import AuthenticatedUser, AuthorizationService
from app.domain.timeutil import fmt_local, get_tz
from app.infrastructure.database.base import utcnow
from app.infrastructure.database.models import AgentJob, Diagnosis, Farm, MediaAsset, Plot
from app.infrastructure.database.repositories import (
    DeviceRepository,
    DiagnosisRepository,
    FarmRepository,
    MediaRepository,
    NotificationRepository,
    PlotRepository,
)
from app.infrastructure.storage import MediaStorageProvider
from app.ingestion.media import MediaIngestionService, MediaValidationError
from app.knowledge.embeddings import EmbeddingProvider
from app.knowledge.store import ChunkDraft, KnowledgeStore


class DiagnosisOrchestrator:
    """Coordinates authorized Backend diagnosis submission, Engine execution, and history persistence."""

    def __init__(
        self,
        *,
        session: Session,
        storage: MediaStorageProvider,
        gateway: AgentGatewayClient,
        embedder: EmbeddingProvider,
        settings: Settings,
    ) -> None:
        self.s = session
        self.storage = storage
        self.gateway = gateway
        self.embedder = embedder
        self.settings = settings
        self.authz = AuthorizationService(session)
        self.farms = FarmRepository(session)
        self.plots = PlotRepository(session)
        self.devices = DeviceRepository(session)
        self.media_repo = MediaRepository(session)
        self.diag_repo = DiagnosisRepository(session)
        self.notif_repo = NotificationRepository(session)

    def _build_trusted_context(
        self,
        *,
        user: AuthenticatedUser,
        farm: Farm,
        plot: Plot | None,
        device_id: str | None,
    ) -> TrustedBackendContext:
        lat = plot.latitude if (plot and plot.latitude is not None) else farm.latitude
        lon = plot.longitude if (plot and plot.longitude is not None) else farm.longitude
        loc = GeoPoint(latitude=lat, longitude=lon) if (lat is not None and lon is not None) else None
        return TrustedBackendContext(
            user_id=user.user_id,
            farm_id=farm.id,
            plot_id=plot.id if plot else None,
            device_id=device_id,
            farm_authorized=True,
            registered_farm_location=loc,
        )

    def _resolve_scope(
        self,
        *,
        user: AuthenticatedUser,
        farm_id: str,
        plot_id: str | None,
        device_id: str | None,
    ) -> tuple[Farm, Plot | None, str | None]:
        self.authz.require_farm_access(user=user, farm_id=farm_id, min_role="operator")
        farm = self.farms.get(farm_id)
        if farm is None:
            raise ValueError(f"Farm {farm_id!r} not found.")
        plot: Plot | None = None
        if plot_id is not None:
            plot = self.plots.get_for_farm(farm.id, plot_id)
            if plot is None:
                raise ValueError(f"Plot {plot_id!r} does not belong to farm {farm.id}.")
        resolved_device_id: str | None = None
        if device_id is not None:
            dev = self.devices.get_for_farm(farm.id, device_id)
            if dev is None:
                raise ValueError(f"Device {device_id!r} does not belong to farm {farm.id}.")
            resolved_device_id = dev.id
        return farm, plot, resolved_device_id

    def prepare_diagnosis(
        self,
        *,
        user: AuthenticatedUser,
        farm_id: str,
        image_bytes: bytes | None = None,
        filename: str = "upload.jpg",
        media_id: str | None = None,
        plot_id: str | None = None,
        device_id: str | None = None,
        session_id: str | None = None,
        crop_name: str | None = None,
        language: LanguageCode = "en",
        user_question: str | None = None,
        requested_actions: list[RequestedAction] | None = None,
        mobile_location: GeoPoint | None = None,
        allow_external_vision: bool = True,
        idempotency_key: str | None = None,
    ) -> tuple[Diagnosis, MediaAsset, InternalDiagnosisMetadata, bool]:
        """Validate RBAC + store image + create Diagnosis row; returns ``(diag, media, metadata, is_duplicate)``."""
        farm, plot, resolved_device_id = self._resolve_scope(
            user=user,
            farm_id=farm_id,
            plot_id=plot_id,
            device_id=device_id,
        )

        if idempotency_key:
            existing = self.diag_repo.get_by_idempotency_key(user.user_id, farm.id, idempotency_key)
            if existing is not None:
                asset = self.media_repo.get(existing.media_id)
                assert asset is not None
                dummy_meta = InternalDiagnosisMetadata(
                    request_id=existing.agent_request_id,
                    session_id=existing.session_id,
                    trusted_context=self._build_trusted_context(
                        user=user, farm=farm, plot=plot, device_id=existing.device_id
                    ),
                    crop_name=existing.crop_hint,
                    language=language,
                    user_question=existing.user_question,
                    requested_actions=requested_actions or ["diagnosis"],
                    mobile_location=mobile_location,
                    allow_external_vision=allow_external_vision,
                )
                return existing, asset, dummy_meta, True

        if media_id is not None:
            asset = self.media_repo.get_for_farm(farm.id, media_id)
            if asset is None or asset.media_type != "image":
                raise MediaValidationError(f"Image media_id {media_id!r} not found in farm {farm.id}.", status_code=404)
        elif image_bytes is not None:
            media_svc = MediaIngestionService(
                session=self.s,
                storage=self.storage,
                settings=self.settings,
            )
            asset = media_svc.ingest_upload(
                farm_id=farm.id,
                data=image_bytes,
                original_filename=filename,
                plot_id=plot.id if plot else None,
                device_id=resolved_device_id,
                uploaded_by_user_id=user.user_id,
            )
        else:
            raise MediaValidationError("Provide either an image upload or an existing image media_id.", status_code=400)

        request_id = f"diag_{uuid4().hex}"
        eff_crop = crop_name or (plot.crop_name if plot else None)
        diag = Diagnosis(
            user_id=user.user_id,
            farm_id=farm.id,
            plot_id=plot.id if plot else None,
            session_id=session_id,
            device_id=resolved_device_id,
            media_id=asset.id,
            agent_request_id=request_id,
            idempotency_key=idempotency_key,
            language=language,
            crop_hint=eff_crop,
            user_question=user_question,
            status="processing",
            stage="submitted",
        )
        self.s.add(diag)
        self.s.flush()

        trusted = self._build_trusted_context(
            user=user,
            farm=farm,
            plot=plot,
            device_id=resolved_device_id,
        )
        meta = InternalDiagnosisMetadata(
            request_id=request_id,
            session_id=session_id,
            trusted_context=trusted,
            crop_name=eff_crop,
            language=language,
            user_question=user_question,
            requested_actions=requested_actions or ["diagnosis", "farm_context"],
            mobile_location=mobile_location,
            allow_external_vision=allow_external_vision,
        )
        return diag, asset, meta, False

    def enqueue_async_job(
        self,
        *,
        diag: Diagnosis,
        metadata: InternalDiagnosisMetadata,
    ) -> AgentJob:
        diag.status = "queued"
        diag.stage = "queued"
        job = AgentJob(
            diagnosis_id=diag.id,
            media_id=diag.media_id,
            farm_id=diag.farm_id,
            user_id=diag.user_id,
            job_type="agent_b_diagnose",
            status="pending",
            payload={"metadata": metadata.model_dump(mode="json")},
        )
        self.s.add(job)
        self.s.flush()
        return job

    def apply_agent_response(
        self,
        *,
        diag: Diagnosis,
        response: AgentBExecutionResponse,
    ) -> Diagnosis:
        diag.status = response.status
        diag.stage = response.stage
        diag.hybrid_mode = response.hybrid_mode
        diag.classifier_available = response.classifier_available
        diag.canonical_diagnosis = response.canonical_diagnosis.model_dump(mode="json")
        diag.overview = response.overview.model_dump(mode="json")
        diag.detailed_response = response.model_dump(mode="json")
        diag.error_code = None
        diag.error_message = None

        farm = self.farms.get(diag.farm_id)
        tz = get_tz(farm.timezone if farm else self.settings.default_timezone)
        chunk_ids = self._index_diagnosis_knowledge(diag=diag, response=response, tz=tz)
        diag.knowledge_chunk_ids = chunk_ids

        self.notif_repo.enqueue(
            user_id=diag.user_id,
            farm_id=diag.farm_id,
            diagnosis_id=diag.id,
            title=f"Diagnosis {response.status}: {response.overview.plant}",
            body=response.overview.summary or response.overview.condition,
            meta={"status": response.status, "language": response.language},
        )
        self.s.flush()
        return diag

    def mark_failed(
        self,
        *,
        diag: Diagnosis,
        error: AgentGatewayError | Exception,
    ) -> Diagnosis:
        diag.status = "failed"
        diag.stage = "failed"
        diag.error_code = getattr(error, "code", type(error).__name__)
        diag.error_message = str(error)[:1000]
        self.s.flush()
        return diag

    def _index_diagnosis_knowledge(
        self,
        *,
        diag: Diagnosis,
        response: AgentBExecutionResponse,
        tz,
    ) -> list[str]:
        canon = response.canonical_diagnosis
        if not canon.is_plant:
            return []
        store = KnowledgeStore(self.s, self.embedder)
        when_dt: datetime = diag.created_at or utcnow()
        when_str = fmt_local(when_dt, tz, "%a %d %b %Y %H:%M")

        lines = [
            f"On {when_str} (farm time) GAIA diagnosed a {canon.plant} sample.",
            f"Health status: {canon.health_status}. Condition: {canon.condition}.",
        ]
        if canon.possible_diagnosis:
            lines.append(f"Possible diagnosis: {canon.possible_diagnosis}.")
        if canon.visible_evidence:
            lines.append("Visible evidence: " + "; ".join(canon.visible_evidence) + ".")
        if canon.differential:
            lines.append("Differential possibilities: " + "; ".join(canon.differential) + ".")

        diag_draft = ChunkDraft(
            title=f"Crop diagnosis · {canon.plant} · {canon.condition}",
            content="\n".join(lines),
            time_start=when_dt,
            time_end=when_dt,
            language=response.language,
            meta={
                "diagnosis_id": diag.id,
                "farm_id": diag.farm_id,
                "plot_id": diag.plot_id,
                "plant": canon.plant,
                "health_status": canon.health_status,
                "condition": canon.condition,
                "confidence": canon.confidence,
                "hybrid_mode": response.hybrid_mode,
            },
        )
        ids = store.upsert_source(
            farm_id=diag.farm_id,
            plot_id=diag.plot_id,
            source_type="diagnosis",
            source_id=diag.id,
            drafts=[diag_draft],
        )

        # Optionally store verified treatment/research summary as agent_finding
        if response.treatment_verification or response.remedy_research:
            finding_parts = [f"Agronomic guidance for {canon.plant} ({canon.condition}) on {when_str}:"]
            if response.overview.treatment_highlights:
                finding_parts.extend(f"- {item}" for item in response.overview.treatment_highlights)
            if response.sources:
                finding_parts.append(
                    "Sources: " + "; ".join(f"{s.title} ({s.url or s.source_type})" for s in response.sources[:5])
                )
            finding_draft = ChunkDraft(
                title=f"Agent guidance · {canon.plant} · {canon.condition}",
                content="\n".join(finding_parts),
                time_start=when_dt,
                time_end=when_dt,
                language=response.language,
                meta={"diagnosis_id": diag.id, "farm_id": diag.farm_id, "plot_id": diag.plot_id},
            )
            ids += store.upsert_source(
                farm_id=diag.farm_id,
                plot_id=diag.plot_id,
                source_type="agent_finding",
                source_id=diag.id,
                drafts=[finding_draft],
            )

        return ids
