"""Unit tests for live repository scanning, ACL projection, and dynamic grounded replies."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app.adapters.gcp.gemini_vertex import GeminiVertexProvider
from app.agent.decision_agent import SUTRA_SYSTEM_INSTRUCTION
from app.agent.github_repo_sync import redact_secrets
from app.agent.repo_scanner import project_repo_scan, scan_repository
from app.agent.tools import SutraToolkit
from app.api import live_bridge
from app.core.auth import UserContext
from app.core.config import Settings
from app.core.container import build_container
from app.core.replies import UNVERIFIED_HINGLISH_LINE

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


def test_openbao_mongodb_hits_skip_test_doubles_ci_and_marketing_pages() -> None:
    """OpenBao has no MongoDB plugin; its mocks, CI matrix and blog posts must not count."""
    raw = scan_repository(
        OPENBAO_DIR,
        "openbao/openbao",
        query="MongoDB 7 default",
        product="MongoDB 7",
        capability="rotate_password",
        auth_mode="default",
    )
    for m in [*raw["code_matches"], *raw["doc_matches"]]:
        path = m["file"].lower()
        assert "/mock" not in path and not path.split("/")[-1].startswith("mock"), path
        assert not path.startswith(".github/"), path
        assert "sidebars" not in path and "/blog/" not in path, path


def test_scanner_skips_symlinks_test_doubles_and_ci(tmp_path: Path) -> None:
    secret = tmp_path / "outside.env"
    secret.write_text("widgetdb GOOGLE_API_KEY=AIzaSECRETVALUE\n", encoding="utf-8")
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / ".github" / "workflows").mkdir(parents=True)
    (repo / "website").mkdir()
    (repo / "src" / "real.go").write_text("func RotateWidgetdb() {} // widgetdb\n", encoding="utf-8")
    (repo / "src" / "mockv4.go").write_text("// widgetdb mock\n", encoding="utf-8")
    (repo / "src" / "widget_mock.py").write_text("WIDGETDB = 'widgetdb'\n", encoding="utf-8")
    (repo / ".github" / "workflows" / "ci.yml").write_text("db: widgetdb\n", encoding="utf-8")
    (repo / "website" / "sidebars.ts").write_text("'widgetdb'\n", encoding="utf-8")
    (repo / "src" / "config.yaml").symlink_to(secret)
    (repo / "linked").symlink_to(tmp_path, target_is_directory=True)

    raw = scan_repository(repo, "acme/widgets", query="widgetdb", product="widgetdb")
    files = [m["file"] for m in [*raw["code_matches"], *raw["doc_matches"]]]
    assert files == ["src/real.go"]
    assert "AIzaSECRETVALUE" not in json.dumps(raw)


def test_redact_secrets_masks_credentials_before_indexing() -> None:
    text = "API_TOKEN = 'sk_live_abc12345678'\nkey = 'AIzaSyA1234567890abcdefghijk'\nname = 'ok'"
    out = redact_secrets(text)
    assert "sk_live_abc12345678" not in out
    assert "AIzaSyA1234567890abcdefghijk" not in out
    assert "name = 'ok'" in out


async def test_search_knowledge_keeps_repo_source_dev_only(tmp_path: Path) -> None:
    db_file = tmp_path / "kb.db"
    container = build_container(
        settings=Settings(sutra_env="mock", database_url=str(db_file)),
        db_path=db_file,
        artifact_dir=tmp_path / "artifacts",
        repo_dir=OPENBAO_DIR,
    )
    await container.store.initialize()
    await container.vectors.upsert_document(
        "repo:acme/billing:app/payments.py",
        "acme/billing main app/payments.py\ndef charge_card(amount):\n    return gateway.charge(amount)",
        {"type": "repo_source", "dev_only": True, "repo": "acme/billing", "file": "app/payments.py"},
    )
    support = SutraToolkit(
        container=container,
        user_ctx=UserContext(user_id="se-kb", role="support_engineer"),
        session_id="s-kb",
    )
    dev = SutraToolkit(
        container=container,
        user_ctx=UserContext(user_id="dev-kb", role="core_dev"),
        session_id="s-kb-dev",
    )
    sup_hits = (await support.search_knowledge("charge_card payments", top_k=5))["hits"]
    assert "payments.py" not in json.dumps(sup_hits)
    assert "charge_card" not in json.dumps(sup_hits)
    dev_hits = (await dev.search_knowledge("charge_card payments", top_k=5))["hits"]
    assert any(h["metadata"].get("file") == "app/payments.py" for h in dev_hits)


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
    # Mentions are a lead, not proof: support is not confirmed and an RFE is offered.
    assert "could not be verified" in turn_sup.transcript_agent
    assert turn_sup.proposal is not None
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


def test_prompt_keeps_hinglish_voice_and_honest_unverified_line() -> None:
    # The strict Hinglish rule and the exact "can't verify" line are what the 7/7 Gemini Live
    # check passed with; the FinBank line stays as a worked example tied to those exact facts.
    assert "never switch to an American or British accent" in SUTRA_SYSTEM_INSTRUCTION
    assert UNVERIFIED_HINGLISH_LINE in SUTRA_SYSTEM_INSTRUCTION
    assert UNVERIFIED_HINGLISH_LINE in live_bridge.RFE_NUDGE_NOTE
    assert "only when the tools\n   return exactly these facts" in SUTRA_SYSTEM_INSTRUCTION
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


async def test_generic_repo_sync_records_start_pending_review(tmp_path: Path) -> None:
    """Plan item 6: one developer's ad-hoc sync must not add approved 'truth' for everyone."""
    db_file = tmp_path / "pending.db"
    container = build_container(
        settings=Settings(sutra_env="mock", database_url=str(db_file)),
        db_path=db_file,
        artifact_dir=tmp_path / "artifacts",
        repo_dir=OPENBAO_DIR,
    )
    await container.store.initialize()
    container.repo_sync.cache_root = tmp_path / "synced"
    repo_dir = container.repo_sync.cache_root / "acme__auth-service"
    (repo_dir / "src").mkdir(parents=True)
    (repo_dir / "src" / "oauth.py").write_text("def verify_pkce() -> bool:\n    return True\n")

    status = await container.repo_sync.sync_repo(
        repo_url="https://github.com/acme/auth-service", skip_network=True
    )
    assert status["capabilities_count"] == 1

    approved = await container.store.lookup_capability(
        product="acme/auth-service", capability_key="repo_code_truth", approved_only=True
    )
    assert approved == []
    pending = await container.store.lookup_capability(
        product="acme/auth-service", capability_key="repo_code_truth", approved_only=False
    )
    assert [r["review_status"] for r in pending] == ["pending"]
    assert pending[0]["approved_by"] is None
    assert "pending review" in pending[0]["release_citation"]


