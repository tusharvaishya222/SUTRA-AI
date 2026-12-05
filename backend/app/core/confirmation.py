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


class PayloadMismatchError(ConfirmationError):
    def __init__(self, message: str = "Execution payload does not match confirmed proposal") -> None:
        super().__init__("PAYLOAD_MISMATCH", message, status_code=409)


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
        "nahi", "nahin", "na", "mat", "ruko", "wait", "cancel", "stop", "no", "nope", "dont", "abort",
        "नहीं", "नही", "ना", "मत", "रुको", "रुकिए",
    }
)
_CONDITIONAL_WORDS = frozenset(
    {
        "par", "lekin", "but", "pehle", "puchna", "maybe", "shayad", "baad", "later", "check", "if", "agar",
        "पर", "लेकिन", "मगर", "पहले", "पूछना", "शायद", "बाद", "अगर", "चेक",
    }
)
_POSITIVE_PHRASES = (
    "bhej do", "kar do", "theek hai", "go ahead", "stage karo",
    "भेज दो", "कर दो", "ठीक है", "जी हाँ", "जी हां",
)
_POSITIVE_WORDS = frozenset(
    {
        "haan", "haanji", "ha", "han", "yes", "yep", "confirm", "confirmed", "proceed",
        "हाँ", "हां", "हा", "हाँजी", "हांजी",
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

    tokens = set(normalized.split())

    if any(phrase in normalized for phrase in _NEGATIVE_PHRASES) or (tokens & _NEGATIVE_WORDS):
        return "CANCEL"

    if tokens & _CONDITIONAL_WORDS:
        return "AMBIGUOUS"

    if any(phrase in normalized for phrase in _POSITIVE_PHRASES) or (tokens & _POSITIVE_WORDS):
        return "CONFIRM"

    return "AMBIGUOUS"


class ConfirmationGate:
    """Enforces two-phase read-back confirmation before any mutating action executes."""

    def __init__(self, store: CapabilityStore, ttl_seconds: int = 90) -> None:
        self.store = store
        self.ttl_seconds = ttl_seconds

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
        await self.store.supersede_pending_actions(session_id)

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
