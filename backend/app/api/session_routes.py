"""Server-issued demo sessions.

The browser asks for a persona; the server checks it against its own allowlist, mints a
unique user id and signs a short-lived token. Every HTTP call and the voice WebSocket use
that token, so the role is never taken from a header or query string the client controls.
"""

from __future__ import annotations

import secrets
import time
from collections import defaultdict, deque
from typing import Any, cast

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel

from app.core.auth import Role, UserContext, issue_session_token

router = APIRouter(prefix="/api", tags=["session"])


class _RateLimiter:
    """Sliding-window counter per key, in memory (one Cloud Run instance, max 1)."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str, limit: int, window_sec: float) -> bool:
        if limit <= 0:
            return True
        now = time.monotonic()
        hits = self._hits[key]
        while hits and now - hits[0] > window_sec:
            hits.popleft()
        if len(hits) >= limit:
            return False
        hits.append(now)
        return True


def client_ip(request: Request) -> str:
    """The caller's IP. Behind Cloud Run's front end the socket peer is Google's proxy, so in
    hosted mode use the right-most X-Forwarded-For entry (the one the front end appended;
    entries to its left can be forged by the client)."""
    settings = request.app.state.container.settings
    if settings.sutra_hosted:
        fwd = request.headers.get("x-forwarded-for", "")
        if fwd.strip():
            return fwd.split(",")[-1].strip()
    return request.client.host if request.client is not None else "unknown"


def _limiter(request: Request, name: str) -> _RateLimiter:
    state = request.app.state
    if not hasattr(state, name):
        setattr(state, name, _RateLimiter())
    return getattr(state, name)


class SessionRequest(BaseModel):
    role: str = "support_engineer"


@router.post("/session")
async def create_session(body: SessionRequest, request: Request) -> dict[str, Any]:
    settings = request.app.state.container.settings
    if not _limiter(request, "session_requests").allow(
        client_ip(request), settings.session_requests_per_min, 60
    ):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "too_many_session_requests")
    personas = {p.strip() for p in settings.demo_personas.split(",") if p.strip()}
    if body.role not in personas:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "persona_not_allowed")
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
