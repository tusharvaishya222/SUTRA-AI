"""The engineer can check and edit a client brief on screen before it is emailed."""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from app.core.auth import UserContext
from app.core.config import Settings
from app.core.confirmation import (
    ActionCancelledError,
    ActionExpiredError,
    BriefEditError,
    ConfirmationForbiddenError,
    ConfirmationGate,
    ConfirmationRequiredError,
)
from app.core.container import build_container
from app.main import create_app
from app.seed import seed_database

REPO_ROOT = Path(__file__).resolve().parents[2]
MOCK_SERVICES_DIR = REPO_ROOT / "mock-services"

SE = UserContext(user_id="se-1", role="support_engineer")
BRIEF = {
    "tenant_id": "finbank",
    "recipient_email": "ops@finbank.example",
    "product": "PostgreSQL 16",
    "connector": "pg-connector",
    "summary_points": ["SCRAM needs pg-connector v3.9.", "FinBank runs v3.8."],
    "stage_target_version": "v3.9",
}


async def _gate(tmp_path: Path) -> ConfirmationGate:
    db_file = tmp_path / "edit.db"
    container = build_container(
        settings=Settings(sutra_env="mock", database_url=str(db_file)),
        db_path=db_file,
        artifact_dir=tmp_path / "artifacts",
    )
    await container.store.initialize()
    return container.confirmation_gate


async def _propose(gate: ConfirmationGate, action_type: str = "send_compat_brief") -> str:
    rec = await gate.propose_action(
        session_id="s1",
        user_ctx=SE,
        tenant_id="finbank",
        action_type=action_type,  # type: ignore[arg-type]
        payload=BRIEF if action_type == "send_compat_brief" else {"tenant_id": "finbank"},
        readback_text="v3.9 stage karke client brief bhej dun?",
    )
    return str(rec["action_id"])


async def test_edit_holds_brief_and_reproposes_sanitized_text(tmp_path: Path) -> None:
    gate = await _gate(tmp_path)
    old_id = await _propose(gate)

    held = await gate.begin_brief_edit(action_id=old_id, session_id="s1", user_ctx=SE)
    assert held["payload"]["summary_points"] == BRIEF["summary_points"]

    # While the edit is open, a "Haan" cannot approve the unedited brief.
    with pytest.raises(ActionCancelledError):
        await gate.handle_spoken_confirmation(
            action_id=old_id, session_id="s1", user_ctx=SE, transcript="Haan bhej do"
        )

    new = await gate.finish_brief_edit(
        action_id=old_id,
        session_id="s1",
        user_ctx=SE,
        summary_points=[
            "  Upgrade to v3.9 before cutover.  ",
            "Fix is in builtin/logical/database/scram.go:42",
            "",
        ],
    )
    assert new["action_id"] != old_id
    assert new["status"] == "pending"
    assert new["edited"] is True and new["redacted"] is True
    points = new["payload_json"]["summary_points"]
    assert points[0] == "Upgrade to v3.9 before cutover."
    assert len(points) == 2 and "scram.go" not in points[1]
    # Everything except the summary is kept from the original proposal.
    for key in ("tenant_id", "recipient_email", "product", "connector", "stage_target_version"):
        assert new["payload_json"][key] == BRIEF[key]

    # The new proposal still needs its own yes.
    decision = await gate.handle_spoken_confirmation(
        action_id=new["action_id"], session_id="s1", user_ctx=SE, transcript="Haan bhej do"
    )
    assert decision["status"] == "confirmed"


async def test_discarding_an_edit_keeps_the_original_text(tmp_path: Path) -> None:
    gate = await _gate(tmp_path)
    old_id = await _propose(gate)
    await gate.begin_brief_edit(action_id=old_id, session_id="s1", user_ctx=SE)
    new = await gate.finish_brief_edit(
        action_id=old_id, session_id="s1", user_ctx=SE, summary_points=None
    )
    assert new["edited"] is False
    assert new["payload_json"]["summary_points"] == BRIEF["summary_points"]


async def test_edit_rules(tmp_path: Path) -> None:
    gate = await _gate(tmp_path)

    rfe_id = await _propose(gate, "create_rfe_ticket")
    with pytest.raises(BriefEditError):
        await gate.begin_brief_edit(action_id=rfe_id, session_id="s1", user_ctx=SE)

    brief_id = await _propose(gate)
    with pytest.raises(ConfirmationForbiddenError):
        await gate.begin_brief_edit(action_id=brief_id, session_id="other", user_ctx=SE)

    await gate.begin_brief_edit(action_id=brief_id, session_id="s1", user_ctx=SE)
    with pytest.raises(ConfirmationForbiddenError):
        await gate.finish_brief_edit(
            action_id=brief_id, session_id="other", user_ctx=SE, summary_points=["x"]
        )
    with pytest.raises(BriefEditError):
        await gate.finish_brief_edit(
            action_id=brief_id, session_id="s1", user_ctx=SE, summary_points=["  "]
        )
    with pytest.raises(BriefEditError):
        await gate.finish_brief_edit(
            action_id=brief_id, session_id="s1", user_ctx=SE, summary_points=["x" * 401]
        )
    with pytest.raises(ActionExpiredError):
        await gate.finish_brief_edit(
            action_id=brief_id,
            session_id="s1",
            user_ctx=SE,
            summary_points=["ok"],
            now=datetime.now(UTC) + timedelta(minutes=11),
        )


