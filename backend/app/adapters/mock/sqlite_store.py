"""SQLite adapter implementing CapabilityStore for local mock & hybrid modes."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiosqlite


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def resolve_sqlite_path(database_url: str | Path) -> str:
    """Convert a SQLAlchemy-style sqlite URL or raw path into a filesystem path."""
    if isinstance(database_url, Path):
        return str(database_url)
    for prefix in ("sqlite+aiosqlite:///", "sqlite:///"):
        if database_url.startswith(prefix):
            return database_url[len(prefix) :]
    return database_url


def _ensure_json_str(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


class SQLiteCapabilityStore:
    """Async SQLite CapabilityStore backing all 8 relational tables."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = resolve_sqlite_path(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)

    @asynccontextmanager
    async def _connect(self) -> AsyncIterator[aiosqlite.Connection]:
        async with aiosqlite.connect(self.db_path, timeout=30.0) as conn:
            conn.row_factory = aiosqlite.Row
            await conn.execute("PRAGMA busy_timeout=10000;")
            yield conn

    async def initialize(self) -> None:
        async with self._connect() as conn:
            await conn.executescript(
                """
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS capabilities (
                    id TEXT PRIMARY KEY,
                    product TEXT NOT NULL,
                    product_version TEXT NOT NULL,
                    connector TEXT NOT NULL,
                    connector_version TEXT NOT NULL,
                    capability_key TEXT NOT NULL,
                    auth_mode TEXT NOT NULL,
                    config_constraints_json TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('supported', 'unsupported', 'caveated', 'deprecated')),
                    release_citation TEXT NOT NULL,
                    code_provenance_json TEXT NOT NULL,
                    trust_score REAL NOT NULL DEFAULT 1.0,
                    review_status TEXT NOT NULL DEFAULT 'approved' CHECK (review_status IN ('pending', 'approved', 'rejected')),
                    approved_by TEXT,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_capabilities_lookup
                    ON capabilities (product, capability_key, auth_mode, connector_version);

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
                    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'doc_fixed', 'ignored')),
                    detected_at TEXT NOT NULL,
                    UNIQUE(pr_number, commit_sha, doc_path, code_path)
                );
                CREATE INDEX IF NOT EXISTS idx_drift_status ON drift_alerts (status);

                CREATE TABLE IF NOT EXISTS review_queue (
                    id TEXT PRIMARY KEY,
                    item_type TEXT NOT NULL CHECK (item_type IN ('pr_capability_update', 'field_voice_note', 'repo_sync')),
                    payload_json TEXT NOT NULL,
                    submitted_by TEXT NOT NULL,
                    source_role TEXT NOT NULL,
                    trust_score REAL NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
                    reviewed_by TEXT,
                    reviewed_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_review_status ON review_queue (status);

                CREATE TABLE IF NOT EXISTS pending_actions (
                    action_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    tenant_id TEXT NOT NULL,
                    action_type TEXT NOT NULL CHECK (action_type IN ('stage_pack', 'send_compat_brief', 'create_rfe_ticket')),
                    payload_json TEXT NOT NULL,
                    payload_hash TEXT NOT NULL,
                    readback_text TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('pending', 'confirmed', 'cancelled', 'expired', 'executed', 'superseded')),
                    expires_at TEXT NOT NULL,
                    confirmation_transcript TEXT,
                    confirmed_at TEXT,
                    audit_ref TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_pending_actions_session
                    ON pending_actions (session_id, status);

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
                    estimated_cost_inr REAL NOT NULL DEFAULT 0.0,
                    created_at TEXT NOT NULL
                );
                """
            )
            await conn.commit()
            await self._allow_repo_sync_reviews(conn)

    async def _allow_repo_sync_reviews(self, conn: aiosqlite.Connection) -> None:
        """Rebuild review_queue once in a database made before repo_sync review items.

        SQLite can't change a CHECK constraint in place, and INSERT OR IGNORE would
        otherwise drop a repo_sync item without an error.
        """
        cursor = await conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'review_queue'"
        )
        row = await cursor.fetchone()
        if row is None or "repo_sync" in (row[0] or ""):
            return
        await conn.executescript(
            """
            BEGIN;
            ALTER TABLE review_queue RENAME TO review_queue_old;
            CREATE TABLE review_queue (
                id TEXT PRIMARY KEY,
                item_type TEXT NOT NULL CHECK (item_type IN ('pr_capability_update', 'field_voice_note', 'repo_sync')),
                payload_json TEXT NOT NULL,
                submitted_by TEXT NOT NULL,
                source_role TEXT NOT NULL,
                trust_score REAL NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
                reviewed_by TEXT,
                reviewed_at TEXT
            );
            INSERT INTO review_queue SELECT * FROM review_queue_old;
            DROP TABLE review_queue_old;
            CREATE INDEX IF NOT EXISTS idx_review_status ON review_queue (status);
            COMMIT;
            """
        )

    async def upsert_capability(self, record: dict[str, Any]) -> None:
        async with self._connect() as conn:
            await conn.execute(
                """
                INSERT INTO capabilities (
                    id, product, product_version, connector, connector_version,
                    capability_key, auth_mode, config_constraints_json, status,
                    release_citation, code_provenance_json, trust_score,
                    review_status, approved_by, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    product=excluded.product,
                    product_version=excluded.product_version,
                    connector=excluded.connector,
                    connector_version=excluded.connector_version,
                    capability_key=excluded.capability_key,
                    auth_mode=excluded.auth_mode,
                    config_constraints_json=excluded.config_constraints_json,
                    status=excluded.status,
                    release_citation=excluded.release_citation,
                    code_provenance_json=excluded.code_provenance_json,
                    trust_score=excluded.trust_score,
                    review_status=excluded.review_status,
                    approved_by=excluded.approved_by,
                    updated_at=excluded.updated_at
                """,
                (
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
                ),
            )
            await conn.commit()

    async def lookup_capability(
        self,
        product: str,
        capability_key: str,
        auth_mode: str | None = None,
        connector: str | None = None,
        connector_version: str | None = None,
        approved_only: bool = True,
    ) -> list[dict[str, Any]]:
        clauses = [
            "LOWER(product) LIKE ?",
            "LOWER(capability_key) = ?",
        ]
        params: list[Any] = [f"%{product.strip().lower()}%", capability_key.strip().lower()]

        if auth_mode:
            clauses.append("LOWER(auth_mode) = ?")
            params.append(auth_mode.strip().lower())
        if connector:
            clauses.append("LOWER(connector) = ?")
            params.append(connector.strip().lower())
        if connector_version:
            clauses.append("LOWER(connector_version) = ?")
            params.append(connector_version.strip().lower())
        if approved_only:
            clauses.append("review_status = 'approved'")

        sql = (
            "SELECT * FROM capabilities WHERE "
            + " AND ".join(clauses)
            + " ORDER BY connector_version ASC"
        )
        async with self._connect() as conn:
            cursor = await conn.execute(sql, params)
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    async def get_matrix(self, product: str, connector: str) -> list[dict[str, Any]]:
        async with self._connect() as conn:
            cursor = await conn.execute(
                """
                SELECT * FROM capabilities
                WHERE LOWER(product) LIKE ? AND LOWER(connector) = ?
                  AND review_status = 'approved'
                ORDER BY capability_key ASC, auth_mode ASC, connector_version ASC
                """,
                (f"%{product.strip().lower()}%", connector.strip().lower()),
            )
            return [dict(row) for row in await cursor.fetchall()]

    async def upsert_jira_caveat(self, caveat: dict[str, Any]) -> None:
        async with self._connect() as conn:
            await conn.execute(
                """
                INSERT INTO jira_caveats (
                    ticket_id, product, connector, affected_versions_json,
                    fixed_in_version, severity, summary_public, internal_notes, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(ticket_id) DO UPDATE SET
                    product=excluded.product,
                    connector=excluded.connector,
                    affected_versions_json=excluded.affected_versions_json,
                    fixed_in_version=excluded.fixed_in_version,
                    severity=excluded.severity,
                    summary_public=excluded.summary_public,
                    internal_notes=excluded.internal_notes,
                    status=excluded.status
                """,
                (
                    caveat["ticket_id"],
                    caveat["product"],
                    caveat["connector"],
                    _ensure_json_str(
                        caveat.get("affected_versions_json")
                        or caveat.get("affected_versions", [])
                    ),
                    caveat.get("fixed_in_version"),
                    caveat["severity"],
                    caveat["summary_public"],
                    caveat["internal_notes"],
                    caveat["status"],
                ),
            )
            await conn.commit()

    async def list_jira_caveats(
        self, product: str | None = None, connector: str | None = None
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if product:
            clauses.append("LOWER(product) LIKE ?")
            params.append(f"%{product.strip().lower()}%")
        if connector:
            clauses.append("LOWER(connector) = ?")
            params.append(connector.strip().lower())
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        async with self._connect() as conn:
            cursor = await conn.execute(f"SELECT * FROM jira_caveats {where}", params)
            return [dict(row) for row in await cursor.fetchall()]

    async def upsert_tenant(self, tenant: dict[str, Any]) -> None:
        async with self._connect() as conn:
            await conn.execute(
                """
                INSERT INTO tenants (
                    tenant_id, name, pam_version, installed_packs_json,
                    staging_env_url, primary_contact_email
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(tenant_id) DO UPDATE SET
                    name=excluded.name,
                    pam_version=excluded.pam_version,
                    installed_packs_json=excluded.installed_packs_json,
                    staging_env_url=excluded.staging_env_url,
                    primary_contact_email=excluded.primary_contact_email
                """,
                (
                    tenant["tenant_id"],
                    tenant["name"],
                    tenant["pam_version"],
                    _ensure_json_str(
                        tenant.get("installed_packs_json")
                        or tenant.get("installed_packs", {})
                    ),
                    tenant["staging_env_url"],
                    tenant["primary_contact_email"],
                ),
            )
            await conn.commit()

    async def get_tenant(self, tenant_id: str) -> dict[str, Any] | None:
        async with self._connect() as conn:
            cursor = await conn.execute(
                "SELECT * FROM tenants WHERE LOWER(tenant_id) = ?",
                (tenant_id.strip().lower(),),
            )
            row = await cursor.fetchone()
            return dict(row) if row else None

    async def create_drift_alert(self, alert: dict[str, Any]) -> str:
        alert_id = alert.get("id") or f"drift-{uuid.uuid4().hex[:12]}"
        async with self._connect() as conn:
            await conn.execute(
                """
                INSERT OR IGNORE INTO drift_alerts (
                    id, pr_number, commit_sha, connector, doc_path, doc_claim,
                    code_path, code_truth, severity, status, detected_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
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
                ),
            )
            await conn.commit()
            cursor = await conn.execute(
                """
                SELECT id FROM drift_alerts
                WHERE pr_number = ? AND commit_sha = ? AND doc_path = ? AND code_path = ?
                """,
                (
                    int(alert["pr_number"]),
                    alert["commit_sha"],
                    alert["doc_path"],
                    alert["code_path"],
                ),
            )
            row = await cursor.fetchone()
            return str(row["id"]) if row else alert_id

    async def list_drift_alerts(self, status: str | None = None) -> list[dict[str, Any]]:
        async with self._connect() as conn:
            if status:
                cursor = await conn.execute(
                    "SELECT * FROM drift_alerts WHERE status = ? ORDER BY detected_at DESC",
                    (status,),
                )
            else:
                cursor = await conn.execute(
                    "SELECT * FROM drift_alerts ORDER BY detected_at DESC"
                )
            return [dict(row) for row in await cursor.fetchall()]

    async def update_drift_status(self, alert_id: str, status: str) -> bool:
        async with self._connect() as conn:
            cursor = await conn.execute(
                "UPDATE drift_alerts SET status = ? WHERE id = ?",
                (status, alert_id),
            )
            await conn.commit()
            return cursor.rowcount > 0

    async def enqueue_review_item(self, item: dict[str, Any]) -> str:
        item_id = item.get("id") or f"rev-{uuid.uuid4().hex[:12]}"
        async with self._connect() as conn:
            await conn.execute(
                """
                INSERT OR IGNORE INTO review_queue (
                    id, item_type, payload_json, submitted_by, source_role,
                    trust_score, status, reviewed_by, reviewed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item_id,
                    item["item_type"],
                    _ensure_json_str(item["payload_json"]),
                    item["submitted_by"],
                    item["source_role"],
                    float(item.get("trust_score", 0.85)),
                    item.get("status", "pending"),
                    item.get("reviewed_by"),
                    item.get("reviewed_at"),
                ),
            )
            await conn.commit()
            return item_id

    async def list_review_items(self, status: str | None = None) -> list[dict[str, Any]]:
        async with self._connect() as conn:
            if status:
                cursor = await conn.execute(
                    "SELECT * FROM review_queue WHERE status = ? ORDER BY id ASC",
                    (status,),
                )
            else:
                cursor = await conn.execute("SELECT * FROM review_queue ORDER BY id ASC")
            return [dict(row) for row in await cursor.fetchall()]

    async def approve_review_item(
        self, item_id: str, reviewer: str, approved: bool = True
    ) -> dict[str, Any] | None:
        new_status = "approved" if approved else "rejected"
        now = _utc_now()
        async with self._connect() as conn:
            cursor = await conn.execute(
                """
                UPDATE review_queue
                SET status = ?, reviewed_by = ?, reviewed_at = ?
                WHERE id = ? AND status = 'pending'
                """,
                (new_status, reviewer, now, item_id),
            )
            await conn.commit()
            if cursor.rowcount == 0:
                return None
            cur2 = await conn.execute("SELECT * FROM review_queue WHERE id = ?", (item_id,))
            row = await cur2.fetchone()
            return dict(row) if row else None

    async def create_pending_action(self, action: dict[str, Any]) -> None:
        async with self._connect() as conn:
            await conn.execute(
                """
                INSERT INTO pending_actions (
                    action_id, session_id, user_id, tenant_id, action_type,
                    payload_json, payload_hash, readback_text, status,
                    expires_at, confirmation_transcript, confirmed_at, audit_ref
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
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
                ),
            )
            await conn.commit()

    async def get_pending_action(self, action_id: str) -> dict[str, Any] | None:
        async with self._connect() as conn:
            cursor = await conn.execute(
                "SELECT * FROM pending_actions WHERE action_id = ?", (action_id,)
            )
            row = await cursor.fetchone()
            return dict(row) if row else None

    async def update_pending_action(self, action_id: str, updates: dict[str, Any]) -> None:
        if not updates:
            return
        allowed_cols = {
            "status",
            "confirmation_transcript",
            "confirmed_at",
            "audit_ref",
        }
        filtered = {k: v for k, v in updates.items() if k in allowed_cols}
        if not filtered:
            return
        assignments = ", ".join(f"{col} = ?" for col in filtered)
        values = [*filtered.values(), action_id]
        async with self._connect() as conn:
            await conn.execute(
                f"UPDATE pending_actions SET {assignments} WHERE action_id = ?",
                values,
            )
            await conn.commit()

    async def atomic_mark_action_executed(self, action_id: str, audit_ref: str) -> bool:
        async with self._connect() as conn:
            cursor = await conn.execute(
                """
                UPDATE pending_actions
                SET status = 'executed', audit_ref = ?
                WHERE action_id = ? AND status = 'confirmed'
                """,
                (audit_ref, action_id),
            )
            await conn.commit()
            return cursor.rowcount == 1

    async def supersede_pending_actions(self, session_id: str) -> int:
        async with self._connect() as conn:
            cursor = await conn.execute(
                """
                UPDATE pending_actions
                SET status = 'superseded'
                WHERE session_id = ? AND status = 'pending'
                """,
                (session_id,),
            )
            await conn.commit()
            return int(cursor.rowcount)

    async def append_audit_log(self, entry: dict[str, Any]) -> None:
        async with self._connect() as conn:
            await conn.execute(
                """
                INSERT INTO audit_logs (
                    id, session_id, user_id, user_role, event_type, details_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry.get("id") or f"aud-{uuid.uuid4().hex[:12]}",
                    entry["session_id"],
                    entry["user_id"],
                    entry["user_role"],
                    entry["event_type"],
                    _ensure_json_str(entry.get("details_json", {})),
                    entry.get("created_at", _utc_now()),
                ),
            )
            await conn.commit()

    async def list_audit_logs(self, limit: int = 100) -> list[dict[str, Any]]:
        async with self._connect() as conn:
            cursor = await conn.execute(
                "SELECT * FROM audit_logs ORDER BY created_at DESC LIMIT ?", (limit,)
            )
            return [dict(row) for row in await cursor.fetchall()]

    async def record_telemetry_event(self, event: dict[str, Any]) -> None:
        async with self._connect() as conn:
            await conn.execute(
                """
                INSERT INTO telemetry_events (
                    id, session_id, user_role, language, ttfa_ms,
                    barge_in_cancel_ms, tool_latency_ms, resolved_onsite,
                    estimated_cost_inr, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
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
                ),
            )
            await conn.commit()

    async def list_telemetry_events(self, limit: int = 500) -> list[dict[str, Any]]:
        async with self._connect() as conn:
            cursor = await conn.execute(
                "SELECT * FROM telemetry_events ORDER BY created_at DESC LIMIT ?", (limit,)
            )
            return [dict(row) for row in await cursor.fetchall()]

    async def count_rows(self, table: str) -> int:
        allowed_tables = {
            "capabilities",
            "jira_caveats",
            "tenants",
            "drift_alerts",
            "review_queue",
            "pending_actions",
            "audit_logs",
            "telemetry_events",
        }
        if table not in allowed_tables:
            raise ValueError(f"Unsupported table name: {table}")
        async with self._connect() as conn:
            cursor = await conn.execute(f"SELECT COUNT(*) AS cnt FROM {table}")
            row = await cursor.fetchone()
            return int(row["cnt"]) if row else 0
