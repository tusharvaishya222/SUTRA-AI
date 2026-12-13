"""The 8 core Sutra ADK tools plus two-phase propose_action helper."""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any, Literal

import httpx

from app.agent.repo_scanner import project_repo_scan, scan_repository_async
from app.core.acl import (
    PermissionDeniedError,
    assert_permission,
    project_capability_record,
    project_jira_caveat,
)
from app.core.auth import UserContext
from app.core.confirmation import ConfirmationError, brief_preview, normalize_citations
from app.core.dlp import enforce_dlp
from app.core.entities import extract_entities_deterministic

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from app.core.container import SutraContainer


def _raw_args(
    product: str, capability_key: str, auth_mode: str | None, connector: str | None
) -> dict[str, Any]:
    return {
        "product": product,
        "capability_key": capability_key,
        "auth_mode": auth_mode,
        "connector": connector,
    }


# Metadata that can carry repository paths; never returned to non-developer roles.
_DEV_ONLY_METADATA_KEYS = frozenset({"file", "path", "line", "symbol", "code_provenance", "dev_only"})

_KEY_HINTS: dict[str, tuple[str, ...]] = {
    "rotate_password": ("password", "passwd", "credential"),
    "reconcile_out_of_sync": ("reconcil", "sync"),
    "ssh_key_rotate": ("ssh",),
}


def _squash(value: str) -> str:
    return "".join(ch for ch in value.lower() if ch.isalnum())


# Jira caveats come from the synthetic stand-in fixtures, never a real Jira; every caveat used as
# evidence says so, so a caller never mistakes it for a real ticket.
STAND_IN_TICKET_SOURCE = "stand-in Jira ticket (mock data)"


def stand_in_ticket_citation(ticket_id: str) -> str:
    """Cite a Jira ticket from the fixtures. Every ticket there is a stand-in, so say so."""
    return f"Jira {ticket_id} (mock)"

_GENERIC_AUTH_MODES = frozenset({"", "default", "unknown"})


def _relevant_caveats(
    caveats: list[dict[str, Any]], capability_key: str, auth_mode: str | None
) -> list[dict[str, Any]]:
    """Caveats that are about this exact ask, not just the same product.

    A caveat counts only when its public summary names the asked auth mode, or, when no
    specific auth mode was asked, the asked capability. So "PostgreSQL 16 reconcile with
    tls_verify" picks PAM-4890 (reconciliation with TLS verify-full) but not PAM-4821 (SCRAM).
    """
    mode = _squash(auth_mode or "")
    hints = _KEY_HINTS.get(capability_key, ())
    picked: list[dict[str, Any]] = []
    for cav in caveats:
        summary = _squash(str(cav.get("summary_public") or ""))
        if mode and (auth_mode or "").lower() not in _GENERIC_AUTH_MODES:
            hit = mode in summary
            if hit and hints:
                hit = any(h in summary for h in hints)
        else:
            hit = bool(hints) and any(h in summary for h in hints)
        if hit:
            picked.append(cav)
    return picked


def _caveat_evidence(caveats: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "ticket_id": cav["ticket_id"],
            "summary_public": cav["summary_public"],
            "fixed_in_version": cav.get("fixed_in_version"),
            "source": STAND_IN_TICKET_SOURCE,
        }
        for cav in caveats
    ]


def _canonical_capability_args(
    product: str, capability_key: str, auth_mode: str | None, connector: str | None
) -> dict[str, Any]:
    """Map a model's paraphrase ("Postgres 16", "password_rotation", "SCRAM-SHA-256") onto the
    capability catalog with the same deterministic extractor the text engine uses.

    The extractor fills defaults for words it does not know, so a canonical field is only
    taken when the model's own wording names it; anything else (e.g. a newly learned
    "ca_bundle_workaround") is kept exactly, so an unverified combination stays unverified.
    """
    raw = _raw_args(product, capability_key, auth_mode, connector)
    found = extract_entities_deterministic(
        " ".join(x.replace("_", " ") for x in (product, capability_key, auth_mode or "") if x)
    )
    if found.get("unverified") or found.get("product") in (None, "Unverified Target"):
        return raw
    key = found.get("capability_key")
    key_lower = capability_key.lower()
    if not key or not any(h in key_lower for h in _KEY_HINTS.get(key, ())):
        key = capability_key
    mode = found.get("auth_mode")
    if not auth_mode or not mode or _squash(mode) != _squash(auth_mode):
        mode = auth_mode
    return {
        "product": found["product"],
        "capability_key": key,
        "auth_mode": mode,
        "connector": found.get("connector") if connector else None,
    }


