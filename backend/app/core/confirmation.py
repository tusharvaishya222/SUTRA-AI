"""Server-side Two-Phase Spoken Read-Back Action Confirmation Gate."""

from __future__ import annotations

import hashlib
import json
import unicodedata
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from app.core.acl import assert_permission
from app.core.auth import UserContext
from app.core.dlp import enforce_dlp
from app.ports.stores import CapabilityStore

ActionType = Literal["stage_pack", "send_compat_brief", "create_rfe_ticket"]
ConfirmationIntent = Literal["CONFIRM", "CANCEL", "AMBIGUOUS"]


class ConfirmationError(Exception):
    """Base error for confirmation gate rejections."""

    def __init__(self, code: str, message: str, status_code: int = 403) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


class ConfirmationRequiredError(ConfirmationError):
    def __init__(self, message: str = "Explicit spoken confirmation required") -> None:
        super().__init__("CONFIRMATION_REQUIRED", message, status_code=403)


class ConfirmationForbiddenError(ConfirmationError):
    def __init__(self, message: str = "Confirmation token belongs to another session/user") -> None:
        super().__init__("CONFIRMATION_FORBIDDEN", message, status_code=403)


class ActionExpiredError(ConfirmationError):
    def __init__(self, message: str = "Pending action proposal has expired") -> None:
        super().__init__("ACTION_EXPIRED", message, status_code=410)


class ActionAlreadyExecutedError(ConfirmationError):
    def __init__(self, message: str = "Action has already been executed") -> None:
        super().__init__("ACTION_ALREADY_EXECUTED", message, status_code=409)


class ActionCancelledError(ConfirmationError):
    def __init__(self, message: str = "Action was cancelled or superseded") -> None:
        super().__init__("ACTION_CANCELLED", message, status_code=409)


class BriefEditError(ConfirmationError):
    def __init__(self, message: str) -> None:
        super().__init__("BRIEF_EDIT_INVALID", message, status_code=422)


class PayloadMismatchError(ConfirmationError):
    def __init__(self, message: str = "Execution payload does not match confirmed proposal") -> None:
        super().__init__("PAYLOAD_MISMATCH", message, status_code=409)


BRIEF_EDIT_WINDOW_SEC = 600
BRIEF_MAX_POINTS = 6
BRIEF_MAX_POINT_CHARS = 400


def normalize_citations(value: Any) -> list[str]:
    """Client-brief citations as a list of non-empty strings (models sometimes send one string)."""
    if value is None:
        return []
    items = [value] if isinstance(value, str) else list(value)
    return [str(c).strip() for c in items if str(c).strip()]


def brief_preview(
    action_type: str, payload: dict[str, Any], citations: list[str] | None = None
) -> dict[str, Any] | None:
    """What a client brief proposal will send, for the engineer to check on screen."""
    if action_type != "send_compat_brief":
        return None
    return {
        "recipient_email": payload.get("recipient_email", ""),
        "product": payload.get("product", ""),
        "connector": payload.get("connector", ""),
        "stage_target_version": payload.get("stage_target_version"),
        "summary_points": list(payload.get("summary_points") or []),
        "citations": normalize_citations(
            citations if citations is not None else payload.get("citations_for_brief")
        ),
    }


