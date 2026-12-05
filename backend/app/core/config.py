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
    mock_services_url: str = "http://localhost:8010"

    database_url: str = "sqlite+aiosqlite:///./data/sutra.db"
    artifact_dir: str = "./data/artifacts"
    openbao_repo_dir: str = "./.cache/openbao-repo"

    sutra_jwt_secret: str = "dev-local-jwt-secret-change-me"
    github_webhook_secret: str = "dev-local-webhook-secret"
    github_token: str = ""
    default_github_repo_url: str = "https://github.com/openbao/openbao.git"
    confirmation_ttl_seconds: int = 90
    max_voice_session_sec: int = 300
    max_daily_drift_llm_calls: int = 250

    google_genai_use_vertexai: bool = False
    google_cloud_project: str = ""
    google_cloud_location: str = "us-central1"
    gemini_live_model: str = "mock-live"
    gemini_code_model: str = "mock-hydrogen"
    gemini_fast_model: str = "mock-neon"
    gemini_embedding_model: str = "mock-embed"


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
