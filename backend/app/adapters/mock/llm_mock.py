"""Deterministic MockLLMProvider for PR-drift classification and Hinglish entity extraction."""

from __future__ import annotations

import re
from typing import Any

from app.ports.ai import DriftClassification

_VERSION_RE = re.compile(r"\bv\d+\.\d+\b", re.IGNORECASE)
_CAPABILITY_GATE_RE = re.compile(
    r"(min_version|pluginVersion|requires\s+v\d+\.\d+|scram-sha-256|caching_sha2_password|"
    r"ed25519_ca|tls_min_version|acl_user_rotation|token_rotation|strict_cidr_otp|"
    r"mtls_strict|fmt\.Errorf)",
    re.IGNORECASE,
)


_UNVERIFIED_DB_KEYWORDS: tuple[tuple[str, str, str], ...] = (
    ("aurora dsql", "Aurora DSQL", "aurora-dsql-connector"),
    ("aurora", "Aurora", "aurora-connector"),
    ("mongodb", "MongoDB", "mongodb-connector"),
    ("mongo", "MongoDB", "mongodb-connector"),
    ("dynamodb", "DynamoDB", "dynamodb-connector"),
    ("snowflake", "Snowflake", "snowflake-connector"),
    ("spanner", "Cloud Spanner", "spanner-connector"),
    ("clickhouse", "ClickHouse", "clickhouse-connector"),
    ("neo4j", "Neo4j", "neo4j-connector"),
    ("mariadb", "MariaDB", "mariadb-connector"),
    ("sqlite", "SQLite", "sqlite-connector"),
    ("redis", "Redis", "redis-connector"),
    ("kafka", "Kafka", "kafka-connector"),
    ("elasticsearch", "Elasticsearch", "elasticsearch-connector"),
    ("yugabyte", "YugabyteDB", "yugabyte-connector"),
    ("tidb", "TiDB", "tidb-connector"),
    ("sql server", "SQL Server", "mssql-connector"),
    ("mssql", "SQL Server", "mssql-connector"),
)
_GENERIC_DB_TOKEN_RE = re.compile(
    r"\b([A-Za-z][A-Za-z0-9_-]{1,24}(?:db|sql|mq|cache))\b", re.IGNORECASE
)
_PG_IMPLICIT_HINTS = (
    "scram",
    "md5",
    "tls",
    "v3.8",
    "v3.9",
    "reconcile",
    "field note",
    "workaround",
)


def _split_diff_by_file(diff_text: str) -> list[tuple[str, list[str]]]:
    sections: list[tuple[str, list[str]]] = []
    current_file = ""
    current_lines: list[str] = []
    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            if current_file:
                sections.append((current_file, current_lines))
            parts = line.split()
            current_file = parts[2][2:] if len(parts) >= 3 and parts[2].startswith("a/") else ""
            current_lines = []
        else:
            current_lines.append(line)
    if current_file or current_lines:
        sections.append((current_file, current_lines))
    return sections


def _changed_code_lines(lines: list[str]) -> list[str]:
    changed: list[str] = []
    for line in lines:
        if line.startswith(("+++", "---")):
            continue
        if line.startswith(("+", "-")):
            body = line[1:].strip()
            if not body:
                continue
            # Ignore pure Go/hash comments unless they carry explicit min_version gate markers
            if body.startswith(("//", "#")) and "min_version" not in body.lower():
                continue
            if body.startswith(("logger.", "log.")):
                continue
            changed.append(body)
    return changed