def _load_mock_app():
    pkg_name = "sutra_mock_services_brief_edit"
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


def _until(ws, event_type: str, limit: int = 400) -> tuple[dict, list[dict]]:
    seen: list[dict] = []
    for _ in range(limit):
        msg = ws.receive()
        if msg.get("text"):
            data = json.loads(msg["text"])
            seen.append(data)
            if data.get("type") == event_type:
                return data, seen
    raise AssertionError(f"no {event_type}; saw {[e.get('type') for e in seen]}")


@pytest.mark.integration
async def test_ws_brief_edit_flow_sends_only_the_edited_brief(tmp_path: Path) -> None:
    db_file = tmp_path / "ws_edit.db"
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
        app = create_app(container=container)

        with (
            TestClient(app) as client,
            client.websocket_connect("/ws/voice/sess-edit?role=support_engineer") as ws,
        ):
            assert ws.receive_json()["type"] == "session.ready"
            ws.send_json({"type": "session.start", "tenant_id": "finbank", "stream_chunk_delay_ms": 0})
            assert ws.receive_json()["type"] == "session.ready"

            ws.send_json({"type": "text.utterance", "text": "PG 16 scram-sha-256 chalega?"})
            proposal, _ = _until(ws, "action.proposal")
            preview = proposal["preview"]
            assert preview["stage_target_version"] == "v3.9"
            assert preview["recipient_email"]
            assert preview["summary_points"]
            assert preview["citations"]

            ws.send_json({"type": "action.edit_start", "action_id": proposal["action_id"]})
            editing, _ = _until(ws, "action.editing")
            assert editing["preview"]["summary_points"] == preview["summary_points"]

            # A spoken/typed "Haan" while the edit is open is answered, not acted on.
            ws.send_json({"type": "text.utterance", "text": "Haan bhej do"})
            _, seen = _until(ws, "metrics.turn")
            agent = [e for e in seen if e.get("type") == "transcript.final" and e.get("speaker") == "agent"]
            assert agent and "edit" in agent[-1]["text"].lower()
            assert not any(e.get("type") in ("action.proposal", "action.result") for e in seen)

            # A stray UI "yes" on the held proposal sends nothing.
            ws.send_json(
                {"type": "action.confirm_ui", "action_id": proposal["action_id"], "decision": "confirm"}
            )
            stray, _ = _until(ws, "action.result")
            assert stray["ok"] is False

            edited_points = ["Please upgrade to pg-connector v3.9 before Friday's cutover."]
            ws.send_json(
                {
                    "type": "action.edit_save",
                    "action_id": proposal["action_id"],
                    "summary_points": edited_points,
                }
            )
            fresh, _ = _until(ws, "action.proposal")
            assert fresh["action_id"] != proposal["action_id"]
            assert fresh["edited"] is True
            assert fresh["preview"]["summary_points"] == edited_points

            ws.send_json(
                {"type": "action.confirm_ui", "action_id": fresh["action_id"], "decision": "confirm"}
            )
            done, _ = _until(ws, "action.result")
            assert done["ok"] is True
            assert done["brief"]["summary_points"] == edited_points

        state = (await mock_client.get("/inspection/state")).json()
        assert state["sent_briefs_count"] == 1


async def test_no_while_editing_drops_the_brief_and_new_proposals_replace_it(tmp_path: Path) -> None:
    gate = await _gate(tmp_path)
    first = await _propose(gate)
    await gate.begin_brief_edit(action_id=first, session_id="s1", user_ctx=SE)
    assert gate.held_brief_id("s1") == first
    assert await gate.discard_brief_edit(action_id=first, session_id="s1", user_ctx=SE)
    assert gate.held_brief_id("s1") is None

    second = await _propose(gate)
    await gate.begin_brief_edit(action_id=second, session_id="s1", user_ctx=SE)
    await _propose(gate, "create_rfe_ticket")  # Sutra moved on to something else
    assert gate.held_brief_id("s1") is None
    with pytest.raises(ConfirmationRequiredError):
        await gate.finish_brief_edit(
            action_id=second, session_id="s1", user_ctx=SE, summary_points=["x"]
        )


