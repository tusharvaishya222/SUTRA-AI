"""Unit tests for capability JSON export and unchanged default seeding."""

from __future__ import annotations

import json
import re
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

from app.agent.openbao_scanner import OpenBaoScanner
from app.core.config import Settings
from app.seed import export_capabilities_json, main, seed_database

REPO_ROOT = Path(__file__).resolve().parents[2]
OPENBAO_DIR = REPO_ROOT / ".cache" / "openbao-repo"
CAPABILITIES_FIXTURE = REPO_ROOT / "fixtures" / "synthetic-enterprise" / "capabilities.json"

EXPECTED_CAPABILITY_FIELDS = {
    "id",
    "product",
    "product_version",
    "connector",
    "connector_version",
    "capability_key",
    "auth_mode",
    "config_constraints_json",
    "status",
    "release_citation",
    "code_provenance_json",
    "trust_score",
    "review_status",
    "approved_by",
    "updated_at",
}


def test_committed_capabilities_fixture_shape() -> None:
    assert CAPABILITIES_FIXTURE.is_file()
    raw = CAPABILITIES_FIXTURE.read_text(encoding="utf-8")
    assert raw.endswith("\n")

    data = json.loads(raw)
    assert data["schema_version"] == "1.0"

    exported_at = datetime.fromisoformat(data["exported_at"])
    assert exported_at.tzinfo is not None

    assert re.fullmatch(r"[0-9a-f]{40}", data["openbao_commit"])

    capabilities = data["capabilities"]
    assert isinstance(capabilities, list)
    assert len(capabilities) > 0
    for cap in capabilities:
        assert EXPECTED_CAPABILITY_FIELDS.issubset(cap.keys())
        assert isinstance(cap["config_constraints_json"], dict)
        assert isinstance(cap["code_provenance_json"], dict)


def test_export_capabilities_json_nested_dirs_and_no_db(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if not OpenBaoScanner(OPENBAO_DIR).is_present():
        pytest.skip("openbao checkout not present")

    def _forbid_store(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("export mode must not touch SQLiteCapabilityStore")

    monkeypatch.setattr("app.seed.SQLiteCapabilityStore", _forbid_store)

    out_path = tmp_path / "nested" / "export" / "capabilities.json"
    payload = export_capabilities_json(out_path, repo_dir=OPENBAO_DIR)

    assert out_path.is_file()
    raw = out_path.read_text(encoding="utf-8")
    assert raw.endswith("\n")

    written = json.loads(raw)
    assert written == payload
    assert written["schema_version"] == "1.0"
    assert datetime.fromisoformat(written["exported_at"]).tzinfo is not None

    expected_commit = subprocess.run(
        ["git", "-C", str(OPENBAO_DIR), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    assert written["openbao_commit"] == expected_commit
    assert re.fullmatch(r"[0-9a-f]{40}", written["openbao_commit"])

    assert len(written["capabilities"]) == len(OpenBaoScanner(OPENBAO_DIR).build_capabilities())

    cli_out = tmp_path / "cli" / "sub" / "capabilities.json"
    main(["--export-json", str(cli_out)])
    assert cli_out.is_file()
    cli_data = json.loads(cli_out.read_text(encoding="utf-8"))
    assert cli_data["openbao_commit"] == expected_commit
    assert len(cli_data["capabilities"]) == len(written["capabilities"])


async def test_default_seed_database_unchanged(tmp_path: Path) -> None:
    db_file = tmp_path / "seed_default.db"
    counts = await seed_database(
        db_path=db_file,
        repo_dir=OPENBAO_DIR,
        fixtures_dir=REPO_ROOT / "fixtures" / "synthetic-enterprise",
    )

    assert db_file.is_file()
    assert set(counts.keys()) == {
        "capabilities",
        "tenants",
        "jira_caveats",
        "drift_alerts",
        "review_queue",
    }
    assert counts["capabilities"] >= 36
    assert counts["tenants"] == 4
    assert counts["jira_caveats"] == 6
    assert counts["drift_alerts"] == 1
    assert counts["review_queue"] == 2


def test_main_without_flags_runs_seed_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli_db = tmp_path / "cli_default.db"
    monkeypatch.setattr(
        "app.seed.get_settings",
        lambda: Settings(database_url=str(cli_db)),
    )
    main([])
    assert cli_db.is_file()
