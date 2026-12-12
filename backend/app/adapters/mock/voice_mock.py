"""MockLiveVoiceProvider bridging WebSocket turns to Sutra's 8 ADK tools & security core."""

from __future__ import annotations

import time
import uuid
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from app.agent.tools import SutraToolkit, stand_in_ticket_citation
from app.core.audio import synthesize_pcm16_speech_cadence
from app.core.auth import UserContext
from app.core.confirmation import (
    ConfirmationError,
    brief_preview,
    classify_confirmation_utterance,
    is_new_request,
)
from app.core.dlp import enforce_dlp
from app.core.entities import TENANT_ALIASES, detect_language
from app.core.telemetry import estimate_turn_cost_inr
from app.ports.voice import VoiceTurnOutput

if TYPE_CHECKING:
    from app.core.container import SutraContainer


def _format_readback(kind: str, language: str, **values: Any) -> str:
    if kind == "rfe":
        product = values.get("product", "")
        owner = values.get("owner", "")
        if language == "hi":
            return f"{product} के लिए {owner} को RFE file करूँ?"
        if language == "en":
            return f"File an RFE for {product} with {owner}?"
        return f"{product} ke liye {owner} ko RFE file karun?"
    tenant = values.get("tenant", "")
    connector = values.get("connector", "")
    target = values.get("target", "")
    if language == "hi":
        return f"{tenant}-Staging पर {connector} {target} stage करके brief भेज दूँ?"
    if language == "en":
        return f"Stage {connector} {target} on {tenant}-Staging and email the brief?"
    return f"{tenant}-Staging par {connector} {target} stage karke brief bhej dun?"


def _compare_versions(a: str | None, b: str | None) -> int:
    def _nums(v: str | None) -> tuple[int, ...]:
        if not v:
            return (0,)
        cleaned = v.lstrip("vV")
        return tuple(int(p) for p in cleaned.split(".") if p.isdigit()) or (0,)

    na, nb = _nums(a), _nums(b)
    return (na > nb) - (na < nb)


