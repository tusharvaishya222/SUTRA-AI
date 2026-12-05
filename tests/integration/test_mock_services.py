"""Integration tests for permanent mock-services FastAPI app & HttpMockEnterpriseClients."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import httpx
import pytest

from app.adapters.mock.action_http_clients import HttpMockEnterpriseClients

REPO_ROOT = Path(__file__).resolve().parents[2]
MOCK_SERVICES_DIR = REPO_ROOT / "mock-services"


def _load_mock_services_app():
    """Load mock-services/app/main.py cleanly without colliding with backend/app."""
    pkg_name = "sutra_mock_services_app"
    init_path = MOCK_SERVICES_DIR / "app" / "__init__.py"
    spec = importlib.util.spec_from_file_location(
        pkg_name,
        init_path,
        submodule_search_locations=[str(MOCK_SERVICES_DIR / "app")],
    )
    assert spec and spec.loader
    pkg = importlib.util.module_from_spec(spec)
    sys.modules[pkg_name] = pkg
    spec.loader.exec_module(pkg)

    main_spec = importlib.util.spec_from_file_location(
        f"{pkg_name}.main", MOCK_SERVICES_DIR / "app" / "main.py"
    )
    assert main_spec and main_spec.loader
    main_mod = importlib.util.module_from_spec(main_spec)
    sys.modules[f"{pkg_name}.main"] = main_mod
    main_spec.loader.exec_module(main_mod)
    return main_mod.create_app(REPO_ROOT / "fixtures" / "synthetic-enterprise")


@pytest.mark.integration
async def test_mock_services_full_lifecycle() -> None:
    mock_app = _load_mock_services_app()
    transport = httpx.ASGITransport(app=mock_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://mock") as raw_client:
        clients = HttpMockEnterpriseClients(base_url="http://mock", client=raw_client)

        finbank = await clients.get_tenant("finbank")
        assert finbank is not None
        assert finbank["pam_version"] == "PAM 5.4"
        assert finbank["installed_packs"]["pg-connector"] == "v3.8"

        caveats = await clients.list_caveats(connector="pg-connector")
        assert any(c["ticket_id"] == "PAM-4821" for c in caveats)

        staged = await clients.stage_pack(
            tenant_id="finbank",
            connector="pg-connector",
            target_version="v3.9",
            idempotency_key="stg-key-1",
        )
        assert staged["status"] == "staged"
        assert staged["target_version"] == "v3.9"

        brief = await clients.send_compat_brief(
            tenant_id="finbank",
            recipient_email="ops-team@finbank.example",
            product="PostgreSQL 16",
            connector="pg-connector",
            summary_points=["Upgrade pg-connector from v3.8 to v3.9 for scram-sha-256"],
            citations=["pg-connector v3.9 release manifest", "Jira PAM-4821"],
            idempotency_key="brf-key-1",
        )
        assert brief["brief_id"].startswith("BRF-")

        rfe = await clients.create_rfe_ticket(
            product="Oracle 19c",
            connector="oracle-connector",
            requested_capability="kerberos_delegation",
            owner_handle="@openbao/openbao-core-committers",
            idempotency_key="rfe-key-1",
        )
        assert rfe["ticket_id"].startswith("RFE-")

        slack = await clients.notify_slack("#db-connectors", "Staged pg-connector v3.9 on FinBank")
        assert slack["channel"] == "#db-connectors"

        inspect_resp = await raw_client.get("/inspection/state")
        assert inspect_resp.status_code == 200
        state = inspect_resp.json()
        assert state["staged_packs_count"] == 1
        assert state["sent_briefs_count"] == 1
        assert state["rfe_tickets_count"] == 1
        assert state["slack_notifications_count"] == 1

        reset_resp = await raw_client.post("/inspection/reset")
        assert reset_resp.status_code == 200
        state_after = (await raw_client.get("/inspection/state")).json()
        assert state_after["staged_packs_count"] == 0
        assert state_after["sent_briefs_count"] == 0
