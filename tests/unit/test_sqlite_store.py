"""Unit tests for SQLiteCapabilityStore and LocalArtifactStore."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.adapters.mock.local_artifacts import LocalArtifactStore
from app.adapters.mock.sqlite_store import SQLiteCapabilityStore, resolve_sqlite_path


def test_resolve_sqlite_path() -> None:
    assert resolve_sqlite_path("sqlite+aiosqlite:///./data/sutra.db") == "./data/sutra.db"
    assert resolve_sqlite_path("sqlite:///tmp/test.db") == "tmp/test.db"
    assert resolve_sqlite_path(":memory:") == ":memory:"


async def test_sqlite_store_capability_lookup_and_zero_guess(tmp_path: Path) -> None:
    store = SQLiteCapabilityStore(tmp_path / "unit.db")
    await store.initialize()

    await store.upsert_capability(
        {
            "id": "pg16-scram-v39",
            "product": "PostgreSQL 16",
            "product_version": "16",
            "connector": "pg-connector",
            "connector_version": "v3.9",
            "capability_key": "rotate_password",
            "auth_mode": "scram-sha-256",
            "status": "supported",
            "release_citation": "pg-connector v3.9 release manifest",
            "code_provenance_json": {"file": "scram.go", "line": 42},
        }
    )

    found = await store.lookup_capability("PostgreSQL 16", "rotate_password", "scram-sha-256")
    assert len(found) == 1
    assert found[0]["status"] == "supported"

    unknown = await store.lookup_capability("CockroachDB 24", "rotate_password", "kerberos_fips")
    assert unknown == []


async def test_drift_deduplication_and_atomic_execution(tmp_path: Path) -> None:
    store = SQLiteCapabilityStore(tmp_path / "dedup.db")
    await store.initialize()

    alert = {
        "id": "drift-1",
        "pr_number": 505,
        "commit_sha": "abc123",
        "connector": "pg-connector",
        "doc_path": "website/content/docs/secrets/databases/postgresql.mdx",
        "doc_claim": "Claim",
        "code_path": "internal/builtin/database/postgresql/postgresql.go",
        "code_truth": "Truth",
    }
    first_id = await store.create_drift_alert(alert)
    second_id = await store.create_drift_alert({**alert, "id": "drift-2"})
    assert first_id == second_id == "drift-1"
    assert await store.count_rows("drift_alerts") == 1

    await store.create_pending_action(
        {
            "action_id": "act-1",
            "session_id": "sess-1",
            "user_id": "u-1",
            "tenant_id": "finbank",
            "action_type": "stage_pack",
            "payload_json": {"target_version": "v3.9"},
            "payload_hash": "hash123",
            "readback_text": "Stage v3.9?",
            "status": "confirmed",
            "expires_at": "2099-01-01T00:00:00+00:00",
        }
    )
    assert await store.atomic_mark_action_executed("act-1", "aud-1") is True
    assert await store.atomic_mark_action_executed("act-1", "aud-2") is False


async def test_local_artifact_store_blocks_traversal(tmp_path: Path) -> None:
    artifacts = LocalArtifactStore(tmp_path / "artifacts")
    saved = await artifacts.save_json("briefs/brf-1.json", {"ok": True})
    assert Path(saved).is_file()
    loaded = await artifacts.load_json("briefs/brf-1.json")
    assert loaded == {"ok": True}

    with pytest.raises(ValueError, match="Path traversal rejected"):
        await artifacts.save_text("../../escape.txt", "nope")
