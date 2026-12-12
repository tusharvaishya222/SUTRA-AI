"""Integration tests for GitHub repo sync, native PR webhook, and naive-user unverified fallback."""

from __future__ import annotations

import hashlib
import hmac
import importlib.util
import json
import sys
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from app.core.config import Settings
from app.core.container import build_container
from app.main import create_app
from app.seed import seed_database

REPO_ROOT = Path(__file__).resolve().parents[2]
MOCK_SERVICES_DIR = REPO_ROOT / "mock-services"


def _load_mock_app():
    pkg_name = "sutra_mock_services_gh_test"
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


def _sign(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


@pytest.mark.integration
async def test_native_github_webhooks_repo_sync_and_naive_fallback(tmp_path: Path) -> None:
    db_file = tmp_path / "gh.db"
    await seed_database(
        db_path=db_file,
        repo_dir=REPO_ROOT / ".cache" / "openbao-repo",
        fixtures_dir=REPO_ROOT / "fixtures" / "synthetic-enterprise",
    )
    secret = "test-gh-secret"
    mock_app = _load_mock_app()

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=mock_app), base_url="http://mock"
    ) as mock_client:
        container = build_container(
            settings=Settings(
                sutra_env="mock",
                database_url=str(db_file),
                github_webhook_secret=secret,
            ),
            db_path=db_file,
            artifact_dir=tmp_path / "artifacts",
            repo_dir=REPO_ROOT / ".cache" / "openbao-repo",
            http_client=mock_client,
        )
        await container.knowledge_builder.index_approved_knowledge()
        app = create_app(container=container)

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://api"
        ) as client:
            sup_headers = {"X-Sutra-Demo-Role": "support_engineer"}
            dev_headers = {"X-Sutra-Demo-Role": "core_dev"}

            # 1. Native GitHub ping event
            ping_resp = await client.post(
                "/api/webhooks/github/pr",
                headers={"X-GitHub-Event": "ping"},
                json={"zen": "Keep it logically awesome.", "hook_id": 42},
            )
            assert ping_resp.status_code == 200
            assert ping_resp.json()["event"] == "ping"

            # 2. Unmerged pull_request event is ignored
            opened_resp = await client.post(
                "/api/webhooks/github/pr",
                headers={"X-GitHub-Event": "pull_request"},
                json={
                    "action": "opened",
                    "number": 701,
                    "pull_request": {"number": 701, "merged": False},
                    "repository": {"full_name": "openbao/openbao"},
                },
            )
            assert opened_resp.status_code == 200
            assert opened_resp.json()["ignored"] is True
            assert opened_resp.json()["reason"] == "pr_not_merged"

            # 3. Merged native pull_request event -> invalid HMAC -> 401
            merged_payload = {
                "action": "closed",
                "number": 1442,
                "pull_request": {
                    "number": 1442,
                    "merged": True,
                    "merge_commit_sha": "ghmerged1442",
                    "title": "feat(oracle): enforce v3.9 min_version for pdb_reconcile",
                },
                "repository": {"full_name": "openbao/openbao"},
                "diff_text": (
                    "diff --git a/internal/builtin/database/oracle/oracle.go "
                    "b/internal/builtin/database/oracle/oracle.go\n"
                    "+// min_version: \"v3.9\" required for pdb_reconcile\n"
                    "+if pluginVersion < \"v3.9\" { return fmt.Errorf(\"requires v3.9+\") }\n"
                ),
                "doc_excerpt": "Docs still mention v3.8 compatibility for pdb_reconcile.",
            }
            raw_bytes = json.dumps(merged_payload).encode("utf-8")

            bad_sig_resp = await client.post(
                "/api/webhooks/github",
                content=raw_bytes,
                headers={
                    "Content-Type": "application/json",
                    "X-GitHub-Event": "pull_request",
                    "X-Hub-Signature-256": "sha256=deadbeef",
                },
            )
            assert bad_sig_resp.status_code == 401

            # 4. Valid HMAC -> drift alert created & attributed to github_native_webhook
            ok_sig_resp = await client.post(
                "/api/webhooks/github/pr",
                content=raw_bytes,
                headers={
                    "Content-Type": "application/json",
                    "X-GitHub-Event": "pull_request",
                    "X-Hub-Signature-256": _sign(raw_bytes, secret),
                },
            )
            assert ok_sig_resp.status_code == 200
            gh_res = ok_sig_resp.json()
            assert gh_res["drift_detected"] is True
            assert gh_res["source"] == "github_native_webhook"
            assert gh_res["alert_id"] is not None

            # 5. Repo status ACL & sync-repo RBAC + URL validation
            st_sup = (await client.get("/api/console/repo-status", headers=sup_headers)).json()
            assert "local_path" not in st_sup
            assert st_sup["repo_slug"] == "openbao/openbao"

            st_dev = (await client.get("/api/console/repo-status", headers=dev_headers)).json()
            assert "local_path" in st_dev

            sync_forbidden = await client.post(
                "/api/console/sync-repo",
                headers=sup_headers,
                json={"repo_url": "https://github.com/openbao/openbao", "skip_network": True},
            )
            assert sync_forbidden.status_code == 403

            sync_bad_url = await client.post(
                "/api/console/sync-repo",
                headers=dev_headers,
                json={"repo_url": "http://evil.local/repo", "skip_network": True},
            )
            assert sync_bad_url.status_code == 400

            sync_ok = await client.post(
                "/api/console/sync-repo",
                headers=dev_headers,
                json={
                    "repo_url": "https://github.com/openbao/openbao",
                    "branch": "main",
                    "skip_network": True,
                },
            )
            assert sync_ok.status_code == 200
            sync_data = sync_ok.json()
            assert sync_data["repo_slug"] == "openbao/openbao"
            assert sync_data["capabilities_count"] > 0
            assert sync_data["last_synced_at"] is not None

        # 6. Naive-user free-form unknown DB queries route to unverified RFE,
        # while barge-in Hinglish scram phrase still resolves to PostgreSQL 16 v3.9 vs v3.8.
        with TestClient(app) as tc:
            for query in (
                "Kya OpenBao QuantumDB support karta hai?",
                "OpenBao Aurora DSQL support karta hai kya?",
                "MongoDB 7 rotation chalega?",
            ):
                with tc.websocket_connect(
                    f"/ws/voice/naive-{abs(hash(query)) % 10000}?role=support_engineer"
                ) as ws:
                    assert ws.receive_json()["type"] == "session.ready"
                    ws.send_json({"type": "text.utterance", "text": query})
                    events = []
                    audio_seen = False
                    while True:
                        msg = ws.receive()
                        if msg.get("bytes") is not None:
                            audio_seen = True
                        elif msg.get("text") is not None:
                            evt = json.loads(msg["text"])
                            events.append(evt)
                            if evt["type"] == "metrics.turn" and audio_seen:
                                break
                        if audio_seen and any(e["type"] == "metrics.turn" for e in events):
                            break
                    agent_msgs = [
                        e["text"]
                        for e in events
                        if e.get("type") == "transcript.final" and e.get("speaker") == "agent"
                    ]
                    # Hinglish questions get a Hinglish "can't verify" answer, never a support claim.
                    assert any("verify nahi kar sakta" in m for m in agent_msgs), (query, agent_msgs)
                    assert not any("chalega." in m for m in agent_msgs), (query, agent_msgs)
                    assert any(e.get("type") == "action.proposal" for e in events)

            with tc.websocket_connect("/ws/voice/barge-check?role=support_engineer") as ws:
                assert ws.receive_json()["type"] == "session.ready"
                ws.send_json({"type": "text.utterance", "text": "Ruko—auth scram-sha-256 hai!"})
                events = []
                audio_seen = False
                while True:
                    msg = ws.receive()
                    if msg.get("bytes") is not None:
                        audio_seen = True
                    elif msg.get("text") is not None:
                        evt = json.loads(msg["text"])
                        events.append(evt)
                        if evt["type"] == "metrics.turn" and audio_seen:
                            break
                    if audio_seen and any(e["type"] == "metrics.turn" for e in events):
                        break
                agent_msgs = [
                    e["text"]
                    for e in events
                    if e.get("type") == "transcript.final" and e.get("speaker") == "agent"
                ]
                assert any("v3.9" in m and "v3.8" in m for m in agent_msgs)
