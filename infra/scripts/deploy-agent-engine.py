"""Deploy Sutra's Google ADK Decision Agent to Vertex AI Agent Engine (Gemini Enterprise).

The deployed agent is stateless and role-less: its seven tools proxy to the Cloud Run backend
(``POST /api/agent-tools/*``) with the end user's id from ADK's ``tool_context``. The backend
maps that id to a role (GEMINI_ENTERPRISE_ROLE_MAP) and applies the same ACL projection,
DLP and read-back confirmation gate as the voice path.

Required env:
  GOOGLE_CLOUD_PROJECT, SUTRA_BACKEND_URL (Cloud Run URL), SUTRA_AGENT_SERVICE_KEY_SECRET
  (Secret Manager secret id holding the same value as the backend's AGENT_SERVICE_KEY).
Optional env:
  GOOGLE_CLOUD_LOCATION (us-central1), GEMINI_FAST_MODEL (chat model for this surface),
  SUTRA_BACKEND_ID_TOKEN_AUDIENCE (set when Cloud Run requires IAM; usually the backend URL).
"""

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

    from app.agent.decision_agent import build_sutra_agent
    from app.agent.remote_tools import RemoteSutraTools

    project_id = os.environ["GOOGLE_CLOUD_PROJECT"]
    location = os.environ.get("GOOGLE_CLOUD_LOCATION", "us-central1")
    backend_url = os.environ["SUTRA_BACKEND_URL"].rstrip("/")
    key_secret = os.environ["SUTRA_AGENT_SERVICE_KEY_SECRET"]
    model = os.environ.get("GEMINI_FAST_MODEL") or "gemini-2.5-flash"
    staging_bucket = f"gs://sutra-artifacts-{project_id}"

    vertexai.init(project=project_id, location=location, staging_bucket=staging_bucket)

    # Values are read inside the Agent Engine container at call time, not baked in here.
    root_agent = build_sutra_agent(
        RemoteSutraTools(backend_url, "deploy-placeholder").as_tool_list(), model=model
    )
    app = agent_engines.AdkApp(agent=root_agent)

    env_vars: dict[str, object] = {
        "SUTRA_BACKEND_URL": backend_url,
        "SUTRA_AGENT_SERVICE_KEY": {"secret": key_secret, "version": "latest"},
    }
    audience = os.environ.get("SUTRA_BACKEND_ID_TOKEN_AUDIENCE")
    if audience:
        env_vars["SUTRA_BACKEND_ID_TOKEN_AUDIENCE"] = audience

    remote_agent = agent_engines.create(
        agent_engine=app,
        requirements=[
            "google-adk>=2.0.0",
            "google-genai>=1.0.0",
            "google-cloud-aiplatform[agent_engines,adk]",
            "pydantic>=2.9.0",
            "pydantic-settings>=2.6.0",
            "httpx>=0.27.0",
            "requests>=2.31.0",
            "fastapi>=0.115.0",  # app.core.auth imports fastapi.Depends
        ],
        extra_packages=[str(BACKEND_DIR / "app")],
        env_vars=env_vars,
        display_name="Sutra Decision Agent",
        description=(
            "Role-safe code truth & live ops decision agent grounded in openbao/openbao "
            "with read-back confirmation gates."
        ),
    )
    print("DEPLOYED RESOURCE PATH:", remote_agent.resource_name)
    return str(remote_agent.resource_name)


if __name__ == "__main__":
    deploy()
