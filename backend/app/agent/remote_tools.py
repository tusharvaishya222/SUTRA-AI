"""Tools for the Agent Engine deployment: thin HTTPS proxies to the Cloud Run backend.

Agent Engine is a separate runtime with no database, no mock services and no notion of who
is calling except what ADK hands each tool in ``tool_context``. These proxies forward:
- ``tool_context.user_id``: the end user as Gemini Enterprise / Agent Engine identified them,
- ``tool_context.session.id``: the chat session,
- for ``execute_confirmed_action`` only, the user's own latest message
  (``tool_context.user_content``) so the backend's gate classifies "haan" itself,
to ``POST {SUTRA_BACKEND_URL}/api/agent-tools/{tool}``. The backend resolves the role from its
own directory; neither the agent nor the model can choose one.

ADK leaves the ``tool_context`` parameter out of the function declaration the model sees.
"""

from __future__ import annotations

import os
from typing import Any, Literal

import httpx
from google.adk.tools.tool_context import ToolContext

from app.agent.tools import SutraToolkit


def _user_text(tool_context: ToolContext) -> str | None:
    content = getattr(tool_context, "user_content", None)
    parts = getattr(content, "parts", None) or []
    text = " ".join(p.text for p in parts if getattr(p, "text", None))
    return text.strip() or None


class RemoteSutraTools:
    def __init__(
        self,
        backend_url: str | None = None,
        service_key: str | None = None,
        id_token_audience: str | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.backend_url = (backend_url or os.environ.get("SUTRA_BACKEND_URL", "")).rstrip("/")
        self.service_key = service_key or os.environ.get("SUTRA_AGENT_SERVICE_KEY", "")
        # Set when the Cloud Run service requires IAM (no unauthenticated invocations).
        self.id_token_audience = id_token_audience or os.environ.get(
            "SUTRA_BACKEND_ID_TOKEN_AUDIENCE", ""
        )
        self._client = http_client

    def _headers(self) -> dict[str, str]:
        # Read at call time when not given: Agent Engine injects the secret as an env var in
        # its container, after this object was built and pickled on the deploy machine.
        key = self.service_key or os.environ.get("SUTRA_AGENT_SERVICE_KEY", "")
        headers = {"X-Sutra-Agent-Key": key}
        if self.id_token_audience:
            import google.auth.transport.requests
            import google.oauth2.id_token

            token = google.oauth2.id_token.fetch_id_token(
                google.auth.transport.requests.Request(), self.id_token_audience
            )
            headers["Authorization"] = f"Bearer {token}"
        return headers

    async def _call(
        self,
        tool: str,
        tool_context: ToolContext,
        args: dict[str, Any],
        *,
        with_utterance: bool = False,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "user_id": tool_context.user_id,
            "session_id": tool_context.session.id,
            "args": {k: v for k, v in args.items() if v is not None},
        }
        if with_utterance:
            body["user_utterance"] = _user_text(tool_context)
        url = f"{self.backend_url}/api/agent-tools/{tool}"
        if self._client is not None:
            resp = await self._client.post(url, json=body, headers=self._headers())
        else:
            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.post(url, json=body, headers=self._headers())
        if resp.status_code in (401, 403):
            return {"ok": False, "error": "FORBIDDEN", "message": resp.json().get("detail", "")}
        resp.raise_for_status()
        return resp.json()

    # ---- the seven tools the model sees (same names/params as SutraToolkit) ----

    async def capability_lookup(
        self,
        product: str,
        capability_key: str,
        tool_context: ToolContext,
        auth_mode: str | None = None,
        connector: str | None = None,
        connector_version: str | None = None,
        query: str | None = None,
        tenant_id: str | None = None,
    ) -> dict[str, Any]:
        return await self._call(
            "capability_lookup",
            tool_context,
            {
                "product": product,
                "capability_key": capability_key,
                "auth_mode": auth_mode,
                "connector": connector,
                "connector_version": connector_version,
                "query": query,
                "tenant_id": tenant_id,
            },
        )

    async def tenant_pack_check(
        self, tenant_id: str, connector: str, tool_context: ToolContext
    ) -> dict[str, Any]:
        return await self._call(
            "tenant_pack_check", tool_context, {"tenant_id": tenant_id, "connector": connector}
        )

    async def search_knowledge(
        self, query: str, tool_context: ToolContext, top_k: int = 5
    ) -> dict[str, Any]:
        return await self._call("search_knowledge", tool_context, {"query": query, "top_k": top_k})

    async def scan_repo(
        self,
        query: str,
        tool_context: ToolContext,
        product: str | None = None,
        capability_key: str | None = None,
        auth_mode: str | None = None,
    ) -> dict[str, Any]:
        return await self._call(
            "scan_repo",
            tool_context,
            {
                "query": query,
                "product": product,
                "capability_key": capability_key,
                "auth_mode": auth_mode,
            },
        )

    async def propose_action(
        self,
        action_type: Literal["stage_pack", "send_compat_brief", "create_rfe_ticket"],
        tenant_id: str,
        payload: dict[str, Any],
        readback_text: str,
        tool_context: ToolContext,
    ) -> dict[str, Any]:
        return await self._call(
            "propose_action",
            tool_context,
            {
                "action_type": action_type,
                "tenant_id": tenant_id,
                "payload": payload,
                "readback_text": readback_text,
            },
        )

    async def execute_confirmed_action(
        self, action_id: str, tool_context: ToolContext
    ) -> dict[str, Any]:
        return await self._call(
            "execute_confirmed_action", tool_context, {"action_id": action_id}, with_utterance=True
        )

    async def find_code_owner(
        self, connector_or_path: str, tool_context: ToolContext
    ) -> dict[str, Any]:
        return await self._call(
            "find_code_owner", tool_context, {"connector_or_path": connector_or_path}
        )

    async def save_field_note(
        self,
        product: str,
        connector: str,
        note_text: str,
        tool_context: ToolContext,
        auth_mode: str | None = None,
        capability_key: str = "field_workaround",
    ) -> dict[str, Any]:
        return await self._call(
            "save_field_note",
            tool_context,
            {
                "product": product,
                "connector": connector,
                "note_text": note_text,
                "auth_mode": auth_mode,
                "capability_key": capability_key,
            },
        )

    def as_tool_list(self) -> list[Any]:
        return [getattr(self, name) for name in TOOL_NAMES]


TOOL_NAMES = (
    "capability_lookup",
    "tenant_pack_check",
    "search_knowledge",
    "scan_repo",
    "propose_action",
    "execute_confirmed_action",
    "find_code_owner",
    "save_field_note",
)

# Same descriptions the voice agent's model sees. Set at import, not in as_tool_list: Agent
# Engine unpickles these methods by reference and re-imports this module in its container.
for _name in TOOL_NAMES:
    getattr(RemoteSutraTools, _name).__doc__ = getattr(SutraToolkit, _name).__doc__
