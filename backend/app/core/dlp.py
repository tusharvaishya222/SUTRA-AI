"""Layer 2 Output Guardrail: Post-LLM & Client-Brief DLP Scanner."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.core.auth import UserContext
from app.ports.stores import CapabilityStore

REDACTION_PLACEHOLDER = "[restricted — see release manifest proof]"

DLP_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("fenced_code_block", re.compile(r"```[\s\S]*?```", re.MULTILINE)),
    (
        "source_file_line",
        re.compile(
            r"[a-zA-Z0-9_./\\-]+\.(?:go|py|ts|tsx|js|jsx|java|rs|cpp|c|h|yaml|yml|mdx|md):\d+"
        ),
    ),
    (
        "repo_path_prefix",
        re.compile(r"\b(?:internal|plugins|builtin|sdk|website|src|pkg|cmd)/[a-zA-Z0-9_./-]+"),
    ),
    (
        "internal_go_filename",
        re.compile(
            r"\b(?:scram|postgresql|passwordauthentication|rotator|path_config_ca|"
            r"secret_otp|mysql|cassandra|valkey|influxdb|oracle)\.go\b",
            re.IGNORECASE,
        ),
    ),
    (
        "unified_diff_marker",
        re.compile(r"(?m)^(?:diff --git .*|@@ -\d+.*|\+\+\+ b/.*|--- a/.*)$"),
    ),
    (
        "stack_trace",
        re.compile(r"(?:goroutine \d+|Traceback \(most recent call last\))"),
    ),
)


@dataclass(frozen=True)
class DlpScanResult:
    """Result of scanning outbound text/TTS/briefs for leaked source paths or code."""

    blocked: bool
    sanitized_text: str
    matched_rules: tuple[str, ...]


def scan_and_sanitize(
    text: str,
    user_ctx: UserContext,
    *,
    is_client_brief: bool = False,
) -> DlpScanResult:
    """Scan outbound text and redact raw source code/paths for non-devs or client briefs."""
    if user_ctx.can_view_code_provenance and not is_client_brief:
        return DlpScanResult(blocked=False, sanitized_text=text, matched_rules=())

    sanitized = text
    matched: list[str] = []
    for rule_name, pattern in DLP_RULES:
        if pattern.search(sanitized):
            matched.append(rule_name)
            sanitized = pattern.sub(REDACTION_PLACEHOLDER, sanitized)

    return DlpScanResult(
        blocked=bool(matched),
        sanitized_text=sanitized,
        matched_rules=tuple(matched),
    )


async def enforce_dlp(
    text: str,
    user_ctx: UserContext,
    store: CapabilityStore,
    session_id: str,
    *,
    is_client_brief: bool = False,
) -> DlpScanResult:
    """Run DLP scan and record an immutable audit_logs event whenever content is blocked."""
    result = scan_and_sanitize(text, user_ctx, is_client_brief=is_client_brief)
    if result.blocked:
        await store.append_audit_log(
            {
                "session_id": session_id,
                "user_id": user_ctx.user_id,
                "user_role": user_ctx.role,
                "event_type": "acl_blocked",
                "details_json": {
                    "matched_rules": list(result.matched_rules),
                    "is_client_brief": is_client_brief,
                },
            }
        )
    return result
