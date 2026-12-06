"""Unit tests for GCP adapters, SUTRA_ENV container switching & Cloud Build/Run assets."""

from __future__ import annotations

import json
import py_compile
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from app.adapters.gcp.bigquery_telemetry import BigQueryTelemetrySink
from app.adapters.gcp.cloudsql_pgvector import CloudSQLPgvectorStore
from app.adapters.gcp.gcs_artifacts import GCSArtifactStore
from app.adapters.gcp.gemini_live_adk import GeminiLiveADKProvider
from app.adapters.gcp.gemini_vertex import GeminiVertexProvider
from app.adapters.mock.llm_mock import MockLLMProvider
from app.adapters.mock.local_artifacts import LocalArtifactStore
from app.adapters.mock.sqlite_store import SQLiteCapabilityStore
from app.adapters.mock.voice_mock import MockLiveVoiceProvider
from app.core.config import Settings
from app.core.container import build_container

REPO_ROOT = Path(__file__).resolve().parents[2]


class _FakeModels:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def generate_content(self, *, model: str, contents: str, config: object = None) -> SimpleNamespace:
        self.calls.append((model, contents))
        self.last_config = config
        usage = SimpleNamespace(prompt_token_count=1200, candidates_token_count=300)
        if "drift_detected" in contents:
            text = json.dumps(
                {
                    "drift_detected": True,
                    "severity": " HIGH ",
                    "doc_claim": "Claims v3.8",
                    "code_truth": "Gated to v3.9",
                    "reason": "Version bump without doc update",
                }
            )
        elif "JSON array" in contents:
            text = '```json\n[{"product":"PostgreSQL 16","capability_key":"rotate_password","auth_mode":"scram-sha-256","min_version":"v3.9","line":14}]\n```'
        else:
            text = json.dumps(
                {
                    "product": "PostgreSQL 16",
                    "connector": "pg-connector",
                    "capability_key": "rotate_password",
                    "auth_mode": "scram-sha-256",
                    "tenant_id": "finbank",
                    "language": "hi-Latn",
                }
            )
        return SimpleNamespace(text=text, usage_metadata=usage)

    def embed_content(self, *, model: str, contents: str) -> SimpleNamespace:
        self.calls.append((model, contents))
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[0.1, 0.2, 0.3])])


class _FakeBlob:
    def __init__(self, store: dict[str, str], name: str) -> None:
        self._store = store
        self._name = name

    def upload_from_string(self, content: str, content_type: str = "") -> None:
        _ = content_type
        self._store[self._name] = content

    def exists(self) -> bool:
        return self._name in self._store

    def download_as_text(self, encoding: str = "utf-8") -> str:
        _ = encoding
        return self._store[self._name]


class _FakeGCSClient:
    def __init__(self) -> None:
        self.blobs: dict[str, str] = {}

    def bucket(self, _name: str) -> SimpleNamespace:
        return SimpleNamespace(blob=lambda blob_name: _FakeBlob(self.blobs, blob_name))


class _FakeBQClient:
    def __init__(self) -> None:
        self.rows: list[tuple[str, list[dict]]] = []

    def insert_rows_json(self, table_ref: str, rows: list[dict]) -> list:
        self.rows.append((table_ref, rows))
        return []


async def test_gemini_vertex_provider_methods_and_cost() -> None:
    cfg = Settings(
        sutra_env="hybrid",
        gemini_fast_model="gemini-4-neon",
        gemini_code_model="gemini-4-hydrogen",
        gemini_embedding_model="gemini-embedding-001",
    )
    models = _FakeModels()
    fake_client = SimpleNamespace(models=models)
    provider = GeminiVertexProvider(cfg, client=fake_client)

    drift = await provider.classify_pr_drift(
        diff_text="diff --git a/x.go b/x.go\n+min_version='v3.9'",
        doc_excerpt="v3.8",
        code_path="internal/builtin/database/postgresql/postgresql.go",
        doc_path="website/content/docs/secrets/databases/postgresql.mdx",
    )
    assert drift.drift_detected is True
    assert drift.severity == "high"
    assert drift.model_id == "gemini-4-neon"
    assert 0.0 < drift.estimated_cost_inr <= 5.0
    assert models.last_config["response_mime_type"] == "application/json"
    schema = models.last_config["response_schema"]
    assert schema["properties"]["severity"]["enum"] == ["high", "medium", "low"]

    entities = await provider.extract_entities("FinBank PG 16 scram-sha-256 chalega?")
    assert entities["auth_mode"] == "scram-sha-256"

    caps = await provider.extract_repo_capabilities("passwordauthentication.go", "const x = 1")
    assert len(caps) == 1
    assert caps[0]["auth_mode"] == "scram-sha-256"

    vec = await provider.embed_text("PG 16 rotation")
    assert vec == [0.1, 0.2, 0.3]