@pytest.mark.integration
async def test_live_style_brief_with_string_citations_sends_after_edit(tmp_path: Path) -> None:
    """Gemini Live proposes citations_for_brief as one string; execute must still match."""
    from app.agent.tools import SutraToolkit

    db_file = tmp_path / "live_cite.db"
    mock_app = _load_mock_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=mock_app), base_url="http://mock"
    ) as mock_client:
        container = build_container(
            settings=Settings(sutra_env="mock", database_url=str(db_file)),
            db_path=db_file,
            artifact_dir=tmp_path / "artifacts",
            http_client=mock_client,
        )
        await container.store.initialize()
        kit = SutraToolkit(container=container, user_ctx=SE, session_id="s1")
        gate = container.confirmation_gate

        prop = await kit.propose_action(
            action_type="send_compat_brief",
            tenant_id="finbank",
            payload={**BRIEF, "citations_for_brief": "pg-connector v3.9 release manifest (openbao)"},
            readback_text="v3.9 stage karke client brief bhej dun?",
        )
        await gate.begin_brief_edit(action_id=prop["action_id"], session_id="s1", user_ctx=SE)
        edited = await gate.finish_brief_edit(
            action_id=prop["action_id"],
            session_id="s1",
            user_ctx=SE,
            summary_points=["Upgrade to v3.9 before Friday."],
        )
        await gate.handle_spoken_confirmation(
            action_id=edited["action_id"], session_id="s1", user_ctx=SE, transcript="Haan bhej do"
        )
        res = await kit.execute_confirmed_action(edited["action_id"])
        assert res["ok"] is True, res
        assert res["brief"]["summary_points"] == ["Upgrade to v3.9 before Friday."]
        assert res["brief"]["citations"] == ["pg-connector v3.9 release manifest (openbao)"]


@pytest.mark.integration
async def test_live_style_brief_without_tenant_in_payload_still_sends(tmp_path: Path) -> None:
    """Gemini Live sometimes passes tenant_id only as the top-level argument."""
    from app.agent.tools import SutraToolkit

    db_file = tmp_path / "live_tenant.db"
    mock_app = _load_mock_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=mock_app), base_url="http://mock"
    ) as mock_client:
        container = build_container(
            settings=Settings(sutra_env="mock", database_url=str(db_file)),
            db_path=db_file,
            artifact_dir=tmp_path / "artifacts",
            http_client=mock_client,
        )
        await container.store.initialize()
        kit = SutraToolkit(container=container, user_ctx=SE, session_id="s1")
        payload = {k: v for k, v in BRIEF.items() if k != "tenant_id"}
        prop = await kit.propose_action(
            action_type="send_compat_brief",
            tenant_id="finbank",
            payload={**payload, "citations_for_brief": "Jira PAM-4821"},
            readback_text="v3.9 stage karke client brief bhej dun?",
        )
        assert prop["ok"] is True
        await container.confirmation_gate.handle_spoken_confirmation(
            action_id=prop["action_id"], session_id="s1", user_ctx=SE, transcript="Haan bhej do"
        )
        res = await kit.execute_confirmed_action(prop["action_id"])
        assert res["ok"] is True, res

        clash = await kit.propose_action(
            action_type="send_compat_brief",
            tenant_id="finbank",
            payload={**BRIEF, "tenant_id": "acmebank"},
            readback_text="x",
        )
        assert clash["ok"] is False and clash["error"] == "PAYLOAD_MISMATCH"


async def test_text_engine_new_question_closes_the_pending_card(tmp_path: Path) -> None:
    """A short new question while a card waits for "Haan" is answered, and the old card
    closes (it used to get "Haan ya nahi?" and keep the stale card on screen)."""
    db_file = tmp_path / "ws_newq.db"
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
        app = create_app(container=container)

        with (
            TestClient(app) as client,
            client.websocket_connect("/ws/voice/sess-newq?role=support_engineer") as ws,
        ):
            ws.receive_json()
            ws.send_json({"type": "session.start", "tenant_id": "finbank", "stream_chunk_delay_ms": 0})
            ws.receive_json()

            ws.send_json({"type": "text.utterance", "text": "CockroachDB 24 kerberos_fips rotation FinBank pe milega?"})
            rfe, _ = _until(ws, "action.proposal")

            ws.send_json({"type": "text.utterance", "text": "PG 16 scram-sha-256 rotation AcmeBank pe chalega?"})
            _, seen = _until(ws, "metrics.turn")
            results = [e for e in seen if e.get("type") == "action.result"]
            assert results and results[-1]["status"] == "superseded"
            assert results[-1]["action_id"] == rfe["action_id"]
            agent = [e for e in seen if e.get("type") == "transcript.final" and e.get("speaker") == "agent"]
            assert agent and "Haan ya nahi" not in agent[-1]["text"]
            assert "AcmeBank" in agent[-1]["text"] or "acmebank" in agent[-1]["text"].lower()

            # The dropped card can no longer be approved.
            ws.send_json({"type": "action.confirm_ui", "action_id": rfe["action_id"], "decision": "confirm"})
            late, _ = _until(ws, "action.result")
            assert late["ok"] is False

        state = (await mock_client.get("/inspection/state")).json()
        assert state["rfe_tickets_count"] == 0
