"""Stateful in-memory store for permanent mock enterprise services."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .models import (
    BriefRecord,
    CreateRfeRequest,
    InspectionState,
    JiraCaveat,
    RfeTicket,
    SendBriefRequest,
    SlackNotification,
    SlackNotifyRequest,
    StagedPackReceipt,
    StagePackRequest,
    TenantRecord,
)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


class MockServicesStore:
    """Loads synthesized enterprise fixtures and tracks mutable action state."""

    def __init__(self, fixtures_dir: Path | None = None) -> None:
        default_dir = Path(__file__).resolve().parents[2] / "fixtures" / "synthetic-enterprise"
        self.fixtures_dir = fixtures_dir or default_dir
        self._tenants: dict[str, TenantRecord] = {}
        self._caveats: list[JiraCaveat] = []
        self._slack_threads: list[dict[str, Any]] = []
        self._staged_packs: list[StagedPackReceipt] = []
        self._rfe_tickets: list[RfeTicket] = []
        self._sent_briefs: dict[str, BriefRecord] = {}
        self._slack_notifications: list[SlackNotification] = []
        self._idempotency_cache: dict[str, Any] = {}
        self._seq = 1000
        self.reset()

    def _next_num(self) -> int:
        self._seq += 1
        return self._seq

    def reset(self) -> None:
        """Reload immutable fixtures and clear all mutable runtime actions."""
        tenants_raw = json.loads(
            (self.fixtures_dir / "tenants.json").read_text(encoding="utf-8")
        )
        caveats_raw = json.loads(
            (self.fixtures_dir / "jira_caveats.json").read_text(encoding="utf-8")
        )
        slack_raw = json.loads(
            (self.fixtures_dir / "slack_threads.json").read_text(encoding="utf-8")
        )

        self._tenants = {
            item["tenant_id"]: TenantRecord(**item) for item in tenants_raw
        }
        self._caveats = [JiraCaveat(**item) for item in caveats_raw]
        self._slack_threads = list(slack_raw)

        self._staged_packs.clear()
        self._rfe_tickets.clear()
        self._sent_briefs.clear()
        self._slack_notifications.clear()
        self._idempotency_cache.clear()
        self._seq = 1000

    def list_tenants(self) -> list[TenantRecord]:
        return list(self._tenants.values())

    def get_tenant(self, tenant_id: str) -> TenantRecord | None:
        return self._tenants.get(tenant_id.lower())

    def list_caveats(
        self, product: str | None = None, connector: str | None = None
    ) -> list[JiraCaveat]:
        results = self._caveats
        if product:
            p_low = product.lower()
            results = [c for c in results if p_low in c.product.lower()]
        if connector:
            c_low = connector.lower()
            results = [c for c in results if c_low == c.connector.lower()]
        return results

    def stage_pack(self, req: StagePackRequest) -> StagedPackReceipt | None:
        if req.idempotency_key and f"stage:{req.idempotency_key}" in self._idempotency_cache:
            return self._idempotency_cache[f"stage:{req.idempotency_key}"]

        tenant = self.get_tenant(req.tenant_id)
        if tenant is None:
            return None

        receipt = StagedPackReceipt(
            staging_id=f"STG-{self._next_num()}",
            tenant_id=tenant.tenant_id,
            connector=req.connector,
            target_version=req.target_version,
            staging_env_url=tenant.staging_env_url,
            staged_at=_utc_now(),
        )
        tenant.staged_packs[req.connector] = req.target_version
        self._staged_packs.append(receipt)
        if req.idempotency_key:
            self._idempotency_cache[f"stage:{req.idempotency_key}"] = receipt
        return receipt

    def create_rfe(self, req: CreateRfeRequest) -> RfeTicket:
        if req.idempotency_key and f"rfe:{req.idempotency_key}" in self._idempotency_cache:
            return self._idempotency_cache[f"rfe:{req.idempotency_key}"]

        ticket = RfeTicket(
            ticket_id=f"RFE-{self._next_num()}",
            product=req.product,
            connector=req.connector,
            requested_capability=req.requested_capability,
            owner_handle=req.owner_handle,
            requester=req.requester,
            created_at=_utc_now(),
        )
        self._rfe_tickets.append(ticket)
        if req.idempotency_key:
            self._idempotency_cache[f"rfe:{req.idempotency_key}"] = ticket
        return ticket

    def list_rfe_tickets(self) -> list[RfeTicket]:
        return list(self._rfe_tickets)

    def send_brief(self, req: SendBriefRequest) -> BriefRecord:
        if req.idempotency_key and f"brief:{req.idempotency_key}" in self._idempotency_cache:
            return self._idempotency_cache[f"brief:{req.idempotency_key}"]

        brief = BriefRecord(
            brief_id=f"BRF-{self._next_num()}",
            tenant_id=req.tenant_id,
            recipient_email=req.recipient_email,
            product=req.product,
            connector=req.connector,
            summary_points=req.summary_points,
            citations=req.citations,
            created_at=_utc_now(),
        )
        self._sent_briefs[brief.brief_id] = brief
        if req.idempotency_key:
            self._idempotency_cache[f"brief:{req.idempotency_key}"] = brief
        return brief

    def get_brief(self, brief_id: str) -> BriefRecord | None:
        return self._sent_briefs.get(brief_id)

    def notify_slack(self, req: SlackNotifyRequest) -> SlackNotification:
        note = SlackNotification(
            notification_id=f"SLK-{self._next_num()}",
            channel=req.channel,
            message=req.message,
            connector=req.connector,
            sent_at=_utc_now(),
        )
        self._slack_notifications.append(note)
        return note

    def list_slack_threads(self) -> list[dict[str, Any]]:
        return list(self._slack_threads)

    def inspection_state(self) -> InspectionState:
        return InspectionState(
            staged_packs_count=len(self._staged_packs),
            rfe_tickets_count=len(self._rfe_tickets),
            sent_briefs_count=len(self._sent_briefs),
            slack_notifications_count=len(self._slack_notifications),
            staged_packs=list(self._staged_packs),
            rfe_tickets=list(self._rfe_tickets),
            sent_briefs=list(self._sent_briefs.values()),
            slack_notifications=list(self._slack_notifications),
        )