def _resolve_connector(connector: str, installed_packs: dict[str, Any]) -> str:
    """Accept the pack name in any case, or a product name ("PostgreSQL 16" -> "pg-connector"),
    so the model does not need a second tool call to correct itself."""
    if connector in installed_packs:
        return connector
    by_lower = {name.lower(): name for name in installed_packs}
    if connector.strip().lower() in by_lower:
        return by_lower[connector.strip().lower()]
    found = extract_entities_deterministic(connector)
    if found.get("connector") and (
        not found.get("unverified") or found["connector"] in installed_packs
    ):
        # "PostgreSQL 12" still names pg-connector, even though PG 12 itself is unverified.
        return str(found["connector"])
    return connector


class SutraToolkit:
    """Role-bound and session-bound toolset exposed to the Sutra Decision Agent."""

    def __init__(
        self,
        *,
        container: SutraContainer,
        user_ctx: UserContext,
        session_id: str,
        event_sink: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
        before_execute: Callable[[str], Awaitable[None]] | None = None,
    ) -> None:
        self.container = container
        self.user_ctx = user_ctx
        self.session_id = session_id
        # Live voice sessions use these to mirror proposals/results/proof to the UI and to
        # let a just-spoken confirmation land before an execute call is authorised.
        self._event_sink = event_sink
        self._before_execute = before_execute

    async def _emit(self, event: dict[str, Any]) -> None:
        if self._event_sink is not None:
            await self._event_sink(event)

    async def capability_lookup(
        self,
        product: str,
        capability_key: str,
        auth_mode: str | None = None,
        connector: str | None = None,
        connector_version: str | None = None,
        query: str | None = None,
    ) -> dict[str, Any]:
        """Look up verified product/connector capability truth and role-safe Jira caveats.

        product: e.g. "PostgreSQL 16", "MySQL 8", "Oracle 19c", "Linux SSH", "Valkey 7",
            "Cassandra 4", "InfluxDB 2".
        capability_key: one of "rotate_password", "reconcile_out_of_sync", "ssh_key_rotate".
        auth_mode: e.g. "scram-sha-256", "md5_tls", "caching_sha2_password", "pdb",
            "ed25519_ca", "ssh_key", "tls_acl", "tls_verify", "bearer_token_v2", "default".
        Paraphrases are normalised server-side against the catalog before lookup.
        """
        # Exact args first (keeps newly learned / uncatalogued keys exact); fall back to the
        # catalog-normalised form only when the model's wording matched nothing.
        raw = _raw_args(product, capability_key, auth_mode, connector)
        rows = await self.container.store.lookup_capability(
            **raw, connector_version=connector_version, approved_only=True
        )
        if not rows:
            canon = _canonical_capability_args(product, capability_key, auth_mode, connector)
            if canon != raw:
                rows = await self.container.store.lookup_capability(
                    **canon, connector_version=connector_version, approved_only=True
                )
        projected_caps = [project_capability_record(r, self.user_ctx) for r in rows]

        raw_caveats = await self.container.store.list_jira_caveats(
            product=product, connector=connector
        )
        projected_cavs = [
            p for p in (project_jira_caveat(c, self.user_ctx) for c in raw_caveats) if p is not None
        ]

        # When the graph already answered, scan only on the structured fields so the result is
        # cached across turns; the caller's free text only widens the search for unknown asks.
        scan_parts = (product, capability_key, auth_mode or "")
        if not projected_caps:
            scan_parts = (*scan_parts, query or "")
        scan_query = " ".join(x for x in scan_parts if x)
        raw_scan = await scan_repository_async(
            self.container.repo_sync.local_path,
            self.container.repo_sync.repo_slug,
            query=scan_query,
            product=product,
            capability=capability_key,
            auth_mode=auth_mode,
        )
        projected_scan = project_repo_scan(raw_scan, self.user_ctx)

        if not projected_caps:
            # A stand-in ticket about this exact ask is a known caveat worth saying, but it is
            # not proof of support: the answer stays unverified and the RFE is still offered.
            known = _caveat_evidence(
                _relevant_caveats(projected_cavs, capability_key, auth_mode)
            )
            caveat_note = (
                " A stand-in Jira ticket (mock data) records a known caveat for this ask: mention "
                "it as a known caveat with its ticket ID and say the ticket is mock data. It does "
                "not confirm support."
                if known
                else ""
            )
            caveat_citations = [stand_in_ticket_citation(k["ticket_id"]) for k in known]
            if raw_scan["evidence_found"]:
                # Keyword mentions are a lead, not a verdict: support stays unconfirmed and the
                # caller is still offered an RFE to the code owner.
                dev_prov = (
                    [m["file_line"] for m in raw_scan.get("code_matches", [])[:3]]
                    if self.user_ctx.can_view_code_provenance
                    else []
                )
                await self._emit(
                    {
                        "type": "proof.citation",
                        "citations": [*caveat_citations, *projected_scan["citations"]][:3],
                        "provenance_dev": dev_prov,
                        "role_safe": True,
                    }
                )
                return {
                    "status": "repo_matched",
                    "confirmed": False,
                    "message": (
                        f"The capability graph has no entry for this. The synced repository "
                        f"({projected_scan['repo_slug']}) mentions these terms, but mentions do not "
                        "confirm support. Say support could not be verified, never that it is "
                        "supported or unsupported, and offer to file an RFE with the code owner."
                        + caveat_note
                    ),
                    "repo_scan": projected_scan,
                    "capabilities": [],
                    "caveats": projected_cavs,
                    "known_caveats": known,
                }
            if known:
                await self._emit(
                    {
                        "type": "proof.citation",
                        "citations": caveat_citations[:3],
                        "provenance_dev": [],
                        "role_safe": True,
                    }
                )
            return {
                "status": "unverified",
                "message": (
                    f"No matching evidence was found in the capability graph or synced repository "
                    f"({projected_scan['repo_slug']}, {projected_scan['files_scanned']} files scanned). "
                    "Compatibility is unknown; support could not be verified." + caveat_note
                ),
                "repo_scan": projected_scan,
                "capabilities": [],
                "caveats": projected_cavs,
                "known_caveats": known,
            }

        supported_versions = [
            c["connector_version"] for c in projected_caps if c["status"] == "supported"
        ]
        citations = [c["release_citation"] for c in projected_caps if c["status"] == "supported"]
        citations += [stand_in_ticket_citation(cav["ticket_id"]) for cav in projected_cavs]
        provenance = [
            c["code_provenance"]["file_line"]
            for c in projected_caps
            if c["status"] == "supported" and c.get("code_provenance", {}).get("file_line")
        ]
        await self._emit(
            {
                "type": "proof.citation",
                "citations": list(dict.fromkeys(citations))[:3],
                "provenance_dev": list(dict.fromkeys(provenance))
                if self.user_ctx.can_view_code_provenance
                else [],
                "role_safe": True,
            }
        )
        return {
            "status": "verified",
            "supported_versions": supported_versions,
            "latest_supported_version": supported_versions[-1] if supported_versions else None,
            "capabilities": projected_caps,
            "caveats": projected_cavs,
            "repo_scan": projected_scan,
        }

    async def scan_repo(
        self,
        query: str,
        product: str | None = None,
        capability_key: str | None = None,
        auth_mode: str | None = None,
    ) -> dict[str, Any]:
        """Scan the currently synced repository source code and docs for live evidence.

        Use this whenever checking features, protocols, or configuration flags directly in the
        synced repository. Returns role-safe scan counts and citations (plus file:line provenance
        for developer roles only).
        """
        raw_scan = await scan_repository_async(
            self.container.repo_sync.local_path,
            self.container.repo_sync.repo_slug,
            query=query,
            product=product,
            capability=capability_key,
            auth_mode=auth_mode,
        )
        projected = project_repo_scan(raw_scan, self.user_ctx)
        if raw_scan["evidence_found"]:
            dev_prov = (
                [m["file_line"] for m in raw_scan.get("code_matches", [])[:3]]
                if self.user_ctx.can_view_code_provenance
                else []
            )
            await self._emit(
                {
                    "type": "proof.citation",
                    "citations": projected["citations"],
                    "provenance_dev": dev_prov,
                    "role_safe": True,
                }
            )
        return projected

    async def tenant_pack_check(
        self,
        tenant_id: str,
        connector: str,
    ) -> dict[str, Any]:
        """Check a client tenant's live PAM version and installed connector pack version.

        tenant_id: e.g. "finbank", "acmebank", "metrotel", "induspay".
        connector: the connector pack, e.g. "pg-connector", "mysql-connector"; a product name
            such as "PostgreSQL 16" is also accepted and mapped to its connector.
        """
        tenant: dict[str, Any] | None = None
        try:
            tenant = await self.container.clients.get_tenant(tenant_id)
        except httpx.HTTPError as exc:
            # Fall back to the seeded cache, but say so: a silent fallback hid an unreachable
            # mock-services URL until an execute call failed in the M2 rehearsal.
            logger.warning("tenant service unreachable (%s); using cached tenant data", exc)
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
        connector = _resolve_connector(connector, installed_packs)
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
        can_see_code = self.user_ctx.can_view_code_provenance
        # Over-fetch so dropping dev-only source documents still leaves top_k hits.
        hits = await self.container.vectors.search(query, top_k=top_k if can_see_code else top_k * 3)
        safe_hits: list[dict[str, Any]] = []
        for hit in hits:
            metadata = dict(hit.get("metadata") or {})
            if not can_see_code and (
                metadata.get("dev_only") or metadata.get("type") == "repo_source"
            ):
                # Raw source excerpts are developer-only; DLP alone misses plain code.
                continue
            scan = await enforce_dlp(
                hit["text"],
                self.user_ctx,
                self.container.store,
                self.session_id,
            )
            if not can_see_code:
                metadata = {
                    k: v for k, v in metadata.items() if k not in _DEV_ONLY_METADATA_KEYS
                }
            safe_hits.append(
                {
                    "doc_id": hit["doc_id"],
                    "score": hit["score"],
                    "text": scan.sanitized_text,
                    "metadata": metadata,
                }
            )
            if len(safe_hits) >= top_k:
                break
        return {"hits": safe_hits}

    async def propose_action(
        self,
        action_type: Literal["stage_pack", "send_compat_brief", "create_rfe_ticket"],
        tenant_id: str,
        payload: dict[str, Any],
        readback_text: str,
    ) -> dict[str, Any]:
        """Create a 90s PendingAction proposal requiring explicit spoken confirmation.

        payload shapes:
        - send_compat_brief: tenant_id, recipient_email, product, connector,
          summary_points (list of short client-safe sentences), optional
          stage_target_version (also stage that version in one confirmed action),
          optional citations_for_brief (release/Jira citations from capability_lookup).
        - stage_pack: tenant_id, connector, target_version.
        - create_rfe_ticket: product, connector, requested_capability, owner_handle.
        Read readback_text aloud, then wait for the user's answer.
        """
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
        except ConfirmationError as exc:
            return {"ok": False, "error": exc.code, "message": str(exc)}
        await self._emit(
            {
                "type": "action.proposal",
                "action_id": proposal["action_id"],
                "action_type": proposal["action_type"],
                "readback_text": proposal["readback_text"],
                "expires_at": proposal["expires_at"],
                "preview": brief_preview(proposal["action_type"], proposal["payload_json"]),
            }
        )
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
        stage_target_version: str | None = None,
    ) -> dict[str, Any]:
        """Email & archive a DLP-sanitized compatibility brief (requires confirmation).

        If stage_target_version is set, the same single confirmation also stages that
        connector version on the tenant's staging environment. It is part of the
        confirmed payload hash, so one spoken 'Haan' maps to exactly one audited action.
        """
        payload: dict[str, Any] = {
            "tenant_id": tenant_id,
            "recipient_email": recipient_email,
            "product": product,
            "connector": connector,
            "summary_points": summary_points,
        }
        if stage_target_version:
            payload["stage_target_version"] = stage_target_version
        if citations is not None:
            # Part of the confirmed proposal: the sources are hashed with the rest.
            payload["citations_for_brief"] = normalize_citations(citations)
        try:
            if stage_target_version:
                assert_permission(self.user_ctx, "stage_pack")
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

        staged_receipt: dict[str, Any] | None = None
        if stage_target_version:
            staged_receipt = await self.container.clients.stage_pack(
                tenant_id=tenant_id,
                connector=connector,
                target_version=stage_target_version,
                requested_by=self.user_ctx.user_id,
                idempotency_key=f"{audit_ref}-stage",
            )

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
        for cite in normalize_citations(citations):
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
        result: dict[str, Any] = {
            "ok": True,
            "audit_ref": audit_ref,
            "brief_id": brief["brief_id"],
            "brief_url": f"/briefs/?id={brief['brief_id']}",
            "brief": brief_doc,
        }
        if staged_receipt is not None:
            result["staged_receipt"] = staged_receipt
        return result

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
        return {
            "ok": True,
            "audit_ref": audit_ref,
            "ticket": ticket,
            # The RFE lands in the mock Jira service, so the spoken ID must say so.
            "ticket_label": f"{ticket.get('ticket_id', 'RFE')} (mock)",
        }

    async def execute_confirmed_action(self, action_id: str) -> dict[str, Any]:
        """Execute a previously proposed action, only after the user confirmed it aloud.

        Pass the action_id returned by propose_action. The server replays the exact payload
        that was read back; it fails with CONFIRMATION_REQUIRED unless the user's own
        'Haan' / 'हाँ' / 'yes' was recorded by the server for this action.
        """
        if self._before_execute is not None:
            await self._before_execute(action_id)
        record = await self.container.store.get_pending_action(action_id)
        if record is None or record.get("session_id") != self.session_id:
            return {"ok": False, "error": "CONFIRMATION_REQUIRED", "message": "Unknown action_id"}
        payload = record["payload_json"]
        if isinstance(payload, str):
            payload = json.loads(payload)
        action_type = record["action_type"]
        if action_type == "send_compat_brief":
            result = await self.send_compat_brief(
                tenant_id=payload["tenant_id"],
                recipient_email=payload["recipient_email"],
                product=payload["product"],
                connector=payload["connector"],
                summary_points=payload["summary_points"],
                citations=payload.get("citations_for_brief"),
                confirmation_token=action_id,
                stage_target_version=payload.get("stage_target_version"),
            )
        elif action_type == "stage_pack":
            result = await self.stage_pack(
                tenant_id=payload["tenant_id"],
                connector=payload["connector"],
                target_version=payload["target_version"],
                confirmation_token=action_id,
            )
        else:
            result = await self.create_rfe_ticket(
                product=payload["product"],
                connector=payload["connector"],
                requested_capability=payload["requested_capability"],
                owner_handle=payload["owner_handle"],
                confirmation_token=action_id,
            )
        if result.get("ok"):
            await self._emit({"type": "action.result", **result})
        return result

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
        """Tools exposed to the Gemini agent.

        The three mutating tools (stage_pack, send_compat_brief, create_rfe_ticket) are
        reached only through propose_action -> spoken confirmation -> execute_confirmed_action,
        so the model never re-types a payload and cannot skip the read-back gate.
        """
        return [
            self.capability_lookup,
            self.tenant_pack_check,
            self.search_knowledge,
            self.scan_repo,
            self.propose_action,
            self.execute_confirmed_action,
            self.find_code_owner,
            self.save_field_note,
        ]
