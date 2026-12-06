"""The shared hosted demo stays on openbao/openbao and only accepts signed GitHub webhooks."""

from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path

import httpx
import pytest

from app.agent.github_repo_sync import GitHubRepoSyncService
from app.core.config import Settings
from app.core.container import build_container
from app.main import create_app
from app.seed import seed_database

REPO_ROOT = Path(__file__).resolve().parents[2]
DEV = {"X-Sutra-Demo-Role": "core_dev"}
SUPPORT = {"X-Sutra-Demo-Role": "support_engineer"}

SAMPLE = {
    "pr_number": 1501,
    "title": "feat(oracle): gate pdb_reconcile to v3.9+",
    "diff_text": (
        "diff --git a/internal/builtin/database/oracle/oracle.go b/internal/builtin/database/oracle/oracle.go\n"
        "--- a/internal/builtin/database/oracle/oracle.go\n"
        "+++ b/internal/builtin/database/oracle/oracle.go\n"
        "@@ -90,4 +90,6 @@\n"
        '+// min_version: "v3.9" required for pdb_reconcile\n'
        '+if pluginVersion < "v3.9" { return fmt.Errorf("PDB reconcile requires v3.9+") }'
    ),
    "doc_excerpt": "Docs claim Oracle 19c PDB reconcile works in v3.8; PR diff gates it to v3.9.",
}

GITHUB_EVENT = {
    "action": "closed",
    "number": 77,
    "pull_request": {"number": 77, "merged": True, "merge_commit_sha": "abc77"},
    "repository": {"full_name": "openbao/openbao"},
    "diff_text": SAMPLE["diff_text"],
    "doc_excerpt": SAMPLE["doc_excerpt"],
}


async def _client(tmp_path: Path, **settings: object) -> httpx.AsyncClient:
    db_file = tmp_path / "lock.db"
    await seed_database(
        db_path=db_file,
        repo_dir=REPO_ROOT / ".cache" / "openbao-repo",
        fixtures_dir=REPO_ROOT / "fixtures" / "synthetic-enterprise",
    )
    # Hosted mode refuses to start with the dev JWT secret.
    settings.setdefault("sutra_jwt_secret", "test-only-jwt-secret-0123456789abcdef")
    container = build_container(
        settings=Settings(sutra_env="mock", database_url=str(db_file), **settings),  # type: ignore[arg-type]
        db_path=db_file,
        artifact_dir=tmp_path / "artifacts",
        repo_dir=REPO_ROOT / ".cache" / "openbao-repo",
    )
    app = create_app(container=container)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api")


def _signed(body: bytes, secret: str) -> dict[str, str]:
    sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return {"X-Hub-Signature-256": sig, "X-GitHub-Event": "pull_request", "Content-Type": "application/json"}


@pytest.mark.integration
async def test_hosted_repo_sync_is_pinned_to_openbao(tmp_path: Path) -> None:
    async with await _client(tmp_path, sutra_hosted=True) as client:
        status_body = (await client.get("/api/console/repo-status", headers=DEV)).json()
        assert status_body["pinned"] is True

        other = await client.post(
            "/api/console/sync-repo",
            headers=DEV,
            json={"repo_url": "https://github.com/torvalds/linux"},
        )
        assert other.status_code == 403
        assert "pinned to openbao/openbao" in other.json()["detail"]

        bad = await client.post(
            "/api/console/sync-repo", headers=DEV, json={"repo_url": "https://gitlab.com/a/b"}
        )
        assert bad.status_code == 400

        ok = await client.post(
            "/api/console/sync-repo",
            headers=DEV,
            json={"repo_url": "https://github.com/openbao/openbao", "skip_network": True},
        )
        assert ok.status_code == 200
        assert ok.json()["repo_slug"] == "openbao/openbao"


@pytest.mark.integration
async def test_hosted_webhooks_need_a_real_signature(tmp_path: Path) -> None:
    body = json.dumps(GITHUB_EVENT).encode()

    # Default secret is in the source code, so a hosted demo rejects every webhook.
    async with await _client(tmp_path / "a", sutra_hosted=True) as client:
        unsigned = await client.post(
            "/api/webhooks/github/pr", content=body, headers={"Content-Type": "application/json"}
        )
        assert unsigned.status_code == 401
        signed_default = await client.post(
            "/api/webhooks/github/pr", content=body, headers=_signed(body, "dev-local-webhook-secret")
        )
        assert signed_default.status_code == 401

    # With a real secret configured, only correctly signed events get through.
    secret = "s3cret-for-test"
    async with await _client(tmp_path / "b", sutra_hosted=True, github_webhook_secret=secret) as client:
        forged = await client.post(
            "/api/webhooks/github/pr", content=body, headers=_signed(body, "wrong")
        )
        assert forged.status_code == 401
        good = await client.post(
            "/api/webhooks/github/pr", content=body, headers=_signed(body, secret)
        )
        assert good.status_code == 200
        assert good.json()["source"] == "github_native_webhook"


@pytest.mark.integration
async def test_sample_webhook_button_is_role_checked(tmp_path: Path) -> None:
    async with await _client(tmp_path, sutra_hosted=True) as client:
        denied = await client.post("/api/console/sample-webhook", headers=SUPPORT, json=SAMPLE)
        assert denied.status_code == 403

        res = await client.post("/api/console/sample-webhook", headers=DEV, json=SAMPLE)
        assert res.status_code == 200, res.text
        assert res.json()["repo_full_name"] == "openbao/openbao"

        too_big = await client.post(
            "/api/console/sample-webhook", headers=DEV, json={**SAMPLE, "diff_text": "x" * 20_001}
        )
        assert too_big.status_code == 400


async def test_missing_git_is_reported_not_raised(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def no_git(*_args: object, **_kwargs: object) -> None:
        raise FileNotFoundError("git")

    monkeypatch.setattr("asyncio.create_subprocess_exec", no_git)
    service = GitHubRepoSyncService.__new__(GitHubRepoSyncService)
    rc, msg = await service._run_git(["clone", "https://github.com/a/b.git", str(tmp_path / "x")])
    assert rc == 127 and "not installed" in msg