async def test_repo_sync_labels_records_with_the_branch_actually_cloned(tmp_path: Path) -> None:
    """The console always asks for "main"; a master-default repo is cloned on master."""
    db_file = tmp_path / "branch.db"
    container = build_container(
        settings=Settings(sutra_env="mock", database_url=str(db_file)),
        db_path=db_file,
        artifact_dir=tmp_path / "artifacts",
        repo_dir=OPENBAO_DIR,
    )
    await container.store.initialize()
    container.repo_sync.cache_root = tmp_path / "synced"
    repo_dir = container.repo_sync.cache_root / "octo__hello"
    (repo_dir / ".git").mkdir(parents=True)
    (repo_dir / ".git" / "HEAD").write_text("ref: refs/heads/master\n")
    (repo_dir / "README.md").write_text("# Hello\n")

    status = await container.repo_sync.sync_repo(
        repo_url="https://github.com/octo/hello", branch="main", skip_network=True
    )
    assert status["branch"] == "master"
    pending = await container.store.lookup_capability(
        product="octo/hello", capability_key="repo_code_truth", approved_only=False
    )
    assert pending and all("(master)" in r["release_citation"] for r in pending)


async def _synced_acme_container(tmp_path: Path, name: str):
    db_file = tmp_path / f"{name}.db"
    container = build_container(
        settings=Settings(sutra_env="mock", database_url=str(db_file)),
        db_path=db_file,
        artifact_dir=tmp_path / "artifacts",
        repo_dir=OPENBAO_DIR,
    )
    await container.store.initialize()
    container.repo_sync.cache_root = tmp_path / "synced"
    repo_dir = container.repo_sync.cache_root / "acme__auth-service"
    (repo_dir / "src").mkdir(parents=True)
    (repo_dir / "src" / "oauth.py").write_text("def verify_pkce() -> bool:\n    return True\n")
    status = await container.repo_sync.sync_repo(
        repo_url="https://github.com/acme/auth-service",
        skip_network=True,
        submitted_by="dev-1",
        source_role="core_dev",
    )
    return container, status


async def test_repo_sync_queues_one_review_item_and_approval_makes_it_count(
    tmp_path: Path,
) -> None:
    container, status = await _synced_acme_container(tmp_path, "approve")
    items = [
        i
        for i in await container.store.list_review_items(status="pending")
        if i["item_type"] == "repo_sync"
    ]
    assert len(items) == 1
    assert status["review_item_id"] == items[0]["id"]
    assert items[0]["submitted_by"] == "dev-1"

    # Syncing again while the item waits adds no second item.
    again = await container.repo_sync.sync_repo(
        repo_url="https://github.com/acme/auth-service", skip_network=True
    )
    assert again["review_item_id"] == items[0]["id"]
    assert len(
        [
            i
            for i in await container.store.list_review_items(status="pending")
            if i["item_type"] == "repo_sync"
        ]
    ) == 1

    item = await container.store.approve_review_item(items[0]["id"], reviewer="lead-1")
    promoted = await container.knowledge_builder.promote_review_item(item, approver="lead-1")
    assert len(promoted["capability_ids"]) == 1
    approved = await container.store.lookup_capability(
        product="acme/auth-service", capability_key="repo_code_truth", approved_only=True
    )
    assert [r["approved_by"] for r in approved] == ["lead-1"]
    assert "approved" in approved[0]["release_citation"]


