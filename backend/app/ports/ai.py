"""Hexagonal AI, LLM, and cross-lingual vector store protocols."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class DriftClassification:
    """Result of comparing a PR code diff against documentation claims."""

    drift_detected: bool
    severity: str
    doc_claim: str
    code_truth: str
    reason: str
    estimated_cost_inr: float
    model_id: str


class LLMProvider(Protocol):
    """Port for code parsing, PR drift classification, and Hinglish entity extraction."""

    async def classify_pr_drift(
        self,
        *,
        diff_text: str,
        doc_excerpt: str,
        code_path: str,
        doc_path: str,
    ) -> DriftClassification: ...

    async def extract_entities(self, text: str) -> dict[str, Any]: ...

    async def generate_grounded_reply(
        self,
        *,
        user_text: str,
        language: str,
        facts: dict[str, Any],
    ) -> str: ...


class VectorStore(Protocol):
    """Port for cross-lingual semantic retrieval over approved capabilities & caveats."""

    async def upsert_document(
        self,
        doc_id: str,
        text: str,
        metadata: dict[str, Any],
    ) -> None: ...

    async def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]: ...
