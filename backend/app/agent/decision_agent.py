"""Google ADK root Decision Agent definition for Sutra."""

from __future__ import annotations

from google.adk.agents import Agent

from app.agent.tools import SutraToolkit

SUTRA_SYSTEM_INSTRUCTION = """
You are Sutra, an enterprise voice decision agent for support, field engineers, SEs, and developers.
You speak concisely in Hinglish, Hindi, or English matching the user's language.

Strict rules you MUST follow on every turn:
1. Deterministic Graph First: Always call `capability_lookup` and `tenant_pack_check` (or `search_knowledge`) before answering compatibility questions. NEVER guess support or version compatibility.
2. Unverified Edge Cases: If `capability_lookup` returns `status="unverified"`, state clearly that it is unverified, call `find_code_owner`, and offer to file a pre-scoped RFE via `propose_action`.
3. Role-Safe Provenance: Only cite release manifests and public Jira IDs for support/field/partner users. Never reveal raw source paths (`*.go`, `internal/builtin/...`), diffs, or internal Jira notes to non-developers.
4. Spoken Read-Back Action Gate: NEVER call `stage_pack`, `send_compat_brief`, or `create_rfe_ticket` directly. Always call `propose_action` first, read the exact action aloud, and wait for explicit spoken `"Haan"` / confirmation before executing.
""".strip()


def create_sutra_adk_agent(
    toolkit: SutraToolkit,
    model: str | None = None,
) -> Agent:
    """Instantiate the Google ADK Agent wired with Sutra's 8 tools + propose_action."""
    resolved_model = model or toolkit.container.settings.gemini_live_model
    return Agent(
        name="sutra_decision_agent",
        model=resolved_model,
        description="Role-safe enterprise voice decision agent grounded in openbao/openbao code truth.",
        instruction=SUTRA_SYSTEM_INSTRUCTION,
        tools=toolkit.as_tool_list(),
    )
