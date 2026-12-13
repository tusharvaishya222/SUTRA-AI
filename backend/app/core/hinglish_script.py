"""Show Hinglish in Latin script.

Gemini Live's speech recogniser spells Hindi words it hears in Devanagari, both in the caller's
transcript and in the transcript of Sutra's own audio. The call is Hinglish, so transcripts on
screen are shown in Latin script: common words come from a word list (natural Hinglish
spelling), anything else is transliterated by rule. Latin text passes through unchanged.
"""

from __future__ import annotations

import re

_DEVANAGARI_RUN = re.compile(r"[ऀ-ॿ]+")

# Natural Hinglish spellings for words the recogniser commonly writes in Devanagari, including
# English product words it hears inside Hindi sentences.
# TODO: add more English product words. The 13 Dec voice recording showed clumsy rule-based
# spellings for words missing here: "plagaebal detaabeses" (pluggable databases) and
# "phinbaink ... postagres skrem ... ishoo" (FinBank, Postgres, SCRAM, issue).
_WORDS: dict[str, str] = {
    # Hindi function words and common verbs
    "के": "ke", "का": "ka", "की": "ki", "को": "ko", "से": "se", "में": "mein", "मे": "mein",
    "पे": "pe", "पर": "par", "है": "hai", "हैं": "hain", "था": "tha", "थे": "the", "थी": "thi",
    "नहीं": "nahi", "नही": "nahi", "ना": "na", "न": "na", "हाँ": "haan", "हां": "haan",
    "हम": "hum", "मैं": "main", "मुझे": "mujhe", "आप": "aap", "आपके": "aapke", "आपका": "aapka",
    "ये": "ye", "यह": "yeh", "वो": "wo", "वह": "woh", "उनके": "unke", "उनकी": "unki",
    "उनका": "unka", "उन्हें": "unhe", "उन्हे": "unhe", "इनके": "inke", "इसका": "iska",
    "इसके": "iske", "इसे": "ise", "क्या": "kya", "कुछ": "kuch", "भी": "bhi", "ही": "hi",
    "एक": "ek", "नई": "nayi", "नया": "naya", "नए": "naye", "हर": "har", "बस": "bas",
    "अभी": "abhi", "पहले": "pehle", "बाद": "baad", "इतना": "itna", "कितना": "kitna",
    "कौन": "kaun", "कौनसा": "kaunsa", "कौन सा": "kaun sa", "कहाँ": "kahan", "कहां": "kahan",
    "कैसे": "kaise", "क्यों": "kyun", "जब": "jab", "तब": "tab", "तो": "to", "और": "aur",
    "या": "ya", "लेकिन": "lekin", "अगर": "agar", "सब": "sab", "वाले": "wale", "वाला": "wala",
    "वाली": "wali", "कर": "kar", "करो": "karo", "करना": "karna", "करते": "karte",
    "करता": "karta", "करती": "karti", "रहे": "rahe", "रहा": "raha", "रही": "rahi",
    "सकते": "sakte", "सकता": "sakta", "सकती": "sakti", "पाएंगे": "payenge",
    "पायेंगे": "payenge", "पाएँगे": "payenge", "चाहिए": "chahiye", "चलेगा": "chalega",
    "हुआ": "hua", "हुई": "hui", "हुए": "hue", "गया": "gaya", "गई": "gayi", "दो": "do",
    "दे": "de", "दें": "dein", "भेज": "bhej", "भेजो": "bhejo", "बताओ": "batao",
    "बताइए": "bataiye", "रुको": "ruko", "ठीक": "theek", "बात": "baat", "ला": "la",
    "लाना": "lana", "बदल": "badal", "महीने": "mahine", "महीना": "mahina", "वापस": "wapas",
    "आज": "aaj", "कल": "kal", "मिल": "mil", "देखो": "dekho", "हमारे": "hamare",
    "हमारा": "hamara", "अपने": "apne", "साथ": "saath", "लिए": "liye", "बारे": "baare",
    "सही": "sahi", "गलत": "galat", "पूरा": "poora", "चालू": "chaalu", "बंद": "band",
    # English words heard inside Hindi sentences
    "पासवर्ड": "password", "पासवर्ड्स": "passwords", "अकाउंट": "account",
    "अकाउंट्स": "accounts", "मैच": "match", "वॉल्ट": "vault", "डेटाबेस": "database",
    "मॉनिटरिंग": "monitoring", "एक्सेस": "access", "टोकन": "token", "टोकन्स": "tokens",
    "टीम": "team", "वर्जन": "version", "वर्ज़न": "version", "सिंक": "sync",
    "स्टेजिंग": "staging", "अपग्रेड": "upgrade", "प्रपोजल": "proposal",
    "प्रपोज़ल": "proposal", "रिक्वेस्ट": "request", "कोड": "code", "ओनर": "owner",
    "कस्टमर": "customer", "सपोर्ट": "support", "बैंक": "bank", "सिक्योरिटी": "security",
    "सेटिंग": "setting", "टाइट": "tight", "ऑन": "on", "ऑफ": "off", "ऑटोमेटिकली": "automatically",
    "ऑटोमैटिकली": "automatically", "मैनेज": "manage", "रोटेट": "rotate", "फिक्स": "fix",
    "इश्यू": "issue", "कोर": "core", "कनेक्टर": "connector", "ब्रीफ": "brief", "ईमेल": "email",
    "टिकट": "ticket", "रोटेशन": "rotation", "पैक": "pack", "प्लगेबल": "pluggable",
    "क्लाइंट": "client", "सर्वर": "server", "लॉगिन": "login", "यूजर": "user", "यूज़र": "user",
}

