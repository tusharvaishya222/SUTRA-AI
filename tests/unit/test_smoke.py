"""Sprint 0 smoke tests for Sutra backend."""

import fastapi
import google.adk
import google.genai
import httpx
import pydantic

from app.core.config import get_settings
from app.main import app


def test_core_dependencies_importable() -> None:
    assert fastapi.__version__
    assert google.adk is not None
    assert google.genai is not None
    assert pydantic.__version__


def test_default_settings() -> None:
    settings = get_settings()
    assert settings.sutra_env == "mock"
    assert settings.confirmation_ttl_seconds == 90


async def test_healthz_endpoint() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "sutra-backend",
        "env": "mock",
    }
