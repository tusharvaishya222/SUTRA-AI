"""The 8 core Sutra ADK tools plus two-phase propose_action helper."""

from __future__ import annotations

import json
import logging
import re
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


def _version_key(version: str) -> tuple[int, ...]:
    """Turn "v3.8" / "3.10" into (3, 8) / (3, 10), so versions compare as numbers."""
    return tuple(int(n) for n in re.findall(r"\d+", version)) or (0,)


def _v(version: Any) -> str:
    text = str(version)
    return text if text.lower().startswith("v") else f"v{text}"


# Hindi function words that do not occur in English prose. Two in one point, or any
# Devanagari, means the model wrote the client email in the call's language.
_HINGLISH_WORD = re.compile(
    r"\b(?:hai|hain|chahiye|liye|aap|aapke|aapka|aapki|nahi|nahin|karna|karein|kar|sakte|"
    r"sakta|sakti|mein|abhi|ka|ki|ko|ke|wala|wale|hoga|jayega|raha|rahe|gaya|bhi|aur|se|"
    r"upar|jo|yeh|ye|woh)\b"
)


def _looks_hinglish(text: str) -> bool:
    if re.search(r"[\u0900-\u097F]", text):
        return True
    return len(_HINGLISH_WORD.findall(text.lower())) >= 2


