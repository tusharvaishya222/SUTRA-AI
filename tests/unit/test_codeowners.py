"""Unit tests for openbao/openbao CODEOWNERS parser & role-safe owner routing."""

from __future__ import annotations

from pathlib import Path

from app.agent.codeowners import CodeOwnersRouter
from app.core.auth import UserContext

REPO_ROOT = Path(__file__).resolve().parents[2]
OPENBAO_CODEOWNERS = REPO_ROOT / ".cache" / "openbao-repo" / "CODEOWNERS"


def test_real_openbao_codeowners_matching_and_precedence() -> None:
    router = CodeOwnersRouter(OPENBAO_CODEOWNERS)
    assert len(router.rules) > 10

    # Exact file rule
    changelog = router.resolve("/CHANGELOG.md")
    assert "@openbao/openbao-core-committers" in changelog["owners"]

    # Kubernetes directory prefix rule
    k8s = router.resolve("k8s-connector")
    assert "@openbao/openbao-k8s-committers" in k8s["owners"]

    # Wildcard fallback for PostgreSQL / SSH connectors
    pg = router.resolve("pg-connector")
    assert "@openbao/openbao-org-maintainers" in pg["owners"]


def test_codeowners_role_safe_projection() -> None:
    router = CodeOwnersRouter(OPENBAO_CODEOWNERS)
    support = UserContext(user_id="s-1", role="support_engineer")
    dev = UserContext(user_id="d-1", role="core_dev")

    res_support = router.resolve_for_role("pg-connector", support)
    assert "owners" in res_support
    assert "resolved_path" not in res_support
    assert "matched_rule" not in res_support

    res_dev = router.resolve_for_role("pg-connector", dev)
    assert res_dev["resolved_path"] == "internal/builtin/database/postgresql/postgresql.go"
