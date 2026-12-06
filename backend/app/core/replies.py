"""Spoken reply templates for the deterministic voice engine, per user language.

'hi' = Devanagari Hindi. Everything else ('hi-Latn', 'en') keeps the Hinglish wording
the demo and E2E suite were built around. Product names, versions and ticket IDs
stay in Latin script in both, as engineers say them.
"""

from __future__ import annotations

from typing import Any

UNVERIFIED_HINGLISH_LINE = "Is configuration ka support main verify nahi kar saka."

_TEMPLATES: dict[str, dict[str, str]] = {
    "confirm_failed": {
        "hi-Latn": "Yeh confirm nahi ho paya. Ek baar phir boliye.",
        "hi": "यह confirm नहीं हो पाया। एक बार फिर बोलिए।",
    },
    "done_brief": {
        "hi-Latn": "Ho gaya. Staging par {target} lag gaya aur brief {brief_id} email kar diya.",
        "hi": "हो गया। Staging पर {target} लग गया और brief {brief_id} ईमेल कर दिया।",
    },
    "done_generic": {
        "hi-Latn": "Ho gaya.",
        "hi": "हो गया।",
    },
    "brief_on_hold": {
        "hi-Latn": "Brief abhi edit ho raha hai. Pehle Save kijiye, phir Haan boliye.",
        "hi": "ब्रीफ अभी एडिट हो रहा है। पहले Save कीजिए, फिर हाँ बोलिए।",
    },
    "cancelled": {
        "hi-Latn": "Theek hai, cancel kar diya. Kuch stage ya email nahi hua.",
        "hi": "ठीक है, cancel कर दिया। कुछ stage या ईमेल नहीं हुआ।",
    },
    "reprompt": {
        "hi-Latn": "Samjha nahi. Haan ya nahi?",
        "hi": "समझा नहीं। हाँ या नहीं?",
    },
    "field_note_saved": {
        "hi-Latn": "Note save ho gaya. Security lead approve karenge, tab se main ise use karunga.",
        "hi": "नोट सेव हो गया। Security lead approve करेंगे, तब से मैं इसे use करूँगा।",
    },
    "ambiguous_product": {
        "hi-Latn": "Aapne {products} dono bola. Kaunsa check karun?",
        "hi": "आपने {products} दोनों कहा। कौन सा check करूँ?",
    },
    "unverified": {
        "hi-Latn": (
            "{product} par {auth} ke liye na code mein kuch hai, na release notes mein, "
            "isliye confirm nahi kar sakta. {owner} ko RFE file karun?"
        ),
        "hi": (
            "{product} पर {auth} के लिए न code में कुछ है, न release notes में, "
            "इसलिए confirm नहीं कर सकता। {owner} को RFE file करूँ?"
        ),
    },
    "needs_upgrade": {
        "hi-Latn": (
            "Yeh {min_ver} se chalta hai, aur {tenant} abhi {installed} par hai, toh rotation fail hoga. "
            "{tenant}-Staging par {target} stage karke brief bhej dun?"
        ),
        "hi": (
            "यह {min_ver} से चलता है, और {tenant} अभी {installed} पर है, तो rotation फ़ेल होगा। "
            "{tenant}-Staging पर {target} stage करके brief भेज दूँ?"
        ),
    },
    "supported": {
        "hi-Latn": "Haan, {tenant} ke {version} par {product} {auth} chalega. Source: {proof}.",
        "hi": "हाँ, {tenant} के {version} पर {product} {auth} चलेगा। स्रोत: {proof}।",
    },
}


def reply(key: str, language: str, **values: Any) -> str:
    """Render a reply template in Devanagari for 'hi', otherwise Hinglish."""
    variants = _TEMPLATES[key]
    template = variants["hi"] if language == "hi" else variants["hi-Latn"]
    return template.format(**values)
