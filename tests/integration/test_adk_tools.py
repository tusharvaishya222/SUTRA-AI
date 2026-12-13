"""Integration tests for all 8 ADK tools, Sutra Decision Agent, and confirmation gates."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import httpx
import pytest
from google.adk.agents import Agent

from app.agent.decision_agent import create_sutra_adk_agent
from app.agent.tools import SutraToolkit
from app.core.auth import UserContext
from app.core.config import Settings
from app.core.container import build_container
from app.main import create_app
from app.seed import seed_database

REPO_ROOT = Path(__file__).resolve().parents[2]
MOCK_SERVICES_DIR = REPO_ROOT / "mock-services"


def _load_mock_app():
    pkg_name = "sutra_mock_services_adk_test"
    spec = importlib.util.spec_from_file_location(
        pkg_name,
        MOCK_SERVICES_DIR / "app" / "__init__.py",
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
async def test_adk_agent_and_all_8_tools_end_to_end(tmp_path: Path) -> None:
    db_file = tmp_path / "adk.db"
    await seed_database(
        db_path=db_file,
        repo_dir=REPO_ROOT / ".cache" / "openbao-repo",
        fixtures_dir=REPO_ROOT / "fixtures" / "synthetic-enterprise",
    )

    mock_app = _load_mock_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=mock_app), base_url="http://mock"
    ) as mock_client:
        container = build_container(
            settings=Settings(sutra_env="mock", database_url=str(db_file)),
            db_path=db_file,
            artifact_dir=tmp_path / "artifacts",
            repo_dir=REPO_ROOT / ".cache" / "openbao-repo",
            http_client=mock_client,
        )
        await container.knowledge_builder.index_approved_knowledge()

        support_ctx = UserContext(user_id="se-finbank", role="support_engineer")
        dev_ctx = UserContext(user_id="dev-1", role="core_dev")

        support_kit = SutraToolkit(container=container, user_ctx=support_ctx, session_id="sess-1")
        dev_kit = SutraToolkit(container=container, user_ctx=dev_ctx, session_id="sess-dev")

        # 1. The model sees 8 tools: reads + repo scan + propose/execute. The three mutators
        #    (stage_pack, send_compat_brief, create_rfe_ticket) are not exposed directly.
        adk_agent = create_sutra_adk_agent(support_kit)
        assert isinstance(adk_agent, Agent)
        names = {t.__name__ for t in adk_agent.tools}
        assert len(names) == 8 and "execute_confirmed_action" in names and "scan_repo" in names
        assert not names & {"stage_pack", "send_compat_brief", "create_rfe_ticket"}

        # 2. capability_lookup & scan_repo: support gets role-safe summary only; dev gets file:line
        sup_lookup = await support_kit.capability_lookup(
            "PostgreSQL 16", "rotate_password", "scram-sha-256"
        )
        assert sup_lookup["status"] == "verified"
        assert sup_lookup["latest_supported_version"] == "v3.9"
        assert all("code_provenance" not in c for c in sup_lookup["capabilities"])
        assert all("internal_notes" not in cav for cav in sup_lookup["caveats"])
        assert "code_matches" not in sup_lookup["repo_scan"]

        dev_lookup = await dev_kit.capability_lookup(
            "PostgreSQL 16", "rotate_password", "scram-sha-256"
        )
        assert dev_lookup["capabilities"][0]["code_provenance"]["file"].endswith("scram.go")
        assert dev_lookup["repo_scan"]["evidence_found"] is True
        assert any("scram" in m["file_line"] for m in dev_lookup["repo_scan"]["code_matches"])

        sup_scan = await support_kit.scan_repo("scram-sha-256", product="PostgreSQL 16")
        assert sup_scan["evidence_found"] is True
        assert "code_matches" not in sup_scan and "doc_matches" not in sup_scan
        dev_scan = await dev_kit.scan_repo("scram-sha-256", product="PostgreSQL 16")
        assert dev_scan["evidence_found"] is True
        assert any(":" in m["file_line"] for m in dev_scan["code_matches"])

        # Unknown combo -> unverified (never guesses)
        unverified = await support_kit.capability_lookup("CockroachDB 24", "rotate_password", "fips")
        assert unverified["status"] == "unverified"
        assert "Compatibility is unknown" in unverified["message"]
        assert "could not be verified" in unverified["message"]

        # 3. tenant_pack_check -> FinBank on v3.8
        tenant = await support_kit.tenant_pack_check("finbank", "pg-connector")
        assert tenant["ok"] is True
        assert tenant["installed_version"] == "v3.8"

        # 4. search_knowledge cross-lingual Hinglish query
        search_res = await support_kit.search_knowledge("PG 16 scram rotation chalega")
        assert len(search_res["hits"]) > 0

        # 5. Direct unconfirmed mutating calls MUST be blocked
        blocked_stage = await support_kit.stage_pack("finbank", "pg-connector", "v3.9")
        assert blocked_stage["ok"] is False
        assert blocked_stage["error"] == "CONFIRMATION_REQUIRED"

        blocked_brief = await support_kit.send_compat_brief(
            "finbank", "ops@finbank.example", "PostgreSQL 16", "pg-connector", ["Upgrade to v3.9"]
        )
        assert blocked_brief["ok"] is False
        assert blocked_brief["error"] == "CONFIRMATION_REQUIRED"

        # 6. Confirmed stage_pack + send_compat_brief + /api/briefs/{id} retrieval
        stage_prop = await support_kit.propose_action(
            action_type="stage_pack",
            tenant_id="finbank",
            payload={"tenant_id": "finbank", "connector": "pg-connector", "target_version": "v3.9"},
            readback_text="FinBank-Staging par pg-connector v3.9 stage karun?",
        )
        await container.confirmation_gate.handle_spoken_confirmation(
            action_id=stage_prop["action_id"],
            session_id="sess-1",
            user_ctx=support_ctx,
            transcript="Haan",
        )
        staged = await support_kit.stage_pack(
            "finbank", "pg-connector", "v3.9", confirmation_token=stage_prop["action_id"]
        )
        assert staged["ok"] is True
        assert staged["receipt"]["status"] == "staged"

        brief_prop = await support_kit.propose_action(
            action_type="send_compat_brief",
            tenant_id="finbank",
            payload={
                "tenant_id": "finbank",
                "recipient_email": "ops@finbank.example",
                "product": "PostgreSQL 16",
                "connector": "pg-connector",
                "summary_points": ["PG 16 scram-sha-256 requires pg-connector v3.9 (see scram.go:42)"],
                # Sources are part of what the user approves, so they are proposed up front.
                "citations_for_brief": ["pg-connector v3.9 release manifest", "Jira PAM-4821"],
            },
            readback_text="Verified compatibility brief FinBank ko bhejun?",
        )
        await container.confirmation_gate.handle_spoken_confirmation(
            action_id=brief_prop["action_id"],
            session_id="sess-1",
            user_ctx=support_ctx,
            transcript="Haan bhej do",
        )
        brief_res = await support_kit.send_compat_brief(
            tenant_id="finbank",
            recipient_email="ops@finbank.example",
            product="PostgreSQL 16",
            connector="pg-connector",
            summary_points=["PG 16 scram-sha-256 requires pg-connector v3.9 (see scram.go:42)"],
            citations=["pg-connector v3.9 release manifest", "Jira PAM-4821"],
            confirmation_token=brief_prop["action_id"],
        )
        assert brief_res["ok"] is True
        # Ensure DLP scrubbed scram.go:42 from the client brief!
        assert "scram.go" not in brief_res["brief"]["summary_points"][0]

        api_app = create_app(container=container)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=api_app), base_url="http://api"
        ) as api_client:
            fetched_brief = await api_client.get(f"/api/briefs/{brief_res['brief_id']}")
            assert fetched_brief.status_code == 200
            assert "scram.go" not in fetched_brief.json()["summary_points"][0]

        # 7. find_code_owner + confirmed create_rfe_ticket
        owner = await support_kit.find_code_owner("pg-connector")
        assert owner["primary_owner"] == "@openbao/openbao-org-maintainers"
        rfe_prop = await support_kit.propose_action(
            action_type="create_rfe_ticket",
            tenant_id="finbank",
            payload={
                "product": "CockroachDB 24",
                "connector": "pg-connector",
                "requested_capability": "kerberos_fips",
                "owner_handle": owner["primary_owner"],
            },
            readback_text="RFE ticket file karun?",
        )
        await container.confirmation_gate.handle_spoken_confirmation(
            action_id=rfe_prop["action_id"],
            session_id="sess-1",
            user_ctx=support_ctx,
            transcript="Yes",
        )
        rfe_res = await support_kit.create_rfe_ticket(
            "CockroachDB 24",
            "pg-connector",
            "kerberos_fips",
            owner["primary_owner"],
            confirmation_token=rfe_prop["action_id"],
        )
        assert rfe_res["ok"] is True
        assert rfe_res["ticket"]["ticket_id"].startswith("RFE-")


@pytest.mark.integration
async def test_generic_auth_mode_means_not_specified(tmp_path: Path) -> None:
    """13 Dec live run: "default login method" reached the tool as auth_mode="default" and a
    supported MySQL 8 rotation came back unverified. A generic mode now means "not specified";
    a real but uncatalogued mode stays exact, so it is still reported as unverified."""
    db_file = tmp_path / "generic.db"
    await seed_database(
        db_path=db_file,
        repo_dir=REPO_ROOT / ".cache" / "openbao-repo",
        fixtures_dir=REPO_ROOT / "fixtures" / "synthetic-enterprise",
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=_load_mock_app()), base_url="http://mock"
    ) as mock_client:
        container = build_container(
            settings=Settings(sutra_env="mock", database_url=str(db_file)),
            db_path=db_file,
            artifact_dir=tmp_path / "artifacts",
            repo_dir=REPO_ROOT / ".cache" / "openbao-repo",
            http_client=mock_client,
        )
        kit = SutraToolkit(
            container=container,
            user_ctx=UserContext(user_id="se-1", role="support_engineer"),
            session_id="sess-generic",
        )

        for mode in ("default", "Default", "unknown", ""):
            mysql = await kit.capability_lookup("MySQL 8", "rotate_password", mode)
            assert mysql["status"] == "verified", mode
            assert mysql["latest_supported_version"] == "v3.9"

        reconcile = await kit.capability_lookup("PostgreSQL 16", "reconcile_out_of_sync", "default")
        assert reconcile["status"] == "verified"

        # A named auth mode with no catalog row is not widened into a "supported" answer.
        scram_reconcile = await kit.capability_lookup(
            "PostgreSQL 16", "reconcile_out_of_sync", "scram-sha-256"
        )
        assert scram_reconcile["status"] != "verified"


async def _seeded_kit(tmp_path: Path, mock_client: httpx.AsyncClient, session_id: str):
    db_file = tmp_path / f"{session_id}.db"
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
        http_client=mock_client,
    )
    kit = SutraToolkit(
        container=container,
        user_ctx=UserContext(user_id="se-1", role="support_engineer"),
        session_id=session_id,
    )
    return container, kit


@pytest.mark.integration
async def test_tenant_fit_says_whether_the_installed_pack_already_works(tmp_path: Path) -> None:
    """13 Dec mic run: FinBank is on pg-connector v3.8, re-sync works from v3.8, and Gemini
    still said "v3.8 ya upar chahiye" and offered a brief. The server now decides."""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=_load_mock_app()), base_url="http://mock"
    ) as mock_client:
        _, kit = await _seeded_kit(tmp_path, mock_client, "sess-fit")

        resync = await kit.capability_lookup(
            "PostgreSQL 16", "reconcile_out_of_sync", tenant_id="finbank"
        )
        fit = resync["tenant_fit"]
        assert fit["installed_version"] == "v3.8"
        assert fit["already_supported"] is True and fit["upgrade_needed"] is False
        assert "No upgrade is needed" in fit["verdict"]

        scram = await kit.capability_lookup(
            "PostgreSQL 16", "rotate_password", "scram-sha-256", tenant_id="finbank"
        )
        assert scram["tenant_fit"]["already_supported"] is False
        assert scram["tenant_fit"]["upgrade_needed"] is True
        assert scram["tenant_fit"]["required_version"] == "v3.9"

        # MetroTel has no mysql-connector: neither "works" nor "upgrade".
        mysql = await kit.capability_lookup("MySQL 8", "rotate_password", tenant_id="metrotel")
        assert mysql["tenant_fit"]["installed_version"] is None
        assert mysql["tenant_fit"]["already_supported"] is False
        assert mysql["tenant_fit"]["upgrade_needed"] is False

        # No tenant named, or nothing verified: no verdict.
        assert "tenant_fit" not in await kit.capability_lookup(
            "PostgreSQL 16", "reconcile_out_of_sync"
        )
        unverified = await kit.capability_lookup(
            "MongoDB 7", "rotate_password", tenant_id="finbank"
        )
        assert unverified["status"] != "verified" and "tenant_fit" not in unverified


@pytest.mark.integration
async def test_client_brief_points_are_english_on_a_hinglish_call(tmp_path: Path) -> None:
    """The engineer edits and emails the brief, so its points are English; a Hinglish (or
    Devanagari) point from the model is replaced with English built from the proposal."""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=_load_mock_app()), base_url="http://mock"
    ) as mock_client:
        container, kit = await _seeded_kit(tmp_path, mock_client, "sess-brief-lang")

        async def proposed_points(points: list[str]) -> list[str]:
            prop = await kit.propose_action(
                action_type="send_compat_brief",
                tenant_id="metrotel",
                payload={
                    "tenant_id": "metrotel",
                    "recipient_email": "ops@metrotel.example",
                    "product": "Linux SSH",
                    "connector": "ssh-connector",
                    "stage_target_version": "v3.7",
                    "summary_points": points,
                },
                readback_text="MetroTel ko v3.7 ka brief bhej dun?",
            )
            assert prop["ok"], prop
            record = await container.store.get_pending_action(prop["action_id"])
            payload = record["payload_json"]
            if isinstance(payload, str):
                payload = json.loads(payload)
            return payload["summary_points"]

        hinglish = await proposed_points(
            [
                "ED25519 SSH rotation ke liye ssh-connector v3.7 chahiye.",
                "Aapke pass abhi v3.6 hai.",
            ]
        )
        assert hinglish[0].startswith("The requested Linux SSH capability is supported from")
        assert "ssh-connector v3.7" in hinglish[0] and "staging" in hinglish[1]

        devanagari = await proposed_points(["ssh-connector v3.7 चाहिए"])
        assert devanagari[0].startswith("The requested Linux SSH capability")

        english = [
            "ED25519 SSH key rotation requires ssh-connector v3.7.",
            "MetroTel currently runs v3.6; we recommend upgrading in staging first.",
        ]
        assert await proposed_points(english) == english


@pytest.mark.integration
async def test_auth_mode_carried_over_from_an_earlier_question_is_dropped(
    tmp_path: Path,
) -> None:
    """13 Dec mic run: case 1's scram-sha-256 came back on case 9's Postgres re-sync question,
    which never named it, and a supported re-sync read as "can't verify"."""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=_load_mock_app()), base_url="http://mock"
    ) as mock_client:
        _, kit = await _seeded_kit(tmp_path, mock_client, "sess-carry")

        first = await kit.capability_lookup("PostgreSQL 16", "rotate_password", "scram-sha-256")
        assert first["status"] == "verified"

        later = await kit.capability_lookup(
            "PostgreSQL 16", "reconcile_out_of_sync", "scram-sha-256", tenant_id="finbank"
        )
        assert later["status"] == "verified"
        assert "earlier question" in later["auth_mode_ignored"]
        assert later["tenant_fit"]["already_supported"] is True

        # A mode only ever asked for this one question stays exact, even when repeated.
        for _ in range(2):
            fips = await kit.capability_lookup("Oracle 19c", "reconcile_out_of_sync", "fips")
            assert fips["status"] != "verified"
            assert "auth_mode_ignored" not in fips


@pytest.mark.integration
async def test_tenant_fit_names_a_workaround_on_the_installed_version(tmp_path: Path) -> None:
    """13 Dec mic run: asked for a "jugaad", Gemini said it could not verify, though
    PAM-4655's workaround for MetroTel's v3.7 was in the result."""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=_load_mock_app()), base_url="http://mock"
    ) as mock_client:
        _, kit = await _seeded_kit(tmp_path, mock_client, "sess-workaround")

        cassandra = await kit.capability_lookup(
            "Cassandra", "rotate_password", "tls_verify", tenant_id="metrotel"
        )
        fit = cassandra["tenant_fit"]
        assert fit["upgrade_needed"] is True
        assert [w["ticket"] for w in fit["workarounds_on_installed"]] == ["Jira PAM-4655 (mock)"]
        assert "tls_server_name" in fit["verdict"]

        # PAM-4821 is fixed in v3.9, not a workaround: FinBank's SCRAM verdict has none.
        scram = await kit.capability_lookup(
            "PostgreSQL 16", "rotate_password", "scram-sha-256", tenant_id="finbank"
        )
        assert "workarounds_on_installed" not in scram["tenant_fit"]


@pytest.mark.integration
async def test_upgrade_offer_is_refused_when_the_installed_pack_already_works(
    tmp_path: Path,
) -> None:
    """13 Dec mic run: Sutra said FinBank's re-sync already works on v3.8, then proposed a
    client brief saying re-sync "requires v3.9". The server refuses that proposal."""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=_load_mock_app()), base_url="http://mock"
    ) as mock_client:
        _, kit = await _seeded_kit(tmp_path, mock_client, "sess-already")
        brief = {
            "tenant_id": "finbank",
            "recipient_email": "ops@finbank.example",
            "product": "PostgreSQL 16",
            "connector": "pg-connector",
            "stage_target_version": "v3.9",
            "summary_points": ["Out-of-sync reconciliation requires pg-connector v3.9."],
        }
        stage = {"tenant_id": "finbank", "connector": "pg-connector", "target_version": "v3.9"}

        # No verdict yet: proposals behave as before.
        assert (await kit.propose_action("stage_pack", "finbank", stage, "Stage karun?"))["ok"]

        await kit.capability_lookup("PostgreSQL 16", "reconcile_out_of_sync", tenant_id="finbank")
        for action_type, payload in (("send_compat_brief", brief), ("stage_pack", stage)):
            refused = await kit.propose_action(action_type, "finbank", payload, "Bhej dun?")
            assert refused["ok"] is False and refused["error"] == "ALREADY_SUPPORTED"
            assert "No upgrade is needed" in refused["message"]

        # A product name for the connector is still recognised.
        named = await kit.propose_action(
            "stage_pack", "finbank", {**stage, "connector": "PostgreSQL 16"}, "Stage karun?"
        )
        assert named["error"] == "ALREADY_SUPPORTED"

        # The latest verdict counts: SCRAM rotation needs v3.9, so the offer goes through.
        await kit.capability_lookup(
            "PostgreSQL 16", "rotate_password", "scram-sha-256", tenant_id="finbank"
        )
        assert (await kit.propose_action("send_compat_brief", "finbank", brief, "Bhej dun?"))["ok"]
