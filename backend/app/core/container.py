"""Central dependency injection container wiring ports to mock, hybrid, or gcp adapters."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import httpx

from app.adapters.mock.action_http_clients import HttpMockEnterpriseClients
from app.adapters.mock.llm_mock import MockLLMProvider
from app.adapters.mock.local_artifacts import LocalArtifactStore
from app.adapters.mock.memory_vector import InMemoryVectorStore
from app.adapters.mock.sqlite_store import SQLiteCapabilityStore
from app.adapters.mock.voice_mock import MockLiveVoiceProvider
from app.agent.codeowners import CodeOwnersRouter
from app.agent.knowledge_builder import KnowledgeBuilder
from app.core.config import Settings, get_settings
from app.core.confirmation import ConfirmationGate


@dataclass
class SutraContainer:
    """Holds initialized stores, clients, AI providers, and governance engines."""

    settings: Settings
    store: SQLiteCapabilityStore
    artifacts: LocalArtifactStore
    vectors: InMemoryVectorStore
    llm: MockLLMProvider
    clients: HttpMockEnterpriseClients
    confirmation_gate: ConfirmationGate
    codeowners: CodeOwnersRouter
    knowledge_builder: KnowledgeBuilder
    voice_provider: MockLiveVoiceProvider


def build_container(
    *,
    settings: Settings | None = None,
    db_path: str | Path | None = None,
    artifact_dir: str | Path | None = None,
    repo_dir: Path | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> SutraContainer:
    """Construct a SutraContainer for local mock, test, or runtime execution."""
    cfg = settings or get_settings()
    root = Path(__file__).resolve().parents[3]
    resolved_repo = repo_dir or (root / ".cache" / "openbao-repo")

    store = SQLiteCapabilityStore(db_path or cfg.database_url)
    artifacts = LocalArtifactStore(artifact_dir or cfg.artifact_dir)
    vectors = InMemoryVectorStore()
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
        voice_provider=None,  # type: ignore[arg-type]
    )
    container.voice_provider = MockLiveVoiceProvider(container)
    return container