class MockLLMProvider:
    """Zero-cost deterministic LLMProvider for Sprint 3-6 local verification."""

    MODEL_ID = "mock-neon"

    async def classify_pr_drift(
        self,
        *,
        diff_text: str,
        doc_excerpt: str,
        code_path: str,
        doc_path: str,
    ) -> DriftClassification:
        sections = _split_diff_by_file(diff_text)
        code_sections = [
            (f, lines)
            for f, lines in sections
            if not f.endswith((".mdx", ".md")) and "website/content/docs/" not in f
        ]
        doc_sections = [
            (f, lines)
            for f, lines in sections
            if f.endswith((".mdx", ".md")) or "website/content/docs/" in f
        ]

        code_changed: list[str] = []
        for _, lines in code_sections:
            code_changed.extend(_changed_code_lines(lines))

        gate_hits = [ln for ln in code_changed if _CAPABILITY_GATE_RE.search(ln)]
        added_versions = _VERSION_RE.findall(
            "\n".join(
                ln[1:]
                for _, lines in code_sections
                for ln in lines
                if ln.startswith("+") and not ln.startswith("+++")
            )
        )
        doc_diff_versions = _VERSION_RE.findall(
            "\n".join(
                ln[1:]
                for _, lines in doc_sections
                for ln in lines
                if ln.startswith("+") and not ln.startswith("+++")
            )
        )

        # Estimate realistic token cost proportional to diff size (always <= ₹5/PR)
        est_cost = round(min(4.8, 1.8 + (len(diff_text) / 2500.0)), 2)

        if not gate_hits:
            return DriftClassification(
                drift_detected=False,
                severity="low",
                doc_claim=doc_excerpt or f"Docs at {doc_path} remain consistent.",
                code_truth="Non-functional refactor, logging, or generated test/asset diff.",
                reason="No capability, auth_mode, or version-gate predicates modified.",
                estimated_cost_inr=est_cost,
                model_id=self.MODEL_ID,
            )

        target_ver = added_versions[-1] if added_versions else "newer"
        if doc_sections and (not added_versions or target_ver in doc_diff_versions):
            return DriftClassification(
                drift_detected=False,
                severity="low",
                doc_claim=f"Docs updated in {doc_path} to reflect {target_ver}.",
                code_truth=f"Code and documentation both aligned to {target_ver}.",
                reason="Synchronized PR updated both code gate and MDX documentation.",
                estimated_cost_inr=est_cost,
                model_id=self.MODEL_ID,
            )

        return DriftClassification(
            drift_detected=True,
            severity="high",
            doc_claim=doc_excerpt or f"Docs ({doc_path}) still reference prior version compatibility.",
            code_truth=f"Code ({code_path}) gates capability to {target_ver}+ ({gate_hits[0][:80]}).",
            reason="Capability/version gate changed in Go code without matching MDX documentation update.",
            estimated_cost_inr=est_cost,
            model_id=self.MODEL_ID,
        )

    async def extract_entities(self, text: str) -> dict[str, Any]:
        low = text.lower()
        product: str | None = None
        connector: str | None = None
        unverified_fallback = False
        if "pg" in low or "postgres" in low:
            product, connector = "PostgreSQL 16", "pg-connector"
        elif "oracle" in low or "pdb" in low:
            product, connector = "Oracle 19c", "oracle-connector"
        elif "mysql" in low:
            product, connector = "MySQL 8", "mysql-connector"
        elif "cassandra" in low:
            product, connector = "Cassandra 4", "cassandra-connector"
        elif "valkey" in low:
            product, connector = "Valkey 7", "valkey-connector"
        elif "influx" in low:
            product, connector = "InfluxDB 2", "influxdb-connector"
        elif "cockroach" in low:
            product, connector = "CockroachDB 24", "cockroach-connector"
        elif "ssh" in low:
            product, connector = "Linux SSH", "ssh-connector"
        else:
            unverified_fallback = False
            for kw, prod_name, conn_name in _UNVERIFIED_DB_KEYWORDS:
                if kw in low:
                    product, connector = prod_name, conn_name
                    unverified_fallback = True
                    break
            if product is None:
                generic_match = _GENERIC_DB_TOKEN_RE.search(text)
                if generic_match and generic_match.group(1).lower() != "openbao":
                    raw_name = generic_match.group(1)
                    slug = re.sub(r"[^a-z0-9]+", "-", raw_name.lower()).strip("-")
                    product = raw_name
                    connector = f"{slug}-connector"
                    unverified_fallback = True
                elif any(hint in low for hint in _PG_IMPLICIT_HINTS):
                    product, connector = "PostgreSQL 16", "pg-connector"
                else:
                    product, connector = "Unverified Target", "unknown-connector"
                    unverified_fallback = True

        auth_mode: str | None = None
        if "scram" in low:
            auth_mode = "scram-sha-256"
        elif "caching_sha2" in low or ("mysql" in low and "sha2" in low):
            auth_mode = "caching_sha2_password"
        elif "bearer" in low or "token" in low:
            auth_mode = "bearer_token_v2"
        elif "kerberos" in low or "fips" in low:
            auth_mode = "kerberos_fips"
        elif "reconcile" in low or "out-of-sync" in low:
            auth_mode = "pdb" if product == "Oracle 19c" else "default"
        elif "pdb" in low:
            auth_mode = "pdb"
        elif "ed25519" in low or ("ssh" in low and product == "Linux SSH"):
            auth_mode = "ed25519_ca"
        elif "ssh" in low:
            auth_mode = "ssh_key"
        elif "tls_acl" in low or ("valkey" in low and ("acl" in low or "tls" in low)):
            auth_mode = "tls_acl"
        elif "cassandra" in low and "tls" in low:
            auth_mode = "tls_verify"
        elif "md5" in low or "tls" in low:
            auth_mode = "md5_tls"
        if auth_mode is None and unverified_fallback:
            auth_mode = "unknown"

        capability_key = "rotate_password"
        if "reconcile" in low or "out-of-sync" in low:
            capability_key = "reconcile_out_of_sync"
        elif "ssh" in low and ("key" in low or "ca" in low or "cert" in low):
            capability_key = "ssh_key_rotate"

        tenant_id = "finbank"
        for cand in ("finbank", "acmebank", "metrotel", "induspay"):
            if cand in low:
                tenant_id = cand
                break

        language = (
            "hi-Latn"
            if any(w in low for w in ("chalega", "hai", "ruko", "haan", "nahi", "karun", "batao", "pe"))
            else "en"
        )

        return {
            "product": product,
            "connector": connector,
            "capability_key": capability_key,
            "auth_mode": auth_mode,
            "tenant_id": tenant_id,
            "language": language,
        }
