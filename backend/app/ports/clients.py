"""Hexagonal client protocols for external/mocked enterprise action systems."""

from __future__ import annotations

from typing import Any, Protocol


class TenantClient(Protocol):
    async def get_tenant(self, tenant_id: str) -> dict[str, Any] | None: ...

    async def list_tenants(self) -> list[dict[str, Any]]: ...


class TicketingClient(Protocol):
    async def list_caveats(
        self, product: str | None = None, connector: str | None = None
    ) -> list[dict[str, Any]]: ...

    async def create_rfe_ticket(
        self,
        product: str,
        connector: str,
        requested_capability: str,
        owner_handle: str,
        requester: str = "sutra-agent",
        idempotency_key: str | None = None,
    ) -> dict[str, Any]: ...


class StagingPortalClient(Protocol):
    async def stage_pack(
        self,
        tenant_id: str,
        connector: str,
        target_version: str,
        requested_by: str = "sutra-agent",
        idempotency_key: str | None = None,
    ) -> dict[str, Any]: ...


class MailerSlackClient(Protocol):
    async def send_compat_brief(
        self,
        tenant_id: str,
        recipient_email: str,
        product: str,
        connector: str,
        summary_points: list[str],
        citations: list[str] | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]: ...

    async def notify_slack(
        self, channel: str, message: str, connector: str | None = None
    ) -> dict[str, Any]: ...
