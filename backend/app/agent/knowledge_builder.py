"""Offline & webhook KnowledgeBuilder for PR-drift classification and 2-way learn promotion."""

from __future__ import annotations

import json
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from app.ports.ai import LLMProvider, VectorStore
from app.ports.stores import CapabilityStore


class DailyLLMBudgetExceededError(Exception):
    """Raised when daily LLM drift-analysis call cap is reached."""


class KnowledgeBuilder:
    """Orchestrates PR-drift detection, vector indexing, and lead-approved KB promotion."""

    def __init__(
        self,
        *,
        store: CapabilityStore,
        llm: LLMProvider,
        vectors: VectorStore,
        max_daily_llm_calls: int = 250,
    ) -> None:
        self.store = store
        self.llm = llm
        self.vectors = vectors
        self.max_daily_llm_calls = max_daily_llm_calls
        self._daily_llm_calls = 0

    async def index_approved_knowledge(self) -> int:
        """Index all approved capabilities and public Jira caveats into VectorStore."""
        count = 0
        # Query broad list of seeded products/connectors
        matrix_caps = await self.store.lookup_capability("", "rotate_password", approved_only=True)
        # SQLite LIKE '%%' returns all rotate_password; also grab reconcile & ssh_key_rotate
        extra_reconcile = await self.store.lookup_capability(
            "", "reconcile_out_of_sync", approved_only=True
        )
        extra_ssh = await self.store.lookup_capability("", "ssh_key_rotate", approved_only=True)
        extra_field = await self.store.lookup_capability("", "field_workaround", approved_only=True)

        for cap in [*matrix_caps, *extra_reconcile, *extra_ssh, *extra_field]:
            text = (
                f"{cap['product']} {cap['connector']} {cap['connector_version']} "
                f"{cap['capability_key']} {cap['auth_mode']} status={cap['status']} "
                f"{cap['release_citation']}"
            )
            await self.vectors.upsert_document(
                f"cap:{cap['id']}",
                text,
                {
                    "type": "capability",
                    "product": cap["product"],
                    "connector": cap["connector"],
                    "connector_version": cap["connector_version"],
                    "status": cap["status"],
                    "release_citation": cap["release_citation"],
                },
            )
            count += 1

        for cav in await self.store.list_jira_caveats():
            text = (
                f"Jira {cav['ticket_id']} (mock) {cav['product']} {cav['connector']} "
                f"fixed_in={cav.get('fixed_in_version')} {cav['summary_public']}"
            )
            await self.vectors.upsert_document(
                f"jira:{cav['ticket_id']}",
                text,
                {
                    "type": "jira_caveat",
                    "ticket_id": cav["ticket_id"],
                    "product": cav["product"],
                    "connector": cav["connector"],
                    "fixed_in_version": cav.get("fixed_in_version"),
                },
            )
            count += 1

        return count

    async def analyze_pr_event(
        self,
        *,
        pr_number: int,
        commit_sha: str,
        connector: str,
        code_path: str,
        doc_path: str,
        diff_text: str,
        doc_excerpt: str = "",
    ) -> dict[str, Any]:
        """Classify a PR diff for doc-code drift and record idempotent drift_alerts."""
        if self._daily_llm_calls >= self.max_daily_llm_calls:
            raise DailyLLMBudgetExceededError("Daily PR drift LLM budget cap reached")

        t_start = time.perf_counter()
        self._daily_llm_calls += 1
        result = await self.llm.classify_pr_drift(
            diff_text=diff_text,
            doc_excerpt=doc_excerpt,
            code_path=code_path,
            doc_path=doc_path,
        )
        latency_ms = round((time.perf_counter() - t_start) * 1000.0, 2)

        alert_id: str | None = None
        if result.drift_detected:
            alert_id = await self.store.create_drift_alert(
                {
                    "pr_number": pr_number,
                    "commit_sha": commit_sha,
                    "connector": connector,
                    "doc_path": doc_path,
                    "doc_claim": result.doc_claim,
                    "code_path": code_path,
                    "code_truth": result.code_truth,
                    "severity": result.severity,
                    "status": "open",
                    "detected_at": datetime.now(UTC).isoformat(),
                }
            )

        return {
            "pr_number": pr_number,
            "commit_sha": commit_sha,
            "drift_detected": result.drift_detected,
            "alert_id": alert_id,
            "severity": result.severity,
            "doc_claim": result.doc_claim,
            "code_truth": result.code_truth,
            "reason": result.reason,
            "estimated_cost_inr": result.estimated_cost_inr,
            "latency_ms": latency_ms,
            "model_id": result.model_id,
        }

    async def _repo_sync_records(self, payload: dict[str, Any]) -> list[dict[str, Any]]:
        """Return the capability records a repo_sync review item covers, by id."""
        wanted = set(payload.get("capability_ids") or [])
        lookups = payload.get("lookups") or [[payload.get("repo_slug") or "", "repo_code_truth"]]
        found: dict[str, dict[str, Any]] = {}
        for product, capability_key in lookups:
            rows = await self.store.lookup_capability(
                product=str(product), capability_key=str(capability_key), approved_only=False
            )
            for row in rows:
                if row["id"] in wanted:
                    found[row["id"]] = row
        return list(found.values())

    async def _set_repo_sync_review(
        self, payload: dict[str, Any], review_status: str, reviewer: str | None
    ) -> list[str]:
        repo_slug = payload.get("repo_slug", "repo")
        branch = payload.get("branch", "main")
        label = "approved" if review_status == "approved" else "rejected in review"
        updated: list[str] = []
        for row in await self._repo_sync_records(payload):
            row = dict(row)
            row["review_status"] = review_status
            row["approved_by"] = reviewer if review_status == "approved" else None
            row["trust_score"] = 0.8 if review_status == "approved" else 0.5
            citation = str(row.get("release_citation") or "")
            if row.get("capability_key") == "repo_code_truth":
                row["release_citation"] = f"{repo_slug} ({branch}) code sync, {label}"
            else:
                row["release_citation"] = citation.replace("pending review", label)
            row["updated_at"] = datetime.now(UTC).isoformat()
            await self.store.upsert_capability(row)
            updated.append(row["id"])
        return updated

    async def reject_review_item(self, item: dict[str, Any], reviewer: str) -> list[str]:
        """Keep a rejected item's records out of answers. Returns the record ids changed."""
        if item.get("item_type") != "repo_sync":
            return []
        raw_payload = item["payload_json"]
        payload = json.loads(raw_payload) if isinstance(raw_payload, str) else dict(raw_payload)
        return await self._set_repo_sync_review(payload, "rejected", reviewer)

    async def promote_review_item(
        self, item: dict[str, Any], approver: str
    ) -> dict[str, Any]:
        """Promote a lead-approved field note or PR update into live capabilities & VectorStore."""
        raw_payload = item["payload_json"]
        payload = json.loads(raw_payload) if isinstance(raw_payload, str) else dict(raw_payload)

        if item.get("item_type") == "repo_sync":
            # A repo sync's records already exist; approval only makes them count.
            capability_ids = await self._set_repo_sync_review(payload, "approved", approver)
            return {
                "id": f"repo-sync:{payload.get('repo_slug', 'repo')}",
                "capability_ids": capability_ids,
            }

        product = payload.get("product", "PostgreSQL 16")
        connector = payload.get("connector", "pg-connector")
        connector_version = payload.get("connector_version", "v3.9")
        capability_key = payload.get("capability_key", "field_workaround")
        auth_mode = payload.get("auth_mode") or "default"
        note_text = payload.get("note_text") or payload.get("summary") or "Verified field note"

        cap_id = f"learned-{item['id']}-{uuid.uuid4().hex[:6]}"
        record = {
            "id": cap_id,
            "product": product,
            "product_version": payload.get("product_version", "current"),
            "connector": connector,
            "connector_version": connector_version,
            "capability_key": capability_key,
            "auth_mode": auth_mode,
            "config_constraints_json": {"verified_note": note_text},
            "status": "caveated" if item["item_type"] == "field_voice_note" else "supported",
            "release_citation": f"{connector} {connector_version} · Approved Note ({item['id']})",
            "code_provenance_json": {
                "repo": "openbao/openbao",
                "file": f"field_notes/{item['id']}.md",
                "line": 1,
                "symbol": f"approved_by:{approver}",
            },
            "trust_score": float(item.get("trust_score", 0.9)),
            "review_status": "approved",
            "approved_by": approver,
            "updated_at": datetime.now(UTC).isoformat(),
        }
        await self.store.upsert_capability(record)

        await self.vectors.upsert_document(
            f"learned:{cap_id}",
            f"{product} {connector} {connector_version} {auth_mode} {note_text}",
            {
                "type": "approved_field_note",
                "product": product,
                "connector": connector,
                "connector_version": connector_version,
                "release_citation": record["release_citation"],
            },
        )
        return record
