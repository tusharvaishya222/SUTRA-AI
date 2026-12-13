"""Idempotent CLI database seeder syncing openbao/openbao and synthesized enterprise fixtures."""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.adapters.mock.sqlite_store import SQLiteCapabilityStore
from app.agent.openbao_scanner import OpenBaoScanner
from app.core.config import get_settings

CAPABILITY_EXPORT_SCHEMA_VERSION = "1.0"


def _default_repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


async def seed_database(
    db_path: str | Path | None = None,
    repo_dir: Path | None = None,
    fixtures_dir: Path | None = None,
) -> dict[str, int]:
    """Initialize SQLite schema and idempotently seed capabilities, caveats, tenants, drift & review queue."""
    settings = get_settings()
    root = _default_repo_root()
    resolved_db = db_path or settings.database_url
    resolved_repo = repo_dir or (root / ".cache" / "openbao-repo")
    resolved_fixtures = fixtures_dir or (root / "fixtures" / "synthetic-enterprise")

    store = SQLiteCapabilityStore(resolved_db)
    await store.initialize()

    scanner = OpenBaoScanner(resolved_repo)
    capabilities = scanner.build_capabilities()
    for cap in capabilities:
        await store.upsert_capability(cap)

    tenants = json.loads((resolved_fixtures / "tenants.json").read_text(encoding="utf-8"))
    for tenant in tenants:
        await store.upsert_tenant(tenant)

    caveats = json.loads((resolved_fixtures / "jira_caveats.json").read_text(encoding="utf-8"))
    for caveat in caveats:
        await store.upsert_jira_caveat(caveat)

    now = datetime.now(UTC).isoformat()
    await store.create_drift_alert(
        {
            "id": "drift-seed-pg-scram",
            "pr_number": 901,
            "commit_sha": "seedopenbao901",
            "connector": "pg-connector",
            "doc_path": "website/content/docs/secrets/databases/postgresql.mdx",
            "doc_claim": "PostgreSQL docs list password_authentication='scram-sha-256' without noting v3.9 connector gate.",
            "code_path": "internal/builtin/database/postgresql/passwordauthentication.go",
            "code_truth": "passwordAuthenticationSCRAMSHA256 gated to pg-connector v3.9+ (PAM-4821).",
            "severity": "high",
            "status": "open",
            "detected_at": now,
        }
    )

    await store.enqueue_review_item(
        {
            "id": "rev-seed-pr-1",
            "item_type": "pr_capability_update",
            "payload_json": {
                "product": "Valkey 7",
                "connector": "valkey-connector",
                "connector_version": "v3.9",
                "summary": "Added tls_acl username_template validation in valkey.go",
            },
            "submitted_by": "openbao-ci-bot",
            "source_role": "core_dev",
            "trust_score": 0.94,
            "status": "pending",
        }
    )
    await store.enqueue_review_item(
        {
            "id": "rev-seed-note-1",
            "item_type": "field_voice_note",
            "payload_json": {
                "product": "PostgreSQL 16",
                "connector": "pg-connector",
                "auth_mode": "md5_tls",
                "note_text": "Field note: verify sslmode=verify-full CA chain before cutover on PAM 5.4.",
            },
            "submitted_by": "arjun-se",
            "source_role": "field_se",
            "trust_score": 0.82,
            "status": "pending",
        }
    )

    return {
        "capabilities": await store.count_rows("capabilities"),
        "tenants": await store.count_rows("tenants"),
        "jira_caveats": await store.count_rows("jira_caveats"),
        "drift_alerts": await store.count_rows("drift_alerts"),
        "review_queue": await store.count_rows("review_queue"),
    }


def _resolve_openbao_commit(repo_dir: Path) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo_dir), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def export_capabilities_json(
    path: str | Path,
    repo_dir: Path | None = None,
) -> dict[str, Any]:
    """Scan OpenBao capabilities and write a versioned JSON export without touching SQLite."""
    resolved_repo = repo_dir or (_default_repo_root() / ".cache" / "openbao-repo")
    scanner = OpenBaoScanner(resolved_repo)
    capabilities = scanner.build_capabilities()
    payload: dict[str, Any] = {
        "schema_version": CAPABILITY_EXPORT_SCHEMA_VERSION,
        "exported_at": datetime.now(UTC).isoformat(),
        "openbao_commit": _resolve_openbao_commit(resolved_repo),
        "capabilities": capabilities,
    }
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return payload


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Seed Sutra SQLite database or export OpenBao capabilities to JSON."
    )
    parser.add_argument(
        "--export-json",
        metavar="PATH",
        help="Export scanned capabilities to JSON at PATH without touching the SQLite database.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> None:
    args = _build_parser().parse_args(argv)
    if args.export_json:
        payload = export_capabilities_json(args.export_json)
        print(f"Exported {len(payload['capabilities'])} capabilities to {args.export_json}")
        return
    counts = asyncio.run(seed_database())
    print("Seeded Sutra SQLite database:", json.dumps(counts))


if __name__ == "__main__":
    main()
