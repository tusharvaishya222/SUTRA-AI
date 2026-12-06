"""Console replay of hand-labelled real openbao/openbao PRs (fixtures/drift)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app.adapters.gcp.gemini_vertex import GeminiVertexProvider
from app.core.auth import UserContext, issue_session_token
from app.core.config import Settings
from app.core.container import build_container
from app.main import create_app
from app.seed import seed_database

REPO_ROOT = Path(__file__).resolve().parents[2]
LABELS = REPO_ROOT / "fixtures" / "drift" / "openbao_labeled_prs.jsonl"
VALKEY_SHA = "041e5a1e5"  # #1923 valkey connection_url: labelled drift, caught by the rules
SSH_SHA = "d498060f6"  # SSH wildcard security fix: labelled drift, missed by the rules


@pytest.mark.integration
async def test_real_pr_list_and_replay(tmp_path: Path) -> None:
    if not LABELS.exists():
        pytest.skip("labelled PR fixture missing")
    db_file = tmp_path / "real.db"
    await seed_database(
        db_path=db_file,
        repo_dir=REPO_ROOT / ".cache" / "openbao-repo",
        fixtures_dir=REPO_ROOT / "fixtures" / "synthetic-enterprise",
    )
    container = build_container(
        settings=Settings(
            sutra_env="mock", database_url=str(db_file), drift_labels_path=str(LABELS)
        ),
        db_path=db_file,
        artifact_dir=tmp_path / "artifacts",
        repo_dir=REPO_ROOT / ".cache" / "openbao-repo",
    )
    app = create_app(container=container)
    sup = {"X-Sutra-Demo-Role": "support_engineer"}
    dev = {"X-Sutra-Demo-Role": "core_dev"}

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://api"
    ) as client:
        listing = (await client.get("/api/console/real-prs", headers=sup)).json()
        items = listing["items"]
        assert listing["detector"] == "rules"
        assert len(items) == 42
        assert sum(i["expected_drift"] for i in items) == 11
        assert items[0]["expected_drift"] is True  # drift rows come first
        assert all("diff_text" not in i for i in items)
        assert all(i["commit_url"].startswith("https://github.com/openbao/openbao/commit/") for i in items)

        # Support engineers can browse but not run drift checks.
        denied = await client.post(f"/api/console/real-prs/{VALKEY_SHA}/replay", headers=sup)
        assert denied.status_code == 403

        caught = (await client.post(f"/api/console/real-prs/{VALKEY_SHA}/replay", headers=dev)).json()
        assert caught["verdict"] == "caught"
        assert caught["alert_id"]
        drift = (await client.get("/api/console/drift", headers=dev)).json()["items"]
        assert any(a["id"] == caught["alert_id"] for a in drift)

        missed = (await client.post(f"/api/console/real-prs/{SSH_SHA}/replay", headers=dev)).json()
        assert missed["verdict"] == "missed"
        assert missed["alert_id"] is None

        unknown = await client.post("/api/console/real-prs/deadbeefcafe/replay", headers=dev)
        assert unknown.status_code == 404


@pytest.mark.integration
@pytest.mark.parametrize("text", ["not-json {{{", None], ids=["malformed-json", "no-text"])
async def test_real_pr_replay_vertex_failure_returns_no_alert(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str | None
) -> None:
    db_file = tmp_path / "replay.db"
    container = build_container(
        settings=Settings(
            sutra_env="hybrid",
            voice_live_enabled=False,
            text_llm_provider="vertex",
            drift_labels_path=str(LABELS),
            gemini_fast_model="gemini-3.5-flash",
        ),
        db_path=db_file,
        artifact_dir=tmp_path / "artifacts",
        repo_dir=REPO_ROOT / ".cache" / "openbao-repo",
    )
    await container.store.initialize()
    assert isinstance(container.llm, GeminiVertexProvider)
    fake_client = SimpleNamespace(
        models=SimpleNamespace(generate_content=lambda **kwargs: SimpleNamespace(text=text))
    )
    monkeypatch.setattr(container.llm, "_client", fake_client)
    transport = httpx.ASGITransport(app=create_app(container=container), raise_app_exceptions=False)
    token = issue_session_token(
        UserContext(user_id="replay-dev", role="core_dev"),
        container.settings.sutra_jwt_secret,
    )

    async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
        response = await client.post(
            f"/api/console/real-prs/{VALKEY_SHA}/replay",
            headers={"Authorization": f"Bearer {token}"},
        )

    assert response.status_code == 200, response.text
    result = response.json()
    assert result["drift_detected"] is False
    assert result["alert_id"] is None
    assert "classifier failed" in result["reason"].lower()
    assert result["model_id"] == container.settings.gemini_fast_model
