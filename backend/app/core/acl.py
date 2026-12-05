"""Layer 1 ACL: Pre-LLM role-based data projection and permission enforcement."""

from __future__ import annotations

import json
from typing import Any

from app.core.auth import DEV_ROLES, VALID_ROLES, UserContext


class PermissionDeniedError(Exception):
    """Raised when a role attempts an unauthorized read or governance mutation."""


_PERMISSION_ROLES: dict[str, frozenset[str]] = {
    "view_code_provenance": DEV_ROLES,
    "view_drift_summary": DEV_ROLES | {"l2_support"},
    "view_drift_details": DEV_ROLES,
    "fix_drift": DEV_ROLES,
    "ignore_drift": frozenset({"security_lead"}),
    "approve_review": frozenset({"security_lead"}),
    "sync_repo": DEV_ROLES,
    "stage_pack": VALID_ROLES - {"partner_tech"},
    "send_compat_brief": VALID_ROLES,
    "create_rfe_ticket": VALID_ROLES - {"partner_tech"},
}

_PROVENANCE_CONSTRAINT_KEYS = frozenset({"related_symbol", "file_line", "code_path", "source_file"})


def _parse_json_obj(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str) and raw.strip():
        return dict(json.loads(raw))
    return {}


def assert_permission(user_ctx: UserContext, permission: str) -> None:
    """Verify UserContext.role is permitted for the given capability/operation."""
    allowed = _PERMISSION_ROLES.get(permission)
    if allowed is None or user_ctx.role not in allowed:
        raise PermissionDeniedError(
            f"Role '{user_ctx.role}' is not permitted to perform '{permission}'"
        )


def project_capability_record(record: dict[str, Any], user_ctx: UserContext) -> dict[str, Any]:
    """Strip source-level provenance and symbol hints before LLM or non-dev REST delivery."""
    constraints = _parse_json_obj(
        record.get("config_constraints_json") or record.get("config_constraints")
    )
    if not user_ctx.can_view_code_provenance:
        constraints = {
            k: v for k, v in constraints.items() if k not in _PROVENANCE_CONSTRAINT_KEYS
        }

    projected: dict[str, Any] = {
        "id": record["id"],
        "product": record["product"],
        "product_version": record["product_version"],
        "connector": record["connector"],
        "connector_version": record["connector_version"],
        "capability_key": record["capability_key"],
        "auth_mode": record["auth_mode"],
        "config_constraints": constraints,
        "status": record["status"],
        "release_citation": record["release_citation"],
        "trust_score": record.get("trust_score", 1.0),
        "review_status": record.get("review_status", "approved"),
        "updated_at": record.get("updated_at"),
    }

    if user_ctx.can_view_code_provenance:
        prov = _parse_json_obj(
            record.get("code_provenance_json") or record.get("code_provenance")
        )
        file_path = prov.get("file", "")
        line_num = prov.get("line")
        if file_path and line_num:
            prov["file_line"] = f"{file_path}:{line_num}"
        projected["code_provenance"] = prov

    return projected


def project_jira_caveat(
    caveat: dict[str, Any], user_ctx: UserContext
) -> dict[str, Any] | None:
    """Filter Jira caveats by role: hidden for partners, no internal_notes for non-devs."""
    if not user_ctx.can_view_jira_public:
        return None

    affected = caveat.get("affected_versions_json") or caveat.get("affected_versions") or []
    if isinstance(affected, str):
        affected = json.loads(affected)

    projected: dict[str, Any] = {
        "ticket_id": caveat["ticket_id"],
        "product": caveat["product"],
        "connector": caveat["connector"],
        "affected_versions": list(affected),
        "fixed_in_version": caveat.get("fixed_in_version"),
        "severity": caveat["severity"],
        "summary_public": caveat["summary_public"],
        "status": caveat["status"],
    }
    if user_ctx.can_view_code_provenance:
        projected["internal_notes"] = caveat.get("internal_notes", "")
    return projected


def project_drift_alert(alert: dict[str, Any], user_ctx: UserContext) -> dict[str, Any]:
    """Project drift alerts: blocked for support/field/partner, summary for L2, full for devs."""
    assert_permission(user_ctx, "view_drift_summary")
    if user_ctx.can_view_drift_details:
        return dict(alert)
    return {
        "id": alert["id"],
        "connector": alert["connector"],
        "severity": alert["severity"],
        "status": alert["status"],
        "detected_at": alert["detected_at"],
        "summary": alert["doc_claim"],
    }
