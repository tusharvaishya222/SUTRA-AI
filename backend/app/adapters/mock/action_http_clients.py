"""Async HTTP clients for Sutra's permanent mock-services FastAPI server."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import httpx

# RFEs, staged packs, briefs and Slack alerts are mock-only. They must never be pointed at
# GitHub (where they would open issues or ping CODEOWNERS on a real repository).
_FORBIDDEN_ACTION_HOSTS = ("github.com", "api.github.com", "githubusercontent.com")


class HttpMockEnterpriseClients:
    """Unified client implementing Tenant, Ticketing, StagingPortal, and MailerSlack protocols."""

    def __init__(
        self,
        base_url: str = "http://localhost:8010",
        client: httpx.AsyncClient | None = None,
    ) -> None:
        host = (urlparse(base_url).hostname or "").lower()
        if any(host == h or host.endswith("." + h) for h in _FORBIDDEN_ACTION_HOSTS):
            raise ValueError(
                f"mock enterprise actions cannot target {host}; point MOCK_SERVICES_URL at mock-services"
            )
        self.base_url = base_url.rstrip("/")
        self._injected_client = client

    def _client(self) -> httpx.AsyncClient:
        if self._injected_client is not None:
            return self._injected_client
        return httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx.Timeout(10.0, connect=0.25),
        )

    async def _request(
        self, method: str, path: str, **kwargs: Any
    ) -> httpx.Response:
        if self._injected_client is not None:
            return await self._injected_client.request(method, path, **kwargs)
        async with httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx.Timeout(10.0, connect=0.25),
        ) as client:
            return await client.request(method, path, **kwargs)

    async def get_tenant(self, tenant_id: str) -> dict[str, Any] | None:
        resp = await self._request("GET", f"/tenants/{tenant_id}")
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return resp.json()

    async def list_tenants(self) -> list[dict[str, Any]]:
        resp = await self._request("GET", "/tenants")
        resp.raise_for_status()
        return resp.json()

    async def list_caveats(
        self, product: str | None = None, connector: str | None = None
    ) -> list[dict[str, Any]]:
        params: dict[str, str] = {}
        if product:
            params["product"] = product
        if connector:
            params["connector"] = connector
        resp = await self._request("GET", "/jira/caveats", params=params)
        resp.raise_for_status()
        return resp.json()

    async def create_rfe_ticket(
        self,
        product: str,
        connector: str,
        requested_capability: str,
        owner_handle: str,
        requester: str = "sutra-agent",
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        resp = await self._request(
            "POST",
            "/jira/tickets",
            json={
                "product": product,
                "connector": connector,
                "requested_capability": requested_capability,
                "owner_handle": owner_handle,
                "requester": requester,
                "idempotency_key": idempotency_key,
            },
        )
        resp.raise_for_status()
        return resp.json()

    async def stage_pack(
        self,
        tenant_id: str,
        connector: str,
        target_version: str,
        requested_by: str = "sutra-agent",
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        resp = await self._request(
            "POST",
            "/staging/stage-pack",
            json={
                "tenant_id": tenant_id,
                "connector": connector,
                "target_version": target_version,
                "requested_by": requested_by,
                "idempotency_key": idempotency_key,
            },
        )
        resp.raise_for_status()
        return resp.json()

    async def send_compat_brief(
        self,
        tenant_id: str,
        recipient_email: str,
        product: str,
        connector: str,
        summary_points: list[str],
        citations: list[str] | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        resp = await self._request(
            "POST",
            "/mailer/briefs",
            json={
                "tenant_id": tenant_id,
                "recipient_email": recipient_email,
                "product": product,
                "connector": connector,
                "summary_points": summary_points,
                "citations": citations or [],
                "idempotency_key": idempotency_key,
            },
        )
        resp.raise_for_status()
        return resp.json()

    async def notify_slack(
        self, channel: str, message: str, connector: str | None = None
    ) -> dict[str, Any]:
        resp = await self._request(
            "POST",
            "/slack/notify",
            json={"channel": channel, "message": message, "connector": connector},
        )
        resp.raise_for_status()
        return resp.json()
