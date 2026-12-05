"""Integration tests for the 2-way learn loop and Console RBAC governance APIs."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from app.agent.tools import SutraToolkit
from app.core.auth import UserContext
from app.core.config import Settings
from app.core.container import build_container
from app.main import create_app
from app.seed import seed_database

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.integration
async def test_two_way_learn_loop_and_console_rbac(tmp_path: Path) -> None:
    db_file = tmp_path / "learn.db"
    await seed_database(
        db_path=db_file,
        repo_dir=REPO_ROOT / ".cache" / "openbao-repo",
        fixtures_dir=REPO_ROOT / "fixtures" / "synthetic-enterprise",
    )

    container = build_container(
        settings=Settings(sutra_env="mock", database_url=str(db_file)),
        db_path=db_file,
        artifact_dir=tmp_path / "artifacts",
        repo_dir=REPO_ROOT / ".cache" / "openbao-repo",
    )
    await container.knowledge_builder.index_approved_knowledge()
    app = create_app(container=container)

    support_ctx = UserContext(user_id="se-1", role="support_engineer")
    toolkit = SutraToolkit(container=container, user_ctx=support_ctx, session_id="sess-learn")

    # 1. Support engineer saves spoken field note -> pending in review_queue (NOT live yet)
    saved = await toolkit.save_field_note(
        product="PostgreSQL 16",
        connector="pg-connector",
        capability_key="ca_bundle_workaround",
        auth_mode="tls_verify_full",
        note_text="FinBank PG 16 TLS verify-full requires ca_bundle_pem on PAM 5.4.",
    )
    assert saved["status"] == "pending"
    review_id = saved["review_id"]

    before_approve = await toolkit.capability_lookup(
        "PostgreSQL 16", "ca_bundle_workaround", "tls_verify_full"
    )
    assert before_approve["status"] == "unverified"

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://api"
    ) as client:
        # 2. Console RBAC enforcement
        sup_headers = {"X-Sutra-Demo-Role": "support_engineer"}
        dev_headers = {"X-Sutra-Demo-Role": "core_dev"}
        lead_headers = {"X-Sutra-Demo-Role": "security_lead", "X-Sutra-Demo-User": "lead-rahul"}

        # Support cannot view drift or approve reviews, and sees no code provenance
        assert (await client.get("/api/console/drift", headers=sup_headers)).status_code == 403
        assert (
            await client.post(f"/api/console/review-queue/{review_id}/approve", headers=sup_headers)
        ).status_code == 403
        caps_sup = (await client.get("/api/console/capabilities", headers=sup_headers)).json()
        assert all("code_provenance" not in item for item in caps_sup["items"])

        # Core dev CAN view drift & fix doc, CANNOT ignore or approve reviews
        drift_dev = await client.get("/api/console/drift", headers=dev_headers)
        assert drift_dev.status_code == 200
        alert_id = drift_dev.json()["items"][0]["id"]
        assert (
            await client.post(f"/api/console/drift/{alert_id}/ignore", headers=dev_headers)
        ).status_code == 403
        assert (
            await client.post(f"/api/console/review-queue/{review_id}/approve", headers=dev_headers)
        ).status_code == 403
        fix_resp = await client.post(f"/api/console/drift/{alert_id}/fix", headers=dev_headers)
        assert fix_resp.status_code == 200
        assert fix_resp.json()["status"] == "doc_fixed"

        # 3. Security Lead approves field note -> promotes immediately to live Capability Graph!
        approve_resp = await client.post(
            f"/api/console/review-queue/{review_id}/approve", headers=lead_headers
        )
        assert approve_resp.status_code == 200
        assert approve_resp.json()["item"]["status"] == "approved"

        after_approve = await toolkit.capability_lookup(
            "PostgreSQL 16", "ca_bundle_workaround", "tls_verify_full"
        )
        assert after_approve["status"] == "verified"

        metrics = (await client.get("/api/console/metrics", headers=sup_headers)).json()
        assert metrics["languages_supported"] == 6
        # No voice turns in this test: unmeasured cost is reported as None, not a target value.
        assert metrics["avg_cost_inr"] is None or metrics["avg_cost_inr"] <= 5.0
