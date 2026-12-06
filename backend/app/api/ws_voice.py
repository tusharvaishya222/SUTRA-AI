"""Bidirectional PCM16 WebSocket Voice Gateway with immediate barge-in cancellation."""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from typing import Any

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from app.api.live_bridge import SPEECH_DBFS, LiveVoiceBridge
from app.core.audio import apply_speech_band_filter, chunk_pcm16, compute_rms_dbfs
from app.core.auth import AuthError, resolve_user_context
from app.core.confirmation import ConfirmationError
from app.core.container import SutraContainer

router = APIRouter(tags=["voice"])

AUTH_TIMEOUT_SEC = 10.0


@router.websocket("/ws/voice/{session_id}")
async def voice_websocket_endpoint(
    websocket: WebSocket,
    session_id: str,
    token: str | None = Query(default=None),
    role: str | None = Query(default=None),
    user_id: str | None = Query(default=None),
) -> None:
    container: SutraContainer = websocket.app.state.container

    auth_header = websocket.headers.get("authorization")
    if not auth_header and token:
        auth_header = f"Bearer {token}"
    demo_role = role or websocket.headers.get("x-sutra-demo-role")
    demo_user = user_id or websocket.headers.get("x-sutra-demo-user")

    if not auth_header and not demo_role:
        # Browser path: credentials arrive as the first message, keeping tokens out of URLs
        # (and out of proxy / Cloud Run request logs).
        await websocket.accept()
        try:
            first = await asyncio.wait_for(websocket.receive_json(), timeout=AUTH_TIMEOUT_SEC)
        except (TimeoutError, WebSocketDisconnect, ValueError, KeyError):
            with contextlib.suppress(Exception):
                await websocket.close(code=4401, reason="Unauthorized")
            return
        if first.get("type") == "auth" and first.get("token"):
            auth_header = f"Bearer {first['token']}"
        try:
            user_ctx = resolve_user_context(authorization=auth_header, settings=container.settings)
        except AuthError:
            await websocket.close(code=4401, reason="Unauthorized")
            return
    else:
        try:
            user_ctx = resolve_user_context(
                authorization=auth_header,
                demo_role=demo_role,
                demo_user_id=demo_user,
                settings=container.settings,
            )
        except AuthError:
            await websocket.accept()
            await websocket.close(code=4401, reason="Unauthorized")
            return
        await websocket.accept()

    tenant_id = "finbank"
    language_hint = "hi-Latn"
    noise_profile = "clean"
    chunk_delay_sec = 0.005
    uplink_pcm_bytes = 0
    active_audio_task: asyncio.Task[None] | None = None
    cancel_event = asyncio.Event()
    current_turn_id: str | None = None
    last_barge_in_ms: int | None = None

    # Real voice path: Gemini Live via ADK run_live() in hybrid/gcp. Falls back to the
    # deterministic text engine below if disabled or if the live session fails.
    live_capable = (
        container.settings.sutra_env in ("hybrid", "gcp")
        and container.settings.voice_live_enabled
        and getattr(container.voice_provider, "supports_live_audio", False)
    )
    live: LiveVoiceBridge | None = None
    live_refused = False

    def current_live() -> LiveVoiceBridge | None:
        return live if live is not None and live.alive else None

    async def ensure_live() -> LiveVoiceBridge | None:
        """Open Gemini Live only for a real user turn (typed text or voiced mic audio).

        Connecting, session.start, silence, health checks and reconnects never start it. A
        session that failed or hit its limit is not reopened on this socket (no retry loops),
        and a per-process / per-user budget bounds paid sessions.
        """
        nonlocal live, live_refused
        if not live_capable or live_refused:
            return None
        if live is not None:
            return current_live()
        settings = container.settings
        counts: dict[str, int] = container.__dict__.setdefault("live_session_counts", {})
        total = sum(counts.values())
        if (
            total >= settings.max_live_sessions
            or counts.get(user_ctx.user_id, 0) >= settings.max_live_sessions_per_user
        ):
            live_refused = True
            await websocket.send_json(
                {
                    "type": "session.degraded",
                    "fallback": "text",
                    "reason": "live_session_budget_exhausted",
                }
            )
            return None
        counts[user_ctx.user_id] = counts.get(user_ctx.user_id, 0) + 1
        live = LiveVoiceBridge(
            container=container,
            websocket=websocket,
            session_id=session_id,
            user_ctx=user_ctx,
            tenant_id=tenant_id,
        )
        live.start()
        return live

    async def _cancel_active_audio(*, supersede: bool = False) -> int | None:
        nonlocal active_audio_task, current_turn_id
        if active_audio_task is None or active_audio_task.done():
            return None
        t_cancel = time.perf_counter()
        cancel_event.set()
        active_audio_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await active_audio_task
        cancel_ms = max(1, round((time.perf_counter() - t_cancel) * 1000.0))
        if supersede:
            await container.confirmation_gate.supersede_on_barge_in(
                session_id=session_id, user_ctx=user_ctx
            )
        await websocket.send_json(
            {
                "type": "agent.barge_in",
                "cancelled_turn_id": current_turn_id,
                "barge_in_cancel_ms": cancel_ms,
            }
        )
        active_audio_task = None
        return cancel_ms

    async def _stream_audio(
        *,
        turn_id: str,
        pcm_bytes: bytes,
        turn_start: float,
        tool_latency_ms: float,
        estimated_cost_inr: float,
        language: str,
        resolved_onsite: bool,
        barge_in_ms: int | None,
    ) -> None:
        chunks = chunk_pcm16(pcm_bytes, chunk_ms=40, sample_rate=24000)
        if not chunks:
            return
        await websocket.send_bytes(chunks[0])
        ttfa_ms = max(1, round((time.perf_counter() - turn_start) * 1000.0))

        await container.store.record_telemetry_event(
            {
                "session_id": session_id,
                "user_role": user_ctx.role,
                "language": language,
                "ttfa_ms": ttfa_ms,
                "barge_in_cancel_ms": barge_in_ms,
                "tool_latency_ms": round(tool_latency_ms),
                "resolved_onsite": resolved_onsite,
                "estimated_cost_inr": estimated_cost_inr,
            }
        )
        await websocket.send_json(
            {
                "type": "metrics.turn",
                "turn_id": turn_id,
                "ttfa_ms": ttfa_ms,
                "barge_in_cancel_ms": barge_in_ms,
                "tool_latency_ms": tool_latency_ms,
                "estimated_cost_inr": estimated_cost_inr,
            }
        )

        for chunk in chunks[1:]:
            if cancel_event.is_set():
                break
            await asyncio.sleep(chunk_delay_sec)
            if cancel_event.is_set():
                break
            await websocket.send_bytes(chunk)

    await websocket.send_json(
        {
            "type": "session.ready",
            "session_id": session_id,
            "role": user_ctx.role,
            "tenant_id": tenant_id,
            "noise_profile": noise_profile,
        }
    )

    try:
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                break

            if "bytes" in message and message["bytes"] is not None:
                filtered = apply_speech_band_filter(message["bytes"], sample_rate=16000)
                uplink_pcm_bytes += len(filtered)
                bridge = current_live()
                if bridge is None and live is None and compute_rms_dbfs(filtered) > SPEECH_DBFS:
                    bridge = await ensure_live()  # first voiced audio = a real user turn
                if bridge is not None:
                    await bridge.push_audio(filtered)
                    continue
                if live_capable and live is None and not live_refused:
                    continue  # silence before the user speaks: nothing to send anywhere
                if (
                    active_audio_task is not None
                    and not active_audio_task.done()
                    and compute_rms_dbfs(filtered) > -24.0
                ):
                    last_barge_in_ms = await _cancel_active_audio(supersede=False)
                continue

            raw_text = message.get("text")
            if not raw_text:
                continue

            payload: dict[str, Any] = json.loads(raw_text)
            msg_type = payload.get("type")

            if msg_type == "session.start":
                tenant_id = str(payload.get("tenant_id") or tenant_id)
                language_hint = str(payload.get("language_hint") or language_hint)
                noise_profile = str(payload.get("noise_profile") or noise_profile)
                if "stream_chunk_delay_ms" in payload:
                    chunk_delay_sec = max(0.0, float(payload["stream_chunk_delay_ms"]) / 1000.0)
                await websocket.send_json(
                    {
                        "type": "session.ready",
                        "session_id": session_id,
                        "role": user_ctx.role,
                        "tenant_id": tenant_id,
                        "noise_profile": noise_profile,
                        "voice_mode": "gemini_live"
                        if live_capable and not live_refused and (live is None or live.alive)
                        else "text_engine",
                    }
                )
            elif msg_type == "audio.vad_speech_start" and (bridge := current_live()) is not None:
                await bridge.user_stop()
            elif msg_type == "audio.vad_speech_start":
                last_barge_in_ms = await _cancel_active_audio(
                    supersede=bool(payload.get("supersede_pending", False))
                )
            elif msg_type == "text.utterance" and (bridge := await ensure_live()) is not None:
                await bridge.push_text(
                    str(payload.get("text") or ""),
                    confidence=float(payload.get("confidence", 0.95)),
                )
            elif msg_type == "text.utterance":
                if active_audio_task is not None and not active_audio_task.done():
                    last_barge_in_ms = await _cancel_active_audio(supersede=False)

                turn_start = time.perf_counter()
                utterance_text = str(payload.get("text") or "")
                confidence = float(payload.get("confidence", 0.95))

                turn = await container.voice_provider.process_utterance(
                    session_id=session_id,
                    user_ctx=user_ctx,
                    tenant_id=tenant_id,
                    text=utterance_text,
                    confidence=confidence,
                    language_hint=language_hint,
                )
                current_turn_id = turn.turn_id

                await websocket.send_json(
                    {
                        "type": "transcript.final",
                        "speaker": "user",
                        "turn_id": turn.turn_id,
                        "text": turn.transcript_user,
                    }
                )
                await websocket.send_json(
                    {
                        "type": "transcript.final",
                        "speaker": "agent",
                        "turn_id": turn.turn_id,
                        "text": turn.transcript_agent,
                        "language": turn.language,
                    }
                )
                if turn.citations or turn.provenance_dev:
                    await websocket.send_json(
                        {
                            "type": "proof.citation",
                            "turn_id": turn.turn_id,
                            "citations": turn.citations,
                            "provenance_dev": turn.provenance_dev,
                            "role_safe": True,
                        }
                    )
                if turn.proposal is not None:
                    await websocket.send_json(
                        {
                            "type": "action.proposal",
                            "action_id": turn.proposal["action_id"],
                            "action_type": turn.proposal["action_type"],
                            "readback_text": turn.proposal["readback_text"],
                            "expires_at": turn.proposal["expires_at"],
                            "preview": turn.proposal.get("preview"),
                        }
                    )
                if turn.action_result is not None:
                    await websocket.send_json(
                        {
                            "type": "action.result",
                            **turn.action_result,
                        }
                    )

                cancel_event = asyncio.Event()
                barge_arg = last_barge_in_ms
                last_barge_in_ms = None
                active_audio_task = asyncio.create_task(
                    _stream_audio(
                        turn_id=turn.turn_id,
                        pcm_bytes=turn.pcm_audio_24k,
                        turn_start=turn_start,
                        tool_latency_ms=turn.tool_latency_ms,
                        estimated_cost_inr=turn.estimated_cost_inr,
                        language=turn.language,
                        resolved_onsite=turn.resolved_onsite,
                        barge_in_ms=barge_arg,
                    )
                )
            elif msg_type == "action.confirm_ui" and (bridge := current_live()) is not None:
                await bridge.ui_decision(str(payload["action_id"]), str(payload["decision"]))
            elif msg_type == "action.confirm_ui":
                try:
                    result = await container.voice_provider.handle_ui_decision(
                        session_id=session_id,
                        user_ctx=user_ctx,
                        action_id=str(payload["action_id"]),
                        decision=str(payload["decision"]),
                    )
                except ConfirmationError as exc:
                    result = {"ok": False, "error": exc.code, "action_id": str(payload["action_id"])}
                await websocket.send_json({"type": "action.result", **result})
            elif msg_type in ("action.edit_start", "action.edit_save"):
                await _handle_brief_edit(
                    websocket=websocket,
                    container=container,
                    bridge=current_live(),
                    session_id=session_id,
                    user_ctx=user_ctx,
                    payload=payload,
                )
    except WebSocketDisconnect:
        pass
    finally:
        if live is not None:
            await live.close()
        if active_audio_task is not None and not active_audio_task.done():
            cancel_event.set()
            active_audio_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await active_audio_task


