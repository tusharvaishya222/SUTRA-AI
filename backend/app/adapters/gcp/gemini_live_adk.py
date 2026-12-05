"""Google ADK + Gemini Live bidirectional streaming voice adapter."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Any

from google.adk.agents.live_request_queue import LiveRequestQueue
from google.adk.agents.run_config import RunConfig
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService

from app.adapters.mock.voice_mock import MockLiveVoiceProvider
from app.agent.decision_agent import create_sutra_adk_agent
from app.agent.tools import SutraToolkit
from app.core.auth import UserContext
from app.ports.voice import VoiceTurnOutput

if TYPE_CHECKING:
    from app.core.container import SutraContainer


class GeminiLiveADKProvider:
    """Bridges Google ADK Runner.run_live() & Gemini Live API to Sutra's 8-tool pipeline."""

    def __init__(self, container: SutraContainer) -> None:
        self.container = container
        self._session_service = InMemorySessionService()
        self._fallback = MockLiveVoiceProvider(container)

    def build_runner(self, *, user_ctx: UserContext, session_id: str) -> Runner:
        toolkit = SutraToolkit(
            container=self.container,
            user_ctx=user_ctx,
            session_id=session_id,
        )
        agent = create_sutra_adk_agent(
            toolkit, model=self.container.settings.gemini_live_model
        )
        return Runner(
            agent=agent,
            app_name="sutra_decision_agent",
            session_service=self._session_service,
        )

    async def stream_live_audio(
        self,
        *,
        session_id: str,
        user_ctx: UserContext,
        request_queue: LiveRequestQueue,
    ) -> AsyncIterator[Any]:
        """Stream bidirectional native PCM audio & tool events via ADK run_live()."""
        runner = self.build_runner(user_ctx=user_ctx, session_id=session_id)
        run_config = RunConfig(response_modalities=["AUDIO"])  # type: ignore[arg-type]
        async for event in runner.run_live(
            user_id=user_ctx.user_id,
            session_id=session_id,
            live_request_queue=request_queue,
            run_config=run_config,
        ):
            yield event

    async def process_utterance(
        self,
        *,
        session_id: str,
        user_ctx: UserContext,
        tenant_id: str,
        text: str,
        confidence: float = 0.95,
        language_hint: str = "hi-Latn",
    ) -> VoiceTurnOutput:
        """Process text-framed turns through Sutra's deterministic graph & confirmation gate."""
        return await self._fallback.process_utterance(
            session_id=session_id,
            user_ctx=user_ctx,
            tenant_id=tenant_id,
            text=text,
            confidence=confidence,
            language_hint=language_hint,
        )

    async def handle_ui_decision(
        self,
        *,
        session_id: str,
        user_ctx: UserContext,
        action_id: str,
        decision: str,
    ) -> dict[str, Any]:
        return await self._fallback.handle_ui_decision(
            session_id=session_id,
            user_ctx=user_ctx,
            action_id=action_id,
            decision=decision,
        )
