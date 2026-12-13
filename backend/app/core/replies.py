"""Dynamic result-grounded reply composer for voice/text turns across en, hi-Latn, and hi."""

from __future__ import annotations

from typing import Any

# The exact Hinglish line the voice agent uses when support cannot be verified.
UNVERIFIED_HINGLISH_LINE = "Is configuration ka support main verify nahi kar saka."


def _lang_bucket(language: str) -> str:
    if language == "hi":
        return "hi"
    if language == "en":
        return "en"
    return "hi-Latn"


def _join_citations(facts: dict[str, Any]) -> str:
    citations = [str(c) for c in (facts.get("citations") or []) if c]
    provenance = [str(p) for p in (facts.get("provenance_dev") or []) if p]
    items = citations[:2]
    if provenance:
        items.append(provenance[0])
    return ", ".join(items)


def _compose_supported(facts: dict[str, Any], lang: str) -> str:
    tenant = str(facts.get("tenant") or "")
    version = str(facts.get("version") or "")
    product = str(facts.get("product") or "")
    auth = str(facts.get("auth_mode") or "").strip()
    subject = f"{product} {auth}".strip() if auth else product
    proof = _join_citations(facts)

    if lang == "hi":
        base = f"हाँ, {tenant} के {version} पर {subject} काम करेगा।"
        return f"{base} स्रोत: {proof}।" if proof else base
    if lang == "en":
        base = f"Yes, {subject} is supported on {tenant} ({version})."
        return f"{base} Source: {proof}." if proof else base
    base = f"Haan, {tenant} ke {version} par {subject} chalega."
    return f"{base} Source: {proof}." if proof else base


def _compose_needs_upgrade(facts: dict[str, Any], lang: str) -> str:
    product = str(facts.get("product") or "")
    auth = str(facts.get("auth_mode") or "").strip()
    subject = f"{product} {auth}".strip() if auth else product
    min_ver = str(facts.get("min_version") or facts.get("target_version") or "")
    target_ver = str(facts.get("target_version") or min_ver)
    tenant = str(facts.get("tenant") or "")
    installed = str(facts.get("installed_version") or "")
    connector = str(facts.get("connector") or "")

    if lang == "hi":
        return (
            f"{subject} के लिए {connector} {min_ver} चाहिए, और {tenant} अभी {installed} पर है। "
            f"क्या {tenant}-Staging पर {target_ver} stage करके client brief भेज दूँ?"
        )
    if lang == "en":
        return (
            f"{subject} requires {connector} {min_ver}, while {tenant} is currently on {installed}. "
            f"Should I stage {target_ver} on {tenant}-Staging and email the compatibility brief?"
        )
    return (
        f"{subject} ke liye {connector} {min_ver} chahiye, aur {tenant} abhi {installed} par hai. "
        f"{tenant}-Staging par {target_ver} stage karke client brief bhej dun?"
    )


def _caveat_prefix(facts: dict[str, Any], lang: str) -> str:
    """A known caveat from a stand-in ticket, said as mock data and never as proof of support."""
    known = [k for k in (facts.get("known_caveats") or []) if k.get("ticket_id")]
    if not known:
        return ""
    cav = known[0]
    ticket = str(cav["ticket_id"])
    summary = str(cav.get("summary_public") or "").strip().rstrip(".")
    if lang == "hi":
        return f"टिकट {ticket} (mock data) में एक known caveat है: {summary}। "
    if lang == "en":
        return f"There's a known caveat from ticket {ticket} (mock data): {summary}. "
    return f"Ticket {ticket} (mock data) mein ek known caveat hai: {summary}. "


