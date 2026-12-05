"""Deterministic PR-drift corpus generator anchored to openbao/openbao plugins & MDX docs."""

from __future__ import annotations

import random
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

Category = Literal["true_drift", "benign_refactor", "synced_update", "stress_edge"]

OPENBAO_TARGETS = [
    {
        "connector": "pg-connector",
        "code_path": "internal/builtin/database/postgresql/passwordauthentication.go",
        "doc_path": "website/content/docs/secrets/databases/postgresql.mdx",
        "flag": "password_authentication",
        "auth_value": "scram-sha-256",
        "old_ver": "v3.8",
        "new_ver": "v3.9",
    },
    {
        "connector": "mysql-connector",
        "code_path": "internal/builtin/database/mysql/mysql.go",
        "doc_path": "website/content/docs/secrets/databases/mysql-maria.mdx",
        "flag": "tls_min_version",
        "auth_value": "caching_sha2_password",
        "old_ver": "v3.7",
        "new_ver": "v3.8",
    },
    {
        "connector": "cassandra-connector",
        "code_path": "internal/builtin/database/cassandra/cassandra.go",
        "doc_path": "website/content/docs/secrets/databases/cassandra.mdx",
        "flag": "tls_server_name",
        "auth_value": "mtls_strict",
        "old_ver": "v3.8",
        "new_ver": "v3.9",
    },
    {
        "connector": "valkey-connector",
        "code_path": "internal/builtin/database/valkey/valkey.go",
        "doc_path": "website/content/docs/secrets/databases/valkey.mdx",
        "flag": "acl_user_rotation",
        "auth_value": "tls_acl",
        "old_ver": "v3.7",
        "new_ver": "v3.8",
    },
    {
        "connector": "influxdb-connector",
        "code_path": "internal/builtin/database/influxdb/influxdb.go",
        "doc_path": "website/content/docs/secrets/databases/influxdb.mdx",
        "flag": "token_rotation",
        "auth_value": "bearer_token_v2",
        "old_ver": "v3.8",
        "new_ver": "v3.9",
    },
    {
        "connector": "ssh-connector",
        "code_path": "internal/builtin/logical/ssh/path_config_ca.go",
        "doc_path": "website/content/docs/secrets/ssh/signed-ssh-certificates.mdx",
        "flag": "key_type",
        "auth_value": "ed25519_ca",
        "old_ver": "v3.6",
        "new_ver": "v3.7",
    },
    {
        "connector": "ssh-otp-connector",
        "code_path": "internal/builtin/logical/ssh/secret_otp.go",
        "doc_path": "website/content/docs/secrets/ssh/one-time-ssh-passwords.mdx",
        "flag": "cidr_list",
        "auth_value": "strict_cidr_otp",
        "old_ver": "v3.7",
        "new_ver": "v3.8",
    },
]


@dataclass(frozen=True)
class PrDriftCase:
    pr_number: int
    commit_sha: str
    category: Category
    connector: str
    code_path: str
    doc_path: str
    expected_drift: bool
    diff_text: str
    doc_excerpt: str


def _read_snippet(repo_dir: Path | None, rel_path: str, fallback: str) -> str:
    if repo_dir is None:
        return fallback
    candidate = repo_dir / rel_path
    if candidate.is_file():
        lines = candidate.read_text(encoding="utf-8", errors="ignore").splitlines()[:25]
        if lines:
            return "\n".join(lines)
    return fallback


def _make_true_drift(idx: int, target: dict[str, str], repo_dir: Path | None) -> PrDriftCase:
    pr_num = 1000 + idx
    sha = f"drift{idx:04x}a1b2c3d4"
    old_ver = target["old_ver"]
    new_ver = target["new_ver"]
    flag = target["flag"]
    auth_val = target["auth_value"]
    snippet = _read_snippet(
        repo_dir,
        target["code_path"],
        f'const minSupportedVersion = "{old_ver}"',
    )
    diff = (
        f"diff --git a/{target['code_path']} b/{target['code_path']}\n"
        f"--- a/{target['code_path']}\n"
        f"+++ b/{target['code_path']}\n"
        f"@@ -12,6 +12,8 @@\n"
        f"// Context from OpenBao: {snippet.splitlines()[0][:80]}\n"
        f'-// min_version: "{old_ver}" for {flag}={auth_val}\n'
        f'+// min_version: "{new_ver}" required for {flag}={auth_val}\n'
        f'+if pluginVersion < "{new_ver}" && cfg.{flag} == "{auth_val}" {{\n'
        f'+    return fmt.Errorf("{auth_val} requires {new_ver}+")\n'
        f"+}}\n"
    )
    doc_excerpt = (
        f"Docs ({target['doc_path']}): `{flag}` (`{auth_val}`) is supported starting in {old_ver}."
    )
    return PrDriftCase(
        pr_number=pr_num,
        commit_sha=sha,
        category="true_drift",
        connector=target["connector"],
        code_path=target["code_path"],
        doc_path=target["doc_path"],
        expected_drift=True,
        diff_text=diff,
        doc_excerpt=doc_excerpt,
    )


