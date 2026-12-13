"""The Live agent is told the caller's server-verified role (13 Dec 2026 live run: a core
developer was told "file locations share nahi kar sakta" while the screen showed scram.go:41)."""

from __future__ import annotations

from app.agent.decision_agent import SUTRA_SYSTEM_INSTRUCTION, build_sutra_agent


def test_developer_role_may_hear_file_and_line() -> None:
    agent = build_sutra_agent(
        [], model="gemini-test", tenant_id="finbank", caller_role="core_dev", caller_sees_code=True
    )
    assert "Caller role (server-verified): core dev" in agent.instruction
    assert "may see code provenance" in agent.instruction
    assert "Never read code itself" in agent.instruction


def test_developer_code_location_questions_call_scan_repo() -> None:
    """13 Dec mic recording: a core developer asked where the SCRAM fix lives in the code and
    Sutra answered from capability_lookup alone, with no file:line. Code-location questions
    from a code-visible role must go through scan_repo first."""
    agent = build_sutra_agent(
        [], model="gemini-test", tenant_id="finbank", caller_role="core_dev", caller_sees_code=True
    )
    text = " ".join(agent.instruction.split())
    assert "where something is implemented or fixed in the code" in text
    assert "call `scan_repo`" in text
    support = build_sutra_agent(
        [], model="gemini-test", caller_role="support_engineer", caller_sees_code=False
    )
    assert "where something is implemented or fixed in the code" not in support.instruction


def test_support_role_never_hears_file_paths() -> None:
    agent = build_sutra_agent(
        [],
        model="gemini-test",
        tenant_id="finbank",
        caller_role="support_engineer",
        caller_sees_code=False,
    )
    assert "Caller role (server-verified): support engineer" in agent.instruction
    assert "never hears file paths" in agent.instruction
    assert "may see code provenance" not in agent.instruction


def test_no_role_keeps_the_shared_instruction() -> None:
    """The multi-user Agent Engine app builds without a role and relies on tool output."""
    agent = build_sutra_agent([], model="gemini-test")
    assert agent.instruction == SUTRA_SYSTEM_INSTRUCTION


def test_replies_stay_latin_script_hinglish_for_devanagari_transcripts() -> None:
    """13 Dec mic run: the recogniser spelled the caller's Hinglish in Devanagari and two
    replies came back in Devanagari Hindi. The call stays Latin-script Hinglish."""
    text = " ".join(SUTRA_SYSTEM_INSTRUCTION.split())
    assert "Always write replies in Latin script, never Devanagari" in text
    assert "If the user speaks Hindi in Devanagari, reply in Hindi" not in text