_CONSONANTS: dict[str, str] = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n", "च": "ch", "छ": "chh", "ज": "j",
    "झ": "jh", "ञ": "n", "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n", "त": "t",
    "थ": "th", "द": "d", "ध": "dh", "न": "n", "प": "p", "फ": "ph", "ब": "b", "भ": "bh",
    "म": "m", "य": "y", "र": "r", "ल": "l", "व": "v", "श": "sh", "ष": "sh", "स": "s", "ह": "h",
}
# Consonant + nukta.
_NUKTA_CONSONANTS: dict[str, str] = {
    "क": "q", "ख": "kh", "ग": "g", "ज": "z", "ड": "r", "ढ": "rh", "फ": "f", "य": "y",
}
_VOWELS: dict[str, str] = {
    "अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ऋ": "ri", "ए": "e",
    "ऐ": "ai", "ओ": "o", "औ": "au", "ऑ": "o", "ऍ": "e",
}
_MATRAS: dict[str, str] = {
    "ा": "aa", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo",
    "ृ": "ri", "े": "e", "ै": "ai", "ो": "o", "ौ": "au",
    "ॉ": "o", "ॅ": "e",
}
_VIRAMA = "्"
_NUKTA = "़"
_OTHER: dict[str, str] = {
    "ं": "n",  # anusvara
    "ँ": "n",  # chandrabindu
    "ः": "h",  # visarga
    "।": ".",  # danda
    "॥": ".",
    **{chr(0x0966 + d): str(d) for d in range(10)},
}


def _transliterate_word(word: str) -> str:
    """Rule-based fallback: consonants carry an inherent 'a' that Hindi drops at the end of a
    word and between a vowel and a consonant+vowel (k-a-r-a-n-aa -> karnaa -> karna)."""
    # Syllables as [consonant-or-vowel, vowel sound or None (inherent a) or "" (virama)].
    units: list[list[str | None]] = []
    i = 0
    while i < len(word):
        ch = word[i]
        nxt = word[i + 1] if i + 1 < len(word) else ""
        if ch in _CONSONANTS:
            cons = _NUKTA_CONSONANTS.get(ch, _CONSONANTS[ch]) if nxt == _NUKTA else _CONSONANTS[ch]
            if nxt == _NUKTA:
                i += 1
                nxt = word[i + 1] if i + 1 < len(word) else ""
            if nxt in _MATRAS:
                units.append([cons, _MATRAS[nxt]])
                i += 2
            elif nxt == _VIRAMA:
                units.append([cons, ""])
                i += 2
            else:
                units.append([cons, None])
                i += 1
        elif ch in _VOWELS:
            units.append(["", _VOWELS[ch]])
            i += 1
        elif ch in _OTHER:
            units.append([_OTHER[ch], ""])
            i += 1
        else:
            i += 1  # stray mark
    # Schwa deletion: last inherent vowel, and V C(a) C V patterns, right to left.
    for k in range(len(units) - 1, -1, -1):
        if units[k][1] is not None:
            continue
        if k == len(units) - 1:
            units[k][1] = ""
            continue
        prev_vowel = k > 0 and units[k - 1][1] not in ("",)
        next_cons_with_vowel = (
            units[k + 1][0] not in ("", "n", "h", ".")
            and units[k + 1][1] not in ("",)
            and k + 1 < len(units)
        )
        units[k][1] = "" if prev_vowel and next_cons_with_vowel and k > 0 else "a"
    out = "".join(f"{c}{'a' if v is None else v}" for c, v in units)
    # Hinglish spelling at the end of a word: long vowels are written short.
    out = re.sub(r"aa$", "a", out)
    out = re.sub(r"ee$", "i", out)
    return out


def romanize_hinglish(text: str) -> str:
    """Return text with every Devanagari word written in Latin script."""
    if not _DEVANAGARI_RUN.search(text):
        return text

    def word(match: re.Match[str]) -> str:
        w = match.group(0)
        if w in _WORDS:
            return _WORDS[w]
        # Keep a trailing danda as a full stop on a known word.
        if w.endswith("।") and w[:-1] in _WORDS:
            return _WORDS[w[:-1]] + "."
        return _transliterate_word(w)

    return _DEVANAGARI_RUN.sub(word, text)
