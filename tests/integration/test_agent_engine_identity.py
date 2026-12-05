"""Agent Engine / Gemini Enterprise path: per-user identity, server-side roles, same gate.

The remote ADK tools (what Agent Engine runs) are driven against the real backend app over
ASGI, with a fake ADK ToolContext standing in for what Gemini Enterprise passes per user.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from google.genai import types

from app.adapters.mock.llm_mock import MockLLMProvider
from app.agent.remote_tools import RemoteSutraTools
from app.core.agent_identity import parse_role_map
from app.core.config import Settings
from app.core.container import build_container
from app.main import create_app
from app.seed import seed_database

REPO_ROOT = Path(__file__).resolve().parents[2]
MOCK_DIR = REPO_ROOT / "mock-services"
KEY = "test-agent-key"
ROLE_MAP = (
    "dev@corp.example=core_dev,partner@corp.example=partner_tech,se@corp.example=support_engineer"
)

BRIEF = {
    "tenant_id": "finbank",
    "recipient_email": "ops-team@finbank.example",
    "product": "PostgreSQL 16",
    "connector": "pg-connector",
    "summary_points": ["scram-sha-256 rotation needs pg-connector v3.9; FinBank runs v3.8."],
}


def _load_mock_app():
    name = "sutra_mock_services_agent_engine_test"
    spec = importlib.util.spec_from_file_location(
        name, MOCK_DIR / "app" / "__init__.py", submodule_search_locations=[str(MOCK_DIR / "app")]
    )
    assert spec and spec.loader
    pkg = importlib.util.module_from_spec(spec)
    sys.modules[name] = pkg
    spec.loader.exec_module(pkg)
    main_spec = importlib.util.spec_from_file_location(f"{name}.main", MOCK_DIR / "app" / "main.py")
    assert main_spec and main_spec.loader
    mod = importlib.util.module_from_spec(main_spec)
    sys.modules[f"{name}.main"] = mod
    main_spec.loader.exec_module(mod)
    return mod.create_app(REPO_ROOT / "fixtures" / "synthetic-enterprise")


def ctx(user_id: str, session: str = "chat-1", said: str | None = None):
    content = types.Content(role="user", parts=[types.Part(text=said)]) if said else None
    return SimpleNamespace(
        user_id=user_id, session=SimpleNamespace(id=session), user_content=content
    )


@pytest.fixture
async def env(tmp_path: Path):
    db = tmp_path / "ae.db"
    await seed_database(
        db_path=db,
        repo_dir=REPO_ROOT / ".cache" / "openbao-repo",
        fixtures_dir=REPO_ROOT / "fixtures" / "synthetic-enterprise",
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=_load_mock_app()), base_url="http://mock"
    ) as mock_client:
        container = build_container(
            settings=Settings(
                sutra_env="gcp",
                database_url=str(db),
                agent_service_key=KEY,
                gemini_enterprise_role_map=ROLE_MAP,
            ),
            db_path=db,
            artifact_dir=tmp_path / "artifacts",
            repo_dir=REPO_ROOT / ".cache" / "openbao-repo",
            http_client=mock_client,
            llm_override=MockLLMProvider(),
        )
        app = create_app(container=container)
        await container.store.initialize()
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://backend"
        ) as backend:
            yield SimpleNamespace(
                backend=backend,
                mock=mock_client,
                tools=RemoteSutraTools("http://backend", KEY, http_client=backend),
            )


def test_role_map_parsing_rejects_unknown_roles() -> None:
    assert parse_role_map(" A@x.com = core_dev ; b@x.com=l2_support")["a@x.com"] == "core_dev"
    with pytest.raises(ValueError):
        parse_role_map("a@x.com=admin")


@pytest.mark.integration
async def test_same_question_different_users_get_role_projected_answers(env) -> None:
    dev = await env.tools.capability_lookup(
        "PostgreSQL 16",
        "rotate_password",
        ctx("dev@corp.example"),
        auth_mode="scram-sha-256",
        connector="pg-connector",
    )
    partner = await env.tools.capability_lookup(
        "PostgreSQL 16",
        "rotate_password",
        ctx("partner@corp.example"),
        auth_mode="scram-sha-256",
        connector="pg-connector",
    )
    assert dev["status"] == partner["status"] == "verified"

    def file_lines(res):
        return [c.get("code_provenance", {}).get("file_line") for c in res["capabilities"]]

    assert any(file_lines(dev)), "core_dev should see code provenance"
    assert not any(file_lines(partner)), "partner_tech must not see code provenance"
    assert dev["caveats"] and partner["caveats"] == [], "partner_tech must not see Jira caveats"


@pytest.mark.integration
async def test_unknown_user_and_bad_service_key_are_refused(env) -> None:
    res = await env.tools.capability_lookup(
        "PostgreSQL 16", "rotate_password", ctx("stranger@evil.example")
    )
    assert res["ok"] is False and res["error"] == "FORBIDDEN"
    bad = RemoteSutraTools("http://backend", "wrong", http_client=env.backend)
    res = await bad.search_knowledge("scram", ctx("dev@corp.example"))
    assert res["ok"] is False and res["error"] == "FORBIDDEN"
    r = await env.backend.post(
        "/api/agent-tools/send_compat_brief",
        headers={"X-Sutra-Agent-Key": KEY},
        json={"user_id": "se@corp.example", "session_id": "s", "args": BRIEF},
    )
    assert r.status_code == 404, "direct mutators are not reachable from the agent"


@pytest.mark.integration
async def test_chat_confirmation_uses_users_own_message_not_model(env) -> None:
    se = "se@corp.example"
    prop = await env.tools.propose_action(
        "send_compat_brief",
        "finbank",
        BRIEF,
        "Email the brief to FinBank ops?",
        ctx(se, said="brief bhejo"),
    )
    aid = prop["action_id"]

    # The model calls execute while the user's message was the request itself: refused.
    res = await env.tools.execute_confirmed_action(aid, ctx(se, said="brief bhejo"))
    assert res["ok"] is False and res["error"] == "CONFIRMATION_REQUIRED"
    # A conditional answer is not a yes.
    res = await env.tools.execute_confirmed_action(aid, ctx(se, said="haan par pehle check karo"))
    assert res["ok"] is False
    # Another user cannot confirm this user's proposal, even in the same chat session id.
    res = await env.tools.execute_confirmed_action(aid, ctx("dev@corp.example", said="haan"))
    assert res["ok"] is False
    assert (await env.mock.get("/inspection/state")).json()["sent_briefs_count"] == 0

    res = await env.tools.execute_confirmed_action(aid, ctx(se, said="Haan bhej do"))
    assert res["ok"] is True
    assert (await env.mock.get("/inspection/state")).json()["sent_briefs_count"] == 1
