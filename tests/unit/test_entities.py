"""Entity extraction must not guess: word boundaries, unknown products, ambiguity, Hindi."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.adapters.gcp.gemini_vertex import GeminiVertexProvider
from app.core.config import Settings
from app.core.entities import detect_language
from app.core.entities import extract_entities_deterministic as ex

BENCH = Path(__file__).resolve().parents[2] / "fixtures" / "audio" / "hinglish_bench.json"


def test_upgrade_does_not_match_pg() -> None:
    e = ex("Upgrade ke baad MySQL 8 caching_sha2 rotation chalega?")
    assert e["product"] == "MySQL 8"
    assert e["auth_mode"] == "caching_sha2_password"
    assert e["ambiguous_products"] == []


@pytest.mark.parametrize(
    "text,product",
    [
        ("MongoDB 7 password rotation chalega?", "MongoDB"),
        ("Kya OpenBao QuantumDB support karta hai?", "QuantumDB"),
        ("Snowflake pe rotation milega?", "Snowflake"),
    ],
)
def test_unknown_products_are_unverified_not_postgres(text: str, product: str) -> None:
    e = ex(text)
    assert e["product"] == product
    assert e["unverified"] is True


def test_two_databases_are_reported_as_ambiguous() -> None:
    e = ex("MySQL 8 se PG 16 migrate karke rotation chalega?")
    assert set(e["ambiguous_products"]) == {"MySQL 8", "PostgreSQL 16"}


@pytest.mark.parametrize(
    "text,product",
    [
        ("Postgres 12 scram-sha-256 chalega?", "PostgreSQL 12"),
        ("pg-14 rotation milega?", "PostgreSQL 14"),
        ("Postgres twelve pe rotation chalega?", "PostgreSQL 12"),
        ("MySQL 5.7 password rotation chalega?", "MySQL 5.7"),
        ("Oracle 21c pdb reconcile chalega?", "Oracle 21c"),
        ("CockroachDB 23 pe password rotation chalega kya?", "CockroachDB 23"),
    ],
)
def test_other_database_version_is_kept_and_unverified(text: str, product: str) -> None:
    # The catalog has one version per product: another named version must not be answered
    # as the catalog's version (PG 12 is not PG 16).
    e = ex(text)
    assert e["product"] == product
    assert e["unverified"] is True


@pytest.mark.parametrize(
    "text,product",
    [
        ("PG 16 md5_tls rotation chalega?", "PostgreSQL 16"),
        ("pg16 scram chalega?", "PostgreSQL 16"),
        ("FinBank pe Postgres sixteen, scram-sha-256 password rotation chalega kya?", "PostgreSQL 16"),
        ("MySQL 8.0.33 caching_sha2 rotation chalega?", "MySQL 8"),
        ("Oracle 19c PDB reconcile chalega?", "Oracle 19c"),
        ("Cassandra 4.1 tls rotation?", "Cassandra 4"),
        ("postgres v3.9 pe scram chalega?", "PostgreSQL 16"),
        ("pg-connector v3.9 stage karo", "PostgreSQL 16"),
    ],
)
def test_catalog_version_or_no_version_stays_verified(text: str, product: str) -> None:
    e = ex(text)
    assert e["product"] == product
    assert e["unverified"] is False


def test_pg_with_os_ssh_is_a_pg_capability_not_ambiguous() -> None:
    e = ex("PG 16 ke saath OS SSH key rotate AcmeBank pe chalta hai?")
    assert e["product"] == "PostgreSQL 16"
    assert e["capability_key"] == "ssh_key_rotate"
    assert e["ambiguous_products"] == []


def test_devanagari_question() -> None:
    e = ex("क्या FinBank पर पोस्टग्रेस scram पासवर्ड रोटेशन चलेगा?")
    assert e["product"] == "PostgreSQL 16"
    assert e["auth_mode"] == "scram-sha-256"
    assert e["language"] == "hi"


def test_language_detection_uses_whole_words() -> None:
    assert detect_language("Is PostgreSQL 16 open for pentest upgrades?") == "en"
    assert detect_language("PG 16 rotation chalega?") == "hi-Latn"


def test_bench_fixture_entities_still_exact() -> None:
    bench = json.loads(BENCH.read_text(encoding="utf-8"))
    for item in bench["utterances"]:
        e = ex(item["text"])
        for field in ("product", "connector", "capability_key", "auth_mode", "tenant_id"):
            assert e[field] == item[field], (item["text"], field, e[field])
    for pair in bench["barge_in_pairs"]:
        assert ex(pair["interrupt"])["auth_mode"] == pair["expected_auth"], pair


class _Models:
    def __init__(self, reply: str | Exception) -> None:
        self.reply = reply

    def generate_content(
        self, *, model: str, contents: str, config: object = None
    ) -> SimpleNamespace:
        if isinstance(self.reply, Exception):
            raise self.reply
        return SimpleNamespace(text=self.reply, usage_metadata=None)


def _provider(reply: str | Exception) -> GeminiVertexProvider:
    return GeminiVertexProvider(
        Settings(sutra_env="hybrid", gemini_fast_model="gemini-4-hydrogen"),
        client=SimpleNamespace(models=_Models(reply)),
    )


async def test_gemini_cannot_substitute_catalog_product() -> None:
    reply = json.dumps(
        {
            "product": "MongoDB",
            "in_catalog": False,
            "mentioned_products": ["MongoDB"],
            "capability_key": "rotate_password",
            "auth_mode": None,
            "tenant_id": "finbank",
        }
    )
    e = await _provider(reply).extract_entities("MongoDB rotation chalega?")
    assert e["product"] == "MongoDB" and e["unverified"] is True


async def test_gemini_failure_falls_back_to_deterministic() -> None:
    e = await _provider(RuntimeError("quota")).extract_entities("PG 16 scram-sha-256 chalega?")
    assert e["product"] == "PostgreSQL 16" and e["auth_mode"] == "scram-sha-256"
