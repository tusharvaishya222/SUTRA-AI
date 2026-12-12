"""Unit tests for live repository scanning, ACL projection, and dynamic grounded replies."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app.adapters.gcp.gemini_vertex import GeminiVertexProvider
from app.agent.decision_agent import SUTRA_SYSTEM_INSTRUCTION
from app.agent.repo_scanner import project_repo_scan, scan_repository
from app.agent.tools import SutraToolkit
from app.api import live_bridge
from app.core.auth import UserContext
from app.core.config import Settings
from app.core.container import build_container

REPO_ROOT = Path(__file__).resolve().parents[2]
OPENBAO_DIR = REPO_ROOT / ".cache" / "openbao-repo"


def test_openbao_repo_scan_respects_acl_and_finds_scram() -> None:
    raw = scan_repository(
        OPENBAO_DIR,
        "openbao/openbao",
        query="scram-sha-256",
        product="PostgreSQL 16",
        capability="rotate_password",
        auth_mode="scram-sha-256",
    )
    assert raw["repo_present"] is True
    assert raw["files_scanned"] > 0
    assert raw["evidence_found"] is True
    assert raw["code_match_count"] >= 1
    assert any("postgresql" in m["file"] for m in raw["code_matches"])

    support_ctx = UserContext(user_id="se-1", role="support_engineer")
    dev_ctx = UserContext(user_id="dev-1", role="core_dev")

    sup_proj = project_repo_scan(raw, support_ctx)
    assert sup_proj["evidence_found"] is True
    assert "code_matches" not in sup_proj
    assert "doc_matches" not in sup_proj
    assert ".go" not in json.dumps(sup_proj)

    dev_proj = project_repo_scan(raw, dev_ctx)
    assert dev_proj["evidence_found"] is True
    assert any(":" in m["file_line"] for m in dev_proj["code_matches"])


@pytest.mark.parametrize(
    ("product", "auth_mode"),
    [
        ("CockroachDB 24", "kerberos_fips"),
        ("MongoDB", "default"),
        ("QuantumDB", "unknown"),
        ("Aurora DSQL", "unknown"),
    ],
)
def test_openbao_repo_scan_returns_no_evidence_for_unverified_products(
    product: str, auth_mode: str
) -> None:
    raw = scan_repository(
        OPENBAO_DIR,
        "openbao/openbao",
        query=f"{product} {auth_mode}",
        product=product,
        capability="rotate_password",
        auth_mode=auth_mode,
    )
    assert raw["evidence_found"] is False
    assert raw["code_matches"] == []
    assert raw["doc_matches"] == []


async def test_custom_synced_repo_produces_repo_matched_grounded_response(tmp_path: Path) -> None:
    repo_dir = tmp_path / "custom-repo"
    (repo_dir / "src").mkdir(parents=True)
    (repo_dir / "docs").mkdir(parents=True)
    (repo_dir / "src" / "oauth.py").write_text(
        "def verify_custom_oauth_pkce(verifier: str) -> bool:\n    return len(verifier) >= 43\n",
        encoding="utf-8",
    )
    (repo_dir / "docs" / "auth.md").write_text(
        "# Auth\ncustom_oauth_pkce is enabled for CLI logins.\n",
        encoding="utf-8",
    )

    db_file = tmp_path / "custom.db"
    container = build_container(
        settings=Settings(sutra_env="mock", database_url=str(db_file)),
        db_path=db_file,
        artifact_dir=tmp_path / "artifacts",
        repo_dir=OPENBAO_DIR,
    )
    await container.store.initialize()
    container.repo_sync.local_path = repo_dir
    container.repo_sync.repo_slug = "acme/auth-service"

    support_ctx = UserContext(user_id="se-custom", role="support_engineer")
    dev_ctx = UserContext(user_id="dev-custom", role="core_dev")

    sup_kit = SutraToolkit(container=container, user_ctx=support_ctx, session_id="s-sup")
    sup_res = await sup_kit.capability_lookup("custom_oauth_pkce", "rotate_password")
    assert sup_res["status"] == "repo_matched"
    assert sup_res["repo_scan"]["code_match_count"] == 1
    assert sup_res["repo_scan"]["doc_match_count"] == 1
    assert "code_matches" not in sup_res["repo_scan"]

    dev_kit = SutraToolkit(container=container, user_ctx=dev_ctx, session_id="s-dev")
    dev_res = await dev_kit.capability_lookup("custom_oauth_pkce", "rotate_password")
    assert dev_res["status"] == "repo_matched"
    assert any(m["file_line"] == "src/oauth.py:1" for m in dev_res["repo_scan"]["code_matches"])

    turn_sup = await container.voice_provider.process_utterance(
        session_id="v-sup",
        user_ctx=support_ctx,
        tenant_id="finbank",
        text="Does custom_oauth_pkce work?",
    )
    assert "acme/auth-service" in turn_sup.transcript_agent
    assert "oauth.py" not in turn_sup.transcript_agent
    assert turn_sup.provenance_dev == []
    assert turn_sup.citations

    turn_dev = await container.voice_provider.process_utterance(
        session_id="v-dev",
        user_ctx=dev_ctx,
        tenant_id="finbank",
        text="Does custom_oauth_pkce work?",
    )
    assert "acme/auth-service" in turn_dev.transcript_agent
    assert "src/oauth.py:1" in turn_dev.provenance_dev


def test_prompts_have_no_hardcoded_scripted_lines() -> None:
    assert "SCRAM-SHA-256 rotate karne ke liye pg-connector v3.9 chahiye" not in SUTRA_SYSTEM_INSTRUCTION
    assert "Is configuration ka support main verify nahi kar saka." not in SUTRA_SYSTEM_INSTRUCTION
    assert "Is configuration ka support main verify nahi kar saka." not in live_bridge.RFE_NUDGE_NOTE
    assert "Theek hai, edit kar lijiye." not in (
        Path(__file__).resolve().parents[2]
        / "backend"
        / "app"
        / "api"
        / "live_bridge.py"
    ).read_text(encoding="utf-8")


async def test_gemini_vertex_generate_grounded_reply_and_fallback() -> None:
    seen: list[str] = []

    class _FakeModels:
        def generate_content(self, *, model: str, contents: str, config: object = None):
            _ = (model, config)
            seen.append(contents)
            return SimpleNamespace(text="Acme repo scan found 2 code matches.")

    provider = GeminiVertexProvider(
        Settings(sutra_env="hybrid", gemini_fast_model="gemini-4-neon"),
        client=SimpleNamespace(models=_FakeModels()),
    )
    out = await provider.generate_grounded_reply(
        user_text="Does custom_oauth_pkce work?",
        language="en",
        facts={"outcome": "repo_matched", "repo_scan": {"code_match_count": 2, "doc_match_count": 1}},
    )
    assert out == "Acme repo scan found 2 code matches."
    assert seen and "repo_matched" in seen[0]

    class _ErrModels:
        def generate_content(self, *, model: str, contents: str, config: object = None):
            raise httpx.HTTPError("boom")

    err_provider = GeminiVertexProvider(
        Settings(sutra_env="hybrid", gemini_fast_model="gemini-4-neon"),
        client=SimpleNamespace(models=_ErrModels()),
    )
    fallback = await err_provider.generate_grounded_reply(
        user_text="Does custom_oauth_pkce work?",
        language="en",
        facts={
            "outcome": "repo_matched",
            "repo_scan": {
                "repo_slug": "acme/auth-service",
                "code_match_count": 1,
                "doc_match_count": 1,
                "matched_terms": ["custom_oauth_pkce"],
            },
        },
    )
    assert "acme/auth-service" in fallback
    assert "1 code and 1 doc" in fallback
