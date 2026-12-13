"""Plan item 5: a stand-in Jira ticket about the exact ask is said as a known caveat.

The capability graph has no entry for PostgreSQL 16 reconciliation with TLS verify-full, but the
stand-in ticket PAM-4890 is about exactly that. The answer must name the ticket as mock data,
stay unverified (a ticket is not proof of support) and still lead to the RFE offer.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.agent.tools import STAND_IN_TICKET_SOURCE, SutraToolkit, _relevant_caveats
from app.core.auth import UserContext
from app.core.config import Settings
from app.core.container import build_container
from app.core.replies import compose_grounded_reply
from app.seed import seed_database

REPO_ROOT = Path(__file__).resolve().parents[2]

_PAM_4821 = {
    "ticket_id": "PAM-4821",
    "summary_public": "SCRAM-SHA-256 client-side password hashing for PostgreSQL 16 requires "
    "pg-connector v3.9 or later; rotation fails on v3.8 and earlier.",
}
_PAM_4890 = {
    "ticket_id": "PAM-4890",
    "summary_public": "Out-of-sync password reconciliation with TLS verify-full requires "
    "pg-connector v3.8 or later.",
}


def test_only_caveats_about_the_exact_ask_count() -> None:
    both = [_PAM_4821, _PAM_4890]
    assert _relevant_caveats(both, "reconcile_out_of_sync", "tls_verify") == [_PAM_4890]
    assert _relevant_caveats(both, "rotate_password", "scram-sha-256") == [_PAM_4821]
    # Same product, unrelated auth mode: no caveat is borrowed.
    assert _relevant_caveats(both, "rotate_password", "kerberos") == []
    assert _relevant_caveats(both, "reconcile_out_of_sync", "default") == [_PAM_4890]


@pytest.mark.parametrize(
    ("lang", "expected"),
    [
        ("en", "There's a known caveat from ticket PAM-4890 (mock data)"),
        ("hi-Latn", "Ticket PAM-4890 (mock data) mein ek known caveat hai"),
        ("hi", "टिकट PAM-4890 (mock data) में एक known caveat है"),
    ],
)
def test_reply_names_the_ticket_as_mock_and_still_offers_the_rfe(lang: str, expected: str) -> None:
    reply = compose_grounded_reply(
        {
            "outcome": "unverified",
            "product": "PostgreSQL 16",
            "auth_mode": "tls_verify",
            "owner": "@openbao/database",
            "repo_scan": {"repo_slug": "openbao/openbao", "files_scanned": 120},
            "known_caveats": [{**_PAM_4890, "source": STAND_IN_TICKET_SOURCE}],
        },
        lang,
    )
    assert reply.startswith(expected)
    assert "RFE" in reply


async def _toolkit(tmp_path: Path, role: str) -> SutraToolkit:
    db_file = tmp_path / f"{role}.db"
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
    return SutraToolkit(
        container=container, user_ctx=UserContext(user_id=f"u-{role}", role=role), session_id=role
    )


@pytest.mark.integration
async def test_graph_miss_with_matching_stand_in_ticket_is_a_caveat_not_a_verdict(tmp_path) -> None:
    kit = await _toolkit(tmp_path, "support_engineer")
    res = await kit.capability_lookup(
        "PostgreSQL 16", "reconcile_out_of_sync", "tls_verify", connector="pg-connector"
    )
    assert res["status"] in ("unverified", "repo_matched")
    assert res.get("confirmed", False) is False
    assert [k["ticket_id"] for k in res["known_caveats"]] == ["PAM-4890"]
    assert res["known_caveats"][0]["source"] == STAND_IN_TICKET_SOURCE
    assert "mock data" in res["message"]
    assert all("internal_notes" not in k for k in res["known_caveats"])


@pytest.mark.integration
async def test_partner_role_gets_no_stand_in_caveat(tmp_path) -> None:
    kit = await _toolkit(tmp_path, "partner_tech")
    res = await kit.capability_lookup(
        "PostgreSQL 16", "reconcile_out_of_sync", "tls_verify", connector="pg-connector"
    )
    assert res["known_caveats"] == []
    assert "mock data" not in res["message"]


def test_stand_in_ticket_citation_is_labelled_mock() -> None:
    from app.agent.tools import stand_in_ticket_citation

    assert stand_in_ticket_citation("PAM-4821") == "Jira PAM-4821 (mock)"


@pytest.mark.integration
async def test_verified_answer_labels_its_ticket_citation_mock(tmp_path) -> None:
    kit = await _toolkit(tmp_path, "support_engineer")
    events: list[dict] = []

    async def sink(event: dict) -> None:
        events.append(event)

    kit._event_sink = sink
    res = await kit.capability_lookup(
        "PostgreSQL 16", "rotate_password", "scram-sha-256", connector="pg-connector"
    )
    assert res["status"] == "verified"
    proof = [e for e in events if e["type"] == "proof.citation"][-1]
    jira = [c for c in proof["citations"] if c.startswith("Jira ")]
    assert jira and all(c.endswith("(mock)") for c in jira)


@pytest.mark.parametrize(
    ("lang", "expected"),
    [
        ("en", "Filed RFE ticket RFE-7 (mock)."),
        ("hi-Latn", "RFE ticket RFE-7 (mock) file kar diya."),
        ("hi", "RFE ticket RFE-7 (mock) बना दिया गया है।"),
    ],
)
def test_filed_rfe_reply_says_mock(lang: str, expected: str) -> None:
    reply = compose_grounded_reply(
        {"outcome": "action_executed", "action_result": {"ticket": {"ticket_id": "RFE-7"}}}, lang
    )
    assert expected in reply


@pytest.mark.parametrize("language", ["hi-Latn", "en", "hi"])
@pytest.mark.parametrize("action_type", ["send_compat_brief", "stage_pack", "create_rfe_ticket"])
def test_reprompt_never_speaks_the_internal_action_id(language: str, action_type: str) -> None:
    text = compose_grounded_reply({"outcome": "reprompt", "action_type": action_type}, language)
    assert action_type not in text
    assert "_" not in text
