"""Hindi-script confirmation, Devanagari replies, product ambiguity, and the single-audit
composite brief+stage action."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import httpx
import pytest

from app.core.auth import UserContext
from app.core.config import Settings
from app.core.confirmation import classify_confirmation_utterance
from app.core.container import build_container
from app.seed import seed_database

REPO_ROOT = Path(__file__).resolve().parents[2]
MOCK_DIR = REPO_ROOT / "mock-services"


def _load_mock_app():
    name = "sutra_mock_services_hindi_test"
    spec = importlib.util.spec_from_file_location(
        name, MOCK_DIR / "app" / "__init__.py", submodule_search_locations=[str(MOCK_DIR / "app")]
    )
    assert spec and spec.loader
    pkg = importlib.util.module_from_spec(spec)
    sys.modules[name] = pkg
    spec.loader.exec_module(pkg)
    main_spec = importlib.util.spec_from_file_location(f"{name}.main", MOCK_DIR / "app" / "main.py")
    assert main_spec and main_spec.loader
    main_mod = importlib.util.module_from_spec(main_spec)
    sys.modules[f"{name}.main"] = main_mod
    main_spec.loader.exec_module(main_mod)
    return main_mod.create_app(REPO_ROOT / "fixtures" / "synthetic-enterprise")


@pytest.mark.parametrize(
    "text,intent",
    [
        ("हाँ", "CONFIRM"),
        ("हां भेज दो", "CONFIRM"),
        ("जी हाँ", "CONFIRM"),
        ("ठीक है", "CONFIRM"),
        ("नहीं", "CANCEL"),
        ("हाँ नहीं", "CANCEL"),
        ("रहने दो", "CANCEL"),
        ("हाँ पर पहले मैनेजर से पूछना", "AMBIGUOUS"),
        ("शायद", "AMBIGUOUS"),
        ("don't send", "CANCEL"),
        ("Haan bhej do", "CONFIRM"),
    ],
)
def test_hindi_script_confirmation_lexicon(text: str, intent: str) -> None:
    assert classify_confirmation_utterance(text, confidence=0.95) == intent


@pytest.mark.parametrize(
    "text",
    [
        "Haan.", "Ha", "Haa", "Han ji", "Ji", "Yes.", "Yeah", "Ok", "Okay", "Sure", "Theek hai",
        "Thik hai", "Kar do", "Bhej do na", "Haan na", "Chalo", "Bilkul", "Accha, bhej do",
        "Go ahead", "Done", "ओके", "बिल्कुल", "ہاں",
    ],
)
def test_any_approving_reply_opens_the_gate(text: str) -> None:
    assert classify_confirmation_utterance(text, confidence=0.95) == "CONFIRM"


@pytest.mark.parametrize(
    "text,intent",
    [
        ("Na", "CANCEL"),
        ("Na, rehne do", "CANCEL"),
        ("Nai", "CANCEL"),
        ("Haan nahi", "CANCEL"),
        ("Ok but pehle check karo", "AMBIGUOUS"),
        ("Accha, AcmeBank pe chalega?", "AMBIGUOUS"),
        ("v3.9 ya v4.0", "AMBIGUOUS"),
    ],
)
def test_refusals_conditions_and_questions_still_hold_the_gate(text: str, intent: str) -> None:
    assert classify_confirmation_utterance(text, confidence=0.95) == intent


@pytest.fixture
async def env(tmp_path: Path):
    db = tmp_path / "hindi.db"
    await seed_database(
        db_path=db,
        repo_dir=REPO_ROOT / ".cache" / "openbao-repo",
        fixtures_dir=REPO_ROOT / "fixtures" / "synthetic-enterprise",
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=_load_mock_app()), base_url="http://mock"
    ) as mock_client:
        container = build_container(
            settings=Settings(sutra_env="mock", database_url=str(db)),
            db_path=db,
            artifact_dir=tmp_path / "artifacts",
            repo_dir=REPO_ROOT / ".cache" / "openbao-repo",
            http_client=mock_client,
        )
        yield container, mock_client


USER = UserContext(user_id="u-support", role="support_engineer", auth_source="demo")


async def _turn(container, session: str, text: str):
    return await container.voice_provider.process_utterance(
        session_id=session, user_ctx=USER, tenant_id="finbank", text=text
    )


async def test_devanagari_question_gets_devanagari_reply_and_hindi_haan_executes(env) -> None:
    container, mock_client = env
    t1 = await _turn(container, "s-hi", "क्या FinBank पर पोस्टग्रेस scram पासवर्ड रोटेशन चलेगा?")
    assert t1.language == "hi"
    assert "पर" in t1.transcript_agent and "v3.9" in t1.transcript_agent
    assert t1.proposal is not None

    t2 = await _turn(container, "s-hi", "हाँ")
    assert t2.action_result and t2.action_result["ok"] is True
    assert "हो गया" in t2.transcript_agent
    state = (await mock_client.get("/inspection/state")).json()
    assert state["sent_briefs_count"] == 1 and state["staged_packs_count"] == 1


async def test_one_haan_is_one_audited_action(env) -> None:
    container, _ = env
    await _turn(container, "s-audit", "PG 16 scram-sha-256 chalega?")
    t2 = await _turn(container, "s-audit", "Haan bhej do")
    assert t2.action_result["staged_receipt"]["target_version"] == "v3.9"

    logs = await container.store.list_audit_logs(limit=200)
    mine = [entry for entry in logs if entry.get("session_id") == "s-audit"]

    def details(entry):
        d = entry.get("details_json")
        return json.loads(d) if isinstance(d, str) else (d or {})

    proposed = [e for e in mine if e["event_type"] == "action_proposed"]
    confirmed = [e for e in mine if e["event_type"] == "action_decision_confirmed"]
    executed = [e for e in mine if e["event_type"] == "action_executed"]
    assert len(proposed) == 1 and len(confirmed) == 1 and len(executed) == 1
    assert (
        details(confirmed[0])["transcript"] == "Haan bhej do"
    )  # the user's words, not a synthetic UI click


async def test_two_products_ask_instead_of_guessing(env) -> None:
    container, _ = env
    t = await _turn(container, "s-amb", "MySQL 8 se PG 16 migrate karke rotation chalega?")
    assert "kaunsa check karun" in t.transcript_agent.lower()
    assert t.proposal is None and not t.citations


@pytest.mark.parametrize(
    "text,new",
    [
        ("PG 16 scram-sha-256 rotation AcmeBank pe chalega?", True),
        ("AcmeBank pe chalega?", True),
        ("Ek minute", False),
        ("Hmm", False),
    ],
)
def test_new_question_is_told_apart_from_an_unclear_answer(text: str, new: bool) -> None:
    from app.core.confirmation import is_new_request

    assert is_new_request(text) is new