class MockLiveVoiceProvider:
    """Zero-cost bidirectional voice turn engine backed by real SutraToolkit & ConfirmationGate."""

    def __init__(self, container: SutraContainer) -> None:
        self.container = container
        self._active_proposal_by_session: dict[str, dict[str, Any]] = {}
        self._held_citations: dict[str, list[str]] = {}

    async def _execute_confirmed_proposal(
        self,
        *,
        session_id: str,
        user_ctx: UserContext,
        proposal_ctx: dict[str, Any],
    ) -> dict[str, Any]:
        toolkit = SutraToolkit(container=self.container, user_ctx=user_ctx, session_id=session_id)
        action_type = proposal_ctx["action_type"]
        action_id = proposal_ctx["action_id"]
        payload = proposal_ctx["payload"]

        if action_type == "send_compat_brief":
            res = await toolkit.send_compat_brief(
                tenant_id=payload["tenant_id"],
                recipient_email=payload["recipient_email"],
                product=payload["product"],
                connector=payload["connector"],
                summary_points=payload["summary_points"],
                citations=payload.get("citations_for_brief"),
                confirmation_token=action_id,
                stage_target_version=payload.get("stage_target_version"),
            )
            return res

        if action_type == "stage_pack":
            return await toolkit.stage_pack(
                tenant_id=payload["tenant_id"],
                connector=payload["connector"],
                target_version=payload["target_version"],
                confirmation_token=action_id,
            )

        return await toolkit.create_rfe_ticket(
            product=payload["product"],
            connector=payload["connector"],
            requested_capability=payload["requested_capability"],
            owner_handle=payload["owner_handle"],
            confirmation_token=action_id,
        )

    async def process_utterance(
        self,
        *,
        session_id: str,
        user_ctx: UserContext,
        tenant_id: str,
        text: str,
        confidence: float = 0.95,
        language_hint: str = "hi-Latn",
    ) -> VoiceTurnOutput:
        t0 = time.perf_counter()
        turn_id = f"turn-{uuid.uuid4().hex[:8]}"
        toolkit = SutraToolkit(container=self.container, user_ctx=user_ctx, session_id=session_id)
        tool_calls = 0
        utter_lang = detect_language(text)

        # Branch 0: a client brief is on hold while the engineer edits it on screen.
        gate = self.container.confirmation_gate
        held_id = gate.held_brief_id(session_id)
        if held_id is not None:
            intent = classify_confirmation_utterance(text, confidence=confidence)
            if intent in ("CONFIRM", "CANCEL"):
                action_result: dict[str, Any] | None = None
                if intent == "CANCEL":
                    await gate.discard_brief_edit(
                        action_id=held_id, session_id=session_id, user_ctx=user_ctx
                    )
                    self._held_citations.pop(held_id, None)
                    reply = await self.container.llm.generate_grounded_reply(
                        user_text=text,
                        language=utter_lang,
                        facts={"outcome": "action_cancelled", "action_id": held_id},
                    )
                    action_result = {"ok": False, "status": "cancelled", "action_id": held_id}
                else:
                    reply = await self.container.llm.generate_grounded_reply(
                        user_text=text,
                        language=utter_lang,
                        facts={"outcome": "brief_on_hold", "action_id": held_id},
                    )
                scan = await enforce_dlp(reply, user_ctx, self.container.store, session_id)
                return VoiceTurnOutput(
                    turn_id=turn_id,
                    transcript_user=text,
                    transcript_agent=scan.sanitized_text,
                    language=utter_lang,
                    action_result=action_result,
                    pcm_audio_24k=synthesize_pcm16_speech_cadence(duration_ms=240),
                    tool_latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    estimated_cost_inr=estimate_turn_cost_inr(12.0, 0),
                    resolved_onsite=False,
                )

        # Branch 1: Check active pending confirmation proposal
        active_prop = self._active_proposal_by_session.get(session_id)
        if active_prop is not None:
            intent = classify_confirmation_utterance(text, confidence=confidence)
            if intent == "AMBIGUOUS" and is_new_request(text):
                # A new question drops the pending card and gets answered.
                await self.container.confirmation_gate.supersede_on_barge_in(
                    session_id=session_id, user_ctx=user_ctx
                )
                self._active_proposal_by_session.pop(session_id, None)
                out = await self.process_utterance(
                    session_id=session_id,
                    user_ctx=user_ctx,
                    tenant_id=tenant_id,
                    text=text,
                    confidence=confidence,
                    language_hint=language_hint,
                )
                if out.action_result is None:
                    out = replace(
                        out,
                        action_result={
                            "ok": False,
                            "status": "superseded",
                            "action_id": active_prop["action_id"],
                        },
                    )
                return out
            if intent in ("CONFIRM", "CANCEL") or not is_new_request(text):
                try:
                    decision = await self.container.confirmation_gate.handle_spoken_confirmation(
                        action_id=active_prop["action_id"],
                        session_id=session_id,
                        user_ctx=user_ctx,
                        transcript=text,
                        confidence=confidence,
                    )
                except ConfirmationError as exc:
                    self._active_proposal_by_session.pop(session_id, None)
                    reply = await self.container.llm.generate_grounded_reply(
                        user_text=text,
                        language=utter_lang,
                        facts={"outcome": "confirm_failed", "error": exc.code},
                    )
                    scan = await enforce_dlp(reply, user_ctx, self.container.store, session_id)
                    return VoiceTurnOutput(
                        turn_id=turn_id,
                        transcript_user=text,
                        transcript_agent=scan.sanitized_text,
                        language=utter_lang,
                        action_result={"ok": False, "error": exc.code},
                        pcm_audio_24k=synthesize_pcm16_speech_cadence(duration_ms=240),
                        tool_latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                        estimated_cost_inr=estimate_turn_cost_inr(12.0, 1),
                        resolved_onsite=False,
                    )

                if decision["status"] == "confirmed":
                    action_res = await self._execute_confirmed_proposal(
                        session_id=session_id,
                        user_ctx=user_ctx,
                        proposal_ctx=active_prop,
                    )
                    self._active_proposal_by_session.pop(session_id, None)
                    target_ver = active_prop.get("payload", {}).get("stage_target_version")
                    reply = await self.container.llm.generate_grounded_reply(
                        user_text=text,
                        language=utter_lang,
                        facts={
                            "outcome": "action_executed",
                            "action_type": active_prop["action_type"],
                            "target_version": target_ver,
                            "action_result": action_res,
                        },
                    )
                    scan = await enforce_dlp(reply, user_ctx, self.container.store, session_id)
                    return VoiceTurnOutput(
                        turn_id=turn_id,
                        transcript_user=text,
                        transcript_agent=scan.sanitized_text,
                        language=utter_lang,
                        action_result=action_res,
                        pcm_audio_24k=synthesize_pcm16_speech_cadence(duration_ms=320),
                        tool_latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                        estimated_cost_inr=estimate_turn_cost_inr(18.0, 2),
                        resolved_onsite=True,
                    )

                if decision["status"] == "cancelled":
                    self._active_proposal_by_session.pop(session_id, None)
                    reply = await self.container.llm.generate_grounded_reply(
                        user_text=text,
                        language=utter_lang,
                        facts={
                            "outcome": "action_cancelled",
                            "action_type": active_prop["action_type"],
                        },
                    )
                    scan = await enforce_dlp(reply, user_ctx, self.container.store, session_id)
                    return VoiceTurnOutput(
                        turn_id=turn_id,
                        transcript_user=text,
                        transcript_agent=scan.sanitized_text,
                        language=utter_lang,
                        action_result={"ok": False, "status": "cancelled"},
                        pcm_audio_24k=synthesize_pcm16_speech_cadence(duration_ms=260),
                        tool_latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                        estimated_cost_inr=estimate_turn_cost_inr(10.0, 1),
                        resolved_onsite=True,
                    )

                reply = await self.container.llm.generate_grounded_reply(
                    user_text=text,
                    language=utter_lang,
                    facts={
                        "outcome": "reprompt",
                        "action_type": active_prop["action_type"],
                    },
                )
                scan = await enforce_dlp(reply, user_ctx, self.container.store, session_id)
                return VoiceTurnOutput(
                    turn_id=turn_id,
                    transcript_user=text,
                    transcript_agent=scan.sanitized_text,
                    language=utter_lang,
                    proposal=active_prop["proposal_view"],
                    pcm_audio_24k=synthesize_pcm16_speech_cadence(duration_ms=240),
                    tool_latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    estimated_cost_inr=estimate_turn_cost_inr(10.0, 0),
                    resolved_onsite=False,
                )

            # New substantive query while proposal pending -> supersede previous proposal
            await self.container.confirmation_gate.supersede_on_barge_in(
                session_id=session_id, user_ctx=user_ctx
            )
            self._active_proposal_by_session.pop(session_id, None)

        # Branch 2: Spoken field note (2-way learn)
        low_text = text.lower()
        if "field note" in low_text or "note save" in low_text or low_text.startswith("workaround:"):
            entities = await self.container.llm.extract_entities(text)
            note_lang = entities.get("language") or utter_lang
            note_res = await toolkit.save_field_note(
                product=entities["product"],
                connector=entities["connector"],
                auth_mode=entities.get("auth_mode"),
                note_text=text,
            )
            reply = await self.container.llm.generate_grounded_reply(
                user_text=text,
                language=note_lang,
                facts={
                    "outcome": "field_note_saved",
                    "review_id": note_res["review_id"],
                    "product": entities["product"],
                    "connector": entities["connector"],
                },
            )
            scan = await enforce_dlp(reply, user_ctx, self.container.store, session_id)
            return VoiceTurnOutput(
                turn_id=turn_id,
                transcript_user=text,
                transcript_agent=scan.sanitized_text,
                language=note_lang,
                action_result=note_res,
                pcm_audio_24k=synthesize_pcm16_speech_cadence(duration_ms=300),
                tool_latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                estimated_cost_inr=estimate_turn_cost_inr(25.0, 1),
                resolved_onsite=True,
            )

        # Branch 3: Compatibility & Live Repository Lookup
        entities = await self.container.llm.extract_entities(text)
        lang = entities.get("language") or utter_lang
        ambiguous = entities.get("ambiguous_products") or []
        if len(ambiguous) > 1:
            reply = await self.container.llm.generate_grounded_reply(
                user_text=text,
                language=lang,
                facts={"outcome": "ambiguous_product", "products": ambiguous},
            )
            scan = await enforce_dlp(reply, user_ctx, self.container.store, session_id)
            return VoiceTurnOutput(
                turn_id=turn_id,
                transcript_user=text,
                transcript_agent=scan.sanitized_text,
                language=lang,
                pcm_audio_24k=synthesize_pcm16_speech_cadence(duration_ms=300),
                tool_latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                estimated_cost_inr=estimate_turn_cost_inr(10.0, 0),
                resolved_onsite=False,
            )
        active_tenant_id = tenant_id
        for tid, aliases in TENANT_ALIASES.items():
            if any(alias in low_text for alias in aliases):
                active_tenant_id = tid
                break

        cap_res = await toolkit.capability_lookup(
            product=entities["product"],
            capability_key=entities["capability_key"],
            auth_mode=entities["auth_mode"],
            connector=entities["connector"],
            query=text,
        )
        tenant_res = await toolkit.tenant_pack_check(active_tenant_id, entities["connector"])
        tool_calls += 2

        citations: list[str] = []
        provenance_dev: list[str] = []
        proposal_view: dict[str, Any] | None = None
        pcm_duration_ms = 360

        if cap_res["status"] in ("repo_matched", "unverified"):
            # Repo mentions without a graph entry are a lead, not proof: like "unverified",
            # the caller hears that support could not be verified and is offered an RFE.
            if cap_res["status"] == "repo_matched":
                repo_scan = cap_res["repo_scan"]
                citations = list(repo_scan.get("citations") or [])
                if user_ctx.can_view_code_provenance:
                    for m in [*repo_scan.get("code_matches", []), *repo_scan.get("doc_matches", [])]:
                        fl = m.get("file_line")
                        if fl and fl not in provenance_dev:
                            provenance_dev.append(fl)
            known_caveats = list(cap_res.get("known_caveats") or [])
            citations = [stand_in_ticket_citation(k["ticket_id"]) for k in known_caveats] + citations
            owner_res = await toolkit.find_code_owner(entities["connector"])
            tool_calls += 1
            owner_handle = owner_res["primary_owner"]
            readback = _format_readback("rfe", lang, product=entities["product"], owner=owner_handle)
            prop = await toolkit.propose_action(
                action_type="create_rfe_ticket",
                tenant_id=active_tenant_id,
                payload={
                    "product": entities["product"],
                    "connector": entities["connector"],
                    "requested_capability": f"{entities['capability_key']} ({entities.get('auth_mode') or 'default'})",
                    "owner_handle": owner_handle,
                },
                readback_text=readback,
            )
            if prop.get("ok"):
                proposal_view = prop
                self._active_proposal_by_session[session_id] = {
                    "action_id": prop["action_id"],
                    "action_type": "create_rfe_ticket",
                    "payload": {
                        "product": entities["product"],
                        "connector": entities["connector"],
                        "requested_capability": f"{entities['capability_key']} ({entities.get('auth_mode') or 'default'})",
                        "owner_handle": owner_handle,
                    },
                    "proposal_view": prop,
                }
            reply = await self.container.llm.generate_grounded_reply(
                user_text=text,
                language=lang,
                facts={
                    "outcome": cap_res["status"],
                    "owner": owner_handle,
                    "product": entities["product"],
                    "auth_mode": entities.get("auth_mode") or "",
                    "repo_scan": cap_res.get("repo_scan"),
                    "known_caveats": known_caveats,
                    "citations": citations,
                    "provenance_dev": provenance_dev[:3] if user_ctx.can_view_code_provenance else [],
                },
            )
            resolved_onsite = False
        else:
            req_ver = cap_res.get("latest_supported_version")
            supported_vers = cap_res.get("supported_versions", [])
            min_supported = supported_vers[0] if supported_vers else req_ver
            installed_ver = tenant_res.get("installed_version") if tenant_res.get("ok") else None
            tenant_name = tenant_res.get("tenant_name", active_tenant_id)
            recipient = tenant_res.get("primary_contact_email", f"ops@{active_tenant_id}.example")

            for c in cap_res["capabilities"]:
                if c["status"] == "supported":
                    citations.append(c["release_citation"])
                    if user_ctx.can_view_code_provenance and "code_provenance" in c:
                        fl = c["code_provenance"].get("file_line")
                        if fl and fl not in provenance_dev:
                            provenance_dev.append(fl)
            for cav in cap_res.get("caveats", []):
                citations.append(stand_in_ticket_citation(cav["ticket_id"]))
            citations = list(dict.fromkeys(citations))[:3]

            needs_upgrade = bool(
                installed_ver and min_supported and _compare_versions(installed_ver, min_supported) < 0
            )
            if needs_upgrade:
                readback = _format_readback(
                    "brief",
                    lang,
                    tenant=tenant_name,
                    connector=entities["connector"],
                    target=req_ver,
                )
                brief_payload = {
                    "tenant_id": active_tenant_id,
                    "recipient_email": recipient,
                    "product": entities["product"],
                    "connector": entities["connector"],
                    "summary_points": [
                        f"{entities['product']} ({entities.get('auth_mode') or 'default'}) requires {entities['connector']} {min_supported}+ (latest {req_ver}).",
                        f"{tenant_name} is currently running {installed_ver}; stage {req_ver} before cutover.",
                    ],
                    "stage_target_version": req_ver,
                    "citations_for_brief": list(citations),
                }
                prop = await toolkit.propose_action(
                    action_type="send_compat_brief",
                    tenant_id=active_tenant_id,
                    payload=brief_payload,
                    readback_text=readback,
                )
                tool_calls += 1
                if prop.get("ok"):
                    proposal_view = {
                        **prop,
                        "preview": brief_preview("send_compat_brief", brief_payload, citations),
                    }
                    self._active_proposal_by_session[session_id] = {
                        "action_id": prop["action_id"],
                        "action_type": "send_compat_brief",
                        "payload": brief_payload,
                        "citations": citations,
                        "proposal_view": proposal_view,
                    }
                reply = await self.container.llm.generate_grounded_reply(
                    user_text=text,
                    language=lang,
                    facts={
                        "outcome": "needs_upgrade",
                        "product": entities["product"],
                        "auth_mode": entities.get("auth_mode") or "",
                        "min_version": min_supported,
                        "target_version": req_ver,
                        "tenant": tenant_name,
                        "installed_version": installed_ver,
                        "connector": entities["connector"],
                        "citations": citations,
                    },
                )
                resolved_onsite = True
            else:
                pcm_duration_ms = 720  # Longer spoken explanation ideal for mid-sentence barge-in tests
                reply = await self.container.llm.generate_grounded_reply(
                    user_text=text,
                    language=lang,
                    facts={
                        "outcome": "supported",
                        "product": entities["product"],
                        "auth_mode": entities.get("auth_mode") or "",
                        "tenant": tenant_name,
                        "version": installed_ver or req_ver,
                        "citations": citations[:2],
                        "provenance_dev": provenance_dev[:1] if user_ctx.can_view_code_provenance else [],
                    },
                )
                resolved_onsite = True

        scan = await enforce_dlp(reply, user_ctx, self.container.store, session_id)
        pcm_bytes = synthesize_pcm16_speech_cadence(duration_ms=pcm_duration_ms)
        tool_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        est_cost = estimate_turn_cost_inr(audio_seconds=45.0, tool_calls=tool_calls, provider_mode=self.container.settings.sutra_env)

        return VoiceTurnOutput(
            turn_id=turn_id,
            transcript_user=text,
            transcript_agent=scan.sanitized_text,
            language=lang,
            citations=citations,
            provenance_dev=provenance_dev if user_ctx.can_view_code_provenance else [],
            proposal=proposal_view,
            pcm_audio_24k=pcm_bytes,
            tool_latency_ms=tool_ms,
            estimated_cost_inr=est_cost,
            resolved_onsite=resolved_onsite,
        )

    async def handle_ui_decision(
        self,
        *,
        session_id: str,
        user_ctx: UserContext,
        action_id: str,
        decision: str,
    ) -> dict[str, Any]:
        dec = "confirm" if decision == "confirm" else "cancel"
        res = await self.container.confirmation_gate.handle_ui_confirmation(
            action_id=action_id,
            session_id=session_id,
            user_ctx=user_ctx,
            decision=dec,
        )
        active = self._active_proposal_by_session.pop(session_id, None)
        if res["status"] == "confirmed" and active and active["action_id"] == action_id:
            return await self._execute_confirmed_proposal(
                session_id=session_id,
                user_ctx=user_ctx,
                proposal_ctx=active,
            )
        return {"ok": False, "status": res["status"], "action_id": action_id}

    async def begin_brief_edit(
        self, *, session_id: str, user_ctx: UserContext, action_id: str
    ) -> dict[str, Any]:
        """Hold the pending client brief while the engineer edits it."""
        held = await self.container.confirmation_gate.begin_brief_edit(
            action_id=action_id, session_id=session_id, user_ctx=user_ctx
        )
        active = self._active_proposal_by_session.pop(session_id, None)
        citations = active.get("citations", []) if active else []
        self._held_citations[action_id] = citations
        return {
            "action_id": action_id,
            "preview": brief_preview("send_compat_brief", held["payload"], citations),
        }

    async def finish_brief_edit(
        self,
        *,
        session_id: str,
        user_ctx: UserContext,
        action_id: str,
        summary_points: list[str] | None,
    ) -> dict[str, Any]:
        """File a fresh proposal for the edited (or unchanged) brief."""
        record = await self.container.confirmation_gate.finish_brief_edit(
            action_id=action_id,
            session_id=session_id,
            user_ctx=user_ctx,
            summary_points=summary_points,
        )
        citations = self._held_citations.pop(action_id, [])
        payload = record["payload_json"]
        view = {
            "action_id": record["action_id"],
            "action_type": record["action_type"],
            "readback_text": record["readback_text"],
            "expires_at": record["expires_at"],
            "preview": brief_preview("send_compat_brief", payload, citations),
            "edited": record["edited"],
            "redacted": record["redacted"],
        }
        self._active_proposal_by_session[session_id] = {
            "action_id": record["action_id"],
            "action_type": "send_compat_brief",
            "payload": payload,
            "citations": citations,
            "proposal_view": view,
        }
        return view
