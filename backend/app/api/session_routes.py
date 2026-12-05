"""Server-issued demo sessions.

The browser asks for a persona; the server checks it against its own allowlist, mints a
unique user id and signs a short-lived token. Every HTTP call and the voice WebSocket use
that token, so the role is never taken from a header or query string the client controls.
"""

from __future__ import annotations

import hmac
import secrets
from typing import Any, cast

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel

from app.core.auth import Role, UserContext, issue_session_token

router = APIRouter(prefix="/api", tags=["session"])

LOOPBACK = {"127.0.0.1", "::1", "localhost"}


class SessionRequest(BaseModel):
    role: str = "support_engineer"
    access_code: str | None = None


def _check_access(request: Request, presented: str | None) -> None:
    settings = request.app.state.container.settings
    if settings.sutra_env == "mock":
        return
    expected = settings.demo_access_code
    if expected:
        if presented and hmac.compare_digest(presented.encode(), expected.encode()):
            return
    elif request.client is not None and request.client.host in LOOPBACK:
        return  # local development with real Gemini, no code configured
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "access_code_required")


@router.post("/session")
async def create_session(body: SessionRequest, request: Request) -> dict[str, Any]:
    settings = request.app.state.container.settings
    personas = {p.strip() for p in settings.demo_personas.split(",") if p.strip()}
    if body.role not in personas:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "persona_not_allowed")
    _check_access(request, body.access_code)
    user_ctx = UserContext(
        user_id=f"reviewer-{secrets.token_hex(4)}", role=cast(Role, body.role), auth_source="jwt"
    )
    token = issue_session_token(
        user_ctx, settings.sutra_jwt_secret, ttl_seconds=settings.session_ttl_seconds
    )
    return {
        "token": token,
        "user_id": user_ctx.user_id,
        "role": user_ctx.role,
        "expires_in": settings.session_ttl_seconds,
    }
