"""Google ADK + Gemini Live bidirectional streaming voice adapter."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import TYPE_CHECKING, Any

from google.adk.agents.live_request_queue import LiveRequestQueue
from google.adk.agents.run_config import RunConfig
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from app.adapters.mock.voice_mock import MockLiveVoiceProvider
from app.agent.decision_agent import create_sutra_adk_agent
from app.agent.tools import SutraToolkit
from app.core.auth import UserContext
from app.ports.voice import VoiceTurnOutput

if TYPE_CHECKING:
    from app.core.container import SutraContainer

EventSink = Callable[[dict[str, Any]], Awaitable[None]]


def export_vertex_env(settings: Any) -> None:
    """ADK builds its google-genai client from process env vars, not from our Settings.

    Settings may come from .env (read by pydantic only), so copy the three Vertex values into
    os.environ. Values already set in the real environment win. Credentials are not touched:
    they come from Application Default Credentials.
    """
    if not settings.google_genai_use_vertexai:
        return
    os.environ.setdefault("GOOGLE_GENAI_USE_VERTEXAI", "true")
    if settings.google_cloud_project:
        os.environ.setdefault("GOOGLE_CLOUD_PROJECT", settings.google_cloud_project)
    if settings.google_cloud_location:
        os.environ.setdefault("GOOGLE_CLOUD_LOCATION", settings.google_cloud_location)


class GeminiLiveADKProvider:
    """Bridges Google ADK Runner.run_live() & Gemini Live API to Sutra's gated toolset.

    - ``stream_live_audio`` is the real voice path used by /ws/voice in hybrid/gcp mode.
    - ``process_utterance`` / ``handle_ui_decision`` remain the deterministic text engine,
      used as the fallback when a live session cannot be opened.
    """

    supports_live_audio = True

    def __init__(self, container: SutraContainer) -> None:
        self.container = container
        export_vertex_env(container.settings)
        self._session_service = InMemorySessionService()
        self._fallback = MockLiveVoiceProvider(container)

    def build_runner(
        self,
        *,
        user_ctx: UserContext,
        session_id: str,
        tenant_id: str | None = None,
        event_sink: EventSink | None = None,
        before_execute: Callable[[str], Awaitable[None]] | None = None,
    ) -> Runner:
        toolkit = SutraToolkit(
            container=self.container,
            user_ctx=user_ctx,
            session_id=session_id,
            event_sink=event_sink,
            before_execute=before_execute,
        )
        agent = create_sutra_adk_agent(
            toolkit, model=self.container.settings.gemini_live_model, tenant_id=tenant_id
        )
        return Runner(
            agent=agent,
            app_name="sutra_decision_agent",
            session_service=self._session_service,
            auto_create_session=True,
        )

    def build_run_config(self) -> RunConfig:
        speech_config = None
        if self.container.settings.gemini_live_language:
            speech_config = types.SpeechConfig(
                language_code=self.container.settings.gemini_live_language
            )
        return RunConfig(
            response_modalities=[types.Modality.AUDIO],
            input_audio_transcription=types.AudioTranscriptionConfig(),
            output_audio_transcription=types.AudioTranscriptionConfig(),
            speech_config=speech_config,
            # A one-word "Haan" is short and quiet: start listening on less speech, and end the
            # turn after a short pause so the answer reaches the confirmation gate promptly.
            realtime_input_config=types.RealtimeInputConfig(
                automatic_activity_detection=types.AutomaticActivityDetection(
                    start_of_speech_sensitivity=types.StartSensitivity.START_SENSITIVITY_HIGH,
                    end_of_speech_sensitivity=types.EndSensitivity.END_SENSITIVITY_HIGH,
                    silence_duration_ms=self.container.settings.live_silence_duration_ms,
                )
            ),
        )

    async def stream_live_audio(
        self,
        *,
        session_id: str,
        user_ctx: UserContext,
        request_queue: LiveRequestQueue,
        tenant_id: str | None = None,
        event_sink: EventSink | None = None,
        before_execute: Callable[[str], Awaitable[None]] | None = None,
    ) -> AsyncIterator[Any]:
        """Stream bidirectional native PCM audio & tool events via ADK run_live()."""
        runner = self.build_runner(
            user_ctx=user_ctx,
            session_id=session_id,
            tenant_id=tenant_id,
            event_sink=event_sink,
            before_execute=before_execute,
        )
        async for event in runner.run_live(
            user_id=user_ctx.user_id,
            session_id=session_id,
            live_request_queue=request_queue,
            run_config=self.build_run_config(),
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

    async def begin_brief_edit(
        self, *, session_id: str, user_ctx: UserContext, action_id: str
    ) -> dict[str, Any]:
        return await self._fallback.begin_brief_edit(
            session_id=session_id, user_ctx=user_ctx, action_id=action_id
        )

    async def finish_brief_edit(
        self,
        *,
        session_id: str,
        user_ctx: UserContext,
        action_id: str,
        summary_points: list[str] | None,
    ) -> dict[str, Any]:
        return await self._fallback.finish_brief_edit(
            session_id=session_id,
            user_ctx=user_ctx,
            action_id=action_id,
            summary_points=summary_points,
        )
