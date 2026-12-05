"""Identity for tool calls that arrive from Vertex AI Agent Engine (Gemini Enterprise).

Trust model:
- The deployed agent authenticates as a *service* with ``X-Sutra-Agent-Key``.
- It forwards the end user's id exactly as Gemini Enterprise / Agent Engine gave it to ADK
  (``tool_context.user_id``), never a value the model produced.
- The backend maps that id to a role from its own directory. Unknown users are refused
  unless an explicit least-privilege default role is configured.
"""

from __future__ import annotations

import hmac
from typing import cast

from app.core.auth import VALID_ROLES, AuthError, Role, UserContext
from app.core.config import Settings


def verify_agent_service_key(presented: str | None, settings: Settings) -> None:
    expected = settings.agent_service_key
    if not expected:
        raise AuthError("Agent tool endpoint is disabled (AGENT_SERVICE_KEY not set)")
    if not presented or not hmac.compare_digest(presented.encode(), expected.encode()):
        raise AuthError("Invalid agent service key")


def parse_role_map(raw: str) -> dict[str, Role]:
    """Parse ``"alice@x.com=core_dev, bob@x.com=l2_support"`` (case-insensitive ids)."""
    out: dict[str, Role] = {}
    for item in raw.replace(";", ",").split(","):
        if not item.strip():
            continue
        user, _, role = item.partition("=")
        user, role = user.strip().lower(), role.strip()
        if not user or role not in VALID_ROLES:
            raise ValueError(f"Bad GEMINI_ENTERPRISE_ROLE_MAP entry: {item.strip()!r}")
        out[user] = cast(Role, role)
    return out


def resolve_enterprise_user(user_id: str, settings: Settings) -> UserContext:
    uid = (user_id or "").strip()
    if not uid:
        raise AuthError("Missing end-user identity")
    role = parse_role_map(settings.gemini_enterprise_role_map).get(uid.lower())
    if role is None:
        default = settings.gemini_enterprise_default_role
        if default not in VALID_ROLES:
            raise AuthError(f"User {uid!r} is not in the Sutra role directory")
        role = cast(Role, default)
    return UserContext(
        user_id=uid,
        role=role,
        email=uid if "@" in uid else "",
        auth_source="gemini_enterprise",
    )
