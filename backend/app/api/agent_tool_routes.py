"""Tool endpoint for the Agent Engine deployment (Gemini Enterprise chat surface).

The deployed ADK agent holds no data and no role. Every tool call is forwarded here with
the service key, the end user's id and the ADK session id; this backend resolves the role,
runs the same SutraToolkit the voice path uses, and applies the same confirmation gate.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request, status
from pydantic import BaseModel, Field

from app.agent.tools import SutraToolkit
from app.core.agent_identity import resolve_enterprise_user, verify_agent_service_key
from app.core.auth import AuthError
from app.core.confirmation import ConfirmationError

router = APIRouter(prefix="/api/agent-tools", tags=["agent-tools"])

EXPOSED_TOOLS = frozenset(
    {
        "capability_lookup",
        "tenant_pack_check",
        "search_knowledge",
        "scan_repo",
        "propose_action",
        "execute_confirmed_action",
        "find_code_owner",
        "save_field_note",
    }
)


class AgentToolCall(BaseModel):
    user_id: str = Field(min_length=1)
    session_id: str = Field(min_length=1, max_length=200)
    args: dict[str, Any] = Field(default_factory=dict)
    # The user's own latest message, taken by the agent runtime from ADK's invocation
    # (tool_context.user_content), not from model arguments. Used only to confirm.
    user_utterance: str | None = None


@router.post("/{tool_name}")
async def call_agent_tool(
    tool_name: str,
    body: AgentToolCall,
    request: Request,
    x_sutra_agent_key: str | None = Header(default=None),
) -> dict[str, Any]:
    container = request.app.state.container
    settings = container.settings
    try:
        verify_agent_service_key(x_sutra_agent_key, settings)
    except AuthError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc)) from exc
    try:
        user_ctx = resolve_enterprise_user(body.user_id, settings)
    except (AuthError, ValueError) as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
    if tool_name not in EXPOSED_TOOLS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown tool {tool_name!r}")

    # Namespace chat sessions so they can never address a voice session's proposals.
    session_id = f"ge:{body.session_id}"
    toolkit = SutraToolkit(container=container, user_ctx=user_ctx, session_id=session_id)

    if tool_name == "execute_confirmed_action":
        action_id = str(body.args.get("action_id", ""))
        if body.user_utterance:
            record = await container.store.get_pending_action(action_id)
            if record is not None and record.get("status") == "pending":
                try:
                    await container.confirmation_gate.handle_spoken_confirmation(
                        action_id=action_id,
                        session_id=session_id,
                        user_ctx=user_ctx,
                        transcript=body.user_utterance,
                        confidence=1.0,
                    )
                except ConfirmationError as exc:
                    return {"ok": False, "error": exc.code, "message": str(exc)}
        return await toolkit.execute_confirmed_action(action_id)

    try:
        return await getattr(toolkit, tool_name)(**body.args)
    except TypeError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Bad arguments: {exc}") from exc
