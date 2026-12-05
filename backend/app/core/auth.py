"""Server-side authentication, 6-role RBAC identity context, and HMAC session tokens."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Annotated, Literal, cast

from fastapi import Depends, Header, HTTPException, Request, status

from app.core.config import Settings, get_settings

Role = Literal[
    "support_engineer",
    "field_se",
    "partner_tech",
    "l2_support",
    "core_dev",
    "security_lead",
]

VALID_ROLES: frozenset[str] = frozenset(
    {
        "support_engineer",
        "field_se",
        "partner_tech",
        "l2_support",
        "core_dev",
        "security_lead",
    }
)

DEV_ROLES: frozenset[str] = frozenset({"core_dev", "security_lead"})


class AuthError(Exception):
    """Raised when authentication credentials are missing, expired, or invalid."""


@dataclass(frozen=True)
class UserContext:
    """Immutable server-verified identity context (never sourced from LLM tool args)."""

    user_id: str
    role: Role
    tenant_scope: str | None = None
    email: str = ""
    auth_source: Literal["jwt", "demo_token", "gemini_enterprise"] = "jwt"

    @property
    def can_view_code_provenance(self) -> bool:
        return self.role in DEV_ROLES

    @property
    def can_view_jira_public(self) -> bool:
        return self.role != "partner_tech"

    @property
    def can_view_drift_summary(self) -> bool:
        return self.role in DEV_ROLES or self.role == "l2_support"

    @property
    def can_view_drift_details(self) -> bool:
        return self.role in DEV_ROLES

    @property
    def can_approve_review(self) -> bool:
        return self.role == "security_lead"

    @property
    def can_stage_pack(self) -> bool:
        return self.role != "partner_tech"

    @property
    def can_send_brief(self) -> bool:
        return True


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def issue_session_token(
    user_ctx: UserContext,
    secret: str,
    ttl_seconds: int = 3600,
    now_ts: int | None = None,
) -> str:
    """Issue an HMAC-SHA256 signed session token encoding UserContext."""
    issued_at = int(time.time()) if now_ts is None else now_ts
    payload = {
        "sub": user_ctx.user_id,
        "role": user_ctx.role,
        "tenant_scope": user_ctx.tenant_scope,
        "email": user_ctx.email,
        "auth_source": user_ctx.auth_source,
        "iat": issued_at,
        "exp": issued_at + ttl_seconds,
    }
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = _b64url_encode(raw)
    sig = hmac.new(secret.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{payload_b64}.{_b64url_encode(sig)}"


def verify_session_token(
    token: str,
    secret: str,
    now_ts: int | None = None,
) -> UserContext:
    """Verify signature, expiry, and role on a signed session token."""
    if "." not in token:
        raise AuthError("Malformed session token")
    parts = token.split(".")
    if len(parts) != 2:
        raise AuthError("Malformed session token")
    payload_b64, sig_b64 = parts

    expected_sig = hmac.new(
        secret.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256
    ).digest()
    try:
        actual_sig = _b64url_decode(sig_b64)
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except Exception as exc:
        raise AuthError("Corrupt session token") from exc

    if not hmac.compare_digest(actual_sig, expected_sig):
        raise AuthError("Invalid token signature")

    current_ts = int(time.time()) if now_ts is None else now_ts
    if int(payload.get("exp", 0)) <= current_ts:
        raise AuthError("Session token expired")

    role = payload.get("role")
    if role not in VALID_ROLES:
        raise AuthError(f"Unsupported role: {role}")

    user_id = payload.get("sub")
    if not isinstance(user_id, str) or not user_id.strip():
        raise AuthError("Missing token subject")

    auth_source = payload.get("auth_source", "jwt")
    if auth_source not in ("jwt", "demo_token", "gemini_enterprise"):
        auth_source = "jwt"

    return UserContext(
        user_id=user_id,
        role=cast(Role, role),
        tenant_scope=payload.get("tenant_scope"),
        email=payload.get("email", ""),
        auth_source=auth_source,
    )


def resolve_user_context(
    *,
    authorization: str | None = None,
    demo_role: str | None = None,
    demo_user_id: str | None = None,
    settings: Settings | None = None,
) -> UserContext:
    """Resolve UserContext from Bearer token or mock-only demo headers."""
    cfg = settings or get_settings()
    if authorization and authorization.startswith("Bearer "):
        token = authorization[len("Bearer ") :].strip()
        return verify_session_token(token, cfg.sutra_jwt_secret)

    if cfg.sutra_env == "mock" and demo_role in VALID_ROLES:
        return UserContext(
            user_id=demo_user_id or f"demo-{demo_role}",
            role=cast(Role, demo_role),
            auth_source="demo_token",
        )

    raise AuthError("Valid authentication credentials required")


def _app_settings(request: Request) -> Settings:
    """The running app's settings (same source the WebSocket uses), not a process global."""
    container = getattr(request.app.state, "container", None)
    return container.settings if container is not None else get_settings()


def get_current_user(
    settings: Annotated[Settings, Depends(_app_settings)],
    authorization: str | None = Header(default=None),
    x_sutra_demo_role: str | None = Header(default=None),
    x_sutra_demo_user: str | None = Header(default=None),
) -> UserContext:
    """FastAPI dependency returning verified UserContext or raising 401."""
    try:
        return resolve_user_context(
            authorization=authorization,
            demo_role=x_sutra_demo_role,
            demo_user_id=x_sutra_demo_user,
            settings=settings,
        )
    except AuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
        ) from exc
