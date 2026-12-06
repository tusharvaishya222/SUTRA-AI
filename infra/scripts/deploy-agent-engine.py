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

import importlib
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
# Agent Engine's own server is a package named "app" in its container, which hides ours
# ("No module named 'app.agent'"). Ship a copy renamed to this package instead.
SHIPPED_PACKAGE = "sutra_app"


def stage_renamed_package() -> Path:
    staging = Path(tempfile.mkdtemp(prefix="sutra-agent-engine-"))
    dest = staging / SHIPPED_PACKAGE
    shutil.copytree(
        BACKEND_DIR / "app", dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc")
    )
    pattern = re.compile(r"^(\s*)(from|import) app(?=[\s.])", re.MULTILINE)
    for py in dest.rglob("*.py"):
        src = py.read_text(encoding="utf-8")
        py.write_text(pattern.sub(rf"\1\2 {SHIPPED_PACKAGE}", src), encoding="utf-8")
    sys.path.insert(0, str(staging))
    return dest


def deploy() -> str:
    import vertexai
    from vertexai import agent_engines

    package_dir = stage_renamed_package()
    os.chdir(package_dir.parent)
    build_sutra_agent = importlib.import_module(
        f"{SHIPPED_PACKAGE}.agent.decision_agent"
    ).build_sutra_agent
    RemoteSutraTools = importlib.import_module(
        f"{SHIPPED_PACKAGE}.agent.remote_tools"
    ).RemoteSutraTools

    project_id = os.environ["GOOGLE_CLOUD_PROJECT"]
    location = os.environ.get("GOOGLE_CLOUD_LOCATION", "us-central1")
    backend_url = os.environ["SUTRA_BACKEND_URL"].rstrip("/")
    key_secret = os.environ["SUTRA_AGENT_SERVICE_KEY_SECRET"]
    model_name = os.environ.get("GEMINI_FAST_MODEL") or "gemini-3.5-flash"
    # The Gemini text models on this project are served from "global" only (us-central1
    # returns 404), while Agent Engine itself runs in a region. Pin the model's client.
    model_location = os.environ.get("GEMINI_MODEL_LOCATION", "global")
    staging_bucket = f"gs://sutra-artifacts-{project_id}"

    vertexai.init(project=project_id, location=location, staging_bucket=staging_bucket)

    from google.adk.models import Gemini

    model = Gemini(
        model=model_name,
        client_kwargs={"vertexai": True, "project": project_id, "location": model_location},
    )
    # Values are read inside the Agent Engine container at call time, not baked in here.
    root_agent = build_sutra_agent(
        RemoteSutraTools(backend_url, "").as_tool_list(), model=model
    )
    app = agent_engines.AdkApp(agent=root_agent)

    from google.cloud.aiplatform_v1.types import env_var

    env_vars: dict[str, object] = {
        "SUTRA_BACKEND_URL": backend_url,
        # Read by the Agent Engine service agent; it needs secretAccessor on this secret only.
        "SUTRA_AGENT_SERVICE_KEY": env_var.SecretRef(secret=key_secret, version="latest"),
    }
    audience = os.environ.get("SUTRA_BACKEND_ID_TOKEN_AUDIENCE")
    if audience:
        env_vars["SUTRA_BACKEND_ID_TOKEN_AUDIENCE"] = audience

    remote_agent = agent_engines.create(
        agent_engine=app,
        requirements=[
            # Pinned to the versions the agent was pickled with (Gemini.client_kwargs).
            "google-adk==2.16.0",
            "google-genai==2.34.0",
            "google-cloud-aiplatform[agent_engines,adk]==2.11.0",
            "cloudpickle==3.1.3",
            "pydantic>=2.9.0",
            "pydantic-settings>=2.6.0",
            "httpx>=0.27.0",
            "requests>=2.31.0",
            "fastapi>=0.115.0",  # app.core.auth imports fastapi.Depends
        ],
        # Relative path: the tarball entry must be "sutra_app/...", extracted onto sys.path.
        extra_packages=[package_dir.name],
        env_vars=env_vars,
        # Cost bound: scale to zero when idle (the default keeps 1 instance of 4 vCPU running).
        min_instances=0,
        max_instances=1,
        resource_limits={"cpu": "1", "memory": "2Gi"},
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
