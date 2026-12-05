"""Cloud SQL PostgreSQL 16 + pgvector adapter implementing CapabilityStore & VectorStore."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _ensure_json_str(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


class CloudSQLPgvectorStore:
    """Async PostgreSQL + pgvector adapter for SUTRA_ENV=gcp."""

    def __init__(self, dsn: str) -> None:
        self.dsn = dsn.replace("postgresql+asyncpg://", "postgresql://")
        self._pool: Any = None

    async def _get_pool(self) -> Any:
        if self._pool is None:
            import asyncpg

            self._pool = await asyncpg.create_pool(dsn=self.dsn, min_size=1, max_size=5)
        return self._pool

    async def initialize(self) -> None:
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                """
                CREATE EXTENSION IF NOT EXISTS vector;
                CREATE TABLE IF NOT EXISTS capabilities (
                    id TEXT PRIMARY KEY,
                    product TEXT NOT NULL,
                    product_version TEXT NOT NULL,
                    connector TEXT NOT NULL,
                    connector_version TEXT NOT NULL,
                    capability_key TEXT NOT NULL,
                    auth_mode TEXT NOT NULL,
                    config_constraints_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    release_citation TEXT NOT NULL,
                    code_provenance_json TEXT NOT NULL,
                    trust_score DOUBLE PRECISION NOT NULL DEFAULT 1.0,
                    review_status TEXT NOT NULL DEFAULT 'approved',
                    approved_by TEXT,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS jira_caveats (
                    ticket_id TEXT PRIMARY KEY,
                    product TEXT NOT NULL,
                    connector TEXT NOT NULL,
                    affected_versions_json TEXT NOT NULL,
                    fixed_in_version TEXT,
                    severity TEXT NOT NULL,
                    summary_public TEXT NOT NULL,
                    internal_notes TEXT NOT NULL,
                    status TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS tenants (
                    tenant_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    pam_version TEXT NOT NULL,
                    installed_packs_json TEXT NOT NULL,
                    staging_env_url TEXT NOT NULL,
                    primary_contact_email TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS drift_alerts (
                    id TEXT PRIMARY KEY,
                    pr_number INTEGER NOT NULL,
                    commit_sha TEXT NOT NULL,
                    connector TEXT NOT NULL,
                    doc_path TEXT NOT NULL,
                    doc_claim TEXT NOT NULL,
                    code_path TEXT NOT NULL,
                    code_truth TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'open',
                    detected_at TEXT NOT NULL,
                    UNIQUE(pr_number, commit_sha, doc_path, code_path)
                );
                CREATE TABLE IF NOT EXISTS review_queue (
                    id TEXT PRIMARY KEY,
                    item_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    submitted_by TEXT NOT NULL,
                    source_role TEXT NOT NULL,
                    trust_score DOUBLE PRECISION NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    reviewed_by TEXT,
                    reviewed_at TEXT
                );
                CREATE TABLE IF NOT EXISTS pending_actions (
                    action_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    tenant_id TEXT NOT NULL,
                    action_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    payload_hash TEXT NOT NULL,
                    readback_text TEXT NOT NULL,
                    status TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    confirmation_transcript TEXT,
                    confirmed_at TEXT,
                    audit_ref TEXT
                );
                CREATE TABLE IF NOT EXISTS audit_logs (
                    id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    user_role TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    details_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS telemetry_events (
                    id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    user_role TEXT NOT NULL,
                    language TEXT NOT NULL,
                    ttfa_ms INTEGER,
                    barge_in_cancel_ms INTEGER,
                    tool_latency_ms INTEGER,
                    resolved_onsite INTEGER NOT NULL DEFAULT 0,
                    estimated_cost_inr DOUBLE PRECISION NOT NULL DEFAULT 0.0,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS knowledge_embeddings (
                    doc_id TEXT PRIMARY KEY,
                    text TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    embedding vector(768)
                );
                """
            )

    async def upsert_capability(self, record: dict[str, Any]) -> None:
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO capabilities (
                    id, product, product_version, connector, connector_version,
                    capability_key, auth_mode, config_constraints_json, status,
                    release_citation, code_provenance_json, trust_score,
                    review_status, approved_by, updated_at
                ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15)
                ON CONFLICT (id) DO UPDATE SET
                    status=EXCLUDED.status,
                    release_citation=EXCLUDED.release_citation,
                    code_provenance_json=EXCLUDED.code_provenance_json,
                    review_status=EXCLUDED.review_status,
                    approved_by=EXCLUDED.approved_by,
                    updated_at=EXCLUDED.updated_at
                """,
                record["id"],
                record["product"],
                record["product_version"],
                record["connector"],
                record["connector_version"],
                record["capability_key"],
                record["auth_mode"],
                _ensure_json_str(record.get("config_constraints_json", {})),
                record["status"],
                record["release_citation"],
                _ensure_json_str(record.get("code_provenance_json", {})),
                float(record.get("trust_score", 1.0)),
                record.get("review_status", "approved"),
                record.get("approved_by"),
                record.get("updated_at", _utc_now()),
            )

    async def lookup_capability(
        self,
        product: str,
        capability_key: str,
        auth_mode: str | None = None,
        connector: str | None = None,
        connector_version: str | None = None,
        approved_only: bool = True,
    ) -> list[dict[str, Any]]:
        clauses = ["LOWER(product) LIKE $1", "LOWER(capability_key) = $2"]
        params: list[Any] = [f"%{product.strip().lower()}%", capability_key.strip().lower()]
        idx = 3
        if auth_mode:
            clauses.append(f"LOWER(auth_mode) = ${idx}")
            params.append(auth_mode.strip().lower())
            idx += 1
        if connector:
            clauses.append(f"LOWER(connector) = ${idx}")
            params.append(connector.strip().lower())
            idx += 1
        if connector_version:
            clauses.append(f"LOWER(connector_version) = ${idx}")
            params.append(connector_version.strip().lower())
        if approved_only:
            clauses.append("review_status = 'approved'")
        sql = f"SELECT * FROM capabilities WHERE {' AND '.join(clauses)} ORDER BY connector_version ASC"
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(sql, *params)
            return [dict(r) for r in rows]

    async def get_matrix(self, product: str, connector: str) -> list[dict[str, Any]]:
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT * FROM capabilities
                WHERE LOWER(product) LIKE $1 AND LOWER(connector) = $2
                  AND review_status = 'approved'
                ORDER BY capability_key ASC, auth_mode ASC, connector_version ASC
                """,
                f"%{product.strip().lower()}%",
                connector.strip().lower(),
            )
            return [dict(r) for r in rows]

    async def upsert_jira_caveat(self, caveat: dict[str, Any]) -> None:
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO jira_caveats VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)
                ON CONFLICT (ticket_id) DO UPDATE SET summary_public=EXCLUDED.summary_public, status=EXCLUDED.status
                """,
                caveat["ticket_id"],
                caveat["product"],
                caveat["connector"],
                _ensure_json_str(caveat.get("affected_versions_json") or caveat.get("affected_versions", [])),
                caveat.get("fixed_in_version"),
                caveat["severity"],
                caveat["summary_public"],
                caveat["internal_notes"],
                caveat["status"],
            )

    async def list_jira_caveats(
        self, product: str | None = None, connector: str | None = None
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        idx = 1
        if product:
            clauses.append(f"LOWER(product) LIKE ${idx}")
            params.append(f"%{product.strip().lower()}%")
            idx += 1
        if connector:
            clauses.append(f"LOWER(connector) = ${idx}")
            params.append(connector.strip().lower())
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(f"SELECT * FROM jira_caveats {where}", *params)
            return [dict(r) for r in rows]

    async def upsert_tenant(self, tenant: dict[str, Any]) -> None:
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO tenants VALUES ($1,$2,$3,$4,$5,$6)
                ON CONFLICT (tenant_id) DO UPDATE SET installed_packs_json=EXCLUDED.installed_packs_json
                """,
                tenant["tenant_id"],
                tenant["name"],
                tenant["pam_version"],
                _ensure_json_str(tenant.get("installed_packs_json") or tenant.get("installed_packs", {})),
                tenant["staging_env_url"],
                tenant["primary_contact_email"],
            )

    async def get_tenant(self, tenant_id: str) -> dict[str, Any] | None:
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow("SELECT * FROM tenants WHERE LOWER(tenant_id) = $1", tenant_id.lower())
            return dict(row) if row else None

    async def create_drift_alert(self, alert: dict[str, Any]) -> str:
        alert_id = alert.get("id") or f"drift-{uuid.uuid4().hex[:12]}"
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO drift_alerts VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)
                ON CONFLICT (pr_number, commit_sha, doc_path, code_path) DO NOTHING
                """,
                alert_id,
                int(alert["pr_number"]),
                alert["commit_sha"],
                alert["connector"],
                alert["doc_path"],
                alert["doc_claim"],
                alert["code_path"],
                alert["code_truth"],
                alert.get("severity", "high"),
                alert.get("status", "open"),
                alert.get("detected_at", _utc_now()),
            )
            row = await conn.fetchrow(
                "SELECT id FROM drift_alerts WHERE pr_number=$1 AND commit_sha=$2 AND doc_path=$3 AND code_path=$4",
                int(alert["pr_number"]),
                alert["commit_sha"],
                alert["doc_path"],
                alert["code_path"],
            )
            return str(row["id"]) if row else alert_id

    async def list_drift_alerts(self, status: str | None = None) -> list[dict[str, Any]]:
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            if status:
                rows = await conn.fetch("SELECT * FROM drift_alerts WHERE status=$1 ORDER BY detected_at DESC", status)
            else:
                rows = await conn.fetch("SELECT * FROM drift_alerts ORDER BY detected_at DESC")
            return [dict(r) for r in rows]

    async def update_drift_status(self, alert_id: str, status: str) -> bool:
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            res = await conn.execute("UPDATE drift_alerts SET status=$1 WHERE id=$2", status, alert_id)
            return res.endswith("1")

    async def enqueue_review_item(self, item: dict[str, Any]) -> str:
        item_id = item.get("id") or f"rev-{uuid.uuid4().hex[:12]}"
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO review_queue VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)
                ON CONFLICT (id) DO NOTHING
                """,
                item_id,
                item["item_type"],
                _ensure_json_str(item["payload_json"]),
                item["submitted_by"],
                item["source_role"],
                float(item.get("trust_score", 0.85)),
                item.get("status", "pending"),
                item.get("reviewed_by"),
                item.get("reviewed_at"),
            )
            return item_id

    async def list_review_items(self, status: str | None = None) -> list[dict[str, Any]]:
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            if status:
                rows = await conn.fetch("SELECT * FROM review_queue WHERE status=$1 ORDER BY id ASC", status)
            else:
                rows = await conn.fetch("SELECT * FROM review_queue ORDER BY id ASC")
            return [dict(r) for r in rows]

    async def approve_review_item(
        self, item_id: str, reviewer: str, approved: bool = True
    ) -> dict[str, Any] | None:
        new_status = "approved" if approved else "rejected"
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                UPDATE review_queue SET status=$1, reviewed_by=$2, reviewed_at=$3
                WHERE id=$4 AND status='pending' RETURNING *
                """,
                new_status,
                reviewer,
                _utc_now(),
                item_id,
            )
            return dict(row) if row else None

    async def create_pending_action(self, action: dict[str, Any]) -> None:
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO pending_actions VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13)",
                action["action_id"],
                action["session_id"],
                action["user_id"],
                action["tenant_id"],
                action["action_type"],
                _ensure_json_str(action["payload_json"]),
                action["payload_hash"],
                action["readback_text"],
                action.get("status", "pending"),
                action["expires_at"],
                action.get("confirmation_transcript"),
                action.get("confirmed_at"),
                action.get("audit_ref"),
            )

    async def get_pending_action(self, action_id: str) -> dict[str, Any] | None:
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow("SELECT * FROM pending_actions WHERE action_id=$1", action_id)
            return dict(row) if row else None

    async def update_pending_action(self, action_id: str, updates: dict[str, Any]) -> None:
        allowed = {"status", "confirmation_transcript", "confirmed_at", "audit_ref"}
        filtered = {k: v for k, v in updates.items() if k in allowed}
        if not filtered:
            return
        sets = ", ".join(f"{col}=${i}" for i, col in enumerate(filtered, start=1))
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                f"UPDATE pending_actions SET {sets} WHERE action_id=${len(filtered) + 1}",
                *filtered.values(),
                action_id,
            )

    async def atomic_mark_action_executed(self, action_id: str, audit_ref: str) -> bool:
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            res = await conn.execute(
                "UPDATE pending_actions SET status='executed', audit_ref=$1 WHERE action_id=$2 AND status='confirmed'",
                audit_ref,
                action_id,
            )
            return res.endswith("1")

    async def supersede_pending_actions(self, session_id: str) -> int:
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            res = await conn.execute(
                "UPDATE pending_actions SET status='superseded' WHERE session_id=$1 AND status='pending'",
                session_id,
            )
            return int(res.split()[-1])

    async def append_audit_log(self, entry: dict[str, Any]) -> None:
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO audit_logs VALUES ($1,$2,$3,$4,$5,$6,$7)",
                entry.get("id") or f"aud-{uuid.uuid4().hex[:12]}",
                entry["session_id"],
                entry["user_id"],
                entry["user_role"],
                entry["event_type"],
                _ensure_json_str(entry.get("details_json", {})),
                entry.get("created_at", _utc_now()),
            )

    async def list_audit_logs(self, limit: int = 100) -> list[dict[str, Any]]:
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch("SELECT * FROM audit_logs ORDER BY created_at DESC LIMIT $1", limit)
            return [dict(r) for r in rows]

    async def record_telemetry_event(self, event: dict[str, Any]) -> None:
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO telemetry_events VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)",
                event.get("id") or f"tel-{uuid.uuid4().hex[:12]}",
                event["session_id"],
                event["user_role"],
                event.get("language", "hi-Latn"),
                event.get("ttfa_ms"),
                event.get("barge_in_cancel_ms"),
                event.get("tool_latency_ms"),
                int(bool(event.get("resolved_onsite", False))),
                float(event.get("estimated_cost_inr", 0.0)),
                event.get("created_at", _utc_now()),
            )

    async def list_telemetry_events(self, limit: int = 500) -> list[dict[str, Any]]:
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch("SELECT * FROM telemetry_events ORDER BY created_at DESC LIMIT $1", limit)
            return [dict(r) for r in rows]
