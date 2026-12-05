"""Vertex AI / Gemini API adapter for PR-drift classification, code parsing & embeddings."""

from __future__ import annotations

import json
from typing import Any

from app.core.config import Settings
from app.ports.ai import DriftClassification


def _strip_json_fences(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if len(lines) >= 3:
            cleaned = "\n".join(lines[1:-1]).strip()
    return cleaned


class GeminiVertexProvider:
    """Real Google GenAI / Vertex AI adapter for Gemini 4 Hydrogen, Neon & Embeddings."""

    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        self.settings = settings
        self._client = client

    def _get_client(self) -> Any:
        if self._client is None:
            from google import genai

            if self.settings.google_genai_use_vertexai:
                self._client = genai.Client(
                    vertexai=True,
                    project=self.settings.google_cloud_project or None,
                    location=self.settings.google_cloud_location or "us-central1",
                )
            else:
                self._client = genai.Client()
        return self._client

    def _estimate_cost(self, response: Any, base_inr: float = 1.8) -> float:
        usage = getattr(response, "usage_metadata", None)
        if usage is None:
            return base_inr
        in_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
        out_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
        # Approximate blended Flash/Pro INR unit cost per 1K tokens
        return round(min(4.95, 0.35 + (in_tok * 0.00012) + (out_tok * 0.00045)), 2)

    async def classify_pr_drift(
        self,
        *,
        diff_text: str,
        doc_excerpt: str,
        code_path: str,
        doc_path: str,
    ) -> DriftClassification:
        client = self._get_client()
        prompt = (
            "Analyze this PR diff against the documentation excerpt and return strict JSON with keys: "
            "drift_detected (bool), severity ('high'|'medium'|'low'), doc_claim (str), "
            "code_truth (str), reason (str).\n"
            f"Code path: {code_path}\nDoc path: {doc_path}\n"
            f"Doc excerpt: {doc_excerpt}\nDiff:\n{diff_text[:12000]}"
        )
        response = client.models.generate_content(
            model=self.settings.gemini_fast_model,
            contents=prompt,
        )
        parsed = json.loads(_strip_json_fences(response.text))
        return DriftClassification(
            drift_detected=bool(parsed.get("drift_detected", False)),
            severity=str(parsed.get("severity", "medium")),
            doc_claim=str(parsed.get("doc_claim", doc_excerpt)),
            code_truth=str(parsed.get("code_truth", "")),
            reason=str(parsed.get("reason", "")),
            estimated_cost_inr=self._estimate_cost(response),
            model_id=self.settings.gemini_fast_model,
        )

    async def extract_entities(self, text: str) -> dict[str, Any]:
        client = self._get_client()
        prompt = (
            "Extract JSON with keys: product, connector, capability_key, auth_mode, "
            "tenant_id, language from this Hinglish/Hindi/English enterprise query:\n"
            f"{text}"
        )
        response = client.models.generate_content(
            model=self.settings.gemini_fast_model,
            contents=prompt,
        )
        return dict(json.loads(_strip_json_fences(response.text)))

    async def extract_repo_capabilities(
        self, file_path: str, source_code: str
    ) -> list[dict[str, Any]]:
        """Long-context code-to-capability extraction using Gemini 4 Hydrogen."""
        client = self._get_client()
        prompt = (
            "Extract a JSON array of capability matrix records "
            "(product, capability_key, auth_mode, min_version, line) from this Go/YAML file.\n"
            f"File: {file_path}\nSource:\n{source_code[:32000]}"
        )
        response = client.models.generate_content(
            model=self.settings.gemini_code_model,
            contents=prompt,
        )
        data = json.loads(_strip_json_fences(response.text))
        return list(data) if isinstance(data, list) else []

    async def embed_text(self, text: str) -> list[float]:
        client = self._get_client()
        response = client.models.embed_content(
            model=self.settings.gemini_embedding_model,
            contents=text,
        )
        embeddings = getattr(response, "embeddings", None) or []
        if embeddings:
            return list(getattr(embeddings[0], "values", []))
        return []
