"""FastAPI entrypoint for the Sutra backend & voice gateway."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings


def create_app() -> FastAPI:
    """Create and configure the Sutra FastAPI application."""
    settings = get_settings()
    application = FastAPI(
        title="Sutra Decision Agent & Voice Gateway",
        version="0.1.0",
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:3000",
            "http://127.0.0.1:3000",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {
            "status": "ok",
            "service": "sutra-backend",
            "env": settings.sutra_env,
        }

    return application


app = create_app()
