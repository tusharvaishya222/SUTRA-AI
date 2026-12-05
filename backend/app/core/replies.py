"""Spoken reply templates for the deterministic voice engine, per user language.

'hi' = Devanagari Hindi. Everything else ('hi-Latn', 'en') keeps the Hinglish wording
the demo and E2E suite were built around. Product names, versions and ticket IDs
stay in Latin script in both, as engineers say them.
"""

from __future__ import annotations

from typing import Any

_TEMPLATES: dict[str, dict[str, str]] = {
    "confirm_failed": {
        "hi-Latn": "Confirmation failed ({code}). Please ask again.",
        "hi": "पुष्टि नहीं हो पाई ({code})। कृपया दोबारा पूछें।",
    },
    "done_brief": {
        "hi-Latn": "Done! Verified compatibility brief ({brief_id}) email kar diya aur staging update ho gaya.",
        "hi": "हो गया! वेरिफाइड compatibility brief ({brief_id}) ईमेल कर दिया और staging अपडेट हो गया।",
    },
    "done_generic": {
        "hi-Latn": "Done! Requested action execute ho gaya.",
        "hi": "हो गया! आपका अनुरोधित एक्शन पूरा हो गया।",
    },
    "cancelled": {
        "hi-Latn": "Theek hai, action cancel kar diya gaya hai. Koi update stage ya email nahi kiya.",
        "hi": "ठीक है, एक्शन रद्द कर दिया। कुछ भी stage या ईमेल नहीं किया गया।",
    },
    "reprompt": {
        "hi-Latn": "Please clearly 'Haan' ya 'Nahi' bolein confirm karne ke liye.",
        "hi": "पुष्टि के लिए कृपया साफ़ 'हाँ' या 'नहीं' बोलें।",
    },
    "field_note_saved": {
        "hi-Latn": "Field note review queue mein save ho gaya ({review_id}). Security lead sign-off ke baad live KB update hoga.",
        "hi": "फ़ील्ड नोट review queue में सेव हो गया ({review_id})। Security lead की मंज़ूरी के बाद live KB अपडेट होगा।",
    },
    "ambiguous_product": {
        "hi-Latn": "Aapne {products} bola — main guess nahi karunga. Kis product ke liye check karun?",
        "hi": "आपने {products} कहा — मैं अंदाज़ा नहीं लगाऊँगा। किस product के लिए जाँच करूँ?",
    },
    "unverified": {
        "hi-Latn": "Yeh combination abhi verified nahi hai — main guess nahi karunga. Owner {owner} ko RFE route karun?",
        "hi": "यह combination अभी verified नहीं है — मैं अंदाज़ा नहीं लगाऊँगा। क्या owner {owner} को RFE भेजूँ?",
    },
    "needs_upgrade": {
        "hi-Latn": (
            "Pack {min_ver} se supported hai, par {tenant} {installed} pe hai — abhi rotation fail hoga. "
            "{tenant}-Staging par {connector} {target} stage karke brief email karun?"
        ),
        "hi": (
            "Pack {min_ver} से supported है, पर {tenant} अभी {installed} पर है — अभी rotation फ़ेल होगा। "
            "क्या {tenant}-Staging पर {connector} {target} stage करके brief ईमेल करूँ?"
        ),
    },
    "supported": {
        "hi-Latn": "Haan, {product} {auth} {tenant} ke {version} par supported hai. Proof: {proof}.",
        "hi": "हाँ, {product} {auth} {tenant} के {version} पर supported है। प्रमाण: {proof}।",
    },
}


def reply(key: str, language: str, **values: Any) -> str:
    """Render a reply template in Devanagari for 'hi', otherwise Hinglish."""
    variants = _TEMPLATES[key]
    template = variants["hi"] if language == "hi" else variants["hi-Latn"]
    return template.format(**values)