def _compose_repo_matched(facts: dict[str, Any], lang: str) -> str:
    """Keyword mentions in the repo are a lead, not proof: say so and offer the RFE."""
    scan = facts.get("repo_scan") or {}
    repo_slug = str(scan.get("repo_slug") or "repository")
    code_cnt = int(scan.get("code_match_count") or 0)
    doc_cnt = int(scan.get("doc_match_count") or 0)
    product = str(facts.get("product") or "").strip()
    auth = str(facts.get("auth_mode") or "").strip()
    terms = ", ".join(str(t) for t in (scan.get("matched_terms") or [])[:3])
    if product and auth and auth not in ("unknown", "default"):
        target = f"{product} ({auth})"
    else:
        target = product or terms or "this"
    owner = str(facts.get("owner") or "").strip()
    provenance = [str(p) for p in (facts.get("provenance_dev") or []) if p]
    loc = f" ({', '.join(provenance[:2])})" if provenance else ""

    if lang == "hi":
        who = owner or "code owner"
        return (
            f"{repo_slug} में {target} के {code_cnt} code और {doc_cnt} doc mentions मिले{loc}, "
            f"पर इससे support की पुष्टि नहीं होती। क्या {who} को RFE file करूँ?"
        )
    if lang == "en":
        who = owner or "the code owner"
        return (
            f"I found {code_cnt} code and {doc_cnt} doc mentions of {target} in {repo_slug}{loc}, "
            f"but mentions don't confirm support, so support could not be verified. "
            f"Should I file an RFE with {who}?"
        )
    who = owner or "Code owner"
    return (
        f"{repo_slug} mein {target} ke {code_cnt} code aur {doc_cnt} doc mentions mile{loc}, "
        f"par isse support confirm nahi hota, isliye verify nahi kar sakta. {who} ko RFE file karun?"
    )


def _compose_unverified(facts: dict[str, Any], lang: str) -> str:
    product = str(facts.get("product") or "")
    auth = str(facts.get("auth_mode") or "").strip()
    owner = str(facts.get("owner") or "")
    scan = facts.get("repo_scan") or {}
    repo_slug = str(scan.get("repo_slug") or "repository")
    files_scanned = int(scan.get("files_scanned") or 0)
    target = f"{product} ({auth})" if auth and auth != "unknown" else product

    if lang == "hi":
        return (
            f"{repo_slug} के {files_scanned} files scan करने के बाद भी {target} के लिए कोई सबूत नहीं मिला, "
            f"इसलिए इसकी पुष्टि नहीं हो सकी। क्या {owner} को RFE file करूँ?"
        )
    if lang == "en":
        return (
            f"Scanned {files_scanned} files in {repo_slug} and found no evidence for {target}, "
            f"so support could not be verified. Should I file an RFE with {owner}?"
        )
    return (
        f"{repo_slug} ke {files_scanned} files scan karne ke baad bhi {target} ke liye koi evidence "
        f"nahi mila, isliye verify nahi kar sakta. {owner} ko RFE file karun?"
    )


def _compose_action_executed(facts: dict[str, Any], lang: str) -> str:
    res = facts.get("action_result") or {}
    brief_id = res.get("brief_id")
    staged = res.get("staged_receipt") or res.get("receipt") or {}
    staged_ver = staged.get("target_version") or facts.get("target_version")
    ticket = res.get("ticket") or {}
    ticket_id = ticket.get("ticket_id")

    if brief_id:
        ver_note = f" ({staged_ver})" if staged_ver else ""
        if lang == "hi":
            return f"हो गया। Staging पर{ver_note} लागू कर दिया और brief {brief_id} ईमेल कर दिया।"
        if lang == "en":
            return f"Done. Staged{ver_note} on staging and emailed brief {brief_id}."
        return f"Ho gaya. Staging par{ver_note} lag gaya aur brief {brief_id} email kar diya."
    if ticket_id:
        if lang == "hi":
            return f"हो गया। RFE ticket {ticket_id} (mock) बना दिया गया है।"
        if lang == "en":
            return f"Done. Filed RFE ticket {ticket_id} (mock)."
        return f"Ho gaya. RFE ticket {ticket_id} (mock) file kar diya."
    if staged_ver:
        if lang == "hi":
            return f"हो गया। Staging पर {staged_ver} stage कर दिया गया है।"
        if lang == "en":
            return f"Done. Staged {staged_ver} on staging."
        return f"Ho gaya. Staging par {staged_ver} stage kar diya."
    if lang == "hi":
        return "हो गया।"
    if lang == "en":
        return "Done."
    return "Ho gaya."



