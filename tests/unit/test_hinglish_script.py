"""Transcripts on screen stay Latin-script Hinglish even when the recogniser writes Devanagari."""

from __future__ import annotations

from app.core.hinglish_script import romanize_hinglish


def _has_devanagari(text: str) -> bool:
    return any("ऀ" <= ch <= "ॿ" for ch in text)


def test_real_recording_transcripts_read_as_hinglish() -> None:
    cases = {
        "Acme Bank के मॉनिटरिंग वाले InfluxDB के एक्सेस टोकन्स हम हर महीने बदल सकते हैं क्या?":
            "Acme Bank ke monitoring wale InfluxDB ke access tokens hum har mahine badal sakte hain kya?",
        "Finbank की एक नई टीम MongoDB 7 ला रही है।": "Finbank ki ek nayi team MongoDB 7 la rahi hai.",
        "हाँ, कर दो।": "haan, kar do.",
    }
    for devanagari, latin in cases.items():
        assert romanize_hinglish(devanagari) == latin


def test_unknown_words_are_transliterated_not_dropped() -> None:
    out = romanize_hinglish("करना मिलता हमारा")
    assert not _has_devanagari(out)
    assert out == "karna milta hamara"


def test_latin_and_mixed_text_keep_their_latin_parts() -> None:
    latin = "FinBank abhi pg-connector v3.8 pe hai, unhe v3.9 chahiye."
    assert romanize_hinglish(latin) is latin
    assert romanize_hinglish("version v3.8 है") == "version v3.8 hai"
    assert romanize_hinglish("") == ""
