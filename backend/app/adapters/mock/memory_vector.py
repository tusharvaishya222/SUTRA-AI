"""In-memory cross-lingual vector store using normalized token + char-trigram cosine similarity."""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

_HINGLISH_SYNONYMS: dict[str, tuple[str, ...]] = {
    "chalega": ("supported", "works", "compatible"),
    "chalega?": ("supported", "works", "compatible"),
    "chalta": ("supported", "works"),
    "nahi": ("unsupported", "fail"),
    "ruko": ("wait", "stop"),
    "batao": ("explain", "lookup"),
    "pass": ("password",),
    "rotation": ("rotate_password", "rotate"),
    "pg": ("postgresql", "pg-connector"),
    "postgres": ("postgresql", "pg-connector"),
    "scram": ("scram-sha-256",),
    "pdb": ("reconcile", "oracle"),
    "ssh": ("ssh_key_rotate", "ed25519_ca", "ssh-connector"),
}


def _expand_tokens(text: str) -> list[str]:
    raw_tokens = re.findall(r"[a-z0-9_.-]+", text.lower())
    expanded: list[str] = []
    for tok in raw_tokens:
        expanded.append(tok)
        if tok in _HINGLISH_SYNONYMS:
            expanded.extend(_HINGLISH_SYNONYMS[tok])
        if len(tok) >= 4:
            for i in range(len(tok) - 2):
                expanded.append(f"3g:{tok[i:i + 3]}")
    return expanded


def _vectorize(text: str) -> dict[str, float]:
    counts = Counter(_expand_tokens(text))
    norm = math.sqrt(sum(v * v for v in counts.values())) or 1.0
    return {k: v / norm for k, v in counts.items()}


def _cosine(a: dict[str, float], b: dict[str, float]) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(val * b.get(key, 0.0) for key, val in a.items())


class InMemoryVectorStore:
    """Deterministic local VectorStore supporting Hinglish-to-English retrieval."""

    def __init__(self) -> None:
        self._docs: dict[str, tuple[str, dict[str, Any], dict[str, float]]] = {}

    async def upsert_document(
        self,
        doc_id: str,
        text: str,
        metadata: dict[str, Any],
    ) -> None:
        vec = _vectorize(text)
        self._docs[doc_id] = (text, dict(metadata), vec)

    async def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        q_vec = _vectorize(query)
        scored: list[tuple[float, str, str, dict[str, Any]]] = []
        for doc_id, (text, meta, vec) in self._docs.items():
            score = _cosine(q_vec, vec)
            if score > 0.0:
                scored.append((score, doc_id, text, meta))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [
            {
                "doc_id": doc_id,
                "score": round(score, 4),
                "text": text,
                "metadata": dict(meta),
            }
            for score, doc_id, text, meta in scored[:top_k]
        ]
