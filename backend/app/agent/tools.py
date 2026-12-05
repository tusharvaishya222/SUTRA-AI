"""The 8 core Sutra ADK tools plus two-phase propose_action helper."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Literal

import httpx

from app.core.acl import (
    PermissionDeniedError,
    assert_permission,
    project_capability_record,
    project_jira_caveat,
)
from app.core.auth import UserContext
from app.core.confirmation import ConfirmationError
from app.core.dlp import enforce_dlp

if TYPE_CHECKING:
    from app.core.container import SutraContainer


class SutraToolkit:
    """Role-bound and session-bound toolset exposed to the Sutra Decision Agent."""

    def __init__(
        self,
        *,
        container: SutraContainer,
        user_ctx: UserContext,
        session_id: str,
    ) -> None:
        self.container = container
        self.user_ctx = user_ctx
        self.session_id = session_id

    async def capability_lookup(
        self,
        product: str,
        capability_key: str,
        auth_mode: str | None = None,
        connector: str | None = None,
        connector_version: str | None = None,
    ) -> dict[str, Any]:
        """Look up deterministic product/connector capability truth and role-safe Jira caveats."""
        rows = await self.container.store.lookup_capability(
            product=product,
            capability_key=capability_key,
            auth_mode=auth_mode,
            connector=connector,
            connector_version=connector_version,
            approved_only=True,
        )
        projected_caps = [project_capability_record(r, self.user_ctx) for r in rows]

        raw_caveats = await self.container.store.list_jira_caveats(
            product=product, connector=connector
        )
        projected_cavs = [
            p
            for p in (project_jira_caveat(c, self.user_ctx) for c in raw_caveats)
            if p is not None
        ]

        if not projected_caps:
            return {
                "status": "unverified",
                "message": (
                    "Unverified combination in the Capability Graph — Sutra never guesses. "
                    "Use find_code_owner and propose create_rfe_ticket."
                ),
                "capabilities": [],
                "caveats": projected_cavs,
            }

        supported_versions = [
            c["connector_version"] for c in projected_caps if c["status"] == "supported"
        ]
        return {
            "status": "verified",
            "supported_versions": supported_versions,
            "latest_supported_version": supported_versions[-1] if supported_versions else None,
            "capabilities": projected_caps,
            "caveats": projected_cavs,
        }

    async def tenant_pack_check(
        self,
        tenant_id: str,
        connector: str,
    ) -> dict[str, Any]:
        """Check a client tenant's live PAM version and installed connector pack version."""
        tenant: dict[str, Any] | None = None
        try:
            tenant = await self.container.clients.get_tenant(tenant_id)
        except httpx.HTTPError:
            tenant = None

        if tenant is None:
            cached = await self.container.store.get_tenant(tenant_id)
            if cached is not None:
                packs = cached["installed_packs_json"]
                if isinstance(packs, str):
                    packs = json.loads(packs)
                tenant = {
                    "tenant_id": cached["tenant_id"],
                    "name": cached["name"],
                    "pam_version": cached["pam_version"],
                    "installed_packs": packs,
                    "staging_env_url": cached["staging_env_url"],
                    "primary_contact_email": cached["primary_contact_email"],
                }

        if tenant is None:
            return {"ok": False, "error": "TENANT_NOT_FOUND", "tenant_id": tenant_id}

        installed_packs = tenant.get("installed_packs", {})
        installed_ver = installed_packs.get(connector)
        return {
            "ok": True,
            "tenant_id": tenant["tenant_id"],
            "tenant_name": tenant["name"],
            "pam_version": tenant["pam_version"],
            "connector": connector,
            "installed_version": installed_ver,
            "staging_env_url": tenant["staging_env_url"],
            "primary_contact_email": tenant["primary_contact_email"],
        }

    async def search_knowledge(
        self,
        query: str,
        top_k: int = 5,
    ) -> dict[str, Any]:
        """Search approved capabilities, release manifests, field notes, and public caveats."""
        hits = await self.container.vectors.search(query, top_k=top_k)
        safe_hits: list[dict[str, Any]] = []
        for hit in hits:
            scan = await enforce_dlp(
                hit["text"],
                self.user_ctx,
                self.container.store,
                self.session_id,
            )
            safe_hits.append(
                {
                    "doc_id": hit["doc_id"],
                    "score": hit["score"],
                    "text": scan.sanitized_text,
                    "metadata": hit["metadata"],
                }
            )
        return {"hits": safe_hits}

    async def propose_action(
        self,
        action_type: Literal["stage_pack", "send_compat_brief", "create_rfe_ticket"],
        tenant_id: str,
        payload: dict[str, Any],
        readback_text: str,
    ) -> dict[str, Any]:
        """Create a 90s PendingAction proposal requiring explicit spoken confirmation."""
        try:
            proposal = await self.container.confirmation_gate.propose_action(
                session_id=self.session_id,
                user_ctx=self.user_ctx,
                tenant_id=tenant_id,
                action_type=action_type,
                payload=payload,
                readback_text=readback_text,
            )
        except PermissionDeniedError as exc:
            return {"ok": False, "error": "FORBIDDEN", "message": str(exc)}
        return {
            "ok": True,
            "action_id": proposal["action_id"],
            "action_type": proposal["action_type"],
            "readback_text": proposal["readback_text"],
            "expires_at": proposal["expires_at"],
            "status": "pending",
        }

    async def stage_pack(
        self,
        tenant_id: str,
        connector: str,
        target_version: str,
        confirmation_token: str | None = None,
    ) -> dict[str, Any]:
        """Stage a verified connector pack to a tenant staging environment (requires confirmation)."""
        payload = {
            "tenant_id": tenant_id,
            "connector": connector,
            "target_version": target_version,
        }
        try:
            audit_ref = await self.container.confirmation_gate.authorize_and_consume(
                confirmation_token=confirmation_token,
                session_id=self.session_id,
                user_ctx=self.user_ctx,
                action_type="stage_pack",
                payload=payload,
            )
        except (ConfirmationError, PermissionDeniedError) as exc:
            code = getattr(exc, "code", "FORBIDDEN")
            return {"ok": False, "error": code, "message": str(exc)}

        receipt = await self.container.clients.stage_pack(
            tenant_id=tenant_id,
            connector=connector,
            target_version=target_version,
            requested_by=self.user_ctx.user_id,
            idempotency_key=audit_ref,
        )
        return {"ok": True, "audit_ref": audit_ref, "receipt": receipt}

    async def send_compat_brief(
        self,
        tenant_id: str,
        recipient_email: str,
        product: str,
        connector: str,
        summary_points: list[str],
        citations: list[str] | None = None,
        confirmation_token: str | None = None,
    ) -> dict[str, Any]:
        """Email & archive a DLP-sanitized compatibility brief (requires confirmation)."""
        payload = {
            "tenant_id": tenant_id,
            "recipient_email": recipient_email,
            "product": product,
            "connector": connector,
            "summary_points": summary_points,
        }
        try:
            audit_ref = await self.container.confirmation_gate.authorize_and_consume(
                confirmation_token=confirmation_token,
                session_id=self.session_id,
                user_ctx=self.user_ctx,
                action_type="send_compat_brief",
                payload=payload,
            )
        except (ConfirmationError, PermissionDeniedError) as exc:
            code = getattr(exc, "code", "FORBIDDEN")
            return {"ok": False, "error": code, "message": str(exc)}

        safe_points: list[str] = []
        for point in summary_points:
            scan = await enforce_dlp(
                point,
                self.user_ctx,
                self.container.store,
                self.session_id,
                is_client_brief=True,
            )
            safe_points.append(scan.sanitized_text)

        safe_citations: list[str] = []
        for cite in citations or []:
            scan = await enforce_dlp(
                cite,
                self.user_ctx,
                self.container.store,
                self.session_id,
                is_client_brief=True,
            )
            safe_citations.append(scan.sanitized_text)

        brief = await self.container.clients.send_compat_brief(
            tenant_id=tenant_id,
            recipient_email=recipient_email,
            product=product,
            connector=connector,
            summary_points=safe_points,
            citations=safe_citations,
            idempotency_key=audit_ref,
        )
        brief_doc = {**brief, "audit_ref": audit_ref}
        await self.container.artifacts.save_json(f"briefs/{brief['brief_id']}.json", brief_doc)
        return {
            "ok": True,
            "audit_ref": audit_ref,
            "brief_id": brief["brief_id"],
            "brief_url": f"/briefs/{brief['brief_id']}",
            "brief": brief_doc,
        }

    async def create_rfe_ticket(
        self,
        product: str,
        connector: str,
        requested_capability: str,
        owner_handle: str,
        confirmation_token: str | None = None,
    ) -> dict[str, Any]:
        """File a pre-scoped RFE ticket assigned to the CODEOWNERS maintainer (requires confirmation)."""
        payload = {
            "product": product,
            "connector": connector,
            "requested_capability": requested_capability,
            "owner_handle": owner_handle,
        }
        try:
            audit_ref = await self.container.confirmation_gate.authorize_and_consume(
                confirmation_token=confirmation_token,
                session_id=self.session_id,
                user_ctx=self.user_ctx,
                action_type="create_rfe_ticket",
                payload=payload,
            )
        except (ConfirmationError, PermissionDeniedError) as exc:
            code = getattr(exc, "code", "FORBIDDEN")
            return {"ok": False, "error": code, "message": str(exc)}

        ticket = await self.container.clients.create_rfe_ticket(
            product=product,
            connector=connector,
            requested_capability=requested_capability,
            owner_handle=owner_handle,
            requester=self.user_ctx.user_id,
            idempotency_key=audit_ref,
        )
        return {"ok": True, "audit_ref": audit_ref, "ticket": ticket}

    async def find_code_owner(self, connector_or_path: str) -> dict[str, Any]:
        """Resolve the responsible openbao/openbao maintainer handle via CODEOWNERS."""
        return self.container.codeowners.resolve_for_role(connector_or_path, self.user_ctx)

    async def save_field_note(
        self,
        product: str,
        connector: str,
        note_text: str,
        auth_mode: str | None = None,
        capability_key: str = "field_workaround",
    ) -> dict[str, Any]:
        """Queue a spoken field workaround for security_lead sign-off before KB promotion."""
        assert_permission(self.user_ctx, "send_compat_brief")
        scan = await enforce_dlp(
            note_text,
            self.user_ctx,
            self.container.store,
            self.session_id,
        )
        review_id = await self.container.store.enqueue_review_item(
            {
                "item_type": "field_voice_note",
                "payload_json": {
                    "product": product,
                    "connector": connector,
                    "capability_key": capability_key,
                    "auth_mode": auth_mode or "default",
                    "note_text": scan.sanitized_text,
                },
                "submitted_by": self.user_ctx.user_id,
                "source_role": self.user_ctx.role,
                "trust_score": 0.85,
                "status": "pending",
            }
        )
        return {
            "ok": True,
            "review_id": review_id,
            "status": "pending",
            "message": "Field note queued for security_lead review before entering live KB.",
        }

    def as_tool_list(self) -> list[Callable[..., Any]]:
        """Return all 8 core tools + propose_action for ADK Agent registration."""
        return [
            self.capability_lookup,
            self.tenant_pack_check,
            self.search_knowledge,
            self.propose_action,
            self.stage_pack,
            self.send_compat_brief,
            self.create_rfe_ticket,
            self.find_code_owner,
            self.save_field_note,
        ]
