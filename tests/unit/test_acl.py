"""Unit tests for auth.py and Layer 1 ACL projections (acl.py)."""

from __future__ import annotations

import base64
import json

import pytest
from fastapi import HTTPException

from app.core.acl import (
    PermissionDeniedError,
    assert_permission,
    project_capability_record,
    project_drift_alert,
    project_jira_caveat,
)
from app.core.auth import (
    VALID_ROLES,
    AuthError,
    UserContext,
    get_current_user,
    issue_session_token,
    resolve_user_context,
    verify_session_token,
)
from app.core.config import Settings

SECRET = "test-secret-key"


def _make_record() -> dict:
    return {
        "id": "pg16-scram-v3.9",
        "product": "PostgreSQL 16",
        "product_version": "16",
        "connector": "pg-connector",
        "connector_version": "v3.9",
        "capability_key": "rotate_password",
        "auth_mode": "scram-sha-256",
        "config_constraints_json": json.dumps(
            {
                "min_pam_version": "5.4",
                "related_symbol": "internal/builtin/database/postgresql/passwordauthentication.go:14",
            }
        ),
        "status": "supported",
        "release_citation": "pg-connector v3.9 release manifest (openbao)",
        "code_provenance_json": json.dumps(
            {
                "repo": "openbao/openbao",
                "file": "internal/builtin/database/postgresql/scram/scram.go",
                "line": 42,
                "symbol": "scram.Hash",
            }
        ),
        "trust_score": 1.0,
        "review_status": "approved",
        "updated_at": "2026-12-05T00:00:00+00:00",
    }


def _make_caveat() -> dict:
    return {
        "ticket_id": "PAM-4821",
        "product": "PostgreSQL 16",
        "connector": "pg-connector",
        "affected_versions_json": '["v3.6", "v3.7", "v3.8"]',
        "fixed_in_version": "v3.9",
        "severity": "high",
        "summary_public": "Requires pg-connector v3.9+",
        "internal_notes": "See internal/builtin/database/postgresql/scram/scram.go:42",
        "status": "fixed",
    }


def _make_alert() -> dict:
    return {
        "id": "drift-1",
        "pr_number": 901,
        "commit_sha": "abc123",
        "connector": "pg-connector",
        "doc_path": "website/content/docs/secrets/databases/postgresql.mdx",
        "doc_claim": "Docs claim scram-sha-256 works without v3.9 gate.",
        "code_path": "internal/builtin/database/postgresql/passwordauthentication.go",
        "code_truth": "Gated to v3.9",
        "severity": "high",
        "status": "open",
        "detected_at": "2026-12-05T00:00:00+00:00",
    }


def test_session_token_roundtrip_and_errors() -> None:
    ctx = UserContext(user_id="u-1", role="support_engineer", tenant_scope="finbank")
    token = issue_session_token(ctx, SECRET, ttl_seconds=60, now_ts=1000)
    verified = verify_session_token(token, SECRET, now_ts=1020)
    assert verified.user_id == "u-1"
    assert verified.role == "support_engineer"
    assert verified.tenant_scope == "finbank"

    with pytest.raises(AuthError, match="Malformed"):
        verify_session_token("no-dot-here", SECRET)

    with pytest.raises(AuthError, match="Malformed"):
        verify_session_token("a.b.c", SECRET)

    with pytest.raises(AuthError, match="Corrupt"):
        verify_session_token("notbase64!.bad", SECRET)

    tampered = token[:-4] + ("AAAA" if not token.endswith("AAAA") else "BBBB")
    with pytest.raises(AuthError, match="Invalid token signature"):
        verify_session_token(tampered, SECRET, now_ts=1020)

    with pytest.raises(AuthError, match="expired"):
        verify_session_token(token, SECRET, now_ts=1060)

    bad_role_ctx = UserContext(user_id="u-2", role="support_engineer")
    bad_payload = base64.urlsafe_b64encode(
        json.dumps({"sub": "u-2", "role": "superadmin", "exp": 2000}).encode()
    ).rstrip(b"=").decode()
    import hashlib
    import hmac

    sig = base64.urlsafe_b64encode(
        hmac.new(SECRET.encode(), bad_payload.encode(), hashlib.sha256).digest()
    ).rstrip(b"=").decode()
    with pytest.raises(AuthError, match="Unsupported role"):
        verify_session_token(f"{bad_payload}.{sig}", SECRET, now_ts=1000)

    empty_sub = base64.urlsafe_b64encode(
        json.dumps({"sub": " ", "role": bad_role_ctx.role, "exp": 2000, "auth_source": "x"}).encode()
    ).rstrip(b"=").decode()
    sig2 = base64.urlsafe_b64encode(
        hmac.new(SECRET.encode(), empty_sub.encode(), hashlib.sha256).digest()
    ).rstrip(b"=").decode()
    with pytest.raises(AuthError, match="Missing token subject"):
        verify_session_token(f"{empty_sub}.{sig2}", SECRET, now_ts=1000)

    valid_src_fallback = base64.urlsafe_b64encode(
        json.dumps({"sub": "u-9", "role": "core_dev", "exp": 2000, "auth_source": "other"}).encode()
    ).rstrip(b"=").decode()
    sig3 = base64.urlsafe_b64encode(
        hmac.new(SECRET.encode(), valid_src_fallback.encode(), hashlib.sha256).digest()
    ).rstrip(b"=").decode()
    assert verify_session_token(f"{valid_src_fallback}.{sig3}", SECRET, now_ts=1000).auth_source == "jwt"


