"""Bridges one /ws/voice browser session to a Gemini Live (ADK run_live) session.

Security model (unchanged from the text engine):
- Gemini decides what to say and which read-only tools to call.
- Mutations go propose_action -> user's own words -> execute_confirmed_action.
- The *server* classifies the user's finished speech transcription (or typed text / UI tap)
  with the deterministic Hinglish/Hindi classifier and records the decision in the gate.
  The model has no tool that can confirm an action, so it cannot approve its own proposal.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from typing import TYPE_CHECKING, Any

from google.adk.agents.live_request_queue import LiveRequestQueue
from google.genai import types

from app.core.audio import compute_rms_dbfs
from app.core.auth import UserContext
from app.core.confirmation import (
    ConfirmationError,
    brief_preview,
    classify_confirmation_utterance,
    is_new_request,
)
from app.core.dlp import enforce_dlp
from app.core.hinglish_script import romanize_hinglish
from app.core.replies import UNVERIFIED_HINGLISH_LINE
from app.core.telemetry import estimate_turn_cost_inr

if TYPE_CHECKING:
    from fastapi import WebSocket

    from app.core.container import SutraContainer

logger = logging.getLogger(__name__)

# Gemini sometimes answers late tool results with an unspoken markup note such as
# "<!-- No response required, waiting for user input. -->". It is not an answer.
_META_COMMENT = re.compile(r"<!--.*?(-->|$)", re.DOTALL)
CLOSE_GRACE_SEC = 2.0

UPLINK_MIME = "audio/pcm;rate=16000"
SPEECH_DBFS = -40.0
# Local barge-in: this many consecutive voiced 40 ms uplink frames while the caller is still
# hearing agent audio flush playback at once (debounces clicks and breaths).
BARGE_IN_VOICED_FRAMES = 3
DOWNLINK_BYTES_PER_SEC = 24000 * 2
# Gemini often calls execute before the transcript of the user's "Haan" arrives; wait for it.
CONFIRMATION_WAIT_SEC = 6.0
# Speech Gemini produces while one of its own tool calls is still running is filler spoken
# before it has the result ("Still waiting on that result."). It is held back, but only for
# this long per call, so a lost tool response can never mute the session.
TOOL_SPEECH_HOLD_SEC = 8.0
# Gemini sometimes goes quiet after its tool results arrive. After this long with no speech
# it gets one note asking it to answer.
STALL_NUDGE_SEC = 3.0
# Gemini sometimes says "Code owner ko RFE file karun?" without calling propose_action, so the
# user gets no card to approve. If it hasn't filed it this long after saying it, it is told to.
RFE_NUDGE_SEC = 2.0
RFE_NUDGE_NOTE = (
    "The capability lookup found no verified entry (a repository mention is not proof). "
    "Compatibility is unknown. "
    "Call propose_action with action_type create_rfe_ticket to show the pending RFE card. "
    f'After the proposal succeeds, use "{UNVERIFIED_HINGLISH_LINE}" if you have not already '
    'said it correctly. Then ask "Code owner ko RFE file karun?" and wait for confirmation.'
)
STALL_NUDGE_NOTE = (
    "You have all the tool results. Answer the user's last question now in one or two short "
    "sentences. Do not call a tool again with the same arguments."
)


class LiveVoiceBridge:
    """Owns the LiveRequestQueue and the consumer task for one WebSocket session."""

    def __init__(
        self,
        *,
        container: SutraContainer,
        websocket: WebSocket,
        session_id: str,
        user_ctx: UserContext,
        tenant_id: str,
    ) -> None:
        self.container = container
        self.ws = websocket
        self.session_id = session_id
        self.user_ctx = user_ctx
        self.tenant_id = tenant_id
        self.queue = LiveRequestQueue()
        self.pending_action_id: str | None = None
        self.failed: BaseException | None = None
        self._decided: dict[str, asyncio.Event] = {}
        self._user_partial: list[str] = []
        self._agent_partial: list[str] = []
        self._turn_t0: float | None = None
        self._first_audio_ms: int | None = None
        # Latency breakdown for the current voiced turn, in ms after the end of speech:
        # first transcript text, and each tool call's start and end (item 3a of the plan).
        self._transcript_ms: int | None = None
        self._tool_marks: dict[str, dict[str, Any]] = {}
        self._task: asyncio.Task[None] | None = None
        self._watchdog: asyncio.Task[None] | None = None
        self._send_lock = asyncio.Lock()
        # Answer-once guard. Gemini Live can start a new spoken turn when a late tool result
        # arrives after it has already answered (seen in the M2 smoke: the full answer spoken
        # twice, or an extra line). Once a turn has spoken with no tool work pending, further
        # model output is muted until the user's next input (speech, typed text or a UI click).
        self._answered = False
        self._spoke_in_turn = False
        self._called_tool_in_turn = False
        self._tools_in_flight: dict[str, float] = {}  # call id -> when it was made
        self._held_logged = False
        # Stall nudge state: when the last tool result arrived, whether the model has spoken
        # since, and whether this user turn already got its one nudge.
        self._last_tool_result_at: float | None = None
        self._spoke_since_tool_result = False
        self._nudged = False
        # RFE nudge state, per user turn: a capability came back unverified, the model has (not)
        # filed a proposal, and when it finished speaking without filing one.
        self._unverified_in_turn = False
        self._proposed_in_turn = False
        self._rfe_offer_at: float | None = None
        self._rfe_nudged = False
        self._muted_logged = False
        # Barge-in state. Gemini streams audio faster than real time, so the browser may still
        # be playing an answer Gemini has finished generating (it then sends no "interrupted").
        self._playback_until = 0.0  # when the caller's playback of sent audio should end
        self._voiced_run = 0
        self._barge_onset: float | None = None
        self._model_speaking = False  # audio received in the current model turn
        self._drop_rest_of_turn = False
        # A muted extra turn (answer-once guard) is still streaming. If the user speaks or
        # types now, the rest of that turn must be dropped, not unmuted: otherwise its tail
        # (often an English aside) plays as the answer to the new question and, by counting
        # as "answered", mutes the real answer (seen on the 13 Dec live run: an InfluxDB
        # question got a leftover Valkey line and no InfluxDB answer).
        self._muted_turn_active = False
        # Idle close: the browser streams mic audio (mostly silence) for as long as the page is
        # open, so a forgotten tab would keep a paid session alive until the hard time limit.
        self._last_activity = time.monotonic()

    # ---------- lifecycle ----------

    def start(self) -> None:
        logger.info("live session opened: %s (user %s)", self.session_id, self.user_ctx.user_id)
        self._task = asyncio.create_task(self._consume())
        self._watchdog = asyncio.create_task(self._enforce_time_limit())

    async def _enforce_time_limit(self) -> None:
        """Close the session at the hard time limit, or earlier when nobody is using it."""
        settings = self.container.settings
        limit = settings.max_voice_session_sec
        idle_limit = getattr(settings, "live_idle_sec", 0) or 0
        started = time.monotonic()
        while True:
            now = time.monotonic()
            remaining = limit - (now - started)
            idle_left = idle_limit - (now - self._last_activity) if idle_limit > 0 else remaining
            if remaining <= 0 or idle_left <= 0:
                break
            await asyncio.sleep(min(remaining, idle_left, 1.0))
            await self._maybe_nudge()
        if self._task is not None and not self._task.done():
            reason = "session_time_limit" if remaining <= 0 else "idle_timeout"
            self.failed = TimeoutError(reason)
            logger.info("live session closed by watchdog (%s): %s", reason, self.session_id)
            with contextlib.suppress(Exception):
                await self._send({"type": "session.degraded", "fallback": "text", "reason": reason})
            await self.close()

    @property
    def alive(self) -> bool:
        return self._task is not None and not self._task.done() and self.failed is None

    async def close(self) -> None:
        """End the Gemini Live session, bounded in time.

        Closing the request queue lets ADK send a clean close upstream. Cancellation is the
        fallback, retried because ADK's run_live can swallow one CancelledError while it
        awaits its own sender task. The handler never waits more than ~CLOSE_GRACE_SEC*4.
        """
        self.queue.close()
        task = self._task
        if task is not None and not task.done():
            await asyncio.wait({task}, timeout=CLOSE_GRACE_SEC)
            for _ in range(3):
                if task.done():
                    break
                task.cancel()
                await asyncio.wait({task}, timeout=CLOSE_GRACE_SEC)
            if not task.done():
                logger.error(
                    "Gemini Live task did not stop after close; session %s", self.session_id
                )
            elif not task.cancelled():
                with contextlib.suppress(Exception):
                    task.exception()
        watchdog = self._watchdog
        if watchdog is not None and not watchdog.done() and watchdog is not asyncio.current_task():
            watchdog.cancel()
        logger.info("live session closed: %s", self.session_id)

    # ---------- uplink ----------

    async def push_audio(self, pcm16k: bytes) -> None:
        # TTFA is measured from the user's last voiced chunk (â‰ˆ end of speech) to the
        # first agent audio chunk, the latency a caller actually perceives.
        now = time.perf_counter()
        if compute_rms_dbfs(pcm16k) > SPEECH_DBFS:
            self._new_user_input()
            # Restart the latency clock only for a real user turn: speech while the agent is
            # still audible starts it only once it becomes a barge-in. Otherwise a cough over
            # the answer made the next chunk of the same answer look like a 10 ms "TTFA".
            if now >= self._playback_until:
                self._start_turn_clock()
            if now < self._playback_until:
                self._voiced_run += 1
                if self._barge_onset is None:
                    self._barge_onset = now
                if self._voiced_run >= BARGE_IN_VOICED_FRAMES:
                    await self._local_barge_in(now)
        else:
            self._voiced_run = 0
            self._barge_onset = None
        self.queue.send_realtime(types.Blob(data=pcm16k, mime_type=UPLINK_MIME))

    async def _local_barge_in(self, now: float) -> None:
        """The caller spoke over agent audio: flush their playback now and drop whatever is
        left of the turn Gemini is still generating. Gemini hears the same speech and answers
        it; latency is measured from the first voiced frame to the flush command."""
        onset = self._barge_onset or now
        ms = max(1, round((time.perf_counter() - onset) * 1000))
        self._start_turn_clock()
        self._playback_until = 0.0
        self._voiced_run = 0
        self._barge_onset = None
        if self._model_speaking:
            self._drop_rest_of_turn = True
        self._spoke_in_turn = False
        self._agent_partial.clear()
        logger.info("barge-in by speech: playback flushed %d ms after speech onset", ms)
        await self._send(
            {
                "type": "agent.barge_in",
                "cancelled_turn_id": None,
                "barge_in_cancel_ms": ms,
                "source": "speech",
            }
        )

    async def user_stop(self) -> None:
        """Ruko button: stop the agent's voice now, then void any pending proposal."""
        t0 = time.perf_counter()
        self._answered = True  # muted until the user's next input
        self._muted_logged = True
        self._playback_until = 0.0
        self._voiced_run = 0
        self._barge_onset = None
        if self._model_speaking:
            self._drop_rest_of_turn = True
        # A late completion for the interrupted reply must not mute the next question.
        self._spoke_in_turn = False
        self._agent_partial.clear()
        ms = max(1, round((time.perf_counter() - t0) * 1000))
        logger.info("barge-in by Ruko button: agent muted, playback flushed")
        await self._send(
            {
                "type": "agent.barge_in",
                "cancelled_turn_id": None,
                "barge_in_cancel_ms": ms,
                "source": "button",
            }
        )
        await self._void_pending("ruko_button")

    async def _void_pending(self, reason: str) -> None:
        action_id = self.pending_action_id
        if action_id is None:
            return
        await self.container.confirmation_gate.supersede_on_barge_in(
            session_id=self.session_id, user_ctx=self.user_ctx
        )
        self.pending_action_id = None
        self._mark_decided(action_id)
        logger.info("pending action %s voided (%s)", action_id, reason)
        await self._send(
            {"type": "action.result", "ok": False, "status": "superseded", "action_id": action_id}
        )

    async def push_text(self, text: str, confidence: float = 0.95) -> None:
        """Typed turn (demo fallback / accessibility). Treated like a finished transcript."""
        self._new_user_input()
        self._new_user_turn()
        await self._send({"type": "transcript.final", "speaker": "user", "text": text})
        await self._apply_user_decision(text, confidence)
        self._start_turn_clock()
        self.queue.send_content(types.Content(role="user", parts=[types.Part(text=text)]))

    async def ui_decision(self, action_id: str, decision: str) -> None:
        self._new_user_input()
        self._new_user_turn()
        gate = self.container.confirmation_gate
        try:
            res = await gate.handle_ui_confirmation(
                action_id=action_id,
                session_id=self.session_id,
                user_ctx=self.user_ctx,
                decision="confirm" if decision == "confirm" else "cancel",
            )
        except ConfirmationError as exc:
            await self._send(
                {"type": "action.result", "ok": False, "error": exc.code, "action_id": action_id}
            )
            return
        self._mark_decided(action_id)
        if res["status"] == "confirmed":
            note = (
                f"The user confirmed action {action_id} on screen. "
                f"Call execute_confirmed_action with action_id {action_id} now."
            )
        else:
            self.pending_action_id = None
            await self._send(
                {
                    "type": "action.result",
                    "ok": False,
                    "status": "cancelled",
                    "action_id": action_id,
                }
            )
            note = f"The user cancelled action {action_id} on screen. Do not execute it; acknowledge briefly."
        self._start_turn_clock()
        self._send_note(note)

    async def begin_brief_edit(self, action_id: str) -> dict[str, Any]:
        """Hold the pending client brief while the engineer edits it (raises ConfirmationError)."""
        held = await self.container.confirmation_gate.begin_brief_edit(
            action_id=action_id, session_id=self.session_id, user_ctx=self.user_ctx
        )
        if self.pending_action_id == action_id:
            self.pending_action_id = None
        self._mark_decided(action_id)
        logger.info("client brief %s held for editing", action_id)
        note = (
            f"The user is editing the client brief on screen; action {action_id} is on hold. "
            "Do not propose or execute anything until they save it. If they confirm before saving, "
            "ask them to save the edit first. Briefly acknowledge that they can edit the brief now."
        )
        self._start_turn_clock()
        self._send_note(note)
        return {
            "action_id": action_id,
            "preview": brief_preview("send_compat_brief", held["payload"]),
        }

    async def finish_brief_edit(self, action_id: str, summary_points: list[str] | None) -> None:
        """Re-propose the edited brief and tell the model the new action_id to confirm."""
        record = await self.container.confirmation_gate.finish_brief_edit(
            action_id=action_id,
            session_id=self.session_id,
            user_ctx=self.user_ctx,
            summary_points=summary_points,
        )
        new_id = record["action_id"]
        self.pending_action_id = new_id
        self._decided[new_id] = asyncio.Event()
        await self._send(
            {
                "type": "action.proposal",
                "action_id": new_id,
                "action_type": record["action_type"],
                "readback_text": record["readback_text"],
                "expires_at": record["expires_at"],
                "preview": brief_preview("send_compat_brief", record["payload_json"]),
                "edited": record["edited"],
                "redacted": record["redacted"],
            }
        )
        change = "edited the client brief" if record["edited"] else "reviewed the client brief"
        note = (
            f"The user {change} on screen. Action {action_id} is void. The brief now waits "
            f"as action_id {new_id}. In one short sentence ask whether to send the updated brief "
            f"and wait. Only after a clear confirmation call execute_confirmed_action with "
            f"action_id {new_id}."
        )
        self._new_user_input()
        self._start_turn_clock()
        self._send_note(note)

    # ---------- tool hooks (passed into SutraToolkit) ----------

    async def tool_event(self, event: dict[str, Any]) -> None:
        if event["type"] == "action.proposal":
            self.pending_action_id = event["action_id"]
            self._decided[event["action_id"]] = asyncio.Event()
        elif event["type"] == "action.result" and event.get("ok"):
            self.pending_action_id = None
        await self._send(event)

    async def before_execute(self, action_id: str) -> None:
        """Let a just-finished 'haan' transcript land before authorising execution."""
        if self._user_partial:
            await self._flush_user("".join(self._user_partial))
        ev = self._decided.get(action_id)
        if ev is not None and not ev.is_set():
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(ev.wait(), timeout=CONFIRMATION_WAIT_SEC)

    # ---------- downlink ----------

    async def _consume(self) -> None:
        provider = self.container.voice_provider
        try:
            async for event in provider.stream_live_audio(  # type: ignore[attr-defined]
                session_id=self.session_id,
                user_ctx=self.user_ctx,
                request_queue=self.queue,
                tenant_id=self.tenant_id,
                event_sink=self.tool_event,
                before_execute=self.before_execute,
            ):
                await self.handle_event(event)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # surface any live failure, then fall back
            logger.exception("Gemini Live session failed")
            self.failed = exc
            await self._send(
                {"type": "session.degraded", "fallback": "text", "reason": type(exc).__name__}
            )

    async def handle_event(self, event: Any) -> None:
        partial = getattr(event, "partial", None)

        it = getattr(event, "input_transcription", None)
        if it is not None and it.text:
            if self._transcript_ms is None:
                self._transcript_ms = self._since_turn_start()
            self._new_user_input()
            if partial:
                self._user_partial.append(it.text)
            else:
                await self._flush_user(it.text)
        elif it is not None and getattr(it, "finished", False) and self._user_partial:
            await self._flush_user("".join(self._user_partial))

        muted = self._answered
        if muted and not self._muted_logged:
            self._muted_logged = True
            logger.info("live model spoke again after answering; muted until next user input")
        holding = self._tool_pending()

        ot = getattr(event, "output_transcription", None)
        if ot is not None and ot.text and muted:
            self._muted_turn_active = True
        if ot is not None and ot.text and holding:
            self._log_held()
        elif ot is not None and ot.text and not muted and not self._drop_rest_of_turn:
            self._spoke_since_tool_result = True
            if self._user_partial:
                await self._flush_user("".join(self._user_partial))
            if partial:
                self._agent_partial.append(ot.text)
            else:
                logger.info("live agent transcript (final, %d chars)", len(ot.text))
                await self._flush_agent(ot.text)

        content = getattr(event, "content", None)
        for part in (content.parts or []) if content is not None else []:
            fc = getattr(part, "function_call", None)
            if fc is not None:
                logger.info("live tool call %s %s", fc.name, dict(fc.args or {}))
                self._called_tool_in_turn = True
                if fc.name == "propose_action":
                    self._proposed_in_turn = True
                self._tools_in_flight[fc.id or fc.name or ""] = time.monotonic()
                start_ms = self._since_turn_start()
                if start_ms is not None:
                    self._tool_marks[fc.id or fc.name or ""] = {
                        "name": fc.name,
                        "start_ms": start_ms,
                        "end_ms": None,
                    }
            fr = getattr(part, "function_response", None)
            if fr is not None:
                self._tools_in_flight.pop(fr.id or fr.name or "", None)
                mark = self._tool_marks.get(fr.id or fr.name or "")
                if mark is not None and mark["end_ms"] is None:
                    mark["end_ms"] = self._since_turn_start()
                self._last_tool_result_at = time.monotonic()
                self._spoke_since_tool_result = False
                resp = fr.response or {}
                if fr.name == "capability_lookup" and resp.get("status") in ("unverified", "repo_matched"):
                    self._unverified_in_turn = True
                logger.info(
                    "live tool result %s status=%s ok=%s error=%s",
                    fr.name,
                    resp.get("status"),
                    resp.get("ok"),
                    resp.get("error"),
                )
            blob = getattr(part, "inline_data", None)
            if blob is not None and blob.data and (blob.mime_type or "").startswith("audio/"):
                self._model_speaking = True
                if muted:
                    self._muted_turn_active = True
                if holding:
                    self._log_held()
                if muted or self._drop_rest_of_turn or holding:
                    continue
                self._spoke_in_turn = True
                self._spoke_since_tool_result = True
                self._playback_until = (
                    max(time.perf_counter(), self._playback_until)
                    + len(blob.data) / DOWNLINK_BYTES_PER_SEC
                )
                if self._user_partial:
                    await self._flush_user("".join(self._user_partial))
                first = self._first_audio_ms is None and self._turn_t0 is not None
                if first:
                    self._first_audio_ms = max(
                        1, round((time.perf_counter() - self._turn_t0) * 1000)
                    )
                self._last_activity = time.monotonic()
                async with self._send_lock:
                    await self.ws.send_bytes(blob.data)
                if first:
                    # Report latency as soon as it is known, not at turn end.
                    await self._finish_turn_metrics()

        if getattr(event, "interrupted", False):
            # Gemini's own VAD stopped generation. Playback may already be flushed by the
            # local barge-in above; flushing again is harmless.
            logger.info("live model output interrupted by Gemini")
            self._agent_partial.clear()
            self._model_speaking = False
            self._drop_rest_of_turn = False
            self._muted_turn_active = False
            self._playback_until = 0.0
            await self._send(
                {
                    "type": "agent.barge_in",
                    "cancelled_turn_id": None,
                    "barge_in_cancel_ms": None,
                    "source": "gemini",
                }
            )

        if getattr(event, "turn_complete", False):
            logger.info("live turn complete")
            if self._agent_partial and not muted and not self._drop_rest_of_turn:
                await self._flush_agent("".join(self._agent_partial))
            self._agent_partial.clear()
            self._model_speaking = False
            self._drop_rest_of_turn = False
            self._muted_turn_active = False
            if self._spoke_in_turn and not self._called_tool_in_turn and not self._tool_pending():
                self._answered = True
            if (
                self._spoke_in_turn
                and self._unverified_in_turn
                and not self._proposed_in_turn
                and self._rfe_offer_at is None
            ):
                self._rfe_offer_at = time.monotonic()
            self._spoke_in_turn = False
            self._called_tool_in_turn = False
            self._held_logged = False

    # ---------- helpers ----------

    def _tool_pending(self) -> bool:
        """A tool call made in the last TOOL_SPEECH_HOLD_SEC has not returned yet."""
        now = time.monotonic()
        for cid, started in list(self._tools_in_flight.items()):
            if now - started >= TOOL_SPEECH_HOLD_SEC:
                del self._tools_in_flight[cid]
        return bool(self._tools_in_flight)

    def _log_held(self) -> None:
        if not self._held_logged:
            self._held_logged = True
            logger.info("live model spoke before its tool result arrived; held back")

    def _new_user_turn(self) -> None:
        self._last_tool_result_at = None
        self._nudged = False
        self._unverified_in_turn = False
        self._proposed_in_turn = False
        self._rfe_offer_at = None
        self._rfe_nudged = False

    async def _maybe_nudge(self) -> None:
        """Ask Gemini, once per user turn, to answer when it has gone quiet after its tool
        results (seen on the live AcmeBank step: results back, then nothing), and to file
        an RFE it offered out loud without filing (seen on the CockroachDB step)."""
        offer = self._rfe_offer_at
        if (
            offer is not None
            and not self._rfe_nudged
            and not self._proposed_in_turn
            and self.pending_action_id is None
            and time.monotonic() - offer >= RFE_NUDGE_SEC
        ):
            self._rfe_nudged = True
            logger.info("live model offered an RFE without filing it; asking it to file it")
            self._send_note(RFE_NUDGE_NOTE)
        at = self._last_tool_result_at
        if (
            at is None
            or self._nudged
            or self._spoke_since_tool_result
            or self._answered
            or self._tool_pending()
            or time.monotonic() - at < STALL_NUDGE_SEC
        ):
            return
        self._nudged = True
        logger.info(
            "live model silent %.1fs after tool results; nudging it to answer", STALL_NUDGE_SEC
        )
        self._send_note(STALL_NUDGE_NOTE)

    def _send_note(self, note: str) -> None:
        """Tell the model what happened on screen. Notes are in English, so remind it that
        its spoken reply stays in Hinglish (otherwise it tends to switch language and accent)."""
        note += (
            " Reply to the user in Hinglish, in the same Indian accent as before, unless they "
            "asked for English or are speaking Hindi in Devanagari."
        )
        self.queue.send_content(types.Content(role="user", parts=[types.Part(text=note)]))

    def _new_user_input(self) -> None:
        self._last_activity = time.monotonic()
        if self._answered and self._muted_turn_active:
            # Drop the tail of the muted extra turn until Gemini ends it (turn_complete or
            # interrupted); only then does the answer to this new input start.
            self._drop_rest_of_turn = True
            self._agent_partial.clear()
        self._answered = False
        self._muted_logged = False

    async def _flush_user(self, text: str) -> None:
        self._user_partial.clear()
        text = text.strip()
        if not text:
            return
        self._new_user_turn()
        # The recogniser may spell Hinglish in Devanagari: show it in Latin script. The yes/no
        # gate still reads the original words (it matches Devanagari too).
        await self._send(
            {"type": "transcript.final", "speaker": "user", "text": romanize_hinglish(text)}
        )
        await self._apply_user_decision(text, confidence=0.95)

    async def _flush_agent(self, text: str) -> None:
        self._agent_partial.clear()
        text = romanize_hinglish(_META_COMMENT.sub("", text)).strip()
        if not text:
            return
        # Post-LLM DLP on the displayed transcript (audio is protected upstream by the
        # pre-LLM projection: tools never hand this role anything it may not hear).
        scan = await enforce_dlp(text, self.user_ctx, self.container.store, self.session_id)
        await self._send(
            {"type": "transcript.final", "speaker": "agent", "text": scan.sanitized_text}
        )

    async def _apply_user_decision(self, transcript: str, confidence: float) -> None:
        action_id = self.pending_action_id
        if action_id is None:
            await self._maybe_cancel_held_brief(transcript, confidence)
            return
        intent = classify_confirmation_utterance(transcript, confidence=confidence)
        gate = self.container.confirmation_gate
        if intent == "AMBIGUOUS" and is_new_request(transcript):
            # A new question voids the pending proposal (same as barge-in) and closes its card.
            await self._void_pending("new_question")
            return
        try:
            res = await gate.handle_spoken_confirmation(
                action_id=action_id,
                session_id=self.session_id,
                user_ctx=self.user_ctx,
                transcript=transcript,
                confidence=confidence,
            )
        except ConfirmationError:
            self.pending_action_id = None
            self._mark_decided(action_id)
            return
        if res["status"] == "cancelled":
            self.pending_action_id = None
            await self._send(
                {
                    "type": "action.result",
                    "ok": False,
                    "status": "cancelled",
                    "action_id": action_id,
                }
            )
        if res["status"] == "pending":
            # Ambiguous answer: release any waiting execute (it will be refused), then arm a
            # fresh wait so the next execute waits for the user's *next* answer.
            self._mark_decided(action_id)
            self._decided[action_id] = asyncio.Event()
            return
        self._mark_decided(action_id)

    async def _maybe_cancel_held_brief(self, transcript: str, confidence: float) -> None:
        """A clear "no" while a brief is on hold for editing drops it without sending."""
        gate = self.container.confirmation_gate
        held_id = gate.held_brief_id(self.session_id)
        if held_id is None:
            return
        if classify_confirmation_utterance(transcript, confidence=confidence) != "CANCEL":
            return
        if await gate.discard_brief_edit(
            action_id=held_id, session_id=self.session_id, user_ctx=self.user_ctx
        ):
            await self._send(
                {"type": "action.result", "ok": False, "status": "cancelled", "action_id": held_id}
            )

    def _mark_decided(self, action_id: str) -> None:
        ev = self._decided.get(action_id)
        if ev is not None:
            ev.set()

    def _start_turn_clock(self) -> None:
        self._turn_t0 = time.perf_counter()
        self._first_audio_ms = None
        self._transcript_ms = None
        self._tool_marks = {}

    def _since_turn_start(self) -> int | None:
        if self._turn_t0 is None:
            return None
        return max(0, round((time.perf_counter() - self._turn_t0) * 1000))

    def _turn_breakdown(self) -> dict[str, Any]:
        """Where the time to first audio went, in ms after the caller's last voiced audio.

        The server-side VAD silence window is part of that time: Gemini waits that long after
        speech ends before it treats the turn as finished, so it is reported alongside.
        """
        tools = [
            {
                "name": m["name"],
                "start_ms": m["start_ms"],
                "end_ms": m["end_ms"],
                "duration_ms": (m["end_ms"] - m["start_ms"]) if m["end_ms"] is not None else None,
            }
            for m in self._tool_marks.values()
        ]
        tool_ms = sum(t["duration_ms"] or 0 for t in tools)
        silence = getattr(self.container.settings, "live_silence_duration_ms", None)
        return {
            "silence_window_ms": silence,
            "first_transcript_ms": self._transcript_ms,
            "tools": tools,
            "tool_ms_total": tool_ms,
            "first_audio_ms": self._first_audio_ms,
        }

    async def _finish_turn_metrics(self) -> None:
        ttfa = self._first_audio_ms
        breakdown = self._turn_breakdown()
        self._turn_t0 = None
        self._first_audio_ms = None
        self._transcript_ms = None
        self._tool_marks = {}
        if ttfa is None:
            return
        tool_ms = breakdown["tool_ms_total"]
        logger.info("live turn latency breakdown %s", breakdown)
        cost = estimate_turn_cost_inr(
            audio_seconds=20.0, tool_calls=2, provider_mode=self.container.settings.sutra_env
        )
        await self.container.store.record_telemetry_event(
            {
                "session_id": self.session_id,
                "user_role": self.user_ctx.role,
                "language": "live",
                "ttfa_ms": ttfa,
                "barge_in_cancel_ms": None,
                "tool_latency_ms": tool_ms,
                "resolved_onsite": True,
                "estimated_cost_inr": cost,
            }
        )
        await self._send(
            {
                "type": "metrics.turn",
                "turn_id": None,
                "ttfa_ms": ttfa,
                "barge_in_cancel_ms": None,
                "tool_latency_ms": tool_ms,
                "estimated_cost_inr": cost,
                "mode": "gemini_live",
                "breakdown": breakdown,
            }
        )

    async def _send(self, payload: dict[str, Any]) -> None:
        async with self._send_lock:
            await self.ws.send_json(payload)
