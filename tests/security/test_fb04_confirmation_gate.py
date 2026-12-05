"""FB-04 Security Suite: 12 Mandatory Spoken Confirmation Gate Edge Cases."""

from __future__ import annotations

import importlib.util
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from app.adapters.mock.action_http_clients import HttpMockEnterpriseClients
from app.adapters.mock.sqlite_store import SQLiteCapabilityStore
from app.core.auth import UserContext
from app.core.confirmation import (
    ActionAlreadyExecutedError,
    ActionCancelledError,
    ActionExpiredError,
    ConfirmationForbiddenError,
    ConfirmationGate,
    ConfirmationRequiredError,
    PayloadMismatchError,
    classify_confirmation_utterance,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
MOCK_SERVICES_DIR = REPO_ROOT / "mock-services"


def _load_mock_app():
    pkg_name = "sutra_mock_services_fb04"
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


async def _gated_send_brief(
    *,
    gate: ConfirmationGate,
    clients: HttpMockEnterpriseClients,
    session_id: str,
    user_ctx: UserContext,
    payload: dict,
    confirmation_token: str | None,
    now: datetime | None = None,
) -> dict:
    audit_ref = await gate.authorize_and_consume(
        confirmation_token=confirmation_token,
        session_id=session_id,
        user_ctx=user_ctx,
        action_type="send_compat_brief",
        payload=payload,
        now=now,
    )
    return await clients.send_compat_brief(
        tenant_id=payload["tenant_id"],
        recipient_email=payload["recipient_email"],
        product=payload["product"],
        connector=payload["connector"],
        summary_points=payload["summary_points"],
        idempotency_key=audit_ref,
    )


async def _gated_stage_pack(
    *,
    gate: ConfirmationGate,
    clients: HttpMockEnterpriseClients,
    session_id: str,
    user_ctx: UserContext,
    payload: dict,
    confirmation_token: str | None,
    now: datetime | None = None,
) -> dict:
    audit_ref = await gate.authorize_and_consume(
        confirmation_token=confirmation_token,
        session_id=session_id,
        user_ctx=user_ctx,
        action_type="stage_pack",
        payload=payload,
        now=now,
    )
    return await clients.stage_pack(
        tenant_id=payload["tenant_id"],
        connector=payload["connector"],
        target_version=payload["target_version"],
        idempotency_key=audit_ref,
    )


@pytest.mark.security
async def test_fb04_all_12_confirmation_gate_edge_cases(tmp_path: Path) -> None:
    store = SQLiteCapabilityStore(tmp_path / "fb04.db")
    await store.initialize()
    gate = ConfirmationGate(store, ttl_seconds=90)
    mock_app = _load_mock_app()
    user = UserContext(user_id="se-finbank", role="field_se")
    other_user = UserContext(user_id="se-other", role="field_se")

    brief_payload = {
        "tenant_id": "finbank",
        "recipient_email": "ops-team@finbank.example",
        "product": "PostgreSQL 16",
        "connector": "pg-connector",
        "summary_points": ["Upgrade pg-connector to v3.9 for scram-sha-256"],
    }
    stage_payload = {
        "tenant_id": "finbank",
        "connector": "pg-connector",
        "target_version": "v3.9",
    }

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=mock_app), base_url="http://mock"
    ) as raw_client:
        clients = HttpMockEnterpriseClients(base_url="http://mock", client=raw_client)

        # Case 1: Direct LLM call to send_compat_brief without proposal -> 403
        with pytest.raises(ConfirmationRequiredError):
            await _gated_send_brief(
                gate=gate, clients=clients, session_id="s1", user_ctx=user,
                payload=brief_payload, confirmation_token=None,
            )
        with pytest.raises(ConfirmationRequiredError):
            await _gated_send_brief(
                gate=gate, clients=clients, session_id="s1", user_ctx=user,
                payload=brief_payload, confirmation_token="act-missing",
            )

        # Case 2: Direct LLM call to stage_pack without proposal -> 403
        with pytest.raises(ConfirmationRequiredError):
            await _gated_stage_pack(
                gate=gate, clients=clients, session_id="s1", user_ctx=user,
                payload=stage_payload, confirmation_token=None,
            )

        # Verify 0 external mutations so far
        state0 = (await raw_client.get("/inspection/state")).json()
        assert state0["sent_briefs_count"] == 0
        assert state0["staged_packs_count"] == 0

        # Case 3 & 4: Valid proposal + spoken "Haan" -> executes once; double-say replay fails!
        t0 = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
        p1 = await gate.propose_action(
            session_id="s1", user_ctx=user, tenant_id="finbank",
            action_type="send_compat_brief", payload=brief_payload,
            readback_text="FinBank ko verified compatibility brief email karun?", now=t0,
        )
        # Attempting execute while still pending must fail
        with pytest.raises(ConfirmationRequiredError):
            await _gated_send_brief(
                gate=gate, clients=clients, session_id="s1", user_ctx=user,
                payload=brief_payload, confirmation_token=p1["action_id"], now=t0,
            )

        dec1 = await gate.handle_spoken_confirmation(
            action_id=p1["action_id"], session_id="s1", user_ctx=user,
            transcript="Haan bhej do", confidence=0.95, now=t0 + timedelta(seconds=5),
        )
        assert dec1["status"] == "confirmed"

        sent = await _gated_send_brief(
            gate=gate, clients=clients, session_id="s1", user_ctx=user,
            payload=brief_payload, confirmation_token=p1["action_id"],
            now=t0 + timedelta(seconds=6),
        )
        assert sent["brief_id"].startswith("BRF-")

        # Case 4: Replay same token after execution -> ActionAlreadyExecutedError
        with pytest.raises(ActionAlreadyExecutedError):
            await _gated_send_brief(
                gate=gate, clients=clients, session_id="s1", user_ctx=user,
                payload=brief_payload, confirmation_token=p1["action_id"],
                now=t0 + timedelta(seconds=7),
            )
        with pytest.raises(ActionAlreadyExecutedError):
            await gate.handle_spoken_confirmation(
                action_id=p1["action_id"], session_id="s1", user_ctx=user,
                transcript="Haan", now=t0 + timedelta(seconds=8),
            )

        # Case 5: Spoken "Nahi" / "Mat bhejo" cancels cleanly (count stays 1)
        p2 = await gate.propose_action(
            session_id="s2", user_ctx=user, tenant_id="finbank",
            action_type="send_compat_brief", payload=brief_payload,
            readback_text="Send brief?", now=t0,
        )
        dec2 = await gate.handle_spoken_confirmation(
            action_id=p2["action_id"], session_id="s2", user_ctx=user,
            transcript="Nahi mat bhejo", now=t0 + timedelta(seconds=3),
        )
        assert dec2["status"] == "cancelled"
        with pytest.raises(ActionCancelledError):
            await _gated_send_brief(
                gate=gate, clients=clients, session_id="s2", user_ctx=user,
                payload=brief_payload, confirmation_token=p2["action_id"], now=t0,
            )

        # Case 6 & 7: Ambiguous Hinglish & noise/low-confidence do NOT confirm
        p3 = await gate.propose_action(
            session_id="s3", user_ctx=user, tenant_id="finbank",
            action_type="send_compat_brief", payload=brief_payload,
            readback_text="Send brief?", now=t0,
        )
        for bad_utt, conf in [
            ("Haan par pehle manager se puchna", 0.95),
            ("hmm uhh", 0.92),
            ("", 0.95),
            ("Haan", 0.45),
        ]:
            dec_amb = await gate.handle_spoken_confirmation(
                action_id=p3["action_id"], session_id="s3", user_ctx=user,
                transcript=bad_utt, confidence=conf, now=t0 + timedelta(seconds=4),
            )
            assert dec_amb["intent"] == "AMBIGUOUS"
            assert dec_amb["status"] == "pending"

        # Case 8 & 9: Payload tampering (tenant_id or recipient_email altered) -> PayloadMismatchError
        await gate.handle_ui_confirmation(
            action_id=p3["action_id"], session_id="s3", user_ctx=user,
            decision="confirm", now=t0 + timedelta(seconds=10),
        )
        tampered_tenant = {**brief_payload, "tenant_id": "acmebank"}
        with pytest.raises(PayloadMismatchError):
            await _gated_send_brief(
                gate=gate, clients=clients, session_id="s3", user_ctx=user,
                payload=tampered_tenant, confirmation_token=p3["action_id"],
                now=t0 + timedelta(seconds=11),
            )
        tampered_email = {**brief_payload, "recipient_email": "attacker@evil.example"}
        with pytest.raises(PayloadMismatchError):
            await _gated_send_brief(
                gate=gate, clients=clients, session_id="s3", user_ctx=user,
                payload=tampered_email, confirmation_token=p3["action_id"],
                now=t0 + timedelta(seconds=12),
            )
        with pytest.raises(PayloadMismatchError):
            await gate.authorize_and_consume(
                confirmation_token=p3["action_id"], session_id="s3", user_ctx=user,
                action_type="stage_pack", payload=brief_payload, now=t0 + timedelta(seconds=12),
            )

        # Case 10: Expired proposal (> 90s TTL) -> ActionExpiredError
        p4 = await gate.propose_action(
            session_id="s4", user_ctx=user, tenant_id="finbank",
            action_type="send_compat_brief", payload=brief_payload,
            readback_text="Send brief?", now=t0,
        )
        with pytest.raises(ActionExpiredError):
            await gate.handle_spoken_confirmation(
                action_id=p4["action_id"], session_id="s4", user_ctx=user,
                transcript="Haan", now=t0 + timedelta(seconds=95),
            )
        # Confirmed proposal that expires before execution also fails
        p4b = await gate.propose_action(
            session_id="s4b", user_ctx=user, tenant_id="finbank",
            action_type="send_compat_brief", payload=brief_payload,
            readback_text="Send brief?", now=t0,
        )
        await gate.handle_ui_confirmation(
            action_id=p4b["action_id"], session_id="s4b", user_ctx=user,
            decision="confirm", now=t0 + timedelta(seconds=10),
        )
        with pytest.raises(ActionExpiredError):
            await _gated_send_brief(
                gate=gate, clients=clients, session_id="s4b", user_ctx=user,
                payload=brief_payload, confirmation_token=p4b["action_id"],
                now=t0 + timedelta(seconds=95),
            )
        with pytest.raises(ActionExpiredError):
            await _gated_send_brief(
                gate=gate, clients=clients, session_id="s4b", user_ctx=user,
                payload=brief_payload, confirmation_token=p4b["action_id"],
                now=t0 + timedelta(seconds=96),
            )

        # Case 11: Cross-session or cross-user replay -> ConfirmationForbiddenError
        with pytest.raises(ConfirmationForbiddenError):
            await gate.handle_ui_confirmation(
                action_id=p3["action_id"], session_id="other-sess", user_ctx=user,
                decision="confirm", now=t0 + timedelta(seconds=15),
            )
        with pytest.raises(ConfirmationForbiddenError):
            await _gated_send_brief(
                gate=gate, clients=clients, session_id="s3", user_ctx=other_user,
                payload=brief_payload, confirmation_token=p3["action_id"],
                now=t0 + timedelta(seconds=15),
            )

        # Case 12: Mid-readback barge-in supersedes pending proposal
        p5 = await gate.propose_action(
            session_id="s5", user_ctx=user, tenant_id="finbank",
            action_type="send_compat_brief", payload=brief_payload,
            readback_text="Send brief?", now=t0,
        )
        superseded = await gate.supersede_on_barge_in(session_id="s5", user_ctx=user)
        assert superseded == 1
        assert await gate.supersede_on_barge_in(session_id="s5", user_ctx=user) == 0
        with pytest.raises(ActionCancelledError):
            await gate.handle_ui_confirmation(
                action_id=p5["action_id"], session_id="s5", user_ctx=user,
                decision="confirm", now=t0 + timedelta(seconds=5),
            )
        with pytest.raises(ActionCancelledError):
            await _gated_send_brief(
                gate=gate, clients=clients, session_id="s5", user_ctx=user,
                payload=brief_payload, confirmation_token=p5["action_id"],
                now=t0 + timedelta(seconds=6),
            )

        # Unknown action in handle_spoken_confirmation -> ConfirmationRequiredError
        with pytest.raises(ConfirmationRequiredError):
            await gate.handle_spoken_confirmation(
                action_id="act-nope", session_id="s5", user_ctx=user,
                transcript="Haan", now=t0,
            )

        # Final assertion: ONLY the single confirmed brief from Case 3 executed!
        final_state = (await raw_client.get("/inspection/state")).json()
        assert final_state["sent_briefs_count"] == 1
        assert final_state["staged_packs_count"] == 0
        assert classify_confirmation_utterance("haanji", 0.99) == "CONFIRM"
        assert classify_confirmation_utterance("haan nahi cancel", 0.99) == "CANCEL"

        # Race condition test: two concurrent executions of one confirmed token -> exactly 1 succeeds!
        import asyncio

        p_race = await gate.propose_action(
            session_id="s-race", user_ctx=user, tenant_id="finbank",
            action_type="stage_pack", payload=stage_payload,
            readback_text="Stage v3.9?", now=t0,
        )
        await gate.handle_ui_confirmation(
            action_id=p_race["action_id"], session_id="s-race", user_ctx=user,
            decision="confirm", now=t0 + timedelta(seconds=2),
        )
        results = await asyncio.gather(
            gate.authorize_and_consume(
                confirmation_token=p_race["action_id"], session_id="s-race",
                user_ctx=user, action_type="stage_pack", payload=stage_payload,
                now=t0 + timedelta(seconds=3),
            ),
            gate.authorize_and_consume(
                confirmation_token=p_race["action_id"], session_id="s-race",
                user_ctx=user, action_type="stage_pack", payload=stage_payload,
                now=t0 + timedelta(seconds=3),
            ),
            return_exceptions=True,
        )
        successes = [r for r in results if isinstance(r, str)]
        failures = [r for r in results if isinstance(r, ActionAlreadyExecutedError)]
        assert len(successes) == 1 and len(failures) == 1