def test_resolve_user_context_and_fastapi_dependency() -> None:
    mock_cfg = Settings(sutra_env="mock", sutra_jwt_secret=SECRET)
    gcp_cfg = Settings(sutra_env="gcp", sutra_jwt_secret=SECRET)

    demo_ctx = resolve_user_context(demo_role="field_se", demo_user_id="se-1", settings=mock_cfg)
    assert demo_ctx.role == "field_se"
    assert demo_ctx.auth_source == "demo_token"
    assert demo_ctx.can_stage_pack and demo_ctx.can_send_brief
    assert demo_ctx.can_view_drift_summary is False
    assert UserContext(user_id="lead-1", role="security_lead").can_approve_review is True

    with pytest.raises(AuthError):
        resolve_user_context(demo_role="field_se", settings=gcp_cfg)

    token = issue_session_token(UserContext(user_id="ge-1", role="core_dev"), SECRET)
    bearer_ctx = resolve_user_context(authorization=f"Bearer {token}", settings=gcp_cfg)
    assert bearer_ctx.role == "core_dev"

    user = get_current_user(
        authorization=None,
        x_sutra_demo_role="support_engineer",
        x_sutra_demo_user=None,
        settings=mock_cfg,
    )
    assert user.role == "support_engineer"

    with pytest.raises(HTTPException) as exc_info:
        get_current_user(
            authorization=None,
            x_sutra_demo_role="support_engineer",
            x_sutra_demo_user=None,
            settings=gcp_cfg,
        )
    assert exc_info.value.status_code == 401


def test_acl_projections_across_all_six_roles() -> None:
    rec = _make_record()
    cav = _make_caveat()
    alert = _make_alert()

    for role in VALID_ROLES:
        ctx = UserContext(user_id=f"u-{role}", role=role)  # type: ignore[arg-type]
        proj_rec = project_capability_record(rec, ctx)
        proj_cav = project_jira_caveat(cav, ctx)

        if role in ("core_dev", "security_lead"):
            assert "code_provenance" in proj_rec
            assert proj_rec["code_provenance"]["file_line"].endswith(":42")
            assert "related_symbol" in proj_rec["config_constraints"]
            assert proj_cav is not None and "internal_notes" in proj_cav
            assert project_drift_alert(alert, ctx)["code_path"] == alert["code_path"]
        else:
            assert "code_provenance" not in proj_rec
            assert "related_symbol" not in proj_rec["config_constraints"]
            if role == "partner_tech":
                assert proj_cav is None
            else:
                assert proj_cav is not None and "internal_notes" not in proj_cav
            if role == "l2_support":
                summary = project_drift_alert(alert, ctx)
                assert "code_path" not in summary
                assert summary["summary"] == alert["doc_claim"]
            else:
                with pytest.raises(PermissionDeniedError):
                    project_drift_alert(alert, ctx)


def test_acl_edge_cases_and_permission_matrix() -> None:
    support = UserContext(user_id="s-1", role="support_engineer")
    partner = UserContext(user_id="p-1", role="partner_tech")
    dev = UserContext(user_id="d-1", role="core_dev")
    lead = UserContext(user_id="l-1", role="security_lead")

    # Empty/dict JSON parsing path
    minimal = {
        "id": "x",
        "product": "P",
        "product_version": "1",
        "connector": "c",
        "connector_version": "v1",
        "capability_key": "k",
        "auth_mode": "a",
        "status": "supported",
        "release_citation": "rel",
        "code_provenance": {"file": "", "line": None},
    }
    assert project_capability_record(minimal, dev)["config_constraints"] == {}

    assert_permission(support, "stage_pack")
    assert_permission(partner, "send_compat_brief")
    assert_permission(dev, "fix_drift")
    assert_permission(dev, "sync_repo")
    assert_permission(lead, "sync_repo")
    assert_permission(lead, "approve_review")
    assert_permission(lead, "ignore_drift")

    with pytest.raises(PermissionDeniedError):
        assert_permission(support, "sync_repo")
    with pytest.raises(PermissionDeniedError):
        assert_permission(partner, "stage_pack")
    with pytest.raises(PermissionDeniedError):
        assert_permission(dev, "approve_review")
    with pytest.raises(PermissionDeniedError):
        assert_permission(lead, "nonexistent_perm")
