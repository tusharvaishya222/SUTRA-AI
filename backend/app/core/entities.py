"""Deterministic Hinglish / Hindi / English entity extraction with word-boundary matching.

Shared by MockLLMProvider (mock mode) and GeminiVertexProvider (fallback + output
normalisation). Rules:
- Match product aliases on word boundaries only ("upgrade" must not match "pg").
- When two or more different database products are named, report them in
  ``ambiguous_products`` so the agent asks which one instead of guessing.
- Unknown products are surfaced as unverified, never silently mapped to PostgreSQL.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

DEVANAGARI_RE = re.compile(r"[ऀ-ॿ]")


def _alias(pattern: str) -> re.Pattern[str]:
    # Latin aliases need ASCII word boundaries; Devanagari aliases are matched as-is.
    return re.compile(pattern, re.IGNORECASE)


# (alias regex, canonical product, connector) for products in the capability graph.
KNOWN_DB_PRODUCTS: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (
        _alias(
            r"(?<![a-z0-9])(?:pg[\s-]?\d{0,2}|postgres(?:ql)?(?:[\s-]?\d{1,2})?)(?![a-z0-9])|पोस्टग्रे\w*|पोस्टग्रेस\w*"
        ),
        "PostgreSQL 16",
        "pg-connector",
    ),
    (_alias(r"(?<![a-z0-9])(?:oracle|pdb)(?![a-z0-9])|ओरेकल"), "Oracle 19c", "oracle-connector"),
    (
        _alias(r"(?<![a-z0-9])mysql(?![a-z0-9])|माई\s?एसक्यूएल|मायएसक्यूएल"),
        "MySQL 8",
        "mysql-connector",
    ),
    (_alias(r"(?<![a-z0-9])cassandra(?![a-z0-9])"), "Cassandra 4", "cassandra-connector"),
    (_alias(r"(?<![a-z0-9])valkey(?![a-z0-9])"), "Valkey 7", "valkey-connector"),
    (_alias(r"(?<![a-z0-9])influx(?:db)?(?![a-z0-9])"), "InfluxDB 2", "influxdb-connector"),
    (_alias(r"(?<![a-z0-9])cockroach(?:db)?(?![a-z0-9])"), "CockroachDB 24", "cockroach-connector"),
)

# SSH is a capability of DB connectors ("OS SSH key rotate") unless no DB is named.
SSH_PRODUCT = (_alias(r"(?<![a-z0-9])ssh(?![a-z0-9])"), "Linux SSH", "ssh-connector")

# Products Sutra has no capability records for: always answered as unverified.
UNVERIFIED_DB_PRODUCTS: tuple[tuple[re.Pattern[str], str, str], ...] = tuple(
    (_alias(rf"(?<![a-z0-9]){kw}(?![a-z0-9])"), name, conn)
    for kw, name, conn in (
        (r"aurora\s+dsql", "Aurora DSQL", "aurora-dsql-connector"),
        (r"aurora", "Aurora", "aurora-connector"),
        (r"mongo(?:db)?", "MongoDB", "mongodb-connector"),
        (r"dynamodb", "DynamoDB", "dynamodb-connector"),
        (r"snowflake", "Snowflake", "snowflake-connector"),
        (r"spanner", "Cloud Spanner", "spanner-connector"),
        (r"clickhouse", "ClickHouse", "clickhouse-connector"),
        (r"neo4j", "Neo4j", "neo4j-connector"),
        (r"mariadb", "MariaDB", "mariadb-connector"),
        (r"sqlite", "SQLite", "sqlite-connector"),
        (r"redis", "Redis", "redis-connector"),
        (r"kafka", "Kafka", "kafka-connector"),
        (r"elasticsearch", "Elasticsearch", "elasticsearch-connector"),
        (r"yugabyte(?:db)?", "YugabyteDB", "yugabyte-connector"),
        (r"tidb", "TiDB", "tidb-connector"),
        (r"sql\s+server|mssql", "SQL Server", "mssql-connector"),
    )
)

GENERIC_DB_TOKEN_RE = re.compile(
    r"\b([A-Za-z][A-Za-z0-9_-]{1,24}(?:db|sql|mq|cache))\b", re.IGNORECASE
)
PG_IMPLICIT_HINTS = (
    "scram",
    "md5",
    "v3.8",
    "v3.9",
    "reconcile",
    "out-of-sync",
    "field note",
    "workaround",
)

TENANT_ALIASES: dict[str, tuple[str, ...]] = {
    "finbank": ("finbank", "फिनबैंक"),
    "acmebank": ("acmebank", "एक्मीबैंक"),
    "metrotel": ("metrotel", "मेट्रोटेल"),
    "induspay": ("induspay", "इंडसपे"),
}

HINGLISH_MARKERS = frozenset(
    {
        "chalega",
        "chalta",
        "hai",
        "hain",
        "ruko",
        "haan",
        "nahi",
        "karun",
        "karo",
        "batao",
        "pe",
        "kya",
        "bhai",
        "ke",
        "ka",
        "ki",
        "milega",
        "chahiye",
        "saath",
        "liye",
        "hoga",
    }
)

KNOWN_PRODUCT_CATALOG = [p for _, p, _ in KNOWN_DB_PRODUCTS] + [SSH_PRODUCT[1]]


def _word(low: str, word: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(word)}(?![a-z0-9])", low) is not None


def detect_language(text: str) -> str:
    """Return 'hi' for Devanagari, 'hi-Latn' for romanised Hinglish, else 'en'."""
    if DEVANAGARI_RE.search(text):
        return "hi"
    tokens = set(re.findall(r"[a-z]+", text.lower()))
    return "hi-Latn" if tokens & HINGLISH_MARKERS else "en"


_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    "twenty": 20, "twenty one": 21, "twenty two": 22, "twenty three": 23, "twenty four": 24,
    "twenty five": 25,
}
_NUMBER_WORDS_RE = "|".join(
    re.escape(w).replace(r"\ ", r"[\s-]") for w in sorted(_NUMBER_WORDS, key=len, reverse=True)
)
_VERSION_AFTER_NAME_RE = re.compile(
    rf"[\s-]*(?:(\d{{1,2}})(?:\.\d+)*c?|({_NUMBER_WORDS_RE}))(?![a-z0-9]|\.\d)",
    re.IGNORECASE,
)


def _asked_version(text: str, match: re.Match[str]) -> tuple[int, str] | None:
    """(major, as written) for a database version right after a product name ("Postgres 12",
    "pg12", "MySQL 5.7", "Oracle 21c", "Postgres sixteen"), or None if none is named.
    A connector version ("v3.9") is never read as the database version."""
    name = re.sub(r"[\s-]?\d+$", "", match.group())
    m = _VERSION_AFTER_NAME_RE.match(text, match.start() + len(name))
    if not m:
        return None
    if m.group(1):
        written = m.group(0).strip(" -")
        return int(m.group(1)), written
    major = _NUMBER_WORDS[re.sub(r"[\s-]+", " ", m.group(2).lower())]
    return major, str(major)


def _catalog_major(product: str) -> int:
    return int(re.search(r"(\d+)\D*$", product).group(1))  # type: ignore[union-attr]


def _find_products(text: str) -> list[tuple[int, str, str, bool]]:
    """All (position, product, connector, verified) mentions, deduplicated by product.

    The catalog holds one version per product. When the caller names another major version
    ("Postgres 12" when the catalog has PostgreSQL 16), that version is kept and reported
    as unverified, so Sutra never answers for a version nobody asked about."""
    hits: dict[str, tuple[int, str, str, bool]] = {}
    for rx, product, connector in KNOWN_DB_PRODUCTS:
        m = rx.search(text)
        if m and product not in hits:
            asked = _asked_version(text, m)
            if asked is not None and asked[0] != _catalog_major(product):
                base = product.rsplit(" ", 1)[0]
                hits[product] = (m.start(), f"{base} {asked[1]}", connector, False)
                continue
            hits[product] = (m.start(), product, connector, True)
    for rx, product, connector in UNVERIFIED_DB_PRODUCTS:
        m = rx.search(text)
        if m and product not in hits and not any(p.startswith(product) for p in hits):
            hits[product] = (m.start(), product, connector, False)
    return sorted(hits.values())


def extract_entities_deterministic(text: str) -> dict[str, Any]:
    """Extract product/connector/capability/auth/tenant/language without guessing."""
    text = unicodedata.normalize("NFC", text)
    low = text.lower()

    mentions = _find_products(text)
    ambiguous = [m[1] for m in mentions] if len(mentions) > 1 else []
    unverified_fallback = False

    if mentions:
        _, product, connector, verified = mentions[0]
        unverified_fallback = not verified
    elif SSH_PRODUCT[0].search(text):
        product, connector = SSH_PRODUCT[1], SSH_PRODUCT[2]
    else:
        generic = GENERIC_DB_TOKEN_RE.search(text)
        if generic and generic.group(1).lower() != "openbao":
            raw = generic.group(1)
            product = raw
            connector = f"{re.sub(r'[^a-z0-9]+', '-', raw.lower()).strip('-')}-connector"
            unverified_fallback = True
        elif any(h in low for h in PG_IMPLICIT_HINTS) or _word(low, "tls"):
            product, connector = "PostgreSQL 16", "pg-connector"
        else:
            product, connector = "Unverified Target", "unknown-connector"
            unverified_fallback = True

    has_ssh = _word(low, "ssh")
    auth_mode: str | None = None
    if "scram" in low:
        auth_mode = "scram-sha-256"
    elif "caching_sha2" in low or (product == "MySQL 8" and "sha2" in low):
        auth_mode = "caching_sha2_password"
    elif _word(low, "bearer") or _word(low, "token"):
        auth_mode = "bearer_token_v2"
    elif "kerberos" in low or _word(low, "fips"):
        auth_mode = "kerberos_fips"
    elif "reconcile" in low or "out-of-sync" in low:
        auth_mode = "pdb" if product == "Oracle 19c" else "default"
    elif _word(low, "pdb"):
        auth_mode = "pdb"
    elif "ed25519" in low or (has_ssh and product == "Linux SSH"):
        auth_mode = "ed25519_ca"
    elif has_ssh:
        auth_mode = "ssh_key"
    elif "tls_acl" in low or (product == "Valkey 7" and (_word(low, "acl") or _word(low, "tls"))):
        auth_mode = "tls_acl"
    elif product == "Cassandra 4" and "tls" in low:
        auth_mode = "tls_verify"
    elif _word(low, "md5") or "md5_tls" in low or _word(low, "tls"):
        auth_mode = "md5_tls"
    if auth_mode is None and unverified_fallback:
        auth_mode = "unknown"

    capability_key = "rotate_password"
    if "reconcile" in low or "out-of-sync" in low:
        capability_key = "reconcile_out_of_sync"
    elif has_ssh and (_word(low, "key") or _word(low, "ca") or _word(low, "cert")):
        capability_key = "ssh_key_rotate"

    tenant_id = "finbank"
    for tid, aliases in TENANT_ALIASES.items():
        if any(a in low for a in aliases):
            tenant_id = tid
            break

    return {
        "product": product,
        "connector": connector,
        "capability_key": capability_key,
        "auth_mode": auth_mode,
        "tenant_id": tenant_id,
        "language": detect_language(text),
        "ambiguous_products": ambiguous,
        "unverified": unverified_fallback,
    }
