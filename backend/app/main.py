"""FastAPI entrypoint for the Sutra backend & voice gateway."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.agent_tool_routes import router as agent_tool_router
from app.api.brief_routes import router as brief_router
from app.api.console_routes import router as console_router
from app.api.session_routes import router as session_router
from app.api.webhook_routes import router as webhook_router
from app.api.ws_voice import router as voice_router
from app.core.acl import PermissionDeniedError
from app.core.config import get_settings
from app.core.container import SutraContainer, build_container


def _configure_app_logging() -> None:
    """Show Sutra's own INFO logs (live session lifecycle, tool calls) next to uvicorn's."""
    app_logger = logging.getLogger("app")
    if not app_logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s:     %(name)s: %(message)s"))
        app_logger.addHandler(handler)
        app_logger.setLevel(logging.INFO)
        app_logger.propagate = False


def create_app(container: SutraContainer | None = None) -> FastAPI:
    _configure_app_logging()
    """Create and configure the Sutra FastAPI application."""
    settings = container.settings if container else get_settings()
    resolved_container = container or build_container(settings=settings)

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        await app_instance.state.container.store.initialize()
        await app_instance.state.container.knowledge_builder.index_approved_knowledge()
        yield

    application = FastAPI(
        title="Sutra Decision Agent & Voice Gateway",
        version="0.1.0",
        lifespan=lifespan,
    )
    application.state.container = resolved_container

    application.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://localhost:3001",
            "http://127.0.0.1:3001",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.exception_handler(PermissionDeniedError)
    async def permission_denied_handler(
        _request: Request, exc: PermissionDeniedError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content={"detail": str(exc)},
        )

    @application.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {
            "status": "ok",
            "service": "sutra-backend",
            "env": settings.sutra_env,
        }

    application.include_router(console_router)
    application.include_router(webhook_router)
    application.include_router(brief_router)
    application.include_router(voice_router)
    application.include_router(agent_tool_router)
    application.include_router(session_router)

    return application


app = create_app()