def _english_brief_points(payload: dict[str, Any]) -> list[str]:
    """Client-brief points in English from the proposal's own facts (no model wording)."""
    product = payload.get("product") or "this product"
    connector = payload.get("connector") or "the connector"
    target = payload.get("stage_target_version")
    if target:
        need = f"The requested {product} capability is supported from {connector} {_v(target)}"
        stage = f"We can stage {connector} {_v(target)} in your staging environment first"
        return [
            f"{need}; your installed version does not include it yet.",
            f"{stage}, so you can validate it before any production change.",
        ]
    return [
        f"We reviewed {product} compatibility with {connector} for your environment.",
        "Our team will follow up with the recommended next steps.",
    ]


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
        # auth mode -> the (product, capability) questions it was looked up for, to spot a
        # mode the model carried over from an earlier question.
        self._auth_mode_asks: dict[str, set[tuple[str, str]]] = {}
        # tenant_id -> connector -> the latest tenant_fit verdict for it.
        self._latest_fit: dict[str, dict[str, dict[str, Any]]] = {}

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
        tenant_id: str | None = None,
    ) -> dict[str, Any]:
        """Look up verified product/connector capability truth and role-safe Jira caveats.

        product: e.g. "PostgreSQL 16", "MySQL 8", "Oracle 19c", "Linux SSH", "Valkey 7",
            "Cassandra 4", "InfluxDB 2".
        capability_key: one of "rotate_password", "reconcile_out_of_sync", "ssh_key_rotate".
        auth_mode: e.g. "scram-sha-256", "md5_tls", "caching_sha2_password", "pdb",
            "ed25519_ca", "ssh_key", "tls_acl", "tls_verify", "bearer_token_v2". Pass it only
            when the caller names a login/auth method in THIS question; otherwise omit it.
            Never carry an auth mode over from an earlier question or another product.
        tenant_id: the tenant the caller named (else the session tenant), e.g. "finbank".
            A verified result then carries `tenant_fit`, the server's verdict on whether
            that tenant's installed pack already supports this: use it, never compare
            versions yourself.
        Paraphrases are normalised server-side against the catalog before lookup.
        """
        # "default" / "unknown" / "" name no auth mode: look up every mode of this capability
        # (13 Dec live run: "default login method" became auth_mode="default" and a supported
        # MySQL 8 rotation came back unverified). A real but uncatalogued mode stays exact, so
        # it is still reported as unverified.
        if auth_mode is not None and auth_mode.strip().lower() in _GENERIC_AUTH_MODES:
            auth_mode = None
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
        ask = (_squash(product), capability_key)
        carried_mode: str | None = None
        earlier = self._auth_mode_asks.get(_squash(auth_mode or ""), set())
        if not rows and auth_mode and earlier and ask not in earlier:
            # 13 Dec mic run: case 1's "scram-sha-256" came back on a later Postgres re-sync
            # question that never named it, and a supported re-sync read as unverified. A mode
            # first asked for another question, that matches nothing here, is dropped; a mode
            # named only for this question stays exact.
            for args in (
                _raw_args(product, capability_key, None, connector),
                _canonical_capability_args(product, capability_key, None, connector),
            ):
                rows = await self.container.store.lookup_capability(
                    **args, connector_version=connector_version, approved_only=True
                )
                if rows:
                    break
            if rows:
                logger.info("auth mode %r was carried over from an earlier question", auth_mode)
                carried_mode, auth_mode = auth_mode, None
        if auth_mode:
            self._auth_mode_asks.setdefault(_squash(auth_mode), set()).add(ask)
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
        result: dict[str, Any] = {
            "status": "verified",
            "supported_versions": supported_versions,
            "latest_supported_version": supported_versions[-1] if supported_versions else None,
            "capabilities": projected_caps,
            "caveats": projected_cavs,
            "repo_scan": projected_scan,
        }
        if carried_mode:
            result["auth_mode_ignored"] = (
                f"{carried_mode} came from an earlier question and has no entry here; "
                "looked up without it."
            )
        if tenant_id:
            fit = await self._tenant_fit(
                tenant_id,
                [c for c in projected_caps if c["status"] == "supported"],
                projected_cavs,
            )
            if fit is not None:
                result["tenant_fit"] = fit
        return result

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

    async def _get_tenant(self, tenant_id: str) -> dict[str, Any] | None:
        """The tenant from the tenant service, or the seeded cache if the service is down."""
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
        return tenant

    async def _tenant_fit(
        self,
        tenant_id: str,
        supported_caps: list[dict[str, Any]],
        caveats: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any] | None:
        """Does the tenant's installed pack already cover a verified capability?

        Decided here, not by the model: on the 13 Dec mic run Gemini read "supported from
        v3.8" next to "FinBank is on v3.8" as "v3.8 ya upar chahiye" and offered an upgrade.
        """
        if not supported_caps:
            return None
        tenant = await self._get_tenant(tenant_id)
        if tenant is None:
            return None
        packs = tenant.get("installed_packs", {})
        connector = _resolve_connector(str(supported_caps[0]["connector"]), packs)
        installed = packs.get(connector)
        versions = sorted({str(c["connector_version"]) for c in supported_caps}, key=_version_key)
        required = versions[0]
        name = tenant.get("name") or tenant_id
        fit: dict[str, Any] = {
            "tenant_id": tenant.get("tenant_id", tenant_id),
            "tenant_name": name,
            "connector": connector,
            "installed_version": installed,
            "required_version": required,
        }
        if installed is None:
            fit["already_supported"] = False
            fit["upgrade_needed"] = False
            fit["verdict"] = f"{name} does not have {connector} installed."
            self._latest_fit.setdefault(str(fit["tenant_id"]), {})[connector] = fit
            return fit
        ok = _version_key(str(installed)) >= _version_key(required)
        fit["already_supported"] = ok
        fit["upgrade_needed"] = not ok
        fit["verdict"] = (
            f"{name} is on {connector} {_v(installed)}, which already supports this "
            f"(supported from {_v(required)}). No upgrade is needed; do not offer one."
            if ok
            else f"{name} is on {connector} {_v(installed)}; this needs {_v(required)}, "
            "so an upgrade is needed."
        )
        self._latest_fit.setdefault(str(fit["tenant_id"]), {})[connector] = fit
        if not ok:
            # 13 Dec mic run: asked for a "jugaad", Gemini said it could not verify, though
            # PAM-4655's workaround was in the result. Put it in the verdict it follows.
            workarounds = [
                {
                    "ticket": stand_in_ticket_citation(str(cav["ticket_id"])),
                    "summary": cav.get("summary_public", ""),
                }
                for cav in caveats or []
                if cav.get("status") == "workaround_available"
                and str(cav.get("connector", "")).lower() == connector.lower()
                and _v(installed) in {_v(a) for a in cav.get("affected_versions") or []}
            ]
            if workarounds:
                fit["workarounds_on_installed"] = workarounds
                fit["verdict"] += " Workaround on the installed version: " + "; ".join(
                    f"{w['summary']} ({w['ticket']})" for w in workarounds
                )
        return fit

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
        tenant = await self._get_tenant(tenant_id)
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
          summary_points (list of short client-safe sentences in English: the brief is
          an email to the client, even on a Hinglish call), optional
          stage_target_version (also stage that version in one confirmed action),
          optional citations_for_brief (release/Jira citations from capability_lookup).
        - stage_pack: tenant_id, connector, target_version.
        - create_rfe_ticket: product, connector, requested_capability, owner_handle.
        Read readback_text aloud, then wait for the user's answer.
        """
        refused = self._already_supported(action_type, tenant_id, payload)
        if refused is not None:
            return refused
        if action_type == "send_compat_brief" and isinstance(payload, dict):
            points = payload.get("summary_points") or []
            if any(isinstance(p, str) and _looks_hinglish(p) for p in points):
                # The engineer edits and emails this text; the call's Hinglish stays spoken.
                logger.info("client brief points were not English; using English points")
                payload = {**payload, "summary_points": _english_brief_points(payload)}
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

    def _already_supported(
        self, action_type: str, tenant_id: str, payload: Any
    ) -> dict[str, Any] | None:
        """Refuse an upgrade offer the server's latest verdict says is not needed.

        13 Dec mic run: Gemini said FinBank's re-sync already works on v3.8, then proposed a
        brief saying it "requires v3.9". An upgrade proposal (a client brief or a pack stage)
        for a tenant and connector whose latest `tenant_fit` is already_supported is refused.
        """
        if action_type not in ("send_compat_brief", "stage_pack") or not isinstance(payload, dict):
            return None
        fits = self._latest_fit.get(str(payload.get("tenant_id") or tenant_id), {})
        if not fits or not payload.get("connector"):
            return None
        connector = _resolve_connector(str(payload["connector"]), fits)
        fit = fits.get(connector)
        if fit is None or not fit.get("already_supported"):
            return None
        logger.info(
            "refused an upgrade proposal for %s %s: already supported", tenant_id, connector
        )
        return {
            "ok": False,
            "error": "ALREADY_SUPPORTED",
            "message": f"{fit['verdict']} Tell the caller it already works on their installed "
            "version; offer no upgrade, staging or brief.",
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
