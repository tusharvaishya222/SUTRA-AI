"""Unit tests for OpenBaoScanner against the real sparse-synced openbao/openbao repo."""

from __future__ import annotations

import json
from pathlib import Path

from app.agent.openbao_scanner import OpenBaoScanner

REPO_ROOT = Path(__file__).resolve().parents[2]
OPENBAO_DIR = REPO_ROOT / ".cache" / "openbao-repo"


def test_openbao_sparse_checkout_is_present() -> None:
    scanner = OpenBaoScanner(OPENBAO_DIR)
    assert scanner.is_present(), "Run scripts/sync-openbao.ps1 before running scanner tests"
    db_plugins = scanner.discover_database_plugins()
    assert {"postgresql", "mysql", "cassandra", "valkey", "influxdb"}.issubset(set(db_plugins))
    ssh_files = scanner.discover_ssh_files()
    assert any("path_config_ca.go" in f for f in ssh_files)
    docs = scanner.discover_doc_paths()
    assert any("postgresql.mdx" in d for d in docs)


def test_scanner_extracts_real_scram_provenance_and_slide6_matrix() -> None:
    scanner = OpenBaoScanner(OPENBAO_DIR)
    scram_match = scanner.find_symbol_line(
        "internal/builtin/database/postgresql/scram/scram.go",
        r"\bfunc\b",
        "scram.Hash",
    )
    assert scram_match.line > 1
    assert scram_match.file == "internal/builtin/database/postgresql/scram/scram.go"

    caps = scanner.build_capabilities()
    pg_scram = [
        c
        for c in caps
        if c["product"] == "PostgreSQL 16"
        and c["capability_key"] == "rotate_password"
        and c["auth_mode"] == "scram-sha-256"
    ]
    by_ver = {c["connector_version"]: c for c in pg_scram}
    assert by_ver["v3.6"]["status"] == "unsupported"
    assert by_ver["v3.7"]["status"] == "unsupported"
    assert by_ver["v3.8"]["status"] == "unsupported"
    assert by_ver["v3.9"]["status"] == "supported"

    prov = by_ver["v3.9"]["code_provenance_json"]
    if isinstance(prov, str):
        prov = json.loads(prov)
    assert prov["repo"] == "openbao/openbao"
    assert prov["file"] == "internal/builtin/database/postgresql/scram/scram.go"
    assert prov["line"] == scram_match.line
