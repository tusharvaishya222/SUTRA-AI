"""Central dependency injection container wiring ports to mock, hybrid, or gcp adapters."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from app.adapters.gcp.bigquery_telemetry import BigQueryTelemetrySink
from app.adapters.gcp.cloudsql_pgvector import CloudSQLPgvectorStore
from app.adapters.gcp.gcs_artifacts import GCSArtifactStore
from app.adapters.gcp.gemini_live_adk import GeminiLiveADKProvider
from app.adapters.gcp.gemini_vertex import GeminiVertexProvider
from app.adapters.mock.action_http_clients import HttpMockEnterpriseClients
from app.adapters.mock.llm_mock import MockLLMProvider
from app.adapters.mock.local_artifacts import LocalArtifactStore
from app.adapters.mock.memory_vector import InMemoryVectorStore
from app.adapters.mock.sqlite_store import SQLiteCapabilityStore
from app.adapters.mock.voice_mock import MockLiveVoiceProvider
from app.agent.codeowners import CodeOwnersRouter
from app.agent.github_repo_sync import GitHubRepoSyncService
from app.agent.knowledge_builder import KnowledgeBuilder
from app.core.config import Settings, get_settings
from app.core.confirmation import ConfirmationGate
from app.ports.ai import LLMProvider
from app.ports.stores import ArtifactStore, CapabilityStore
from app.ports.voice import VoiceSessionProvider


@dataclass
class SutraContainer:
    """Holds initialized stores, clients, AI providers, and governance engines."""

    settings: Settings
    store: CapabilityStore
    artifacts: ArtifactStore
    vectors: InMemoryVectorStore
    llm: LLMProvider
    clients: HttpMockEnterpriseClients
    confirmation_gate: ConfirmationGate
    codeowners: CodeOwnersRouter
    knowledge_builder: KnowledgeBuilder
    repo_sync: GitHubRepoSyncService
    voice_provider: VoiceSessionProvider
    telemetry_sink: BigQueryTelemetrySink | None = None


def build_container(
    *,
    settings: Settings | None = None,
    db_path: str | Path | None = None,
    artifact_dir: str | Path | None = None,
    repo_dir: Path | None = None,
    http_client: httpx.AsyncClient | None = None,
    llm_override: Any | None = None,
    voice_override: Any | None = None,
) -> SutraContainer:
    """Construct a SutraContainer wired for mock, hybrid, or gcp mode."""
    cfg = settings or get_settings()
    root = Path(__file__).resolve().parents[3]
    resolved_repo = repo_dir or (root / ".cache" / "openbao-repo")
    resolved_db = str(db_path or cfg.database_url)
    resolved_art = str(artifact_dir or cfg.artifact_dir)

    store: CapabilityStore
    if cfg.sutra_env == "gcp" and resolved_db.startswith("postgres"):
        store = CloudSQLPgvectorStore(resolved_db)
    else:
        store = SQLiteCapabilityStore(resolved_db)

    artifacts: ArtifactStore
    if cfg.sutra_env == "gcp" and resolved_art.startswith("gs://"):
        artifacts = GCSArtifactStore(resolved_art)
    else:
        artifacts = LocalArtifactStore(resolved_art)

    vectors = InMemoryVectorStore()

    llm: LLMProvider
    if llm_override is not None:
        llm = llm_override
    elif cfg.sutra_env in ("hybrid", "gcp") and cfg.text_llm_provider == "vertex":
        llm = GeminiVertexProvider(cfg)
    else:
        llm = MockLLMProvider()

    clients = HttpMockEnterpriseClients(
        base_url=cfg.mock_services_url,
        client=http_client,
    )
    gate = ConfirmationGate(store=store, ttl_seconds=cfg.confirmation_ttl_seconds)
    codeowners = CodeOwnersRouter(resolved_repo / "CODEOWNERS")
    kb = KnowledgeBuilder(
        store=store,
        llm=llm,
        vectors=vectors,
        max_daily_llm_calls=cfg.max_daily_drift_llm_calls,
    )
    repo_sync = GitHubRepoSyncService(
        store=store,
        knowledge_builder=kb,
        codeowners=codeowners,
        default_repo_dir=resolved_repo,
        cache_root=root / ".cache" / "synced-repos",
        default_repo_url=cfg.default_github_repo_url,
    )

    telemetry_sink: BigQueryTelemetrySink | None = None
    if cfg.sutra_env == "gcp" and cfg.google_cloud_project:
        telemetry_sink = BigQueryTelemetrySink(project_id=cfg.google_cloud_project)

    container = SutraContainer(
        settings=cfg,
        store=store,
        artifacts=artifacts,
        vectors=vectors,
        llm=llm,
        clients=clients,
        confirmation_gate=gate,
        codeowners=codeowners,
        knowledge_builder=kb,
        repo_sync=repo_sync,
        voice_provider=None,  # type: ignore[arg-type]
        telemetry_sink=telemetry_sink,
    )

    if voice_override is not None:
        container.voice_provider = voice_override
    elif cfg.sutra_env in ("hybrid", "gcp"):
        container.voice_provider = GeminiLiveADKProvider(container)
    else:
        container.voice_provider = MockLiveVoiceProvider(container)

    return container