def canonical_payload_hash(payload: dict[str, Any]) -> str:
    """Compute canonical SHA-256 hash over action arguments."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


_NEGATIVE_PHRASES = (
    "band karo",
    "rehne do",
    "mat bhejo",
    "mat karo",
    "don't",
    "do not",
    # Devanagari
    "रहने दो",
    "बंद करो",
    "मत भेजो",
    "मत करो",
)
_NEGATIVE_WORDS = frozenset(
    {
        "nahi", "nahin", "nai", "mat", "ruko", "wait", "cancel", "stop", "no", "nope", "dont", "abort",
        "नहीं", "नही", "मत", "रुको", "रुकिए", "نہیں",
    }
)
# "na" is "no" when it leads ("na, rehne do"), but an emphatic yes when it trails
# ("bhej do na", "haan na"), so it only counts as a refusal at the start.
_LEADING_NEGATIVES = frozenset({"na", "ना"})
_CONDITIONAL_WORDS = frozenset(
    {
        "par", "lekin", "but", "pehle", "puchna", "maybe", "shayad", "baad", "later", "check", "if", "agar",
        "पर", "लेकिन", "मगर", "पहले", "पूछना", "शायद", "बाद", "अगर", "चेक",
    }
)
# Any approving reply opens the gate; refusals and conditions above still win.
_POSITIVE_PHRASES = (
    "bhej do", "bhejdo", "kar do", "kardo", "theek hai", "thik hai", "theek h", "go ahead",
    "stage karo", "do it", "send it", "sounds good", "of course", "sahi hai", "ho jaye",
    "भेज दो", "कर दो", "ठीक है", "जी हाँ", "जी हां", "सही है",
)
_POSITIVE_WORDS = frozenset(
    {
        "haan", "haanji", "hanji", "haa", "haaa", "ha", "han", "hā", "hāṁ", "ji", "jee",
        "yes", "yeah", "yea", "yep", "yup", "ok", "okay", "okey", "okk", "sure",
        "confirm", "confirmed", "proceed", "approve", "approved", "done",
        "chalo", "bilkul", "zaroor", "zarur", "accha", "acha", "achha", "thik", "theek",
        # Not "bhejo"/"karo": those are how a request is phrased ("brief bhejo"), and the
        # request itself must never count as the approval of what it asked for.
        "perfect",
        "हाँ", "हां", "हा", "हाँजी", "हांजी", "जी", "ओके", "ठीक", "बिल्कुल", "ज़रूर", "जरूर",
        "अच्छा", "चलो", "ہاں", "جی",
    }
)


def _normalize_utterance(transcript: str) -> str:
    """Lowercase + NFC, turning punctuation/symbols into spaces but keeping Devanagari
    vowel signs (category M*), which a plain \\w regex would strip from words like 'हाँ'."""
    text = unicodedata.normalize("NFC", transcript.lower())
    return "".join(
        ch if ch == "'" or not unicodedata.category(ch).startswith(("P", "S")) else " "
        for ch in text
    ).strip()


def is_new_request(transcript: str) -> bool:
    """An unclear answer that is really a new question ("PG 16 ... AcmeBank pe chalega?").
    It should drop the pending card and be answered, not be met with "Haan ya nahi?"."""
    words = _normalize_utterance(transcript).split()
    return "?" in transcript or "؟" in transcript or len(words) > 3


def classify_confirmation_utterance(
    transcript: str,
    confidence: float = 1.0,
) -> ConfirmationIntent:
    """Classify Hinglish/Hindi/English spoken confirmation with strict safety precedence."""
    if confidence < 0.75:
        return "AMBIGUOUS"

    normalized = _normalize_utterance(transcript)
    if not normalized:
        return "AMBIGUOUS"

    words = normalized.split()
    tokens = set(words)

    if (
        any(phrase in normalized for phrase in _NEGATIVE_PHRASES)
        or (tokens & _NEGATIVE_WORDS)
        or words[0] in _LEADING_NEGATIVES
    ):
        return "CANCEL"

    # A question ("accha, AcmeBank pe chalega?") is a new request, never a yes.
    if tokens & _CONDITIONAL_WORDS or "?" in transcript or "؟" in transcript:
        return "AMBIGUOUS"

    if any(phrase in normalized for phrase in _POSITIVE_PHRASES) or (tokens & _POSITIVE_WORDS):
        return "CONFIRM"

    return "AMBIGUOUS"


class ConfirmationGate:
    """Enforces two-phase read-back confirmation before any mutating action executes."""

    def __init__(self, store: CapabilityStore, ttl_seconds: int = 90) -> None:
        self.store = store
        self.ttl_seconds = ttl_seconds
        # Client briefs on hold while the engineer edits them, keyed by the held action_id.
        self._brief_drafts: dict[str, dict[str, Any]] = {}

    async def propose_action(
        self,
        *,
        session_id: str,
        user_ctx: UserContext,
        tenant_id: str,
        action_type: ActionType,
        payload: dict[str, Any],
        readback_text: str,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        assert_permission(user_ctx, action_type)
        if action_type == "send_compat_brief" and payload.get("stage_target_version"):
            assert_permission(user_ctx, "stage_pack")
        payload = dict(payload)
        if action_type in ("stage_pack", "send_compat_brief"):
            # The model sometimes passes the tenant only as the top-level argument. The stored
            # payload must carry it, because execution replays (and re-hashes) this payload.
            named = payload.get("tenant_id")
            if named is not None and str(named).strip().lower() != tenant_id.strip().lower():
                raise PayloadMismatchError("Proposal names two different customers")
            payload["tenant_id"] = tenant_id
        if action_type == "send_compat_brief" and "citations_for_brief" in payload:
            payload["citations_for_brief"] = normalize_citations(payload["citations_for_brief"])
        await self.store.supersede_pending_actions(session_id)
        # A new proposal replaces any brief that was on hold for editing.
        self._brief_drafts = {
            k: v for k, v in self._brief_drafts.items() if v["session_id"] != session_id
        }

        current_time = now or datetime.now(UTC)
        action_id = f"act-{uuid.uuid4().hex[:12]}"
        payload_hash = canonical_payload_hash(payload)
        expires_at = (current_time + timedelta(seconds=self.ttl_seconds)).isoformat()

        record = {
            "action_id": action_id,
            "session_id": session_id,
            "user_id": user_ctx.user_id,
            "tenant_id": tenant_id,
            "action_type": action_type,
            "payload_json": payload,
            "payload_hash": payload_hash,
            "readback_text": readback_text,
            "status": "pending",
            "expires_at": expires_at,
        }
        await self.store.create_pending_action(record)
        await self.store.append_audit_log(
            {
                "session_id": session_id,
                "user_id": user_ctx.user_id,
                "user_role": user_ctx.role,
                "event_type": "action_proposed",
                "details_json": {
                    "action_id": action_id,
                    "action_type": action_type,
                    "tenant_id": tenant_id,
                    "payload_hash": payload_hash,
                },
            }
        )
        return record

    async def _load_pending_for_decision(
        self,
        *,
        action_id: str,
        session_id: str,
        user_ctx: UserContext,
        current_time: datetime,
    ) -> dict[str, Any]:
        record = await self.store.get_pending_action(action_id)
        if record is None:
            raise ConfirmationRequiredError("Unknown confirmation proposal")
        if record["session_id"] != session_id or record["user_id"] != user_ctx.user_id:
            raise ConfirmationForbiddenError()

        status_val = record["status"]
        if status_val == "executed":
            raise ActionAlreadyExecutedError()
        if status_val in ("cancelled", "superseded"):
            raise ActionCancelledError()
        if status_val == "expired" or datetime.fromisoformat(record["expires_at"]) <= current_time:
            await self.store.update_pending_action(action_id, {"status": "expired"})
            raise ActionExpiredError()
        return record

    async def handle_spoken_confirmation(
        self,
        *,
        action_id: str,
        session_id: str,
        user_ctx: UserContext,
        transcript: str,
        confidence: float = 1.0,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        current_time = now or datetime.now(UTC)
        record = await self._load_pending_for_decision(
            action_id=action_id,
            session_id=session_id,
            user_ctx=user_ctx,
            current_time=current_time,
        )
        intent = classify_confirmation_utterance(transcript, confidence=confidence)

        if intent == "CONFIRM":
            await self.store.update_pending_action(
                action_id,
                {
                    "status": "confirmed",
                    "confirmation_transcript": transcript,
                    "confirmed_at": current_time.isoformat(),
                },
            )
            new_status = "confirmed"
        elif intent == "CANCEL":
            await self.store.update_pending_action(
                action_id,
                {
                    "status": "cancelled",
                    "confirmation_transcript": transcript,
                },
            )
            new_status = "cancelled"
        else:
            new_status = "pending"

        await self.store.append_audit_log(
            {
                "session_id": session_id,
                "user_id": user_ctx.user_id,
                "user_role": user_ctx.role,
                "event_type": f"action_decision_{new_status}",
                "details_json": {
                    "action_id": action_id,
                    "intent": intent,
                    "transcript": transcript,
                    "confidence": confidence,
                },
            }
        )
        return {
            "action_id": action_id,
            "action_type": record["action_type"],
            "intent": intent,
            "status": new_status,
        }

    async def handle_ui_confirmation(
        self,
        *,
        action_id: str,
        session_id: str,
        user_ctx: UserContext,
        decision: Literal["confirm", "cancel"],
        now: datetime | None = None,
    ) -> dict[str, Any]:
        transcript = "Haan" if decision == "confirm" else "Nahi"
        return await self.handle_spoken_confirmation(
            action_id=action_id,
            session_id=session_id,
            user_ctx=user_ctx,
            transcript=transcript,
            confidence=1.0,
            now=now,
        )

    async def begin_brief_edit(
        self,
        *,
        action_id: str,
        session_id: str,
        user_ctx: UserContext,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Put a pending client brief on hold so the engineer can edit it.

        The proposal is superseded at once, so no spoken or on-screen "Haan" can send the
        unedited text while the edit is open. finish_brief_edit files a fresh proposal.
        """
        current_time = now or datetime.now(UTC)
        record = await self._load_pending_for_decision(
            action_id=action_id, session_id=session_id, user_ctx=user_ctx, current_time=current_time
        )
        if record["action_type"] != "send_compat_brief":
            raise BriefEditError("Only client briefs can be edited")
        if record["status"] != "pending":
            raise ConfirmationRequiredError("This brief was already approved")
        payload = record["payload_json"]
        if isinstance(payload, str):
            payload = json.loads(payload)
        await self.store.update_pending_action(action_id, {"status": "superseded"})
        self._brief_drafts[action_id] = {
            "session_id": session_id,
            "user_id": user_ctx.user_id,
            "tenant_id": record["tenant_id"],
            "payload": payload,
            "readback_text": record["readback_text"],
            "edit_deadline": current_time + timedelta(seconds=BRIEF_EDIT_WINDOW_SEC),
        }
        await self.store.append_audit_log(
            {
                "session_id": session_id,
                "user_id": user_ctx.user_id,
                "user_role": user_ctx.role,
                "event_type": "brief_edit_started",
                "details_json": {"action_id": action_id},
            }
        )
        return {"action_id": action_id, "payload": payload}

    def held_brief_id(self, session_id: str) -> str | None:
        """The action_id of the brief this session has on hold for editing, if any."""
        for action_id, draft in self._brief_drafts.items():
            if draft["session_id"] == session_id:
                return action_id
        return None

    async def discard_brief_edit(
        self, *, action_id: str, session_id: str, user_ctx: UserContext
    ) -> bool:
        """Drop a held brief without sending it (the user said no while editing)."""
        draft = self._brief_drafts.get(action_id)
        if draft is None or draft["session_id"] != session_id or draft["user_id"] != user_ctx.user_id:
            return False
        self._brief_drafts.pop(action_id, None)
        await self.store.append_audit_log(
            {
                "session_id": session_id,
                "user_id": user_ctx.user_id,
                "user_role": user_ctx.role,
                "event_type": "brief_edit_cancelled",
                "details_json": {"action_id": action_id},
            }
        )
        return True

    async def finish_brief_edit(
        self,
        *,
        action_id: str,
        session_id: str,
        user_ctx: UserContext,
        summary_points: list[str] | None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Close an open edit and file a new proposal for the (possibly edited) brief.

        Only summary_points can change; recipient, tenant, versions and sources are kept
        from the original proposal. Edited points go through the client-brief DLP scan
        first, so the card shows exactly what will be emailed. summary_points=None keeps
        the original text. The new proposal still needs its own "Haan".
        """
        current_time = now or datetime.now(UTC)
        draft = self._brief_drafts.get(action_id)
        if draft is None:
            raise ConfirmationRequiredError("No brief is being edited")
        if draft["session_id"] != session_id or draft["user_id"] != user_ctx.user_id:
            raise ConfirmationForbiddenError()
        if draft["edit_deadline"] <= current_time:
            self._brief_drafts.pop(action_id, None)
            raise ActionExpiredError("The edit window closed; ask Sutra again")

        payload = dict(draft["payload"])
        redacted = False
        edited = summary_points is not None
        if summary_points is not None:
            points = [p.strip() for p in summary_points if isinstance(p, str) and p.strip()]
            if not points:
                raise BriefEditError("The brief needs at least one point")
            if len(points) > BRIEF_MAX_POINTS:
                raise BriefEditError(f"Keep the brief to {BRIEF_MAX_POINTS} points or fewer")
            if any(len(p) > BRIEF_MAX_POINT_CHARS for p in points):
                raise BriefEditError(f"Keep each point under {BRIEF_MAX_POINT_CHARS} characters")
            safe: list[str] = []
            for point in points:
                scan = await enforce_dlp(
                    point, user_ctx, self.store, session_id, is_client_brief=True
                )
                redacted = redacted or scan.blocked
                safe.append(scan.sanitized_text)
            payload["summary_points"] = safe

        self._brief_drafts.pop(action_id, None)
        record = await self.propose_action(
            session_id=session_id,
            user_ctx=user_ctx,
            tenant_id=draft["tenant_id"],
            action_type="send_compat_brief",
            payload=payload,
            readback_text=draft["readback_text"],
            now=current_time,
        )
        await self.store.append_audit_log(
            {
                "session_id": session_id,
                "user_id": user_ctx.user_id,
                "user_role": user_ctx.role,
                "event_type": "brief_edited" if edited else "brief_edit_discarded",
                "details_json": {
                    "previous_action_id": action_id,
                    "action_id": record["action_id"],
                    "redacted": redacted,
                },
            }
        )
        return {**record, "edited": edited, "redacted": redacted}

    async def supersede_on_barge_in(self, *, session_id: str, user_ctx: UserContext) -> int:
        count = await self.store.supersede_pending_actions(session_id)
        if count > 0:
            await self.store.append_audit_log(
                {
                    "session_id": session_id,
                    "user_id": user_ctx.user_id,
                    "user_role": user_ctx.role,
                    "event_type": "action_superseded",
                    "details_json": {"superseded_count": count},
                }
            )
        return count

    async def authorize_and_consume(
        self,
        *,
        confirmation_token: str | None,
        session_id: str,
        user_ctx: UserContext,
        action_type: ActionType,
        payload: dict[str, Any],
        now: datetime | None = None,
    ) -> str:
        """Verify confirmation token, hash, ownership & expiry, and consume atomically."""
        assert_permission(user_ctx, action_type)
        if not confirmation_token:
            raise ConfirmationRequiredError()

        record = await self.store.get_pending_action(confirmation_token)
        if record is None:
            raise ConfirmationRequiredError("Invalid or missing confirmation token")

        if record["session_id"] != session_id or record["user_id"] != user_ctx.user_id:
            raise ConfirmationForbiddenError()

        status_val = record["status"]
        if status_val == "executed":
            raise ActionAlreadyExecutedError()
        if status_val in ("cancelled", "superseded"):
            raise ActionCancelledError()
        if status_val == "expired":
            raise ActionExpiredError()
        if status_val != "confirmed":
            raise ConfirmationRequiredError()

        current_time = now or datetime.now(UTC)
        if datetime.fromisoformat(record["expires_at"]) <= current_time:
            await self.store.update_pending_action(confirmation_token, {"status": "expired"})
            raise ActionExpiredError()

        if record["action_type"] != action_type:
            raise PayloadMismatchError("Action type does not match confirmed proposal")

        expected_hash = canonical_payload_hash(payload)
        if not record["payload_hash"] == expected_hash:
            raise PayloadMismatchError()

        audit_ref = f"aud-exec-{uuid.uuid4().hex[:10]}"
        consumed = await self.store.atomic_mark_action_executed(confirmation_token, audit_ref)
        if not consumed:
            raise ActionAlreadyExecutedError()

        await self.store.append_audit_log(
            {
                "id": audit_ref,
                "session_id": session_id,
                "user_id": user_ctx.user_id,
                "user_role": user_ctx.role,
                "event_type": "action_executed",
                "details_json": {
                    "action_id": confirmation_token,
                    "action_type": action_type,
                    "payload_hash": expected_hash,
                },
            }
        )
        return audit_ref
