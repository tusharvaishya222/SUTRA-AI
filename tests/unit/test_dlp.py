"""Unit tests for Layer 2 Post-LLM & Client-Brief DLP Scanner (dlp.py)."""

from __future__ import annotations

from pathlib import Path

from app.adapters.mock.sqlite_store import SQLiteCapabilityStore
from app.core.auth import UserContext
from app.core.dlp import REDACTION_PLACEHOLDER, enforce_dlp, scan_and_sanitize


def test_dlp_rules_and_role_behavior() -> None:
    support = UserContext(user_id="s-1", role="support_engineer")
    dev = UserContext(user_id="d-1", role="core_dev")

    clean = "Pack v3.9 se supported hai, par FinBank v3.8 pe hai. Proof: pg-connector v3.9 · Jira PAM-4821."
    res_clean = scan_and_sanitize(clean, support)
    assert res_clean.blocked is False
    assert res_clean.sanitized_text == clean

    leaky_samples = [
        ("fenced_code_block", "Look:\n```go\nfunc Hash() {}\n```"),
        ("source_file_line", "Check internal/builtin/database/postgresql/scram/scram.go:42 now."),
        ("repo_path_prefix", "See website/content/docs/secrets/databases/postgresql.mdx for details."),
        ("internal_go_filename", "Implemented in passwordauthentication.go inside the plugin."),
        ("unified_diff_marker", "diff --git a/foo.go b/foo.go\n@@ -1,2 +1,2 @@\n--- a/foo.go\n+++ b/foo.go"),
        ("stack_trace", "goroutine 17 [running]: panic"),
    ]
    for expected_rule, text in leaky_samples:
        res = scan_and_sanitize(text, support)
        assert res.blocked is True
        assert expected_rule in res.matched_rules
        assert REDACTION_PLACEHOLDER in res.sanitized_text

    # Core dev receives provenance in normal conversation, but NEVER in a client brief!
    dev_text = "Checked internal/builtin/database/postgresql/scram/scram.go:42."
    assert scan_and_sanitize(dev_text, dev, is_client_brief=False).blocked is False
    brief_res = scan_and_sanitize(dev_text, dev, is_client_brief=True)
    assert brief_res.blocked is True
    assert "scram.go" not in brief_res.sanitized_text


async def test_enforce_dlp_writes_audit_log(tmp_path: Path) -> None:
    store = SQLiteCapabilityStore(tmp_path / "dlp.db")
    await store.initialize()
    support = UserContext(user_id="s-1", role="support_engineer")

    res_ok = await enforce_dlp("Safe release manifest proof", support, store, "sess-1")
    assert res_ok.blocked is False
    assert await store.count_rows("audit_logs") == 0

    res_bad = await enforce_dlp(
        "Check plugins/database/postgresql/postgresql.go:197",
        support,
        store,
        "sess-1",
        is_client_brief=True,
    )
    assert res_bad.blocked is True
    logs = await store.list_audit_logs()
    assert len(logs) == 1
    assert logs[0]["event_type"] == "acl_blocked"
