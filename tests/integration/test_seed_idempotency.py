"""Integration test confirming database seeding is strictly idempotent."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.seed import seed_database

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.integration
async def test_seed_database_is_idempotent(tmp_path: Path) -> None:
    db_file = tmp_path / "seed_test.db"
    first_counts = await seed_database(
        db_path=db_file,
        repo_dir=REPO_ROOT / ".cache" / "openbao-repo",
        fixtures_dir=REPO_ROOT / "fixtures" / "synthetic-enterprise",
    )
    second_counts = await seed_database(
        db_path=db_file,
        repo_dir=REPO_ROOT / ".cache" / "openbao-repo",
        fixtures_dir=REPO_ROOT / "fixtures" / "synthetic-enterprise",
    )

    assert first_counts == second_counts
    assert first_counts["capabilities"] >= 36
    assert first_counts["tenants"] == 4
    assert first_counts["jira_caveats"] == 6
    assert first_counts["drift_alerts"] == 1
    assert first_counts["review_queue"] == 2
