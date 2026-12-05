"""Deploy Sutra's Google ADK Decision Agent to Vertex AI Agent Engine."""

from __future__ import annotations

import os
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def deploy() -> str:
    import vertexai
    from vertexai import agent_engines

    from app.agent.decision_agent import create_sutra_adk_agent
    from app.agent.tools import SutraToolkit
    from app.core.auth import UserContext
    from app.core.config import get_settings
    from app.core.container import build_container

    settings = get_settings()
    project_id = os.environ["GOOGLE_CLOUD_PROJECT"]
    location = os.environ.get("GOOGLE_CLOUD_LOCATION", "us-central1")
    staging_bucket = f"gs://sutra-artifacts-{project_id}"

    vertexai.init(
        project=project_id,
        location=location,
        staging_bucket=staging_bucket,
    )

    container = build_container(settings=settings)
    toolkit = SutraToolkit(
        container=container,
        user_ctx=UserContext(
            user_id="gemini-enterprise-runtime",
            role="support_engineer",
            auth_source="gemini_enterprise",
        ),
        session_id="agent-engine-template",
    )
    root_agent = create_sutra_adk_agent(toolkit, model=settings.gemini_live_model)

    remote_agent = agent_engines.create(
        agent_engine=root_agent,
        requirements=[
            "google-adk>=2.0.0",
            "google-genai>=1.0.0",
            "pydantic>=2.9.0",
            "pydantic-settings>=2.6.0",
            "httpx>=0.27.0",
            "asyncpg>=0.30.0",
        ],
        display_name="Sutra Decision Agent",
        description=(
            "Role-safe code truth & live ops voice decision agent grounded in openbao/openbao "
            "with spoken read-back confirmation gates."
        ),
    )
    print("DEPLOYED RESOURCE PATH:", remote_agent.resource_name)
    return str(remote_agent.resource_name)


if __name__ == "__main__":
    deploy()
