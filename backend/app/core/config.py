"""Application configuration via Pydantic Settings."""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables and root .env."""

    model_config = SettingsConfigDict(env_file="../.env", extra="ignore")

    sutra_env: Literal["mock", "hybrid", "gcp"] = "mock"

    backend_host: str = "0.0.0.0"
    backend_port: int = 8000
    # 127.0.0.1, not localhost: on Windows localhost resolves to ::1 first and the mock
    # services listen on IPv4 only, so every call timed out (seen in the M2 rehearsal).
    mock_services_url: str = "http://127.0.0.1:8010"

    database_url: str = "sqlite+aiosqlite:///./data/sutra.db"
    artifact_dir: str = "./data/artifacts"
    openbao_repo_dir: str = "./.cache/openbao-repo"
    # Hand-labelled merged openbao PRs the console can replay (read-only fixture).
    drift_labels_path: str = "../fixtures/drift/openbao_labeled_prs.jsonl"

    sutra_jwt_secret: str = "dev-local-jwt-secret-change-me"
    github_webhook_secret: str = "dev-local-webhook-secret"
    github_token: str = ""
    default_github_repo_url: str = "https://github.com/openbao/openbao.git"
    confirmation_ttl_seconds: int = 90
    # Demo sessions (POST /api/session): open to anyone, limited by persona allowlist, the
    # per-IP request rate below and the Live session caps.
    demo_personas: str = "support_engineer,field_se,partner_tech,l2_support,core_dev,security_lead"
    session_ttl_seconds: int = 3600
    max_voice_session_sec: int = 300
    # Close a Live session after this many seconds with no user turn and no agent audio
    # (0 disables). The socket stays open; the page falls back to the text engine.
    live_idle_sec: int = 120
    # POST /api/session limits per client IP (in-memory, reset on restart).
    session_requests_per_min: int = 10
    # Hosted (Cloud Run) mode: refuse to start without a real signing secret, take the
    # client IP from X-Forwarded-For, and serve the static UI from static_dir.
    sutra_hosted: bool = False
    static_dir: str = ""
    # Paid Gemini Live sessions allowed per server process (and per signed-in user). In-memory:
    # both reset when the process restarts.
    max_live_sessions: int = 50
    max_live_sessions_per_user: int = 10
    max_daily_drift_llm_calls: int = 250

    google_genai_use_vertexai: bool = False
    google_cloud_project: str = ""
    google_cloud_location: str = "us-central1"
    gemini_live_model: str = "mock-live"
    # Text/extraction/drift/embeddings model. "local" keeps them deterministic and offline even
    # in hybrid, so Gemini Live is the only cloud call; "vertex" uses GeminiVertexProvider.
    text_llm_provider: Literal["local", "vertex"] = "local"
    # Live audio via ADK run_live() in hybrid/gcp; set false to force the text engine.
    voice_live_enabled: bool = True
    # Optional BCP-47 speech language for Gemini Live output (e.g. "hi-IN"); empty = auto.
    gemini_live_language: str = ""
    # Gemini Live end-of-speech silence window. It is part of every turn's time to first
    # audio; 600 ms is the value the M2 rehearsal passed with. Lower values (300-400 ms) are
    # untested live and may cut a slow speaker off mid-sentence.
    live_silence_duration_ms: int = 600
    # Agent Engine / Gemini Enterprise -> backend tool calls (POST /api/agent-tools/*).
    # Shared secret the deployed agent presents; empty disables the endpoint entirely.
    agent_service_key: str = ""
    # Server-side role directory for Gemini Enterprise users: "alice@corp.com=core_dev,bob@corp.com=l2_support".
    # The role is never taken from the agent or the model.
    gemini_enterprise_role_map: str = ""
    # Role for directory misses; empty = refuse unknown users (recommended).
    gemini_enterprise_default_role: str = ""
    gemini_code_model: str = "mock-hydrogen"
    gemini_fast_model: str = "mock-neon"
    gemini_embedding_model: str = "mock-embed"


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