async def _handle_brief_edit(
    *,
    websocket: WebSocket,
    container: SutraContainer,
    bridge: LiveVoiceBridge | None,
    session_id: str,
    user_ctx: Any,
    payload: dict[str, Any],
) -> None:
    """Edit a client brief before it is sent: hold it, then re-propose the edited text."""
    action_id = str(payload.get("action_id", ""))
    raw_points = payload.get("summary_points")
    points = [str(p) for p in raw_points] if isinstance(raw_points, list) else None
    try:
        if payload["type"] == "action.edit_start":
            if bridge is not None:
                held = await bridge.begin_brief_edit(action_id)
            else:
                held = await container.voice_provider.begin_brief_edit(
                    session_id=session_id, user_ctx=user_ctx, action_id=action_id
                )
            await websocket.send_json({"type": "action.editing", **held})
        elif bridge is not None:
            await bridge.finish_brief_edit(action_id, points)
        else:
            view = await container.voice_provider.finish_brief_edit(
                session_id=session_id,
                user_ctx=user_ctx,
                action_id=action_id,
                summary_points=points,
            )
            await websocket.send_json({"type": "action.proposal", **view})
    except ConfirmationError as exc:
        await websocket.send_json(
            {
                "type": "action.edit_error",
                "action_id": action_id,
                "error": exc.code,
                "message": str(exc),
            }
        )
