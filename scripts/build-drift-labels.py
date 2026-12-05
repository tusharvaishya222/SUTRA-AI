"""Build fixtures/drift/openbao_labeled_prs.jsonl from real, merged openbao PRs.

Read-only: it only reads a local clone of the public openbao/openbao history. It never
writes to GitHub or opens anything upstream.

    git clone --filter=blob:none --no-checkout https://github.com/openbao/openbao.git .cache/openbao-history
    python scripts/build-drift-labels.py

Label rule (written before labelling, applied to every row):
  DRIFT (expected_drift = true): the PR adds, removes or renames a user-facing API path,
    parameter, response field, CLI flag or config key, or changes a documented default, AND
    the docs did not reflect it within 7 days of merge. Evidence is either the later docs PR
    (with its lag) or the term's absence from the docs at HEAD.
  NO DRIFT (false): docs updated in the same PR (or within 7 days); refactor / lint / test /
    CI only; or a bug fix that makes code match what the docs already said.
  Ambiguous cases are excluded, not guessed (listed in EXCLUDED below).

Labels were drafted by Claude from the git evidence above and should be spot-checked by a
person (fixtures/drift/LABELS.md lists the evidence per row).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT / ".cache" / "openbao-history"
OUT_JSONL = ROOT / "fixtures" / "drift" / "openbao_labeled_prs.jsonl"
OUT_MD = ROOT / "fixtures" / "drift" / "LABELS.md"
DIFF_LIMIT = 12000  # what the Gemini classifier reads (gemini_vertex.py truncates here)
EXCERPT_LIMIT = 3000

API = "website/content/api-docs"  # before the 2026-08-10 docs refactor (#3725)
API2 = "website/content/docs/api"  # after it
DOCS = "website/content/docs"

# (sha, pr, expected_drift, category, area, doc_path at merge, anchor, evidence)
ROWS: list[tuple[str, int, bool, str, str, str, str, str]] = [
    # ---------------- DRIFT ----------------
    (
        "90bf52a84e97",
        794,
        True,
        "docs_lagged",
        "pki",
        f"{API}/secret/pki.mdx",
        "## Revoke",
        "New cel/roles, cel/issue, cel/sign endpoints; API docs added 40 days later in #1431 (2025-07-11).",
    ),
    (
        "f8a12afa9ee2",
        869,
        True,
        "docs_lagged",
        "auth-jwt",
        f"{API}/auth/jwt.mdx",
        "## Create/Update role",
        "New cel/role endpoints and failure_policy; docs added 14 months later in #3423 (2026-07-13).",
    ),
    (
        "5897adeb33f8",
        811,
        True,
        "never_documented",
        "transit",
        f"{API}/secret/transit.mdx",
        "## Create key",
        "New derive-key endpoint (peer_public_key, key_derivation_algorithm, base_key_name...); absent from docs at HEAD.",
    ),
    (
        "041e5a1e5",
        1923,
        True,
        "never_documented",
        "valkey-connector",
        f"{API}/secret/databases/valkey.mdx",
        "## Configure connection",
        "New connection_url parameter; absent from both Valkey doc pages at HEAD.",
    ),
    (
        "d498060f6",
        0,
        True,
        "never_documented",
        "ssh",
        f"{API2}/secret/ssh.mdx",
        "allow_commas_in_identity_templates",
        "Security fix (openbao-security#151): new role field allow_wildcards_in_identity_templates, wildcards now denied by default; docs at HEAD list only the commas flag.",
    ),
    (
        "289107ac351c",
        1347,
        True,
        "never_documented",
        "namespaces",
        f"{API}/system/namespaces.mdx",
        "## Create namespace",
        "New namespace lock/unlock API (unlock_key); namespaces API docs at HEAD have no lock section.",
    ),
    (
        "98ae6d014dbb",
        1891,
        True,
        "never_documented",
        "cli-login",
        f"{DOCS}/commands/login.mdx",
        "-method",
        "New `bao login -method=kubernetes`; no docs page mentions it at HEAD.",
    ),
    (
        "97e663727b8e",
        1506,
        True,
        "docs_lagged",
        "server-config",
        f"{DOCS}/configuration/index.mdx",
        "## Parameters",
        "New declarative self-initialization config; docs added 9 days later in #1587 (2025-07-30).",
    ),
    (
        "09979c5d403e",
        1840,
        True,
        "never_documented",
        "auth-token",
        f"{API}/auth/token.mdx",
        "## Lookup a token",
        "Token lookup response gains last_renewal_time and external_namespace_policies; absent from docs at HEAD.",
    ),
    (
        "718f9cd53a4f",
        1372,
        True,
        "never_documented",
        "kv",
        f"{API}/secret/kv/kv-v2.mdx",
        "## Create/Update metadata",
        "New metadata_cas / metadata_cas_required parameters; absent from docs at HEAD.",
    ),
    (
        "c9201295ed83",
        638,
        True,
        "never_documented",
        "pki",
        f"{API}/secret/pki.mdx",
        "## Revoke certificate",
        "New allow_expired_cert_revocation parameter; absent from docs at HEAD.",
    ),
    # ---------------- NO DRIFT: docs updated in the same PR ----------------
    (
        "199ad3bb8",
        2312,
        False,
        "synced",
        "mysql-connector",
        f"{DOCS}/secrets/databases/mysql-maria.mdx",
        "connection_url",
        "MySQL multi-host failover; mysql-maria.mdx updated in the same PR.",
    ),
    (
        "d5b4e9224",
        561,
        False,
        "synced",
        "ssh",
        f"{API}/secret/ssh.mdx",
        "allow_empty_principals",
        "Deny empty valid_principals; ssh API docs updated in the same PR.",
    ),
    (
        "0df29560f",
        880,
        False,
        "synced",
        "ssh",
        f"{API}/secret/ssh.mdx",
        "## Submit CA information",
        "Multiple SSH issuers; API and concept docs updated in the same PR.",
    ),
    (
        "e8a596f1c",
        4433,
        False,
        "synced",
        "ssh",
        f"{API2}/secret/ssh.mdx",
        "algorithm_signer",
        "Deprecate RSA SHA-1 signing; ssh API docs and deprecation page updated in the same PR.",
    ),
    (
        "2d4ebafec",
        3401,
        False,
        "synced",
        "ssh",
        f"{API}/secret/ssh.mdx",
        "allowed_users_template",
        "Template wildcard fix; ssh/pki/policy API docs updated in the same PR.",
    ),
    (
        "284b3b1ca",
        3470,
        False,
        "synced",
        "ssh",
        f"{API}/secret/ssh.mdx",
        "allowed_users_template",
        "Rename substitutions -> identity templates; docs updated in the same PR.",
    ),
    (
        "82008e99a",
        1019,
        False,
        "synced",
        "valkey-connector",
        f"{DOCS}/secrets/databases/index.mdx",
        "## Database capabilities",
        "Revive Valkey plugin; Valkey API docs added in the same PR.",
    ),
    (
        "31317136e",
        0,
        False,
        "synced",
        "redis-connector",
        f"{DOCS}/secrets/databases/index.mdx",
        "## Database capabilities",
        "Remove Redis plugin; its doc pages removed in the same PR.",
    ),
    (
        "7707e5b6e",
        0,
        False,
        "synced",
        "transit",
        f"{API}/secret/transit.mdx",
        "convergent_encryption",
        "Forbid v1/v2 convergent keys; transit API docs updated in the same PR.",
    ),
    (
        "7892a992a",
        2066,
        False,
        "synced",
        "auth-jwt",
        f"{API}/auth/jwt.mdx",
        "oidc_discovery_url",
        "Error on well-known suffix in oidc_discovery_url; jwt API docs updated in the same PR.",
    ),
    (
        "beb4fe94f",
        2114,
        False,
        "synced",
        "auth-jwt",
        f"{DOCS}/auth/jwt/oidc-providers/index.mdx",
        "## ",
        "Kubernetes JWT provider; provider doc page added in the same PR.",
    ),
    (
        "9d4b5e300",
        2585,
        False,
        "synced",
        "totp",
        f"{API}/secret/totp.mdx",
        "## Generate code",
        "TOTP generation/period/expiration; totp API docs updated in the same PR.",
    ),
    (
        "1c144f2c2",
        3909,
        False,
        "synced",
        "transit",
        f"{API2}/secret/transit.mdx",
        "## Create key",
        "ML-DSA in Transit; API and concept docs updated in the same PR.",
    ),
    (
        "f81c742755a3",
        3041,
        False,
        "synced_within_7d",
        "sys-generate-root",
        f"{API}/system/generate-root.mdx",
        "## ",
        "Authenticated root generation; its API doc (#3042) merged the same day.",
    ),
    # ---------------- NO DRIFT: bug fix makes code match docs ----------------
    (
        "b596b0882",
        2931,
        False,
        "bugfix_matches_docs",
        "pg-connector",
        f"{DOCS}/secrets/databases/postgresql.mdx",
        "## ",
        "Quote schema name in PostgreSQL revoke; no documented behaviour changes.",
    ),
    (
        "e1f73ec95",
        1235,
        False,
        "bugfix_matches_docs",
        "ssh",
        f"{API}/secret/ssh.mdx",
        "generate_signing_key",
        "generate_signing_key=false was ignored on issuer endpoints; fix makes code honour the documented flag.",
    ),
    (
        "86d8d4d13de4",
        0,
        False,
        "bugfix_matches_docs",
        "k8s-service-registration",
        f"{DOCS}/configuration/service-registration/kubernetes.mdx",
        "openbao-active",
        "Pod labels renamed vault-* -> openbao-*; docs already said openbao-* since 2024-01-05 (code caught up to docs).",
    ),
    (
        "f635f75df",
        2101,
        False,
        "bugfix_matches_docs",
        "database",
        f"{DOCS}/secrets/databases/index.mdx",
        "## ",
        "Database plugins ignore not-found on revoke; internal idempotency, no documented behaviour changes.",
    ),
    (
        "e147f228d",
        2853,
        False,
        "bugfix_matches_docs",
        "database",
        f"{DOCS}/secrets/databases/index.mdx",
        "## ",
        "Dynamic secret requests forwarded to primary; internal routing fix.",
    ),
    # ---------------- NO DRIFT: refactor / lint / tests / CI ----------------
    (
        "423b25465",
        4419,
        False,
        "refactor",
        "ssh",
        f"{API2}/secret/ssh.mdx",
        "## ",
        "Add copyright headers.",
    ),
    (
        "5b8289350",
        4120,
        False,
        "refactor",
        "ssh",
        f"{API2}/secret/ssh.mdx",
        "## ",
        "Handle unchecked errors (errcheck).",
    ),
    (
        "0f2cb984c",
        4245,
        False,
        "refactor",
        "ssh",
        f"{API2}/secret/ssh.mdx",
        "## ",
        "Test: wait for SSH test container.",
    ),
    (
        "a87e80993",
        4040,
        False,
        "refactor",
        "database",
        f"{API2}/secret/databases/index.mdx",
        "## ",
        "Migrate tests to testify.",
    ),
    (
        "df6ce2ceb",
        3868,
        False,
        "refactor",
        "mysql-connector",
        f"{API2}/secret/databases/mysql-maria.mdx",
        "## ",
        "Test: longer MySQL container startup timeout.",
    ),
    (
        "1e88fafed",
        3544,
        False,
        "refactor",
        "database",
        f"{API}/secret/databases/index.mdx",
        "## ",
        "interface{} -> any.",
    ),
    (
        "dcc3c7a82",
        3232,
        False,
        "refactor",
        "database",
        f"{API}/secret/databases/index.mdx",
        "## ",
        "Prevent guarded logging (lint).",
    ),
    (
        "9819ef0f5",
        3256,
        False,
        "refactor",
        "cassandra-connector",
        f"{DOCS}/secrets/databases/cassandra.mdx",
        "## ",
        "Test: remove expired certs in Cassandra tests.",
    ),
    (
        "bdfef204c",
        3079,
        False,
        "refactor",
        "database",
        f"{API}/secret/databases/index.mdx",
        "## ",
        "Run gofumpt.",
    ),
    (
        "091312b45",
        2909,
        False,
        "refactor",
        "database",
        f"{API}/secret/databases/index.mdx",
        "## ",
        "Test: migrate dockertest to v4.",
    ),
    (
        "230aed2a6",
        1582,
        False,
        "refactor",
        "database",
        f"{API}/secret/databases/index.mdx",
        "## ",
        "Spelling fixes in code comments.",
    ),
    (
        "193b44833",
        1771,
        False,
        "refactor",
        "database",
        f"{API}/secret/databases/index.mdx",
        "## ",
        "Remove unused code.",
    ),
]

EXCLUDED = {
    "1e1c7514f (#1959)": "Valkey creation_statements: array format now accepted, old string format kept; docs still show the old format. Stale-or-not is a judgement call.",
    "4524ceba6 (#4006)": "Postgres multiline static-role statements: docs never said statements must be single-line.",
    "aa0427fef (#3963)": "KV updated_time now bumped on delete: docs never defined when updated_time changes.",
    "ff87d7c39 (proxy protocol)": "Header now mandatory when PROXY protocol is on: docs neither said optional nor mandatory.",
    "9b273ebc2 (Go 1.27)": "PKI rejects FQDNs with trailing dot: docs never mentioned trailing dots.",
    "92de51f7a (#4363)": "New *_bucket_key_namespace fields look internal; not verified as user-facing.",
}


def git(*args: str) -> str:
    env = {**os.environ, "GIT_CONFIG_PARAMETERS": "'gc.auto=0'"}
    return subprocess.run(
        ["git", "-C", str(REPO), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
    ).stdout


def full_sha(short: str) -> str:
    return git("rev-parse", short).strip()


def pr_diff(sha: str) -> str:
    """Docs hunks first (so truncation never hides a same-PR doc update), then code. Tests dropped."""
    names = [n for n in git("show", "--name-only", "--format=", sha).splitlines() if n]
    docs = [n for n in names if n.startswith("website/content/")]
    code = [
        n
        for n in names
        if n.endswith(".go") and not n.endswith("_test.go") and "/testdata/" not in n
    ]
    if not code:  # test-only PR: show the tests, so the detector sees the real change
        code = [n for n in names if n.endswith(".go")]
    other = [n for n in names if n.startswith("changelog/")]
    out = ""
    for group in (docs, code, other):
        if group:
            out += git("show", "--format=", sha, "--", *group)
    return out[:DIFF_LIMIT]


def doc_excerpt(sha: str, doc_path: str, anchor: str) -> str:
    text = git("show", f"{sha}^:{doc_path}")
    if not text:
        return f"(no file {doc_path} before this PR)"
    lines = text.splitlines()
    idx = next((i for i, ln in enumerate(lines) if anchor in ln), None)
    if idx is None:  # skip frontmatter, take the top of the page
        idx = next((i for i, ln in enumerate(lines) if ln.startswith("# ")), 0)
    return "\n".join(lines[idx : idx + 45])[:EXCERPT_LIMIT]


def main() -> None:
    if not (REPO / ".git").exists():
        sys.exit(f"missing {REPO}; clone it first (see module docstring)")
    OUT_JSONL.parent.mkdir(parents=True, exist_ok=True)
    rows_md = []
    with OUT_JSONL.open("w", encoding="utf-8") as fh:
        for short, pr, drift, category, area, doc_path, anchor, evidence in ROWS:
            sha = full_sha(short)
            subject = git("log", "-1", "--format=%s", sha).strip()
            merged = git("log", "-1", "--date=short", "--format=%ad", sha).strip()
            go_files = [
                n
                for n in git("show", "--name-only", "--format=", sha).splitlines()
                if n.endswith(".go")
            ]
            code_files = [n for n in go_files if not n.endswith("_test.go")] or go_files
            m = re.search(r"\(#(\d+)\)\s*$", subject)
            row = {
                "pr_number": pr
                or (int(m.group(1)) if m else 0),  # 0 = no public PR (e.g. security fix)
                "commit_sha": sha,
                "subject": subject,
                "merged": merged,
                "connector": area,
                "code_path": code_files[0] if code_files else "",
                "doc_path": doc_path,
                "diff_text": pr_diff(sha),
                "doc_excerpt": doc_excerpt(sha, doc_path, anchor),
                "expected_drift": drift,
                "category": category,
                "evidence": evidence,
                "label_source": "claude-drafted from git evidence; needs human spot-check",
            }
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            rows_md.append(
                f"| {'**DRIFT**' if drift else 'no'} | {category} | "
                f"[{short}](https://github.com/openbao/openbao/commit/{sha}) | {merged} | "
                f"{subject.replace('|', '/')} | {evidence.replace('|', '/')} |"
            )
    pos = sum(1 for r in ROWS if r[2])
    md = [
        "# Real openbao PRs: drift labels",
        "",
        (
            f"{len(ROWS)} merged PRs: **{pos} drift**, {len(ROWS) - pos} no-drift. "
            "Built by `scripts/build-drift-labels.py` (the label rule is in its docstring)."
        ),
        "Labels were drafted by Claude from git evidence. Please spot-check the DRIFT rows and a few others.",
        "",
        "| Label | Category | Commit | Merged | PR | Evidence |",
        "|---|---|---|---|---|---|",
        *rows_md,
        "",
        "## Excluded as ambiguous (not guessed)",
        "",
        *[f"- `{k}`: {v}" for k, v in EXCLUDED.items()],
        "",
    ]
    OUT_MD.write_text("\n".join(md), encoding="utf-8")
    print(f"wrote {OUT_JSONL} ({len(ROWS)} rows, {pos} drift) and {OUT_MD}")


if __name__ == "__main__":
    main()