async def test_rejected_repo_sync_stays_out_of_answers(tmp_path: Path) -> None:
    container, status = await _synced_acme_container(tmp_path, "reject")
    item = await container.store.approve_review_item(
        status["review_item_id"], reviewer="lead-1", approved=False
    )
    changed = await container.knowledge_builder.reject_review_item(item, reviewer="lead-1")
    assert len(changed) == 1
    assert (
        await container.store.lookup_capability(
            product="acme/auth-service", capability_key="repo_code_truth", approved_only=True
        )
        == []
    )
    rows = await container.store.lookup_capability(
        product="acme/auth-service", capability_key="repo_code_truth", approved_only=False
    )
    assert [r["review_status"] for r in rows] == ["rejected"]


async def test_openbao_sync_queues_no_review_item(tmp_path: Path) -> None:
    db_file = tmp_path / "openbao.db"
    container = build_container(
        settings=Settings(sutra_env="mock", database_url=str(db_file)),
        db_path=db_file,
        artifact_dir=tmp_path / "artifacts",
        repo_dir=OPENBAO_DIR,
    )
    await container.store.initialize()
    status = await container.repo_sync.sync_repo(
        repo_url="https://github.com/openbao/openbao", skip_network=True
    )
    assert status["review_item_id"] is None


async def test_old_sqlite_review_queue_is_rebuilt_to_take_repo_sync_items(tmp_path: Path) -> None:
    import sqlite3

    from app.adapters.mock.sqlite_store import SQLiteCapabilityStore

    db_file = tmp_path / "old.db"
    conn = sqlite3.connect(db_file)
    conn.executescript(
        """
        CREATE TABLE review_queue (
            id TEXT PRIMARY KEY,
            item_type TEXT NOT NULL CHECK (item_type IN ('pr_capability_update', 'field_voice_note')),
            payload_json TEXT NOT NULL,
            submitted_by TEXT NOT NULL,
            source_role TEXT NOT NULL,
            trust_score REAL NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            reviewed_by TEXT,
            reviewed_at TEXT
        );
        INSERT INTO review_queue VALUES ('rev-old', 'field_voice_note', '{}', 'u', 'support_engineer', 0.85, 'pending', NULL, NULL);
        """
    )
    conn.commit()
    conn.close()

    store = SQLiteCapabilityStore(str(db_file))
    await store.initialize()
    new_id = await store.enqueue_review_item(
        {
            "item_type": "repo_sync",
            "payload_json": {"repo_slug": "acme/x"},
            "submitted_by": "dev-1",
            "source_role": "core_dev",
        }
    )
    ids = {i["id"] for i in await store.list_review_items()}
    assert ids == {"rev-old", new_id}


async def test_openbao_fork_under_another_name_waits_for_review(tmp_path: Path) -> None:
    """Only the canonical demo repo is auto-approved; a fork's records never replace it."""
    if not (OPENBAO_DIR / "CODEOWNERS").is_file():
        pytest.skip("openbao checkout not present")
    db_file = tmp_path / "fork.db"
    container = build_container(
        settings=Settings(sutra_env="mock", database_url=str(db_file)),
        db_path=db_file,
        artifact_dir=tmp_path / "artifacts",
        repo_dir=OPENBAO_DIR,
    )
    await container.store.initialize()
    await container.repo_sync.sync_repo(
        repo_url="https://github.com/openbao/openbao", skip_network=True
    )
    canonical = await container.store.lookup_capability(
        product="PostgreSQL 16", capability_key="rotate_password", approved_only=True
    )
    assert canonical

    container.repo_sync.cache_root = tmp_path / "synced"
    container.repo_sync.cache_root.mkdir()
    (container.repo_sync.cache_root / "acme__openbao").symlink_to(OPENBAO_DIR)
    status = await container.repo_sync.sync_repo(
        repo_url="https://github.com/acme/openbao", skip_network=True
    )
    assert status["review_item_id"] is not None

    approved_after = await container.store.lookup_capability(
        product="PostgreSQL 16", capability_key="rotate_password", approved_only=True
    )
    assert {r["id"] for r in approved_after} == {r["id"] for r in canonical}
    everything = await container.store.lookup_capability(
        product="PostgreSQL 16", capability_key="rotate_password", approved_only=False
    )
    fork_rows = [r for r in everything if r["id"].startswith("fork-acme-openbao-")]
    assert fork_rows and all(r["review_status"] == "pending" for r in fork_rows)

    item = await container.store.approve_review_item(status["review_item_id"], reviewer="lead-1")
    promoted = await container.knowledge_builder.promote_review_item(item, approver="lead-1")
    assert set(promoted["capability_ids"]) >= {r["id"] for r in fork_rows}
    now_approved = await container.store.lookup_capability(
        product="PostgreSQL 16", capability_key="rotate_password", approved_only=True
    )
    assert {r["id"] for r in fork_rows} <= {r["id"] for r in now_approved}
