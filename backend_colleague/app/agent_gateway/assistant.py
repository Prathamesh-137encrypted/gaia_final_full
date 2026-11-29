"""Backend Agent A orchestration: RBAC -> session history -> Engine chat -> persistent turns."""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy.orm import Session

from app.agent_gateway.client import AgentGatewayClient
from app.agent_gateway.schemas import (
    AgentAChatRequest,
    AgentAChatResponse,
    AgentAMode,
    ConversationTurn,
    GeoPoint,
    LanguageCode,
    TrustedBackendContext,
)
from app.domain.auth import AuthenticatedUser, AuthorizationService
from app.infrastructure.database.models import AssistantSession
from app.infrastructure.database.repositories import (
    AssistantSessionRepository,
    DeviceRepository,
    FarmRepository,
    PlotRepository,
)


class AssistantOrchestrator:
    """Owns farmer session state cleanly on Backend while keeping Agent A stateless on Engine."""

    def __init__(self, *, session: Session, gateway: AgentGatewayClient) -> None:
        self.s = session
        self.gateway = gateway
        self.authz = AuthorizationService(session)
        self.farms = FarmRepository(session)
        self.plots = PlotRepository(session)
        self.devices = DeviceRepository(session)
        self.assistant_repo = AssistantSessionRepository(session)

    def _build_trusted_context(
        self,
        *,
        user: AuthenticatedUser,
        farm_id: str | None,
        plot_id: str | None,
        device_id: str | None,
    ) -> tuple[TrustedBackendContext, str | None, str | None, str | None]:
        if not farm_id:
            return (
                TrustedBackendContext(
                    user_id=user.user_id,
                    farm_id=None,
                    plot_id=None,
                    device_id=None,
                    farm_authorized=False,
                    registered_farm_location=None,
                ),
                None,
                None,
                None,
            )

        self.authz.require_farm_access(user=user, farm_id=farm_id, min_role="viewer")
        farm = self.farms.get(farm_id)
        if farm is None:
            raise ValueError(f"Farm {farm_id!r} not found.")

        resolved_plot_id: str | None = None
        lat = farm.latitude
        lon = farm.longitude
        if plot_id:
            plot = self.plots.get_for_farm(farm.id, plot_id)
            if plot is None:
                raise ValueError(f"Plot {plot_id!r} does not belong to farm {farm.id}.")
            resolved_plot_id = plot.id
            if plot.latitude is not None and plot.longitude is not None:
                lat, lon = plot.latitude, plot.longitude

        resolved_device_id: str | None = None
        if device_id:
            dev = self.devices.get_for_farm(farm.id, device_id)
            if dev is None:
                raise ValueError(f"Device {device_id!r} does not belong to farm {farm.id}.")
            resolved_device_id = dev.id

        loc = GeoPoint(latitude=lat, longitude=lon) if (lat is not None and lon is not None) else None
        return (
            TrustedBackendContext(
                user_id=user.user_id,
                farm_id=farm.id,
                plot_id=resolved_plot_id,
                device_id=resolved_device_id,
                farm_authorized=True,
                registered_farm_location=loc,
            ),
            farm.id,
            resolved_plot_id,
            resolved_device_id,
        )

    async def chat(
        self,
        *,
        user: AuthenticatedUser,
        message: str,
        mode: AgentAMode = "query_my_farm",
        language: LanguageCode = "en",
        farm_id: str | None = None,
        plot_id: str | None = None,
        device_id: str | None = None,
        session_id: str | None = None,
        allow_web_search: bool | None = None,
        lookback_hours: int = 72,
        crop_hint: str | None = None,
    ) -> tuple[AssistantSession, AgentAChatResponse]:
        # 1. Load or create session scoped strictly to authenticated farmer
        sess_obj: AssistantSession | None = None
        if session_id:
            sess_obj = self.assistant_repo.get_session_for_user(session_id=session_id, user_id=user.user_id)
            if sess_obj is None:
                raise ValueError(f"Assistant session {session_id!r} was not found for current user.")
            effective_farm_id = farm_id if farm_id is not None else sess_obj.farm_id
            effective_plot_id = plot_id if plot_id is not None else sess_obj.plot_id
        else:
            effective_farm_id = farm_id
            effective_plot_id = plot_id

        # 2. Verify farm/plot/device authorization before forwarding scope to Engine
        trusted, resolved_farm, resolved_plot, resolved_dev = self._build_trusted_context(
            user=user,
            farm_id=effective_farm_id,
            plot_id=effective_plot_id,
            device_id=device_id,
        )

        if sess_obj is None:
            sess_obj = self.assistant_repo.create_session(
                user_id=user.user_id,
                farm_id=resolved_farm,
                plot_id=resolved_plot,
                mode=mode,
                language=language,
                title=message.strip()[:80] or "Farm Assistant Chat",
            )

        # 3. Load recent persisted turns (last 10 messages) strictly owned by this session
        prior_msgs = self.assistant_repo.list_messages(session_id=sess_obj.id, limit=10)
        history = [
            ConversationTurn(
                role="user" if m.role == "user" else "assistant",
                content=m.content[:2000],
                timestamp=m.created_at.isoformat() if m.created_at else None,
            )
            for m in prior_msgs
            if m.role in {"user", "assistant"} and m.content.strip()
        ]

        request_id = f"agent_a_{uuid4().hex}"
        payload = AgentAChatRequest(
            request_id=request_id,
            session_id=sess_obj.id,
            mode=mode,
            language=language,
            message=message.strip(),
            trusted_context=trusted,
            conversation_history=history,
            allow_web_search=allow_web_search,
            lookback_hours=lookback_hours,
            crop_hint=crop_hint,
        )

        # Persist user turn cleanly before invoking Engine
        self.assistant_repo.append_message(
            session_obj=sess_obj,
            user_id=user.user_id,
            farm_id=resolved_farm,
            agent_request_id=request_id,
            role="user",
            mode=mode,
            language=language,
            content=message.strip(),
            status="submitted",
        )
        self.s.commit()

        # 4. Call Agentic Engine POST /internal/v1/agent-a/chat and validate response
        agent_resp = await self.gateway.chat_agent_a(payload)

        # 5. Persist assistant response (including documented unavailable states when TextLLM unconfigured)
        self.assistant_repo.append_message(
            session_obj=sess_obj,
            user_id=user.user_id,
            farm_id=resolved_farm,
            agent_request_id=agent_resp.request_id,
            role="assistant",
            mode=agent_resp.mode,
            language=agent_resp.language,
            content=agent_resp.answer,
            status=agent_resp.status,
            text_generation_status=agent_resp.text_generation_status,
            structured_response=agent_resp.model_dump(mode="json"),
            warnings=agent_resp.warnings,
        )
        self.s.commit()
        return sess_obj, agent_resp