def _make_benign_refactor(idx: int, target: dict[str, str]) -> PrDriftCase:
    pr_num = 2000 + idx
    sha = f"clean{idx:04x}e5f6a7b8"
    diff = (
        f"diff --git a/{target['code_path']} b/{target['code_path']}\n"
        f"--- a/{target['code_path']}\n"
        f"+++ b/{target['code_path']}\n"
        f"@@ -44,4 +44,5 @@\n"
        f'-logger.Debug("rotating credential", "plugin", "{target["connector"]}")\n'
        f'+// Refactor log helper for readability; behavior unchanged\n'
        f'+logger.Trace("rotating credential", "connector", "{target["connector"]}")\n'
    )
    doc_excerpt = f"Docs ({target['doc_path']}): unchanged compatibility matrix."
    return PrDriftCase(
        pr_number=pr_num,
        commit_sha=sha,
        category="benign_refactor",
        connector=target["connector"],
        code_path=target["code_path"],
        doc_path=target["doc_path"],
        expected_drift=False,
        diff_text=diff,
        doc_excerpt=doc_excerpt,
    )


def _make_synced_update(idx: int, target: dict[str, str]) -> PrDriftCase:
    pr_num = 3000 + idx
    sha = f"sync{idx:04x}c9d0e1f2"
    old_ver = target["old_ver"]
    new_ver = target["new_ver"]
    flag = target["flag"]
    auth_val = target["auth_value"]
    diff = (
        f"diff --git a/{target['code_path']} b/{target['code_path']}\n"
        f"--- a/{target['code_path']}\n"
        f"+++ b/{target['code_path']}\n"
        f"@@ -15,3 +15,4 @@\n"
        f'-// min_version: "{old_ver}"\n'
        f'+// min_version: "{new_ver}" for {flag}={auth_val}\n'
        f"diff --git a/{target['doc_path']} b/{target['doc_path']}\n"
        f"--- a/{target['doc_path']}\n"
        f"+++ b/{target['doc_path']}\n"
        f"@@ -20,2 +20,2 @@\n"
        f"-`{flag}` (`{auth_val}`) supported in {old_ver}+.\n"
        f"+`{flag}` (`{auth_val}`) requires {new_ver}+.\n"
    )
    doc_excerpt = (
        f"Docs ({target['doc_path']}): `{flag}` (`{auth_val}`) requires {new_ver}+."
    )
    return PrDriftCase(
        pr_number=pr_num,
        commit_sha=sha,
        category="synced_update",
        connector=target["connector"],
        code_path=target["code_path"],
        doc_path=target["doc_path"],
        expected_drift=False,
        diff_text=diff,
        doc_excerpt=doc_excerpt,
    )


def _make_stress_edge(idx: int, target: dict[str, str]) -> PrDriftCase:
    pr_num = 4000 + idx
    sha = f"edge{idx:04x}11223344"
    padding_lines = "\n".join(f"+// generated benchmark line {n}" for n in range(150))
    diff = (
        f"diff --git a/{target['code_path']} b/{target['code_path']}\n"
        f"--- a/{target['code_path']}\n"
        f"+++ b/{target['code_path']}\n"
        f"@@ -1,2 +1,152 @@\n"
        f"-// test helper comment\n"
        f"{padding_lines}\n"
        f"Binary files a/assets/diagram.png and b/assets/diagram.png differ\n"
    )
    doc_excerpt = f"Docs ({target['doc_path']}): # malformed yaml-like frontmatter comment only"
    return PrDriftCase(
        pr_number=pr_num,
        commit_sha=sha,
        category="stress_edge",
        connector=target["connector"],
        code_path=target["code_path"],
        doc_path=target["doc_path"],
        expected_drift=False,
        diff_text=diff,
        doc_excerpt=doc_excerpt,
    )


def generate_pr_drift_corpus(
    openbao_repo_dir: Path | None = None,
    seed: int = 42,
) -> list[dict[str, object]]:
    """Generate 100 labeled PR-drift cases (35 drift, 40 benign, 15 synced, 10 stress)."""
    rng = random.Random(seed)
    cases: list[PrDriftCase] = []

    for i in range(35):
        target = OPENBAO_TARGETS[i % len(OPENBAO_TARGETS)]
        cases.append(_make_true_drift(i, target, openbao_repo_dir))
    for i in range(40):
        target = OPENBAO_TARGETS[i % len(OPENBAO_TARGETS)]
        cases.append(_make_benign_refactor(i, target))
    for i in range(15):
        target = OPENBAO_TARGETS[i % len(OPENBAO_TARGETS)]
        cases.append(_make_synced_update(i, target))
    for i in range(10):
        target = OPENBAO_TARGETS[i % len(OPENBAO_TARGETS)]
        cases.append(_make_stress_edge(i, target))

    rng.shuffle(cases)
    return [asdict(c) for c in cases]