_REPROMPT_LABELS: dict[str, dict[str, str]] = {
    "send_compat_brief": {
        "hi": "staging और client brief",
        "en": "staging the pack and sending the client brief",
        "hi-Latn": "staging aur client brief",
    },
    "stage_pack": {"hi": "staging", "en": "staging the pack", "hi-Latn": "staging"},
    "create_rfe_ticket": {"hi": "RFE file करने", "en": "filing the RFE", "hi-Latn": "RFE file karne"},
    "": {"hi": "इस काम", "en": "this action", "hi-Latn": "is action"},
}

def compose_grounded_reply(facts: dict[str, Any], language: str = "en") -> str:
    """Compose a dynamic, role-safe response strictly from structured tool/repo-scan facts."""
    lang = _lang_bucket(language)
    outcome = str(facts.get("outcome") or "")

    if outcome == "supported":
        return _compose_supported(facts, lang)
    if outcome == "needs_upgrade":
        return _compose_needs_upgrade(facts, lang)
    if outcome == "repo_matched":
        return _caveat_prefix(facts, lang) + _compose_repo_matched(facts, lang)
    if outcome == "unverified":
        return _caveat_prefix(facts, lang) + _compose_unverified(facts, lang)
    if outcome == "action_executed":
        return _compose_action_executed(facts, lang)
    if outcome == "ambiguous_product":
        products = " / ".join(str(p) for p in (facts.get("products") or []))
        if lang == "hi":
            return f"आपने {products} दोनों का नाम लिया। इनमें से कौन सा जांचना है?"
        if lang == "en":
            return f"You mentioned both {products}. Which one should I check?"
        return f"Aapne {products} dono bola. Inmein se kaunsa check karun?"
    if outcome == "field_note_saved":
        review_id = str(facts.get("review_id") or "")
        if lang == "hi":
            return f"फील्ड नोट {review_id} सेव हो गया है; security lead के approve करने के बाद उपयोग होगा।"
        if lang == "en":
            return f"Saved field note {review_id}; it will be active after security lead approval."
        return f"Field note {review_id} save ho gaya hai; security lead approve karne ke baad use hoga."
    if outcome == "brief_on_hold":
        if lang == "hi":
            return "ब्रीफ अभी edit हो रहा है। पहले बदलाव सेव करें, फिर पुष्टि करें।"
        if lang == "en":
            return "The brief is currently being edited. Save your edit first, then confirm."
        return "Brief abhi edit ho raha hai. Pehle edit save kijiye, phir confirm kijiye."
    if outcome == "action_cancelled":
        if lang == "hi":
            return "ठीक है, रद्द कर दिया। कोई बदलाव नहीं किया गया।"
        if lang == "en":
            return "Cancelled. Nothing was staged or sent."
        return "Theek hai, cancel kar diya. Kuch stage ya send nahi hua."
    if outcome == "confirm_failed":
        # Internal error codes (e.g. PAYLOAD_HASH_MISMATCH) stay in logs, never in speech.
        if lang == "hi":
            return "यह confirm नहीं हो पाया। एक बार फिर बोलिए।"
        if lang == "en":
            return "That couldn't be confirmed. Please say it again."
        return "Yeh confirm nahi ho paya. Ek baar phir boliye."
    if outcome == "reprompt":
        # Speak what is waiting, never the internal action id ("send_compat_brief").
        action_type = str(facts.get("action_type") or "")
        labels = _REPROMPT_LABELS.get(action_type, _REPROMPT_LABELS[""])
        label = labels.get(lang, labels["hi-Latn"])
        if lang == "hi":
            return f"कृपया {label} के लिए हाँ या नहीं में पुष्टि करें।"
        if lang == "en":
            return f"Please say yes or no to {label}."
        return f"Samjha nahi—{label} ke liye haan ya nahi boliye."

    return str(facts.get("summary") or "")
