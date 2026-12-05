"""BigQuery & Cloud Logging telemetry sink for Sutra latency, ROI, and audit metrics."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger("sutra.telemetry")


class BigQueryTelemetrySink:
    """Streams turn latency, ₹/query cost, and security audit logs to BigQuery."""

    def __init__(
        self,
        *,
        project_id: str,
        dataset: str = "sutra_telemetry",
        client: Any | None = None,
    ) -> None:
        self.project_id = project_id
        self.dataset = dataset
        self._client = client

    def _get_client(self) -> Any:
        if self._client is None:
            from google.cloud import bigquery

            self._client = bigquery.Client(project=self.project_id)
        return self._client

    async def _insert_row(self, table: str, row: dict[str, Any]) -> None:
        table_ref = f"{self.project_id}.{self.dataset}.{table}"

        def _send() -> None:
            errors = self._get_client().insert_rows_json(table_ref, [row])
            if errors:
                logger.warning("BigQuery insert errors for %s: %s", table_ref, errors)

        await asyncio.to_thread(_send)

    async def record_telemetry_event(self, event: dict[str, Any]) -> None:
        row = {
            "session_id": event["session_id"],
            "user_role": event["user_role"],
            "language": event.get("language", "hi-Latn"),
            "ttfa_ms": event.get("ttfa_ms"),
            "barge_in_cancel_ms": event.get("barge_in_cancel_ms"),
            "tool_latency_ms": event.get("tool_latency_ms"),
            "resolved_onsite": bool(event.get("resolved_onsite", False)),
            "estimated_cost_inr": float(event.get("estimated_cost_inr", 0.0)),
            "created_at": event.get("created_at", datetime.now(UTC).isoformat()),
        }
        logger.info("sutra_turn_telemetry %s", json.dumps(row))
        await self._insert_row("telemetry_events", row)

    async def record_audit_log(self, entry: dict[str, Any]) -> None:
        row = {
            "session_id": entry["session_id"],
            "user_id": entry["user_id"],
            "user_role": entry["user_role"],
            "event_type": entry["event_type"],
            "details_json": json.dumps(entry.get("details_json", {})),
            "created_at": entry.get("created_at", datetime.now(UTC).isoformat()),
        }
        logger.info("sutra_audit_event %s", json.dumps(row))
        await self._insert_row("audit_logs", row)