@pytest.mark.parametrize(
    "reply",
    ["not-json {{{", None, "[]", '{"drift_detected":"false"}', RuntimeError("Vertex unavailable")],
    ids=["malformed-json", "no-text", "wrong-shape", "invalid-boolean", "api-error"],
)
async def test_gemini_vertex_provider_failure_fallback(reply: str | None | Exception) -> None:
    cfg = Settings(
        sutra_env="hybrid",
        gemini_fast_model="gemini-3.5-flash",
        gemini_code_model="gemini-3.5-flash",
    )

    class _BadModels:
        def generate_content(self, *, model: str, contents: str, config: object = None) -> SimpleNamespace:
            _ = (model, contents, config)
            if isinstance(reply, Exception):
                raise reply
            return SimpleNamespace(text=reply, usage_metadata=None)

    provider = GeminiVertexProvider(cfg, client=SimpleNamespace(models=_BadModels()))
    drift = await provider.classify_pr_drift(
        diff_text="diff --git a/x.go b/x.go",
        doc_excerpt="v3.8",
        code_path="x.go",
        doc_path="x.mdx",
    )
    assert drift.drift_detected is False
    assert "classifier failed" in drift.reason.lower()
    assert drift.model_id == cfg.gemini_fast_model
    assert await provider.extract_repo_capabilities("x.go", "package x") == []


async def test_gcs_artifact_store_and_bigquery_sink() -> None:
    gcs_client = _FakeGCSClient()
    gcs = GCSArtifactStore("gs://sutra-artifacts-test", client=gcs_client)
    uri = await gcs.save_json("briefs/BRF-1.json", {"ok": True})
    assert uri == "gs://sutra-artifacts-test/briefs/BRF-1.json"
    assert await gcs.load_json("briefs/BRF-1.json") == {"ok": True}
    assert await gcs.load_json("briefs/missing.json") is None

    with pytest.raises(ValueError, match="Path traversal rejected"):
        await gcs.save_text("../escape.txt", "bad")

    bq_client = _FakeBQClient()
    sink = BigQueryTelemetrySink(project_id="sutra-bwg-hackathon", client=bq_client)
    await sink.record_telemetry_event(
        {"session_id": "s1", "user_role": "support_engineer", "ttfa_ms": 620, "estimated_cost_inr": 4.5}
    )
    await sink.record_audit_log(
        {"session_id": "s1", "user_id": "u1", "user_role": "support_engineer", "event_type": "acl_blocked"}
    )
    assert len(bq_client.rows) == 2
    assert bq_client.rows[0][0] == "sutra-bwg-hackathon.sutra_telemetry.telemetry_events"
    assert bq_client.rows[1][0] == "sutra-bwg-hackathon.sutra_telemetry.audit_logs"


def test_container_switches_adapters_by_sutra_env(tmp_path: Path) -> None:
    mock_c = build_container(
        settings=Settings(sutra_env="mock", database_url=str(tmp_path / "m.db")),
        artifact_dir=tmp_path / "a",
    )
    assert isinstance(mock_c.store, SQLiteCapabilityStore)
    assert isinstance(mock_c.artifacts, LocalArtifactStore)
    assert isinstance(mock_c.llm, MockLLMProvider)
    assert isinstance(mock_c.voice_provider, MockLiveVoiceProvider)

    hybrid_c = build_container(
        settings=Settings(sutra_env="hybrid", database_url=str(tmp_path / "h.db")),
        artifact_dir=tmp_path / "a",
    )
    assert isinstance(hybrid_c.store, SQLiteCapabilityStore)
    # Hybrid keeps text/drift/embeddings local by default: Gemini Live is the only cloud call.
    assert isinstance(hybrid_c.llm, MockLLMProvider)
    assert isinstance(hybrid_c.voice_provider, GeminiLiveADKProvider)

    gcp_c = build_container(
        settings=Settings(
            sutra_env="gcp",
            google_cloud_project="sutra-bwg-hackathon",
            database_url="postgresql+asyncpg://user:pass@localhost/sutra",
            artifact_dir="gs://sutra-artifacts-sutra-bwg-hackathon",
            text_llm_provider="vertex",
        ),
    )
    assert isinstance(gcp_c.store, CloudSQLPgvectorStore)
    assert isinstance(gcp_c.artifacts, GCSArtifactStore)
    assert isinstance(gcp_c.llm, GeminiVertexProvider)
    assert isinstance(gcp_c.voice_provider, GeminiLiveADKProvider)
    assert gcp_c.telemetry_sink is not None


def test_infra_dockerfiles_cloudbuild_and_scripts_valid() -> None:
    required_files = [
        REPO_ROOT / "infra" / "Dockerfile.backend",
        REPO_ROOT / "infra" / "Dockerfile.mock-services",
        REPO_ROOT / "infra" / "Dockerfile.frontend",
        REPO_ROOT / "infra" / "cloudbuild.yaml",
        REPO_ROOT / "infra" / "scripts" / "gcp-bootstrap.ps1",
        REPO_ROOT / "infra" / "scripts" / "db-start-stop.ps1",
        REPO_ROOT / "infra" / "scripts" / "deploy-cloudrun.ps1",
        REPO_ROOT / "infra" / "scripts" / "deploy-agent-engine.py",
        REPO_ROOT / "scripts" / "dev-local.ps1",
    ]
    for path in required_files:
        assert path.is_file(), f"Missing infra asset: {path}"

    cb = yaml.safe_load((REPO_ROOT / "infra" / "cloudbuild.yaml").read_text(encoding="utf-8"))
    assert len(cb["steps"]) == 3
    assert len(cb["images"]) == 3

    py_compile.compile(str(REPO_ROOT / "infra" / "scripts" / "deploy-agent-engine.py"), doraise=True)
