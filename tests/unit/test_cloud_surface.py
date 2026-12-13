"""Hybrid demo: Gemini Live is the only component allowed to call Google Cloud."""

from __future__ import annotations

from pathlib import Path

from app.adapters.gcp.gemini_live_adk import GeminiLiveADKProvider
from app.adapters.gcp.gemini_vertex import GeminiVertexProvider
from app.adapters.mock.llm_mock import MockLLMProvider
from app.core.config import Settings
from app.core.container import build_container


def _container(tmp_path: Path, **kw):
    return build_container(
        settings=Settings(sutra_env="hybrid", database_url=str(tmp_path / "c.db"), **kw),
        db_path=tmp_path / "c.db",
        artifact_dir=tmp_path / "a",
    )


def test_hybrid_defaults_to_local_text_and_live_voice(tmp_path: Path) -> None:
    c = _container(tmp_path)
    assert isinstance(c.llm, MockLLMProvider), "text/drift/embeddings must stay local"
    assert isinstance(c.knowledge_builder.llm, MockLLMProvider)
    assert isinstance(c.voice_provider, GeminiLiveADKProvider)
    assert c.telemetry_sink is None


def test_vertex_text_only_when_explicitly_enabled(tmp_path: Path) -> None:
    c = _container(tmp_path, text_llm_provider="vertex")
    assert isinstance(c.llm, GeminiVertexProvider)


def test_live_provider_exports_vertex_settings_for_adk(tmp_path: Path, monkeypatch) -> None:
    """Without this, ADK ignores .env-only Vertex settings and fails with 'No API key'."""
    for var in (
        "GOOGLE_GENAI_USE_VERTEXAI",
        "GOOGLE_CLOUD_PROJECT",
        "GOOGLE_CLOUD_LOCATION",
        "GOOGLE_API_KEY",
        "GEMINI_API_KEY",
    ):
        monkeypatch.delenv(var, raising=False)
    from google.adk.models.registry import LLMRegistry

    _container(
        tmp_path,
        google_genai_use_vertexai=True,
        google_cloud_project="demo-proj",
        google_cloud_location="us-central1",
        gemini_live_model="gemini-3.8-live",
    )
    llm = LLMRegistry.new_llm("gemini-3.8-live")
    client = llm.api_client
    assert client.vertexai is True
    assert client._api_client.project == "demo-proj"
    assert client._api_client.location == "us-central1"


def test_capability_args_are_normalised_against_catalog() -> None:
    from app.agent.tools import _canonical_capability_args

    got = _canonical_capability_args("Postgres 16", "password_rotation", "SCRAM-SHA-256", None)
    assert got == {
        "product": "PostgreSQL 16",
        "capability_key": "rotate_password",
        "auth_mode": "scram-sha-256",
        "connector": None,
    }
    # Unknown products are not mapped onto a catalog product (never guess).
    assert (
        _canonical_capability_args("MongoDB 7", "rotate_password", None, None)["product"]
        == "MongoDB 7"
    )
    # Another version of a catalog product stays as asked, so the lookup finds no PG 16 row.
    assert (
        _canonical_capability_args("Postgres 12", "rotate_password", "scram-sha-256", None)[
            "product"
        ]
        == "Postgres 12"
    )


def test_tenant_pack_check_accepts_product_names_for_connector() -> None:
    from app.agent.tools import _resolve_connector

    packs = {"pg-connector": "v3.8", "mysql-connector": "v2.1"}
    assert _resolve_connector("pg-connector", packs) == "pg-connector"
    assert _resolve_connector("PG-Connector", packs) == "pg-connector"
    assert _resolve_connector("PostgreSQL 16", packs) == "pg-connector"
    assert _resolve_connector("MySQL 8", packs) == "mysql-connector"
    assert _resolve_connector("PostgreSQL 12", packs) == "pg-connector"
    assert _resolve_connector("Foo DB", packs) == "Foo DB"


def test_mock_services_default_url_is_ipv4_loopback() -> None:
    """On Windows "localhost" resolves to ::1 first; the mock services bind 127.0.0.1 only."""
    from app.core.config import Settings

    assert Settings(_env_file=None).mock_services_url == "http://127.0.0.1:8010"
