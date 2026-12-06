"""Hexagonal voice session provider protocol and turn output dataclass."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from app.core.auth import UserContext


@dataclass
class VoiceTurnOutput:
    """Structured result from processing one conversational voice turn."""

    turn_id: str
    transcript_user: str
    transcript_agent: str
    language: str
    citations: list[str] = field(default_factory=list)
    provenance_dev: list[str] = field(default_factory=list)
    proposal: dict[str, Any] | None = None
    action_result: dict[str, Any] | None = None
    pcm_audio_24k: bytes = b""
    tool_latency_ms: float = 0.0
    estimated_cost_inr: float = 0.0
    resolved_onsite: bool = True


class VoiceSessionProvider(Protocol):
    """Port for live or simulated bidirectional voice decision agent sessions."""

    async def process_utterance(
        self,
        *,
        session_id: str,
        user_ctx: UserContext,
        tenant_id: str,
        text: str,
        confidence: float = 0.95,
        language_hint: str = "hi-Latn",
    ) -> VoiceTurnOutput: ...

    async def handle_ui_decision(
        self,
        *,
        session_id: str,
        user_ctx: UserContext,
        action_id: str,
        decision: str,
    ) -> dict[str, Any]: ...

    async def begin_brief_edit(
        self, *, session_id: str, user_ctx: UserContext, action_id: str
    ) -> dict[str, Any]: ...

    async def finish_brief_edit(
        self,
        *,
        session_id: str,
        user_ctx: UserContext,
        action_id: str,
        summary_points: list[str] | None,
    ) -> dict[str, Any]: ...
